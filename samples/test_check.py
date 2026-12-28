"""Offline regression tests for the sample comparison."""
import csv
import json
import tempfile
import unittest
from pathlib import Path

from check import ROOT, check, compare


class ComparisonTests(unittest.TestCase):
    def test_all_reference_files(self):
        with (ROOT / "expected/labels.csv").open(encoding="utf8") as source:
            rows = list(csv.DictReader(source))
        for row in rows:
            with self.subTest(file=row["file"]):
                self.assertTrue((ROOT / "proposals" / row["file"]).is_file())
                if row["label"] != "bad_file":
                    result = check(row, [ROOT / "expected"])
                    self.assertTrue(result)
                    self.assertTrue(all(status == "match" for _, status, *_ in result))

    def test_fields(self):
        row = {"label": "send_to_staff", "type_also_ok": "Market; Community"}
        expected = dict(type="Festival", venue="Road", date=None, people=1,
                        score_facts={"ages": ["25_44", "15_24"]}, packages=[{"amount": None}])
        actual = dict(type="Community", venue="Road, Kampot", people=True,
                      score_facts={"ages": ["15_24", "25_44"]}, packages=[{"amount": 0}])
        errors = {k: s for k, s, *_ in compare(row, expected, actual) if s != "match"}
        self.assertEqual(errors, {"venue": "review", "date": "wrong", "people": "wrong",
                                  "packages[0].amount": "wrong"})

    def test_rejection_flags_only(self):
        data = dict(is_proposal=True, is_single_event=False, people=5)
        result = list(compare({"label": "say_no"}, data, dict(data, people=2)))
        self.assertEqual([s for _, s, *_ in result], ["match", "match"])

    def test_failure_requires_evidence_and_latest_run_wins(self):
        row = {"file": "broken.pdf", "label": "bad_file"}
        with tempfile.TemporaryDirectory() as tmp:
            old = Path(tmp)
            new = old / "new"
            new.mkdir()
            self.assertIsNone(check(row, [old]))
            (old / "broken.json").write_text(json.dumps({}))
            self.assertEqual(check(row, [old])[0][1], "wrong")
            (new / "broken.failed").touch()
            self.assertEqual(check(row, [old, new])[0][1], "match")

    def test_conflicting_files_are_invalid(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "broken.failed").touch()
            (folder / "broken.json").write_text("{}")
            with self.assertRaises(ValueError):
                check({"file": "broken.pdf", "label": "bad_file"}, [folder])

    def test_wording_review_does_not_apply_to_changed_values(self):
        from check import load_reviews
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "reviews.csv"
            path.write_text("file,field,status,expected,actual\na.pdf,name,accepted,one,two\n")
            reviews = load_reviews(path)
            self.assertEqual(reviews[("a.pdf", "name", "one", "two")], "accepted")
            self.assertNotIn(("a.pdf", "name", "one", "three"), reviews)

    def test_cli_distinguishes_missing_below_target_and_exact_target(self):
        from contextlib import redirect_stdout
        from io import StringIO
        from unittest.mock import patch
        import check as checker

        with tempfile.TemporaryDirectory() as tmp, patch.object(checker, "ROOT", Path(tmp)), \
                patch("sys.argv", ["check.py", "trial", "--first"]), redirect_stdout(StringIO()):
            expected = Path(tmp) / "expected"
            run = Path(tmp) / "runs" / "trial"
            expected.mkdir()
            run.mkdir(parents=True)
            (expected / "labels.csv").write_text(
                "file,language,label,run_first\n"
                + "".join(f"{i}.pdf,English,say_no,yes\n" for i in range(5))
                + "extra.pdf,English,say_no,no\n"
            )
            correct = json.dumps({"is_proposal": False, "is_single_event": False})
            for i in range(5):
                (expected / f"{i}.json").write_text(correct)
                if i:
                    (run / f"{i}.json").write_text(correct)
            self.assertEqual(checker.main(), 2)
            (run / "0.json").write_text('{"is_proposal": true, "is_single_event": true}')
            self.assertEqual(checker.main(), 1)
            (run / "0.json").write_text('{"is_proposal": true, "is_single_event": false}')
            self.assertEqual(checker.main(), 0)
            with (run / "comparison-first.csv").open() as report:
                self.assertEqual(len(list(csv.DictReader(report))), 10)
