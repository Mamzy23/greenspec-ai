"""Unit tests for GreenSpec AI core logic (run: python -m pytest)."""
from __future__ import annotations

import json
from types import SimpleNamespace

import pandas as pd
import pytest

from greenspec import ai_advisor
from greenspec.ai_advisor import (Advice, AdvisorError, Alternative, annotate_with_db,
                                  get_suggestions, offline_suggestions, parse_advice)
from greenspec.materials import MaterialsDB, MaterialsDBError, load_dataframe, validate
from greenspec.regulations import MARKETS, rules_for
from greenspec.report import build_pdf
from greenspec.scoring import PROCESSES, grade, score_product, weighted_total


@pytest.fixture(scope="module")
def db():
    return MaterialsDB.from_csv()


# ------------------------------------------------------------ materials DB
def test_database_has_at_least_15_materials(db):
    assert len(db.names) >= 15


def test_all_scores_in_range(db):
    for m in db.materials.values():
        for s in (m.carbon_score, m.recyclability_score, m.energy_score, m.water_score):
            assert 0 <= s <= 10, m.name


@pytest.mark.parametrize("text,expected", [
    ("steel", "Virgin steel"),
    ("Recycled Steel", "Recycled steel"),
    ("aluminum", "Primary aluminium"),
    ("recycled aluminum can", "Recycled aluminium"),
    ("plastic bottle", "PET plastic"),
    ("copper wire", "Copper"),
    ("concrete block", "Concrete"),
    ("window glass", "Glass"),
    ("bambo", "Bamboo"),  # typo -> fuzzy match
])
def test_resolve(db, text, expected):
    assert db.resolve(text).name == expected


def test_resolve_unknown_returns_none(db):
    assert db.resolve("unobtainium") is None
    assert db.resolve("") is None


def test_validate_rejects_missing_columns():
    with pytest.raises(MaterialsDBError, match="missing columns"):
        validate(pd.DataFrame({"material": ["x"], "category": ["y"]}))


def test_validate_rejects_out_of_range_scores():
    df = pd.DataFrame({"material": ["x"], "category": ["Metal"], "carbon_score": [11],
                       "recyclability_score": [5], "energy_score": [5], "water_score": [5]})
    with pytest.raises(MaterialsDBError, match="between 0 and 10"):
        validate(df)


def test_validate_rejects_duplicates():
    row = {"material": "Steel", "category": "Metal", "carbon_score": 5,
           "recyclability_score": 5, "energy_score": 5, "water_score": 5}
    with pytest.raises(MaterialsDBError, match="Duplicate"):
        validate(pd.DataFrame([row, {**row, "material": "steel"}]))


def test_bad_sheet_url_falls_back_to_bundled_csv():
    df, source = load_dataframe("file:///definitely/not/here.csv")
    assert len(df) >= 15 and source.startswith("Bundled CSV (Google Sheet failed")


def test_alternatives_are_greener_and_share_application(db):
    steel = db.get("Virgin steel")
    alts = db.alternatives(steel)
    assert alts
    base = score_product(steel, "Casting").overall
    for a in alts:
        assert set(a.applications) & set(steel.applications)
        assert score_product(a, "Casting").overall > base


@pytest.mark.parametrize("current,expected_first", [
    ("Virgin steel", "Recycled steel"),
    ("Primary aluminium", "Recycled aluminium"),
    ("PET plastic", "Recycled PET (rPET)"),
    ("Copper", "Recycled copper"),
    ("Glass", "Recycled glass"),
    ("Concrete", "Low-carbon concrete"),
    ("Carbon-fibre composite", "Glass-fibre composite"),
])
def test_alternatives_are_technically_sensible(db, current, expected_first):
    # Regression: plain score ranking suggested concrete for a steel chair / bike frame.
    alts = [a.name for a in db.alternatives(db.get(current))]
    assert alts[0] == expected_first
    if db.get(current).category != "Mineral":
        assert not any("concrete" in a.lower() for a in alts)


# ------------------------------------------------------------ scoring
def test_weighted_total_bounds():
    assert weighted_total(10, 10, 10, 10, 10) == 100
    assert weighted_total(0, 0, 0, 0, 0) == 0
    assert weighted_total(5, 5, 5, 5, 5) == 50


def test_weighted_total_rejects_bad_input():
    with pytest.raises(ValueError):
        weighted_total(11, 5, 5, 5)


@pytest.mark.parametrize("score,letter", [(95, "A"), (80, "A"), (79.9, "B"), (65, "B"),
                                          (50, "C"), (35, "D"), (10, "E")])
def test_grade(score, letter):
    assert grade(score) == letter


def test_recycled_beats_virgin(db):
    for virgin, recycled in [("Virgin steel", "Recycled steel"), ("Primary aluminium", "Recycled aluminium"),
                             ("PET plastic", "Recycled PET (rPET)"), ("Copper", "Recycled copper")]:
        assert score_product(db.get(recycled), "Casting").overall > score_product(db.get(virgin), "Casting").overall


def test_footprint_scales_with_mass(db):
    m = db.get("Virgin steel")
    a = score_product(m, "Casting", 1.0)
    b = score_product(m, "Casting", 10.0)
    assert b.carbon_kg == pytest.approx(a.carbon_kg * 10, rel=1e-2)
    assert score_product(m, "Casting").carbon_kg is None


def test_better_process_scores_higher(db):
    m = db.get("Virgin steel")
    assert score_product(m, "Hand assembly / crafting").overall > score_product(m, "CNC machining").overall


def test_unknown_process_rejected(db):
    with pytest.raises(ValueError):
        score_product(db.get("Glass"), "Teleportation")


# ------------------------------------------------------------ regulations
@pytest.mark.parametrize("market", MARKETS)
def test_every_market_has_rules(db, market):
    rules = rules_for(market, db.get("Glass"))
    assert len(rules) >= 3


def test_cbam_triggered_for_steel_in_eu_only(db):
    titles = lambda mkt, mat: [r["title"] for r in rules_for(mkt, db.get(mat))]
    assert any("CBAM" in t or "Carbon Border" in t for t in titles("European Union", "Virgin steel"))
    assert not any("Carbon Border" in t for t in titles("European Union", "Glass"))


def test_uae_green_building_triggered_for_glazing(db):
    # Regression: found in the 10-product test (glass window, UAE) - glazing was not covered.
    titles = [r["title"] for r in rules_for("UAE", db.get("Glass"))]
    assert any("Green building" in t for t in titles)


def test_uae_plastic_ban_triggered_for_packaging_plastic(db):
    titles = [r["title"] for r in rules_for("UAE", db.get("PET plastic"))]
    assert any("Single-use plastics" in t for t in titles)


# ------------------------------------------------------------ AI advisor
def test_offline_suggestions(db):
    adv = offline_suggestions(db, db.get("PET plastic"), "Blow moulding")
    assert adv.source == "Offline rule engine"
    assert len(adv.alternatives) == 2
    assert adv.process_tips


def test_parse_advice_valid():
    payload = {"summary": "s", "process_tips": ["t"], "alternatives": [
        {"material": "Recycled steel", "why": "w", "estimated_impact": "i",
         "trade_offs": "t", "feasibility": "High"}]}
    adv = parse_advice(json.dumps(payload), "Claude")
    assert adv.alternatives[0].material == "Recycled steel"


def test_parse_advice_invalid():
    with pytest.raises(AdvisorError):
        parse_advice("not json", "Claude")


def test_annotate_with_db(db):
    adv = Advice("x", "s", [Alternative("recycled steel", "w", "i", "t", "High"),
                            Alternative("Mycelium foam", "w", "i", "t", "Low")])
    annotate_with_db(adv, db, db.get("Virgin steel"), "Casting")
    assert adv.alternatives[0].db_match == "Recycled steel"
    assert adv.alternatives[0].score_delta > 0
    assert adv.alternatives[1].db_match is None


class _FakeMessages:
    def __init__(self, response=None, exc=None):
        self.response, self.exc, self.kwargs = response, exc, None

    def create(self, **kwargs):
        self.kwargs = kwargs
        if self.exc:
            raise self.exc
        return self.response


def _fake_client(response=None, exc=None):
    msgs = _FakeMessages(response, exc)
    return SimpleNamespace(beta=SimpleNamespace(messages=msgs)), msgs


def test_get_suggestions_calls_claude_correctly(db):
    payload = {"summary": "Use recycled steel.", "process_tips": ["Use EAF steel"], "alternatives": [
        {"material": "Recycled steel", "why": "w", "estimated_impact": "~70% less CO2",
         "trade_offs": "t", "feasibility": "High"},
        {"material": "Recycled aluminium", "why": "w", "estimated_impact": "i",
         "trade_offs": "t", "feasibility": "Medium"}]}
    resp = SimpleNamespace(stop_reason="end_turn", model="claude-opus-5-5",
                           content=[SimpleNamespace(type="text", text=json.dumps(payload))])
    client, msgs = _fake_client(resp)
    m = db.get("Virgin steel")
    card = score_product(m, "Welding / fabrication")
    adv = get_suggestions(client, "Chair", "", m, "Welding / fabrication", "UAE", card, db)
    assert adv.source == "Claude (claude-opus-5-5)"
    assert len(adv.alternatives) == 2
    assert msgs.kwargs["model"] == ai_advisor.MODEL
    assert msgs.kwargs["output_config"]["format"]["type"] == "json_schema"
    assert "Virgin steel" in msgs.kwargs["messages"][0]["content"]


def test_get_suggestions_refusal_raises(db):
    resp = SimpleNamespace(stop_reason="refusal", model="m", content=[])
    client, _ = _fake_client(resp)
    m = db.get("Glass")
    with pytest.raises(AdvisorError, match="declined"):
        get_suggestions(client, "x", "", m, "Casting", "UAE", score_product(m, "Casting"), db)


def test_get_suggestions_network_error_raises(db):
    import anthropic
    import httpx2
    exc = anthropic.APIConnectionError(request=httpx2.Request("POST", "https://api.anthropic.com"))
    client, _ = _fake_client(exc=exc)
    m = db.get("Glass")
    with pytest.raises(AdvisorError, match="network"):
        get_suggestions(client, "x", "", m, "Casting", "UAE", score_product(m, "Casting"), db)


def test_get_suggestions_without_credentials_falls_back(db, monkeypatch):
    # Regression: with no key the SDK raises TypeError, which used to crash the app.
    for var in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"):
        monkeypatch.delenv(var, raising=False)
    import anthropic
    client = anthropic.Anthropic()
    m = db.get("Glass")
    try:
        get_suggestions(client, "x", "", m, "Casting", "UAE", score_product(m, "Casting"), db)
    except AdvisorError:
        pass  # expected when no credentials; any other exception fails the test


# ------------------------------------------------------------ report
def test_pdf_report_generated(db):
    m = db.get("Copper")
    card = score_product(m, "Wire drawing", 1.0)
    adv = annotate_with_db(offline_suggestions(db, m, "Wire drawing"), db, m, "Wire drawing")
    pdf = build_pdf("Wire", "desc", "European Union", card, adv,
                    rules_for("European Union", m), "Bundled CSV")
    assert pdf.startswith(b"%PDF") and len(pdf) > 3000


def test_all_processes_have_valid_scores():
    for name, (score, mult, note) in PROCESSES.items():
        assert 0 <= score <= 10 and mult >= 1.0 and note
