"""Privacy boundary: pseudonymisation, date shifting, key handling.

Deliberate design decision: there is no identity vault and no stored
original-to-research ID mapping anywhere in this system. A vault is one more
database to protect and one more thing to leak. HMAC pseudonyms are stable
across runs for whoever holds the key, and irreversible for everyone else,
so the mapping never needs to exist. Identifiers are dropped at ingestion,
before data reaches the research store, dashboard or API.
"""
import hashlib
import hmac
import os


def pseudonym(key: bytes, kind: str, raw_id: str) -> str:
    digest = hmac.new(key, f"{kind}:{raw_id}".encode(), hashlib.sha256).hexdigest()
    return f"{kind}-{digest[:16]}"


def date_shift_days(key: bytes, raw_patient_id: str) -> int:
    """Deterministic per-patient offset in [-180, 180], never zero."""
    digest = hmac.new(key, f"shift:{raw_patient_id}".encode(),
                      hashlib.sha256).digest()
    shift = int.from_bytes(digest[:4], "big") % 361 - 180
    return shift if shift != 0 else 1


def load_key(env_var="CLINDATA_KEY"):
    """Key from the environment; ephemeral fallback with a loud warning.

    Pseudonyms are stable across runs only when the same key is supplied.
    The key is never written to disk or included in any output.
    """
    raw = os.environ.get(env_var, "")
    if raw:
        return raw.encode(), True
    print(f"WARNING: {env_var} not set; using an ephemeral key. "
          "Pseudonyms will differ on the next run. "
          f"Set it first, e.g. export {env_var}=$(openssl rand -hex 32)")
    return os.urandom(32), False
