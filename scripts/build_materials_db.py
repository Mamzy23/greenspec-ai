"""Build data/materials.csv from indicative reference values.

Reference values are *indicative* cradle-to-gate figures for educational use,
compiled from public sources such as the ICE (Inventory of Carbon & Energy)
database and published LCA literature. The Mech/Elec/Civil team should verify
and refine them in the shared Google Sheet.

Scores (1-10, higher = greener) are derived on a log scale so that a material
with 10x the carbon of another loses a fixed number of points, not a fixed
fraction. Recyclability is a judgement score entered directly.

Run:  python scripts/build_materials_db.py
"""
from __future__ import annotations

import csv
import math
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "data" / "materials.csv"

# Log-scale bounds: values at/below LOW score 10, values at/above HIGH score 1.
BOUNDS = {
    "carbon_kgco2e_per_kg": (0.05, 30.0),
    "energy_mj_per_kg": (0.5, 300.0),
    "water_l_per_kg": (1.0, 20000.0),
}

# name, category, applications(;), aliases(;), kgCO2e/kg, MJ/kg, L water/kg, recyclability(1-10), note
RAW = [
    ("Virgin steel", "Metal", "structural;furniture;enclosure;construction", "steel;mild steel;carbon steel;iron", 2.3, 25, 45, 9, "Blast-furnace route; infinitely recyclable"),
    ("Recycled steel", "Metal", "structural;furniture;enclosure;construction", "eaf steel;scrap steel;secondary steel", 0.7, 10, 20, 9, "Electric-arc-furnace route from scrap"),
    ("Stainless steel", "Metal", "furniture;enclosure;kitchenware;structural", "stainless;inox;304 steel;316 steel", 5.0, 55, 70, 9, "Chromium/nickel alloying raises footprint"),
    ("Primary aluminium", "Metal", "structural;furniture;packaging;enclosure;electrical", "aluminium;aluminum;alu;virgin aluminium", 12.0, 170, 90, 10, "Electrolysis is very energy-intensive"),
    ("Recycled aluminium", "Metal", "structural;furniture;packaging;enclosure;electrical", "recycled aluminum;secondary aluminium", 0.8, 12, 10, 10, "Uses ~5% of the energy of primary"),
    ("Copper", "Metal", "electrical;piping", "copper wire;cu;virgin copper", 3.8, 55, 300, 9, "Mining is water-intensive"),
    ("Recycled copper", "Metal", "electrical;piping", "secondary copper;scrap copper", 0.9, 15, 30, 9, "Re-melted scrap, same conductivity"),
    ("Glass", "Glass/Ceramic", "glazing;packaging", "float glass;soda-lime glass;window glass;glass bottle", 1.2, 15, 15, 8, "Container glass is widely recycled"),
    ("Recycled glass", "Glass/Ceramic", "glazing;packaging", "cullet;recycled cullet", 0.6, 9, 10, 8, "Each 10% cullet cuts furnace energy ~3%"),
    ("Concrete", "Mineral", "construction;structural", "cement;concrete block;ordinary concrete;opc concrete", 0.13, 1.0, 1.5, 3, "Low per kg but used in huge volumes"),
    ("Low-carbon concrete", "Mineral", "construction;structural", "ggbs concrete;fly ash concrete;green concrete", 0.08, 0.8, 1.5, 3, "Cement partly replaced by GGBS/fly ash"),
    ("Clay brick", "Mineral", "construction", "brick;ceramic;fired clay;terracotta", 0.24, 3.0, 3, 3, "Kiln firing dominates impact"),
    ("Timber (FSC softwood)", "Bio-based", "furniture;structural;construction", "wood;timber;softwood;pine;plywood", 0.3, 7.4, 20, 6, "Stores biogenic carbon if sustainably sourced"),
    ("Bamboo", "Bio-based", "furniture;construction;kitchenware", "bamboo board;engineered bamboo", 0.25, 5, 30, 6, "Fast-growing, high strength-to-weight"),
    ("Cork", "Bio-based", "furniture;construction;packaging", "cork board;agglomerated cork", 0.2, 4, 15, 6, "Bark harvested without felling the tree"),
    ("Cardboard", "Bio-based", "packaging", "paper;paperboard;corrugated board;carton", 1.0, 25, 50, 9, "Highest recycling rate of any packaging"),
    ("Recycled cardboard", "Bio-based", "packaging", "recycled paper;recycled paperboard", 0.6, 15, 15, 9, "Lower energy and water than virgin pulp"),
    ("PET plastic", "Plastic", "packaging;textile", "pet;polyethylene terephthalate;plastic bottle;plastic", 2.5, 80, 60, 6, "Recyclable but often downcycled"),
    ("Recycled PET (rPET)", "Plastic", "packaging;textile", "rpet;recycled plastic;recycled pet", 0.9, 30, 20, 6, "Food-grade rPET widely available"),
    ("HDPE", "Plastic", "packaging;piping", "high density polyethylene;polyethylene;pe", 1.9, 76, 40, 7, "Common kerbside recyclable"),
    ("Polypropylene (PP)", "Plastic", "packaging;furniture;enclosure", "pp;polypropylene", 1.7, 73, 40, 5, "Recyclable, lower collection rates"),
    ("PVC", "Plastic", "piping;construction;electrical", "polyvinyl chloride;vinyl;upvc", 2.4, 70, 50, 2, "Chlorine content complicates recycling"),
    ("ABS plastic", "Plastic", "enclosure;electrical", "abs;acrylonitrile butadiene styrene", 3.3, 95, 60, 4, "Common for electronics housings"),
    ("PLA bioplastic", "Plastic", "packaging", "pla;polylactic acid;bioplastic;compostable plastic", 1.3, 50, 150, 3, "Needs industrial composting"),
    ("Conventional cotton", "Textile", "textile", "cotton;cotton fabric", 5.9, 55, 10000, 4, "Extremely water-intensive irrigation"),
    ("Organic cotton", "Textile", "textile", "organic cotton fabric", 3.8, 40, 2000, 4, "No synthetic fertiliser; mostly rain-fed"),
    ("Recycled polyester", "Textile", "textile", "rpet fabric;recycled polyester fabric", 1.6, 40, 20, 4, "Made from post-consumer PET bottles"),
    ("Carbon-fibre composite", "Composite", "structural;sports;enclosure", "cfrp;carbon fibre;carbon fiber", 30.0, 280, 100, 1, "Very light but hard to recycle"),
    ("Glass-fibre composite", "Composite", "structural;enclosure", "gfrp;fibreglass;fiberglass", 8.1, 100, 50, 2, "Thermoset resin limits recycling"),
]


def log_score(value: float, low: float, high: float) -> float:
    """Map value to a 1..10 score on a log scale (lower value = higher score)."""
    value = min(max(value, low), high)
    frac = (math.log10(value) - math.log10(low)) / (math.log10(high) - math.log10(low))
    return round(10 - 9 * frac, 1)


def main() -> None:
    OUT.parent.mkdir(parents=True, exist_ok=True)
    fields = [
        "material", "category", "applications", "aliases",
        "carbon_kgco2e_per_kg", "energy_mj_per_kg", "water_l_per_kg",
        "carbon_score", "recyclability_score", "energy_score", "water_score", "notes",
    ]
    with OUT.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        for name, cat, apps, aliases, co2, mj, water, recyc, note in RAW:
            w.writerow({
                "material": name, "category": cat, "applications": apps, "aliases": aliases,
                "carbon_kgco2e_per_kg": co2, "energy_mj_per_kg": mj, "water_l_per_kg": water,
                "carbon_score": log_score(co2, *BOUNDS["carbon_kgco2e_per_kg"]),
                "recyclability_score": recyc,
                "energy_score": log_score(mj, *BOUNDS["energy_mj_per_kg"]),
                "water_score": log_score(water, *BOUNDS["water_l_per_kg"]),
                "notes": note,
            })
    print(f"Wrote {len(RAW)} materials to {OUT}")


if __name__ == "__main__":
    main()
