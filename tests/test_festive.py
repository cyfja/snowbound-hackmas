import unittest, json
from pathlib import Path
from festive import festive_view

class FestiveTests(unittest.TestCase):
    def setUp(self):
        d=Path(__file__).resolve().parents[1]/'demo-output'
        self.before=json.loads((d/'before.report.json').read_text(encoding='utf-8'))
        self.after=json.loads((d/'after.report.json').read_text(encoding='utf-8'))
    def test_artifact_is_honest_and_counterfactual(self):
        h=festive_view(self.after,self.before)
        for required in ['45 min', '120 min', '165 min', 'SYNTHETIC', 'Nothing has been changed','Preview only','Reduce decoration']:
            self.assertIn(required,h)
        self.assertIn('aria-hidden="true"',h)
        self.assertIn('prefers-reduced-motion',h)
        self.assertNotIn('<script src=',h)
    def test_different_sources_rejected(self):
        self.before['repo']='elsewhere/test'
        with self.assertRaises(ValueError):
            festive_view(self.after,self.before)
    def test_data_driven_zero_gap(self):
        h=festive_view(self.before)
        self.assertIn('0 min',h)
        self.assertIn('No known in-horizon deadline gap',h)
