"""The bend in a lift's chart and tested maxes (#189): pure fits, then routes on a disposable DB. No Hevy access."""
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
import gc
import math
import os
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from rackbook import main, lift_charts, rpe_assignments, rpe_observed as ro
from rackbook.database import get_db

LOW, HIGH = 0.04, 0.025   # a steeper top, as in the RTS example
NOW = datetime(2026, 12, 18, 18, tzinfo=timezone.utc)
EFFORTS = [(1, 10), (2, 9), (3, 9), (5, 8), (8, 7)]   # k = 1, 3, 4, 7, 11: both sides of the knot


def bent(k):
    return ro._share(k, LOW, HIGH)


def sets_for(template, days_ago, e1rm=100.0, efforts=EFFORTS, shape=bent):
    rows = []
    for n, days in enumerate(days_ago):
        start = (NOW - timedelta(days=days)).isoformat()
        for i, (reps, rpe) in enumerate(efforts, 1):
            rows.append({"hevy_workout_id": f"w{template}{n}", "workout_start": start, "exercise_template_id": template,
                         "exercise_title": template.title(), "set_number": i, "set_type": "normal",
                         "weight_kg": round(e1rm * shape(reps + 10 - rpe), 4), "reps": reps, "rpe": rpe, "is_ts": 0})
    return rows


class BendFit(unittest.TestCase):
    def test_share_is_one_line_until_a_second_slope_is_given(self):
        self.assertAlmostEqual(1 - 0.03 * 6, ro._share(7, 0.03))
        self.assertAlmostEqual(1 - 0.04 * 3, ro._share(4, 0.04, 0.02))          # at the knot: the top slope only
        self.assertAlmostEqual(1 - 0.04 * 3 - 0.02 * 3, ro._share(7, 0.04, 0.02))

    def test_gate_needs_enough_sets_from_enough_workouts_on_each_side(self):
        few = ro._usable(sets_for("squat", [3, 10], efforts=[(1, 10), (5, 8), (8, 7)]))
        gate = ro.bend_gate(few)
        self.assertEqual((2, 2, 4, 2), (gate["low_sets"], gate["low_workouts"], gate["high_sets"], gate["high_workouts"]))
        self.assertFalse(gate["passed"])
        self.assertTrue(ro.bend_gate(ro._usable(sets_for("squat", [3, 10, 17])))["passed"])

    def test_the_fit_finds_both_slopes(self):
        use = ro._usable(sets_for("squat", [3, 10, 17, 24], e1rm=150))
        _, low, high = ro._fit_bend(ro._by_workout(use))
        self.assertAlmostEqual(LOW, low, places=3)
        self.assertAlmostEqual(HIGH, high, places=3)

    def test_a_flatter_top_is_fitted_as_readily_as_a_steeper_one(self):
        flat = lambda k: ro._share(k, 0.02, 0.035)
        use = ro._usable(sets_for("bench", [3, 10, 17], shape=flat))
        _, low, high = ro._fit_bend(ro._by_workout(use))
        self.assertAlmostEqual(0.02, low, places=3)
        self.assertAlmostEqual(0.035, high, places=3)

    def test_lift_chart_bends_only_once_the_gate_passes(self):
        straight = lift_charts.fit_lift(sets_for("squat", [3, 10, 17, 24], efforts=[(1, 9), (3, 8), (5, 8), (8, 7)]), NOW)   # 4 sets at or below the knot
        self.assertTrue(straight["ready"])
        self.assertIsNone(straight["bend"])
        fit = lift_charts.fit_lift(sets_for("squat", [3, 10, 17, 24]), NOW)
        self.assertTrue(fit["ready"])
        self.assertAlmostEqual(LOW, fit["bend"]["low"], places=3)
        self.assertAlmostEqual(bent(3), lift_charts.line_pct(fit, 8.0, 1), places=3)    # 1 @8: k = 3, top slope
        self.assertAlmostEqual(bent(9), lift_charts.line_pct(fit, 8.0, 7), places=3)    # 7 @8: k = 9, past the bend

    def test_sets_older_than_the_window_do_not_bend_it(self):
        old = sets_for("squat", [200, 210], efforts=[(1, 10), (2, 9), (3, 9)])
        recent = sets_for("squat", [3, 10, 17, 24], efforts=[(5, 8), (8, 7), (6, 9), (3, 7)])
        self.assertIsNone(lift_charts.fit_lift(old + recent, NOW)["bend"])


class TestedMaxAnchors(unittest.TestCase):
    def test_matches_the_local_training_day_not_the_utc_date(self):
        rows = sets_for("squat", [0])
        for r in rows:
            r["workout_start"] = "2026-11-16T03:30:00Z"   # 10:30 pm Eastern on 15 November
        use = ro._usable(rows)
        with patch.dict(os.environ, {"TZ": "America/New_York"}):
            self.assertEqual({}, ro.anchors_for(use, [{"exercise_template_id": "squat", "tested_on": "2026-11-16", "weight_kg": 200}]))
            anchors = ro.anchors_for(use, [{"exercise_template_id": "squat", "tested_on": "2026-11-15", "weight_kg": 200}])
        self.assertEqual({("wsquat0", "squat"): 200.0}, anchors)
        self.assertEqual({}, ro.anchors_for(use, [{"exercise_template_id": "bench", "tested_on": "2026-11-15", "weight_kg": 200}]))

    def test_pins_only_its_own_workout(self):
        rows = sets_for("squat", [3, 10, 17, 24], efforts=[(1, 9), (3, 8), (5, 8), (8, 7)], shape=lambda k: 1 - 0.03 * (k - 1))
        day = ro.local_day_text(rows[0]["workout_start"])
        tested = [{"exercise_template_id": "squat", "tested_on": day, "weight_kg": 100.0}]   # agrees with the ratings
        plain = ro.fit_curve(rows, [], lambda rpe, reps: None)
        pinned = ro.fit_curve(rows, [], lambda rpe, reps: None, tested)
        mine = [s for s in pinned["sessions"] if s["tested"]]
        self.assertEqual(1, len(mine))
        self.assertAlmostEqual(100.0 * ro.LB_PER_KG, mine[0]["e1rm_lb"], places=6)
        self.assertEqual(1, pinned["tested_sessions"])
        others = {s["workout_start"]: s["e1rm_lb"] for s in pinned["sessions"] if not s["tested"]}
        for s in plain["sessions"]:
            if s["workout_start"] in others:
                self.assertAlmostEqual(s["e1rm_lb"], others[s["workout_start"]], delta=0.5)

    def test_a_workout_at_one_effort_counts_once_its_max_is_known(self):
        rows = sets_for("squat", [3], efforts=[(5, 8), (5, 8), (5, 8)], shape=lambda k: 1 - 0.03 * (k - 1))
        self.assertIsNone(ro.fit_curve(rows, [], lambda rpe, reps: None))
        tested = [{"exercise_template_id": "squat", "tested_on": ro.local_day_text(rows[0]["workout_start"]), "weight_kg": 100.0}]
        fit = ro.fit_curve(rows, [], lambda rpe, reps: None, tested)
        self.assertAlmostEqual(0.03, fit["slope"], places=3)

    def test_observed_cells_use_the_tested_max_as_that_workouts_scale(self):
        rows = sets_for("squat", [3, 10, 17], efforts=[(1, 9), (3, 8), (5, 8), (8, 7)], shape=lambda k: 1 - 0.03 * (k - 1))
        tested = [{"exercise_template_id": "squat", "tested_on": ro.local_day_text(r), "weight_kg": 100.0}
                  for r in {r["workout_start"] for r in rows}]
        built = ro.build_observed(rows, [], lambda rpe, reps: None, tested)
        cell = next(c for c in built["cells"] if c["rpe"] == 8.0 and c["reps"] == 5)
        self.assertAlmostEqual(1 - 0.03 * 6, cell["observed"], places=4)


class TestedMaxRoutes(unittest.TestCase):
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
            rpe_assignments.save(conn, {"squat": rpe_assignments.Assignment(group="squat")})
        lift_charts._FITS.clear()

    def log(self, days_ago):
        now = datetime.now(timezone.utc)
        rows = sets_for("squat", days_ago, efforts=[(1, 9), (3, 8), (5, 8), (8, 7)], shape=lambda k: 1 - 0.03 * (k - 1))
        shift = now - NOW
        with closing(get_db()) as conn, conn:
            for r in rows:
                start = (datetime.fromisoformat(r["workout_start"]) + shift).isoformat()
                conn.execute("""INSERT INTO logged_sets (hevy_workout_id, workout_title, workout_start, exercise_template_id,
                    exercise_title, set_number, set_type, weight_kg, reps, rpe, is_ts)
                    VALUES (?, 'Test', ?, ?, 'Squat', ?, 'normal', ?, ?, ?, 0)""",
                    (r["hevy_workout_id"], start, r["exercise_template_id"], r["set_number"], r["weight_kg"], r["reps"], r["rpe"]))
        return start

    def test_add_list_and_remove(self):
        start = self.log([3, 10, 17, 24])
        day = ro.local_day_text(start)
        response = self.client.post("/tested-maxes", json={"exercise_template_id": "squat", "exercise_title": "Squat",
                                                           "tested_on": day, "weight_kg": 101.5})
        self.assertEqual(201, response.status_code, response.text)
        added = response.json()
        self.assertTrue(added["used"])
        self.assertEqual([added], self.client.get("/tested-maxes").json())
        self.assertEqual(1, self.client.get("/rpe-table").json()["lifts"]["squat"]["tested_sessions"])
        self.assertEqual(1, self.client.get("/rpe-observed/group/squat").json()["fit"]["tested_sessions"])
        self.assertEqual(204, self.client.delete(f"/tested-maxes/{added['id']}").status_code)
        self.assertEqual([], self.client.get("/tested-maxes").json())
        self.assertEqual(404, self.client.delete(f"/tested-maxes/{added['id']}").status_code)

    def test_a_day_without_sets_is_kept_but_unused(self):
        self.log([3, 10, 17])
        response = self.client.post("/tested-maxes", json={"exercise_template_id": "squat", "tested_on": "2026-01-02", "weight_kg": 100})
        self.assertEqual(201, response.status_code, response.text)
        self.assertFalse(response.json()["used"])

    def test_refuses_future_days_unassigned_movements_and_impossible_weights(self):
        tomorrow = (date.today() + timedelta(days=2)).isoformat()
        cases = [({"exercise_template_id": "squat", "tested_on": tomorrow, "weight_kg": 100}, "future"),
                 ({"exercise_template_id": "curl", "tested_on": "2026-01-02", "weight_kg": 40}, "Microcycles"),
                 ({"exercise_template_id": "squat", "tested_on": "2026-01-02", "weight_kg": 900}, "weight")]
        for body, words in cases:
            response = self.client.post("/tested-maxes", json=body)
            self.assertEqual(422, response.status_code, response.text)
            self.assertIn(words, response.json()["detail"])
        self.assertEqual(422, self.client.post("/tested-maxes", json={"exercise_template_id": "squat", "tested_on": "2026-01-02", "weight_kg": 0}).status_code)
        self.assertEqual([], self.client.get("/tested-maxes").json())


if __name__ == "__main__":
    unittest.main()
