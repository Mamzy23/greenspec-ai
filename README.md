# 🌱 GreenSpec AI

**AI-assisted sustainable product design advisor.** A user enters a product, its material, how it is
manufactured and where it is sold, and gets back:

1. **A sustainability scorecard**: carbon footprint, recyclability, energy use and water consumption,
   plus an overall 0-100 score and an A-E grade.
2. **AI-generated greener alternatives** from Claude, each cross-checked against the materials database.
3. **A regulatory check** against UAE, EU, UK, Saudi, US and international rules.
4. **A downloadable PDF GreenSpec Report**.

Built with Python, Streamlit, the Anthropic Claude API, pandas, Plotly and ReportLab.

---

## Quick start

```bash
pip install -r requirements.txt
streamlit run app.py
```

The app opens at http://localhost:8501. It runs without an API key: the **offline rule engine**
gives database-driven suggestions instead of Claude.

### Turning on Claude

Copy `.streamlit/secrets.toml.example` to `.streamlit/secrets.toml` and add your key:

```toml
ANTHROPIC_API_KEY = "sk-ant-..."
```

You can create a key at https://console.anthropic.com. **Never commit `secrets.toml`**; it is already in `.gitignore`.

### Connecting the shared Google Sheet (materials database)

1. Open the Google Sheet and go to **File → Share → Publish to web**. Choose the sheet and **CSV** format,
   then copy the link.
2. Add it as a secret: `MATERIALS_SHEET_CSV_URL = "https://docs.google.com/.../pub?output=csv"`.
3. The sheet needs the same columns as `data/materials.csv`. The required ones are `material, category,
   carbon_score, recyclability_score, energy_score, water_score`. The app validates the sheet (missing
   columns, scores outside 0-10, duplicates). If the sheet is broken or unreachable, the app falls back
   to the bundled CSV and says so in the sidebar.

---

## Deploy to Streamlit Community Cloud (free)

1. Push this folder to a **public GitHub repository**.
2. Go to https://share.streamlit.io, click **New app**, then pick the repo, branch `main` and file `app.py`.
3. Under **Advanced settings → Secrets**, paste your `ANTHROPIC_API_KEY` (and optionally
   `MATERIALS_SHEET_CSV_URL`).
4. Click **Deploy**. You get a public URL like `https://greenspec-ai.streamlit.app`.

**Demo links:** `?example=steel-chair` runs that example automatically, and `&ai=0` forces offline
mode. The available examples are `steel-chair`, `plastic-bottle`, `glass-window`, `copper-wire` and
`concrete-block`. These links are useful as a backup during the live presentation.

---

## Project structure

```
app.py                       Streamlit UI (Analyse / Compare / Materials database / About tabs)
greenspec/
  materials.py               DB loading (Google Sheet or CSV), validation, fuzzy lookup, alternatives
  scoring.py                 Weighted scoring model, process table, footprint estimates, grades
  ai_advisor.py              Claude API integration (structured JSON) + offline fallback + DB cross-check
  regulations.py             Rule engine: general + material-triggered regulations per market
  report.py                  PDF report generation (ReportLab)
data/materials.csv           29 materials with reference values and 0-10 scores
scripts/
  build_materials_db.py      Regenerates materials.csv from reference values (documents the method)
  run_product_tests.py       Phase-4 test plan: 10 real products -> docs/test_results.md
tests/                       60 automated tests (pytest): unit, integration and UI (Streamlit AppTest)
docs/                        Test results, sample PDF reports, screenshots
```

## Architecture

```
 User ──► Streamlit form ──► MaterialsDB.resolve()  (fuzzy match: "aluminum" → Primary aluminium)
                                   │
                                   ▼
                          scoring.score_product()  ──► scorecard + charts
                                   │
               ┌───────────────────┼─────────────────────┐
               ▼                   ▼                     ▼
     ai_advisor (Claude API)   regulations.rules_for()   report.build_pdf()
     structured JSON output    market + material rules   downloadable PDF
     └─ fallback: offline rule engine
     └─ annotate_with_db(): every AI suggestion validated against the DB
```

### Scoring model

The overall score (0-100) is a weighted mean of five 0-10 factor scores:

| Factor | Weight | Source |
|---|---|---|
| Carbon footprint | 30% | log-scaled from kg CO2e/kg |
| Recyclability | 25% | expert judgement |
| Energy use | 20% | log-scaled from MJ/kg |
| Water use | 15% | log-scaled from L/kg |
| Process efficiency | 10% | manufacturing-process table |

The grades are A ≥ 80, B ≥ 65, C ≥ 50, D ≥ 35 and E < 35. If the product mass is given, the app
also estimates absolute footprints: `mass × per-kg factor × process overhead`.

### Claude integration

- Model: `claude-opus-5-5`, called through the official `anthropic` Python SDK.
- **Structured outputs** (`output_config.format` with a JSON schema) guarantee machine-readable
  answers, which the app renders as cards and puts into the PDF.
- **Server-side refusal fallback** (`fallbacks="default"`) is enabled. Refusals, network errors,
  rate limits and missing keys all degrade gracefully to the offline engine with a visible notice.
- Responses are cached per input with `st.cache_data` to avoid paying twice for the same query.

## Testing

```bash
pip install -r requirements-dev.txt
python -m pytest                       # 60 automated tests
python scripts/run_product_tests.py    # 10-product test plan (add --ai to include Claude)
```

See `docs/test_results.md` for the latest 10-product results.

## Limitations

These are screening-level estimates for early design decisions, not a certified ISO 14040/14044
life-cycle assessment. The reference data is indicative, and the Mech/Civil stream should verify it
in the Google Sheet. The regulatory content is a summary for education and is not legal advice.
