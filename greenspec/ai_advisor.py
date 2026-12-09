"""AI suggestions for greener materials and processes, powered by Claude.

`get_suggestions` asks Claude for structured JSON (validated by the API against
ADVICE_SCHEMA) so the app can render cards and cross-check each suggestion
against the materials database. If no API key is configured, or the API call
fails, `offline_suggestions` produces rule-based advice from the database so
the app (and a live demo) never breaks.
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field

import anthropic

from .materials import Material, MaterialsDB
from .scoring import PROCESSES, Scorecard, material_score

MODEL = "claude-opus-5-5"
FALLBACK_BETA = "server-side-fallback-2026-07-01"

ADVICE_SCHEMA = {
    "type": "object",
    "properties": {
        "summary": {"type": "string"},
        "alternatives": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "material": {"type": "string"},
                    "why": {"type": "string"},
                    "estimated_impact": {"type": "string"},
                    "trade_offs": {"type": "string"},
                    "feasibility": {"type": "string", "enum": ["High", "Medium", "Low"]},
                },
                "required": ["material", "why", "estimated_impact", "trade_offs", "feasibility"],
                "additionalProperties": False,
            },
        },
        "process_tips": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["summary", "alternatives", "process_tips"],
    "additionalProperties": False,
}

SYSTEM_PROMPT = """You are GreenSpec AI, a sustainable product-design advisor for small \
manufacturers and design students. You give practical, technically feasible advice.

Rules:
- Suggest exactly two greener alternative materials that can genuinely perform the \
product's function (strength, safety, food contact, conductivity, etc.). Do not suggest \
a material that would make the product unsafe or unusable.
- Prefer materials from the provided database list and use their exact names when one fits.
- Quantify impact where you reasonably can (e.g. "~70% lower embodied carbon"), and be \
honest about uncertainty and trade-offs such as cost, weight or durability.
- Give two to four concrete process or design tips (design for disassembly, lightweighting, \
recycled content, renewable energy in manufacturing, etc.).
- Write in plain English for a non-specialist. Keep each field to one to three sentences."""


@dataclass
class Alternative:
    material: str
    why: str
    estimated_impact: str
    trade_offs: str
    feasibility: str
    db_match: str | None = None       # canonical DB name if the suggestion is in the database
    db_score: float | None = None     # its GreenSpec score (same process)
    score_delta: float | None = None  # vs the current material


@dataclass
class Advice:
    source: str  # "Claude (<model>)" or "Offline rule engine"
    summary: str
    alternatives: list[Alternative] = field(default_factory=list)
    process_tips: list[str] = field(default_factory=list)
    notice: str | None = None  # why we fell back, if we did

    def to_dict(self) -> dict:
        return asdict(self)


class AdvisorError(RuntimeError):
    """Raised when Claude cannot return usable advice."""


def build_prompt(product: str, description: str, material: Material, process: str,
                 market: str, card: Scorecard, db_names: list[str]) -> str:
    return f"""Product: {product}
Description: {description or "(none given)"}
Current material: {material.name} ({material.category})
Manufacturing process: {process}
Target market: {market}

GreenSpec scorecard (0-10, higher is greener):
- Carbon footprint: {card.carbon}
- Recyclability: {card.recyclability}
- Energy use: {card.energy}
- Water use: {card.water}
- Process efficiency: {card.process_score}
Overall: {card.overall}/100 (grade {card.grade})

Materials in our database: {", ".join(db_names)}

This product uses {material.name}. Suggest two greener alternatives and explain why, \
plus process tips that suit the {market} market."""


def make_client(api_key: str | None) -> anthropic.Anthropic:
    """Client from an explicit key, else from the environment / `ant auth login`."""
    return anthropic.Anthropic(api_key=api_key) if api_key else anthropic.Anthropic()


def get_suggestions(client: anthropic.Anthropic, product: str, description: str,
                    material: Material, process: str, market: str, card: Scorecard,
                    db: MaterialsDB) -> Advice:
    """Ask Claude for structured advice. Raises AdvisorError on any failure."""
    prompt = build_prompt(product, description, material, process, market, card, db.names)
    try:
        response = client.beta.messages.create(
            model=MODEL,
            max_tokens=16000,
            betas=[FALLBACK_BETA],
            fallbacks="default",  # re-run on a fallback model if a safety classifier declines
            system=SYSTEM_PROMPT,
            output_config={
                "effort": "medium",
                "format": {"type": "json_schema", "schema": ADVICE_SCHEMA},
            },
            messages=[{"role": "user", "content": prompt}],
        )
    except anthropic.AuthenticationError as e:
        raise AdvisorError("Invalid or missing Anthropic API key.") from e
    except anthropic.PermissionDeniedError as e:
        raise AdvisorError("API key lacks permission for this model.") from e
    except anthropic.RateLimitError as e:
        raise AdvisorError("Rate limited by the Claude API - try again shortly.") from e
    except anthropic.BadRequestError as e:
        raise AdvisorError(f"Bad request: {e.message}") from e
    except anthropic.APIStatusError as e:
        raise AdvisorError(f"Claude API error ({e.status_code}).") from e
    except anthropic.APIConnectionError as e:
        raise AdvisorError("Could not reach the Claude API (network error).") from e
    except anthropic.AnthropicError as e:
        raise AdvisorError(f"Claude API unavailable: {e}") from e
    except TypeError as e:  # the SDK raises TypeError when no credentials are configured
        if "authentication" in str(e).lower():
            raise AdvisorError("No Anthropic API key configured.") from e
        raise

    if response.stop_reason == "refusal":
        raise AdvisorError("Claude declined this request.")
    if response.stop_reason == "max_tokens":
        raise AdvisorError("Claude's answer was cut off.")
    text = next((b.text for b in response.content if b.type == "text"), None)
    if not text:
        raise AdvisorError("Claude returned no text.")
    return parse_advice(text, source=f"Claude ({response.model})")


def parse_advice(text: str, source: str) -> Advice:
    try:
        data = json.loads(text)
        alts = [Alternative(**{k: a[k] for k in
                               ("material", "why", "estimated_impact", "trade_offs", "feasibility")})
                for a in data["alternatives"]]
        return Advice(source=source, summary=data["summary"], alternatives=alts,
                      process_tips=list(data["process_tips"]))
    except (json.JSONDecodeError, KeyError, TypeError) as e:
        raise AdvisorError(f"Could not parse Claude's response: {e}") from e


def offline_suggestions(db: MaterialsDB, material: Material, process: str,
                        notice: str | None = None) -> Advice:
    """Rule-based advice from the database - used when Claude is unavailable."""
    base = material_score(material, process)
    alts = []
    for m in db.alternatives(material, n=2):
        impacts = []
        if material.carbon_kgco2e_per_kg and m.carbon_kgco2e_per_kg:
            pct = (1 - m.carbon_kgco2e_per_kg / material.carbon_kgco2e_per_kg) * 100
            impacts.append(f"~{pct:.0f}% {'lower' if pct >= 0 else 'higher'} embodied carbon per kg")
        if material.water_l_per_kg and m.water_l_per_kg:
            pct = (1 - m.water_l_per_kg / material.water_l_per_kg) * 100
            impacts.append(f"~{pct:.0f}% {'lower' if pct >= 0 else 'higher'} water use per kg")
        shared = sorted(set(material.applications) & set(m.applications))
        alts.append(Alternative(
            material=m.name,
            why=f"{m.name} is used for {', '.join(shared) or 'similar applications'} and scores "
                f"{material_score(m, process) - base:+.1f} points higher. {m.notes}.",
            estimated_impact="; ".join(impacts) or "Better overall GreenSpec score",
            trade_offs="Check mechanical properties, cost and supplier availability with the "
                       "materials engineer before switching.",
            feasibility="Medium",
        ))
    tips = ["Specify the highest recycled content your supplier can certify.",
            "Design for disassembly (screws/clips instead of glue) so materials can be separated.",
            "Reduce material mass through lightweighting or topology optimisation."]
    proc_score, _, proc_note = PROCESSES[process]
    if proc_score < 6.5:
        tips.insert(0, f"{process}: {proc_note.lower()}. Consider a lower-energy process or "
                       "near-net-shape manufacturing.")
    if not alts:
        summary = (f"{material.name} scores {base}/100 and is already among the greenest options "
                   "in our database for this use.")
    else:
        biggest = max(alts, key=lambda a: material_score(db.get(a.material), process))
        summary = f"{material.name} scores {base}/100. The most direct swap is {alts[0].material}"
        summary += ("." if biggest is alts[0]
                    else f"; the largest score gain comes from {biggest.material}.")
    return Advice(source="Offline rule engine", summary=summary, alternatives=alts,
                  process_tips=tips[:4], notice=notice)


def annotate_with_db(advice: Advice, db: MaterialsDB, current: Material, process: str) -> Advice:
    """Cross-check each suggested material against the database (validation step)."""
    base = material_score(current, process)
    for alt in advice.alternatives:
        match = db.resolve(alt.material)
        if match and match.name != current.name:
            alt.db_match = match.name
            alt.db_score = material_score(match, process)
            alt.score_delta = round(alt.db_score - base, 1)
    return advice
