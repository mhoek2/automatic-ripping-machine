"""
Basic json api for access to A.R.M UI
Also used to connect to both omdb and tmdb
"""
import contextlib
import os
import subprocess
import re
import html
from collections import deque
from pathlib import Path
import datetime
import psutil
from flask import request, jsonify
from time import time, strftime, gmtime
from typing import Optional

import arm.config.config as cfg
from arm.models.config import Config
from arm.models.job import Job, JobState
from arm.models.notifications import Notifications
from arm.models.track import Track, TrackState, TrackTranscodeMeta
from arm.ui import app, db
from arm.ui.forms import ChangeParamsForm
from arm.ui.utils import arm_db_cfg, job_id_validator, database_updater, endpoint_meta
from arm.ui.settings.utils import drive as drive_utils # noqa E402

def get_unseen_notifications():
    """Get all current notifications"""
    all_notification = Notifications.query.filter_by(seen=False)
    notification = [a.get_d() for a in all_notification]
    return notification


def serialize_job_results(jobs : list[Job]):
    """Serialize jobs using the same format as the existing JSON API."""
    from arm.ripper.arm_ripper import detect_visual_media_rip_method, describe_visual_media_rip_method # for now

    job_results = {}

    for i, job in enumerate(jobs):
        result = {}

        tracks: list[Track] = job.tracks.all()
        
        result['tracks'] = [
			{
				'track_id'          : track.track_id,
				'track_number'      : track.track_number,
				'filename'          : track.filename,
				'length'            : track.length,
				'fps'               : track.fps,
				'aspect_ratio'      : track.aspect_ratio,
				'main_feature'      : track.main_feature,
				'status'            : track.status,
				'ripped'            : track.ripped,
				'process'           : track.process,
                'move_progress'     : track.move_progress,
                'makemkv_progress'  : track.makemkv_progress,
                'transcode_progress': track.transcode_progress,
                'transcode_meta'    : track.transcode_meta,
                'filesize': {
                    'expected'      : track.filesize,
                    'makemkv'       : track.makemkv_filesize,
                    'transcoded'    : track.transcode_filesize
                }
			}
			for track in tracks
		]

        rip_info = detect_visual_media_rip_method(job)
        result["rip_info"] = {
            **rip_info,
            "description"   : describe_visual_media_rip_method(job, rip_info)
        }

        result['manual_trackselect_enabled'] = (
            job.manual_mode
            and job.status == JobState.VIDEO_WAITING
            and len(tracks) > 0
            and not job.manual_start
        )

        try:
            result['config'] = job.config.get_d()
        except AttributeError:
            result['config'] = {}
            app.logger.debug("couldn't get config")

        # add job columns to result
        for key, value in job.get_d().items():
            if key != "config":
                result[str(key)] = str(value)

        # TODO: the above casts to str().
        # removing the cast is preferred, but might be breaking.
        # explicitly do not cast studio_meta to str for now ..
        result['studio_meta'] = job.studio_meta

        # parse progress
        job_log = os.path.join(cfg.arm_config['LOGPATH'], str(job.logfile))
        process_logfile(job_log, job, result)

        job_results[i] = result

    return job_results

def get_x_jobs(job_status):
    """Get successful, failed, or active jobs."""
    if job_status == "joblist":
        cutoff = datetime.datetime.now() - datetime.timedelta(hours=3)
        
        jobs = Job.query.filter(
            db.or_(
                ~Job.finished,
                Job.start_time >= cutoff,
            )
        ).all()
    elif JobState(job_status) in JobState.JOB_STATUS_FINISHED:
        jobs = Job.query.filter_by(status=job_status).all()
    else:
        raise ValueError(f"{job_status} is not a valid option")

    job_results = serialize_job_results(jobs)

    return {
        "success"       : bool(jobs),
        "mode"          : job_status,
        "results"       : job_results,
        "arm_name"      : cfg.arm_config['ARM_NAME'],
        "meta"          : endpoint_meta()
    }

def get_jobs_infinite( limit, before ):
    """Get jobs using infinite scroller"""
    query = Job.query

    if before is not None:
        query = query.filter(Job.job_id < before)

    jobs = query.order_by(db.desc(Job.job_id)).limit(limit + 1).all()

    has_more = len(jobs) > limit
    jobs = jobs[:limit]

    return jsonify(
        success         = True,
        results         = serialize_job_results(jobs),
        has_more        = has_more,
        next_cursor     = jobs[-1].job_id if jobs else None,
        meta            = endpoint_meta()
    )

def process_operation_status(job : Job, job_results : dict, track : Optional[Track] = None):
    """Get MakeMKV progress and stage from the database."""
    job_results['progress']         = job.operation_progress or 0
    job_results['progress_round']   = job.operation_progress or 0
    job_results['stage']            = job.operation_stage or "Unknown"
    job_results['eta']              = "Unknown"
    job_results['cur_fps']          = 0.0
    job_results['avg_fps']          = 0.0


    if track is not None and job.status == JobState.TRANSCODE_ACTIVE:
        transcoding_meta : TrackTranscodeMeta = track.get_transcode_meta()

        job_results['eta']      = transcoding_meta.eta
        job_results['cur_fps']  = transcoding_meta.cur_fps
        job_results['avg_fps']  = transcoding_meta.avg_fps


    return job_results

def process_logfile(logfile : str, job : Job, job_results : dict):
    """
        Decide if we need to process HandBrake or MakeMKV
        :param logfile: the logfile for parsing
        :param job: the Job class
        :param job_results: the {} of
        :return: should be dict for the json api
    """
    app.logger.debug(f"Disc Type: {job.disctype}, Status: {job.status}")

    # rework this..

    if job.disctype in {"dvd", "bluray"}:
        if job.status == JobState.VIDEO_INFO:
            return process_operation_status(job, job_results)
        
        elif job.status == JobState.VIDEO_RIPPING:
            return process_operation_status(job, job_results)
        
        elif job.status == JobState.TRANSCODE_ACTIVE:
            track : Optional[Track] = next((t for t in job.tracks if t.status == TrackState.TRACK_TRANSCODING), None)

            if track is None:
                app.logger.debug(f"No actvive transcoding track found for job #{job.job_id}")

            return process_operation_status(job, job_results, track)

        if job.status == JobState.STUDIO:
            return process_operation_status(job, job_results)

    elif job.disctype == "music" and job.status == JobState.AUDIO_RIPPING:
        app.logger.debug("using audio disc")
        return process_audio_logfile(job.logfile, job, job_results)
    
    if job.status == JobState.POSTPROCESSING_MOVING:
        return process_operation_status(job, job_results)

    return job_results


def percentage(part, whole):
    """percent calculator"""
    percent = 100 * float(part) / float(whole)
    return percent

def process_audio_logfile(logfile, job, job_results):
    """
    Process audio disc logs to show current ripping tracks
    :param logfile: will come in as only the bare logfile, no path
    :param job: current job, so we can update the stage
    :param job_results:
    :return:
    """
    # \((track[^[]+)(?!track)
    line = read_all_log_lines(os.path.join(cfg.arm_config["LOGPATH"], logfile))
    for one_line in line:
        job_stage_index = re.search(r"\(track([^[]+)", str(one_line))
        if job_stage_index:
            try:
                current_index = f"Track: {job_stage_index.group(1)}/{job.no_of_titles}"
                job.stage = job_results['stage'] = current_index
                job.eta = calc_process_time(job.start_time, job_stage_index.group(1), job.no_of_titles)
                job.progress = round(percentage(job_stage_index.group(1), job.no_of_titles + 1))
                job.progress_round = round(job.progress)
            except Exception as error:
                app.logger.debug("Error processing abcde logfile. Error dump"
                                 f"-  {error}", exc_info=True)
                job.stage = "Unknown"
                job.eta = "Unknown"
                job.progress = job.progress_round = 0
    return job_results


def calc_process_time(starttime, cur_iter, max_iter):
    """Modified from stackoverflow
    Get a rough estimate of ETA, return formatted String"""
    try:
        time_elapsed = datetime.datetime.now() - starttime
        time_estimated = (time_elapsed.seconds / int(cur_iter)) * int(max_iter)
        finish_time = (starttime + datetime.timedelta(seconds=int(time_estimated)))
        test = finish_time - datetime.datetime.now()
    except TypeError:
        app.logger.error("Failed to calculate processing time - Resetting to now, time wont be accurate!")
        test = time_estimated = time_elapsed = finish_time = datetime.datetime.now()
    return f"{str(test).split('.', maxsplit=1)[0]} - @{finish_time.strftime('%H:%M:%S')}"


def read_log_line(log_file: os.PathLike):
    """
    :param log_file: path to log file
    :return: the last 20 lines of the file at ``log_file``
    """
    try:
        with open(log_file, encoding="utf8", errors="ignore") as read_log_file:
            lines = deque(read_log_file, maxlen=100)
    except OSError:
        app.logger.debug(f"Error while reading {log_file}, unable to calculate ETA")
        lines = ["", ""]
    return lines


def read_all_log_lines(log_file):
    """Try to catch if the logfile gets delete before the job is finished"""
    try:
        with open(log_file, encoding="utf8", errors='ignore') as read_log_file:
            line = read_log_file.readlines()
    except FileNotFoundError:
        line = ""
    return line


def search(search_query):
    """ Queries ARMui db for the movie/show matching the query"""
    safe_search = re.sub(r'[^a-zA-Z\d]', '', search_query)
    safe_search = f"%{safe_search}%"
    app.logger.debug('-' * 30)

    posts = db.session.query(Job).filter(Job.title.like(safe_search)).all()
    search_results = {}
    i = 0
    for job in posts:
        search_results[i] = {}
        try:
            search_results[i]['config'] = job.config.get_d()
        except AttributeError:
            search_results[i]['config'] = "config not found"
            app.logger.debug("couldn't get config")

        for key, value in iter(job.get_d().items()):
            if key != "config":
                search_results[i][str(key)] = str(value)
        i += 1

    return {
        'success'       : True, 
        'mode'          : 'search', 
        'results'       : search_results,
        'meta'          : endpoint_meta()
    }


def delete_job(job_id, mode):
    """Delete a job and its related database records."""
    try:
        app.logger.debug(f"job_id={job_id}")

        if mode != 'delete' or job_id is None:
            return {'success': False, 'error': 'Invalid request', 'mode': mode}

        if job_id == 'all':
            app.logger.warning("Delete-all requested; no jobs were deleted")
            return {'success': True, 'job': job_id, 'mode': mode}

        if job_id == 'title':
            app.logger.warning("Delete-by-title requested; no jobs were deleted")
            return {'success': True, 'job': job_id, 'mode': mode}

        try:
            post_value = int(job_id)
        except (ValueError, TypeError):
            return {'success': False, 'job': 'invalid', 'mode': mode, 'error': 'Not a valid job ID'}

        job = Job.query.filter_by(job_id=post_value).first()

        if job is None:
            app.logger.warning(f"Cannot delete job {post_value}: job not found")
            return {'success': False, 'job': post_value, 'mode': mode, 'error': 'Job not found'}

        app.logger.info(f"Deleting job {post_value}")

        drive_utils.job_cleanup(post_value)
        Track.query.filter_by(job_id=post_value).delete()
        Config.query.filter_by(job_id=post_value).delete()
        db.session.delete(job)

        notification = Notifications(
            f"Job: {post_value} was Deleted!",
            f"Job with id: {post_value} was successfully deleted from the database"
        )
        db.session.add(notification)
        db.session.commit()

        app.logger.info(f"Job {post_value} was successfully deleted")
        return {'success': True, 'job': post_value, 'mode': mode}

    except Exception as err:
        db.session.rollback()
        app.logger.exception(f"Error deleting job {job_id}: {err}")
        return {'success': False, 'job': job_id, 'mode': mode, 'error': 'Failed to delete job'}



def generate_log(logpath, job_id):
    """
    Generate log for json api and return it in a valid form\n
    :param str logpath:
    :param str job_id:
    :return:
    """
    try:
        job = Job.query.get(int(job_id))
    except Exception:
        app.logger.debug(f"Cant find job {job_id} ")
        job = None

    app.logger.debug("in logging")
    if job is None or job.logfile is None or job.logfile == "":
        app.logger.debug(f"Cant find the job {job_id}")
        return {'success': False, 'job': job_id, 'log': 'Not found'}
    # Assemble full path
    fullpath = os.path.join(logpath, job.logfile)
    # Check if the logfile exists
    my_file = Path(fullpath)
    if not my_file.is_file():
        # logfile doesnt exist throw out error template
        app.logger.debug("Couldn't find the logfile requested, Possibly deleted/moved")
        return {'success': False, 'job': job_id, 'log': 'File not found'}
    try:
        with open(fullpath) as full_log:
            read_log = full_log.read()
    except Exception:
        try:
            with open(fullpath, encoding="utf8", errors='ignore') as full_log:
                read_log = full_log.read()
        except Exception:
            app.logger.debug("Cant read logfile. Possibly encoding issue")
            return {'success': False, 'job': job_id, 'log': 'Cant read logfile'}
    html_escaped_log = html.escape(read_log)
    title_year = str(job.title) + " (" + str(job.year) + ") - file: " + str(job.logfile)
    return {'success': True, 'job': job_id, 'mode': 'logfile', 'log': html_escaped_log,
            'escaped': True, 'job_title': title_year}


def abandon_job(job_id):
    """
    json api abandon job\n
    :param str job_id: the job id
    :return: json/dict
    """
    json_return = {
        'success': False,
        'job': job_id,
        'mode': 'abandon'
    }
    job = None
    if not job_id_validator(job_id):
        notification = Notifications(f"Job: {job_id} isn't a valid job!",
                                     f'Job with id: {job_id} doesnt match anything in the database')
        db.session.add(notification)
        db.session.commit()
        return json_return

    # Kill the process id
    job = Job.query.get(int(job_id))
    job.status = JobState.FAILURE
    try:
        terminate_process(job.pid)
    except Exception as err:
        db.session.rollback()
        json_return["Error"] = str(err)
        json_return['success'] = False
        title = f"Job ERROR: {job.pid} couldn't be abandoned."
        message = json_return['Error']
        app.logger.debug(f"{title} - Reverting db changes - {message}")
        notification = Notifications(title, message)
    else:
        job.eject()  # only release/eject the job if the process got killed.
        json_return['success'] = True
        title = f"Job: {job.pid} was Abandoned!"
        message = f'Job with id: {job.pid} was successfully abandoned. No files were deleted!'
        notification = Notifications(title, message)
    db.session.add(notification)
    db.session.commit()
    return json_return


def terminate_process(pid, timeout=5):
    """
    Terminates the process associated with a given pid, and all of its children.
    HandBrakeCLI, makemkvcon and ffmpeg run as children of the ripper, so they
    have to be stopped as well or they keep running after the job is abandoned.
    :param pid: Process ID (int)
    :param timeout: Seconds to wait after SIGTERM before killing survivors
    :raises: ValueError if access is denied
    """
    if pid is None:
        message = "PID not found for job."
        app.logger.warning(message)
        return
    try:
        job_process = psutil.Process(pid)
        # Collect the children before the parent dies, they get re-parented after that
        processes = job_process.children(recursive=True) + [job_process]
        for process in processes:
            with contextlib.suppress(psutil.NoSuchProcess):
                process.terminate()
        _, alive = psutil.wait_procs(processes, timeout=timeout)
        for process in alive:
            app.logger.warning(f"Process {process.pid} did not exit after SIGTERM, killing it.")
            with contextlib.suppress(psutil.NoSuchProcess):
                process.kill()
    except psutil.NoSuchProcess:
        message = f"Process id {pid} was not found. Job has already been terminated."
        app.logger.warning(message)
        # No raise here. No process is a terminated process.
    except psutil.AccessDenied as err:
        message = f"Access denied abandoning job: {pid}!"
        app.logger.error(message)
        raise ValueError(message) from err
    else:
        app.logger.debug(f"Job with PID {pid} was terminated.")


def change_job_params(config_id):
    """Update values for job"""
    job = Job.query.get(config_id)
    config = job.config
    form = ChangeParamsForm(request.args, meta={'csrf': False})
    app.logger.debug("Before valid")
    if form.validate():
        app.logger.debug("Valid")
        job.disctype = format(form.DISCTYPE.data)
        cfg.arm_config["MINLENGTH"] = config.MINLENGTH = format(form.MINLENGTH.data)
        cfg.arm_config["MAXLENGTH"] = config.MAXLENGTH = format(form.MAXLENGTH.data)
        cfg.arm_config["RIPMETHOD"] = config.RIPMETHOD = format(form.RIPMETHOD.data)
        # must be 1 for True 0 for False
        cfg.arm_config["MAINFEATURE"] = config.MAINFEATURE = 1 if format(form.MAINFEATURE.data).lower() == "true" else 0

        # Form uses Transcode (enabled), while config stores SKIP_TRANSCODE (inverted).
        cfg.arm_config["SKIP_TRANSCODE"] = config.SKIP_TRANSCODE = 0 if format(form.TRANSCODE.data).lower() == "true" else 1
        
        cfg.arm_config["STUDIO_MODE"] = config.STUDIO_MODE = 1 if format(form.STUDIO_MODE.data).lower() == "true" else 0
        args = {'disctype': job.disctype}
        message = f'Parameters changed. Rip Method={config.RIPMETHOD}, Main Feature={config.MAINFEATURE},' \
                  f'Minimum Length={config.MINLENGTH}, Maximum Length={config.MAXLENGTH}, Disctype={job.disctype}'
        
        # We don't need to set the config as they are set with job commit
        notification = Notifications(f"Job: {job.job_id} Config updated!", message)
        db.session.add(notification)
        database_updater(args, job)

        return {'message': message, 'form': 'change_job_params', "success": True}
    return {'return': '', 'success': False}


def read_notification(notify_id):
    """Read notification, disable it from being show"""
    return_json = {'success': False, 'mode': 'read_notification', 'message': ""}
    notification = Notifications.query.filter_by(id=notify_id, seen=0).first()
    if notification:
        database_updater({'seen': 1, 'dismiss_time': datetime.datetime.now()}, notification)
        return_json['success'] = True
    else:
        return_json['message'] = "Notification already read or not found!"
    return return_json


def get_notify_timeout(notify_timeout):
    """Return the notification timeout UI setting"""

    return_json = {
        'success'           : True,
        'mode'              : 'notify_timeout',
        'notify_timeout'    : ''
    }

    armui_cfg = arm_db_cfg()

    if armui_cfg:
        return_json['notify_timeout'] = armui_cfg.notify_refresh
    else:
        return_json['notify_timeout'] = '6500'

    return return_json


def restart_ui():
    app.logger.debug("Arm ui shutdown....")
    shutdown_code = subprocess.check_output(
        "pkill python3",
        shell=True
    ).decode("utf-8")
    # Nothing should work past here as the ui will die after running code above
    app.logger.debug(f"Arm ui shutdown ran into a problem... exit code: {shutdown_code}")
    return_json = {'success': False, 'error': f"Shutting down A.R.M UI....exit code: {shutdown_code}"}
    return return_json
