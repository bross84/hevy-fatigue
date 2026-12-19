# Selectors the dashboard scripts use (keep these names in the redesign)

Taken 2026-12-19 from static/index.html and static/*.js (getElementById, querySelector, querySelectorAll, closest).

## IDs
ai-address-field ai-api-key-input ai-base-url-input ai-chat-clear ai-chat-context-preview ai-chat-context-toggle ai-chat-input ai-chat-messages ai-chat-options ai-chat-options-toggle ai-chat-send ai-chat-status ai-chat-unconfigured ai-context-fill ai-context-meter ai-context-note ai-context-percent ai-context-track ai-conversation-select ai-daily-retry ai-equipment-grid ai-equipment-notes ai-equipment-save ai-equipment-status ai-equipment-summary ai-evidence-date ai-model-input ai-model-note ai-model-price ai-model-suggestions ai-program-setup ai-program-setup-link ai-provider-select ai-review-delete ai-review-delete-cancel ai-review-delete-confirm ai-review-delete-ok ai-training-review api-key-current api-key-input api-key-result archived-workouts-wrap bar-arms bar-post bar-pull bar-push bar-quad bottom-nav-more bottom-sheet-scrim btn-remove-ai-key btn-save-key btn-test-key checkin-edit-toggle checkin-form checkin-modal-body checkin-modal-close checkin-modal-scrim checkin-prompt-banner checkin-prompt-btn checkin-readonly checkin-status ci-date ci-jl ci-ju ci-r ci-sa ci-sp ci-spl ci-spu ci-sq ci-submit ci-t daily-coach-review dashboard-pattern-card dashboard-readiness-summary dashboard-recent-card dashboard-title dashboard-today-workout dashboard-vf-card dashboard-vf-custom-range dashboard-vf-end-date dashboard-vf-note dashboard-vf-start-date dashboardDate dvf-legend-signal edit-modal ex-conflict-body ex-conflict-chevron ex-conflict-wrap ex-count ex-info-box ex-info-chevron ex-override-canonical-title ex-override-dropdown ex-override-form ex-override-save-btn ex-override-search-input ex-override-status ex-search ex-sort ex-table-wrap ex-unreviewed exm-back-btn exm-detail exm-detail-content exm-list exm-movement-trend exm-search exm-summary hevyBackupCounts hevyBackupModes hevyBackupState hevyBackupStatus host-topbar hostCloseMenu hostMenu hostNavScrim hostSidebar joint-call-notice joint-evidence-card le-jl le-ju le-r le-sa le-sp le-spl le-spu le-sq le-t log-count log-modal log-modal-status log-modal-subtitle log-modal-title log-wrap lv-r lv-t modal-auto-note modal-save modal-title movement-trend-card movement-trend-home mv- mv-arms mv-canonical-name mv-cond mv-post mv-pull mv-push mv-quad mvt-chart mvt-chart-wrap mvt-clear-btn mvt-dropdown mvt-loading mvt-metric-selector mvt-placeholder mvt-search-input mvt-search-wrap mvt-window-selector pct-feedback session-log-end session-log-wrap setup-banner sync-btn sync-full-btn sync-note sync-status tab- tab-dashboard tab-exercise-metrics tab-exercises theme-toggle today-joint-card today-pattern-fatigue-card today-readiness-chart today-readiness-legend-swatch today-readiness-trend-card weekly-review-card 

## Query selectors
- `#ai-equipment-grid input:checked`
- `#dashboard-vf-legend span span`
- `#dashboard-vf-range-btns button`
- `#dashboard-vf-range-btns button[data-dashboard-vf-range]`
- `#dashboard-vf-signal-btns button[data-dvf-signal]`
- `#ex-override-search-wrap`
- `#ex-sort button`
- `#hostSidebar .nav-tab`
- `#mvt-search-wrap`
- `#today-pattern-range button`
- `#today-pattern-range button[data-pattern-range]`
- `#today-pattern-signal button`
- `#today-pattern-signal button[data-pattern-signal]`
- `*`
- `.ai-chat-bubble`
- `.ai-chat-placeholder`
- `.alert-success`
- `.archived-item`
- `.bottom-nav-btn[data-tab]`
- `.bottom-sheet-item[data-tab]`
- `.dashboard-wrap`
- `.exm-filter-btn`
- `.exm-filter-btn.active`
- `.exm-header`
- `.mvt-dropdown-item`
- `.nav-tab`
- `.pf-tooltip`
- `.session-detail-btn`
- `.session-detail-note`
- `.session-detail-wrap`
- `.session-edit-btn`
- `.session-edit-status`
- `.session-edit-wrap`
- `.session-log-count`
- `.session-log-item`
- `.session-log-list`
- `.session-log-title`
- `.session-soreness-cancel`
- `.session-soreness-editor`
- `.session-soreness-save`
- `.session-weight-editor`
- `.session-weight-fix`
- `.session-weight-fix-note`
- `.sv-duration`
- `.sv-set-weight`
- `.sv-srpe`
- `.tab-content`
- `.tip-icon`
- `.tip-icon.show`
- `.vf-chart-wrap`
- `[data-level]`
- `[data-theme-btn]`
- `a`
- `button`
- `button, input`
- `button[data-ci-field][data-value]`
- `button[data-metric]`
- `button[data-window]`
- `div`
- `fieldset`
- `input`
- `main`
