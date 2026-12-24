import { ARM } from '../modal.js';
import { JobState, JobStateGroup, JOB_PIPELINE_STAGES, safe_bool } from '../../common.js';
import { getJobIds } from '../../jobs/job.js';

ARM.modal.jobs = ARM.modal.jobs || {};
ARM.modal.jobs.details = ARM.modal.jobs.details || {};

const PIPELINE_NODES = [
    { id: 'disc', x: 445, y: 20, type: 'start', label: 'Disc inserted', detail: 'DVD or Blu-ray' },
    { id: 'disc_type', x: 445, y: 120, type: 'decision', label: 'Disc type?', detail: 'Identify visual media' },

    { id: 'dvd_backup_dvd', x: 100, y: 250, type: 'decision', label: 'RIPMETHOD = backup_dvd?', detail: 'DVD routing' },
    { id: 'dvd_protection', x: 100, y: 370, type: 'decision', label: 'Protection detected?', detail: 'DVD routing' },
    { id: 'dvd_skip', x: 100, y: 490, type: 'decision', label: 'SKIP_TRANSCODE?', detail: 'DVD routing' },
    { id: 'dvd_mkv', x: 100, y: 610, type: 'decision', label: 'MAINFEATURE disabled AND RIPMETHOD = mkv?', detail: 'DVD routing' },

    { id: 'dvd_makemkv', x: 390, y: 490, type: 'action', label: 'MakeMKV', detail: 'Extract individual MKV files' },
    { id: 'dvd_direct', x: 100, y: 750, type: 'action', label: 'Direct disc', detail: 'HandBrake / FFmpeg reads optical drive' },

    { id: 'bluray_backup', x: 800, y: 250, type: 'decision', label: 'RIPMETHOD = backup / backup_dvd?', detail: 'Blu-ray routing' },
    { id: 'bluray_backup_action', x: 700, y: 390, type: 'action', label: 'MakeMKV backup', detail: 'Create decrypted Blu-ray backup' },
    { id: 'bluray_mkv_action', x: 940, y: 390, type: 'action', label: 'MakeMKV MKV', detail: 'Extract individual MKV files' },

    { id: 'transcode', x: 445, y: 850, type: 'decision', label: 'Transcoding enabled?', detail: 'SKIP_TRANSCODE' },

    { id: 'retain', x: 800, y: 850, type: 'terminal', label: 'Retain ripping output', detail: 'Transcoding skipped' },

    { id: 'transcode_mkv', x: 50, y: 1050, type: 'terminal', label: 'Transcode MKVs', detail: 'Process individual MKV files' },
    { id: 'transcode_main', x: 445, y: 1050, type: 'terminal', label: 'Main feature', detail: 'Process only the main feature' },
    { id: 'transcode_all', x: 840, y: 1050, type: 'terminal', label: 'All eligible titles', detail: 'Process all eligible titles' }
];

const PIPELINE_EDGES = [
    ['disc', 'disc_type', ''],
    ['disc_type', 'dvd_backup_dvd', 'DVD'],
    ['disc_type', 'bluray_backup', 'Blu-ray'],

    ['dvd_backup_dvd', 'dvd_makemkv', 'YES'],
    ['dvd_backup_dvd', 'dvd_protection', 'NO'],
    ['dvd_protection', 'dvd_makemkv', 'YES'],
    ['dvd_protection', 'dvd_skip', 'NO'],
    ['dvd_skip', 'dvd_makemkv', 'YES'],
    ['dvd_skip', 'dvd_mkv', 'NO'],
    ['dvd_mkv', 'dvd_makemkv', 'YES'],
    ['dvd_mkv', 'dvd_direct', 'NO'],

    ['bluray_backup', 'bluray_backup_action', 'YES'],
    ['bluray_backup', 'bluray_mkv_action', 'NO'],

    ['dvd_makemkv', 'transcode', ''],
    ['dvd_direct', 'transcode', ''],
    ['bluray_backup_action', 'transcode', ''],
    ['bluray_mkv_action', 'transcode', ''],

    ['transcode', 'retain', 'NO'],
    ['transcode', 'transcode_mkv', 'YES'],
    ['transcode', 'transcode_main', ''],
    ['transcode', 'transcode_all', '']
];

ARM.modal.jobs.details.pipeline = {
    inited      : false,
	expanded	: false,

    init(job) {
        const _pipeline = ARM.modal.jobs.details.pipeline;
		const jobId = getJobIds(job).jobId;

		if (_pipeline.inited) return;
    },

    de_init() {
        const _pipeline = ARM.modal.jobs.details.pipeline;

        _pipeline.inited = false;

    },

    renderVisualMediaPipelineInfo() {
        const _pipeline = ARM.modal.jobs.details.pipeline;

		// validate job
		const job = ARM.modal.jobs.details.getJob();
		if (!job) { console.error('no job defined in pipeline modal'); return ''; }

        const rip = job.rip_info;
        if (!rip) return '';

        const backup        = rip.method === 'backup';
        const skipTranscode = rip.transcoder?.method === null;
        const skipStudio    = rip.studio === null;

        const activeNodes = new Set(['disc', 'disc_type']);
        const activeEdges = new Set();

        const activate = (from, to) => {
            activeNodes.add(from);
            activeNodes.add(to);
            activeEdges.add(`${from}:${to}`);
        };

        // Disc type branch.
        if (job.disctype === 'dvd') {
            activate('disc', 'disc_type');
            activate('disc_type', 'dvd_backup_dvd');

            const routes = {
                backup_dvd      : ['dvd_backup_dvd', 'dvd_makemkv'],
                protection      : ['dvd_backup_dvd', 'dvd_protection', 'dvd_makemkv'],
                skip_transcode  : ['dvd_backup_dvd', 'dvd_protection', 'dvd_skip', 'dvd_makemkv'],
                mkv             : ['dvd_backup_dvd', 'dvd_protection', 'dvd_skip', 'dvd_mkv', 'dvd_makemkv'],
                disc            : ['dvd_backup_dvd', 'dvd_protection', 'dvd_skip', 'dvd_mkv', 'dvd_direct']
            };

            const route = routes[rip.route] || [];

            for (let i = 0; i < route.length - 1; i++) {
                activate(route[i], route[i + 1]);
            }

            if (route.length) activate(route.at(-1), 'transcode');

        } else if (job.disctype === 'bluray') {
            activate('disc', 'disc_type');
            activate('disc_type', 'bluray_backup');
            activate('bluray_backup', backup ? 'bluray_backup_action' : 'bluray_mkv_action');
            activate(backup ? 'bluray_backup_action' : 'bluray_mkv_action', 'transcode');
        }

        // Transcoding selection.
        if (skipTranscode) {
            activate('transcode', 'retain');
        } else {
            const target = rip.transcoder.method === 'mkv'
                ? 'transcode_mkv'
                : rip.transcoder.method === 'main_feature'
                    ? 'transcode_main'
                    : 'transcode_all';
            activate('transcode', target);
        }

        // Unknown protection status is deliberately not treated as a failed condition.
        const nodeState = id => activeNodes.has(id) ? 'active' : 'inactive';

        const edges = PIPELINE_EDGES.map(([from, to, label]) => {
            const active = activeEdges.has(`${from}:${to}`);
            return `<div class="pipeline-edge ${active ? 'active' : ''}" data-from="${from}" data-to="${to}"></div>`;
        }).join('');

        const nodes = PIPELINE_NODES.map(node => {
            const active = activeNodes.has(node.id);
            const icon = node.type === 'decision' ? 'fa-code-branch'
                : node.type === 'terminal' ? 'fa-flag-checkered'
                : node.type === 'start' ? 'fa-compact-disc'
                : 'fa-gears';

            return `
                <div class="pipeline-node pipeline-${node.type} ${active ? 'active' : 'inactive'}" id="pipeline-${node.id}"
                    style="left:${node.x}px;top:${node.y}px">
                    <span class="pipeline-node-icon"><i class="fa-solid ${icon}"></i></span>
                    <span class="pipeline-node-text">
                        <strong>${node.label}</strong>
                        <small>${node.detail}</small>
                    </span>
                    ${active ? '<span class="pipeline-node-check"><i class="fa-solid fa-check"></i></span>' : ''}
                </div>`;
        }).join('');

        const edgeSvg = [...PIPELINE_EDGES].sort(([fromA, toA], [fromB, toB]) =>
                Number(activeEdges.has(`${fromA}:${toA}`)) -
                Number(activeEdges.has(`${fromB}:${toB}`))
            ).map(([from, to, label]) => {
            const source = PIPELINE_NODES.find(node => node.id === from);
            const target = PIPELINE_NODES.find(node => node.id === to);
            const active = activeEdges.has(`${from}:${to}`);

            const sx = source.x + 105;
            const sy = source.y + 70;
            const tx = target.x + 105;
            const ty = target.y;

            let path;
            let labelX = (sx + tx) / 2;
            let labelY = (sy + ty) / 2;

            if (from === 'transcode' && to === 'retain') {
                path = `M ${source.x + 210} ${source.y + 35} H ${target.x}`;
                labelX = (source.x + 210 + target.x) / 2;
                labelY = source.y + 25;
            } else if (from === 'transcode') {
                const branchY = 985;
                path = `M ${sx} ${sy} V ${branchY} H ${tx} V ${ty}`;
                labelY = branchY - 8;
            } else {
                const mid = (sy + ty) / 2;
                path = `M ${sx} ${sy} C ${sx} ${mid}, ${tx} ${mid}, ${tx} ${ty}`;
                labelY = mid - 5;
            }

            return `
                <g class="pipeline-connection ${active ? 'active' : ''}">
                    <path d="${path}" />
                </g>`;
        }).join('');

        const edgeLabels = PIPELINE_EDGES.map(([from, to, label]) => {
            if (!label) return '';

            const source = PIPELINE_NODES.find(node => node.id === from);
            const target = PIPELINE_NODES.find(node => node.id === to);

            const sx = source.x + 105;
            const sy = source.y + 70;
            const tx = target.x + 105;
            const ty = target.y;

            let x = (sx + tx) / 2;
            let y = (sy + ty) / 2;

            if (from === 'transcode' && to === 'retain') {
                x = (source.x + 210 + target.x) / 2;
                y = source.y + 35;
            } else if (from === 'transcode') {
                const branchY = 985;
                x = tx;
                y = branchY - 12;
            } else {
                const mid = (sy + ty) / 2;
                y = mid - 12;
            }

            const active = activeEdges.has(`${from}:${to}`);

            return `<span class="pipeline-edge-label ${active ? 'active' : ''}" style="left:${x}px;top:${y}px">${label}</span>`;
        }).join('');

        return `
            <div class="job-pipeline-info">
                <div class="pipeline-viewport">
                    <div class="pipeline-canvas">
                        <svg class="pipeline-connections" viewBox="0 0 1100 1300" aria-hidden="true">
                            ${edgeSvg}
                        </svg>
                        ${edgeLabels}
                        ${nodes}
                    </div>
                </div>
            </div>`;
    },

    renderVisualMediaPipelineInfoOverview(init) {
        const _pipeline = ARM.modal.jobs.details.pipeline;

		// validate job
		const job = ARM.modal.jobs.details.getJob();
        if (!job) { console.error('no job defined in pipeline modal'); return ''; }

        const description = job.rip_info?.description;
        if (!description) return '';

        return `
            <div class="job-pipeline-overview">
                <div class="pipeline-overview-item">
                    <i class="fa-solid fa-compact-disc"></i>
                    <span><strong>Rip:</strong> ${description.ripping}</span>
                </div>
                <div class="pipeline-overview-item">
                    <i class="fa-solid fa-film"></i>
                    <span><strong>Transcode:</strong> ${description.transcoding}</span>
                </div>
                <button type="button" class="pipeline-details-toggle">
                    <i class="fa-solid fa-diagram-project"></i>
                    Details 
                    <i class="fa-solid fa-chevron-down pipeline-details-chevron ${_pipeline.expanded ? 'rotated' : ''}"></i>
                </button>
                <div class="pipeline-details-content" ${_pipeline.expanded ? '' : 'hidden'}>
                    ${(_pipeline.expanded || init) ? _pipeline.renderVisualMediaPipelineInfo(job) : ''}
                </div>
            </div>`;
    },

    renderOverview(_modal, init) {
        const _pipeline = ARM.modal.jobs.details.pipeline;

		const job = ARM.modal.jobs.details.getJob();
		if (!job) { console.error('no job defined in pipeline modal'); return ''; }

        if (!_pipeline.inited)
            _pipeline.init(job);

        return ['dvd', 'bluray'].includes(job.disctype)
            ? _pipeline.renderVisualMediaPipelineInfoOverview(init)
            : '';
    },

    render(_modal) {
        const _pipeline = ARM.modal.jobs.details.pipeline;

		const job = _modal.getJob();
		if (!job) { console.error('no job defined in pipeline modal'); return ''; }

        if (!_pipeline.inited)
            _pipeline.init(job);

        const status        = job.status;
        const finished      = JobStateGroup.FINISHED.has(status);
        const failed        = status === JobState.FAILURE;
        const successful    = status === JobState.SUCCESS;

        const skipTranscode = job.rip_info?.transcoder.method === null;
        const skipStudio    = job.rip_info?.studio === null;

        // manual mode only available using MakeMKV as ripper.
        const makemkv_mode = job.rip_info?.ripper === 'makemkv';

        const currentIndex = finished
            ? JOB_PIPELINE_STAGES.length - 1
            : JOB_PIPELINE_STAGES.findIndex(stage => stage.status.includes(status));

        const steps = JOB_PIPELINE_STAGES.map((stage, index) => {
            const step_disabled = (skipTranscode && stage.status.some(s => [
                JobState.TRANSCODE_WAITING,
                JobState.TRANSCODE_ACTIVE
            ].includes(s)))
                || (skipStudio && stage.status.includes(JobState.STUDIO))
                || (!safe_bool(job.manual_mode) && stage.status.includes(JobState.VIDEO_WAITING))
                || (!makemkv_mode && stage.status.some(s => [
                    JobState.VIDEO_INFO_WAITING,
                    JobState.VIDEO_INFO,
                    JobState.VIDEO_WAITING,
                    JobState.VIDEO_RIPPING
                ].includes(s)));

            let state = 'pipeline-pending';
            let icon = stage.icon;

            if (step_disabled) {
                state   = 'step-disabled';
            } else if (finished && successful && index <= currentIndex) {
                state   = 'pipeline-done';
                icon    = 'fa-check';
            } else if (finished && failed && index === currentIndex) {
                state   = 'pipeline-failed';
                icon    = 'fa-xmark';
            } else if (!finished && currentIndex !== -1 && index < currentIndex) {
                state   = 'pipeline-done';
                icon    = 'fa-check';
            } else if (!finished && index === currentIndex) {
                state   = 'pipeline-current';
            }

            return `
                <div class="job-pipeline-step ${state}">
                    <span class="job-pipeline-icon">
                        <i class="fa-solid ${icon}" aria-hidden="true"></i>
                    </span>
                    <span class="job-pipeline-label">${stage.label}</span>
                </div>`;
        }).join('');

        return `
            <div class="job-status-pipeline" data-status="${status}" aria-label="Job status pipeline">
                ${steps}
            </div>
        `;
    }
};

$(document).on('click', '.pipeline-details-toggle', function () {
    const _pipeline = ARM.modal.jobs.details.pipeline;

    const job = ARM.modal.jobs.details.getJob();
    if (!job) return console.error('no job defined in pipeline modal');

    _pipeline.expanded = !_pipeline.expanded;
    $('.pipeline-details-content').prop('hidden', !_pipeline.expanded);
    $('.pipeline-details-chevron').toggleClass('rotated', _pipeline.expanded);

    if (_pipeline.expanded)
        $('pipeline-details-content').html(_pipeline.renderVisualMediaPipelineInfo(_pipeline.job));
});