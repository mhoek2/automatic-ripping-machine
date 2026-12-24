#!/usr/bin/env python3
"""FFMPEG processing of dvd/blu-ray"""

import os
import logging
import subprocess
import shlex
from time import sleep
from datetime import datetime

import arm.config.config as cfg
from arm.ripper import utils
from arm.ui import app, db  # noqa E402
from arm.models.job import Job, JobState
from arm.models.track import Track, TrackState
from arm.ripper.utils import notify

def set_merge_group_status(job: Job, group: dict, status: str, progress: int) -> None:
    studio_meta = dict(job.studio_meta or {})
    groups = [dict(g) for g in studio_meta.get("merge_groups", [])]

    for item in groups:
        if item.get("id") == group.get("id"):
            item["status"] = status
            item["progress"] = progress
            group.update(item)
            break

    studio_meta["merge_groups"] = groups

    logging.debug(f"Merge group [{group.get('id')}]: status={status}, progress={progress}%")
    utils.database_updater({"studio_meta": studio_meta}, job)

def studio_wait(job : Job) -> bool:
    user_ready = False
    wait_time: int = 30

    title = "Studio Mode Activated!"
    message = f"You can now edit post rip"
    notify(job, title, message)

    # Wait for the user to set the files and then start
    title = "Waiting for input on job!"
    for i in range(wait_time, 0, -1):
        # Wait for a minute
        sleep(60)

        # Refresh job data
        db.session.refresh(job)
        logging.debug(f"Wait time logging: [{i}] mins - Ready: [{job.studio_start}]")

        # Check the job state (true once ready)
        if job.studio_start:
            user_ready = True
            title = "The Wait is Over"
            message = "Thanks for not forgetting me, I am now processing your job."
            notify(job, title, message)
            break
        else:
            # If nothing has happened, remind the user every 5 minutes
            if i % 5 == 0 and i != wait_time:
                body = f"Don't forget me, I need your help to continue doing ARM things!. You have {i} minutes."
                notify(job, title, body)

            if i == 1:
                body = "ARM is about to cancel this job!!! You have less than 1 minute left!"
                notify(job, title, body)

    return user_ready

def create_merge_cmd(tracks: list[Track], src_path: str, temp_path: str) -> tuple[list[str], str]:
    concat_file = temp_path + ".txt"

    with open(concat_file, "w") as file:
        for track in tracks:
            filepath = os.path.abspath(os.path.join(src_path, track.filename))
            filepath = filepath.replace("\\", "\\\\").replace("'", "'\\''")
            file.write(f"file '{filepath}'\n")

    cmd = shlex.split(cfg.arm_config["FFMPEG_CLI"]) + [
        "-y",
        "-f", "concat",
        "-safe", "0",
        "-i", concat_file,
        "-map", "0",
        "-c", "copy",
        "-progress", "pipe:1",
        "-nostats",
        temp_path
    ]

    return cmd, concat_file

def run_merge_cmd(cmd: list[str], job: Job, total_duration: float, group : dict) -> None:
    total_duration_us = int(total_duration * 1_000_000)
    last_progress = -1

    process = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        universal_newlines=True,
        bufsize=1
    )

    for line in process.stdout:  # type: ignore
        if line.startswith("out_time_us="):
            try:
                out_time_us = int(line.split("=", 1)[1])
                percentage = max(0, min(100, (out_time_us / total_duration_us) * 100))
                percentage = int(percentage)
                
                if percentage != last_progress:
                    logging.info(f"Studio progress for group {group.get('id')}  {percentage}%")
                    
                    job.operation_stage = "Merging tracks using FFmpeg"
                    job.operation_progress = percentage
                    set_merge_group_status(job, group, "merging", percentage)
                    last_progress = percentage

            except (ValueError, ZeroDivisionError):
                pass
        elif logging.getLogger().isEnabledFor(logging.DEBUG):
            logging.debug(line.strip())

    process.wait()

    if process.returncode != 0:
        raise subprocess.CalledProcessError(process.returncode, cmd)
    
def start_merge_group(job: Job, tracks: list[Track], src_path: str, group: dict, 
                      group_number: int, total_groups: int) -> None:
    main_track = next((track for track in tracks if track.main_feature), tracks[0])
    main_file = os.path.join(src_path, main_track.filename)
    temp_file = main_file + ".merge.mkv"
    
    cmd, concat_file = create_merge_cmd(tracks, src_path, temp_file)

    try:
        total_duration = sum(float(track.length or 0) for track in tracks)

        logging.info(f"Merging {len(tracks)} tracks into {main_track.filename}")
         
        run_merge_cmd(cmd, job, total_duration, group)

        # Replace mainfeature OR first track with merged output
        os.replace(temp_file, main_file)

        main_track.status = TrackState.TRACK_TRANSCODED
        main_track.length = total_duration
        main_track.set_makemkv_filesize(src_path)
        main_track.set_transcode_progress(100)

        # skip these now in transcoding and moving
        for track in tracks:
            if track.track_id == main_track.track_id:
                continue
            track.status = TrackState.TRACK_MERGED

        db.session.commit()
    except:
        # error handling not implemented yet.
        logging.exception(f"Failed to merge group [{group.get('id')}]")
        set_merge_group_status(job, group, "fail", 0)
    else:
        set_merge_group_status(job, group, "merged", 100)

    finally:
        for path in (temp_file, concat_file):
            if os.path.exists(path):
                os.remove(path)

def process_merge_groups(job: Job, src_path : str) -> None:
    groups : list[dict] = (job.studio_meta or {}).get("merge_groups", [])
    tracks : dict[str, Track] = {str(track.track_id): track for track in job.tracks}
    
    for group_number, group in enumerate(groups, 1):
        group_id = group.get('id')
        group_tracks : list[Track] = [
            tracks[str(track_id)] 
                for track_id in group.get("tracks", []) if str(track_id) in tracks
        ]
        num_tracks = len(group_tracks)
  
        if num_tracks <= 1:
            logging.info(f"Skip merge group [{group_id}], number of tracks to merge: {num_tracks}")
            set_merge_group_status(job, group, "skipped", 0)
            continue

        logging.info(f"Processing merge group [{group_id}] with {num_tracks} tracks")

        start_merge_group(job, group_tracks, src_path, group, group_number, len(groups))

def start_studio_mode(job : Job, rip_info : dict, logfile : str, src_path : str) -> None:
    if not rip_info["studio"]:
        return

    logging.info("************* Studio mode waiting for input *************") 
    tracks: list[Track] = job.tracks.filter_by(ripped=True).all()

    if len(tracks) <= 1:
        logging.info("Studio mode: Nothing to merge (0 or 1 track)")
        return

    job.status      = JobState.STUDIO
    job.stop_time   = datetime.now()
    db.session.commit()

    if studio_wait(job): 
        logging.info("************* Studio mode started *************")
        job.stop_time           = None
        job.operation_stage     = ""
        job.operation_progress  = 0

        studio_meta = dict(job.studio_meta or {})
        studio_meta["merge_groups"] = [
            {**group, "status": "waiting", "progress": -1}
            for group in studio_meta.get("merge_groups", [])
        ]
        job.studio_meta = studio_meta
        db.session.commit()

        # merge track feature
        process_merge_groups(job, src_path)

    else:
        # Notify user: no action was taken
        title   = "Studio mode received no input"
        message = "Continue job without changes"
        notify(job, title, message)
    
    # reset job states
    job.stop_time           = None
    job.operation_stage     = ""
    job.operation_progress  = 0
    db.session.commit()

    logging.info("************* Studio mode completed *************")