"""Regulations panel: general rules per market + material-triggered rules.

Content is an indicative summary for educational use (owned by the BBA research
lead) and is NOT legal advice. Each rule has an `applies` predicate so the
panel only shows what is relevant to the chosen material and market.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from .materials import Material

MARKETS = ["UAE", "European Union", "United Kingdom", "Saudi Arabia", "United States", "International"]

DISCLAIMER = (
    "Indicative summary for educational purposes - not legal advice. Verify current "
    "requirements and dates with the relevant authority before acting."
)


@dataclass(frozen=True)
class Rule:
    market: str
    title: str
    detail: str
    applies: Callable[[Material], bool]


def _always(m: Material) -> bool:
    return True


def _cat(*cats: str) -> Callable[[Material], bool]:
    return lambda m: m.category.lower() in {c.lower() for c in cats}


def _app(*apps: str) -> Callable[[Material], bool]:
    return lambda m: bool(set(m.applications) & set(apps))


def _name(*words: str) -> Callable[[Material], bool]:
    return lambda m: any(w in m.name.lower() for w in words)


def _cbam(m: Material) -> bool:
    n = m.name.lower()
    return any(w in n for w in ("steel", "aluminium", "concrete"))


RULES: list[Rule] = [
    # ---------------- UAE ----------------
    Rule("UAE", "UAE Net Zero 2050 Strategic Initiative",
         "National target of net-zero greenhouse-gas emissions by 2050; manufacturers are expected to "
         "cut industrial emissions and adopt cleaner production.", _always),
    Rule("UAE", "Federal Decree-Law No. 11 of 2024 (Climate Change)",
         "Requires public and private entities to measure, report and reduce their greenhouse-gas "
         "emissions, with penalties for non-compliance.", _always),
    Rule("UAE", "UAE Circular Economy Policy 2021-2031",
         "Promotes sustainable manufacturing, resource efficiency and design for reuse/recycling.", _always),
    Rule("UAE", "Single-use plastics ban (Ministerial Resolution 380/2022)",
         "Single-use plastic bags banned from 1 Jan 2024; further single-use plastic products "
         "(cups, cutlery, containers, etc.) phased out from 1 Jan 2026.",
         lambda m: m.category == "Plastic" and "packaging" in m.applications),
    Rule("UAE", "Green building codes (Estidama Pearl / Dubai Al Sa'fat)",
         "Construction materials are assessed for embodied carbon, recycled content and local sourcing "
         "under Abu Dhabi and Dubai green-building rating systems.",
         _app("construction", "structural", "glazing")),
    Rule("UAE", "ECAS / UAE energy-efficiency labelling",
         "Electrical products sold in the UAE need Emirates Conformity Assessment Scheme certification "
         "and, for appliances, an energy-efficiency label.", _app("electrical")),
    # ---------------- EU ----------------
    Rule("European Union", "European Green Deal & Climate Law",
         "Binding goal of climate neutrality by 2050 and a 55% emissions cut by 2030 (vs 1990).", _always),
    Rule("European Union", "Ecodesign for Sustainable Products Regulation (EU) 2024/1781",
         "Sets durability, repairability and recycled-content requirements by product group and "
         "introduces the Digital Product Passport.", _always),
    Rule("European Union", "REACH (EC 1907/2006)",
         "Substances of very high concern in a product must be registered, restricted or disclosed.", _always),
    Rule("European Union", "Carbon Border Adjustment Mechanism (EU) 2023/956",
         "From 2026 importers of iron & steel, aluminium and cement must buy CBAM certificates "
         "for embedded emissions - low-carbon or recycled feedstock directly reduces cost.", _cbam),
    Rule("European Union", "Packaging & Packaging Waste Regulation (EU) 2025/40",
         "All packaging must be recyclable by 2030, with minimum recycled-content targets for plastic packaging.",
         _app("packaging")),
    Rule("European Union", "Single-Use Plastics Directive (EU) 2019/904",
         "PET beverage bottles must contain 25% recycled plastic from 2025 and 30% from 2030; caps must be tethered.",
         lambda m: m.category == "Plastic" and "packaging" in m.applications),
    Rule("European Union", "RoHS Directive 2011/65/EU & WEEE",
         "Electrical/electronic equipment must limit lead, mercury, cadmium etc. and be collected for recycling.",
         _app("electrical")),
    Rule("European Union", "EU Deforestation Regulation (EU) 2023/1115",
         "Wood and paper products must come with due diligence proving they are deforestation-free "
         "(check the current application date).", _cat("Bio-based")),
    Rule("European Union", "EU Strategy for Sustainable & Circular Textiles",
         "Extended producer responsibility for textiles and stricter ecodesign rules for apparel.", _cat("Textile")),
    # ---------------- UK ----------------
    Rule("United Kingdom", "Climate Change Act 2008 (Net Zero 2050)",
         "Legally binding net-zero target for 2050 with five-yearly carbon budgets.", _always),
    Rule("United Kingdom", "UK Plastic Packaging Tax",
         "Tax per tonne on plastic packaging containing less than 30% recycled plastic.",
         lambda m: m.category == "Plastic" and "packaging" in m.applications),
    Rule("United Kingdom", "Packaging Extended Producer Responsibility",
         "Producers pay the full cost of collecting and recycling the packaging they place on the market.",
         _app("packaging")),
    Rule("United Kingdom", "UK CBAM (planned from 2027)",
         "Carbon levy planned on imported steel, aluminium, cement and other carbon-intensive goods.", _cbam),
    # ---------------- Saudi Arabia ----------------
    Rule("Saudi Arabia", "Saudi Green Initiative - Net Zero 2060",
         "National net-zero target for 2060 with programmes for emissions reduction and circular carbon economy.",
         _always),
    Rule("Saudi Arabia", "SASO technical regulations",
         "Products must meet Saudi Standards, Metrology and Quality Organization regulations; energy-efficiency "
         "labels apply to appliances.", _always),
    Rule("Saudi Arabia", "Saudi Building Code - energy conservation (SBC 601/602)",
         "Building materials and envelopes must meet thermal and energy-efficiency requirements.",
         _app("construction", "glazing")),
    # ---------------- USA ----------------
    Rule("United States", "EPA Sustainable Materials Management",
         "Federal guidance encouraging life-cycle thinking; ENERGY STAR applies to energy-using products.", _always),
    Rule("United States", "State packaging EPR laws (e.g. California SB 54)",
         "Producers must ensure packaging is recyclable or compostable and cut single-use plastic.",
         _app("packaging")),
    Rule("United States", "California Proposition 65",
         "Warnings required for products exposing consumers to listed chemicals (e.g. some PVC additives).",
         _always),
    # ---------------- International ----------------
    Rule("International", "ISO 14001 Environmental Management Systems",
         "Framework for managing and continually improving environmental performance.", _always),
    Rule("International", "ISO 14040/14044 & ISO 14067",
         "Standards for life-cycle assessment and for calculating a product's carbon footprint.", _always),
    Rule("International", "GHG Protocol Product Standard",
         "Method for reporting product life-cycle (Scope 3) emissions to customers and investors.", _always),
    Rule("International", "Basel Convention plastic waste amendments",
         "Cross-border shipments of mixed or contaminated plastic waste need prior informed consent.",
         _cat("Plastic")),
]

def rules_for(market: str, material: Material) -> list[dict]:
    """Return applicable rules for a market (+ International baseline), general first."""
    markets = [market] if market == "International" else [market, "International"]
    out = []
    for r in RULES:
        if r.market in markets and r.applies(material):
            out.append({
                "market": r.market,
                "title": r.title,
                "detail": r.detail,
                "scope": "General" if r.applies is _always else "Triggered by material",
            })
    # market-specific first, then International; general rules before triggered ones
    out.sort(key=lambda d: (d["market"] == "International", d["scope"] != "General"))
    return out
