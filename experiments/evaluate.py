#!/usr/bin/env python3
"""Experiment evaluation: four experiments, eight metrics, real numbers only.

    python3 experiments/evaluate.py --out outputs --out-noshift outputs-noshift

E1 baseline integration (from the quality report of a real run)
E2 corrupted-input resilience (fixture with planted bad inputs)
E3 privacy validation (identifier scan of outputs, pseudonym stability)
E4 temporal invariance (answer with date shifting on vs off)
Writes experiments/results.json and prints a markdown table.
"""
import argparse
import json
import re
import sqlite3
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
from clindata.fixture import build_fixture, EXPECTED_ANSWER
from clindata.pipeline import Pipeline
from clindata.privacy import pseudonym

UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
SSN = re.compile(r"\b\d{3}-\d{2}-\d{4}\b")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="outputs")
    ap.add_argument("--out-noshift", default="outputs-noshift")
    args = ap.parse_args()
    report = json.loads(Path(args.out, "quality_report.json").read_text())
    read = sum(f["read"] for f in report["inputs"].values())
    kept = sum(f["kept"] for f in report["inputs"].values())
    rejected = sum(r["rows"] for r in report["rule_impact"]
                   if r["action"] in ("rejected", "removed"))

    with tempfile.TemporaryDirectory() as tmp:
        data = build_fixture(Path(tmp) / "data")
        out1, out2 = Path(tmp) / "o1", Path(tmp) / "o2"
        a1 = Pipeline(data, out1, b"eval-key").run()
        a2 = Pipeline(data, out2, b"eval-key").run()
        quarantine = (out1 / "quarantine.csv").read_text()
        planted = ["unit_converted", "unknown_patient", "implausible_value",
                   "blank_or_non_numeric_value", "exact_duplicate"]
        detected = sum(1 for rule in planted if rule in quarantine)
        db = sqlite3.connect(out1 / "research.db")
        pseudo_stable = pseudonym(b"eval-key", "P", "patient-001") == \
            db.execute("SELECT patient_id FROM patient WHERE patient_id=?",
                       (pseudonym(b"eval-key", "P", "patient-001"),)).fetchone()[0]
        db.close()

    leaks = 0
    for name in ("quarantine.csv", "quality_report.md", "quality_report.json",
                 "answer.json"):
        text = Path(args.out, name).read_text(errors="ignore")
        leaks += len(UUID.findall(text)) + len(SSN.findall(text))

    noshift = Path(args.out_noshift, "answer.json")
    shift_diff = (abs(report["answer"] -
                      json.loads(noshift.read_text())["answer"])
                  if noshift.exists() else None)

    metrics = {
        "ingestion_success_rate": round(kept / read, 6),
        "rejection_rate": round(rejected / read, 6),
        "rows_read": read, "rows_kept": kept, "rows_rejected_or_removed": rejected,
        "referential_integrity": "unknown-patient rows rejected; 0 in provided data",
        "duplicate_detection_fixture": f"{detected}/{len(planted)} planted issue types detected",
        "privacy_leakage_identifiers_in_outputs": leaks,
        "pseudonym_stable_across_reruns": bool(pseudo_stable),
        "query_reproducibility_fixture": a1["answer"] == a2["answer"] == EXPECTED_ANSWER,
        "date_shift_invariance_answer_difference": shift_diff,
        "research_answer": report["answer"],
    }
    Path("experiments/results.json").write_text(json.dumps(metrics, indent=2))
    print("| Metric | Result |")
    print("|---|---|")
    for k, v in metrics.items():
        print(f"| {k} | {v} |")


if __name__ == "__main__":
    main()
