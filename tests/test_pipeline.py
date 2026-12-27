"""Unit tests: python3 -m unittest discover -s tests -v"""
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
from clindata.fixture import build_fixture, EXPECTED_ANSWER
from clindata.pipeline import (Pipeline, generic_name, parse_calendar_date,
                               pseudonym, date_shift_days, exact_age)
from clindata.query import count_patients, QueryRefused


class Helpers(unittest.TestCase):
    def test_generic_name(self):
        cases = {
            "24 HR Metformin hydrochloride 500 MG Extended Release Oral Tablet":
                "metformin",
            "lisinopril 10 MG Oral Tablet": "lisinopril",
            "1 ML Epoetin Alfa 4000 UNT/ML Injection [Epogen]": "epoetin alfa",
            "Amoxicillin 250 MG / Clavulanate 125 MG Oral Tablet":
                "amoxicillin + clavulanate",
        }
        for desc, expected in cases.items():
            self.assertEqual(generic_name(desc), expected)

    def test_dates(self):
        self.assertEqual(parse_calendar_date("2024-02-29T23:59:59Z"),
                         date(2024, 2, 29))
        self.assertEqual(parse_calendar_date("2024-02-30"), "INVALID")
        self.assertIsNone(parse_calendar_date(""))

    def test_pseudonym_stable_and_keyed(self):
        self.assertEqual(pseudonym(b"k1", "P", "abc"), pseudonym(b"k1", "P", "abc"))
        self.assertNotEqual(pseudonym(b"k1", "P", "abc"),
                            pseudonym(b"k2", "P", "abc"))

    def test_shift_and_age(self):
        self.assertNotEqual(date_shift_days(b"k", "patient-1"), 0)
        self.assertEqual(exact_age(date(2000, 6, 1), date(2018, 5, 31)), 17)
        self.assertEqual(exact_age(date(2000, 6, 1), date(2018, 6, 1)), 18)


class EndToEnd(unittest.TestCase):
    def run_fixture(self, tmp, shift=True):
        data = build_fixture(Path(tmp) / "data")
        out = Path(tmp) / ("out-shift" if shift else "out-noshift")
        return Pipeline(data, out, b"test-key", date_shift=shift).run(), out

    def test_answer_and_shift_invariance(self):
        with tempfile.TemporaryDirectory() as tmp:
            shifted, _ = self.run_fixture(tmp, shift=True)
            plain, _ = self.run_fixture(tmp, shift=False)
            self.assertEqual(shifted["answer"], EXPECTED_ANSWER)
            self.assertEqual(plain["answer"], EXPECTED_ANSWER)

    def test_no_identifiers_in_outputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            _, out = self.run_fixture(tmp)
            for name in ("quarantine.csv", "quality_report.md",
                         "quality_report.json", "answer.json"):
                text = (out / name).read_text()
                self.assertNotIn("patient-001", text)
                self.assertNotIn("999-00-0000", text)
                self.assertNotIn("Test Street", text)

    def test_query_suppression(self):
        with tempfile.TemporaryDirectory() as tmp:
            _, out = self.run_fixture(tmp)
            db = out / "research.db"
            self.assertEqual(count_patients(db, diagnosis_code="44054006")["count"], 16)
            with self.assertRaises(QueryRefused):
                count_patients(db, diagnosis_code="44054006", gender="F")
            with self.assertRaises(QueryRefused):
                count_patients(db, lab_code="8302-2", lab_above=100)


if __name__ == "__main__":
    unittest.main()
