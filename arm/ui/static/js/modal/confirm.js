import { ARM } from './modal.js';

ARM.modal.confirm = {
	modal: '#confirm_modal',
	state: {
		href        : '',
		activeJob   : null,
		actionType  : null,
	},

	_ACTION: {
		dbedit: {
			title		: 'Enable database editing?',
			message		: 'This can be dangerous if you don\'t know what you\'re doing. You could delete all your database entries if you\'re not careful. Are you sure you want to continue?',
			confirm		: 'I understand, continue',
			buttonClass	: 'arm-button-danger',
			storageKey	: 'acknowledge_db_edits'
		},
		abandon: {
			title		: 'Abandon this job?',
			message		: 'This job will be abandoned. Are you sure you want to continue?',
			confirm		: 'Abandon job',
			buttonClass	: 'arm-button-danger',
			href		: jobId => `json?mode=abandon&job=${encodeURIComponent(jobId)}`,
			loading		: 'Abandoning job ..',
			success		: 'Job was successfully abandoned',
			error		: 'Failed to abandon the job. Please try again.',
            // only remove job card when on homepage
			removeJob   : ['/', '/index.html'].includes(window.location.pathname),
			expectedMode: 'abandon'
		},
		delete: {
			title		: 'Delete this job?',
			message		: 'This job and its associated database records will be deleted. This action cannot be undone. Are you sure you want to continue?',
			confirm		: 'Delete job',
			buttonClass	: 'arm-button-danger',
			href		: jobId => `json?mode=delete&job=${encodeURIComponent(jobId)}`,
			loading		: 'Deleting job ..',
			success		: 'Job was successfully deleted',
			error		: 'Failed to delete the job. Please try again.',
			removeJob	: true,
			expectedMode: 'delete'
		},
		fixperms: {
			title		: 'Fix this job\'s folder permissions?',
			message		: 'This will try to set the chmod values from your arm.yaml. It won\'t always work; you may need to do this manually.',
			confirm		: 'Fix Permissions',
			buttonClass	: 'arm-button-primary',
			href		: jobId => `json?mode=fixperms&job=${encodeURIComponent(jobId)}`,
			loading		: 'Fixing folder permissions...',
			success		: 'Job folder permissions were successfully fixed',
			error		: 'Failed to fix folder permissions. Please try again.',
			expectedMode: 'fixperms'
		}
	},

    get_value(value, idx) {
        return Array.isArray(value) ? (value[idx] ?? value[0]) : value;
    },

    set_button(dom_element, action, idx) {
        return $(dom_element)
            .attr('id', 'confirm')
            .attr('data-confirm-idx', idx)
            .text( this.get_value(action.confirm, idx) )
            .removeClass('arm-button-danger arm-button-primary')
            .addClass(`arm-button ${this.get_value(action.buttonClass, idx)}`)
            .prop('disabled', false);
    },

	open(options = {}) {
		const type = options.type;
		const action = ARM.modal.confirm._ACTION[type];

		if (!action) {
			console.warn(`Unknown modal action: ${type}`);
			return;
		}

		ARM.modal.confirm.state.activeJob = options.jobId ?? null;
		ARM.modal.confirm.state.actionType = type;

		$('#confirm_modal_title').text(action.title);
		$('#m-body').text(action.message);

        let confirm_idx = 0;
        this.set_button('#confirm', action, confirm_idx);

        // Additional confirm buttons
        if (Array.isArray(action.confirm)) {
            for (const i in action.confirm) {
                confirm_idx = parseInt(i);

                if (confirm_idx === 0) 
                    continue;

                $('.arm-modal-footer').append(
                    this.set_button('<button>', action, confirm_idx)
                );
            }
        }

		$('#m-body .arm-modal-loading, #m-body .arm-modal-error').remove();

		ARM.modal.show(ARM.modal.confirm.modal);
	}
};

$(function() {
	$(document).on('click', '[data-modal="confirm"]', function() {
		const button = $(this);
		const type = button.attr('data-type');
		const jobId = button.attr('data-jobid');
		const action = ARM.modal.confirm._ACTION[type];

		if (!action) {
			console.warn(`Unknown modal action: ${type}`);
			return;
		}

		ARM.modal.confirm.open({
			type,
			jobId
		});
	});

	$(document).on('click', `${ARM.modal.confirm.modal} #confirm`, function() {
		const state = ARM.modal.confirm.state;
		const action = ARM.modal.confirm._ACTION[state.actionType];

		if (action?.storageKey) {
			ARM.storage.set(action.storageKey, true);
			ARM.modal.hide(ARM.modal.confirm.modal);
			return;
		}

        const confirm_idx   = parseInt($(this).attr('data-confirm-idx')) || 0;
		state.href          = ARM.modal.confirm.get_value(action.href, confirm_idx) || null;
        
        // set job id in url if required
        state.href = typeof state.href === 'function' ? state.href(state.activeJob) : (state.href || '');

		$(document).trigger('arm:modal-confirm', [state]);
	});

	$(document).on('arm:modal-confirm', function(e, state) {
		const action = ARM.modal.confirm._ACTION[state.actionType];

		if (!action || !state.href) {
			return;
		}

		const body = $('#m-body');
		const confirmButton = $('#save-yes');

		body.find('.arm-modal-loading, .arm-modal-error').remove();

		body.append(
			$('<div>', { class: 'arm-modal-loading' }).append(
				$('<i>', {
					class: 'fa-solid fa-spinner fa-spin',
					'aria-hidden': 'true'
				}),
				$('<span>').text(action.loading || 'Processing ..')
			)
		);

		confirmButton.prop('disabled', true);

		$.get(state.href)
			.done(function(data) {
				if (!data.success || (action.expectedMode && data.mode !== action.expectedMode)) {
					body.append(
						$('<p>', {
							class	: 'arm-modal-error',
							role	: 'alert'
						}).text(action.error || 'The action failed. Please try again.')
					);
					return;
				}

				if (action.removeJob && state.activeJob !== null) {
					$(`#jobId${state.activeJob}`).remove();
				}

				ARM.modal.hide(ARM.modal.confirm.modal);
			})
			.fail(function() {
				body.append(
					$('<p>', {
						class: 'arm-modal-error',
						role: 'alert'
					}).text(action.error || 'The request failed. Please try again.')
				);
			})
			.always(function() {
				confirmButton.prop('disabled', false);
				body.find('.arm-modal-loading').remove();
			});
	});
});