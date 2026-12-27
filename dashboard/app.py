"""Optional Streamlit monitoring dashboard (not in the core path).

Reads only aggregate outputs (quality_report.json, answer.json). It never
opens the clinical tables, so no patient-level data can reach the UI.
Run: pip install streamlit plotly && streamlit run dashboard/app.py -- outputs
"""
import json
import sys
from pathlib import Path

import streamlit as st

out = Path(sys.argv[1] if len(sys.argv) > 1 else "outputs")
report = json.loads((out / "quality_report.json").read_text())

st.set_page_config(page_title="ClinData Nexus", layout="wide")
st.title("ClinData Nexus")
st.caption("Privacy-preserving clinical data integration and research platform")
page = st.sidebar.radio("Section", ["Overview", "Data ingestion", "Data quality",
                                    "Privacy centre", "Research workspace",
                                    "Experiments", "Audit logs"])

if page == "Overview":
    c1, c2, c3 = st.columns(3)
    c1.metric("Patients in store", report["funnel"]["patients_in_store"])
    c2.metric("Research answer", report["answer"])
    c3.metric("Runtime (s)", report["runtime_seconds"])
    st.bar_chart(report["funnel"])
elif page == "Data ingestion":
    st.table(report["inputs"])
elif page == "Data quality":
    st.table(report["rule_impact"])
elif page == "Privacy centre":
    st.write("HMAC-SHA256 pseudonyms, key held outside the store. "
             "No identity mapping is stored anywhere. Identifiers are "
             "dropped at ingestion. Date shifting:",
             "on" if report["date_shift_applied"] else "off")
elif page == "Research workspace":
    st.subheader(report["question"])
    st.metric("Qualifying patients", report["answer"])
    st.bar_chart(report["funnel"])
elif page == "Experiments":
    st.write("Run python3 bad_inputs.py and python3 experiments/evaluate.py")
    results = Path("experiments/results.json")
    if results.exists():
        st.json(json.loads(results.read_text()))
else:
    st.table(report["rule_impact"])
