"""APQR Toolkit - web app. Run locally with `streamlit run app.py`."""
import io
import sys
import tempfile
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / "src"))

import pandas as pd
import streamlit as st

from apqr.io import blank_specs_table, numeric_columns, read_batches, specs_from_table, write_template
from apqr.report import analyse, results_json, to_html, to_markdown

st.set_page_config(page_title="APQR Toolkit", page_icon="📈", layout="wide")

ICON = {"In control": "🟢", "Out-of-trend signals - evaluate": "🟠",
        "In spec but not capable - evaluate": "🟠", "OOS results - CAPA required": "🔴"}

st.title("📈 APQR Toolkit")
st.caption("Upload your batch results and get Cpk/Ppk, control charts, out-of-trend flags and OOS by batch. "
           "No installation needed.")
st.info("🔒 Use demo or anonymised data unless your company policy allows uploading to an external server. "
        "Nothing is stored by the app, but the file is processed on the server.", icon="ℹ️")

# ---- Step 1: data --------------------------------------------------------------------------
st.header("1. Upload your data")
buf = io.BytesIO()
write_template(buf)
c1, c2 = st.columns([1, 3])
c1.download_button("⬇️ Download Excel template", buf.getvalue(), "apqr_template.xlsx",
                   "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
c2.write("Fill the template (sheet **Data**: one row per batch · sheet **Specs**: your limits), save it, and upload it here. "
         "A plain CSV also works, and you can then type the limits on screen.")
upload = st.file_uploader("Excel (.xlsx) or CSV file", type=["xlsx", "csv"])
use_demo = st.checkbox("Or try it with the demo data")

df = specs_table = None
if upload is not None:
    try:
        df, specs_table = read_batches(upload)
    except Exception as e:  # noqa: BLE001
        st.error(f"Could not read the file: {e}")
elif use_demo:
    root = Path(__file__).parent / "examples"
    df = pd.read_csv(root / "sample_batches.csv")
    import json
    raw = json.loads((root / "specs.json").read_text(encoding="utf-8"))
    specs_table = pd.DataFrame([{"parameter": k, "lsl": v.get("lsl"), "usl": v.get("usl"), "unit": v.get("unit", "")}
                                for k, v in raw.items()])

if df is None:
    st.stop()

st.success(f"Loaded {len(df)} batches and {len(df.columns)} columns.")
with st.expander("Preview data"):
    st.dataframe(df, width="stretch")

# ---- Step 2: settings ----------------------------------------------------------------------
st.header("2. Check the settings")
cols = list(df.columns)
default_batch = cols.index("batch") if "batch" in cols else 0
batch_col = st.selectbox("Which column holds the batch number?", cols, index=default_batch)

if specs_table is None:
    specs_table = blank_specs_table(df, batch_col)
    st.write("Type the **lower (LSL)** and/or **upper (USL)** limit for each test. Leave empty if there is no limit. "
             "Tests with no limits are skipped.")
else:
    st.write("Limits found in your file. You can edit them here.")
for c in ("lsl", "usl"):
    specs_table[c] = pd.to_numeric(specs_table[c], errors="coerce")
specs_table = st.data_editor(specs_table, num_rows="dynamic", width="stretch", hide_index=True,
                             column_config={"parameter": st.column_config.TextColumn("Test (column name)", required=True),
                                            "lsl": st.column_config.NumberColumn("LSL (lower limit)"),
                                            "usl": st.column_config.NumberColumn("USL (upper limit)"),
                                            "unit": st.column_config.TextColumn("Unit")})
c1, c2 = st.columns(2)
product = c1.text_input("Product name (optional)")
period = c2.text_input("Review period (optional)", placeholder="Jan–Dec 2026")

# ---- Step 3: analyse -----------------------------------------------------------------------
st.header("3. Analyse")
if st.button("▶️ Analyse", type="primary"):
    st.session_state["analysed"] = True
if not st.session_state.get("analysed"):
    st.stop()

try:
    specs = specs_from_table(specs_table)
    unknown = [p for p in specs if p not in df.columns]
    if unknown:
        st.warning(f"These tests are not columns in your data and were skipped: {', '.join(unknown)}")
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp)
        results = analyse(df, specs, batch_col=batch_col, charts_dir=out / "charts")
        md = to_markdown(results, product=product, period=period)
        html_report = to_html(md)
        js = results_json(results)
        charts = {r.name: (out / r.chart).read_bytes() if r.chart and (out / r.chart).exists() else None for r in results}
        zbuf = io.BytesIO()
        with zipfile.ZipFile(zbuf, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("report.md", md)
            z.writestr("report.html", html_report)
            z.writestr("results.json", js)
            for f in (out / "charts").glob("*.png"):
                z.write(f, f"charts/{f.name}")
except Exception as e:  # noqa: BLE001
    st.error(f"Analysis failed: {e}")
    st.stop()

st.subheader("Summary")
rows = []
for r in results:
    d, c = r.descriptive, r.capability
    rows.append({"Test": r.name, "n": d["n"], "Mean": round(d["mean"], 3), "RSD %": round(d["rsd_pct"], 2),
                 "Cpk": None if not c or c.cpk is None else round(c.cpk, 2),
                 "Ppk": None if not c or c.ppk is None else round(c.ppk, 2),
                 "OOS batches": len(r.oos_batches), "Verdict": f"{ICON.get(r.verdict, '')} {r.verdict}"})
st.dataframe(pd.DataFrame(rows), width="stretch", hide_index=True)
st.download_button("⬇️ Download full report (zip)", zbuf.getvalue(), "apqr_report.zip", "application/zip", type="primary")

st.subheader("Details")
for r in results:
    with st.expander(f"{ICON.get(r.verdict, '')} {r.name} — {r.verdict}", expanded=bool(r.oos_batches or r.trend_violations)):
        if charts[r.name]:
            st.image(charts[r.name])
        st.write(f"**OOS batches:** {', '.join(r.oos_batches) if r.oos_batches else 'None'}")
        if r.trend_violations:
            for t in r.trend_violations:
                st.write(f"- **{t['rule']}**: {t['description']} (batches: {', '.join(t['batches'])})")
        else:
            st.write("No trend-rule signals.")
st.caption("Statistics support, but do not replace, QA review and conclusions in the APQR.")
