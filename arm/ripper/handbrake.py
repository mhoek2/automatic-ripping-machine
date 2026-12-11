#!/usr/bin/env python3
"""Handbrake processing of dvd/blu-ray"""

import os
import logging
import subprocess
import re
import shlex
import arm.config.config as cfg

import threading
from flask import current_app
from typing import Optional

from arm.ripper import utils
from arm.ui import app, db, json_api  # noqa E402
from arm.models.job import Job, JobState
from arm.models.track import Track, TrackState, TrackTranscodeMeta

PROCESS_COMPLETE = "Handbrake processing complete"


def run_handbrake_command(cmd : str, job : Job, track : Track, logfile : str) -> str:
    """Execute HandBrake and monitor transcoding progress."""

    logging.debug(f"Sending command: {cmd}")

    stop_event = threading.Event()
    app = current_app._get_current_object()
    monitor = threading.Thread(
        target = monitor_transcode_progress,
        args = (app, int(job.job_id), int(track.track_id), logfile, stop_event),
        daemon = True,
    )
    monitor.start()

    try:
        hand_brake_output = subprocess.check_output(cmd, shell=True).decode("utf-8")
        logging.debug(f"Handbrake exit code: {hand_brake_output}")
        return hand_brake_output

    except subprocess.CalledProcessError as hb_error:
        raise subprocess.CalledProcessError(hb_error.returncode, cmd) from hb_error

    finally:
        stop_event.set()
        monitor.join()

def build_handbrake_command(src_path : str, out_file_path : str, hb_preset, hb_args, logfile,
                            track_number=None, main_feature=False):
    """
    Build a HandBrake command string with consistent formatting.

    :param src_path: Path to source for HB (dvd or files)
    :param out_file_path: Full output path including filename
    :param hb_preset: HandBrake preset to use
    :param hb_args: Additional HandBrake arguments
    :param logfile: Logfile for HB to redirect output to
    :param track_number: Optional track number to encode
    :param main_feature: Whether to use --main-feature flag
    :return: Formatted command string
    """
    cmd = f"nice {cfg.arm_config['HANDBRAKE_CLI']} " \
          f"-i {shlex.quote(src_path)} " \
          f"-o {shlex.quote(out_file_path)} "

    if main_feature:
        cmd += "--main-feature "

    if hb_preset:
        cmd += f"--preset {shlex.quote(hb_preset)} "

    if track_number is not None:
        cmd += f"-t {shlex.quote(str(track_number))} "

    # hb_args is the operator's own HandBrake argument string; every path is quoted (#1457:
    # a title such as "Ocean's Eleven" puts a single quote into the log file name).
    cmd += f"{hb_args} " \
           f">> {shlex.quote(str(logfile))} 2>&1"

    return cmd


def handbrake_sleep_check(job : Job):
    """Wait until there is a spot to transcode.

    If handbrake is used as a ripping utility (the source path is a device),
    this means that the drive is blocked. If we transcode after makemkv, the
    drive associated to the job is ejected at this point.
    """
    logging.debug("Handbrake starting.")
    utils.database_updater({"status": JobState.TRANSCODE_WAITING}, job)
    # TODO: send a notification that jobs are waiting ?
    utils.sleep_check_process("HandBrakeCLI", int(cfg.arm_config["MAX_CONCURRENT_TRANSCODES"]))
    logging.debug(f"Setting job status to '{JobState.TRANSCODE_ACTIVE}'")
    utils.database_updater({"status": JobState.TRANSCODE_ACTIVE}, job)


def handbrake_main_feature(src_path : str, out_path : str, logfile : str, job : Job) -> None:
    """
    Process dvd with main_feature enabled.\n\n
    :param src_path: Path to source for HB (dvd or files)\n
    :param out_path: Path where HB will save trancoded files\n
    :param logfile: Logfile for HB to redirect output to\n
    :param job: Disc object\n
    :return: None
    """
    handbrake_sleep_check(job)
    logging.info("Starting DVD Movie main_feature processing using Handbrake")
    logging.debug(f"\n\r{job.pretty_table()}")

    # Get info about the tracks on the disk and add that info to the job
    get_track_info(src_path, job)

    # Mark all tracks as skipped initially
    # only main feature will be transcoded
    for track in job.tracks:
        track.status = TrackState.TRACK_SKIPPED
    db.session.commit()

    # Getting the main feature track, selecting based on the info just gathered
    track : Track = job.tracks.filter_by(main_feature=True).first()
    if track is None:
        msg = "No main feature found by Handbrake. Turn main_feature to false in arm.yml and try again."
        logging.error(msg)
        raise RuntimeError(msg)

    # Prepare output filename
    out_file_name = f"{job.title}.{cfg.arm_config['DEST_EXT']}"
    out_file_path = os.path.join(out_path, out_file_name)

    # Ensuring the filenames are all in sync
    track.filename  = track.orig_filename = out_file_name
    track.status    = TrackState.TRACK_TRANSCODING
    db.session.commit()

    logging.info(f"Transcoding title {track.track_number} to {shlex.quote(out_file_path)}")

    # Handbrake preset settings
    hb_args, hb_preset = correct_hb_settings(job)

    cmd = build_handbrake_command(src_path, out_file_path, hb_preset, hb_args, logfile, main_feature=True)

    try:
        # Create the output directory if it doesn't exist
        subprocess.check_output((f"mkdir -p {shlex.quote(out_path)} "
                                 f"&& chmod -R 777 {shlex.quote(out_path)}"), shell=True)

        # Transcode the main feature
        run_handbrake_command(cmd, job, track, logfile)
        logging.info("Handbrake call successful")

        # Update the status of the track as transcoded
        track.status = TrackState.TRACK_TRANSCODED
        track.ripped = True
        track.set_transcode_progress(100)
        db.session.commit()

        logging.info(PROCESS_COMPLETE)
        logging.debug(f"\n\r{job.pretty_table()}")

    except subprocess.CalledProcessError as error:
        encoder = "Handbrake"
        err = f"{encoder} encoding of title {track.track_number} failed with code: {error.returncode} ({error.output})"
        logging.error(err)

        track.status = TrackState.TRACK_FAILURE
        track.error = err
        db.session.commit()
        raise utils.RipperException(err) from error

def handbrake_all(src_path : str, out_path : str, logfile : str, job : Job) -> None:
    """
    Process all titles on the dvd\n
    :param src_path: Path to source for HB (dvd or files)\n
    :param out_path: Path where HB will save trancoded files\n
    :param logfile: Logfile for HB to redirect output to\n
    :param job: Disc object\n
    :return: None
    """
    handbrake_sleep_check(job)
    logging.info("Starting BluRay/DVD transcoding - All titles")
    logging.debug(f"\n\r{job.pretty_table()}")

    # Handbrake preset settings
    hb_args, hb_preset = correct_hb_settings(job)

    get_track_info(src_path, job)

    logging.debug(f"Total number of tracks is {job.no_of_titles}")

    # check which tracks to transcode or skip
    for track in job.tracks:
        track.status = TrackState.TRACK_SKIPPED

        if int(track.track_number) > job.no_of_titles:
            continue
        if track.length < int(cfg.arm_config["MINLENGTH"]):
            logging.info(f"Track #{track.track_number} of {job.no_of_titles}. "
                         f"Length ({track.length}) is less than minimum length ({cfg.arm_config['MINLENGTH']}). "
                         f"Skipping...")
            continue

        elif track.length > int(cfg.arm_config["MAXLENGTH"]):
            logging.info(f"Track #{track.track_number} of {job.no_of_titles}. "
                         f"Length ({track.length}) is greater than maximum length ({cfg.arm_config['MAXLENGTH']}). "
                         f"Skipping...")
            continue

        track.status = TrackState.TRACK_WAITING

    db.session.commit()

    for track in job.tracks:
        # only waiting tracks need to be transcoded
        if track.status != TrackState.TRACK_WAITING:
            continue
    
        # just right
        logging.info(f"Processing track #{track.track_number} of {job.no_of_titles}. "
                        f"Length is {track.length} seconds.")

        out_file_name = f"title_{track.track_number}.{cfg.arm_config['DEST_EXT']}"
        out_file_path = os.path.join(out_path, out_file_name)

        track.filename  = track.orig_filename = out_file_name
        track.status    = TrackState.TRACK_TRANSCODING
        db.session.commit()

        logging.info(f"Transcoding title {track.track_number} to {shlex.quote(out_file_path)}")

        cmd = build_handbrake_command(src_path, out_file_path, hb_preset, hb_args, logfile,
                                        track_number=track.track_number)
        try:
            # Making the output directory if it doesn't exist
            subprocess.check_output((f"mkdir -p {shlex.quote(out_path)} "
                                     f"&& chmod -R 777 {shlex.quote(out_path)}"), shell=True)

            run_handbrake_command(cmd, job, track, logfile)
            logging.info("HandBrake call successful")
            
            # Update the status of the track as transcoded
            track.status = TrackState.TRACK_TRANSCODED
            track.ripped = True
            track.set_transcode_progress(100)
            db.session.commit()

            logging.info(PROCESS_COMPLETE)
            logging.debug(f"\n\r{job.pretty_table()}")

        except subprocess.CalledProcessError as error:
            encoder = "HandBrake"
            err = f"{encoder} encoding of title {track.track_number} failed with code: {error.returncode} ({error.output})"
            logging.error(err)

            track.status = TrackState.TRACK_FAILURE
            track.error = err
            db.session.commit()
            raise utils.RipperException(err) from error

def correct_hb_settings(job : Job):
    """
    Get the correct custom arguments/presets for this disc
    :param job: The job
    :return: Correct preset and string arguments from A.R.M config
    """
    hb_args = ""
    hb_preset = ""
    if job.disctype == "dvd":
        hb_args = job.config.HB_ARGS_DVD
        hb_preset = job.config.HB_PRESET_DVD
    elif job.disctype == "bluray":
        hb_args = job.config.HB_ARGS_BD
        hb_preset = job.config.HB_PRESET_BD
    return hb_args, hb_preset


def handbrake_mkv(src_path : str, out_path : str, logfile : str, job : Job) -> None:
    """
    Process all mkv files in a directory.\n\n
    :param src_path: Path to source for HB (dvd or files)\n
    :param out_path: Path where HB will save trancoded files\n
    :param logfile: Logfile for HB to redirect output to\n
    :param job: Disc object\n
    :return: None
    """
    handbrake_sleep_check(job)
    logging.info("Starting Handbrake for MKV files.")
    logging.debug(f"\n\r{job.pretty_table()}")

    # Mark all tracks as skipped initially
    for track in job.tracks:
        track.status = TrackState.TRACK_SKIPPED

    # Match file to track, build a list and set matched tracks to status: waiting
    # This will fail if the directory raw gets deleted
    tracks: list[tuple[str, Track]] = []

    for file in os.listdir(src_path):
        dest_file = os.path.splitext(file)[0]
        track = job.tracks.filter_by(filename=dest_file + ".mkv").first()

        if track is not None:
            track.status = TrackState.TRACK_WAITING
            tracks.append((file, track))

    # Handbrake preset settings
    hb_args, hb_preset = correct_hb_settings(job)

    db.session.commit()

    for file, track in tracks:
        src_file_path = os.path.join(src_path, file)
        dest_file = os.path.splitext(file)[0]

        # MakeMKV always saves in mkv we need to update the db with the new filename
        logging.debug(dest_file + ".mkv")

        # why fetch multiple, and do for loop below? .mkv files should be unique?
        # job_current_track = job.tracks.filter_by(filename=destfile + ".mkv")
        # track = None
        # # Generating the destination filename and updating the db
        # for track in job_current_track:
        #     logging.debug("filename: " + track.filename)
        #     track.orig_filename = track.filename
        #     track.filename = destfile + "." + cfg.arm_config["DEST_EXT"]
        #     logging.debug("UPDATED filename: " + track.filename)
        #     db.session.commit()

        out_file_name = f"{dest_file}.{cfg.arm_config['DEST_EXT']}"
        out_file_path = os.path.join(out_path, out_file_name)

        track.orig_filename = track.filename
        track.filename      = out_file_name
        track.status        = TrackState.TRACK_TRANSCODING
        db.session.commit()
        logging.debug(f"filename: {track.orig_filename} -> {track.filename}")

        logging.info(f"Transcoding file {shlex.quote(file)} to {shlex.quote(out_file_path)}")

        cmd = build_handbrake_command(src_file_path, out_file_path, hb_preset, hb_args, logfile)

        try:
            # Making the output directory if it doesn't exist
            subprocess.check_output((f"mkdir -p {shlex.quote(out_path)} "
                                     f"&& chmod -R 777 {shlex.quote(out_path)}"), shell=True)

            run_handbrake_command(cmd, job, track, logfile)
            logging.info("HandBrake call successful")
 
            # Update the status of the track as transcoded
            track.status = TrackState.TRACK_TRANSCODED
            track.ripped = True
            track.set_transcode_progress(100)
            db.session.commit()

            logging.info(PROCESS_COMPLETE)
            logging.debug(f"\n\r{job.pretty_table()}")
        
        except subprocess.CalledProcessError as error:
            encoder = "HandBrake"
            err = f"{encoder} encoding of title {track.track_number} failed with code: {error.returncode} ({error.output})"
            logging.error(err)

            track.status = TrackState.TRACK_FAILURE
            track.error = err
            db.session.commit()
            raise utils.RipperException(err) from error


def get_track_info(src_path : str, job : Job):
    """
    Use HandBrake to get track info and update Track class\n\n
    :param src_path: Path to disc\n
    :param job: Job instance\n
    :return: None
    """
    logging.info("Using HandBrake to get information on all the tracks on the disc.  This will take a few minutes...")

    cmd = f'{cfg.arm_config["HANDBRAKE_LOCAL"]} -i {shlex.quote(src_path)} -t 0 --scan'
    logging.debug(f"Sending command: {cmd}")
    hand_break_output = handbrake_char_encoding(cmd)

    if hand_break_output is not None:
        t_pattern = re.compile(r'.*\+ title *')
        pattern = re.compile(r'.*duration:.*')
        seconds = 0
        t_no = 0
        fps = float(0)
        aspect = 0
        result = None
        main_feature = False
        for line in hand_break_output:

            # get number of titles
            if result is None:
                # scan: DVD has 12 title(s)
                result = re.search(r'scan: (BD|DVD) has (\d{1,3}) title\(s\)', line)

                if result:
                    titles = result.group(2).strip()
                    logging.debug(f"Line found is: {line}")
                    logging.info(f"Found {titles} titles")
                    job.no_of_titles = titles
                    db.session.commit()

            main_feature, t_no = title_finder(aspect, fps, job, line, main_feature, seconds, t_no, t_pattern)
            seconds = seconds_builder(line, pattern, seconds)
            main_feature = is_main_feature(line, main_feature)

            if (re.search(" fps", line)) is not None:
                fps = line.rsplit(' ', 2)[-2]
                aspect = line.rsplit(' ', 3)[-3]
                aspect = str(aspect).replace(",", "")
    else:
        logging.info("HandBrake unable to get track information")
        return

    utils.put_track(job, t_no, seconds, aspect, fps, main_feature, "HandBrake")


def title_finder(aspect, fps, job : Job, line, main_feature, seconds, t_no, t_pattern):
    """

    :param aspect:
    :param fps:
    :param job:
    :param line:
    :param main_feature:
    :param seconds:
    :param t_no:
    :param t_pattern:
    :return: None
    """
    if (re.search(t_pattern, line)) is not None:
        if t_no != 0:
            utils.put_track(job, t_no, seconds, aspect, fps, main_feature, "HandBrake")

        main_feature = False
        t_no = line.rsplit(' ', 1)[-1]
        t_no = t_no.replace(":", "")
    return main_feature, t_no


def is_main_feature(line, main_feature):
    """
    Check if we can find 'Main Feature' in hb output line\n
    :param str line: Line from HandBrake output
    :param bool main_feature:
    :return bool main_feature: Return true if we fine main feature
    """
    if (re.search("Main Feature", line)) is not None:
        main_feature = True
    return main_feature


def seconds_builder(line, pattern, seconds):
    """
    Find the track time and convert to seconds\n
    :param line: Line from HandBrake output
    :param pattern: regex patter
    :param seconds:
    :return:
    """
    if (re.search(pattern, line)) is not None:
        time = line.split()
        hour, mins, secs = time[2].split(':')
        seconds = int(hour) * 3600 + int(mins) * 60 + int(secs)
    return seconds


def handbrake_char_encoding(cmd):
    """
    Allows us to try multiple char encoding types\n\n
    :param cmd: CMD to push
    :return: the output from HandBrake or None if it fails
    """
    charset_found = False
    hand_brake_output = None
    try:
        hand_brake_output = subprocess.check_output(
            cmd,
            stderr=subprocess.STDOUT,
            shell=True
        ).decode('utf-8', 'ignore').splitlines()
    except subprocess.CalledProcessError as hb_error:
        logging.error("Couldn't find a valid track with utf-8 encoding. Trying with cp437")
        logging.error(f"Specific error is: {hb_error}")
    else:
        charset_found = True
    if not charset_found:
        try:
            hand_brake_output = subprocess.check_output(
                cmd,
                stderr=subprocess.STDOUT,
                shell=True
            ).decode('cp437').splitlines()
        except subprocess.CalledProcessError as hb_error:
            logging.error("Couldn't find a valid track. "
                          "Try running the command manually to see more specific errors.")
            logging.error(f"Specific error is: {hb_error}")
            # If it doesn't work now we either have bad encoding or HB has ran into issues
    return hand_brake_output

def monitor_transcode_progress(app, job_id : int, track_id : int, logfile : str, stop_event : threading.Event):
    last_progress : int = -1
    job : Optional[Job] = None

    with app.app_context():
        try:
            job = db.session.get(Job, job_id)
            track : Track = db.session.get(Track, track_id)

            if job is None or track is None:
                logging.error(f"Transcode monitor: Job #{job_id} or track #{track_id} not found")
                return

            def process_lines(lines):
                nonlocal last_progress

                for line in lines:
                    match = re.search(r"Encoding: task (\d of \d), (\d{1,3}\.\d{2}) %.*?"
                                        r"\((\d+\.\d+) fps, avg (\d+\.\d+) fps, ETA ([\dhms]*?)\)(?!\\rEncod)", str(line))

                    if not match:
                        continue

                    progress = int(float(match.group(2)))

                    track.set_transcode_meta(
                        eta     = match.group(5),
                        cur_fps = float(match.group(3)),
                        avg_fps = float(match.group(4))
                    )

                    if progress == last_progress:
                        continue

                    last_progress = progress

                    job.operation_stage = "Transcoding"
                    job.operation_progress = progress
                    track.transcode_progress = progress

                    db.session.commit()

            while True:
                process_lines(json_api.read_log_line(logfile))

                if stop_event.wait(0.5):
                    # Final read to process any remaining logfile lines.
                    process_lines(json_api.read_log_line(logfile))
                    break

        except Exception:
            logging.exception("Error monitoring transcode progress")

        finally:
            try:
                if job is not None:
                    job.operation_stage = ""
                    job.operation_progress = 0
                    db.session.commit()
            finally:
                db.session.remove()