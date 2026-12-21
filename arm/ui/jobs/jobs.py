"""
ARM route blueprint for jobs pages
Covers
- jobdetail_api [GET]
- jobdetail_track [POST]
- jobdetail_ready [POST]
- titlesearch [GET]
- custometitle [GET]
- gettitle / customtitle [GET]
- updatetitle [GET]
- changeparams [GET]
- list_titles [GET]
- json [JSON GET]
"""

import json
from flask_login import login_required  # noqa: F401
from flask import render_template, jsonify, request, Blueprint, flash, redirect, url_for
from werkzeug.routing import ValidationError

import arm.ui.utils as ui_utils
from arm.ui import app, db, constants, json_api
from arm.models.job import Job, JobState
from arm.models.notifications import Notifications
import arm.config.config as cfg
from arm.ui.forms import TitleSearchForm, ChangeParamsForm

route_jobs = Blueprint('route_jobs', __name__,
                       template_folder='templates',
                       static_folder='../static')


from datetime import date, datetime

@route_jobs.route('/jobdetail_api', methods=['GET'])
# @login_required
def jobdetail_api():
	"""
	Return job details, tracks, and technical fields as JSON.
	"""
	job_id = request.args.get('job_id', type=int)

	if job_id is None:
		return jsonify(success=False, error='Invalid job ID'), 400

	job = db.session.get(Job, job_id)

	if job is None:
		return jsonify(success=False, error='Job not found'), 404

	def serialize_value(value):
		if isinstance(value, (datetime, date)):
			return value.isoformat()
		return value

	def serialize_columns(model):
		return {
			column.key: serialize_value(getattr(model, column.key))
			for column in model.__table__.columns
		}

	job_info = json_api.serialize_job_results([job])
	if len(job_info) != 1:
		return jsonify(success=False, error='Invalid job info')
    
	job_info = job_info[0]

	meta = ui_utils.endpoint_meta()

	return jsonify(
        meta        = meta,
		success     = True,
		job         = {
            **job_info,
			**job.get_external_meta()
		},
		technical   = {
			'job'   : serialize_columns(job),
		} if meta['authenticated'] else -1,
	)

@route_jobs.route('/jobdetail_mode', methods=['POST'])
@login_required
def jobdetail_mode():
    data = request.get_json(silent=True) or {}

    job_id  = data.get('job_id')
    mode    = data.get('mode')

    if job_id is None or mode not in ['auto', 'manual']:
        return jsonify(success=False, error='Invalid request'), 400

    job = db.session.get(Job, job_id)

    if job is None:
        return jsonify(success=False, error='Job not found'), 404

    try:
        job.manual_mode = mode == 'manual'
        db.session.commit()
    except Exception:
        db.session.rollback()
        app.logger.exception('Failed to update job mode')
        return jsonify(success=False, error='Failed to update job'), 500

    return jsonify(success=True, mode=mode)

@route_jobs.route('/jobdetail_track', methods=['POST'])
@login_required
def jobdetail_track():
	data = request.get_json(silent=True) or {}

	job_id      = data.get('job_id')
	track_id    = data.get('track_id')
	process     = data.get('process')

	if job_id is None or track_id is None or not isinstance(process, bool):
		return jsonify(success=False, error='Invalid request'), 400

	job = db.session.get(Job, job_id)

	if job is None:
		return jsonify(success=False, error='Job not found'), 404

	manual_trackselect_enabled = (
		job.manual_mode
		and job.status == JobState.VIDEO_WAITING
		and not job.manual_start
	)

	if not manual_trackselect_enabled:
		return jsonify(success=False, error='Track selection is locked'), 409

	track = job.tracks.filter_by(track_id=track_id).first()

	if track is None:
		return jsonify(success=False, error='Track not found'), 404

	try:
		track.process = process
		db.session.commit()
	except Exception:
		db.session.rollback()
		app.logger.exception('Failed to update track selection')
		return jsonify(success=False, error='Failed to update track'), 500

	return jsonify(success=True, track_id=track_id, process=process)

@route_jobs.route('/jobdetail_ready', methods=['POST'])
@login_required
def jobdetail_ready():
	data = request.get_json(silent=True) or {}

	job_id = data.get('job_id')

	if job_id is None:
		return jsonify(success=False, error='Invalid request'), 400

	job = db.session.get(Job, job_id)

	if job is None:
		return jsonify(success=False, error='Job not found'), 404

    # Set job to ready
	try:
		job.manual_start = True
		db.session.commit()
		app.logger.debug(f"Setting [{job.job_id}] to [{job.manual_start}], lets get ripping")
	except Exception:
		db.session.rollback()
		app.logger.exception('Failed to set job ready')
		return jsonify(success=False, error='Failed to set job ready'), 500

	return jsonify(success=True)

@route_jobs.route('/titlesearch')
@login_required
def title_search():
    """
    The initial search page
    """
    job_id = request.args.get('job_id')
    job = Job.query.get(job_id)
    form = TitleSearchForm(request.args)
    if form.validate():
        flash(f'Search for {request.args.get("title")}, year={request.args.get("year")}', 'success')
        return redirect(url_for('route_jobs.list_titles', title=request.args.get("title"),
                                year=request.args.get("year"), job_id=job_id))
    
    return render_template('titlesearch.html', 
        title            = 'Update Title', 
        form             = form, 
        job              = job
    )

@route_jobs.route('/customTitle')
@login_required
def customtitle():
    """
    For setting custom title for series with multiple discs
    """
    job_id = request.args.get('job_id')
    ui_utils.job_id_validator(job_id)

    job     = Job.query.get(job_id)
    form    = TitleSearchForm(obj=job)

    if request.args.get("title"):
        args = {
            'title'         : request.args.get("title"),
            'title_manual'  : request.args.get("title"),
            'year'          : request.args.get("year"),
            'external_meta' : None # reset, and fetch next time details modal request
        }

        notification = Notifications(f"Job: {job.job_id} was updated",
                                     f'Title: {job.title} ({job.year}) was updated to '
                                     f'{request.args.get("title")} ({request.args.get("year")})')  
        db.session.add(notification)

        ui_utils.database_updater(args, job)

        return redirect(url_for('home'))

    return render_template('customTitle.html', 
        title            = 'Change Title', 
        form             = form, 
        job              = job
    )

@route_jobs.route('/gettitle')
@route_jobs.route('/select_title')
@login_required
def gettitle():
    """
    Used to display plot info from the search result page when the user clicks the title
    and to forward the user to save the selected details

    This was also used previously for the getdetails page but it no longer needed there
    """
    imdb_id = request.args.get('imdbID').strip() if request.args.get('imdbID') else None
    job_id = request.args.get('job_id').strip() if request.args.get('job_id') else None
    if imdb_id == "" or imdb_id is None:
        app.logger.debug("gettitle - no imdb supplied")
        flash("No imdb supplied", "danger")
        raise ValidationError("No imdb supplied")
    if job_id == "" or job_id is None:
        app.logger.debug("gettitle - no job supplied")
        flash(constants.NO_JOB, "danger")
        raise ValidationError(constants.NO_JOB)
    dvd_info = ui_utils.metadata_selector("get_details", None, None, imdb_id)
    
    return render_template('showtitle.html', 
        results         = dvd_info, 
        job_id          = job_id
    )

@route_jobs.route('/updatetitle')
@login_required
def updatetitle():
    """
    used to save the details from the search
    Example URL
    updatetitle?title=Home&amp;year=2015&amp;imdbID=tt2224026&amp;type=movie&amp;
    poster=http://image.tmdb.org/t/p/original/usFenYnk6mr8C62dB1MoAfSWMGR.jpg&amp;job_id=109

    args
    title - new movie title
    year - new movie year
    imdbID - new movie IMDB reference
    type - new movie type
    poster - new movie poster URL
    job_id - job to update
    """
    job_id      = request.args.get('job_id')
    job         : Job = Job.query.get(job_id)
    old_title   = job.title
    old_year    = job.year
    new_title   = ui_utils.clean_for_filename(request.args.get('title'))
    job.title   = job.title_manual = new_title

    app.logger.debug(f"Old Title and Year: {old_title}, {old_year}")
    app.logger.debug(f"New Title: {request.args.get('title')}")
    app.logger.debug(f"Cleaned New Title: {new_title}")
    app.logger.debug(f"New Year: {request.args.get('year')}")
    app.logger.debug(f"New Type: {request.args.get('type')}")
    app.logger.debug(f"New IMDB: {request.args.get('imdbID')}")
    app.logger.debug(f"New Poster: {request.args.get('poster')}")

    job.year            = job.year_manual       = request.args.get('year')
    job.video_type      = job.video_type_manual = request.args.get('type')
    job.imdb_id         = job.imdb_id_manual    = request.args.get('imdbID')
    job.poster_url      = job.poster_url_manual = request.args.get('poster')
    job.external_meta   = None

    job.hasnicetitle = True
    notification = Notifications(f"Job: {job.job_id} was updated",
                                 f'Title: {old_title} ({old_year}) was updated to '
                                 f'{request.args.get("title")} ({request.args.get("year")})')
    db.session.add(notification)
    db.session.commit()

    return redirect("/")

@route_jobs.route('/changeparams')
@login_required
def changeparams():
    """
    For updating Config params or changing/correcting job.disctype manually
    """
    config_id = request.args.get('config_id')
    job : Job = Job.query.get(config_id)
    config = job.config
    form = ChangeParamsForm(meta={'csrf': False}, obj=config, data={
        'TRANSCODE': not bool(config.SKIP_TRANSCODE),
    })

    # what settings are allow to be changed and when
    form_meta = {
        'allow_rip_method' : job.status in [
              JobState.IDLE,
              JobState.MANUAL_WAIT_STARTED,
        ],
        'allow_disc_type' : job.status in [
              JobState.IDLE,
              JobState.MANUAL_WAIT_STARTED,
        ],
        'allow_main_feature' : job.status in [
              JobState.IDLE,
              JobState.MANUAL_WAIT_STARTED,
        ],
        'allow_length' : job.status in [
              JobState.IDLE,
              JobState.MANUAL_WAIT_STARTED,
        ],
        'allow_transcode' : job.status in [
              JobState.IDLE,
              JobState.MANUAL_WAIT_STARTED,
              JobState.VIDEO_INFO_WAITING,
              JobState.VIDEO_INFO,
              JobState.VIDEO_WAITING,
              JobState.VIDEO_RIPPING,
        ],
        'allow_studio_mode' : job.status in [
              JobState.IDLE,
              JobState.MANUAL_WAIT_STARTED,
              JobState.VIDEO_INFO_WAITING,
              JobState.VIDEO_INFO,
              JobState.VIDEO_WAITING,
              JobState.VIDEO_RIPPING,
        ]
    }

    return render_template('changeparams.html', 
        title       = 'Change Parameters', 
        form        = form, 
        config      = config,
        form_meta   = form_meta
    )

@route_jobs.route('/list_titles')
@login_required
def list_titles():
    """
    The search results page

    This will display the returned search results from OMDB or TMDB from the users input search
    """
    title = request.args.get('title').strip() if request.args.get('title') else ''
    year = request.args.get('year').strip() if request.args.get('year') else ''
    job_id = request.args.get('job_id').strip() if request.args.get('job_id') else ''
    if job_id == "":
        app.logger.debug("list_titles - no job supplied")
        flash(constants.NO_JOB, "danger")
        raise ValidationError
    job = Job.query.get(job_id)
    form = TitleSearchForm(obj=job)
    search_results = ui_utils.metadata_selector("search", title, year)
    if search_results is None or 'Error' in search_results or (
            'Search' in search_results and len(search_results['Search']) < 1):
        app.logger.debug("No results found. Trying without year")
        flash(f"No search results found for {title} ({year})<br/> Trying without year", 'danger')
        search_results = ui_utils.metadata_selector("search", title, "")

    if search_results is None or 'Error' in search_results or (
            'Search' in search_results and len(search_results['Search']) < 1):
        flash(f"No search results found for {title}", 'danger')

    return render_template('list_titles.html', 
        results          = search_results, 
        job_id           = job_id,
        form             = form, 
        title            = title, 
        year             = year
    )

@route_jobs.route('/json', methods=['GET'])
def feed_json():
    """
    json mini API
    This is used for all api/ajax calls this makes thing easier to read/code for
    Adding a new function to the api is as simple as adding a new elif where GET[mode]
    is your call
    You can then add a function inside utils to deal with the request
    """
    # Check if users is authenticated
    # Return data when authenticated, but allow basic job info when not
    authenticated = ui_utils.authenticated_state()
    mode = str(request.args.get('mode'))
    return_json = {'mode': mode, 'success': False}

    if authenticated:
        # Hold valid data (post/get data) we might receive from pages - not in here ? it's going to throw a key error
        valid_data = {
            'j_id': request.args.get('job'),
            'searchq': request.args.get('q'),
            'logpath': cfg.arm_config['LOGPATH'],
            'fail': 'fail',
            'success': 'success',
            'joblist': 'joblist',
            'mode': mode,
            'config_id': request.args.get('config_id'),
            'notify_id': request.args.get('notify_id'),
            'notify_timeout': {'funct': json_api.get_notify_timeout, 'args': ('notify_timeout',)},
            'restart': {'funct': json_api.restart_ui, 'args': ()},
        }
        # Valid modes that should trigger functions
        valid_modes = {
            'delete': {'funct': json_api.delete_job, 'args': ('j_id', 'mode')},
            'abandon': {'funct': json_api.abandon_job, 'args': ('j_id',)},
            'full': {'funct': json_api.generate_log, 'args': ('logpath', 'j_id')},
            'search': {'funct': json_api.search, 'args': ('searchq',)},
            'getfailed': {
                'funct': json_api.get_x_jobs,
                'args': (JobState.FAILURE,),
            },
            'getsuccessful': {
                'funct': json_api.get_x_jobs,
                'args': (JobState.SUCCESS,),
            },
            'getalljobs': {
                'funct': json_api.get_x_jobs,
                'args': ("all",),
            },

            'fixperms': {'funct': ui_utils.fix_permissions, 'args': ('j_id',)},
            'joblist': {'funct': json_api.get_x_jobs, 'args': ('joblist',)},
            'send_item': {'funct': ui_utils.send_to_remote_db, 'args': ('j_id',)},
            'change_job_params': {'funct': json_api.change_job_params, 'args': ('config_id',)},
            'read_notification': {'funct': json_api.read_notification, 'args': ('notify_id',)},
            'notify_timeout': {'funct': json_api.get_notify_timeout, 'args': ('notify_timeout',)}
        }
    else:
        valid_data = {
            'joblist': 'joblist',
        }
        valid_modes = {
            'joblist': {'funct': json_api.get_x_jobs, 'args': ('joblist',)},
        }
    
    # prepare JSON data
    if mode in valid_modes:
        args = [valid_data[x] for x in valid_modes[mode]['args']]
        return_json = valid_modes[mode]['funct'](*args)

    # return JSON data
    return app.response_class(
        response    = json.dumps(
                            return_json, 
                            indent          = 4, 
                            sort_keys       = True
                      ),
        status      = 200,
        mimetype    = constants.JSON_TYPE
    )

@route_jobs.route('/studio_ready', methods=['POST'])
@login_required
def studio_ready():
    data = request.get_json(silent=True) or {}

    job_id = data.get('job_id')
    studio_meta = data.get('studio_meta')

    if job_id is None or not isinstance(studio_meta, dict):
        return jsonify(success=False, error='Invalid request'), 400

    job : Job = db.session.get(Job, job_id)

    if job is None:
        return jsonify(success=False, error='Job not found'), 404

    try:
        job.studio_start        = True
        job.studio_meta         = studio_meta
        job.operation_stage     = ""
        job.operation_progress  = 0
        db.session.commit()

        app.logger.debug(f"Setting [{job.job_id}] studio meta successfull")
    except Exception:
        db.session.rollback()
        app.logger.exception('Failed to set job studio meta')
        return jsonify(success=False, error='Failed to set job studio meta'), 500

    return jsonify(success=True)