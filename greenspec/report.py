"""Generate the downloadable GreenSpec PDF report (ReportLab)."""
from __future__ import annotations

import io
from datetime import date
from xml.sax.saxutils import escape

from reportlab.graphics.charts.barcharts import HorizontalBarChart
from reportlab.graphics.shapes import Drawing, String
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table,
                                TableStyle)

from .ai_advisor import Advice
from .regulations import DISCLAIMER
from .scoring import GRADE_TEXT, WEIGHTS, Scorecard

GREEN = colors.HexColor("#1F6E43")
LIGHT = colors.HexColor("#E8F3EC")
GRADE_COLORS = {"A": "#1F8A4C", "B": "#6BAA3A", "C": "#D9A21B", "D": "#E0702A", "E": "#C0392B"}


def _styles():
    ss = getSampleStyleSheet()
    ss.add(ParagraphStyle("H1G", parent=ss["Title"], textColor=GREEN, fontSize=22, spaceAfter=2))
    ss.add(ParagraphStyle("Sub", parent=ss["Normal"], textColor=colors.grey, alignment=TA_CENTER))
    ss.add(ParagraphStyle("H2G", parent=ss["Heading2"], textColor=GREEN, spaceBefore=10))
    ss.add(ParagraphStyle("Small", parent=ss["Normal"], fontSize=8, textColor=colors.grey))
    ss.add(ParagraphStyle("Cell", parent=ss["Normal"], fontSize=9, leading=11))
    return ss


def _p(text, style):
    return Paragraph(escape(str(text)), style)


def _factor_chart(card: Scorecard) -> Drawing:
    factors = card.factors()
    d = Drawing(170 * mm, 60 * mm)
    ch = HorizontalBarChart()
    ch.x, ch.y, ch.width, ch.height = 38 * mm, 12 * mm, 120 * mm, 45 * mm
    ch.data = [list(factors.values())[::-1]]
    ch.categoryAxis.categoryNames = list(factors.keys())[::-1]
    ch.categoryAxis.labels.fontName = "Helvetica"
    ch.categoryAxis.labels.fontSize = 8
    ch.valueAxis.valueMin, ch.valueAxis.valueMax, ch.valueAxis.valueStep = 0, 10, 2
    ch.valueAxis.labels.fontName = "Helvetica"
    ch.valueAxis.labels.fontSize = 8
    ch.bars[0].fillColor = GREEN
    ch.bars[0].strokeColor = None
    ch.barLabelFormat = "%.1f"
    ch.barLabels.fontName = "Helvetica"
    ch.barLabels.fontSize = 7
    ch.barLabels.nudge = 7
    d.add(ch)
    d.add(String(98 * mm, 1 * mm, "Score (0-10, higher = greener)", fontName="Helvetica",
                 fontSize=7, fillColor=colors.grey, textAnchor="middle"))
    return d


def build_pdf(product: str, description: str, market: str, card: Scorecard,
              advice: Advice, regulations: list[dict], db_source: str = "") -> bytes:
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm,
                            topMargin=15 * mm, bottomMargin=15 * mm,
                            title=f"GreenSpec Report - {product}", author="GreenSpec AI")
    ss = _styles()
    story = [
        _p("GreenSpec Report", ss["H1G"]),
        _p(f"AI-Assisted Sustainable Product Design Advisor  |  {date.today():%d %B %Y}", ss["Sub"]),
        Spacer(1, 6 * mm),
    ]

    # --- product + headline score ---
    gc = colors.HexColor(GRADE_COLORS[card.grade])
    info = [
        ["Product", _p(product, ss["Cell"])],
        ["Description", _p(description or "-", ss["Cell"])],
        ["Material", _p(card.material, ss["Cell"])],
        ["Process", _p(card.process, ss["Cell"])],
        ["Market", _p(market, ss["Cell"])],
    ]
    if card.mass_kg:
        info.append(["Mass", _p(f"{card.mass_kg:g} kg", ss["Cell"])])
    info_t = Table(info, colWidths=[25 * mm, 85 * mm])
    info_t.setStyle(TableStyle([
        ("FONTNAME", (0, 0), (0, -1), "Helvetica-Bold"), ("FONTSIZE", (0, 0), (-1, -1), 9),
        ("VALIGN", (0, 0), (-1, -1), "TOP"), ("TEXTCOLOR", (0, 0), (0, -1), GREEN),
    ]))
    big = ParagraphStyle("Big", fontName="Helvetica-Bold", fontSize=34, leading=38,
                         alignment=TA_CENTER, textColor=gc)
    mid = ParagraphStyle("Mid", fontName="Helvetica-Bold", fontSize=12, leading=15,
                         alignment=TA_CENTER, textColor=gc)
    small_c = ParagraphStyle("SmallC", parent=ss["Small"], alignment=TA_CENTER)
    score_t = Table([[Paragraph(f"{card.overall:.0f}", big)],
                     [Paragraph("out of 100", small_c)],
                     [Paragraph(f"Grade {card.grade}", mid)],
                     [Paragraph(GRADE_TEXT[card.grade], small_c)]], colWidths=[50 * mm])
    score_t.setStyle(TableStyle([
        ("BOX", (0, 0), (-1, -1), 1, gc), ("BACKGROUND", (0, 0), (-1, -1), LIGHT),
        ("TOPPADDING", (0, 0), (0, 0), 8),
    ]))
    story += [Table([[info_t, score_t]], colWidths=[115 * mm, 55 * mm],
                    style=[("VALIGN", (0, 0), (-1, -1), "TOP")]), Spacer(1, 4 * mm)]

    # --- scorecard ---
    story.append(_p("1. Sustainability scorecard", ss["H2G"]))
    rows = [["Factor", "Score (0-10)", "Weight", "Estimated footprint"]]
    fp = {
        "Carbon footprint": f"{card.carbon_kg:g} kg CO2e" if card.carbon_kg is not None else "-",
        "Energy use": f"{card.energy_mj:g} MJ" if card.energy_mj is not None else "-",
        "Water use": f"{card.water_l:g} L" if card.water_l is not None else "-",
    }
    wkeys = {"Carbon footprint": "carbon", "Recyclability": "recyclability", "Energy use": "energy",
             "Water use": "water", "Process efficiency": "process"}
    for name, val in card.factors().items():
        rows.append([name, f"{val:.1f}", f"{WEIGHTS[wkeys[name]]:.0%}", fp.get(name, "-")])
    t = Table(rows, colWidths=[50 * mm, 30 * mm, 25 * mm, 60 * mm])
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), GREEN), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"), ("FONTSIZE", (0, 0), (-1, -1), 9),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, LIGHT]),
        ("GRID", (0, 0), (-1, -1), 0.25, colors.lightgrey),
    ]))
    story += [t, Spacer(1, 3 * mm), _factor_chart(card)]
    if card.mass_kg is None:
        story.append(_p("Tip: enter the product mass in the app to get absolute footprint estimates.",
                        ss["Small"]))

    # --- AI suggestions ---
    story.append(_p("2. Greener alternatives", ss["H2G"]))
    story.append(_p(f"Source: {advice.source}", ss["Small"]))
    story.append(_p(advice.summary, ss["Normal"]))
    story.append(Spacer(1, 2 * mm))
    for i, a in enumerate(advice.alternatives, 1):
        check = (f"In database as '{a.db_match}': score {a.db_score:.0f}/100 ({a.score_delta:+.1f})"
                 if a.db_match else "Not in GreenSpec database - verify with materials engineer")
        block = Table([
            [_p(f"Option {i}: {a.material}   [feasibility: {a.feasibility}]", ss["Heading4"])],
            [_p(f"Why: {a.why}", ss["Cell"])],
            [_p(f"Estimated impact: {a.estimated_impact}", ss["Cell"])],
            [_p(f"Trade-offs: {a.trade_offs}", ss["Cell"])],
            [_p(f"Database check: {check}", ss["Small"])],
        ], colWidths=[170 * mm])
        block.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 0.5, GREEN),
                                   ("BACKGROUND", (0, 0), (-1, 0), LIGHT)]))
        story += [KeepTogether(block), Spacer(1, 2 * mm)]
    if advice.process_tips:
        story.append(_p("Process and design tips", ss["Heading4"]))
        for tip in advice.process_tips:
            story.append(_p(f"• {tip}", ss["Cell"]))

    # --- regulations ---
    story.append(_p(f"3. Regulatory check - {market}", ss["H2G"]))
    reg_rows = [["Market", "Regulation", "What it means", "Why shown"]]
    for r in regulations:
        reg_rows.append([_p(r["market"], ss["Cell"]), _p(r["title"], ss["Cell"]),
                         _p(r["detail"], ss["Cell"]), _p(r["scope"], ss["Cell"])])
    rt = Table(reg_rows, colWidths=[22 * mm, 45 * mm, 78 * mm, 25 * mm], repeatRows=1)
    rt.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), GREEN), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"), ("FONTSIZE", (0, 0), (-1, 0), 9),
        ("VALIGN", (0, 0), (-1, -1), "TOP"), ("GRID", (0, 0), (-1, -1), 0.25, colors.lightgrey),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, LIGHT]),
    ]))
    story += [rt, Spacer(1, 2 * mm), _p(DISCLAIMER, ss["Small"])]

    # --- methodology ---
    story.append(_p("4. Methodology", ss["H2G"]))
    story.append(_p(
        "Material factor scores (0-10) are derived on a log scale from indicative cradle-to-gate "
        "data (embodied carbon, embodied energy, water) in the GreenSpec materials database; "
        "recyclability is an expert judgement score. The overall score is a weighted mean: "
        + ", ".join(f"{k} {v:.0%}" for k, v in WEIGHTS.items())
        + ". Grades: A >= 80, B >= 65, C >= 50, D >= 35, E < 35. Footprints = mass x per-kg factor "
        "x process overhead. Results are screening-level estimates, not a certified LCA "
        "(ISO 14040/14044).", ss["Cell"]))
    if db_source:
        story.append(_p(f"Materials data source: {db_source}", ss["Small"]))

    def _footer(canvas, doc_):
        canvas.saveState()
        canvas.setFont("Helvetica", 7)
        canvas.setFillColor(colors.grey)
        canvas.drawString(18 * mm, 8 * mm, "Generated by GreenSpec AI - screening-level estimate")
        canvas.drawRightString(A4[0] - 18 * mm, 8 * mm, f"Page {doc_.page}")
        canvas.restoreState()

    doc.build(story, onFirstPage=_footer, onLaterPages=_footer)
    return buf.getvalue()
