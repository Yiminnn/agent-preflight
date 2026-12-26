import json
import tempfile
import unittest
from pathlib import Path
from demo import Project, HERE
from demo_data import main
import sys
sys.path.insert(0, str(HERE))
from hook import problems


class Trial(unittest.TestCase):
    def test_jsonl(self):
        main()

    def test_formats(self):
        for name, first, last in [("out/s.csv", "text\nlong\n", "text\nx\n"),
                                  ("out/s.json", '{"text":"long"}', '{"text":"x"}')]:
            with tempfile.TemporaryDirectory() as tmp:
                p = Project(Path(tmp), {"mode":"block", "required_text": {name:["text"]}})
                self.assertEqual(p.call(path=name, value=first), "PASS")
                self.assertIn("shortened", p.call(path=name, value=last))

    def test_invalid(self):
        for bad in [[], {"../x.csv":["x"]}, {"a.csv":[]}, {"a.json":["a..b"]}]:
            self.assertTrue(problems({"required_text":bad}))

    def test_missing_and_malformed(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Project(Path(tmp), {"required_text":{"out/a.json":["x"]}})
            for text, warning in [("[]","no records"), ("{","parsed"), ('[{"x":1.5}]',"non-text")]:
                self.assertIn(warning, p.call(path="out/a.json",value=text))

    def test_deny_with_warning(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Project(Path(tmp), {"mode":"block","deny_commands":["danger"],"watch_commands":["danger"]})
            self.assertIn("BLOCK", p.call("danger"))
