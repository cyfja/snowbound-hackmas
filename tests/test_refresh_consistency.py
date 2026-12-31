"""Offline regressions for incomplete reads and interrupted refreshes."""
import datetime as dt
import io
import os
import tempfile
import unittest
from http.client import HTTPResponse
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlsplit

import agent


def issue(n, title="study"):
    return {"number": n, "title": title, "state": "open",
            "milestone": {"due_on": "2026-12-29"}, "labels": [{"name": "minutes:1"}]}


class RefreshConsistencyTests(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.state = Path(root.name) / "state.json"
        self.out = Path(root.name) / "report.html"

    def cycle(self, get):
        source = agent.GithubConnector("http://sprite.internal/v1/gateway/mock", get=get)
        return agent.run_cycle(source, "example/study", self.state, dt.date(2026, 12, 28),
                               [240], out_path=self.out)

    def pair(self):
        return self.state.read_bytes(), self.out.read_bytes()

    def test_pagination_shift_and_edits_do_not_replace_previous_pair(self):
        start = [issue(n) for n in range(1, 103)]
        for change, updated in [
            ("delete", start[1:]),
            ("edit", [issue(1, "first"), *start[1:-1], issue(102, "last")]),
            ("append", start + [issue(103)]),
        ]:
            with self.subTest(change=change):
                self.cycle(lambda url: [issue(1)])
                before = self.pair()
                calls = []

                def get(url):
                    page = int(parse_qs(urlsplit(url).query)["page"][0])
                    calls.append(page)
                    rows = start if len(calls) == 1 else updated
                    return rows[100*(page-1):100*page]

                if change == "append":
                    result = self.cycle(get)
                    self.assertEqual([t["id"] for t in result["tasks"]], list(range(1, 104)))
                else:
                    with self.assertRaisesRegex(ValueError, "pagination"):
                        self.cycle(get)
                    self.assertEqual(self.pair(), before)

    def test_partial_second_page_even_if_valid_json(self):
        self.cycle(lambda url: [issue(101)])
        before = self.pair()
        for status, size in [(206, 2), (200, 4)]:
            with self.subTest(status=status), patch.object(agent, "build_opener") as opener:
                sock = Mock()
                sock.makefile.return_value = io.BytesIO(
                    f"HTTP/1.1 {status} reply\r\nContent-Length: {size}\r\n\r\n[]".encode())
                response = HTTPResponse(sock)
                response.begin()
                opener.return_value.open.return_value = response

                def get(url):
                    if parse_qs(urlsplit(url).query)["page"] == ["1"]:
                        return [issue(n) for n in range(1, 101)]
                    return agent.get_json(url)

                with self.assertRaises(ValueError):
                    self.cycle(get)
                self.assertEqual(opener.return_value.open.call_count, 1)
                self.assertEqual(self.pair(), before)

    def test_state_replace_failure_restores_or_removes_report(self):
        replace = os.replace

        def fail_state(src, dest):
            if Path(dest) == self.state:
                raise OSError("injected state failure")
            replace(src, dest)

        for existing in (False, True):
            with self.subTest(existing=existing):
                if existing:
                    self.cycle(lambda url: [issue(1, "original")])
                    before = self.pair()
                with patch.object(agent.os, "replace", side_effect=fail_state):
                    with self.assertRaisesRegex(OSError, "injected state failure"):
                        self.cycle(lambda url: [issue(1, "changed")])
                if existing:
                    self.assertEqual(self.pair(), before)
                else:
                    self.assertFalse(self.state.exists())
                    self.assertFalse(self.out.exists())

    def test_overlapping_refresh_cannot_split_the_pair(self):
        replace = os.replace
        attempted = []

        def interleave(src, dest):
            replace(src, dest)
            if Path(dest) == self.out and not attempted:
                attempted.append(True)
                with self.assertRaisesRegex(RuntimeError, "locked"):
                    self.cycle(lambda url: [issue(1, "B")])

        with patch.object(agent.os, "replace", side_effect=interleave):
            result = self.cycle(lambda url: [issue(1, "A")])
        self.assertTrue(attempted)
        self.assertEqual(self.out.read_bytes(), agent.render_html(result).encode())
        self.assertIn(b'"title": "A"', self.state.read_bytes())
        self.cycle(lambda url: [issue(1, "retry")])
