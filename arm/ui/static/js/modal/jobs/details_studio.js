import { ARM } from '../modal.js';
import { JobState, JobStateGroup, safe_bool, } from '../../common.js';
import { getJobIds, getManualStudioTimeRemaining, allowStudioEditing, hasStudioStarted} from '../../jobs/job.js';
import { formatTrackLength } from '../../time.js';

ARM.modal.jobs = ARM.modal.jobs || {};
ARM.modal.jobs.details = ARM.modal.jobs.details || {};

ARM.modal.jobs.details.studio = {
    inited          : false,
	merge_groups	: [],
	next_group_id	: 1,

	getMeta(job) {
		return job.studio_meta?.merge_groups || [];
	},

	init(job) {
		const _studio = ARM.modal.jobs.details.studio;

		if (_studio.inited) return;

		_studio.merge_groups 	= [];
		_studio.next_group_id 	= 1;

		// load from studio meta stored on job object
		const groups = _studio.getMeta(job);

		if (hasStudioStarted(job) && groups.length) {
			_studio.merge_groups = groups.map(group => ({
				id			: group.id,
				tracks		: group.tracks.map(String),
				status		: group.status,
				progress	: group.progress
			}));

			_studio.next_group_id = -1
		} 

		// init as new
		else {
			const mainFeature = (job.tracks || []).find(t => t.main_feature);

			_studio.merge_groups.push({
				id: _studio.next_group_id++,
				tracks: mainFeature ? [String(mainFeature.track_id)] : []
			});
		}

		_studio.inited = true;
	},

    de_init() {
  		const _studio = ARM.modal.jobs.details.studio;

		_studio.inited = false;
    },

	render(root) {
		const _studio = ARM.modal.jobs.details.studio;

		const job = ARM.modal.jobs.details.getJob();
		if (!job) return console.error('no job defined in studio modal');

        if (!_studio.inited)
            _studio.init(job);

		const modal = $(root);
		const tracks = job.tracks || [];
		const section = modal.find('#studio');
		const container = modal.find('#studio .studio-wrapper').empty();
		const actions = modal.find('#studio .studio-actions').empty();

		const job_status = job.status.toLowerCase();
		const groups = _studio.merge_groups;

		function addGroup(trackId = null) {
			const group = {
				id: _studio.next_group_id++,
				tracks: trackId != null ? [String(trackId)] : []
			};
			groups.push(group);
			renderGroups();
			return group;
		}

		function deleteGroup(groupId) {
			const index = groups.findIndex(g => g.id === groupId);
			if (index !== -1) groups.splice(index, 1);
			renderGroups();
		}

		function removeTrackFromGroup(groupId, trackId) {
			const group = groups.find(g => g.id === groupId);
			if (group)
				group.tracks = group.tracks.filter(id => id !== String(trackId));
		}

		function createStudioTrack(track, onRemove = () => {}) {
			const trackId = String(track.track_id);

			return $('<div>').addClass('studio-track').attr('data-track-id', trackId).append(
				$('<i>').addClass('fa-solid fa-grip-vertical studio-track-handle'),
				$('<div>').addClass('studio-track-info')
					.append($('<span>').addClass('studio-track-filename').text(track.filename))
					.append($('<span>').addClass('studio-track-duration').text(formatTrackLength(track.length, track.video_type))),
				$('<button>', { type: 'button', 'aria-label': 'Remove track', title: 'Remove track' })
					.addClass('studio-track-remove')
					.addClass(hasStudioStarted(job) ? 'hidden' : '')
					.append($('<i>').addClass('fa-solid fa-xmark'))
					.on('click', onRemove)
			);
		}

		function renderGroups() {
			container.empty();

			groups.forEach((group, index) => {
				const row = $('<div>').addClass('studio-group').attr('data-group-id', group.id);
				const trackList = $('<div>').addClass('studio-group-tracks');

				// header
				const header = $('<div>').addClass('studio-group-header').append(
					$('<span>').addClass('studio-group-title').text(
						`${String(index + 1).padStart(2, '0')} · Merge group`
					),
					group.status ? $('<div>').addClass('studio-group-status')
						.addClass(`status-${group.status.toLowerCase()}`)
						.text(group.status) : '',
					$('<button>').addClass('studio-group-delete')
						.addClass(hasStudioStarted(job) ? 'hidden' : '')
						.attr({ 
							type	: 'button', 
							title	: 'Delete group', 'aria-label': 'Delete group',
						})
						.append($('<i>').addClass('fa-solid fa-trash'))
						.on('click', () => deleteGroup(group.id))
				);
				row.append(header, trackList);

				// tracks
				group.tracks.forEach(trackId => {
					const track = tracks.find(t => String(t.track_id) === String(trackId));
					if (!track) 
						return;

					trackList.append(createStudioTrack(track, () => {
						removeTrackFromGroup(group.id, trackId);
						renderGroups();
					}));
				});

				container.append(row);

				// only allow sortable when in edit mode
				if (allowStudioEditing(job))
				{
					const groupElement = trackList[0];
					if (Sortable.get(groupElement)) Sortable.get(groupElement).destroy();

					new Sortable(groupElement, {
						group		: { name: 'studio', pull: true, put: true },
						handle		: '.studio-track-handle',
						animation	: 150,
						onAdd: evt => {
							const trackId = String(evt.item.dataset.trackId);
							const orderedTracks = [...groupElement.children].map(el => String(el.dataset.trackId));

							// Prevent duplicates when dragging from Tracks
							if (evt.pullMode === 'clone' && groups.some(g => g.tracks.includes(trackId))) {
								requestAnimationFrame(renderGroups);
								return;
							}

							// Moving from another Studio group
							if (evt.pullMode !== 'clone') {
								const sourceGroupId = evt.from.closest('.studio-group')?.dataset.groupId;
								const sourceGroup = groups.find(g => String(g.id) === String(sourceGroupId));
								if (sourceGroup)
									sourceGroup.tracks = sourceGroup.tracks.filter(id => String(id) !== trackId);
							}

							group.tracks = orderedTracks;
							requestAnimationFrame(renderGroups);
						},
						onUpdate: () => {
							group.tracks = [...groupElement.children].map(el => String(el.dataset.trackId));
						},
					});
				}
			});
		}

		function renderToolbar() {
			section.find('.studio-toolbar').remove();
        
			const disabled = !allowStudioEditing(job);

			const toolbar = $('<div>').addClass('studio-toolbar').append(
				$('<div>').addClass('studio-toolbar-title').text(`Merge groups (${groups.length})`),

				$('<div>').addClass('studio-toolbar-actions').append(
					$('<button>', {
						type	: 'button',
						class	: 'arm-button arm-button-secondary',
						html	: '<i class="fa-solid fa-plus"></i> Add group',
						disabled: disabled
					}).on('click', () => addGroup()),
					$('<button>', {
						type	: 'button',
						class	: 'arm-button arm-button-ghost',
						html	: '<i class="fa-solid fa-eraser"></i> Clear',
						disabled: disabled
					}).on('click', () => {
						groups.splice(0);
						renderGroups();
					})
				)
			);

			container.before(toolbar);
		}

		// in studio mode or received use input and finished
		if (job_status === JobState.STUDIO || hasStudioStarted(job))
		{
			section.removeClass('hidden');
			renderToolbar();
			renderGroups();

			// force init every tick when started, to refresh the list using stored meta
			if (hasStudioStarted(job))
				_studio.de_init()
		}

		// skipped or forgotten
		else {
			// cannot usee getManualStudioTimeRemaining.expired here,
			// becuase job continues, and updates 'job.stop_time' again. 
			// 'job.stop_time' is multi purpose
			//if( safe_bool(job.config?.STUDIO_MODE) && getManualStudioTimeRemaining(job).expired){
			if (job.rip_info.studio && !hasStudioStarted(job) &&
    			JobStateGroup.STUDIO_EXPIRED.has(job.status)) 
			{

				container.html($('<div>', {
					class   : 'flash-alert no-anim flash-danger',
					html    : '<i class="fa-solid fa-triangle-exclamation"></i> Waiting for manual studio input expired!'
				}));
				section.removeClass('hidden');
			}
			else
				section.addClass('hidden');

			return;
		}

		if (!allowStudioEditing(job))
			return;

		// actions
		// bad, adding handler every render() call
		$('<button>', {
			type        : 'button',
			class       : 'arm-button arm-button-primary track-start',
			disabled    : false,
			html        : '<i class="fa-solid fa-play" aria-hidden="true"></i> Finish'
		}).on('click', function () {
			const local_job_id = getJobIds(job).jobId;
			console.log(local_job_id);
			$(this).addClass('arm-button-outline');

			$.ajax({
				url         : '/studio_ready',
				method      : 'POST',
				contentType : 'application/json',
				headers     : {
					'X-CSRFToken': $('meta[name="csrf-token"]').attr('content')
				},
				data        : JSON.stringify({
					job_id		: local_job_id,
					studio_meta	: {
						merge_groups: groups.map(group => ({
							id			: group.id,
							tracks		: group.tracks.map(String),
							progress	: -1, // not monitored
							status		: ""
						}))
					}
				})
			}).fail(() => {
				console.log('Request failed');
			});

		}).appendTo(actions);
	},
};