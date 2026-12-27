"""Research engine: the brief's cohort question, computed on the private store.

Age uses exact calendar arithmetic on shifted dates (the per-patient shift
cancels). HbA1c must be strictly above 5.7 and on a later calendar day than
the first metformin start. Diabetes counts from any date. Each patient is
counted once. The funnel is returned alongside the answer so the cohort
construction is auditable step by step.
"""
from datetime import date

from .normalization import exact_age

DIABETES_SNOMED = "44054006"      # "Diabetes" (type 2) in conditions.csv
HBA1C_LOINC = "4548-4"            # HbA1c, measured in %
METFORMIN_GENERIC = "metformin"   # matched on the normalised generic name
HBA1C_THRESHOLD = 5.7
MIN_AGE_AT_METFORMIN = 18
SMALL_CELL_MIN = 10               # query API refuses counts below this


def research_answer(db):
    q = db.execute
    funnel = {}
    funnel["patients_in_store"] = q("SELECT COUNT(*) FROM patient").fetchone()[0]
    funnel["with_diabetes_snomed_44054006"] = q(
        "SELECT COUNT(DISTINCT patient_id) FROM condition WHERE code=?",
        (DIABETES_SNOMED,)).fetchone()[0]
    funnel["with_metformin"] = q(
        "SELECT COUNT(DISTINCT patient_id) FROM medication WHERE generic_name=?",
        (METFORMIN_GENERIC,)).fetchone()[0]
    rows = q("""
        WITH first_met AS (
            SELECT patient_id, MIN(start_date) AS first_start
            FROM medication WHERE generic_name=? GROUP BY patient_id),
        diabetic AS (
            SELECT DISTINCT patient_id FROM condition WHERE code=?)
        SELECT fm.patient_id, fm.first_start, p.birthdate,
               EXISTS (SELECT 1 FROM diabetic d
                       WHERE d.patient_id = fm.patient_id)
        FROM first_met fm JOIN patient p USING (patient_id)
    """, (METFORMIN_GENERIC, DIABETES_SNOMED)).fetchall()
    eligible = {}
    for pid, first_start, birthdate, is_diabetic in rows:
        if not is_diabetic:
            continue
        if exact_age(date.fromisoformat(birthdate),
                     date.fromisoformat(first_start)) >= MIN_AGE_AT_METFORMIN:
            eligible[pid] = first_start
    funnel["diabetes_and_adult_at_first_metformin"] = len(eligible)
    answer = 0
    for pid, first_start in eligible.items():
        hit = q("""SELECT 1 FROM observation
                   WHERE patient_id=? AND code=? AND value_numeric>?
                     AND obs_date>? LIMIT 1""",
                (pid, HBA1C_LOINC, HBA1C_THRESHOLD, first_start)).fetchone()
        answer += bool(hit)
    funnel["answer_hba1c_above_5.7_after_first_metformin"] = answer
    return {"question": ("Patients aged 18+ at first metformin start, with "
                         "type 2 diabetes (SNOMED 44054006, any date), with "
                         "at least one HbA1c > 5.7% on a later day than "
                         "their first metformin date"),
            "answer": answer, "funnel": funnel,
            "criteria": {"diagnosis_code": DIABETES_SNOMED,
                         "hba1c_loinc": HBA1C_LOINC,
                         "hba1c_threshold": HBA1C_THRESHOLD,
                         "comparison": "greater_than",
                         "age_at_metformin": MIN_AGE_AT_METFORMIN,
                         "date_rule": "strictly_later_calendar_day"},
            "suppressed": answer < SMALL_CELL_MIN}
