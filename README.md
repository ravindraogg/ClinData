# ClinData Nexus

Mini Clinical Data Platform for Dumroo Hackathon 2026, Problem 3.
A pipeline that turns four raw synthetic patient CSVs into one clean, private
dataset researchers can query, and answers the brief's research question:

> How many patients aged 18 or over when they started metformin, with type 2
> diabetes, had at least one HbA1c above 5.7% after their first metformin date?

**Answer on the provided data: 66 patients.** Cohort funnel: 3,539 patients in
store, 382 with diabetes (SNOMED 44054006), 215 with metformin, 215 with both
and adult at first metformin, 66 with HbA1c > 5.7% on a later day.

## Run it (one command)

No dependencies beyond Python 3.10+ standard library. Nothing to install.

```bash
export CLINDATA_KEY=$(openssl rand -hex 32)   # pseudonym key, never stored
python3 run_pipeline.py --data /path/to/coherent-clinical-data-csv --out outputs
```

The data folder is an option, as required. No patient IDs or answers are
written into the code, so the same command works on another folder with the
same layout. Runtime on the provided data: about 46 seconds, streaming, flat
memory.

Outputs in `outputs/`:

- `research.db` - private SQLite store (pseudonymised, date-shifted)
- `quarantine.csv` - every rejected/removed/repaired row, with rule and reason
- `quality_report.md` / `.json` - row counts, rule impact, input hashes, funnel
- `answer.json` - research answer with cohort funnel

## Query API (aggregate counts only)

```bash
python3 run_pipeline.py --query --out outputs --diagnosis-code 44054006
python3 run_pipeline.py --query --out outputs --drug-generic metformin --lab-code 4548-4 --lab-above 5.7
python3 run_pipeline.py --serve --out outputs --port 8000
# GET /count?diagnosis_code=44054006&gender=F
```

Counts of distinct patients by diagnosis, drug, lab value and gender. No
endpoint returns individual records. Counts under 10 are refused, counts
whose complement is under 10 are refused, at most 3 filter groups per query,
and every query is audit-logged. See DESIGN.md for the differencing-attack
discussion.

## Break it / test it

```bash
python3 bad_inputs.py                      # 7 bad-input cases, PASS/FAIL each
python3 -m unittest discover -s tests -v   # unit + end-to-end tests
python3 demo.py --data /path/to/data       # short narrated demo for judges
```

## How it works

1. **Ingestion.** Streaming CSV readers, batched SQLite inserts. Every row
   rejected, removed or repaired is logged in `quarantine.csv` with source
   file, source row number, rule id, action and a hash of the row. The raw
   row is never copied to an output, because it contains identifiers.
2. **Normalization.** One date format: the written calendar date, no timezone
   conversion, per the brief. Generic drug names extracted from RxNorm
   descriptions (164 descriptions -> 141 generics; "24 HR Metformin
   hydrochloride 500 MG..." -> `metformin`). One unit per lab test, with a
   conversion table. Inspecting the data found the same LOINC arriving from
   two source systems with different units (eGFR mL/min vs mL/min/{1.73_m2},
   globulin g/dL vs g/L, enzymes [iU]/L vs U/L): 14,680 rows converted, not
   rejected. Exact duplicate rows removed (1,249 observations). Blank STOP
   means ongoing, blank encounter/reason kept as null, blank or non-numeric
   lab values rejected, unknown-patient records rejected, stop-before-start
   repaired to null (70 medication rows). Every rule reports how many rows
   it affected in the quality report.
3. **Privacy.** Names, addresses, SSN, driver/passport numbers, coordinates,
   birthplace, race/ethnicity, marital status, payer and costs are dropped at
   ingestion and never stored. Patient and encounter IDs become HMAC-SHA256
   pseudonyms keyed by `CLINDATA_KEY`; the mapping is never written down.
   **Date shifting (bonus):** all of a patient's dates, including birthdate,
   shift by the same per-patient offset (-180 to +180 days). Intervals,
   ordering and exact ages are preserved, so the answer is unchanged
   (verified: 66 with shifting on and off, `--no-date-shift`).
4. **Query API.** Aggregate counts with small-cell and complement
   suppression, filter limits and an audit log, as above.
5. **Own feature: cohort funnel + reproducibility manifest.** Every run
   reports how many patients survive each step of the research question and
   hashes its inputs, so a judge or researcher can see exactly where the
   cohort shrinks and can verify they ran the same data. Idea came from
   research practice: a bare count is not auditable, a funnel is.

## Architecture (modular monolith)

```
4 CSVs -> ingestion -> validation/quarantine -> normalization
       -> privacy boundary -> SQLite research store -> query API + dashboard
```

The privacy boundary sits before the research store: raw identifiers exist
only in memory during ingestion and never reach the database, API or
dashboard. The store has three layers in one SQLite file: pseudonymised
clinical tables with foreign keys, audit tables (`ingestion_audit`,
`quality_issues`, `query_audit`), aggregate `research_results`, plus
OMOP-inspired views (`person`, `condition_occurrence`, `drug_exposure`,
`measurement`). No OMOP compliance is claimed.

Two deliberate deviations from a textbook stack, with reasons:
- **No identity vault.** A stored original-to-research mapping is one more
  database to protect and leak. HMAC pseudonyms are stable for the key
  holder and irreversible for everyone else, so the mapping never exists.
- **Standard-library core.** Pandas chunking, SQLAlchemy, Pydantic and
  Pandera would add install risk for evaluators without changing results.
  Streaming `csv` gives the same flat-memory guarantee. FastAPI and
  Streamlit adapters are included as optional layers
  (`requirements-api.txt`) over the same query service, and the stdlib
  server exposes the identical `/api/v1/*` routes with zero installs.

API: `GET /api/v1/health`, `/api/v1/research/metformin-hba1c`,
`/api/v1/research/count`, `/api/v1/quality/summary`,
`/api/v1/privacy/status`, `/api/v1/audit/summary`,
`/api/v1/ingestion/status`. Aggregate only, no arbitrary SQL.

Experiments: `python3 experiments/evaluate.py` reports ingestion success
99.934%, rejection 0.066%, privacy leakage 0 identifiers, pseudonym
stability, query reproducibility and date-shift invariance (difference 0).

## Files

```
run_pipeline.py        one-command CLI: pipeline, query, serve
bad_inputs.py          bad inputs, asserted
demo.py                narrated demo
clindata/pipeline.py   ingestion orchestration and store
clindata/privacy.py    HMAC pseudonyms, date shifting, key handling
clindata/normalization.py  dates, generic names, lab units, plausibility
clindata/research.py   cohort question and funnel
clindata/query.py      aggregate query service + stdlib /api/v1 server
clindata/fixture.py    hand-made test folder with known ground truth
api/main.py            optional FastAPI adapter, same routes
experiments/evaluate.py  four experiments, eight metrics
dashboard/app.py       optional Streamlit monitoring dashboard
tests/                 unit and end-to-end tests
research/              methodology and limitations notes
DESIGN.md              one-page design, limits, AI log
```

Data source: Coherent Data Set, MITRE, CC BY 4.0. All patients synthetic.
The data itself is not included in this submission.
