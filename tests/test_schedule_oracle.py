import datetime as dt
import itertools
import random
import unittest
from functools import lru_cache

from agent import plan, normalize_with_gaps
from coach import analyze

TODAY = dt.date(2026, 1, 1)
LIMIT = 960


def date(i):
    return (TODAY + dt.timedelta(days=i)).isoformat()


def task(i, minutes, due, state="open"):
    return {
        "id": i,
        "minutes": minutes,
        "due": date(due),
        "state": state,
        "title": f"Task {i}",
        "source": "",
    }


def report(tasks, cap):
    return {
        "as_of": date(0),
        "tasks": tasks,
        "plan": {"capacity": list(cap)},
        "data_gaps": [],
    }


def oracle(tasks, cap, repair=False):
    """
    Independent bounded DP.

    Schedule objective:
        maximize total minutes, then task allocations
        in (due,id) order, then earliest placement.

    Repair objective:
        maximize on-time minutes, minimize extra capacity,
        then prefer later additions.
    """
    H = len(cap)
    jobs = sorted(
        (t for t in tasks
         if t["state"] == "open"
         and (not repair or date(0) <= t["due"] <= date(H-1))),
        key=lambda t: (t["due"], t["id"]),
    )

    p = tuple(t["minutes"] for t in jobs)
    due = tuple(
        (dt.date.fromisoformat(t["due"]) - TODAY).days
        for t in jobs
    )
    n = len(jobs)

    if H > 4 or n > 4 or sum(p) > 12:
        raise ValueError("Oracle bound exceeded")

    @lru_cache(None)
    def dp(day, remaining):
        if day == H:
            return (0, 0, (), (0,) * n, ())

        budget = LIMIT if repair else cap[day]
        ranges = [
            range(min(r, budget) + 1) if day <= due[j]
            else range(1)
            for j, r in enumerate(remaining)
        ]

        best = best_key = None

        for allocation in itertools.product(*ranges):
            used = sum(allocation)
            if used > budget:
                continue

            rest = tuple(
                r - a for r, a in zip(remaining, allocation)
            )
            total, cost, extras, done, rows = dp(day + 1, rest)

            added = max(0, used - cap[day])
            candidate = (
                total + used,
                cost + added,
                (added,) + extras,
                tuple(a + b for a, b in zip(allocation, done)),
                (allocation,) + rows,
            )

            total2, cost2, extra2, done2, rows2 = candidate

            if repair:
                key = (
                    total2,
                    -cost2,
                    tuple(-x for x in extra2),
                )
            else:
                placement = tuple(
                    row[j] for j in range(n) for row in rows2
                )
                key = (total2, done2, placement)

            if best_key is None or key > best_key:
                best_key, best = key, candidate

        return best

    total, cost, extras, done, rows = dp(0, p)

    blocks = [
        {"id": job["id"], "date": date(d), "minutes": row[j]}
        for j, job in enumerate(jobs)
        for d, row in enumerate(rows)
        if row[j]
    ]

    unplanned = []
    for j, job in enumerate(jobs):
        left = p[j] - done[j]
        if left:
            reason = (
                "overdue (deadline already passed)" if due[j] < 0
                else "outside planning horizon" if due[j] >= H
                else "insufficient time before deadline"
            )
            unplanned.append({
                "id": job["id"],
                "minutes": left,
                "reason": reason,
            })

    return {
        "total": total,
        "loss": sum(p) - total,
        "cost": cost,
        "extras": list(extras),
        "blocks": blocks,
        "unplanned": unplanned,
        "remaining": [
            c - sum(row) for c, row in zip(cap, rows)
        ],
    }


def repair_oracle_large(tasks, cap):
    """
    Independent DP for larger estimates and the real 960 cap.
    State = outstanding minutes per task.
    Bounded to one job and two days for practical runtime.
    """
    jobs = [
        t for t in tasks
        if t["state"] == "open"
        and date(0) <= t["due"] <= date(len(cap) - 1)
    ]
    if len(jobs) != 1 or len(cap) > 2:
        raise ValueError("Large oracle bound exceeded")

    job = jobs[0]
    due = (dt.date.fromisoformat(job["due"]) - TODAY).days
    states = {job["minutes"]: (0, ())}

    for day, c in enumerate(cap):
        new = {}
        for left, (cost, extras) in states.items():
            maximum = min(left, LIMIT) if day <= due else 0
            for used in range(maximum + 1):
                added = max(0, used - c)
                value = (cost + added, extras + (added,))
                rest = left - used
                if rest not in new or value < new[rest]:
                    new[rest] = value
        states = new

    loss = min(states)
    cost, extras = states[loss]
    return loss, cost, list(extras)


class Verify(unittest.TestCase):
    def check_case(self, tasks, cap):
        expected = oracle(tasks, cap)
        actual = plan(tasks, TODAY, cap)

        for field in ("blocks", "unplanned", "remaining"):
            self.assertEqual(actual[field], expected[field],
                             (tasks, cap, field))

        self.assertEqual(actual["capacity"], cap)

        optimum = oracle(tasks, cap, repair=True)
        advice = analyze(report(tasks, cap))

        self.assertEqual(
            advice["remaining_deadline_shortfall"],
            optimum["loss"],
        )
        self.assertEqual(
            advice["all_in_horizon_deadlines_repairable"],
            optimum["loss"] == 0,
        )

        if optimum["loss"] == 0:
            self.assertEqual(
                advice["minimum_additional_minutes"],
                optimum["cost"],
            )
            self.assertEqual(
                advice["proposed_capacity"],
                [c + x for c, x in zip(cap, optimum["extras"])],
            )

        self.assertEqual(
            advice["next_action"],
            expected["blocks"][0] if expected["blocks"] else None,
        )

        self.assertEqual(
            advice["baseline_unplaced_minutes"], expected["loss"]
        )

    def test_exhaustive(self):
        for h in (1, 2):
            options = list(itertools.product(
                (1, 2), range(-1, h + 1)
            ))
            for cap in itertools.product(range(3), repeat=h):
                for a, b in itertools.product(options, repeat=2):
                    self.check_case(
                        [task(2, *b), task(1, *a)], list(cap)
                    )

    def test_random(self):
        rng = random.Random(42)
        for _ in range(200):
            h = rng.randint(1, 4)
            cap = [rng.randint(0, 4) for _ in range(h)]
            tasks = [
                task(i, rng.randint(1, 3),
                     rng.randint(-1, h + 1),
                     rng.choice(["open", "open", "closed"]))
                for i in range(1, rng.randint(1, 4) + 1)
            ]
            rng.shuffle(tasks)
            self.check_case(tasks, cap)

    def test_empty(self):
        self.check_case([], [0, 0])

    def test_completion_counterexample(self):
        tasks = [task(1, 2, 0), task(2, 1, 0), task(3, 1, 0)]
        self.assertEqual(
            plan(tasks, TODAY, [2])["blocks"],
            [{"id": 1, "date": date(0), "minutes": 2}],
        )

    def test_repair_limit(self):
        tasks = [task(1, 1000, 0)]
        cap = [0]
        a = analyze(report(tasks, cap))
        self.assertEqual(repair_oracle_large(tasks, cap),
                         (40, 960, [960]))
        self.assertFalse(a["all_in_horizon_deadlines_repairable"])
        self.assertEqual(a["minimum_additional_minutes"], 1000)
        self.assertEqual(a["remaining_deadline_shortfall"], 40)

    def test_no_wasted_repair(self):
        # A missed deadline must not allocate extra time on a later day.
        tasks = [task(1, 1000, 0)]
        cap = [0, 0]
        loss, cost, extras = repair_oracle_large(tasks, cap)
        self.assertEqual((loss, cost, extras), (40, 960, [960, 0]))
        a = analyze(report(tasks, cap))
        self.assertEqual(a["proposed_capacity"], extras)

    def test_late_repair_with_real_cap(self):
        tasks = [task(1, 1000, 1)]
        cap = [0, 0]
        self.assertEqual(repair_oracle_large(tasks, cap),
                         (0, 1000, [40, 960]))
        self.assertEqual(analyze(report(tasks, cap))["proposed_capacity"],
                         [40, 960])

    def test_invalid_capacity(self):
        for cap in ([], [-1], [961], [True], [1.5], [0] * 32):
            with self.assertRaises(ValueError):
                plan([], TODAY, cap)

    def test_metadata_gap(self):
        raw = [{
            "number": 1,
            "state": "open",
            "milestone": {"due_on": date(0)},
            "labels": [{"name": "minutes:5"},
                       {"name": "minutes:10"}],
        }]
        tasks, warnings, gaps = normalize_with_gaps(raw, "a/b")
        self.assertEqual(tasks, [])
        self.assertEqual(len(warnings), 1)
        self.assertTrue(gaps[0]["missing_minutes"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
