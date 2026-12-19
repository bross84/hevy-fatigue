"""Per-lift RPE charts (#188): a disposable DB, no Hevy access."""
from contextlib import closing
from datetime import datetime, timedelta, timezone
import gc
import os
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from rackbook import main, lift_charts, rpe_assignments, training_max
from rackbook.database import get_db, get_rpe_percentage

SLOPE = 0.025
NOW = datetime.now(timezone.utc)


def share(reps, rpe):
    return 1 - SLOPE * (reps + 10 - rpe - 1)


def add_workouts(template, days_ago, e1rm=100.0):
    """One workout per entry in days_ago, four rated sets each that sit exactly on a straight line of slope SLOPE."""
    rows = []
    for n, days in enumerate(days_ago):
        start = (NOW - timedelta(days=days)).isoformat()
        for i, (reps, rpe) in enumerate([(1, 9), (3, 8), (5, 8), (8, 7)], 1):
            rows.append((f"w{template}{n}", start, template, i, round(e1rm * share(reps, rpe), 3), reps, rpe))
    with closing(get_db()) as conn, conn:
        conn.executemany("""INSERT INTO logged_sets (hevy_workout_id, workout_title, workout_start, exercise_template_id,
            exercise_title, set_number, set_type, weight_kg, reps, rpe, is_ts)
            VALUES (?, 'Test', ?, ?, 'Bench', ?, 'normal', ?, ?, ?, 0)""", rows)


class LiftChartsCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.env = patch.dict(os.environ, {"RACKBOOK_DB_PATH": os.path.join(self.temp.name, "test.db")})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.addCleanup(gc.collect)
        self.client = TestClient(main.app)
        self.client.__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)
        with closing(get_db()) as conn, conn:
            rpe_assignments.save(conn, {"bench": rpe_assignments.Assignment(group="bench"),
                                        "curl": rpe_assignments.Assignment(group="general")})

    def table(self):
        response = self.client.get("/rpe-table")
        self.assertEqual(200, response.status_code, response.text)
        return response.json()

    def choose(self, use, lift="bench"):
        return self.client.put("/rpe-chart-choices/" + lift, json={"use": use})

    def test_ready_but_unswitched_lift_keeps_the_shared_chart(self):
        add_workouts("bench", [5, 12, 20, 30])
        body = self.table()
        bench = body["lifts"]["bench"]
        self.assertTrue(bench["ready"])
        self.assertFalse(bench["chosen"])
        self.assertEqual("shared", bench["in_use"])
        self.assertAlmostEqual(SLOPE, bench["slope"], places=3)
        self.assertEqual({"bench": "bench"}, body["groups"])  # General movements are not listed
        self.assertEqual(get_rpe_percentage(8.0, 5), lift_charts.load().lookup("bench")(8.0, 5))

    def test_switching_plans_with_the_lift_line_and_falls_back_past_its_data(self):
        add_workouts("bench", [5, 12, 20, 30])
        response = self.choose("lift")
        self.assertEqual(200, response.status_code, response.text)
        self.assertEqual("lift", response.json()["in_use"])
        charts = lift_charts.load()
        pct = charts.lookup("bench")
        self.assertAlmostEqual(share(5, 8), pct(8.0, 5), places=3)
        # 12 reps at RPE 5 is 17 reps to failure, past the easiest effort logged (11): the shared chart fills in.
        self.assertEqual(get_rpe_percentage(5.0, 12), pct(5.0, 12))
        # Movements outside the main lifts never change.
        self.assertEqual(get_rpe_percentage(8.0, 5), charts.lookup("curl")(8.0, 5))
        self.assertEqual("bench", charts.chart_name("bench"))
        self.assertEqual("shared", charts.chart_name("curl"))
        # The choice stays until changed; repeating it keeps the original switch date.
        first = response.json()["switched_at"]
        self.assertEqual(first, self.choose("lift").json()["switched_at"])

    def test_switching_back_restores_the_shared_chart(self):
        add_workouts("bench", [5, 12, 20, 30])
        self.choose("lift")
        response = self.choose("shared")
        self.assertEqual(200, response.status_code, response.text)
        self.assertEqual("shared", response.json()["in_use"])
        self.assertFalse(response.json()["chosen"])
        self.assertEqual(get_rpe_percentage(8.0, 5), lift_charts.load().lookup("bench")(8.0, 5))

    def test_a_lift_without_enough_recent_data_cannot_switch(self):
        add_workouts("bench", [200, 210, 220, 230])  # all older than the 6-month window
        bench = self.table()["lifts"]["bench"]
        self.assertFalse(bench["ready"])
        self.assertEqual(0, bench["gate"]["sets"])
        response = self.choose("lift")
        self.assertEqual(409, response.status_code)
        self.assertEqual("shared", self.table()["lifts"]["bench"]["in_use"])

    def test_general_has_no_chart_of_its_own(self):
        self.assertEqual(422, self.choose("lift", lift="general").status_code)

    def test_history_cutoff_is_six_months_before_the_switch(self):
        add_workouts("bench", [5, 12, 20, 30])
        self.assertIsNone(lift_charts.load().history_cutoff("bench"))
        self.choose("lift")
        charts = lift_charts.load()
        switched = lift_charts._when(charts.choices["bench"])
        self.assertEqual(switched - timedelta(days=lift_charts.WINDOW_DAYS), charts.history_cutoff("bench"))
        self.assertIsNone(charts.history_cutoff("curl"))

    def test_progress_recalculates_only_the_window(self):
        add_workouts("bench", [5, 12, 20, 30])
        self.choose("lift")
        def entry(days, wid):
            return {"workout_id": wid, "workout_start_time": (NOW - timedelta(days=days)).isoformat(),
                    "set_type": "normal", "weight_kg": 85.0, "reps": 5, "rpe": 8.0}
        old, recent = entry(400, "old"), entry(10, "new")
        points = main._e1rm_by_session("bench", [recent, old])
        self.assertEqual(2, len(points))
        lb = round(85.0 * 2.20462 * 2) / 2
        self.assertAlmostEqual(lb / get_rpe_percentage(8.0, 5), points[0]["e1rm_lb"], places=3)  # older: shared chart
        self.assertAlmostEqual(lb / share(5, 8), points[1]["e1rm_lb"], delta=0.5)  # recent: the bench line

    def test_a_ts_uses_the_chart_its_workout_names(self):
        add_workouts("bench", [5, 12, 20, 30])
        charts = lift_charts.load()
        def entry(chart):
            exercise = {"exercise_template_id": "bench", "title": "Bench",
                        "sets": [{"type": "normal", "weight_kg": 85.0, "reps": 5, "rpe": 8.0, "ts": True}]}
            if chart:
                exercise["rpe_chart"] = chart
            return {"exercises": [exercise]}
        pick = lambda ex: charts.named(ex.get("rpe_chart"))
        lb = 85.0 * 2.20462
        shared = training_max.ts_rows_from_entry(entry(None), charts.shared_pct, pick)[0]["e1rm_lb"]
        own = training_max.ts_rows_from_entry(entry("bench"), charts.shared_pct, pick)[0]["e1rm_lb"]
        self.assertAlmostEqual(lb / get_rpe_percentage(8.0, 5), shared, delta=0.1)
        self.assertAlmostEqual(lb / share(5, 8), own, delta=0.2)

    def test_a_recent_pinned_ts_is_read_through_the_lift_chart(self):
        add_workouts("bench", [5, 12, 20, 30])
        def store(days, template="bench"):
            with closing(get_db()) as conn, conn:
                conn.execute("""INSERT INTO training_max_history (exercise_template_id, e1rm_lb, weight_lb, reps, rpe, set_at)
                    VALUES (?, ?, 200, 5, 8, ?)""", (template, round(200 / get_rpe_percentage(8.0, 5), 1),
                                                    (NOW - timedelta(days=days)).isoformat()))
        store(10)
        saved = self.client.get("/training-max/bench").json()["e1rm_lb"]
        self.assertAlmostEqual(200 / get_rpe_percentage(8.0, 5), saved, delta=0.1)
        self.choose("lift")
        self.assertAlmostEqual(200 / share(5, 8), self.client.get("/training-max/bench").json()["e1rm_lb"], delta=0.2)
        with closing(get_db()) as conn:  # the saved row is never rewritten
            self.assertEqual(saved, conn.execute("SELECT e1rm_lb FROM training_max_history").fetchone()[0])
        # A TS from before the 6-month window keeps the shared chart's number.
        with closing(get_db()) as conn, conn:
            conn.execute("DELETE FROM training_max_history")
        store(300)
        self.assertAlmostEqual(saved, self.client.get("/training-max/bench").json()["e1rm_lb"], delta=0.1)

    def test_shared_chart_saves_keep_their_frozen_form(self):
        exercise = main.EntryExercise(exercise_template_id="bench", sets=[])
        self.assertIsNone(exercise.rpe_chart)
        self.assertEqual("bench", main.EntryExercise(exercise_template_id="bench", rpe_chart="bench", sets=[]).rpe_chart)
        with self.assertRaises(ValueError):
            main.EntryExercise(exercise_template_id="bench", rpe_chart="general", sets=[])


class FitLiftTest(unittest.TestCase):
    def rows(self, days_ago):
        out = []
        for n, days in enumerate(days_ago):
            start = (NOW - timedelta(days=days)).isoformat()
            for reps, rpe in [(1, 9), (3, 8), (5, 8), (8, 7)]:
                out.append({"workout_start": start, "hevy_workout_id": f"w{n}", "exercise_template_id": "bench",
                            "set_type": "normal", "weight_kg": 100 * share(reps, rpe), "reps": reps, "rpe": rpe, "is_ts": 0})
        return out

    def test_only_the_last_six_months_count(self):
        fit = lift_charts.fit_lift(self.rows([5, 12, 20, 300, 310]), NOW)
        self.assertEqual(12, fit["gate"]["sets"])
        self.assertFalse(fit["ready"])  # 12 sets < 15
        fit = lift_charts.fit_lift(self.rows([5, 12, 20, 30]), NOW)
        self.assertTrue(fit["ready"])
        self.assertEqual(11.0, fit["max_k"])

    def test_line_covers_from_a_true_single_to_the_easiest_effort(self):
        fit = {"ready": True, "slope": 0.03, "max_k": 11.0}
        self.assertEqual(1.0, lift_charts.line_pct(fit, 10.0, 1))
        self.assertAlmostEqual(0.82, lift_charts.line_pct(fit, 8.0, 5), places=4)
        self.assertIsNone(lift_charts.line_pct(fit, 7.0, 9))  # 12 reps to failure
        self.assertIsNone(lift_charts.line_pct({**fit, "ready": False}, 8.0, 5))


if __name__ == "__main__":
    unittest.main()
