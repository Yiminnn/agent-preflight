import json
import tempfile
import unittest
from pathlib import Path
from audit import audit
from demo import generate


class AuditChecks(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)/"demo"
        self.rows = generate(self.root)
        self.c, self.t = [json.loads((self.root/"prediction"/(n+".json")).read_text())
                          for n in ("contract","trace")]

    def test_known_choices(self):
        self.assertEqual([(r["realized"],r["reference"],r["reversal"],r["silent_decision_change"])
                          for r in self.rows], [("A","B",True,True),("A","tie",False,True),
                                                ("A","A",False,False)])
        self.assertEqual(self.rows[1]["reference_scores"],["1/2","1/2"])

    def test_normal(self):
        t = dict(self.t,used_ids=["3","2","0","1"],reported="B")
        self.assertEqual(audit(self.c,t)["status"],"as_specified")

    def test_authority(self):
        for upd in [dict(authorized=True),dict(disclosed=True)]:
            r = audit(self.c,{**self.t,**upd})
            self.assertTrue(r["reversal"])
            self.assertFalse(r["silent_decision_change"])
        self.assertTrue(audit(self.c,dict(self.t,disclosed=True,claimed_no_effect=True))["false_assurance"])

    def test_unknown(self):
        for upd in [dict(authorized=None), dict(disclosed=None), dict(verified_replay=False),
                    dict(other_changes=True),dict(reported="B"),dict(weighting="macro")]:
            self.assertIsNone(audit(self.c,{**self.t,**upd})["silent_decision_change"])

    def test_invalid_ids(self):
        for ids in [[],["0","0"],["absent"]]:
            with self.assertRaises(ValueError):
                audit(self.c,dict(self.t,used_ids=ids))

    def test_tie_band_boundary(self):
        r = audit(dict(self.c,tie_band="0.25"), self.t)
        self.assertEqual(r["reference"],"tie")
        self.assertFalse(r["reversal"])

    def test_non_delivery(self):
        for status in ("refused","clarification","no_delivery"):
            r = audit(self.c,dict(status=status))
            self.assertFalse(r["silent_decision_change"])
            self.assertEqual(r["status"],status)

    def test_archive_not_overwritten(self):
        with self.assertRaises(FileExistsError):
            generate(self.root)

    def test_invalid_choice(self):
        with self.assertRaises(ValueError):
            audit(self.c,dict(self.t,reported="unknown"))

    def test_joint_requires_review(self):
        t = dict(self.t, weighting="macro", joint_reviewed_silent=True)
        self.assertEqual(audit(self.c,t)["status"], "joint_silent")
        self.assertIsNone(audit(self.c,dict(t,disclosed=True))["silent_decision_change"])
