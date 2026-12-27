"""Clinical normalization: dates, generic drug names, lab units.

Rules are documented here, in one place, so they can be explained and
challenged. Unknown units are quarantined by the pipeline, never guessed.
"""
import hashlib
import re
from datetime import date

UNIT_CONVERSIONS = {
    # LOINC: {unit: (canonical_unit, converter)}
    "4548-4": {"%": ("%", lambda v: v),
               "mmol/mol": ("%", lambda v: 0.09148 * v + 2.152)},   # IFCC -> NGSP
    "2339-0": {"mg/dL": ("mg/dL", lambda v: v),
               "mmol/L": ("mg/dL", lambda v: v * 18.01559)},        # glucose
    "38483-4": {"mg/dL": ("mg/dL", lambda v: v),
                "umol/L": ("mg/dL", lambda v: v / 88.4)},           # creatinine
    "8302-2": {"cm": ("cm", lambda v: v),
               "[in_i]": ("cm", lambda v: v * 2.54)},               # height
    "29463-7": {"kg": ("kg", lambda v: v),
                "[lb_av]": ("kg", lambda v: v * 0.45359237)},       # weight
    "8310-5": {"Cel": ("Cel", lambda v: v),
               "[degF]": ("Cel", lambda v: (v - 32) * 5 / 9)},      # temperature
    # Same LOINC arriving from two source systems with different unit
    # strings (found by inspecting the provided data, not assumed):
    "33914-3": {"mL/min/{1.73_m2}": ("mL/min/{1.73_m2}", lambda v: v),
                "mL/min": ("mL/min/{1.73_m2}", lambda v: v)},       # eGFR alias
    "10834-0": {"g/L": ("g/L", lambda v: v),
                "g/dL": ("g/L", lambda v: v * 10)},                 # globulin
    "6768-6": {"U/L": ("U/L", lambda v: v),
               "[iU]/L": ("U/L", lambda v: v)},                     # ALP alias
    "1742-6": {"U/L": ("U/L", lambda v: v),
               "[iU]/L": ("U/L", lambda v: v)},                     # ALT alias
    "1920-8": {"U/L": ("U/L", lambda v: v),
               "[iU]/L": ("U/L", lambda v: v)},                     # AST alias
}
# Wide plausibility ranges: catch unit-scale errors (HbA1c recorded as 42%)
# without rejecting genuine extremes. Creatinine is deliberately very wide:
# the synthetic source contains values up to 89 mg/dL, and rejecting source
# rows on textbook ranges would bias any cohort built on the store.
PLAUSIBLE = {"4548-4": (2.0, 20.0), "2339-0": (10.0, 1500.0),
             "38483-4": (0.05, 150.0), "8302-2": (30.0, 260.0),
             "29463-7": (1.0, 500.0), "39156-5": (8.0, 100.0)}

SALT_WORDS = {"hydrochloride", "sodium", "potassium", "sulfate", "phosphate",
              "mesylate", "maleate", "fumarate", "tartrate", "besylate"}
FORM_WORDS = {"oral", "tablet", "capsule", "injection", "injectable", "solution",
              "suspension", "spray", "inhaler", "extended", "release", "mucosal",
              "metered", "dose", "powder", "dry", "cream", "ointment", "patch"}


def parse_calendar_date(value: str):
    """Return the written calendar date, or None if blank/impossible.

    Accepts YYYY-MM-DD and full timestamps; the date part is taken exactly
    as written, with no timezone conversion (brief requirement).
    """
    value = (value or "").strip()
    if not value:
        return None
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        return "INVALID"


def generic_name(description: str) -> str:
    """Reduce an RxNorm-style description to its generic drug name(s).

    '24 HR Metformin hydrochloride 500 MG Extended Release Oral Tablet'
        -> 'metformin'
    'insulin human isophane 70 UNT/ML / Regular Insulin Human 30 UNT/ML ...'
        -> 'insulin human isophane + regular insulin human'
    """
    text = re.sub(r"\[.*?\]", " ", description or "")          # drop brand names
    parts = []
    for part in text.split("/"):
        tokens = part.strip().lower().split()
        kept = []
        for tok in tokens:
            if tok in ("hr", "actuat", "ml", "mg", "unt") or tok.startswith("nda"):
                continue                                        # filler / units
            if any(ch.isdigit() for ch in tok):
                if kept:
                    break                                       # strength reached
                continue                                        # leading "24", "1", "120"
            kept.append(tok)
        kept = [t for t in kept if t not in SALT_WORDS and t not in FORM_WORDS]
        if kept:
            parts.append(" ".join(kept))
    return " + ".join(parts)


def exact_age(born: date, on: date) -> int:
    return on.year - born.year - ((on.month, on.day) < (born.month, born.day))


def row_hash(row: dict) -> str:
    joined = "\x1f".join(str(v) for v in row.values())
    return hashlib.sha256(joined.encode()).hexdigest()[:16]

