"""GreenSpec AI - Streamlit web app.

Run locally:   streamlit run app.py
Secrets (optional, in .streamlit/secrets.toml or environment variables):
    ANTHROPIC_API_KEY        - enables Claude-powered suggestions
    MATERIALS_SHEET_CSV_URL  - Google Sheet "publish to web" CSV link for the materials DB
"""
from __future__ import annotations

import os
import re

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from greenspec.ai_advisor import (AdvisorError, annotate_with_db, get_suggestions, make_client,
                                  offline_suggestions)
from greenspec.materials import MaterialsDB, load_dataframe
from greenspec.regulations import DISCLAIMER, MARKETS, rules_for
from greenspec.report import build_pdf
from greenspec.scoring import GRADE_TEXT, PROCESSES, WEIGHTS, material_score, score_product

st.set_page_config(page_title="GreenSpec AI", page_icon="🌱", layout="wide")

GRADE_COLORS = {"A": "#1F8A4C", "B": "#6BAA3A", "C": "#D9A21B", "D": "#E0702A", "E": "#C0392B"}

EXAMPLES = {
    "Steel chair": ("Steel chair", "Virgin steel", "Welding / fabrication", "UAE", 6.0,
                    "Stackable office chair with tubular steel frame"),
    "Plastic bottle": ("Water bottle", "PET plastic", "Blow moulding", "European Union", 0.025,
                       "500 ml single-use drinking-water bottle"),
    "Glass window": ("Window pane", "Glass", "Glass forming / float process", "UAE", 25.0,
                     "1.2 m x 1 m double-glazed window unit"),
    "Copper wire": ("Electrical wire", "Copper", "Wire drawing", "European Union", 1.0,
                    "100 m roll of 2.5 mm2 household wiring"),
    "Concrete block": ("Concrete block", "Concrete", "Precast / moulded concrete", "Saudi Arabia",
                       18.0, "Hollow load-bearing masonry block"),
}


# ---------------------------------------------------------------- helpers
def secret(name: str) -> str | None:
    try:
        if name in st.secrets:
            return str(st.secrets[name])
    except Exception:  # no secrets.toml present
        pass
    return os.environ.get(name) or None


@st.cache_data(ttl=600, show_spinner=False)
def load_db(sheet_url: str | None):
    df, source = load_dataframe(sheet_url)
    return df, source


@st.cache_data(show_spinner=False, max_entries=200)
def cached_ai_advice(product, description, material_name, process, market, _card, _db, api_key):
    client = make_client(api_key)
    return get_suggestions(client, product, description, _db.get(material_name), process,
                           market, _card, _db)


def apply_example(key: str):
    name, mat, proc, market, mass, desc = EXAMPLES[key]
    st.session_state.update(f_product=name, f_material=mat, f_process=proc, f_market=market,
                            f_mass=mass, f_desc=desc)


def gauge(value: float, grade: str) -> go.Figure:
    fig = go.Figure(go.Indicator(
        mode="gauge+number", value=value, number={"suffix": "/100"},
        gauge={"axis": {"range": [0, 100]}, "bar": {"color": GRADE_COLORS[grade]},
               "steps": [{"range": [0, 35], "color": "#f6dcd8"}, {"range": [35, 50], "color": "#fbe5d2"},
                         {"range": [50, 65], "color": "#fbf0cf"}, {"range": [65, 80], "color": "#e3f0d3"},
                         {"range": [80, 100], "color": "#d2ecd9"}]},
    ))
    fig.update_layout(height=230, margin=dict(l=20, r=20, t=20, b=0))
    return fig


def factor_bar(card) -> go.Figure:
    f = card.factors()
    fig = px.bar(x=list(f.values()), y=list(f.keys()), orientation="h", range_x=[0, 10],
                 text=[f"{v:.1f}" for v in f.values()], labels={"x": "Score (0-10, higher = greener)", "y": ""},
                 color=list(f.values()), color_continuous_scale="RdYlGn", range_color=[0, 10])
    fig.update_layout(height=280, margin=dict(l=0, r=10, t=10, b=0), coloraxis_showscale=False,
                      yaxis={"categoryorder": "array", "categoryarray": list(f.keys())[::-1]})
    return fig


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-") or "product"


# ---------------------------------------------------------------- data
sheet_url = secret("MATERIALS_SHEET_CSV_URL")
api_key = secret("ANTHROPIC_API_KEY")
df, db_source = load_db(sheet_url)
db = MaterialsDB(df)

st.session_state.setdefault("history", [])
st.session_state.setdefault("result", None)

# ---------------------------------------------------------------- sidebar
with st.sidebar:
    st.title("🌱 GreenSpec AI")
    st.caption("AI-assisted sustainable product design advisor")
    claude_ready = bool(api_key)
    use_ai = st.toggle("Use Claude AI suggestions", value=claude_ready, disabled=not claude_ready,
                       help="Off = offline rule engine (no API cost, works without internet).")
    if claude_ready:
        st.success("Claude API key configured", icon="🔑")
    else:
        st.info("Claude is not configured, so suggestions come from the built-in offline "
                "engine, which ranks greener alternatives from the materials database. "
                "Add an ANTHROPIC_API_KEY secret to turn Claude on.", icon="ℹ️")
    st.caption(f"Materials database: **{len(db.names)} materials** · source: {db_source}")
    st.divider()
    st.markdown("**Try an example**")
    for key in EXAMPLES:
        st.button(key, on_click=apply_example, args=(key,), width="stretch")

# Shareable demo links: ?example=steel-chair runs that example automatically (&ai=0 = offline).
auto_submit = False
_qp = st.query_params.get("example")
_examples_by_slug = {slug(k): k for k in EXAMPLES}
if _qp in _examples_by_slug and st.session_state.get("_qp_done") != _qp:
    apply_example(_examples_by_slug[_qp])
    st.session_state["_qp_done"] = _qp
    auto_submit = True
if st.query_params.get("ai") == "0":
    use_ai = False

st.title("GreenSpec AI")
st.markdown("Describe your product and get a **sustainability scorecard**, **AI-generated greener "
            "alternatives**, a **regulatory check** and a **downloadable report**.")

tab_analyse, tab_compare, tab_db, tab_about = st.tabs(
    ["🔍 Analyse product", "📊 Compare", "🧱 Materials database", "ℹ️ About & method"])

# ---------------------------------------------------------------- analyse
with tab_analyse:
    with st.form("product_form"):
        c1, c2 = st.columns(2)
        product = c1.text_input("Product name *", key="f_product", placeholder="e.g. Office chair")
        material_input = c2.selectbox(
            "Material *", db.names, index=None, key="f_material", accept_new_options=True,
            placeholder="Pick or type a material (e.g. 'aluminum')")
        c3, c4 = st.columns(2)
        process = c3.selectbox("Manufacturing process *", list(PROCESSES), index=None,
                               key="f_process", placeholder="How is it made?")
        market = c4.selectbox("Country / market sold in *", MARKETS, index=None, key="f_market",
                              placeholder="Where is it sold?")
        with st.expander("Optional details (improves results)"):
            description = st.text_area("Short description", key="f_desc",
                                       placeholder="What does the product do? Size, use, lifetime...")
            mass = st.number_input("Product mass (kg)", min_value=0.0, step=0.1, key="f_mass",
                                   help="Used to estimate absolute kg CO2e, MJ and litres. 0 = unknown.")
        submitted = st.form_submit_button("Analyse sustainability", type="primary",
                                          width="stretch")

    if submitted or auto_submit:
        errors = []
        if not (product or "").strip():
            errors.append("Enter a product name.")
        mat = db.resolve(material_input or "")
        if not material_input:
            errors.append("Choose or type a material.")
        elif mat is None:
            errors.append(f"'{material_input}' is not in the materials database. Pick one from the list.")
        if not process:
            errors.append("Choose a manufacturing process.")
        if not market:
            errors.append("Choose a market.")
        if errors:
            for e in errors:
                st.error(e)
        else:
            if mat.name != material_input:
                st.info(f"Matched '{material_input}' to **{mat.name}** in the database.")
            card = score_product(mat, process, mass or None)
            regs = rules_for(market, mat)
            advice = None
            if use_ai:
                with st.spinner("Asking Claude for greener alternatives..."):
                    try:
                        advice = cached_ai_advice(product.strip(), description or "", mat.name,
                                                  process, market, card, db, api_key)
                    except AdvisorError as e:
                        advice = offline_suggestions(db, mat, process,
                                                     notice=f"Claude unavailable ({e}) - showing offline suggestions.")
            if advice is None:
                advice = offline_suggestions(db, mat, process)
                if not claude_ready:
                    advice.source = "Offline rule engine (Claude not configured)"
            advice = annotate_with_db(advice, db, mat, process)
            result = dict(product=product.strip(), description=description or "", market=market,
                          card=card, advice=advice, regs=regs)
            st.session_state.result = result
            st.session_state.history = [h for h in st.session_state.history
                                        if (h["product"], h["card"].material) != (result["product"], mat.name)]
            st.session_state.history.append(result)

    res = st.session_state.result
    if res:
        card, advice, regs = res["card"], res["advice"], res["regs"]
        st.divider()
        st.subheader(f"Results for {res['product']}")
        col_g, col_f = st.columns([1, 1.6])
        with col_g:
            st.plotly_chart(gauge(card.overall, card.grade), width="stretch")
            st.markdown(f"<h3 style='text-align:center;color:{GRADE_COLORS[card.grade]};margin-top:-10px'>"
                        f"Grade {card.grade}</h3><p style='text-align:center'>{GRADE_TEXT[card.grade]}</p>",
                        unsafe_allow_html=True)
        with col_f:
            st.markdown("**Sustainability scorecard**")
            st.plotly_chart(factor_bar(card), width="stretch")
        if card.mass_kg:
            m1, m2, m3 = st.columns(3)
            m1.metric("Carbon footprint", f"{card.carbon_kg:,.2f} kg CO₂e")
            m2.metric("Embodied energy", f"{card.energy_mj:,.1f} MJ")
            m3.metric("Water consumption", f"{card.water_l:,.0f} L")
        else:
            st.caption("Add the product mass under *Optional details* to see absolute footprint estimates.")

        st.markdown("### 🤖 Greener alternatives")
        if advice.notice:
            st.warning(advice.notice)
        st.caption(f"Source: {advice.source}")
        st.write(advice.summary)
        cols = st.columns(max(len(advice.alternatives), 1))
        for col, alt in zip(cols, advice.alternatives):
            with col.container(border=True):
                st.markdown(f"**{alt.material}**  ·  feasibility: *{alt.feasibility}*")
                st.write(alt.why)
                st.markdown(f"**Impact:** {alt.estimated_impact}")
                st.markdown(f"**Trade-offs:** {alt.trade_offs}")
                if alt.db_match:
                    st.success(f"Database check: {alt.db_match} scores {alt.db_score:.0f}/100 "
                               f"({alt.score_delta:+.1f} vs current)", icon="✅")
                else:
                    st.info("Not in GreenSpec database - engineer to verify", icon="🔎")
        if advice.process_tips:
            st.markdown("**Process & design tips**")
            for tip in advice.process_tips:
                st.markdown(f"- {tip}")

        st.markdown(f"### ⚖️ Regulatory check - {res['market']}")
        for market_name in dict.fromkeys(r["market"] for r in regs):
            with st.container(border=True):
                st.markdown(f"**{market_name}**")
                for r in (r for r in regs if r["market"] == market_name):
                    tag = " 🔺 *triggered by material*" if r["scope"] != "General" else ""
                    st.markdown(f"- **{r['title']}**{tag} - {r['detail']}")
        st.caption(DISCLAIMER)

        pdf = build_pdf(res["product"], res["description"], res["market"], card, advice, regs, db_source)
        st.download_button("📄 Download GreenSpec Report (PDF)", data=pdf,
                           file_name=f"greenspec-report-{slug(res['product'])}.pdf",
                           mime="application/pdf", type="primary")

# ---------------------------------------------------------------- compare
with tab_compare:
    hist = st.session_state.history
    if len(hist) < 2:
        st.info("Analyse at least two products (or the same product with different materials) to compare them here.")
    if hist:
        rows = [{"Product": h["product"], "Material": h["card"].material, "Process": h["card"].process,
                 "Market": h["market"], "Overall": h["card"].overall, "Grade": h["card"].grade,
                 **h["card"].factors()} for h in hist]
        cdf = pd.DataFrame(rows)
        st.dataframe(cdf, width="stretch", hide_index=True)
        long = cdf.melt(id_vars=["Product", "Material"], value_vars=list(hist[0]["card"].factors()),
                        var_name="Factor", value_name="Score")
        long["Item"] = long["Product"] + " (" + long["Material"] + ")"
        st.plotly_chart(px.bar(long, x="Factor", y="Score", color="Item", barmode="group",
                               range_y=[0, 10]), width="stretch")
        if st.button("Clear comparison"):
            st.session_state.history = []
            st.rerun()

# ---------------------------------------------------------------- database
with tab_db:
    st.markdown(f"**{len(db.names)} materials** · source: {db_source}")
    view = db.df.copy()
    view["greenspec_score"] = [material_score(db.get(n)) for n in view["material"]]
    cats = st.multiselect("Filter by category", sorted(view["category"].unique()))
    if cats:
        view = view[view["category"].isin(cats)]
    st.dataframe(view.drop(columns=["aliases"]).sort_values("greenspec_score", ascending=False),
                 width="stretch", hide_index=True)
    c1, c2 = st.columns(2)
    c1.plotly_chart(px.bar(view.sort_values("greenspec_score"), x="greenspec_score", y="material",
                           color="category", orientation="h", height=650,
                           title="Material-only GreenSpec score (standard process)"),
                    width="stretch")
    c2.plotly_chart(px.scatter(view, x="carbon_kgco2e_per_kg", y="recyclability_score", color="category",
                               size="energy_mj_per_kg", hover_name="material", log_x=True, height=650,
                               title="Embodied carbon vs recyclability (bubble = energy)"),
                    width="stretch")
    st.download_button("Download database (CSV)", view.to_csv(index=False), "materials.csv", "text/csv")

# ---------------------------------------------------------------- about
with tab_about:
    st.markdown(f"""
### How the score works
Each material in the database has four scores from 0-10 (higher = greener): **carbon footprint**,
**recyclability**, **energy use** and **water consumption**. Carbon, energy and water scores are
derived on a log scale from indicative cradle-to-gate reference data; recyclability is an expert
judgement. The manufacturing process adds a fifth **process efficiency** score.

**Overall score (0-100)** = weighted mean × 10, using weights:
{", ".join(f"{k} **{v:.0%}**" for k, v in WEIGHTS.items())}.

| Grade | Score | Meaning |
|---|---|---|
""" + "\n".join(f"| {g} | {r} | {GRADE_TEXT[g]} |" for g, r in
                zip("ABCDE", [">= 80", "65-79", "50-64", "35-49", "< 35"])) + """

### Where the AI comes in
Claude receives the product, material, process, market and scorecard, and returns **structured JSON**
with two alternatives and process tips. Every suggestion is cross-checked against the materials
database (✅ badge) so engineers can validate it. If Claude is unavailable, an offline rule engine
suggests higher-scoring materials that share an application.

### Limitations
Screening-level estimates for early design decisions - not a certified ISO 14040/14044 life-cycle
assessment. Regulatory content is indicative and not legal advice.
""")
