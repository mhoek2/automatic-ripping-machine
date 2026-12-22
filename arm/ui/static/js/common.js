// Rework this
export const activeServers = [];

export const JOB_LIST_CONTAINER = '#joblist';

// arm/models/track.py
export const TrackState = Object.freeze({
    TRACK_SUCCESS       : 'success',
    TRACK_FAILURE       : 'fail',
    TRACK_WAITING       : 'waiting',
    TRACK_RIPPING       : 'ripping',
    TRACK_RIPPED        : 'ripped',
    TRACK_SKIPPED       : 'skipped',
    TRACK_TRANSCODING   : 'transcoding',
    TRACK_TRANSCODED    : 'transcoded',
    TRACK_MOVING        : 'moving',
    TRACK_MERGED        : "merged"
})

// arm/models/job.py
export const JobState = Object.freeze({
	// Job Finished States
	SUCCESS					: 'success',
	FAILURE					: 'fail',

	// Manual meta wait
	MANUAL_WAIT_STARTED		: 'waiting_meta',

	// Job Initialized or Pending
	IDLE					: 'active',

	// Video Ripping States
	VIDEO_RIPPING			: 'ripping',
	VIDEO_INFO_WAITING		: 'waiting_video_info',
	VIDEO_INFO				: 'info',
    VIDEO_WAITING           : 'waiting_video_manual',

	// Audio Ripping States
	AUDIO_RIPPING			: 'ripping',

	// Transcoding States
	TRANSCODE_ACTIVE		: 'transcoding',
	TRANSCODE_WAITING		: 'waiting_transcode',

	// Postprocessing states
	POSTPROCESSING_MOVING	: 'moving',

    // Studio
    STUDIO                  : "studio"
});

export const JobStateGroup = Object.freeze({
    FINISHED: new Set([
        JobState.SUCCESS,
        JobState.FAILURE,
    ]),

    RIPPING: new Set([
        JobState.AUDIO_RIPPING,
        JobState.VIDEO_RIPPING,
        JobState.MANUAL_WAIT_STARTED,
        JobState.VIDEO_WAITING,
        JobState.VIDEO_INFO,
    ]),

    STUDIO: new Set([
        JobState.STUDIO,
    ]),
    STUDIO_EXPIRED: new Set([
        // better solution is add dedicated stop time for studio
        JobState.SUCCESS,
        JobState.FAILURE,
        JobState.TRANSCODE_ACTIVE,
        JobState.TRANSCODE_WAITING,
        JobState.POSTPROCESSING_MOVING,
    ]),

    TRANSCODING: new Set([
        JobState.TRANSCODE_ACTIVE,
        JobState.TRANSCODE_WAITING,
    ]),

    POSTPROCESSING: new Set([
        JobState.POSTPROCESSING_MOVING,
    ]),
});

export const JOB_PIPELINE_STAGES = [
    { status: [JobState.IDLE, JobState.MANUAL_WAIT_STARTED],            label: 'Active',                icon: 'fa-circle-play'    },
    { status: [JobState.VIDEO_INFO_WAITING, JobState.VIDEO_INFO],       label: 'Disc Info',             icon: 'fa-compact-disc'   },
    { status: [JobState.VIDEO_WAITING],                                 label: 'Waiting for selection', icon: 'fa-clock'          },
    { status: [JobState.VIDEO_RIPPING],                                 label: 'Ripping',               icon: 'fa-download'       },
    { status: [JobState.STUDIO],                                        label: 'Studio',                icon: 'fa-clapperboard'   },
    { status: [JobState.TRANSCODE_WAITING, JobState.TRANSCODE_ACTIVE],  label: 'Transcoding',           icon: 'fa-film'           },
    { status: [JobState.POSTPROCESSING_MOVING],                         label: 'Moving',                icon: 'fa-upload'         },
    { status: [JobState.SUCCESS],                                       label: 'Finished',              icon: 'fa-flag-checkered' }
];

/**
 * Function to collect all child servers from arm.yaml config into links on the homepage
 */
export function collectChildServers() {
    activeServers.push(location.origin);

    // riiiiight ..
    const childs = $('#children');
    const children = childs.text().trim();
    if (children) {
        const childLinks = [];
        const childrenArr = children.split(',');
        $.each(childrenArr, function (_index, value) {
            activeServers.push(value);
            childLinks.push(`<a target="_blank" href="${value}">${value}</a>`);
        });
        childs.html(`Children: <br />${childLinks.join('<br />')}`);
    }
}

export function safe_bool(state)
{
    if (typeof state === 'undefined')
        return false

    if (typeof state === 'string')
        return state.trim().toLowerCase() === 'true';

    if (typeof state === 'boolean')
        return state;

    return false;
}

export function activeTab(tab) {
    $('.sidebar [id^="nav"]').removeClass('active');
    $('.sidebar #nav' + tab).addClass('active');
}