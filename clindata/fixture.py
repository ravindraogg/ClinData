"""Tiny hand-made test folder with known ground truth and planted bad inputs.

40 synthetic patients. 15 adults have diabetes + metformin. Of those, 13
should count toward the research answer:
- 12 with HbA1c 6.5% after first metformin,
- 1 with HbA1c 42 mmol/mol (converts to ~6.0%, must count, not read as 42%),
- 1 with HbA1c 5.0% (below threshold, must not count),
- 1 with HbA1c 6.9% on the same day as first metformin (must not count).
Planted bad inputs: unknown patient, impossible date, implausible HbA1c
42%, blank numeric value, exact duplicate row, a child on metformin.
"""
import csv
from pathlib import Path

PATIENT_HEADER = ["Id", "BIRTHDATE", "DEATHDATE", "SSN", "DRIVERS", "PASSPORT",
                  "PREFIX", "FIRST", "LAST", "SUFFIX", "MAIDEN", "MARITAL",
                  "RACE", "ETHNICITY", "GENDER", "BIRTHPLACE", "ADDRESS",
                  "CITY", "STATE", "COUNTY", "ZIP", "LAT", "LON",
                  "HEALTHCARE_EXPENSES", "HEALTHCARE_COVERAGE"]
EXPECTED_ANSWER = 13


def build_fixture(folder):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    patients, conditions, medications, observations = [], [], [], []
    for i in range(1, 41):
        pid = f"patient-{i:03d}"
        child = i == 40
        patients.append([pid, "2020-06-01" if child else "1980-01-01", "",
                         "999-00-0000", "", "", "", f"Fake{i}", "Test", "", "",
                         "", "white", "nonhispanic", "F" if i % 2 else "M",
                         "Nowhere", "1 Test Street", "Testville", "TS",
                         "Test County", "00000", "0", "0", "0", "0"])
        if i <= 15 or child:
            conditions.append(["2023-01-01", "", pid, f"enc-{i}", "44054006",
                               "Diabetes"])
            medications.append(["2024-01-10T09:00:00Z", "", pid, "payer-1",
                                f"enc-{i}", "860975",
                                "24 HR Metformin hydrochloride 500 MG Extended "
                                "Release Oral Tablet", "1", "0", "1", "1",
                                "44054006", "Diabetes"])
    for i in range(1, 13):
        observations.append(["2024-02-01T08:00:00Z", f"patient-{i:03d}",
                             f"enc-{i}", "4548-4", "Hemoglobin A1c", "6.5",
                             "%", "numeric"])
    observations += [
        # wrong unit: 42 mmol/mol is about 6.0%, must be converted and count
        ["2024-02-01T08:00:00Z", "patient-013", "enc-13", "4548-4",
         "Hemoglobin A1c", "42", "mmol/mol", "numeric"],
        ["2024-02-01T08:00:00Z", "patient-014", "enc-14", "4548-4",
         "Hemoglobin A1c", "5.0", "%", "numeric"],
        # same day as first metformin: brief says later day only
        ["2024-01-10T23:00:00Z", "patient-015", "enc-15", "4548-4",
         "Hemoglobin A1c", "6.9", "%", "numeric"],
        # bad inputs
        ["2024-02-01T08:00:00Z", "patient-001", "enc-1", "4548-4",
         "Hemoglobin A1c", "42", "%", "numeric"],               # implausible
        ["2024-02-01T08:00:00Z", "patient-002", "enc-2", "4548-4",
         "Hemoglobin A1c", "", "%", "numeric"],                 # blank value
        ["2024-02-01T08:00:00Z", "patient-999", "enc-9", "4548-4",
         "Hemoglobin A1c", "9.9", "%", "numeric"],              # unknown patient
        ["2024-02-30T08:00:00Z", "patient-003", "enc-3", "4548-4",
         "Hemoglobin A1c", "9.9", "%", "numeric"],              # impossible date
    ]
    for i in range(1, 41):  # height for everyone: near-total query target
        observations.append(["2024-02-01T08:00:00Z", f"patient-{i:03d}",
                             f"enc-{i}", "8302-2", "Body Height", "170",
                             "cm", "numeric"])
    observations.append(list(observations[0]))                  # exact duplicate
    conditions.append(["2023-13-01", "", "patient-001", "enc-1", "44054006",
                       "Diabetes"])                             # impossible date
    conditions.append(["2023-01-01", "", "patient-999", "enc-9", "44054006",
                       "Diabetes"])                             # unknown patient

    files = [("patients.csv", PATIENT_HEADER, patients),
             ("conditions.csv", ["START", "STOP", "PATIENT", "ENCOUNTER",
                                 "CODE", "DESCRIPTION"], conditions),
             ("medications.csv", ["START", "STOP", "PATIENT", "PAYER",
                                  "ENCOUNTER", "CODE", "DESCRIPTION",
                                  "BASE_COST", "PAYER_COVERAGE", "DISPENSES",
                                  "TOTALCOST", "REASONCODE",
                                  "REASONDESCRIPTION"], medications),
             ("observations.csv", ["DATE", "PATIENT", "ENCOUNTER", "CODE",
                                    "DESCRIPTION", "VALUE", "UNITS", "TYPE"],
              observations)]
    for name, header, rows in files:
        with open(folder / name, "w", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(header)
            w.writerows(rows)
    return folder
