# Known test failures baseline (2026-12-19, dev at d50d091)

Recorded on the desktop (Windows, Python 3.12) before the dashboard redesign. A run is at baseline when it fails
exactly these tests and nothing else. None of them touch the dashboard files split out in #315.

## `python -X utf8 -m unittest discover -s tests` — 577 run, 7 failures (#300)

All in `tests/test_host_lifespan.py` (`HostLifespanTests`); each starts a preview app in a subprocess and the
subprocess fails during startup on this machine.

- `test_preview_fixture_layers` (module='preview_app')
- `test_preview_fixture_layers` (module='coaching_preview')
- `test_preview_fixture_layers` (module='dashboard_preview')
- `test_preview_fixture_layers` (module='joint_preview')
- `test_preview_fixture_layers` (module='plan_change_preview')
- `test_preview_fixture_layers` (module='weekly_compact_preview')
- `test_preview_seed_failure_stops_alerts`

## `python -X utf8 -m unittest discover -s rackbook/tests -t .` — 719 run, 1 error

- `rackbook.tests.test_rest_alerts.RestAlertsTest.test_real_signing_and_encryption_before_http`:
  `ModuleNotFoundError: No module named 'pywebpush'` (the package is not installed in this local Python; it is in the
  image).

## JavaScript

All `tests/*.cjs` and `rackbook/tests/*.cjs` pass.

## Browser console: the "usual 404"

Every dashboard load requests `GET /api/readiness/today`. When there is no check-in for today the server answers
404 on purpose, and the page shows "No check-in recorded today". The browser logs that as a failed resource load. It
is expected, not a fault, and it disappears once today's check-in is saved.
