"""Aggregate-only query API over the private research store.

Safety rules enforced in code, not just documented:
- Counts of distinct patients only. No endpoint returns individual records.
- Small-cell suppression: any count below 10 is refused.
- Complement suppression: a count whose complement (everyone else) is
  below 10 is also refused, blocking the simplest differencing attack
  (total minus a large subgroup).
- At most 3 filters per query, shrinking the space of singling-out queries.
- Every query is written to the query_audit table with its outcome, so a
  pattern of probing queries is visible to whoever operates the store.

What this does not fully solve, stated plainly: an attacker issuing many
overlapping queries can still triangulate small groups by differencing
answers that each pass the threshold. Production defences are query
budgets per researcher, noise addition (differential privacy), and human
review of the audit log. See DESIGN.md.
"""
import json
import sqlite3
from datetime import datetime, timezone

SMALL_CELL_MIN = 10
MAX_FILTERS = 3


class QueryRefused(Exception):
    pass


def count_patients(db_path, diagnosis_code=None, drug_generic=None,
                   lab_code=None, lab_above=None, lab_below=None, gender=None):
    filters = {k: v for k, v in {
        "diagnosis_code": diagnosis_code, "drug_generic": drug_generic,
        "lab_code": lab_code, "lab_above": lab_above,
        "lab_below": lab_below, "gender": gender}.items() if v is not None}
    groups = sum([diagnosis_code is not None, drug_generic is not None,
                  lab_code is not None, gender is not None])
    if groups > MAX_FILTERS:
        raise QueryRefused(f"at most {MAX_FILTERS} filter groups per query")
    if (lab_above is not None or lab_below is not None) and lab_code is None:
        raise QueryRefused("lab thresholds require a lab_code")

    # Each filter is a set of patient pseudonyms; the answer is the size of
    # their intersection. Set intersection keeps combined queries fast on
    # the 1.48M-row observation table and makes the logic auditable.
    sets, params = [], []
    if diagnosis_code:
        sets.append("SELECT DISTINCT patient_id FROM condition WHERE code=?")
        params.append(str(diagnosis_code))
    if drug_generic:
        sets.append("SELECT DISTINCT patient_id FROM medication "
                    "WHERE generic_name=?")
        params.append(str(drug_generic).lower())
    if lab_code:
        lab = "SELECT DISTINCT patient_id FROM observation WHERE code=?"
        params.append(str(lab_code))
        if lab_above is not None:
            lab += " AND value_numeric>?"
            params.append(float(lab_above))
        if lab_below is not None:
            lab += " AND value_numeric<?"
            params.append(float(lab_below))
        sets.append(lab)
    if gender:
        sets.append("SELECT patient_id FROM patient WHERE gender=?")
        params.append(str(gender).upper())

    db = sqlite3.connect(db_path)
    try:
        total = db.execute("SELECT COUNT(*) FROM patient").fetchone()[0]
        if sets:
            sql = "SELECT COUNT(*) FROM (" + " INTERSECT ".join(sets) + ")"
            count = db.execute(sql, params).fetchone()[0]
        else:
            count = total
        if count < SMALL_CELL_MIN:
            outcome = "refused_small_cell"
        elif total - count < SMALL_CELL_MIN:
            outcome = "refused_complement_small_cell"
        else:
            outcome = "answered"
        db.execute("INSERT INTO query_audit VALUES (?,?,?)",
                   (datetime.now(timezone.utc).isoformat(),
                    json.dumps(filters, sort_keys=True), outcome))
        db.commit()
    finally:
        db.close()
    if outcome != "answered":
        raise QueryRefused(
            "count suppressed: results below 10 patients, or whose complement "
            "is below 10, are never returned")
    return {"count": count, "filters": filters}


def _db(db_path):
    return sqlite3.connect(db_path)


def metformin_hba1c(db_path):
    """Required research endpoint payload: aggregate only, suppression aware."""
    from .research import research_answer
    db = _db(db_path)
    try:
        result = research_answer(db)
    finally:
        db.close()
    return {"study": "metformin_hba1c", "population": "synthetic_patients",
            "qualifying_patient_count": (None if result["suppressed"]
                                         else result["answer"]),
            "suppressed": result["suppressed"],
            "criteria": result["criteria"], "funnel": result["funnel"]}


def quality_summary(db_path):
    db = _db(db_path)
    try:
        files = [{"source_file": r[0], "rows_read": r[1], "rows_kept": r[2]}
                 for r in db.execute("SELECT source_file, rows_read, rows_kept "
                                     "FROM ingestion_audit")]
        rules = [{"source_file": r[0], "rule": r[1], "action": r[2], "rows": r[3]}
                 for r in db.execute("SELECT source_file, rule, action, COUNT(*) "
                                     "FROM quality_issues GROUP BY 1,2,3")]
    finally:
        db.close()
    return {"files": files, "rule_impact": rules}


def privacy_status(db_path):
    db = _db(db_path)
    try:
        patients = db.execute("SELECT COUNT(*) FROM patient").fetchone()[0]
        shifted = db.execute("SELECT MAX(date_shift_applied) FROM "
                             "ingestion_audit").fetchone()[0]
    finally:
        db.close()
    return {"pseudonymisation": "HMAC-SHA256, key held outside the store",
            "identity_mapping_stored": False,
            "identifiers_in_store": "none: dropped at ingestion",
            "date_shifting_applied": bool(shifted),
            "small_cell_minimum": SMALL_CELL_MIN,
            "patients_in_store": patients}


def audit_summary(db_path):
    db = _db(db_path)
    try:
        outcomes = dict(db.execute("SELECT outcome, COUNT(*) FROM query_audit "
                                   "GROUP BY outcome"))
        issues = db.execute("SELECT COUNT(*) FROM quality_issues").fetchone()[0]
    finally:
        db.close()
    return {"query_outcomes": outcomes, "quality_issue_rows": issues}


def serve(db_path, port=8000):
    """Stdlib HTTP API mirroring the FastAPI adapter routes under /api/v1."""
    from http.server import BaseHTTPRequestHandler, HTTPServer
    from urllib.parse import urlparse, parse_qs

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            parsed = urlparse(self.path)
            q = {k: v[0] for k, v in parse_qs(parsed.query).items()}
            routes = {
                "/api/v1/health": lambda: {"status": "ok"},
                "/api/v1/research/metformin-hba1c":
                    lambda: metformin_hba1c(db_path),
                "/api/v1/quality/summary": lambda: quality_summary(db_path),
                "/api/v1/privacy/status": lambda: privacy_status(db_path),
                "/api/v1/audit/summary": lambda: audit_summary(db_path),
                "/api/v1/ingestion/status": lambda: quality_summary(db_path),
            }
            try:
                if parsed.path in ("/count", "/api/v1/research/count"):
                    result = count_patients(
                        db_path,
                        diagnosis_code=q.get("diagnosis_code"),
                        drug_generic=q.get("drug_generic"),
                        lab_code=q.get("lab_code"),
                        lab_above=q.get("lab_above"),
                        lab_below=q.get("lab_below"),
                        gender=q.get("gender"))
                    self._send(200, result)
                elif parsed.path in routes:
                    self._send(200, routes[parsed.path]())
                else:
                    self._send(404, {"error": "unknown endpoint; individual "
                                              "records are never served",
                                     "endpoints": sorted(routes) +
                                     ["/api/v1/research/count"]})
            except QueryRefused as exc:
                self._send(403, {"error": str(exc)})

        def _send(self, status, payload):
            body = json.dumps(payload).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    print(f"Query API on http://127.0.0.1:{port}/api/v1/research/metformin-hba1c "
          f"(aggregate counts only, counts under {SMALL_CELL_MIN} refused)")
    HTTPServer(("127.0.0.1", port), Handler).serve_forever()
