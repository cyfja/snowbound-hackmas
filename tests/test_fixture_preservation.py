import datetime as dt
import json
import tempfile
import unittest
from pathlib import Path
from agent import FixtureConnector, run_cycle
class FixturePreservationTests(unittest.TestCase):
    def test_fixture_cannot_be_state(self):
        with tempfile.TemporaryDirectory() as d:
            f=Path(d)/"issues.json"
            f.write_text("[]",encoding="utf-8")
            with self.assertRaisesRegex(ValueError,"fixture"):
                run_cycle(FixtureConnector(f),"test/study",f,dt.date(2026,12,29),[60])
            self.assertEqual(f.read_text(),"[]")
    def test_fixture_cannot_be_html(self):
        with tempfile.TemporaryDirectory() as d:
            f=Path(d)/"issues.json"
            f.write_text("[]",encoding="utf-8")
            state=Path(d)/"state.json"
            with self.assertRaisesRegex(ValueError,"fixture"):
                run_cycle(FixtureConnector(f),"test/study",state,dt.date(2026,12,29),[60],out_path=f)
            self.assertEqual(f.read_text(),"[]")
            self.assertFalse(state.exists())