import datetime as dt
import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

import agent


REPO = "student/snowbound"
TODAY = dt.date(2026, 12, 29)


def issue(number, *, state="open", due="2026-12-30", minutes=30):
    return {
        "number": number,
        "title": f"Study task {number}",
        "state": state,
        "milestone": {"due_on": f"{due}T00:00:00Z"} if due else None,
        "labels": [{"name": f"minutes:{minutes}"}] if minutes else [],
    }


class SnowboundRegressionTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.fixture = self.root / "issues.json"
        self.state = self.root / "snapshot.json"
        self.out = self.root / "report.html"

        # Prevent accidental subprocess discovery and network access.
        for target in ("agent.subprocess.check_output", "agent.build_opener"):
            guard = patch(target, side_effect=AssertionError("External access"))
            guard.start()
            self.addCleanup(guard.stop)

    def write_fixture(self, records):
        self.fixture.write_text(json.dumps(records), encoding="utf-8")

    def cli(self, *source):
        argv = [
            "agent.py", *source,
            "--repo", REPO,
            "--state", str(self.state),
            "--out", str(self.out),
            "--today", TODAY.isoformat(),
            "--budget", "30,30",
        ]
        with patch("sys.argv", argv), redirect_stdout(io.StringIO()), \
                redirect_stderr(io.StringIO()):
            try:
                agent.main()
            except SystemExit as exc:
                return exc.code
        return 0

    def cycle(self, records):
        self.write_fixture(records)
        return agent.run_cycle(
            agent.FixtureConnector(self.fixture),
            REPO, self.state, TODAY, [30, 30],
        )

    def assert_blank_source_rejected(self, *source):
        with patch.object(agent.GithubConnector, "discover") as discover, \
                patch.object(agent.GithubConnector, "read", return_value=[]) as read:
            status = self.cli(*source)
        discover.assert_not_called()
        read.assert_not_called()
        self.assertNotEqual(status, 0)
        self.assertFalse(self.state.exists())
        self.assertFalse(self.out.exists())

    def test_blank_fixture_never_falls_back_to_live(self):
        for value in ("", "   "):
            with self.subTest(value=value):
                self.assert_blank_source_rejected("--fixture", value)

    def test_blank_explicit_gateway_never_triggers_discovery(self):
        for value in ("", "   "):
            with self.subTest(value=value):
                self.assert_blank_source_rejected("--live", "--gateway", value)

    def assert_atomic_failure(self, operation):
        self.state.write_bytes(b"original snapshot")
        failure = OSError(f"injected {operation} failure")
        real_tempfile = tempfile.NamedTemporaryFile
        real_unlink = os.unlink
        handles = []

        def tracked_tempfile(*args, **kwargs):
            handle = real_tempfile(*args, **kwargs)
            handles.append(handle)
            if operation == "write":
                def fail_write(data):
                    raise failure
                handle.write = fail_write
            return handle

        def windows_unlink(path, *args, **kwargs):
            # Model Windows refusing deletion while a file is open.
            for handle in handles:
                if Path(path) == Path(handle.name) and not handle.closed:
                    raise PermissionError("Cannot delete an open file")
            return real_unlink(path, *args, **kwargs)

        try:
            with patch.object(agent.tempfile, "NamedTemporaryFile",
                              side_effect=tracked_tempfile), \
                    patch.object(agent.os, "unlink", side_effect=windows_unlink), \
                    patch.object(agent.os, "fsync",
                                 side_effect=failure if operation == "fsync" else None):
                with self.assertRaises(OSError) as raised:
                    agent.atomic_write(self.state, b"replacement")

            self.assertIs(raised.exception, failure)
            self.assertEqual(self.state.read_bytes(), b"original snapshot")
            self.assertTrue(all(handle.closed for handle in handles))
            self.assertEqual(set(self.root.iterdir()), {self.state})
        finally:
            for handle in handles:
                handle.close()

    def test_atomic_write_preserves_write_error_and_cleans_up_on_windows(self):
        self.assert_atomic_failure("write")

    def test_atomic_write_preserves_fsync_error_and_cleans_up_on_windows(self):
        self.assert_atomic_failure("fsync")

    def test_incomplete_open_issue_closing_is_reported_as_closed(self):
        self.cycle([issue(1, due=None, minutes=None)])
        result = self.cycle([issue(1, state="closed", due=None, minutes=None)])
        kinds = {c["kind"] for c in result["changes"] if c["id"] == 1}
        self.assertIn("closed", kinds)
        self.assertNotIn("metadata restored", kinds)
        self.assertNotIn("not returned (unknown)", kinds)

    def test_closed_issue_reopening_without_metadata_is_reported(self):
        self.cycle([issue(1, state="closed", due=None, minutes=None)])
        result = self.cycle([issue(1, due=None, minutes=None)])
        kinds = {c["kind"] for c in result["changes"] if c["id"] == 1}
        self.assertIn("reopened", kinds)
        self.assertNotIn("new", kinds)
        self.assertEqual([g["id"] for g in result["data_gaps"]], [1])
        self.assertEqual(result["plan"]["blocks"], [])

    def test_report_failure_does_not_advance_existing_snapshot(self):
        self.cycle([issue(1)])
        original = self.state.read_bytes()
        self.write_fixture([issue(1, state="closed")])

        # A directory cannot be replaced by the HTML report.
        self.out.mkdir()
        self.assertNotEqual(self.cli("--fixture", str(self.fixture)), 0)
        self.assertEqual(self.state.read_bytes(), original)

        self.out.rmdir()
        self.assertEqual(self.cli("--fixture", str(self.fixture)), 0)
        saved = json.loads(self.state.read_text(encoding="utf-8"))
        self.assertIn((1, "closed"),
                      [(c["id"], c["kind"]) for c in saved["changes"]])
        self.assertTrue(self.out.is_file())

    def test_report_failure_does_not_create_initial_snapshot(self):
        self.write_fixture([issue(1)])
        self.out.mkdir()
        self.assertNotEqual(self.cli("--fixture", str(self.fixture)), 0)
        self.assertFalse(self.state.exists())

    def test_overdue_work_is_distinguished_from_capacity_shortfall(self):
        tasks, _ = agent.normalize([
            issue(1, due="2026-12-28", minutes=20),
            issue(2, due="2026-12-29", minutes=40),
        ], REPO)
        result = agent.plan(tasks, TODAY, [15, 60])
        risks = {r["id"]: r for r in result["unplanned"]}

        self.assertEqual(risks[1]["minutes"], 20)
        self.assertRegex(risks[1]["reason"].lower(), r"overdue|past due|deadline passed")
        self.assertEqual(risks[2]["minutes"], 25)
        self.assertNotEqual(risks[1]["reason"], risks[2]["reason"])
        self.assertEqual(result["blocks"], [
            {"id": 2, "date": "2026-12-29", "minutes": 15},
        ])
        self.assertEqual(result["remaining"], [0, 60])

    def test_future_work_is_distinguished_from_in_horizon_shortfall(self):
        tasks, _ = agent.normalize([
            issue(1, due="2026-12-30", minutes=75),
            issue(2, due="2027-01-05", minutes=45),
        ], REPO)
        result = agent.plan(tasks, TODAY, [30, 30])
        risks = {r["id"]: r for r in result["unplanned"]}

        self.assertEqual(risks[1]["minutes"], 15)
        self.assertEqual(risks[2]["minutes"], 45)
        self.assertRegex(risks[2]["reason"].lower(), r"horizon|future|beyond")
        self.assertNotEqual(risks[1]["reason"], risks[2]["reason"])
        self.assertEqual(result["remaining"], [0, 0])

    def test_fixture_preserves_filtering_metadata_schedule_and_offline_html(self):
        valid = issue(3, minutes=45)
        valid["title"] = "<Study> & review"
        ambiguous = issue(4)
        ambiguous["labels"].append({"name": "minutes:60"})
        records = [
            valid,
            issue(2, state="closed", due=None, minutes=None),
            issue(1, due=None),
            ambiguous,
            {**issue(5), "pull_request": {}},
        ]
        self.write_fixture(records)
        original = self.fixture.read_bytes()

        with patch.object(agent.GithubConnector, "discover") as discover:
            self.assertEqual(self.cli("--fixture", str(self.fixture)), 0)
            discover.assert_not_called()

        result = json.loads(self.state.read_text(encoding="utf-8"))
        self.assertTrue(result["initial"])
        self.assertEqual(result["changes"], [])
        self.assertEqual(result["mode"], agent.FixtureConnector.mode)
        self.assertEqual([(t["id"], t["state"]) for t in result["tasks"]],
                         [(2, "closed"), (3, "open")])
        self.assertEqual(result["data_gaps"], [
            {"id": 1, "missing_due": True, "missing_minutes": False},
            {"id": 4, "missing_due": False, "missing_minutes": True},
        ])
        self.assertEqual(len(result["warnings"]), 2)
        self.assertEqual(result["plan"]["blocks"], [
            {"id": 3, "date": "2026-12-29", "minutes": 30},
            {"id": 3, "date": "2026-12-30", "minutes": 15},
        ])
        self.assertEqual(result["plan"]["remaining"], [0, 15])
        self.assertEqual(result["plan"]["unplanned"], [])
        report = self.out.read_text(encoding="utf-8")
        self.assertIn("&lt;Study&gt; &amp; review", report)
        self.assertNotIn("<Study>", report)
        self.assertNotIn("https://github.com/", report)
        self.assertEqual(self.fixture.read_bytes(), original)

    def test_fixture_metadata_restoration_and_disappearance_remain_distinct(self):
        self.cycle([issue(1, due=None), issue(2, minutes=None), issue(3)])
        result = self.cycle([issue(1), issue(3, minutes=None)])
        self.assertFalse(result["initial"])
        self.assertCountEqual(
            [(c["id"], c["kind"]) for c in result["changes"]],
            [
                (1, "metadata restored"),
                (2, "not returned (unknown)"),
                (3, "metadata incomplete"),
            ],
        )


if __name__ == "__main__":
    unittest.main()
