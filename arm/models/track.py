import enum
import logging

from dataclasses import asdict, dataclass, field, asdict

from arm.ui import db

class TrackState(str, enum.Enum):
    TRACK_SUCCESS       = "success"
    TRACK_FAILURE       = "fail"
    TRACK_WAITING       = "waiting"
    TRACK_RIPPING       = "ripping"
    TRACK_RIPPED        = "ripped"
    TRACK_SKIPPED       = "skipped"
    TRACK_TRANSCODING   = "transcoding"
    TRACK_TRANSCODED    = "transcoded"
    TRACK_MOVING        = "moving"

@dataclass(slots=True)
class TrackTranscodeMeta:
    eta     : str = field( default="" )
    cur_fps : float = field( default=0.0 )
    avg_fps : float = field( default=0.0 )

class Track(db.Model):
    """Holds all the individual track details for each job."""
    track_id        = db.Column(db.Integer, primary_key=True)
    job_id          = db.Column(db.Integer, db.ForeignKey('job.job_id'))
    track_number    = db.Column(db.String(4))
    length          = db.Column(db.Integer)
    aspect_ratio    = db.Column(db.String(20))
    fps             = db.Column(db.Float)
    main_feature    = db.Column(db.Boolean)
    basename        = db.Column(db.String(256))
    filename        = db.Column(db.String(256))
    orig_filename   = db.Column(db.String(256))
    new_filename    = db.Column(db.String(256))
    ripped          = db.Column(db.Boolean)
    status          = db.Column(db.String(32))
    error           = db.Column(db.Text)
    source          = db.Column(db.String(32))
    process         = db.Column(db.Boolean)
    chapters        = db.Column(db.Integer, default=0)
    filesize        = db.Column(db.BigInteger, default=0)
    move_progress       = db.Column(db.Integer, default=-1)
    makemkv_progress    = db.Column(db.Integer, default=-1)
    transcode_progress  = db.Column(db.Integer, default=-1)
    transcode_meta      = db.Column(db.JSON, nullable=True)
    makemkv_filesize    = db.Column(db.BigInteger, default=0)
    transcode_filesize  = db.Column(db.BigInteger, default=0)

    def __init__(self, job_id, track_number, length, aspect_ratio,
                 fps, main_feature, source, basename, filename,
                 chapters=0, filesize=0):
        """Return a track object."""
        self.job_id         = job_id
        self.track_number   = track_number
        self.length         = length
        self.aspect_ratio   = aspect_ratio
        self.fps            = fps
        self.main_feature   = main_feature
        self.source         = source
        self.basename       = basename
        self.filename       = filename
        self.status         = TrackState.TRACK_WAITING
        self.ripped         = False
        self.process        = False
        self.chapters       = chapters
        self.filesize       = filesize
        self.move_progress      = -1
        self.makemkv_progress   = -1
        self.transcode_progress = -1
        self.transcode_meta     = None
        self.makemkv_filesize   = 0
        self.transcode_filesize = 0

    def __repr__(self):
        return f'<Track {self.track_number}>'

    def __str__(self):
        """Returns a string of the object"""
        return self.__class__.__name__ + ": " + self.track_number

    def set_transcode_progress( self, progress : int ):
        """progress -1: inactive, >= 0: active"""
        self.transcode_progress = progress
        db.session.commit()

    def set_transcode_meta( self, eta : str, cur_fps : float, avg_fps : float ) -> None:
        self.transcode_meta = asdict(TrackTranscodeMeta(
            eta     = eta,
            cur_fps = cur_fps,
            avg_fps = avg_fps
        ))
        db.session.commit()

    def get_transcode_meta( self ) -> TrackTranscodeMeta:
        if self.transcode_meta is not None:
            return TrackTranscodeMeta(**self.transcode_meta)

        return TrackTranscodeMeta()

    def set_makemkv_progress( self, progress : int ):
        """progress -1: inactive, >= 0: active"""
        self.makemkv_progress = progress
        db.session.commit()

    def set_move_progress( self, progress : int ):
        """progress -1: inactive, >= 0: active"""
        self.move_progress = progress
        db.session.commit()

        #logging.info(f"Updating move progress for track {self.track_id}: {progress}%")
        #logging.info(f"Track attached: {db.session.object_session(self) is db.session()}")
        #db.session.refresh(self)
        #logging.info(f"Verified database progress: {self.move_progress}%")