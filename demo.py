#!/usr/bin/env python3
"""Short narrated demo: research question, query API, bad inputs.

    python3 demo.py --data /path/to/coherent-clinical-data-csv
"""
import argparse
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from clindata.pipeline import Pipeline, load_key
from clindata.query import count_patients, QueryRefused


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--out", default="outputs")
    args = ap.parse_args()

    print("== 1. Run the pipeline on the provided folder ==")
    key, _ = load_key()
    answer = Pipeline(args.data, args.out, key).run()
    print(Path(args.out, "quality_report.md").read_text())

    print("== 2. Research question ==")
    print(answer["question"])
    print(f"ANSWER: {answer['answer']} patients\n")

    print("== 3. Query API: aggregate counts, small cells refused ==")
    db = Path(args.out) / "research.db"
    for label, kwargs in [
            ("diabetes patients", dict(diagnosis_code="44054006")),
            ("metformin + HbA1c > 5.7 (any time)",
             dict(drug_generic="metformin", lab_code="4548-4", lab_above=5.7)),
            ("diabetes + female + HbA1c > 9.0 (singling-out attempt)",
             dict(diagnosis_code="44054006", gender="F",
                  lab_code="4548-4", lab_above=9.0))]:
        try:
            print(f"  {label}: {count_patients(db, **kwargs)['count']}")
        except QueryRefused as exc:
            print(f"  {label}: REFUSED ({exc})")

    print("\n== 4. Bad inputs ==", flush=True)
    subprocess.run([sys.executable, str(Path(__file__).parent / "bad_inputs.py")],
                   check=False)


if __name__ == "__main__":
    main()
