import copy
import datetime as dt
import unittest

from agent import plan
from coach import analyze
from showcase import view

TODAY = dt.date(2026, 12, 29)
D0 = "2026-12-29"
D1 = "2026-12-30"
PAST = "2026-12-28"


def task(i, due, minutes):
    return {
        "id": i,
        "title": f"Synthetic assignment {i}",
        "state": "open",
        "due": due,
        "minutes": minutes,
    }


def report(capacity, tasks, gaps=()):
    p = plan(tasks, TODAY, list(capacity))
    p["capacity"] = list(capacity)
    return {
        "repo": "demo/snowbound",
        "mode": "DEMO",
        "as_of": D0,
        "tasks": tasks,
        "plan": p,
        "changes": [],
        "warnings": [f"#{i} missing estimate" for i in gaps],
        "data_gaps": [{"id": i} for i in gaps],
    }


class RecoveryTests(unittest.TestCase):
    def check(self, r, minimum, proposed, remaining,
              overdue=(), gaps=()):
        original = copy.deepcopy(r)
        a = analyze(r)

        self.assertEqual(a["minimum_additional_minutes"], minimum)
        self.assertEqual(a["proposed_capacity"], proposed)
        self.assertEqual(a["remaining_deadline_shortfall"], remaining)
        self.assertEqual(
            a["all_in_horizon_deadlines_repairable"],
            remaining == 0,
        )
        self.assertEqual(a["overdue_task_ids"], list(overdue))
        self.assertEqual(a["data_gap_ids"], list(gaps))
        self.assertIs(a["counterfactual_only"], True)
        self.assertEqual(r, original)

        expected_extra = {
            (TODAY + dt.timedelta(days=i)).isoformat(): new - old
            for i, (old, new) in enumerate(
                zip(r["plan"]["capacity"], proposed)
            )
            if new > old
        }
        self.assertEqual(a["extra_by_date"], expected_extra)
        self.assertTrue(all(0 <= n <= 960 for n in proposed))
        return a

    def test_late_assignment(self):
        tasks = [task(1, D0, 60), task(2, D1, 90)]
        before = report([30, 120], tasks[1:])
        after = report([30, 120], tasks)

        self.check(before, 0, [30, 120], 0)
        a = self.check(after, 30, [60, 120], 0)

        self.assertEqual(a["baseline_unplaced_minutes"], 30)
        self.assertEqual(a["counterfactual_unplaced_minutes"], 0)
        self.assertEqual(a["bottlenecks"], [{
            "date": D0,
            "cumulative_demand": 60,
            "cumulative_capacity": 30,
            "shortfall": 30,
        }])
        self.assertEqual(a["next_action"]["id"], 1)
        self.assertEqual(a["next_action"]["minutes"], 30)
        self.assertEqual(a["next_action"]["date"], D0)

        # Extra time tomorrow cannot fix today's deficit.
        self.check(report([30, 150], tasks), 30, [60, 150], 0)

        # Reallocation preserves total capacity.
        self.check(report([60, 90], tasks), 0, [60, 90], 0)

        page = view(after, before)
        self.assertIn("Before: 90 planned · 0 unplaced", page)
        self.assertIn("2026-12-29: <b>+30 min</b>", page)

    def test_zero_capacity(self):
        tasks = [task(3, D1, 90)]
        a = self.check(report([0, 0], tasks), 90, [0, 90], 0)

        self.assertIsNone(a["next_action"])
        self.assertEqual(a["baseline_unplaced_minutes"], 90)
        self.assertEqual(a["counterfactual_unplaced_minutes"], 0)

        self.check(report([90, 0], tasks), 0, [90, 0], 0)
        self.check(report([0, 90], tasks), 0, [0, 90], 0)

    def test_overdue_is_irrecoverable(self):
        tasks = [task(4, PAST, 60)]
        for cap in ([120, 120], [420, 120]):
            with self.subTest(cap=cap):
                r = report(cap, tasks)
                a = self.check(r, 0, cap, 0, overdue=[4])
                self.assertEqual(a["bottlenecks"], [])
                self.assertEqual(a["baseline_unplaced_minutes"], 60)
                self.assertEqual(
                    a["counterfactual_unplaced_minutes"], 60
                )
                self.assertIn("Overdue: #4", view(r))

    def test_missing_estimate(self):
        known = [task(6, D0, 45)]
        r = report([30, 60], known, gaps=[5])
        self.check(r, 15, [45, 60], 0, gaps=[5])
        self.assertIn("#5 missing estimate", view(r))

        completed = known + [task(5, D0, 60)]
        self.check(report([30, 60], completed), 75, [105, 60], 0)

    def test_daily_ceiling(self):
        r = report([60, 60], [task(7, D0, 1200)])
        a = self.check(r, 1140, [960, 60], 240)
        self.assertEqual(a["extra_by_date"], {D0: 900})
        self.assertEqual(a["baseline_unplaced_minutes"], 1140)
        self.assertEqual(a["counterfactual_unplaced_minutes"], 240)
        self.assertIn("240 min would remain", view(r))

        # Separate hypothetical report with an agreed extension.
        extended = report([60, 60], [task(7, D1, 1200)])
        self.check(extended, 1080, [240, 960], 0)

    def test_multiple_deadlines(self):
        tasks = [task(8, D0, 90), task(9, D1, 120)]
        a = self.check(report([30, 60], tasks), 120, [90, 120], 0)

        self.assertEqual(a["extra_by_date"], {D0: 60, D1: 60})
        self.assertEqual(
            [b["shortfall"] for b in a["bottlenecks"]],
            [60, 120],
        )
        self.check(report([30, 180], tasks), 60, [90, 180], 0)
        self.check(report([90, 120], tasks), 0, [90, 120], 0)


if __name__ == "__main__":
    unittest.main()
