"""FastAPI adapter over the same aggregate query service.

Optional: the core pipeline and the stdlib server in clindata/query.py need
no installs. This adapter exists for teams that standardise on FastAPI.
Install with requirements-api.txt, then:

    CLINDATA_DB=outputs/research.db uvicorn api.main:app --port 8000

Every endpoint returns aggregates only. There is no arbitrary-SQL endpoint
and no individual-record endpoint, by design.
"""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
from fastapi import FastAPI, HTTPException, Query

from clindata.query import (QueryRefused, audit_summary, count_patients,
                            metformin_hba1c, privacy_status, quality_summary)

DB = os.environ.get("CLINDATA_DB", "outputs/research.db")
app = FastAPI(title="ClinData Nexus Research API")


@app.get("/api/v1/health")
def health():
    return {"status": "ok"}


@app.get("/api/v1/research/metformin-hba1c")
def research_metformin_hba1c():
    return metformin_hba1c(DB)


@app.get("/api/v1/research/count")
def research_count(diagnosis_code: str = Query(None),
                   drug_generic: str = Query(None),
                   lab_code: str = Query(None),
                   lab_above: float = Query(None),
                   lab_below: float = Query(None),
                   gender: str = Query(None)):
    try:
        return count_patients(DB, diagnosis_code=diagnosis_code,
                              drug_generic=drug_generic, lab_code=lab_code,
                              lab_above=lab_above, lab_below=lab_below,
                              gender=gender)
    except QueryRefused as exc:
        raise HTTPException(status_code=403, detail=str(exc))


@app.get("/api/v1/quality/summary")
def quality():
    return quality_summary(DB)


@app.get("/api/v1/privacy/status")
def privacy():
    return privacy_status(DB)


@app.get("/api/v1/audit/summary")
def audit():
    return audit_summary(DB)


@app.get("/api/v1/ingestion/status")
def ingestion_status():
    return quality_summary(DB)
