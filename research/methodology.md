# Methodology

Streaming ETL over the four provided CSVs: profile, validate, normalise
(calendar dates as written, generic drug names, one unit per lab with a
conversion table), protect (identifiers dropped, HMAC pseudonyms,
per-patient date shifting), load into SQLite with foreign keys and indexes,
evaluate (cohort funnel, rule-impact report, input hashes). Aggregate-only
query API with small-cell and complement suppression and an audit log.
No identity mapping is stored; pseudonyms are stable only for the key holder.
