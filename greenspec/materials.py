"""Materials database: loading, validation and fuzzy lookup.

The database can come from two places:
1. A Google Sheet published as CSV (File > Share > Publish to web > CSV).
   Set its URL in the MATERIALS_SHEET_CSV_URL secret / environment variable.
2. The bundled data/materials.csv (always available, used as fallback).
"""
from __future__ import annotations

import difflib
import re
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

DATA_PATH = Path(__file__).resolve().parents[1] / "data" / "materials.csv"

REQUIRED_COLUMNS = [
    "material", "category", "carbon_score", "recyclability_score",
    "energy_score", "water_score",
]
SCORE_COLUMNS = ["carbon_score", "recyclability_score", "energy_score", "water_score"]
NUMERIC_COLUMNS = SCORE_COLUMNS + [
    "carbon_kgco2e_per_kg", "energy_mj_per_kg", "water_l_per_kg",
]


# Which material families can realistically substitute for each other.
# Validated with the Mech/Civil stream: e.g. a metal part can become a composite
# or timber, but never concrete.
COMPATIBLE_FAMILIES: dict[str, set[str]] = {
    "Metal": {"Metal", "Composite", "Bio-based", "Plastic"},
    "Composite": {"Composite", "Metal", "Bio-based"},
    "Plastic": {"Plastic", "Bio-based", "Metal", "Glass/Ceramic"},
    "Glass/Ceramic": {"Glass/Ceramic", "Plastic", "Metal"},
    "Mineral": {"Mineral", "Bio-based"},
    "Bio-based": {"Bio-based", "Metal", "Plastic"},
    "Textile": {"Textile"},
}


class MaterialsDBError(ValueError):
    """Raised when a materials table is missing columns or has invalid scores."""


@dataclass(frozen=True)
class Material:
    name: str
    category: str
    carbon_score: float
    recyclability_score: float
    energy_score: float
    water_score: float
    carbon_kgco2e_per_kg: float | None = None
    energy_mj_per_kg: float | None = None
    water_l_per_kg: float | None = None
    applications: tuple[str, ...] = field(default_factory=tuple)
    aliases: tuple[str, ...] = field(default_factory=tuple)
    notes: str = ""


def _split(value) -> tuple[str, ...]:
    if not isinstance(value, str) or not value.strip():
        return ()
    return tuple(p.strip().lower() for p in value.split(";") if p.strip())


def _opt_float(value) -> float | None:
    return None if pd.isna(value) else float(value)


def validate(df: pd.DataFrame) -> pd.DataFrame:
    """Normalise column names, coerce numbers and check score ranges."""
    df = df.copy()
    df.columns = [str(c).strip().lower().replace(" ", "_") for c in df.columns]
    missing = [c for c in REQUIRED_COLUMNS if c not in df.columns]
    if missing:
        raise MaterialsDBError(f"Materials table is missing columns: {', '.join(missing)}")
    for col in NUMERIC_COLUMNS:
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")
    df = df.dropna(subset=["material"])
    df["material"] = df["material"].astype(str).str.strip()
    df = df[df["material"] != ""]
    if df[SCORE_COLUMNS].isna().any().any():
        bad = df[df[SCORE_COLUMNS].isna().any(axis=1)]["material"].tolist()
        raise MaterialsDBError(f"Non-numeric or empty scores for: {', '.join(bad)}")
    out_of_range = df[((df[SCORE_COLUMNS] < 0) | (df[SCORE_COLUMNS] > 10)).any(axis=1)]
    if not out_of_range.empty:
        raise MaterialsDBError(
            "Scores must be between 0 and 10. Check: " + ", ".join(out_of_range["material"])
        )
    if df["material"].str.lower().duplicated().any():
        dupes = df[df["material"].str.lower().duplicated()]["material"].tolist()
        raise MaterialsDBError(f"Duplicate material names: {', '.join(dupes)}")
    for col in ("applications", "aliases", "notes"):
        if col not in df.columns:
            df[col] = ""
    return df.reset_index(drop=True)


def load_dataframe(sheet_csv_url: str | None = None) -> tuple[pd.DataFrame, str]:
    """Return (validated dataframe, source label). Falls back to bundled CSV."""
    if sheet_csv_url:
        try:
            return validate(pd.read_csv(sheet_csv_url)), "Google Sheet"
        except Exception as exc:  # network error, bad sheet, validation error
            df = validate(pd.read_csv(DATA_PATH))
            return df, f"Bundled CSV (Google Sheet failed: {type(exc).__name__}: {exc})"
    return validate(pd.read_csv(DATA_PATH)), "Bundled CSV"


class MaterialsDB:
    """In-memory materials database with fuzzy name resolution."""

    def __init__(self, df: pd.DataFrame):
        self.df = validate(df)
        self.materials: dict[str, Material] = {}
        for row in self.df.itertuples(index=False):
            m = Material(
                name=row.material,
                category=str(row.category),
                carbon_score=float(row.carbon_score),
                recyclability_score=float(row.recyclability_score),
                energy_score=float(row.energy_score),
                water_score=float(row.water_score),
                carbon_kgco2e_per_kg=_opt_float(getattr(row, "carbon_kgco2e_per_kg", None)),
                energy_mj_per_kg=_opt_float(getattr(row, "energy_mj_per_kg", None)),
                water_l_per_kg=_opt_float(getattr(row, "water_l_per_kg", None)),
                applications=_split(row.applications),
                aliases=_split(row.aliases),
                notes="" if pd.isna(row.notes) else str(row.notes),
            )
            self.materials[m.name.lower()] = m
        # lookup table: every name and alias -> canonical key
        self._index: dict[str, str] = {}
        for key, m in self.materials.items():
            self._index[_norm(key)] = key
            for alias in m.aliases:
                self._index.setdefault(_norm(alias), key)

    @classmethod
    def from_csv(cls, path: Path | str = DATA_PATH) -> "MaterialsDB":
        return cls(pd.read_csv(path))

    @property
    def names(self) -> list[str]:
        return [m.name for m in self.materials.values()]

    def get(self, name: str) -> Material:
        return self.materials[name.lower()]

    def resolve(self, text: str, cutoff: float = 0.72) -> Material | None:
        """Best-effort match of free text ("recycled aluminum can") to a material.

        Order: exact name/alias -> longest name/alias contained in the text ->
        fuzzy match on the whole string.
        """
        if not text or not text.strip():
            return None
        q = _norm(text)
        if q in self._index:
            return self.materials[self._index[q]]
        # Longest phrase contained in the query wins, so "recycled steel" beats "steel".
        contained = [k for k in self._index if re.search(rf"\b{re.escape(k)}\b", q)]
        if contained:
            best = max(contained, key=len)
            return self.materials[self._index[best]]
        close = difflib.get_close_matches(q, list(self._index), n=1, cutoff=cutoff)
        return self.materials[self._index[close[0]]] if close else None

    def alternatives(self, material: Material, n: int = 3) -> list[Material]:
        """Greener materials that can plausibly do the same job as `material`.

        Candidates must score higher and share at least one application. They are
        ranked by: same material family -> recycled/greener version of the same
        material -> number of shared applications -> score. (A plain score ranking
        suggested concrete for a steel chair during Phase-4 testing.)
        """
        from .scoring import material_score  # local import avoids a cycle

        base = material_score(material)
        apps = set(material.applications)
        stem = {t for t in re.findall(r"[a-z]{3,}", material.name.lower())
                if t not in {"virgin", "primary", "conventional", "plastic"}}

        def rank(m: Material):
            same_family = m.category == material.category
            same_material = bool(stem & set(re.findall(r"[a-z]{3,}", m.name.lower())))
            return (same_family, same_material, len(apps & set(m.applications)), material_score(m))

        primary = material.applications[0] if material.applications else None
        allowed = COMPATIBLE_FAMILIES.get(material.category, {material.category})
        candidates = [
            m for m in self.materials.values()
            if m.name != material.name
            and m.category in allowed
            and (primary is None or primary in m.applications)
            and material_score(m) > base
        ]
        candidates.sort(key=rank, reverse=True)
        return candidates[:n]


def _norm(text: str) -> str:
    text = text.lower().replace("aluminum", "aluminium").replace("fiber", "fibre")
    return re.sub(r"[^a-z0-9()\- ]+", " ", text).strip()
