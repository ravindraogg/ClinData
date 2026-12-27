#!/usr/bin/env python3
"""One command runs the whole pipeline on any folder with the same layout.

    export CLINDATA_KEY=$(openssl rand -hex 32)
    python3 run_pipeline.py --data /path/to/coherent-clinical-data-csv --out outputs

Then query the private store (aggregate counts only):

    python3 run_pipeline.py --query --out outputs --diagnosis-code 44054006
    python3 run_pipeline.py --serve --out outputs --port 8000
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from clindata.pipeline import Pipeline, load_key
from clindata.query import count_patients, serve, QueryRefused


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--data", help="folder holding patients/conditions/"
                                   "medications/observations CSVs")
    ap.add_argument("--out", default="outputs", help="output folder")
    ap.add_argument("--no-date-shift", action="store_true",
                    help="disable per-patient date shifting (answer must not change)")
    ap.add_argument("--query", action="store_true", help="run one aggregate count")
    ap.add_argument("--serve", action="store_true", help="serve the query API")
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--diagnosis-code")
    ap.add_argument("--drug-generic")
    ap.add_argument("--lab-code")
    ap.add_argument("--lab-above", type=float)
    ap.add_argument("--lab-below", type=float)
    ap.add_argument("--gender")
    args = ap.parse_args()
    db_path = Path(args.out) / "research.db"

    if args.serve:
        serve(db_path, args.port)
        return
    if args.query:
        try:
            print(json.dumps(count_patients(
                db_path, diagnosis_code=args.diagnosis_code,
                drug_generic=args.drug_generic, lab_code=args.lab_code,
                lab_above=args.lab_above, lab_below=args.lab_below,
                gender=args.gender), indent=2))
        except QueryRefused as exc:
            print(f"REFUSED: {exc}")
            sys.exit(3)
        return
    if not args.data:
        ap.error("--data is required to run the pipeline")

    key, stable = load_key()
    answer = Pipeline(args.data, args.out, key,
                      date_shift=not args.no_date_shift).run()
    print(Path(args.out, "quality_report.md").read_text())
    print(f"Answer: {answer['answer']} patients")
    print(f"Outputs in {args.out}/: research.db, quarantine.csv, "
          "quality_report.md/.json, answer.json")
    if not stable:
        print("Note: ephemeral key used, pseudonyms are not stable across runs.")


if __name__ == "__main__":
    main()
