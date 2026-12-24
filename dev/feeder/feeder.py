#!/usr/bin/env python3
import os
import random
import sys
import time
import json
from datetime import datetime, timedelta
from pathlib import Path
import logging
import subprocess

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from sqlalchemy.orm import class_mapper

import arm.config.config as cfg
from arm.ui import app, db, constants
from arm.models.job import Job, JobState, JobStateGroup
from arm.models.track import Track, TrackState
from arm.models.system_drives import SystemDrives, CDS
from arm.models.config import Config
from arm.ripper.makemkv import manual_trackselect_wait, progress_log
from arm.ripper import utils, makemkv, arm_ripper, logger, studio

import re
from time import strftime

from movies import MOVIES

class Feeder:
    SIMULATION_STAGES = [
        {"state": JobState.IDLE,                    "name": "Initializing / Identifying", "weight": 0.1,  "function": "stage_initializing"},
        {"state": JobState.MANUAL_WAIT_STARTED,     "name": "Waiting Manual Meta",        "weight": 0.1,  "function": "stage_manual_meta_wait"},
        {"state": JobState.VIDEO_INFO,              "name": "Reading Disc Info",          "weight": 0.2,  "function": "stage_reading_disc_info"},
        {"state": JobState.VIDEO_RIPPING,           "name": "Ripping with MakeMKV",       "weight": 0.75, "function": "stage_ripping"},
        {"state": JobState.TRANSCODE_WAITING,       "name": "Waiting for Transcoding",    "weight": 0.05, "function": "stage_transcode_waiting"},
        {"state": JobState.TRANSCODE_ACTIVE,        "name": "Transcoding with HandBrake", "weight": 0.2,  "function": "stage_transcoding"},
        {"state": JobState.STUDIO,                  "name": "Studio",                     "weight": 0.5,  "function": "stage_studio"},
        {"state": JobState.POSTPROCESSING_MOVING,   "name": "Moving Files & Finishing",   "weight": 0.1,  "function": "stage_postprocessing"},
    ]

    FEEDER_SCENARIOS = {
        "clear"             : None,
        "simulate"          : None,
        "completed"         : JobState.SUCCESS,
        "success"           : JobState.SUCCESS,
        "fail"              : JobState.FAILURE,
        "active"            : JobState.IDLE,
        "waiting"           : JobState.MANUAL_WAIT_STARTED,
        "ripping"           : JobState.VIDEO_RIPPING,
        "info"              : JobState.VIDEO_INFO,
        "transcoding"       : JobState.TRANSCODE_ACTIVE,
        "waiting_transcode" : JobState.TRANSCODE_WAITING,
        "moving"            : JobState.POSTPROCESSING_MOVING,
    }

    TRACK_MKV_COLOR = ("white", "red", "green", "blue", "yellow")

    def __init__( self ) -> None:
        self.data = json.loads(sys.argv[1]) if len(sys.argv) > 1 else {}
        
        self.command        = self.data.get("action", "completed")
        self.drive_mount    = self.data.get("drive", -1)
        self.drive_mode     = self.data.get("drive_mode", False)

        self.rip_info       = None
        
        if self.command not in self.FEEDER_SCENARIOS:
            raise SystemExit(f"Unknown scenario: {self.command}\nUse: {', '.join(self.FEEDER_SCENARIOS)}")
        
        if self.command == "simulate" and self.drive_mount == -1:
            raise SystemExit(f"Invalid drive: {self.drive_mount} - command: {self.command}")
  
        self.run()  

    def _job_notificaton(self, job : Job, message : str) -> None:
        utils.notify(job, constants.NOTIFY_TITLE, message)

    def __make_tracks(self) -> list[Track]:
        tracks : list[Track] = []
        
        for index, item in enumerate(self.movie["tracks"], start=1):
            filename = utils.clean_for_filename(item['title'])
            filename = f"{filename}.mkv"

            track = Track(
                self.job.job_id,
                str(index),
                item["runtime"],
                "16:9",
                23.976,
                item["main_feature"],
                makemkv.SOURCE,
                item["title"],
                filename,
                chapters=item["chapters"],
                filesize=item["filesize"],
            )
            track.orig_filename = filename
            track.new_filename = filename
            track.error = None
            tracks.append(track)
            
        return tracks

    def __makemkv_progress_log(self, job: Job) -> str:
        progress_path = Path(progress_log(job))
        progress_path.parent.mkdir(parents=True, exist_ok=True)
        progress_path.write_text("", encoding="utf-8")
        return str(progress_path)

    def __append_makemkv_progress(self, current : int, total : int = 1000, maximum : int = 1000) -> None:
        with open(self.progress_path, "a", encoding="utf-8") as log_file:
            log_file.write(f"PRGV:{current},{total},{maximum}\n")

    # stages
    def stage_initializing(self, duration : float ) -> None:
        logging.info("ARM: Starting title identification")
        logging.info("ARM: Title identification completed")
        
        time.sleep(duration)

    def stage_manual_meta_wait(self, duration : float ) -> None:  
        if self.job.config.MANUAL_WAIT:
            logging.info(f"Waiting {self.job.config.MANUAL_WAIT_TIME} seconds for manual override.")

            utils.check_for_meta_wait(self.job)

        # skip this step
        else:
            logging.info(f"MANUAL_WAIT disabled")

    def stage_reading_disc_info(self, duration : float ) -> None:
        self.rip_info = arm_ripper.detect_visual_media_rip_method(self.job, protection=False)
        arm_ripper.log_visual_media_rip_method(self.job, self.rip_info)

        time.sleep(3.0)
        
        self.tracks : list[Track] = self.__make_tracks()
        db.session.add_all(self.tracks)
        db.session.commit()
        
        logging.info("ARM: Reading disc information")
        logging.info(f"ARM: Found {len(self.tracks)} titles on disc")

        time.sleep(duration)

    def __process_tracks(self, duration : float ) -> None:
        logging.info("MakeMKV: Starting disc rip")
        self.__append_makemkv_progress(-1)
        logging.info("MakeMKV: Ripping main feature")

        for track in self.tracks:
            # auto-mode marks all tracks to process first.
            if not self.job.manual_mode:
                track.process = True

                # makemkv uses minlength flags, simulate this:
                if track.length < int(self.job.config.MINLENGTH):
                    logging.info(f"Track #{track.track_number} of {self.job.no_of_titles - 1}. Length ({track.length}) is less than minimum length ({self.job.config.MINLENGTH}). Skipping.")
                    track.process = False

            if not track.process:
                track.status = TrackState.TRACK_SKIPPED    
        db.session.commit()

        track_duration = duration / len(self.tracks) 

        for index, track in enumerate(self.tracks):
            logging.info(f"[{datetime.now().strftime('%H:%M:%S')}] Start rip for track: #{track.track_number} - {track.basename}")

            if not track.process:
                continue

            track.status = TrackState.TRACK_RIPPING
            track.set_makemkv_progress(0)
            db.session.commit()

            filename = os.path.join(self.rawpath, track.filename)
            bitrate = 8 * 1024 * 1024  # 8 Mbps
            color = self.TRACK_MKV_COLOR[index % len(self.TRACK_MKV_COLOR)]

            cmd = ["/usr/bin/ffmpeg", "-y", "-re", "-f", "lavfi", "-i", f"color=c={color}:s=1920x1080:r=25",
                "-t", str(track_duration), "-b:v", str(bitrate), "-pix_fmt", "yuv420p",
                "-progress", "pipe:1", "-nostats", "-f", "matroska", filename]

            process = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)

            for line in process.stdout:
                if line.startswith("out_time_us="):
                    elapsed = int(line.split("=")[1]) / 1_000_000
                    progress = min(100, int(elapsed / track_duration * 100))

                    self.__append_makemkv_progress(progress * 10)
                    logging.info(f"MakeMKV: Ripping progress {progress}%")
                    track.set_makemkv_progress(progress)
                    track.set_makemkv_filesize(self.rawpath)
                    self.job.operation_progress = progress
                    db.session.commit()

            process.wait()

            if process.returncode != 0:
                logging.error(f"FFmpeg failed to generate fake track: {filename}")
                track.status = TrackState.TRACK_FAILURE
                db.session.commit()
                continue

            logging.info("MakeMKV: rip completed")
            #track.filesize = os.path.getsize(filename)
            track.ripped = True
            track.status = TrackState.TRACK_RIPPED
            track.set_makemkv_progress(100)
            track.set_makemkv_filesize(self.rawpath)
            self.job.operation_progress = 100
            db.session.commit()

        if self.config.NOTIFY_RIP:
            self._job_notificaton(self.job, f"{self.job.title} {constants.RIPPING_COMPLETE}")

    def stage_ripping(self, duration : float ) -> None:        
        if self.rip_info["ripper"] == "makemkv":
            logging.info("************* Ripping disc with MakeMKV (simulate) *************")
            self.makemkv_out_path   = self.rawpath # usually captured by makemkv
            self.transcode_in_path  = self.makemkv_out_path

        # mimics: arm.ripper.makemkv.process_manual_tracks()
        if self.job.manual_mode:
            logging.info(f"[{datetime.now().strftime('%H:%M:%S')}] Use manual mode")
            
            # Stop/hold job and set status to waiting
            self.job.status = JobState.VIDEO_WAITING
            self.job.stop_time = datetime.now()
            db.session.commit()

            # Process Tracks
            # Notify user: tracks are ready and wait for 30 minutes
            if manual_trackselect_wait(self.job): 
                # Response from user provided, process requested tracks
                self.job.status = JobState.VIDEO_RIPPING
                self.job.stop_time = None # reset
                db.session.commit()

                self.__process_tracks(duration)
            else:
                title = "ARM is Sad - Job Abandoned"
                message = "You left me alone in the cold and dark, I forgot who I was. Your job has been abandoned."
                utils.notify(self.job, title, message)
        
        # auto mode
        else:
            self.__process_tracks(duration)

        # Re-evaluate the processing plan in case settings changed
        self.rip_info = arm_ripper.update_visual_media_rip_method(self.job, self.rip_info, protection=False)

    def stage_transcode_waiting(self, duration : float ) -> None:
        logging.info("ARM: Waiting for transcoding slot")

        time.sleep(duration)

    def stage_transcoding(self, duration : float ) -> None:
        if self.rip_info["transcode"] is not None:
            arm_ripper.start_transcode(self.job, self.rip_info, self.log_file, self.transcode_in_path, self.transcode_out_path, protection=False)
        else:
            # If ripped with MakeMKV remove the 'out' folder and set the raw as the output
            if self.rip_info["ripper"] == "makemkv":
                logging.info("Transcoding is disabled and MakeMKV was used; keeping raw output")
                utils.delete_job_files([self.transcode_out_path])
                self.transcode_out_path = self.transcode_in_path

        time.sleep(duration)
 
    def stage_studio(self, duration : float) -> None:        
        # studio mode. Eg, allowing to merge tracks post rip/transcode
        studio.start_studio_mode(self.job, self.rip_info, self.log_file, self.transcode_out_path)

    def stage_postprocessing(self, duration : float ) -> None:
        # If ripped with MakeMKV remove the 'out' folder and set the raw as the output
        if self.rip_info["transcode"] is None and self.rip_info["ripper"] == "makemkv":
            logging.info("Transcoding disabled and MakeMKV was used; keeping raw output")
            utils.delete_job_files([self.transcode_out_path])
            self.transcode_out_path = self.transcode_in_path

        # Update final path if user has set a custom/manual title
        logging.info(f"Job title status: [{self.job.title_manual}]")
        if self.job.title_manual:
            # Remove the old final dir
            utils.delete_job_files([self.final_directory])
            job_title = utils.fix_job_title(self.job)
            self.final_directory = os.path.join(self.job.config.COMPLETED_PATH, self.type_sub_folder, job_title)
            # Update the job.path with the final directory
            utils.database_updater({'path': self.final_directory}, self.job)

        # Validate 'to process' tracks before moving and finishing
        if not arm_ripper.validate_tracks(self.job):
            raise utils.RipperException("Track validation failed")

        # Move to final folder
        all_moved = arm_ripper.move_files_post(self.transcode_out_path, self.job)

        # Movie the movie poster if we have one - no longer needed, now handled by save_movie_poster   
        utils.move_movie_poster(self.final_directory, self.transcode_out_path)

        # Scan Emby if arm.yaml requires it
        # utils.scan_emby()

        # Set permissions if arm.yaml requires it
        utils.set_permissions(self.final_directory)

        if not all_moved:
            # Don't delete the raw/transcode files, they may be the only copy of what wasn't moved
            raise utils.RipperException(f"Some files could not be moved to '{self.final_directory}'. "
                                        f"Raw files are kept")

        # when job finished successfully, and if enabled in arm.yaml, remove the job files. 
        utils.delete_job_files([
            self.transcode_in_path, 
            self.transcode_out_path, 
            self.makemkv_out_path
        ])

        logging.info("************* ARM processing complete *************")

    # setup
    def make_drive(self, drive_mount_id : int) -> SystemDrives:
        drive = SystemDrives()
        drive.serial_id = f"MOCK-MATSHITA-SR{drive_mount_id}"
        drive.maker = "Mock"
        drive.model = "Virtual Blu-ray Drive"
        drive.serial = f"SR{drive_mount_id}-0001"
        drive.connection = "ata"
        drive.read_cd = True
        drive.read_dvd = True
        drive.read_bd = True
        drive.mount = f"/dev/sr{drive_mount_id}"
        drive.firmware = "1.00"
        drive.location = f"Mock Drive {{drive_mount_id}}"
        drive.stale = False
        drive.mdisc = 1
        drive.tray = CDS.DISC_OK
        drive.name = "Mock Blu-ray Drive"
        drive.description = "ARM development virtual drive"
        drive.drive_mode = self.drive_mode
        return drive

    def make_config(self, job : Job) -> Config:
        values = {
            "VIDEOTYPE": "movie",
            "MINLENGTH": "600",
            "MAXLENGTH": "0",
            "RIPMETHOD": "mkv",
            "RAW_PATH": "/home/arm/raw",
            "TRANSCODE_PATH": "/home/arm/transcode",
            "COMPLETED_PATH": "/home/arm/completed",
            "SKIP_TRANSCODE": True,
            "GET_VIDEO_TITLE": False,
            "MAINFEATURE": True,
            "DEST_EXT": ".mkv",
        }
        
        # custom config
        #return Config(values, self.job.job_id)

        # dev/config/arm.yaml
        return Config(cfg.arm_config, job.job_id)

    def make_job(self) -> Job:
        # Bypass ARM's Job.__init__() because it probes real hardware.
        # class_manager.new_instance() still creates a properly
        # SQLAlchemy-instrumented instance.
        job : Job = class_mapper(Job).class_manager.new_instance()
        job.get_pid(); # set pid and hash

        logging.info(f"Starting job thread with pid: {job.pid} - {job.pid_hash}")

        now = datetime.now()
        finished = self.status in (
            JobState.SUCCESS,
            JobState.FAILURE,
        )

        job.arm_version = "dev"
        job.crc_id = f"MOCK-{self.movie['imdb_id']}"
        job.start_time = now# - timedelta(minutes=42)
        #job.stop_time = now if finished else None
        #job.job_length = "00:42:00"

        job.status = self.status
        job.stage = str(round(time.time() * 100))

        job.no_of_titles = 3
        job.title = self.movie["title"]
        job.title_auto = self.movie["title"]
        job.title_manual = None

        job.year = self.movie["year"]
        job.year_auto = self.movie["year"]
        job.year_manual = None

        job.video_type = "movie"
        job.video_type_auto = "movie"
        job.video_type_manual = None

        job.imdb_id = self.movie["imdb_id"]
        job.imdb_id_auto = self.movie["imdb_id"]
        job.imdb_id_manual = None

        job.poster_url = self.movie["poster_url"]
        job.poster_url_auto = self.movie["poster_url"]
        job.poster_url_manual = None

        job.devpath = self.drive.mount
        job.mountpoint = f"/mnt/{self.drive.mount}"

        job.hasnicetitle = True
        job.errors = "Mock ripping error" if self.status == JobState.FAILURE else None
        job.disctype = "dvd"
        job.label = utils.clean_for_filename(self.movie['title'])
        job.path = ""

        job.ejected = self.status == JobState.SUCCESS
        job.updated = False
        job.is_iso = False
        job.manual_start = False
        job.manual_mode = False if self.drive.drive_mode == "auto" else True

        return job

    def clear(self) -> None:
        db.session.query(Track).delete()
        db.session.query(Config).delete()
        db.session.query(Job).delete()
        db.session.query(SystemDrives).delete()
        db.session.commit()

    def __create_job_paths(self, job : Job) -> None:
        job_title       = utils.fix_job_title(job)

        self.type_sub_folder = utils.convert_job_type(job.video_type)
        self.have_dupes = utils.job_dupe_check(job)

        self.rawpath            = makemkv.setup_rawpath(job, os.path.join(str(job.config.RAW_PATH), str(job_title)))

        self.transcode_out_path = os.path.join(job.config.TRANSCODE_PATH, self.type_sub_folder, job_title)
        self.final_directory    = os.path.join(job.config.COMPLETED_PATH, self.type_sub_folder, job_title)
        self.transcode_out_path = utils.check_for_dupe_folder(self.have_dupes, self.transcode_out_path, job)
        self.final_directory    = utils.check_for_dupe_folder(self.have_dupes, self.final_directory, job) 

        # Update the job.path with the final directory
        utils.database_updater({'path': self.final_directory}, job)

        self.makemkv_out_path = None
        self.transcode_in_path = str(job.devpath)

        logging.info(f"""
            {'Variable':<22} | Value
            {'-' * 22}-+----------------------------------------
            {'raw_path':<22} | {self.rawpath}
            {'transcode_out_path':<22} | {self.transcode_out_path}
            {'final_directory':<22} | {self.final_directory}
            {'makemkv_out_path':<22} | {self.makemkv_out_path}
            {'transcode_in_path':<22} | {self.transcode_in_path}
        """)

    def populate(self) -> str:
        self.movie = random.choice(MOVIES)
        
        self.drive = self.make_drive(random.randint(100, 10000))
        self.drive.job_id_previous = None
        self.drive_mount = self.drive.mount
        db.session.add(self.drive)
        db.session.flush()

        job = self.make_job()
        job.logfile = self.log_file = logger.setup_job_log(job)
        utils.database_adder(job)
        # Sleep to lower chances of db locked - unlikely to be needed
        time.sleep(1)

        self.drive.job_id_current = job.job_id

        self.config = self.make_config( job )
        utils.database_adder(self.config)

        self.__create_job_paths(job)

        self.progress_path = self.__makemkv_progress_log(job)

        logging.info(f"Created job {job.job_id}: {self.movie['title']} [{job.status}]")
        logging.info(f"IMDb: {self.movie['imdb_id']}")
        logging.info(f"Drive: {self.drive.mount} (tray: {self.drive.tray.name})")
        logging.info(f"Logfile: {self.log_file}")

    # simulate
    def __finish_simulation_success( self ) -> None:
        self.job.status = JobState.SUCCESS
        self.job.ejected = True
        self.drive.tray = CDS.DISC_OK

        self.job.operation_stage = ""
        self.job.operation_progress = 0

        self._job_notificaton(self.job, f"{self.job.title} {constants.PROCESS_COMPLETE}")

        db.session.commit()

    def __finish_simulation_failure( self, error : str ) -> None:
        self.job.status = JobState.FAILURE
        self.job.errors = str(error)
        self.drive.tray = CDS.ERROR

        self.job.operation_stage = ""
        self.job.operation_progress = 0

        self._job_notificaton(self.job,
                        f" {self.job.title} processing completed with errors. "
                        f"Title(s) {self.job.errors} failed to complete. "
            )

        db.session.commit()

    def __finish_simulation(self, final_outcome : str) -> None:
        pass

    def run_simulation(self, 
                       total_duration_seconds : int, 
                       final_outcome : str = JobState.SUCCESS, 
                       target_state : str = None) -> None:
        drive = SystemDrives.query.filter_by(
            mount=self.drive_mount
        ).first()

        if not drive or not drive.job_id_current:
            logging.critical("No active job found in the mock drive. Run your feeder populate script first!")

        # fetch job from drive
        self.drive = drive

        logging.info(f"[{datetime.now().strftime('%H:%M:%S')}] Starting simulation for: {self.job.title} [{total_duration_seconds}s total duration]")
        
        for stage in self.SIMULATION_STAGES:                
            self.job.status = stage["state"]
            self.job.operation_stage = stage["name"]
            self.job.operation_progress = 0

            db.session.commit()
            logging.info(f"[{datetime.now().strftime('%H:%M:%S')}] State -> {stage['name']}")

            duration = total_duration_seconds * stage["weight"]
            # call stage function
            getattr(self, stage["function"])(duration)
            
            if target_state == stage["state"]:
                logging.info(f"Simulation stopped at requested state: {stage['state']}")
                return

        # only finishes when all SIMULATION_STAGES pass
        self.__finish_simulation(final_outcome)

    def run( self ):
          with app.app_context():
            if self.command == "clear":
                self.clear()
                logging.info("Database cleared.")
                return

            # create job and simulate till requested state
            target_state            = self.FEEDER_SCENARIOS[self.command]
            self.status             = JobState.IDLE
            self.populate()
            
            final_outcome           = JobState.FAILURE if self.command == "fail" else JobState.SUCCESS
            stop_state              = None if self.command in ("success", "completed", "fail") else target_state

            # sanity checks for job
            self.job : Job = db.session.get(Job, self.drive.job_id_current)
            if not self.job:
                logging.info(f"Job ID {self.drive.job_id_current} not found.")
                return
            
            self.config = Config.query.filter_by(job_id=self.job.job_id).first()
    
            try:
                self.run_simulation(30, final_outcome, stop_state)   

            except Exception as error:
                logging.critical("A fatal error has occurred and ARM is exiting.")

                print_stacktrace = (
                    logging.getLogger().getEffectiveLevel() == logging.DEBUG
                    or not isinstance(error, utils.RipperException)
                )
                logging.critical(error, exc_info=(error if print_stacktrace else None),)

                if self.job:
                    self.__finish_simulation_failure(error)
            else:
                if self.job:
                    if final_outcome == JobState.SUCCESS:
                        self.__finish_simulation_success()
            
                    elif final_outcome == JobState.FAILURE:
                        self.__finish_simulation_failure("Mock simulation planned failure")
            
                    self.drive.release_current_job()

            finally:  
                # time - logic: arm/ripper/main.py
                if self.job:
                    self.job.stop_time = datetime.now()
                    if self.job.start_time:
                        job_length = self.job.stop_time - self.job.start_time
                        minutes, seconds = divmod(job_length.seconds + job_length.days * 86400, 60)
                        hours, minutes = divmod(minutes, 60)
                        self.job.job_length = f'{hours:d}:{minutes:02d}:{seconds:02d}'
                    else:
                        self.job.job_length = "0:00:00"
                    db.session.commit()

                logging.info(f"[{datetime.now().strftime('%H:%M:%S')}] Simulation finished with status: {self.job.status}")

if __name__ == "__main__":
    Feeder()
