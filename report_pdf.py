"""Детальний PDF-звіт KEGEN «РДН і перетини» за добу, місяць або рік (reportlab + matplotlib).

  render(prices, report) -> шлях до PDF у папці reports/
Структура: ключові показники → висновок → графік цін → спреди й арбітраж → перетини → деталізація.
"""
from __future__ import annotations

import calendar
import datetime as dt
import io
import os

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from reportlab.lib import colors  # noqa: E402
from reportlab.lib.enums import TA_LEFT  # noqa: E402
from reportlab.lib.pagesizes import A4  # noqa: E402
from reportlab.lib.styles import ParagraphStyle  # noqa: E402
from reportlab.lib.units import mm  # noqa: E402
from reportlab.pdfbase import pdfmetrics  # noqa: E402
from reportlab.pdfbase.ttfonts import TTFont  # noqa: E402
from reportlab.platypus import (Image, KeepTogether, PageBreak, Paragraph, SimpleDocTemplate,  # noqa: E402
                                Spacer, Table, TableStyle)

import report_data as rd  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(HERE, "reports")
LOGO = os.path.join(HERE, "docs", "logo-mark.png")
FONT_DIR = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")

NAVY, CYAN, TEAL, MINT = "#0B1528", "#00B8D9", "#00C4B4", "#5CD4A4"
UP, DOWN, MUTED, GRID = "#047857", "#BE123C", "#64748B", "#D9E2F0"
ZONE_COLORS = {"UA": "#0891B2", "SK": "#EA580C", "PL": "#059669", "HU": "#D97706", "RO": "#C026D3", "MD": "#4F46E5"}
PAGE_W, PAGE_H = A4
MARGIN = 14 * mm
CONTENT_W = PAGE_W - 2 * MARGIN


def _fonts() -> None:
    if "KG" in pdfmetrics.getRegisteredFontNames():
        return
    pdfmetrics.registerFont(TTFont("KG", os.path.join(FONT_DIR, "arial.ttf")))
    pdfmetrics.registerFont(TTFont("KG-Bold", os.path.join(FONT_DIR, "arialbd.ttf")))
    pdfmetrics.registerFontFamily("KG", normal="KG", bold="KG-Bold")


def _styles() -> dict:
    base = dict(fontName="KG", textColor=colors.HexColor(NAVY), alignment=TA_LEFT)
    return {
        "h1": ParagraphStyle("h1", fontSize=17, leading=21, fontName="KG-Bold", **{k: v for k, v in base.items() if k != "fontName"}),
        "h2": ParagraphStyle("h2", fontSize=12, leading=15, spaceBefore=10, spaceAfter=4, fontName="KG-Bold",
                             textColor=colors.HexColor("#133575")),
        "p": ParagraphStyle("p", fontSize=9.5, leading=13, **base),
        "small": ParagraphStyle("small", fontSize=7.5, leading=10, fontName="KG", textColor=colors.HexColor(MUTED)),
        "cell": ParagraphStyle("cell", fontSize=8, leading=10, **base),
    }


# ---------- графіки

def _chart(draw, height_mm: float = 62) -> Image:
    fig, ax = plt.subplots(figsize=(CONTENT_W / 72, height_mm / 25.4), dpi=170)
    plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 7})
    draw(ax)
    ax.grid(axis="y", color=GRID, linewidth=.6)
    ax.spines[["top", "right", "left"]].set_visible(False)
    ax.spines["bottom"].set_color(GRID)
    ax.tick_params(colors=MUTED, labelsize=6.5, length=0)
    ax.legend(loc="upper left", bbox_to_anchor=(0, 1.16), ncol=6, frameon=False, fontsize=6.5, handlelength=1.4)
    fig.tight_layout(pad=.4)
    buf = io.BytesIO()
    fig.savefig(buf, format="png")
    plt.close(fig)
    buf.seek(0)
    return Image(buf, width=CONTENT_W, height=height_mm * mm)


def _lines(ax, x, series: dict, ylabel: str, zero: bool = False) -> None:
    for name, (ys, color) in series.items():
        ax.plot(x, ys, label=name, color=color, linewidth=1.4, marker="o" if len(x) <= 31 else None, markersize=2)
    if zero:
        ax.axhline(0, color=MUTED, linewidth=.8)
    ax.set_ylabel(ylabel, color=MUTED, fontsize=6.5)


def _x_labels(kind: str, days: list[str]) -> list[str]:
    return [f"{d[8:]}.{d[5:7]}" for d in days] if kind != "day" else [str(h + 1) for h in range(24)]


# ---------- таблиці

def _table(rows: list[list], widths: list[float], highlight_first: bool = True, colored_cols=()) -> Table:
    t = Table(rows, colWidths=widths, repeatRows=1)
    style = [
        ("FONT", (0, 0), (-1, -1), "KG", 7.8),
        ("FONT", (0, 0), (-1, 0), "KG-Bold", 7.2),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor(NAVY)),
        ("ALIGN", (1, 0), (-1, -1), "RIGHT"),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F3F6FB")]),
        ("LINEBELOW", (0, 0), (-1, -1), .3, colors.HexColor(GRID)),
        ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
    ]
    if highlight_first:
        style.append(("FONT", (0, 1), (0, -1), "KG-Bold", 7.8))
    for r, row in enumerate(rows[1:], start=1):
        for c in colored_cols:
            v = row[c]
            if isinstance(v, str) and v.strip() and v.strip() != "—":
                neg = v.strip().startswith("−") or v.strip().startswith("▼")
                style.append(("TEXTCOLOR", (c, r), (c, r), colors.HexColor(DOWN if neg else UP)))
    t.setStyle(TableStyle(style))
    return t


def _when(x, kind: str) -> str:
    if not x:
        return "—"
    v, d, h = x
    return f"{rd.fmt(v)} ({h + 1} год)" if kind == "day" else f"{rd.fmt(v)} ({d[8:]}.{d[5:7]}, {h + 1} год)"


# ---------- розділи

def _kpi(rep: dict) -> list:
    kind, zones, prev = rep["period"].kind, rep["zones"], rep["prev"]
    vs = {"day": "до попер. доби", "month": "до мин. місяця", "year": "до мин. року", "range": "до попер. періоду"}[kind]
    head = ["Країна", "Base", "Peak", "Off-peak", "Мінімум", "Максимум", f"Δ {vs}"] + ([] if kind == "day" else ["Волат."])
    rows = [head]
    for z in rd.ZONES:
        s = zones[z]
        row = [rd.NAMES[z], rd.fmt(s["base"]), rd.fmt(s["peak"]), rd.fmt(s["off"]), _when(s["min"], kind),
               _when(s["max"], kind), rd.fmt(rd.pct(s["base"], prev[z]["base"]), 1, sign=True) + "%"]
        rows.append(row + ([] if kind == "day" else [rd.fmt(s["vol"])]))
    w = [24, 17, 17, 18, 38, 38, 26] + ([] if kind == "day" else [13])
    scale = CONTENT_W / (sum(w) * mm)
    return [_table(rows, [x * mm * scale for x in w], colored_cols=(6,))]


def _conclusion(rep: dict, st: dict) -> list:
    ua, fx = rep["zones"]["UA"]["base"], rep["fx"]
    neigh = [rep["zones"][z]["base"] for z in rd.NEIGHBOURS if rep["zones"][z]["base"] is not None]
    out = []
    if ua is not None:
        txt = f"Середня ціна РДН України: <b>{rd.fmt(ua)} €/МВт·год</b>"
        if fx:
            txt += f" ({rd.fmt(ua * fx, 0)} грн, курс EUR {rd.fmt(fx, 2)})"
        if neigh:
            txt += f"; середня по сусідах {rd.fmt(sum(neigh) / len(neigh))} € — Україна " + \
                   ("дешевша" if ua < sum(neigh) / len(neigh) else "дорожча") + "."
        out.append(Paragraph(txt, st["p"]))
    out.append(Paragraph(f"<b>Експорт UA → ЄС:</b> {rd.direction_summary(rep['arb'], 'exp')}.", st["p"]))
    out.append(Paragraph(f"<b>Імпорт → UA:</b> {rd.direction_summary(rep['arb'], 'imp')}.", st["p"]))
    return out


def _arb_table(rep: dict, direction: str) -> Table:
    kind = rep["period"].kind
    title = "Експорт UA→" if direction == "exp" else "Імпорт →UA з"
    head = [title, "Спред", "Год. з потужн.", "Вигідних год", "Сер. маржа", "Прибуток на 1 МВт, €", "Найкраща година"]
    rows = [head]
    for z in rd.NEIGHBOURS:
        m = rep["arb"][z][direction]
        best = "—" if not m["best"] else (f"{m['best'][2] + 1} год" if kind == "day" else
                                           f"{m['best'][1][8:]}.{m['best'][1][5:7]}, {m['best'][2] + 1} год")
        rows.append([rd.NAMES[z], rd.fmt(m["spread"], 1, sign=True), f"{m['cap_hours']} / {m['hours']}",
                     str(m["plus_hours"]), rd.fmt(m["avg_margin"], 2), rd.fmt(m["profit_1mw"], 0), best])
    w = [26, 18, 22, 20, 20, 30, 30]
    scale = CONTENT_W / (sum(w) * mm)
    return _table(rows, [x * mm * scale for x in w], colored_cols=(1,))


def _cross_table(rep: dict) -> Table:
    rows = [["Перетин", "Год. з потужністю", "Частка", "Сер. ціна, €", "Перетин", "Год. з потужністю", "Частка", "Сер. ціна, €"]]
    for z in rd.NEIGHBOURS:
        row = []
        for d in ("exp", "imp"):
            m = rep["arb"][z][d]
            share = f"{m['cap_hours'] / m['hours'] * 100:.0f}%" if m["hours"] else "—"
            row += [m["key"].replace("-", "→"), f"{m['cap_hours']} / {m['hours']}", share, rd.fmt(m["cross_avg"], 2)]
        rows.append(row)
    w = CONTENT_W / 8
    t = _table(rows, [w] * 8)
    t.setStyle(TableStyle([("ALIGN", (4, 0), (4, -1), "LEFT"), ("LEFTPADDING", (4, 0), (4, -1), 14),
                           ("FONT", (4, 1), (4, -1), "KG-Bold", 7.8), ("LINEBEFORE", (4, 0), (4, -1), .6, colors.HexColor(GRID))]))
    return t


def _detail(p: rd.Prices, rep: dict) -> tuple[str, Table]:
    per = rep["period"]
    if per.kind == "day":
        d = per.start.isoformat()
        cols = rd.ZONES + [f"{z}−UA" for z in rd.NEIGHBOURS]
        rows = [["Год"] + cols]
        ua = p.hours("UA", d)
        for h in range(24):
            prices = [p.hours(z, d)[h] for z in rd.ZONES]
            spreads = [None if x is None or ua[h] is None else x - ua[h] for x in prices[1:]]
            rows.append([str(h + 1)] + [rd.fmt(v, 2) for v in prices] + [rd.fmt(v, 1, sign=True) for v in spreads])
        w = CONTENT_W / (len(cols) + .6)
        return "Погодинні ціни та спред до України, €/МВт·год (години CET)", \
            _table(rows, [w * .6] + [w] * len(cols), colored_cols=range(7, 12))
    if per.kind == "month" or (per.kind == "range" and len(per.days) <= 62):
        rows = [["Доба"] + rd.ZONES + ["Курс"]]
        for d in rep["days"]:
            rows.append([f"{d[8:]}.{d[5:7]}"] + [rd.fmt(rd.avg(p.hours(z, d))) for z in rd.ZONES]
                        + [rd.fmt(p.fx(d), 2)])
        w = CONTENT_W / 8
        return "Base-ціни за кожну добу, €/МВт·год", _table(rows, [w] * 8)
    rows = [["Місяць"] + [f"{z} base / peak" for z in rd.ZONES]]
    y, m = per.start.year, per.start.month
    while dt.date(y, m, 1) <= per.end:
        start = max(dt.date(y, m, 1), per.start)
        end = min(dt.date(y, m, calendar.monthrange(y, m)[1]), per.end)
        days = rd.Period("month", start, end).days
        cells = []
        for z in rd.ZONES:
            s = rd.zone_stats(p, z, days)
            cells.append(f"{rd.fmt(s['base'])} / {rd.fmt(s['peak'])}")
        label = rd.MONTHS[m - 1] if per.kind == "year" else f"{rd.MONTHS[m - 1][:3]} {y}"
        rows.append([label] + cells)
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    w = CONTENT_W / 6.7
    return "Середні ціни по місяцях (base / peak), €/МВт·год", _table(rows, [w * .7] + [w] * 6)


def _charts(p: rd.Prices, rep: dict) -> list:
    per = rep["period"]
    if per.kind == "day":
        d = per.start.isoformat()
        x = _x_labels("day", [])
        prices = {z: ([v for v in p.hours(z, d)], ZONE_COLORS[z]) for z in rd.ZONES}
        ua = p.hours("UA", d)
        spreads = {f"{z}−UA": ([None if v is None or u is None else v - u for v, u in zip(p.hours(z, d), ua)], ZONE_COLORS[z])
                   for z in rd.NEIGHBOURS}
        return [("Погодинні ціни РДН, €/МВт·год (CET)", _chart(lambda ax: _lines(ax, x, prices, "€/МВт·год"))),
                ("Спред сусід − Україна по годинах", _chart(lambda ax: _lines(ax, x, spreads, "€/МВт·год", zero=True), 52))]
    days = rep["days"]
    x = _x_labels(per.kind, days)
    daily = {z: ([rd.avg(p.hours(z, d)) for d in days], ZONE_COLORS[z]) for z in rd.ZONES}
    ua_daily = daily["UA"][0]
    spreads = {f"{z}−UA": ([None if a is None or b is None else a - b for a, b in zip(daily[z][0], ua_daily)], ZONE_COLORS[z])
               for z in rd.NEIGHBOURS}
    profile = {z: ([rd.avg(p.hours(z, d)[h] for d in days) for h in range(24)], ZONE_COLORS[z]) for z in rd.ZONES}

    def thin(ax):  # для року — підписи рідше
        if len(x) > 40:
            ax.set_xticks(range(0, len(x), max(1, len(x) // 12)))
    hx = [str(h + 1) for h in range(24)]
    return [("Base-ціна за добу, €/МВт·год", _chart(lambda ax: (_lines(ax, x, daily, "€/МВт·год"), thin(ax)))),
            ("Спред сусід − Україна (середнє за добу)", _chart(lambda ax: (_lines(ax, x, spreads, "€/МВт·год", zero=True), thin(ax)), 52)),
            ("Середній профіль доби (години CET)", _chart(lambda ax: _lines(ax, hx, profile, "€/МВт·год"), 52))]


# ---------- складання документа

def _page(rep: dict):
    per = rep["period"]
    kind_name = {"day": "Добовий звіт", "month": "Місячний звіт", "year": "Річний звіт", "range": "Звіт за період"}[per.kind]

    def draw(canvas, doc):
        canvas.saveState()
        canvas.setFillColor(colors.HexColor(NAVY))
        canvas.rect(0, PAGE_H - 22 * mm, PAGE_W, 22 * mm, stroke=0, fill=1)
        canvas.setFillColor(colors.HexColor(TEAL))
        canvas.rect(0, PAGE_H - 22.8 * mm, PAGE_W, .8 * mm, stroke=0, fill=1)
        if os.path.exists(LOGO):
            canvas.drawImage(LOGO, MARGIN, PAGE_H - 19 * mm, width=15 * mm, height=16 * mm, mask="auto", preserveAspectRatio=True)
        canvas.setFillColor(colors.white)
        canvas.setFont("KG-Bold", 15)
        canvas.drawString(MARGIN + 18 * mm, PAGE_H - 11 * mm, "KEGEN")
        canvas.setFont("KG", 8.5)
        canvas.setFillColor(colors.HexColor(CYAN))
        canvas.drawString(MARGIN + 18 * mm, PAGE_H - 16 * mm, "IMPORT/EXPORT HUB · РДН і перетини")
        canvas.setFillColor(colors.white)
        canvas.setFont("KG-Bold", 11)
        canvas.drawRightString(PAGE_W - MARGIN, PAGE_H - 11 * mm, f"{kind_name}: {per.title}")
        canvas.setFont("KG", 7.5)
        canvas.drawRightString(PAGE_W - MARGIN, PAGE_H - 16 * mm, f"Сформовано {dt.datetime.now():%d.%m.%Y %H:%M}")
        canvas.setFillColor(colors.HexColor(MUTED))
        canvas.setFont("KG", 7)
        canvas.drawString(MARGIN, 8 * mm, "Джерела: ОРЕЕ, OKTE, ENTSO-E / energy-charts, OPCOM, JAO, eap-office. Ціни в EUR/МВт·год, години CET.")
        canvas.drawRightString(PAGE_W - MARGIN, 8 * mm, f"Сторінка {doc.page}")
        canvas.restoreState()
    return draw


def render(p: rd.Prices, rep: dict, out_dir: str = OUT_DIR) -> str:
    _fonts()
    st = _styles()
    per = rep["period"]
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, f"KEGEN_RDN_{per.slug}.pdf")
    doc = SimpleDocTemplate(path, pagesize=A4, leftMargin=MARGIN, rightMargin=MARGIN,
                            topMargin=28 * mm, bottomMargin=14 * mm, title=f"KEGEN РДН і перетини — {per.title}",
                            author="KEGEN Import/Export Hub")
    days_note = "" if per.kind == "day" else f" · діб з даними: {len(rep['days'])}"
    story = [Paragraph(f"РДН і перетини: {per.title}", st["h1"]),
             Paragraph(f"Ціни в EUR/МВт·год · peak — години 9–20 CET{days_note}", st["small"]), Spacer(1, 4 * mm),
             Paragraph("Ключові показники", st["h2"]), *_kpi(rep), Spacer(1, 3 * mm),
             Paragraph("Висновок", st["h2"]), *_conclusion(rep, st)]
    for title, img in _charts(p, rep):
        story.append(KeepTogether([Paragraph(title, st["h2"]), img]))
    story += [KeepTogether([Paragraph("Арбітраж: маржа після оплати перетину", st["h2"]),
              Paragraph("Маржа = ціна продажу − ціна купівлі − ціна перетину; рахується лише в години з потужністю на перетині. "
                        "«Прибуток на 1 МВт» — сума додатних маржей за всі вигідні години.", st["small"]),
              Spacer(1, 2 * mm), _arb_table(rep, "exp")]), Spacer(1, 3 * mm), _arb_table(rep, "imp"),
              KeepTogether([Paragraph("Перетини: потужність і ціни аукціонів", st["h2"]), _cross_table(rep)])]
    title, table = _detail(p, rep)
    story += [PageBreak(), Paragraph(title, st["h2"]), table]
    doc.build(story, onFirstPage=_page(rep), onLaterPages=_page(rep))
    return path
