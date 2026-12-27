#!/usr/bin/env python3
"""Break our own pipeline: six bad inputs, each must be handled safely.

    python3 bad_inputs.py

Builds the hand-made fixture (clindata/fixture.py), runs the real pipeline
on it, then attacks the query API. Prints PASS/FAIL per case and exits
non-zero if any case fails.
"""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from clindata.fixture import build_fixture, EXPECTED_ANSWER
from clindata.pipeline import Pipeline
from clindata.query import count_patients, QueryRefused

results = []


def check(name, condition, detail):
    results.append(condition)
    print(f"{'PASS' if condition else 'FAIL'}  {name}: {detail}")


def main():
    with tempfile.TemporaryDirectory() as tmp:
        data = build_fixture(Path(tmp) / "data")
        out = Path(tmp) / "out"
        answer = Pipeline(data, out, b"bad-input-test-key").run()
        quarantine = (out / "quarantine.csv").read_text()
        db = out / "research.db"

        check("wrong unit (HbA1c 42 mmol/mol)",
              answer["answer"] == EXPECTED_ANSWER and "unit_converted" in quarantine,
              f"converted to ~6.0% and counted; answer {answer['answer']} "
              f"(expected {EXPECTED_ANSWER}), not read as 42%")
        check("impossible date (2024-02-30)",
              quarantine.count("missing_or_invalid") >= 2,
              "observation and condition rows quarantined with reason logged")
        check("unknown patient (patient-999)",
              quarantine.count("unknown_patient") == 2,
              "both rows rejected, referential integrity enforced")
        check("implausible value + blank value + duplicate",
              "implausible_value" in quarantine
              and "blank_or_non_numeric_value" in quarantine
              and "exact_duplicate" in quarantine,
              "42% HbA1c rejected, blank rejected, duplicate removed, all logged")
        try:
            count_patients(db, diagnosis_code="44054006", gender="F")
            check("singling-out query", False, "small count was returned")
        except QueryRefused:
            check("singling-out query", True,
                  "diabetes + female subgroup is under 10, count refused")
        try:
            # Everyone except a tiny group: complement is under 10.
            count_patients(db, lab_code="8302-2", lab_above=100)
            check("differencing via complement", False, "near-total was returned")
        except QueryRefused:
            check("differencing via complement", True,
                  "count whose complement is under 10 also refused")
        ok = count_patients(db, diagnosis_code="44054006")
        check("legitimate aggregate query", ok["count"] == 16,
              f"diabetes count returned: {ok['count']} (15 adults + 1 child)")

    print(f"\n{sum(results)}/{len(results)} bad-input cases handled safely")
    sys.exit(0 if all(results) else 1)


if __name__ == "__main__":
    main()
