""" Main file for running DVDs/Blu-rays/CDs/data ?
It would help clear up main and make things easier to find
"""
import sys
import os
import logging
from importlib.util import find_spec
from pathlib import Path
from typing import Optional

# If the arm module can't be found, add the folder this file is in to PYTHONPATH
# This is a bad workaround for non-existent packaging
if find_spec("arm") is None:
    sys.path.append(str(Path(__file__).parents[2]))

from arm.ripper import utils, makemkv, handbrake, ffmpeg, studio  # noqa E402
from arm.ui import app, db, constants  # noqa E402
from arm.models.job import Job, JobState  # noqa E402
from arm.models.track import Track, TrackState  # noqa E402

def describe_visual_media_rip_method(job: Job, rip_info: dict) -> dict:
    transcoder = "FFmpeg" if job.config.USE_FFMPEG else "HandBrake"

    # Ripping
    if rip_info["ripper"] == "makemkv":
        ripping = (
            "MakeMKV creates a decrypted backup."
            if rip_info["method"] == "backup"
            else 
            "MakeMKV extracts individual MKV files."
        )
    else:
        ripping = f"MakeMKV is skipped; {transcoder} reads directly from the disc."

    # Transcoding
    source = rip_info["method"]

    transcoding = {
        None: "Transcoding skipped; ripping output is retained.",
        "mkv": f"{transcoder} processes individual MKV files.",
        "main_feature": (
            f"{transcoder} reads from {source} (main feature)."
            if source in ("disc", "backup") else f"{transcoder} processes only the main feature."
        ),
        "all": (
            f"{transcoder} reads from {source} (all eligible titles)."
            if source in ("disc", "backup") else f"{transcoder} processes all eligible titles."
        ),
    }.get(rip_info["transcode"], "Unknown transcoding method.")

    return {
        "ripping"       : ripping,
        "transcoding"   : transcoding,
    }

def log_visual_media_rip_method(job : Job, rip_info: dict) -> None:
    description = describe_visual_media_rip_method(job, rip_info)

    logging.info("************* Visual Media Processing Plan *************")
    logging.info(f"Ripping:     {description['ripping']}")
    logging.info(f"Transcoding: {description['transcoding']}")
    logging.info("*********************************************************")
    
def detect_visual_media_rip_method(job : Job, protection : bool = False) -> dict:
    """
    Determine the ripping and transcoding pipeline for DVD and Blu-ray discs.

    MAINFEATURE controls main-feature selection, but its effect depends on
    the selected pipeline:
    - MakeMKV MKV mode: Selects which tracks MakeMKV extracts.
    - Direct disc or MakeMKV backup: Selects which titles HandBrake/FFmpeg transcodes.

    For DVD, MakeMKV MKV extraction is bypassed when MAINFEATURE is enabled
    and RIPMETHOD is "mkv", allowing HandBrake/FFmpeg to identify the main feature.
    For Blu-ray, MakeMKV is always used, so MAINFEATURE can affect either
    MakeMKV extraction or subsequent transcoding depending on RIPMETHOD.
    """

    # Ripper
    # "makemkv"     - MakeMKV handles the initial extraction. (individual .mkv file OR decrypted backup(bluray only))
    # "transcoder"  - Skip MakeMKV; HandBrake/FFmpeg reads directly from the disc.
    #
    # Methods:
    # "backup"      - Decrypted Blu-ray backup directory (BDMV structure).
    #                 HandBrake/FFmpeg reads the backup directly from this directory.
    # "mkv"         - Directory containing individual MKV files extracted by MakeMKV.
    # "disc"        - Optical drive device; HandBrake/FFmpeg reads directly from the disc.
    #
    # Routing:
    # - Blu-ray always uses MakeMKV. RIPMETHOD determines whether it creates a backup or MKV files.
    # - DVD uses MakeMKV when backup_dvd, protection, or SKIP_TRANSCODE applies,
    #       or when MAINFEATURE is disabled and RIPMETHOD is "mkv".
    #       Otherwise, HandBrake/FFmpeg reads directly from the DVD.
    #
    if job.disctype == "bluray":
        if job.config.RIPMETHOD in ("backup", "backup_dvd"):
            route = "backup"
            rip_info = {
                "ripper": "makemkv",
                "method": "backup",     # Create a decrypted backup for transcoding, or retain as output if transcoding is skipped.
            }
        else:
            route = "mkv"
            rip_info = {
                "ripper": "makemkv",
                "method": "mkv",        # Extract individual tracks as MKV files (MakeMKV may not always produce individual tracks as expected).
            }

    elif job.disctype == "dvd":
        if job.config.RIPMETHOD == "backup_dvd":
            route = "backup_dvd"
        elif protection:
            route = "protection"
        elif job.config.SKIP_TRANSCODE:
            route = "skip_transcode"
        elif not job.config.MAINFEATURE and job.config.RIPMETHOD == "mkv":
            route = "mkv"
        else:
            route = "disc"

        # Skip MakeMKV; HandBrake/FFmpeg reads and rips directly from the disc.
        if route == "disc":
            rip_info = {
                "ripper": "transcoder",
                "method": "disc",
            }

        # Normal operation, MakeMKV rips individual tracks.
        else:
            rip_info = {
                "ripper": "makemkv",
                "method": "mkv",
            }

    rip_info["route"] = route

    # Transcoding
    # None              - Transcoding is disabled.
    # "mkv"             - Process individual MKV files ripped by MakeMKV. (above)
    # "main_feature"    - Transcode only the main feature from a disc or backup.
    # "all"             - Transcode all eligible titles from a disc or backup.
    #
    if job.config.SKIP_TRANSCODE:
        transcode = None
    elif rip_info["method"] == "mkv" and job.config.RIPMETHOD == "mkv":
        transcode = "mkv"
    # the condition above may have a flaw:
    # DVD + backup_dvd: rips using makemkv, sets out_path=rawpath, then transcoder:all will retry to rip from disk?
    # Maybe "backup_dvd" should use "mkv" transode method too?
    # "backup_dvd" is inteded fr bluray only, yet regular dvd also uses the setting .. 
    #elif rip_info["method"] == "mkv" and job.config.RIPMETHOD in ("mkv", "backup_dvd"):  
    #    transcode = "mkv"
    elif job.video_type == "movie" and job.config.MAINFEATURE and job.hasnicetitle:
        transcode = "main_feature"
    else:
        transcode = "all"

    rip_info["transcode"] = transcode

    return rip_info

def update_visual_media_rip_method(job: Job, rip_info: dict, protection: bool = False) -> dict:
    """Re-evaluate the visual media processing plan when settings may have changed."""
    re_evaluate_rip_info = detect_visual_media_rip_method(job, protection)

    if re_evaluate_rip_info != rip_info:
        logging.info("Visual media processing plan changed:")
        log_visual_media_rip_method(job, re_evaluate_rip_info)
        return re_evaluate_rip_info

    return rip_info

def _job_update_status(job : Job, status : str) -> bool:
    return utils.database_updater({'status': status}, job)
    #job.status = status
    #db.session.commit()

def _job_notificaton(job : Job, message : str) -> None:
    utils.notify(job, constants.NOTIFY_TITLE, message)

# here is main rip pipelnie..
def rip_visual_media(have_dupes : bool, job : Job, logfile : str, protection : bool) -> None:
    """
    Main ripping function for dvd and Blu-rays, movies or series
    \n
    :param have_dupes: Does this disc already exist in the database
    :param job: Current job
    :param logfile: Current logfile
    :param protection: Does the disc have 99 track protection
    :return: None
    """
    # Fix the sub-folder type - (movie|tv|unknown)
    type_sub_folder = utils.convert_job_type(job.video_type)
    
    # Fix the job title - Title (Year) | Title
    job_title = utils.fix_job_title(job)

    # We need to check/construct the final path, and the transcode path
    transcode_out_path = os.path.join(job.config.TRANSCODE_PATH, type_sub_folder, job_title)
    final_directory = os.path.join(job.config.COMPLETED_PATH, type_sub_folder, job_title)

    # Check folders for already ripped jobs -> creates folder
    transcode_out_path = utils.check_for_dupe_folder(have_dupes, transcode_out_path, job)
    
    # If dupes rips is disabled this might kill the run
    final_directory = utils.check_for_dupe_folder(have_dupes, final_directory, job)

    # Update the job.path with the final directory
    utils.database_updater({'path': final_directory}, job)
    
    # Save poster image from disc if enabled
    utils.save_disc_poster(final_directory, job)

    logging.info(f"Processing files to: {transcode_out_path}")
    makemkv_out_path = None

    # detect rip method
    rip_info = detect_visual_media_rip_method(job, protection)
    log_visual_media_rip_method(job, rip_info)

    transcode_in_path = str(job.devpath)

    # --------------- MAKEMKV ---------------
    # Select the ripping method:
    # "makemkv"     - Rip the disc using MakeMKV (individual MKV files or a backup).
    # "transcoder"  - handbrake/ffmpeg rips/reads directly from the optical disc. 
    if rip_info["ripper"] == "makemkv":
        logging.info("************* Ripping disc with MakeMKV *************")

        try:
            makemkv_out_path = makemkv.makemkv(job, rip_info)
            logging.info("************* Ripping with MakeMKV completed *************")

        except Exception as mkv_error:  # noqa: E722
            logging.exception("Error while running MakeMKV")
            raise utils.RipperException("Error while running MakeMKV") from mkv_error

        if job.config.NOTIFY_RIP:
            _job_notificaton(job, f"{job.title} {constants.RIPPING_COMPLETE}")
            
        # point HANDBRAKE/FFMPEG to the path MakeMKV ripped to
        transcode_in_path = makemkv_out_path

        # Re-evaluate the processing plan in case settings changed
        rip_info = update_visual_media_rip_method(job, rip_info, protection)

        # studio mode. Eg, allowing to merge tracks post rip
        studio.start_studio_mode(job, logfile, transcode_in_path, transcode_out_path)

        # Re-evaluate the processing plan in case settings changed
        rip_info = update_visual_media_rip_method(job, rip_info, protection)
    
    # --------------- HANDBRAKE/FFMPEG ---------------
    # Select the transcoding method:
    # None              - Transcoding is disabled.
    # "mkv"             - Process individual MKV files ripped by MakeMKV. (above)
    # "main_feature"    - Transcode only the main feature from a disc or backup.
    # "all"             - Transcode all eligible titles from a disc or backup.
    if rip_info["transcode"] is not None:
        start_transcode(job, rip_info, logfile, transcode_in_path, transcode_out_path, protection)
    else:
        logging.info("Transcoding is disabled, skipping transcode")

    # --------------- POST PROCESSING ---------------
    # If ripped with MakeMKV remove the 'out' folder and set the raw as the output
    logging.debug(f"Transcode method: [{rip_info['transcode']}] and ripper: [{rip_info['ripper']}]")
    if rip_info["transcode"] is None and rip_info["ripper"] == "makemkv":
        logging.info("Transcoding disabled and MakeMKV was used; keeping raw output")
        utils.delete_job_files([transcode_out_path])
        transcode_out_path = transcode_in_path

    # Update final path if user has set a custom/manual title
    logging.debug(f"Job title status: [{job.title_manual}]")
    if job.title_manual:
        # Remove the old final dir
        utils.delete_job_files([final_directory])
        job_title = utils.fix_job_title(job)
        final_directory = os.path.join(job.config.COMPLETED_PATH, type_sub_folder, job_title)
        # Update the job.path with the final directory
        utils.database_updater({'path': final_directory}, job)

    # Validate 'to process' tracks before moving and finishing
    if not validate_tracks(job):
        raise utils.RipperException("Track validation failed")

    # Move to final folder
    _job_update_status(job, JobState.POSTPROCESSING_MOVING)
    all_moved = move_files_post(transcode_out_path, job)

    # Movie the movie poster if we have one - no longer needed, now handled by save_movie_poster   
    utils.move_movie_poster(final_directory, transcode_out_path)

    # Scan Emby if arm.yaml requires it
    utils.scan_emby()
    
    # Set permissions if arm.yaml requires it
    utils.set_permissions(final_directory)

    if not all_moved:
        # Don't delete the raw/transcode files, they may be the only copy of what wasn't moved
        raise utils.RipperException(f"Some files could not be moved to '{final_directory}'. "
                                    f"Raw files are kept")

    # when job finished successfully, and if enabled in arm.yaml, remove the job files. 
    utils.delete_job_files([transcode_in_path, transcode_out_path, makemkv_out_path])
    
    # Check whether processing was successful, raise error when not
    finish_job(job)

    logging.info("************* ARM processing complete *************")

def finish_job(job : Job) -> None:
    """Validate tracks and notify when ARM processing is complete."""

    # move to __main__ ?
    _job_notificaton(job, f"{job.title} {constants.PROCESS_COMPLETE}")

def validate_tracks(job : Job) -> bool:
    """Validate that all non-skipped tracks were successfully ripped."""

    tracks = job.tracks.all()
    failed_tracks = [
        track for track in tracks
        if not track.ripped and track.status != TrackState.TRACK_SKIPPED
    ]

    if failed_tracks:
        failed_numbers = [track.track_number for track in failed_tracks]
        message = f"Tracks failed to rip: {', '.join(map(str, failed_numbers))}"
        logging.error(message)
        return False

    return True

def start_transcode(job : Job, rip_info : dict, logfile : str, raw_in_path : str, transcode_out_path : str, protection : bool) -> None:
    """
    This checks if transcoding is enabled for the job and then passes it off to the correct
    transcoding function, first if handbrake or ffmpegshould be used, then how it should be ripped\n
    :param raw_in_path: HandBrake in path (makeMKV_out_path|/dev/sr0)
    :param transcode_out_path: Path HandBrake should put the files (transcode_path)
    :param job: Current job
    :param logfile: Current logfile
    :param protection: If disc has 99 track protection
    :return: None
    """
    # Update db with transcoding status
    _job_update_status(job, JobState.TRANSCODE_ACTIVE)

    finished : bool = False
    
    transcoders = {
        "ffmpeg": {
            "mkv"           : ffmpeg.ffmpeg_mkv,
            "main_feature"  : ffmpeg.ffmpeg_main_feature,       # source: disc or backup
            "all"           : ffmpeg.ffmpeg_all,                # source: disc or backup
        },
        "handbrake": {
            "mkv"           : handbrake.handbrake_mkv,
            "main_feature"  : handbrake.handbrake_main_feature, # source: disc or backup
            "all"           : handbrake.handbrake_all,          # source: disc or backup
        },
    }
    transcoder_type = "ffmpeg" if job.config.USE_FFMPEG else "handbrake"
    transcoder = transcoders[transcoder_type]

    # Select the transcoding method:
    # "mkv"             - Process individual MKV files ripped by MakeMKV.
    # "main_feature"    - Transcode only the main feature from a disc or backup.
    # "all"             - Transcode all eligible titles from a disc or backup.
    method = rip_info["transcode"]

    logging.info(f"************* Starting Transcode With {transcoder_type.upper()} *************")
    logging.debug(f"{transcoder_type}_{method}: {raw_in_path}, {transcode_out_path}, {logfile}")

    # dispatch
    transcoder[method](raw_in_path, transcode_out_path, logfile, job)
    logging.info(f"************* Finished Transcode With {transcoder_type.upper()} *************")
    
    finished = True
    db.session.commit()

    if finished:
        if job.config.NOTIFY_TRANSCODE:
            _job_notificaton(job, f"{job.title} {constants.TRANSCODE_COMPLETE}")

    else:
        logging.info("Invalid transcoding option selected. Skipping transcode."
                     "Set USE_FFMPEG with valid boolean value fix error")

        if job.config.NOTIFY_TRANSCODE:
            _job_notificaton(job, f"{job.title} {constants.TRANSCODE_OPTION_FAILED}")

def move_files_post(transcode_out_path : str, job : Job) -> bool:
    """
    Logic for moving files post transcoding\n
    if series move all to 1 folder\n
    if movie check what source we got them from, for MakeMKV use skip_transcode_movie, so we can check filesize\n
    :param transcode_out_path: This should either be the RAW_PATH from MakeMKV, /dev/srX or TRANSCODE_PATH
    :param job: current job
    :return bool: True only when at least one ripped track exists and every required move succeeds
    """
    # filter by 'ripped=True', since MakeMKV and the Transcoding stages both set this ..
    all_tracks: list[Track] = job.tracks.filter_by(ripped=True).all() # skip_transcode_movie() needs all, to match to a file

    # prefiltered, used in this method 
    tracks: list[Track] = [track for track in all_tracks if track.status != TrackState.TRACK_MERGED]

    all_moved = False

    if not tracks or any(not track.filename or not track.filename.strip() for track in tracks):
        logging.error("No complete set of ripped filenames is available; keeping source files")
        return all_moved

    all_moved = True

    # set track status to waiting
    for track in tracks:
        track.status = TrackState.TRACK_WAITING
    db.session.commit()

    if job.video_type == "series":
        for track in tracks:
            all_moved &= utils.move_files(transcode_out_path, track.filename, job, False, track)
        return all_moved

    if len(tracks) == 1:
        return utils.move_files(transcode_out_path, tracks[0].filename, job, True, track)

    for track in tracks:
        if track.source == "MakeMKV":
            # MakeMKV's main-feature flag is unreliable for multi-title movies.
            files = os.listdir(transcode_out_path)
            all_moved &= skip_transcode_movie(files, job, transcode_out_path, all_tracks)
            break
        all_moved &= utils.move_files(transcode_out_path, track.filename, job, track.main_feature, track)

    return all_moved

def __match_file_to_track( file : str, tracks : list[Track] ) -> Optional[Track]:
    track = next((t for t in tracks if t.filename == file or t.orig_filename == file), None)

    if track is not None:
        logging.info(f"found matching track for file: {file} track: [{track.track_id}] - {track.filename}")

    return track

def skip_transcode_movie(files : list[str], job : Job, raw_path : str, tracks : list[Track] ) -> bool:
    """
    Only runs if the job is a movie.
    Move the main feature into the main folder and everything else into extras.
    If MAINFEATURE is enabled, skip moving everything except the main feature.

    :param files: os.listdir(RAW_PATH)
    :param job: Current job
    :param raw_path: RAW_PATH of ripped MKV files (mkvoutpath)
    :param tracks: Tracks associated with the current job
    :return bool: False if any file could not be moved
    """
    
    if not files:
        logging.error(f"No files found in {raw_path}. Nothing to move; keeping source files.")
        return False

    # finding largest file happens after ripping completes/confirms now
    if not any(track.main_feature for track in tracks):
        logging.error(f"Unable to determine main feature for job #{job.job_id}.")
        return False

    # use old find largest file method: 
    # largest_file_name = utils.find_largest_file(files, raw_path)

    # if not largest_file_name:
    #     logging.error(f"Unable to determine largest file in {raw_path}.")
    #     return False

    # logging.debug(f"Videotype: {job.video_type}")
    # logging.debug("Finding largest file")
    # logging.debug(f"Largest file is: {largest_file_name}")

    # temp_path = os.path.join(raw_path, largest_file_name)
    # if os.stat(temp_path).st_size <= 1:  # sanity check for filesize
    #     logging.info(f"{raw_path} is empty or very small size. - Folder size: {os.stat(temp_path).st_size}")
    
    all_moved = True
    for file in files:
        # try to match it to a track
        track : Track = __match_file_to_track(file, tracks)

        # Skip merged tracks
        if track and track.status == TrackState.TRACK_MERGED:
            continue

        # move largest file into main folder
        # if file == largest_file_name:
        #     all_moved &= utils.move_files(raw_path, file, job, True, track)
        if track and track.main_feature:
            all_moved &= utils.move_files(raw_path, file, job, True, track)

        # move others into extras folder
        else:
            # If mainfeature is enabled - skip to the next file
            if job.config.MAINFEATURE:
                logging.info(f"MAINFEATURE IS {job.config.MAINFEATURE} - Skipping move of {file}")
                continue

            # Other/extras
            if str(job.config.EXTRAS_SUB).lower() != "none":
                all_moved &= utils.move_files(raw_path, file, job, False, track)

            else:
                logging.info(f"Not moving extra: \"{file}\" - Sub folder is not set or named incorrectly")

    return all_moved
