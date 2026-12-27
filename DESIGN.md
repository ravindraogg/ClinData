# ClinData Nexus: design, limits, AI log (one page)

**Answer: 66 patients** (funnel: 3,539 in store, 382 diabetes, 215 metformin,
215 both and adult at first metformin, 66 with HbA1c > 5.7% on a later day).
Sensitivity, checked: counting HbA1c >= 5.7 gives 68, allowing the same day
gives 70. The brief says above 5.7 and later day, so 66.

**Design.** Streaming Python (standard library only, nothing to install)
into SQLite, so memory is flat on 1.48M observations and the pipeline runs
anywhere with one command and a `--data` folder option. Decisions that
matter: calendar dates taken as written with no timezone conversion, as the
brief requires; exact duplicates removed but near-duplicates kept (repeat
measurements are clinically real, and removing them does not change the
answer); blank STOP read as ongoing; stop-before-start repaired to null
rather than deleting the event (70 rows); plausibility ranges kept very wide
so they catch unit-scale errors (HbA1c 42%) without rejecting source data
(synthetic creatinine reaches 89 mg/dL). Every rejected, removed or repaired
row is in `quarantine.csv` with rule, action and row hash, never the raw row.

**Privacy.** Identifiers are dropped at ingestion, never stored: names,
address, SSN, driver/passport, coordinates, birthplace, race/ethnicity,
marital status, payer, costs. IDs become HMAC-SHA256 pseudonyms under a key
from the environment; no mapping is written anywhere. Date shifting moves
all of a patient's dates, birthdate included, by one per-patient offset, so
ages and intervals stay exact and the answer is provably unchanged (66 on
and off). Verified by scanning all outputs: zero original IDs, SSNs, names
or addresses. Query API returns distinct-patient counts only, refuses counts
under 10 and counts whose complement is under 10, caps filter groups at 3,
and audit-logs every query. **Differencing attacks:** suppression alone does
not stop an attacker issuing many overlapping queries and subtracting
answers that each pass the threshold. Complement suppression blocks the
one-step version; the real defences are per-researcher query budgets, noise
addition (differential privacy), and human review of the audit log. We
implemented the audit log and limits; budgets and noise are documented, not
coded, as the brief allows.

**Limits and what was left out.** Pseudonymisation is not anonymisation:
with the key, IDs are stable and linkable across runs, which is intended for
research but must be governed. Gender plus shifted birthdate remain
quasi-identifiers in a small cohort. Encounter IDs cannot be validated
because no encounters file is provided. Generic-name extraction is
rule-based and will misparse unusual RxNorm descriptions; the 164 -> 141
mapping is reported so errors are visible. Unit conversions cover the codes
seen plus common alternates; an unknown unit is quarantined, never guessed.
No LLM, chatbot or prediction model: they add risk and demo surface without
improving data correctness, which is what is scored. No web frontend in the
core path; an optional Streamlit view reads the quality report.

**AI log.** AI was used for data exploration, code generation, tests and
docs, with every number verified by running the code. What it got wrong:
(1) its first plan invented its own synthetic datasets and schema before
reading the brief; rejected, rebuilt on the actual four files and exact
question. (2) Generic-name extraction returned empty for "24 HR Metformin..."
because the leading strength token stopped parsing; caught by the bad-input
fixture, fixed, unit-tested. (3) A tight creatinine plausibility range
rejected 83 genuine source rows, and first-seen-unit logic rejected 14,680
eGFR/enzyme/globulin rows that were the same test in alternate units;
both found by inspecting rule-impact counts, fixed with conversions and
wider ranges. (4) It proposed Streamlit/FastAPI dependencies; rejected as core
dependencies in favour of standard library so judges can run it with zero
installs, kept as optional adapters over the same query service.
(5) A later architecture plan proposed an identity vault storing the
original-to-research mapping; rejected because a vault is an extra leak
surface and HMAC pseudonyms make the mapping unnecessary. Its modular
monolith structure, /api/v1 endpoints, audit tables and experiment metrics
were adopted and verified: ingestion success 99.934%, privacy leakage 0,
date-shift answer difference 0.
