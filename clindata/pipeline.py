"""ClinData Nexus pipeline: raw Synthea-style CSVs -> private research store.

Design choices, in one place so they can be explained and challenged:

1. Streaming ingestion. Files are read row by row and written to SQLite in
   batches, so memory stays flat on the 1.48M-row observations file and on
   larger folders with the same layout.
2. Nothing is silently dropped. Every rejected, removed or repaired row is
   recorded in quarantine.csv with a rule id and a hash of the source row.
   The raw row itself is never copied to any output, because it contains
   identifiers.
3. Privacy by construction. Names, addresses, SSN, driver/passport numbers,
   coordinates and payer/cost fields are dropped at ingestion, never stored.
   Patient and encounter IDs become HMAC-SHA256 pseudonyms keyed by a secret
   supplied through an environment variable. The mapping is never written
   down, so the research store cannot be reversed without the key.
4. Date shifting (bonus). Every date belonging to a patient, including
   birthdate, is shifted by the same per-patient offset. Intervals, ordering
   and exact ages are preserved, so the research answer is unchanged, while
   real calendar dates never appear in the output.
5. Calendar dates as written. Timestamps are reduced to their written
   calendar date with no timezone conversion, exactly as the brief requires.
   Module map: privacy.py (pseudonyms, shifting), normalization.py (dates,
   generics, units), research.py (cohort question), query.py (aggregate API).
"""
import csv
import hashlib
import json
import re
import sqlite3
import time
from collections import Counter
from datetime import timedelta
from pathlib import Path

from .normalization import (PLAUSIBLE, UNIT_CONVERSIONS, exact_age,
                            generic_name, parse_calendar_date, row_hash)
from .privacy import date_shift_days, load_key, pseudonym
from .research import (DIABETES_SNOMED, HBA1C_LOINC, HBA1C_THRESHOLD,
                       METFORMIN_GENERIC, MIN_AGE_AT_METFORMIN, SMALL_CELL_MIN)
from .research import research_answer as _research_answer

__all__ = ["Pipeline", "load_key", "pseudonym", "date_shift_days",
           "parse_calendar_date", "generic_name", "exact_age"]

# --------------------------------------------------------------------------
# Pipeline
# --------------------------------------------------------------------------
class Pipeline:
    def __init__(self, data_dir, out_dir, key: bytes, date_shift: bool = True):
        self.data_dir, self.out_dir = Path(data_dir), Path(out_dir)
        self.key, self.date_shift = key, date_shift
        self.quarantine = []                 # (source, row_no, rule, action, hash)
        self.rule_counts = Counter()
        self.file_stats = {}
        self.patient_pseudo = {}             # raw id -> pseudonym (memory only)
        self.patient_shift = {}
        self.canonical_unit = {}             # LOINC -> unit first accepted
        self.generic_map = {}                # description -> generic

    # -- bookkeeping -------------------------------------------------------
    def log(self, source, row_no, rule, action, row):
        self.quarantine.append((source, row_no, rule, action, row_hash(row)))
        self.rule_counts[(source, rule, action)] += 1

    def shift(self, raw_patient, d):
        if d is None or not self.date_shift:
            return d
        return d + timedelta(days=self.patient_shift[raw_patient])

    # -- ingestion ---------------------------------------------------------
    def run(self):
        started = time.time()
        self.out_dir.mkdir(parents=True, exist_ok=True)
        db_path = self.out_dir / "research.db"
        if db_path.exists():
            db_path.unlink()
        self.db = sqlite3.connect(db_path)
        self._create_tables()
        self._ingest_patients()
        self._ingest_conditions()
        self._ingest_medications()
        self._ingest_observations()
        self._create_indexes()
        self.db.commit()
        answer = self.research_answer()
        self._write_outputs(answer, time.time() - started)
        self.db.close()
        return answer

    def _create_tables(self):
        # Three layers in one SQLite file: pseudonymised clinical tables,
        # audit/quality tables, and aggregate research results. There is no
        # staging table holding raw identifiers and no identity vault: raw
        # rows exist only in memory during ingestion (see privacy.py).
        self.db.execute("PRAGMA foreign_keys = ON")
        self.db.executescript("""
        CREATE TABLE patient (
            patient_id TEXT PRIMARY KEY, gender TEXT,
            birthdate TEXT, deathdate TEXT);
        CREATE TABLE condition (
            patient_id TEXT REFERENCES patient(patient_id),
            encounter_id TEXT, code TEXT, description TEXT,
            start_date TEXT, stop_date TEXT);
        CREATE TABLE medication (
            patient_id TEXT REFERENCES patient(patient_id),
            encounter_id TEXT, code TEXT, generic_name TEXT,
            start_date TEXT, stop_date TEXT,
            reason_code TEXT, reason_description TEXT);
        CREATE TABLE observation (
            patient_id TEXT REFERENCES patient(patient_id),
            encounter_id TEXT, code TEXT, description TEXT,
            obs_date TEXT, value_numeric REAL, value_text TEXT, unit TEXT);
        CREATE TABLE ingestion_audit (
            source_file TEXT, rows_read INTEGER, rows_kept INTEGER,
            sha256 TEXT, date_shift_applied INTEGER);
        CREATE TABLE quality_issues (
            source_file TEXT, source_row INTEGER, rule TEXT, action TEXT,
            row_hash TEXT);
        CREATE TABLE research_results (
            study TEXT, answer INTEGER, funnel TEXT, criteria TEXT);
        CREATE TABLE query_audit (
            ts TEXT, filters TEXT, outcome TEXT);
        -- OMOP-inspired domain views (not a claim of OMOP compliance)
        CREATE VIEW person AS
            SELECT patient_id AS person_id, gender, birthdate FROM patient;
        CREATE VIEW condition_occurrence AS
            SELECT patient_id AS person_id, code AS condition_code,
                   description, start_date, stop_date FROM condition;
        CREATE VIEW drug_exposure AS
            SELECT patient_id AS person_id, generic_name AS drug,
                   code AS rxnorm_code, start_date, stop_date FROM medication;
        CREATE VIEW measurement AS
            SELECT patient_id AS person_id, code AS loinc_code,
                   description, value_numeric, value_text, unit,
                   obs_date AS measurement_date FROM observation;
        """)

    def _create_indexes(self):
        self.db.executescript("""
        CREATE INDEX idx_cond_patient ON condition(patient_id, code);
        CREATE INDEX idx_med_patient ON medication(patient_id, generic_name);
        CREATE INDEX idx_obs_patient ON observation(patient_id, code);
        """)

    def _rows(self, filename):
        path = self.data_dir / filename
        if not path.exists():
            raise FileNotFoundError(f"expected {path} (folder must hold the four CSVs)")
        with open(path, newline="", encoding="utf-8") as fh:
            yield from enumerate(csv.DictReader(fh), start=2)  # row 1 is header

    def _ingest_patients(self):
        seen_rows, batch, stats = set(), [], Counter()
        for row_no, row in self._rows("patients.csv"):
            stats["read"] += 1
            h = row_hash(row)
            if h in seen_rows:
                self.log("patients.csv", row_no, "exact_duplicate", "removed", row)
                continue
            seen_rows.add(h)
            raw_id = (row.get("Id") or "").strip()
            born = parse_calendar_date(row.get("BIRTHDATE", ""))
            if not raw_id or born in (None, "INVALID"):
                self.log("patients.csv", row_no, "missing_or_invalid_birthdate",
                         "rejected", row)
                continue
            if raw_id in self.patient_pseudo:
                self.log("patients.csv", row_no, "duplicate_patient_id", "rejected", row)
                continue
            died = parse_calendar_date(row.get("DEATHDATE", ""))
            if died == "INVALID":
                self.log("patients.csv", row_no, "invalid_deathdate", "repaired_null", row)
                died = None
            pseudo = pseudonym(self.key, "P", raw_id)
            self.patient_pseudo[raw_id] = pseudo
            self.patient_shift[raw_id] = date_shift_days(self.key, raw_id)
            # Only gender and (shifted) dates survive. Name, address, SSN,
            # driver/passport, coordinates, race/ethnicity, costs: dropped.
            batch.append((pseudo, (row.get("GENDER") or "").strip() or None,
                          self.shift(raw_id, born).isoformat(),
                          self.shift(raw_id, died).isoformat() if died else None))
            stats["kept"] += 1
        self.db.executemany("INSERT INTO patient VALUES (?,?,?,?)", batch)
        self.file_stats["patients.csv"] = dict(stats)

    def _known_patient(self, source, row_no, row):
        raw = (row.get("PATIENT") or "").strip()
        if raw not in self.patient_pseudo:
            self.log(source, row_no, "unknown_patient", "rejected", row)
            return None
        return raw

    def _dates(self, source, row_no, row, raw_patient, start_col="START",
               stop_col="STOP"):
        start = parse_calendar_date(row.get(start_col, ""))
        if start in (None, "INVALID"):
            self.log(source, row_no, "missing_or_invalid_start_date", "rejected", row)
            return None
        stop = parse_calendar_date(row.get(stop_col, "")) if stop_col else None
        if stop == "INVALID":
            self.log(source, row_no, "invalid_stop_date", "repaired_null", row)
            stop = None
        elif stop is not None and stop < start:
            # Kept, stop nulled: the event happened, its end is untrustworthy.
            self.log(source, row_no, "stop_before_start", "repaired_null", row)
            stop = None
        return (self.shift(raw_patient, start).isoformat(),
                self.shift(raw_patient, stop).isoformat() if stop else None)

    def _encounter(self, row):
        enc = (row.get("ENCOUNTER") or "").strip()
        return pseudonym(self.key, "E", enc) if enc else None

    def _ingest_conditions(self):
        seen, batch, stats = set(), [], Counter()
        for row_no, row in self._rows("conditions.csv"):
            stats["read"] += 1
            h = row_hash(row)
            if h in seen:
                self.log("conditions.csv", row_no, "exact_duplicate", "removed", row)
                continue
            seen.add(h)
            raw = self._known_patient("conditions.csv", row_no, row)
            if raw is None:
                continue
            dates = self._dates("conditions.csv", row_no, row, raw)
            if dates is None:
                continue
            if not (row.get("CODE") or "").strip():
                self.log("conditions.csv", row_no, "missing_code", "rejected", row)
                continue
            batch.append((self.patient_pseudo[raw], self._encounter(row),
                          row["CODE"].strip(), row.get("DESCRIPTION", "").strip(),
                          dates[0], dates[1]))
            stats["kept"] += 1
        self.db.executemany("INSERT INTO condition VALUES (?,?,?,?,?,?)", batch)
        self.file_stats["conditions.csv"] = dict(stats)

    def _ingest_medications(self):
        seen, batch, stats = set(), [], Counter()
        for row_no, row in self._rows("medications.csv"):
            stats["read"] += 1
            h = row_hash(row)
            if h in seen:
                self.log("medications.csv", row_no, "exact_duplicate", "removed", row)
                continue
            seen.add(h)
            raw = self._known_patient("medications.csv", row_no, row)
            if raw is None:
                continue
            dates = self._dates("medications.csv", row_no, row, raw)
            if dates is None:
                continue
            desc = row.get("DESCRIPTION", "")
            generic = self.generic_map.setdefault(desc, generic_name(desc))
            if not generic:
                self.log("medications.csv", row_no, "unparseable_drug_name",
                         "rejected", row)
                continue
            batch.append((self.patient_pseudo[raw], self._encounter(row),
                          (row.get("CODE") or "").strip(), generic,
                          dates[0], dates[1],
                          (row.get("REASONCODE") or "").strip() or None,
                          (row.get("REASONDESCRIPTION") or "").strip() or None))
            stats["kept"] += 1
            if len(batch) >= 20000:
                self.db.executemany("INSERT INTO medication VALUES (?,?,?,?,?,?,?,?)", batch)
                batch = []
        self.db.executemany("INSERT INTO medication VALUES (?,?,?,?,?,?,?,?)", batch)
        self.file_stats["medications.csv"] = dict(stats)

    def _ingest_observations(self):
        seen, batch, stats = set(), [], Counter()
        for row_no, row in self._rows("observations.csv"):
            stats["read"] += 1
            h = row_hash(row)
            if h in seen:
                self.log("observations.csv", row_no, "exact_duplicate", "removed", row)
                continue
            seen.add(h)
            raw = self._known_patient("observations.csv", row_no, row)
            if raw is None:
                continue
            when = parse_calendar_date(row.get("DATE", ""))
            if when in (None, "INVALID"):
                self.log("observations.csv", row_no, "missing_or_invalid_date",
                         "rejected", row)
                continue
            code = (row.get("CODE") or "").strip()
            value = (row.get("VALUE") or "").strip()
            unit = (row.get("UNITS") or "").strip()
            numeric = text = None
            if (row.get("TYPE") or "").strip() == "numeric":
                try:
                    numeric = float(value)
                except ValueError:
                    self.log("observations.csv", row_no, "blank_or_non_numeric_value",
                             "rejected", row)
                    continue
                numeric, unit, rule = self._normalise_unit(code, numeric, unit)
                if rule == "reject":
                    self.log("observations.csv", row_no, "unexpected_unit",
                             "rejected", row)
                    continue
                if rule == "converted":
                    self.log("observations.csv", row_no, "unit_converted",
                             "repaired", row)
                lo_hi = PLAUSIBLE.get(code)
                if lo_hi and not (lo_hi[0] <= numeric <= lo_hi[1]):
                    self.log("observations.csv", row_no, "implausible_value",
                             "rejected", row)
                    continue
            else:
                if not value:
                    self.log("observations.csv", row_no, "blank_text_value",
                             "rejected", row)
                    continue
                if re.search(r"[\w.]+@[\w.]+|\b\d{3}-\d{2}-\d{4}\b", value):
                    self.log("observations.csv", row_no, "identifier_like_text",
                             "rejected", row)
                    continue
                text, unit = value, unit or None
            batch.append((self.patient_pseudo[raw], self._encounter(row), code,
                          row.get("DESCRIPTION", "").strip(),
                          self.shift(raw, when).isoformat(), numeric, text, unit))
            stats["kept"] += 1
            if len(batch) >= 20000:
                self.db.executemany("INSERT INTO observation VALUES (?,?,?,?,?,?,?,?)", batch)
                batch = []
        self.db.executemany("INSERT INTO observation VALUES (?,?,?,?,?,?,?,?)", batch)
        self.file_stats["observations.csv"] = dict(stats)

    def _normalise_unit(self, code, value, unit):
        """Return (value, canonical_unit, rule) with rule ok/converted/reject."""
        known = UNIT_CONVERSIONS.get(code)
        if known:
            if unit not in known:
                return value, unit, "reject"
            canonical, convert = known[unit]
            return convert(value), canonical, ("ok" if unit == canonical else "converted")
        # Codes without a conversion table: first unit seen becomes canonical
        # for the run; a different unit later is quarantined, never guessed.
        canonical = self.canonical_unit.setdefault(code, unit)
        if unit != canonical:
            return value, unit, "reject"
        return value, unit, "ok"

    # -- research question --------------------------------------------------
    def research_answer(self):
        return _research_answer(self.db)

    # -- outputs -------------------------------------------------------------
    def _write_outputs(self, answer, runtime_s):
        self.db.executemany(
            "INSERT INTO ingestion_audit VALUES (?,?,?,?,?)",
            [(name, s["read"], s["kept"],
              hashlib.sha256((self.data_dir / name).read_bytes()).hexdigest(),
              int(self.date_shift))
             for name, s in self.file_stats.items()])
        self.db.executemany("INSERT INTO quality_issues VALUES (?,?,?,?,?)",
                            self.quarantine)
        self.db.execute(
            "INSERT INTO research_results VALUES (?,?,?,?)",
            ("metformin_hba1c", answer["answer"],
             json.dumps(answer["funnel"]), json.dumps(answer["criteria"])))
        self.db.commit()
        with open(self.out_dir / "quarantine.csv", "w", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(["source_file", "source_row", "rule", "action", "row_hash"])
            w.writerows(self.quarantine)
        manifest = {
            "inputs": {name: {"sha256": hashlib.sha256(
                            (self.data_dir / name).read_bytes()).hexdigest(),
                        **self.file_stats[name]}
                       for name in self.file_stats},
            "rule_impact": [{"source": s, "rule": r, "action": a, "rows": n}
                            for (s, r, a), n in sorted(self.rule_counts.items())],
            "distinct_drug_descriptions": len(self.generic_map),
            "distinct_generic_names": len(set(self.generic_map.values())),
            "date_shift_applied": self.date_shift,
            "runtime_seconds": round(runtime_s, 1),
            **answer,
        }
        (self.out_dir / "quality_report.json").write_text(
            json.dumps(manifest, indent=2))
        (self.out_dir / "answer.json").write_text(json.dumps(answer, indent=2))
        lines = ["# ClinData Nexus quality report", "",
                 f"Research answer: **{answer['answer']} patients**", "",
                 "## Cohort funnel", ""]
        lines += [f"- {k}: {v}" for k, v in answer["funnel"].items()]
        lines += ["", "## Files", ""]
        lines += [f"- {n}: read {s['read']}, kept {s['kept']}"
                  for n, s in self.file_stats.items()]
        lines += ["", "## Rule impact (every removed/rejected/repaired row)", ""]
        lines += [f"- {s} · {r} · {a}: {n} rows"
                  for (s, r, a), n in sorted(self.rule_counts.items())] or ["- none"]
        lines += ["", f"Date shifting: {'on' if self.date_shift else 'off'} · "
                      f"runtime {runtime_s:.1f}s · "
                      f"{len(self.generic_map)} drug descriptions -> "
                      f"{len(set(self.generic_map.values()))} generic names"]
        (self.out_dir / "quality_report.md").write_text("\n".join(lines) + "\n")
        self.manifest = manifest


