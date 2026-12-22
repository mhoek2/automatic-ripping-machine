import { ARM } from '../modal.js';
import { getActiveJob, renderProgress } from '../../jobs/job.js';
import { startLogViewer } from '../../logs.js';

ARM.modal.jobs = ARM.modal.jobs || {};

// deprecate this modal soon (22-12-2026)
// move log viewer to job details modal?
ARM.modal.jobs.pipeline = {
	modal				: '#jobs_pipeline_modal',
	job					: null,
	job_id				: null,
	log_viewer			: null,
	pipeline_details	: {
		expanded : false
	},

	setJob(job) {
		const _modal = ARM.modal.jobs.pipeline;

		_modal.job = job;
	},

	getJob() {
		const _modal = ARM.modal.jobs.pipeline;

		return _modal.job;
	},

	open(options = {}) {
		const _modal = ARM.modal.jobs.pipeline;
		const job_id = options.jobId ?? null;

		if (!job_id)
			return;

		const job = getActiveJob(job_id);

		if (!job) {
			ARM.modal.hide(_modal.modal);
			return;
		}

		_modal.setJob(job)

		_modal.job_id = job_id;
		_modal.log_viewer = startLogViewer('tail', job.logfile);

		$('#jobs_pipeline_modal_title').text(`
			${job.title} (${job.year})
		`);

		ARM.modal.show(_modal.modal);
	},

	close() {
		const _modal = ARM.modal.jobs.pipeline;

		_modal.job 		= null;
		_modal.job_id	= null;

		// universal log viewer
		if (_modal.log_viewer && typeof _modal.log_viewer === 'function') {
			_modal.log_viewer();
		}
		_modal.log_viewer = null;

		// details.pipeline sub module
		if (typeof ARM.modal.jobs.details?.pipeline?.de_init === 'function')
			ARM.modal.jobs.details.pipeline.de_init();
	},

	renderJobProgressPipeline(){
		const _modal = ARM.modal.jobs.pipeline;

		// validate job
		const job = _modal.getJob();
		if (!job) return console.error('no job defined in details modal');

		// pipeline
		$(`${_modal.modal} .arm-modal-body #pipeline`).html(
			ARM.modal.jobs.details.pipeline.render(_modal)
		);

		// progress
		$(`${_modal.modal} .arm-modal-body #progress`).html(renderProgress(job));
	},

	update()
	{
		const _modal = ARM.modal.jobs.pipeline;

		if (!_modal.job_id)
			return

		const job = getActiveJob(_modal.job_id);

		// not active, no update
		if (!job)
			return;

		_modal.setJob(job);

		_modal.renderJobProgressPipeline();
	}
};

$(function() {
	const _modal = ARM.modal.jobs.pipeline;

	$(document).on('click', '[data-modal="jobs_pipeline"]', function () {
		_modal.open({
			jobId: $(this).attr('data-jobid')
		});

		_modal.update();
	});

	$(document).on(`arm:modal-close_${_modal.modal}`, function () {
		_modal.close();
	});

	$(document).on(`arm:modal-update_${_modal.modal}`, function () {
		_modal.update();
	});
});