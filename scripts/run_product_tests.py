"""Phase 4 test plan: run 10 real products through GreenSpec and record results.

Each case checks that:
  1. the typed material text resolves to the expected database material,
  2. the overall score falls in the expected grade range,
  3. the expected regulation is triggered for the market,
  4. at least one suggested alternative is greener than the current material,
  5. a valid PDF report is produced.

Usage:
    python scripts/run_product_tests.py          # offline rule engine (free, deterministic)
    python scripts/run_product_tests.py --ai     # also query Claude (needs ANTHROPIC_API_KEY)

Writes docs/test_results.md, docs/test_results.csv and docs/sample_reports/*.pdf
"""
from __future__ import annotations

import argparse
import csv
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from greenspec.ai_advisor import (AdvisorError, annotate_with_db, get_suggestions,  # noqa: E402
                                  make_client, offline_suggestions)
from greenspec.materials import MaterialsDB  # noqa: E402
from greenspec.regulations import rules_for  # noqa: E402
from greenspec.report import build_pdf  # noqa: E402
from greenspec.scoring import score_product  # noqa: E402

# product, typed material, expected DB match, process, market, mass kg, expected grades, regulation keyword
CASES = [
    ("Steel chair", "steel", "Virgin steel", "Welding / fabrication", "UAE", 6.0, "CD", "Net Zero"),
    ("Plastic water bottle", "plastic bottle", "PET plastic", "Blow moulding", "European Union", 0.025, "CD", "Single-Use Plastics"),
    ("Glass window", "window glass", "Glass", "Glass forming / float process", "UAE", 25.0, "BC", "Green building"),
    ("Copper wire", "copper wire", "Copper", "Wire drawing", "European Union", 1.0, "CD", "RoHS"),
    ("Concrete block", "concrete block", "Concrete", "Precast / moulded concrete", "Saudi Arabia", 18.0, "BC", "Building Code"),
    ("Laptop casing", "aluminum", "Primary aluminium", "CNC machining", "United States", 0.4, "CD", "EPA"),
    ("Cotton T-shirt", "cotton", "Conventional cotton", "Weaving / knitting / dyeing", "European Union", 0.2, "DE", "Textiles"),
    ("Shipping box", "corrugated board", "Cardboard", "Die-cutting / folding (paper & board)", "United Kingdom", 0.5, "BC", "Packaging Extended"),
    ("Dining table", "pine wood", "Timber (FSC softwood)", "Woodworking / joinery", "European Union", 30.0, "AB", "Deforestation"),
    ("Bicycle frame", "carbon fiber", "Carbon-fibre composite", "Composite lay-up / curing", "International", 1.2, "E", "ISO 14067"),
]


def run(use_ai: bool) -> list[dict]:
    db = MaterialsDB.from_csv()
    client = make_client(None) if use_ai else None
    out_dir = ROOT / "docs" / "sample_reports"
    out_dir.mkdir(parents=True, exist_ok=True)
    results = []
    for product, typed, expected, process, market, mass, grades, reg_kw in CASES:
        t0 = time.perf_counter()
        notes, checks = [], {}
        mat = db.resolve(typed)
        checks["material_match"] = bool(mat and mat.name == expected)
        if not mat:
            results.append(dict(product=product, typed=typed, matched="-", process=process, market=market,
                                score="-", grade="-", carbon_kg="-", best_alternative="-", ai_source="-",
                                passed=False, checks="material not found", notes="", seconds=0))
            continue
        card = score_product(mat, process, mass)
        checks["grade_in_range"] = card.grade in grades
        regs = rules_for(market, mat)
        checks["regulation_triggered"] = any(reg_kw.lower() in r["title"].lower() for r in regs)
        advice = None
        if client:
            try:
                advice = get_suggestions(client, product, "", mat, process, market, card, db)
            except AdvisorError as e:
                notes.append(f"Claude unavailable: {e}")
        advice = annotate_with_db(advice or offline_suggestions(db, mat, process), db, mat, process)
        deltas = [a.score_delta for a in advice.alternatives if a.score_delta is not None]
        checks["greener_alternative"] = bool(deltas) and max(deltas) > 0
        pdf = build_pdf(product, "", market, card, advice, regs, "Bundled CSV")
        checks["pdf_generated"] = pdf.startswith(b"%PDF")
        (out_dir / f"{product.lower().replace(' ', '-')}.pdf").write_bytes(pdf)
        failed = [k for k, v in checks.items() if not v]
        best = max(advice.alternatives, key=lambda a: a.score_delta or -99, default=None)
        results.append(dict(
            product=product, typed=typed, matched=mat.name, process=process, market=market,
            score=card.overall, grade=card.grade, carbon_kg=card.carbon_kg,
            best_alternative=(f"{best.material} ({best.score_delta:+.1f})" if best and best.score_delta is not None
                              else (best.material if best else "-")),
            ai_source=advice.source, passed=not failed,
            checks="all 5 passed" if not failed else "FAILED: " + ", ".join(failed),
            notes="; ".join(notes), seconds=round(time.perf_counter() - t0, 2),
        ))
    return results


def write(results: list[dict]) -> None:
    docs = ROOT / "docs"
    with (docs / "test_results.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(results[0]))
        w.writeheader()
        w.writerows(results)
    passed = sum(r["passed"] for r in results)
    lines = [
        "# GreenSpec AI - Test Results (10 products)", "",
        f"**{passed}/{len(results)} products passed all checks.**", "",
        "Checks per product: material text resolves correctly - grade in expected range - "
        "expected regulation triggered - a greener alternative is suggested - PDF report generated.", "",
        "| # | Product | Typed material | Matched | Process | Market | Score | Grade | kg CO2e | Best alternative | AI source | Result |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for i, r in enumerate(results, 1):
        lines.append(f"| {i} | {r['product']} | {r['typed']} | {r['matched']} | {r['process']} | {r['market']} | "
                     f"{r['score']} | {r['grade']} | {r['carbon_kg']} | {r['best_alternative']} | "
                     f"{r['ai_source']} | {'PASS' if r['passed'] else r['checks']} |")
    notes = [r for r in results if r["notes"]]
    if notes:
        lines += ["", "## Notes"] + [f"- {r['product']}: {r['notes']}" for r in notes]
    (docs / "test_results.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--ai", action="store_true", help="query Claude for suggestions")
    args = ap.parse_args()
    res = run(args.ai)
    write(res)
    for r in res:
        print(f"{'PASS' if r['passed'] else 'FAIL'}  {r['product']:<22} {r['matched']:<24} "
              f"{r['score']:>5} {r['grade']}  {r['checks']}")
    print(f"\n{sum(r['passed'] for r in res)}/{len(res)} passed - see docs/test_results.md")
    sys.exit(0 if all(r["passed"] for r in res) else 1)
