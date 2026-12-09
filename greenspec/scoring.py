"""Sustainability scoring model.

Overall score (0-100, higher = greener) is a weighted mean of five 0-10 factors:

    carbon 30% | recyclability 25% | energy 20% | water 15% | process 10%

The four material factors come from the materials database; the process factor
comes from the manufacturing-process table below. When the product mass is
known, absolute footprints (kg CO2e, MJ, litres) are also estimated:

    footprint = mass_kg x per-kg factor x process overhead multiplier
"""
from __future__ import annotations

from dataclasses import asdict, dataclass

from .materials import Material

WEIGHTS = {
    "carbon": 0.30,
    "recyclability": 0.25,
    "energy": 0.20,
    "water": 0.15,
    "process": 0.10,
}

# process name -> (efficiency score 0-10, carbon/energy overhead multiplier, note)
PROCESSES: dict[str, tuple[float, float, str]] = {
    "Hand assembly / crafting": (9.5, 1.00, "Minimal machine energy"),
    "Woodworking / joinery": (8.5, 1.05, "Low energy; offcuts can be reused"),
    "Precast / moulded concrete": (8.0, 1.05, "Factory casting reduces waste vs on-site"),
    "Wire drawing": (8.0, 1.08, "Efficient continuous process"),
    "Die-cutting / folding (paper & board)": (8.0, 1.05, "Low energy; trim waste is recycled"),
    "Extrusion": (7.5, 1.10, "Continuous, low scrap"),
    "Sheet metal forming / stamping": (7.5, 1.10, "Scrap is easily recycled"),
    "Blow moulding": (7.0, 1.10, "Standard for bottles; moderate energy"),
    "Injection moulding": (7.0, 1.12, "Efficient at scale; sprues can be reground"),
    "Welding / fabrication": (6.5, 1.12, "Energy for welding and finishing"),
    "Casting": (6.0, 1.15, "Melting energy; risers and gates scrap"),
    "Glass forming / float process": (6.0, 1.15, "Furnaces run continuously at ~1500 C"),
    "Weaving / knitting / dyeing": (5.5, 1.15, "Dyeing is water- and chemical-intensive"),
    "Forging": (5.5, 1.20, "Reheating billets is energy-intensive"),
    "Kiln firing": (5.0, 1.20, "High-temperature firing"),
    "3D printing (additive)": (5.0, 1.25, "Low waste but high energy per kg"),
    "Composite lay-up / curing": (4.5, 1.25, "Autoclave curing is energy-intensive; offcuts not recyclable"),
    "CNC machining": (4.5, 1.30, "Subtractive - up to 30%+ of stock becomes chips"),
}


@dataclass
class Scorecard:
    material: str
    process: str
    carbon: float
    recyclability: float
    energy: float
    water: float
    process_score: float
    overall: float
    grade: str
    mass_kg: float | None = None
    carbon_kg: float | None = None
    energy_mj: float | None = None
    water_l: float | None = None

    def factors(self) -> dict[str, float]:
        return {
            "Carbon footprint": self.carbon,
            "Recyclability": self.recyclability,
            "Energy use": self.energy,
            "Water use": self.water,
            "Process efficiency": self.process_score,
        }

    def to_dict(self) -> dict:
        return asdict(self)


def weighted_total(carbon: float, recyclability: float, energy: float,
                   water: float, process: float = 7.0,
                   weights: dict[str, float] = WEIGHTS) -> float:
    """Weighted total on a 0-100 scale from five 0-10 factor scores."""
    scores = {"carbon": carbon, "recyclability": recyclability, "energy": energy,
              "water": water, "process": process}
    for k, v in scores.items():
        if not 0 <= v <= 10:
            raise ValueError(f"{k} score must be 0-10, got {v}")
    total_w = sum(weights.values())
    return round(sum(scores[k] * weights[k] for k in weights) / total_w * 10, 1)


def grade(overall: float) -> str:
    for threshold, letter in ((80, "A"), (65, "B"), (50, "C"), (35, "D")):
        if overall >= threshold:
            return letter
    return "E"


def material_score(m: Material, process: str | None = None) -> float:
    proc = PROCESSES.get(process, (7.0, 1.0, ""))[0] if process else 7.0
    return weighted_total(m.carbon_score, m.recyclability_score, m.energy_score,
                          m.water_score, proc)


def score_product(m: Material, process: str, mass_kg: float | None = None) -> Scorecard:
    if process not in PROCESSES:
        raise ValueError(f"Unknown process: {process}")
    proc_score, multiplier, _ = PROCESSES[process]
    overall = weighted_total(m.carbon_score, m.recyclability_score, m.energy_score,
                             m.water_score, proc_score)
    card = Scorecard(
        material=m.name, process=process,
        carbon=m.carbon_score, recyclability=m.recyclability_score,
        energy=m.energy_score, water=m.water_score, process_score=proc_score,
        overall=overall, grade=grade(overall),
    )
    if mass_kg and mass_kg > 0:
        card.mass_kg = mass_kg
        if m.carbon_kgco2e_per_kg is not None:
            card.carbon_kg = round(mass_kg * m.carbon_kgco2e_per_kg * multiplier, 2)
        if m.energy_mj_per_kg is not None:
            card.energy_mj = round(mass_kg * m.energy_mj_per_kg * multiplier, 1)
        if m.water_l_per_kg is not None:
            card.water_l = round(mass_kg * m.water_l_per_kg, 1)
    return card


GRADE_TEXT = {
    "A": "Excellent - a leading sustainable choice",
    "B": "Good - minor improvements possible",
    "C": "Average - clear room for improvement",
    "D": "Poor - consider redesign",
    "E": "Very poor - high environmental impact",
}
