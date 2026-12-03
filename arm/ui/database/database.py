"""
ARM route blueprint for database pages
Covers
- database [GET]
- dbupdate [POST]
- import_movies [JSON]
"""

import os
import json
import re
from flask_login import login_required  # noqa: F401
from flask import g, render_template, jsonify, request, Blueprint, flash, redirect, session

import arm.ui.utils as ui_utils
from arm.ui import app, db, constants, json_api
import arm.config.config as cfg
from arm.ui.metadata import get_omdb_poster
from arm.ui.forms import DBUpdate
from arm.ripper import utils

app.app_context().push()
route_database = Blueprint('route_database', __name__,
                           template_folder='templates',
                           static_folder='../static')

# *deprecated, added to inject_endpoint_meta()
# This attaches the armui_cfg globally to let the users use any bootswatch skin from cdn
#armui_cfg = ui_utils.attach_db_cfg_jinja_global()

@route_database.route('/database')
@login_required
def view_database():
    """Render the database page; jobs are loaded asynchronously."""

    session["page_title"] = "Database"

    return render_template('database.html',
        jobs            = [],
        date_format     = cfg.arm_config['DATE_FORMAT']
    )

@route_database.route('/database/jobs')
@login_required
def load_database_jobs():
    """Return a paginated batch of database jobs."""

    if not os.path.isfile(cfg.arm_config['DBFILE']):
        return jsonify(
            success         = False,
            results         = {},
            has_more        = False,
            error           = "Database file does not exist",
            meta            = ui_utils.endpoint_meta()
        ), 500

    armui_cfg = ui_utils.arm_db_cfg()
    limit = max(1, int(armui_cfg.database_limit))
    before = request.args.get('before', type=int)

    return json_api.get_jobs_infinite( limit, before)

@route_database.route('/dbupdate', methods=['POST'])
def update_database():
    """
    Update the ARM database when changes are made or the arm db file is missing
    """
    db_state = ui_utils.arm_db_check()
    if db_state["db_current"] and db_state["db_exists"] and not ui_utils.authenticated_state():
        # The login page offers this form only while the database needs it; afterwards it is an admin action
        # (each migrate request copies the whole database file).
        return redirect('/login')
    form = DBUpdate(request.form)

    if request.method != 'POST' or not form.validate():
        return redirect('/index')

    try:
        if form.dbfix.data == "migrate":
            db_status = getattr(g, 'db_status', None) # set in arm.ui.routes.check_database()

            current_revision = db_status["db_revision"].version_num
            target_revision = db_status["head_revision"]

            app.logger.info("User requested database migration: %s -> %s", current_revision, target_revision)

            ui_utils.arm_db_migrate()

            title = "ARM Database Migration Successful"
            message = (
                f"Database migration completed successfully.\n"
                f"Previous version: {current_revision}\n"
                f"New version: {target_revision}"
            )

        elif form.dbfix.data == "new":
            app.logger.info("User requested new database setup.")

            ui_utils.check_db_version(cfg.arm_config['INSTALLPATH'], cfg.arm_config['DBFILE'])

            title = "ARM Database Created"
            message = "A new ARM database was successfully created."

        else:
            app.logger.error("Invalid database update method: %s", form.dbfix.data)
            flash("Invalid database update method specified.", "error")
            utils.notify(None, "ARM Database Update Failed", "An invalid database update method was specified.")
            return redirect('/index')

        # Reload the ARM UI configuration after the database update
        # *deprecated, not using global jinja object anymore.
        #ui_utils.arm_db_cfg()

        app.logger.info(message.replace("\n", " "))
        flash(message, "success")
        utils.notify(None, title, message)

    except Exception:
        app.logger.exception("Database update failed.")
        message = "The database update failed. Check the ARM logs for details."
        flash(message, "error")
        utils.notify(None, "ARM Database Update Failed", message)

    return redirect('/index')

@route_database.route('/import_movies')
@login_required
def import_movies():
    """
    Function for finding all movies not currently tracked by ARM in the COMPLETED_PATH
    This should not be run frequently
    This causes a HUGE number of requests to OMdb\n
    :return: Outputs json - contains a dict/json of movies added and a notfound list
             that doesn't match ARM identified folder format.
    .. note:: This should eventually be moved to /json page load times are too long
    """
    my_path = cfg.arm_config['COMPLETED_PATH']
    app.logger.debug(my_path)
    movies = {0: {'notfound': {}}}
    i = 1
    movie_dirs = ui_utils.generate_file_list(my_path)
    app.logger.debug(movie_dirs)
    if len(movie_dirs) < 1:
        app.logger.debug("movie_dirs found none")

    for movie in movie_dirs:
        # will match 'Movie (0000)'
        regex = r"([\w\ \'\.\-\&\,]*?) \((\d{2,4})\)"
        # get our match
        matched = re.match(regex, movie)
        # if we can match the standard arm output format "Movie (year)"
        if matched:
            poster_image, imdb_id = get_omdb_poster(matched.group(1), matched.group(2))
            app.logger.debug(os.path.join(my_path, str(movie)))
            app.logger.debug(str(os.listdir(os.path.join(my_path, str(movie)))))
            movies[i] = ui_utils.import_movie_add(poster_image,
                                                  imdb_id, matched,
                                                  os.path.join(my_path, str(movie)))
        else:
            # If we didn't get a match assume that the directory is a main directory for other folders
            # This means we can check for "series" type movie folders e.g
            # - Lord of the rings
            #     - The Lord of the Rings The Fellowship of the Ring (2001)
            #     - The Lord of the Rings The Two Towers (2002)
            #     - The Lord of the Rings The Return of the King (2003)
            #
            sub_path = os.path.join(my_path, str(movie))
            # Go through each folder and treat it as a sub-folder of movie folder
            subfiles = ui_utils.generate_file_list(sub_path)
            for sub_movie in subfiles:
                sub_matched = re.match(regex, sub_movie)
                if sub_matched:
                    # Fix poster image and imdb_id
                    poster_image, imdb_id = get_omdb_poster(sub_matched.group(1), sub_matched.group(2))
                    app.logger.debug(os.listdir(os.path.join(sub_path, str(sub_movie))))
                    # Add the movies to the main movie dict
                    movies[i] = ui_utils.import_movie_add(poster_image,
                                                          imdb_id, sub_matched,
                                                          os.path.join(sub_path, str(sub_movie)))
                else:
                    movies[0]['notfound'][str(i)] = str(sub_movie)
            app.logger.debug(subfiles)
        i += 1
    app.logger.debug(movies)
    db.session.commit()
    movies = {k: v for k, v in movies.items() if v}
    return app.response_class(response=json.dumps(movies, indent=4, sort_keys=True),
                              status=200,
                              mimetype=constants.JSON_TYPE)
