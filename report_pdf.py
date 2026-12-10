"""Детальний PDF-звіт KEGEN «РДН і перетини» за добу, місяць або рік (reportlab + matplotlib).

  render(prices, report) -> шлях до PDF у папці reports/
Структура: ключові показники → висновок → вигідні години → теплова карта маржі → графіки цін →
арбітраж → перетини → деталізація (для доби — ще погодинний спред Експорт / Імпорт).
Спред і маржа — лише в години з фізичним перетином (#DIV/0! у таблиці перетинів = перетину не було).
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


DIRS = [("exp", z, f"UA→{z}") for z in rd.NEIGHBOURS] + [("imp", z, f"{z}→UA") for z in rd.NEIGHBOURS]
NO_CROSS_NOTE = ("«—» / сірий — фізичного перетину не було (#DIV/0! у таблиці), спред не рахується; "
                 "0 у таблиці перетинів — перетин був, ціна аукціону 0.")


def _pair(direction: str, z: str) -> tuple[str, str]:
    return ("UA", z) if direction == "exp" else (z, "UA")


def _heat_matrix(p: rd.Prices, rep: dict) -> list[list]:
    """10 напрямків × 24 години: маржа після оплати перетину (за період — середня по днях з перетином)."""
    days = rep["period"].days
    out = []
    for direction, z, _ in DIRS:
        buy, sell = _pair(direction, z)
        row = []
        for h in range(24):
            vals = [rd.hour_margin(p, buy, sell, d, h)[1] for d in days]
            row.append(rd.avg(vals))
        out.append(row)
    return out


def _heatmap(p: rd.Prices, rep: dict) -> Image:
    import numpy as np
    from matplotlib.colors import TwoSlopeNorm
    data = np.array([[np.nan if v is None else v for v in row] for row in _heat_matrix(p, rep)], dtype=float)
    finite = np.abs(data[~np.isnan(data)])
    lim = float(np.percentile(finite, 95)) if finite.size else 1.0
    lim = max(lim, 1.0)
    height_mm = 70
    fig, ax = plt.subplots(figsize=(CONTENT_W / 72, height_mm / 25.4), dpi=170)
    cmap = plt.get_cmap("RdYlGn").copy()
    cmap.set_bad("#E5E7EB")
    ax.imshow(np.ma.masked_invalid(data), cmap=cmap, norm=TwoSlopeNorm(vmin=-lim, vcenter=0, vmax=lim), aspect="auto")
    for r in range(data.shape[0]):
        for c in range(24):
            v = data[r, c]
            txt, color = ("×", "#94A3B8") if np.isnan(v) else (f"{v:.0f}".replace("-", "−"), NAVY)
            ax.text(c, r, txt, ha="center", va="center", fontsize=4.6, color=color,
                    fontweight="bold" if not np.isnan(v) and v > 0 else "normal")
    ax.set_xticks(range(24), [str(h + 1) for h in range(24)], fontsize=5.5)
    ax.set_yticks(range(len(DIRS)), [d[2] for d in DIRS], fontsize=6)
    ax.axhline(len(rd.NEIGHBOURS) - .5, color=NAVY, linewidth=1.2)
    ax.tick_params(length=0, colors=MUTED)
    for sp in ax.spines.values():
        sp.set_visible(False)
    ax.set_xlabel("Година (CET)", fontsize=6, color=MUTED)
    fig.tight_layout(pad=.4)
    buf = io.BytesIO()
    fig.savefig(buf, format="png")
    plt.close(fig)
    buf.seek(0)
    return Image(buf, width=CONTENT_W, height=height_mm * mm)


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


def _profit_section(rep: dict, st: dict) -> list:
    """Конкретні вигідні години по кожному напрямку (маржа після оплати перетину > 0)."""
    kind = rep["period"].kind
    rows = [["Напрямок", "Вигідних год", "Години (CET)" if kind == "day" else "Найчастіші години доби",
             "Сер. маржа, €", "Найкраща година", "Сума на 1 МВт, €"]]
    for direction, z, label in DIRS:
        m = rep["arb"][z][direction]
        if not m["plus_hours"]:
            continue
        hours = [h for _, _, h in m["plus_list"]]
        if kind == "day":
            when = rd.hour_ranges(hours)
        else:  # години доби, у які найчастіше було вигідно
            counts = sorted({h: hours.count(h) for h in hours}.items(), key=lambda x: (-x[1], x[0]))[:6]
            when = ", ".join(f"{h + 1} (×{n})" for h, n in sorted(counts))
        v, d, h = m["best"]
        best = f"+{rd.fmt(v, 1)} о {h + 1} год" if kind == "day" else f"+{rd.fmt(v, 1)} ({d[8:]}.{d[5:7]}, {h + 1} год)"
        tag = "Експорт " if direction == "exp" else "Імпорт "
        rows.append([tag + label, str(m["plus_hours"]), Paragraph(when, st["cell"]),
                     "+" + rd.fmt(m["avg_margin"], 1), best, rd.fmt(m["profit_1mw"], 0)])
    if len(rows) == 1:
        return [Paragraph("Вигідних годин немає ні в експорті, ні в імпорті: у години з фізичним перетином "
                          "маржа після оплати перетину ≤ 0.", st["p"])]
    w = [30, 18, 52, 20, 34, 24]
    scale = CONTENT_W / (sum(w) * mm)
    t = _table(rows, [x * mm * scale for x in w])
    t.setStyle(TableStyle([("ALIGN", (2, 0), (2, -1), "LEFT")]))
    return [t]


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


def _day_prices(p: rd.Prices, d: str) -> Table:
    rows = [["Год"] + [rd.NAMES[z] for z in rd.ZONES]]
    for h in range(24):
        rows.append([str(h + 1)] + [rd.fmt(p.hours(z, d)[h], 2) for z in rd.ZONES])
    for label, hs in (("Base", range(24)), ("Peak 9–20", rd.PEAK)):
        rows.append([label] + [rd.fmt(rd.avg(p.hours(z, d)[h] for h in hs), 2) for z in rd.ZONES])
    w = CONTENT_W / 6.6
    t = _table(rows, [w * .6] + [w] * 6)
    t.setStyle(TableStyle([("FONT", (0, 25), (-1, 26), "KG-Bold", 7.8),
                           ("LINEABOVE", (0, 25), (-1, 25), .8, colors.HexColor(NAVY))]))
    return t


def _day_spreads(p: rd.Prices, d: str) -> Table:
    """Год × (Експорт UA→5 | Імпорт 5→UA): спред лише в години з фізичним перетином; зелене — маржа > 0."""
    n = len(rd.NEIGHBOURS)
    rows = [["Год", "ЕКСПОРТ  UA → сусід"] + [""] * (n - 1) + ["ІМПОРТ  сусід → UA"] + [""] * (n - 1),
            [""] + list(rd.NEIGHBOURS) * 2]
    style = [("SPAN", (1, 0), (n, 0)), ("SPAN", (n + 1, 0), (2 * n, 0)), ("SPAN", (0, 0), (0, 1)),
             ("ALIGN", (1, 0), (-1, 1), "CENTER"),
             ("FONT", (0, 0), (-1, 1), "KG-Bold", 7.2), ("TEXTCOLOR", (0, 0), (-1, 1), colors.white),
             ("BACKGROUND", (0, 0), (-1, 1), colors.HexColor(NAVY)),
             ("LINEBEFORE", (n + 1, 0), (n + 1, -1), 1.2, colors.HexColor(NAVY))]
    sums = {(dr, z): [] for dr, z, _ in DIRS}
    plus = {(dr, z): 0 for dr, z, _ in DIRS}
    for h in range(24):
        row = [str(h + 1)]
        for col, (direction, z, _) in enumerate(DIRS, start=1):
            spread, margin = rd.hour_margin(p, *_pair(direction, z), d, h)
            r = h + 2
            if spread is None:
                row.append("—")
                style.append(("TEXTCOLOR", (col, r), (col, r), colors.HexColor("#A0AEC0")))
                style.append(("BACKGROUND", (col, r), (col, r), colors.HexColor("#EEF1F6")))
                continue
            sums[(direction, z)].append(spread)
            row.append(rd.fmt(spread, 1, sign=True))
            if margin > 0:
                plus[(direction, z)] += 1
                style += [("BACKGROUND", (col, r), (col, r), colors.HexColor("#C9F2DC")),
                          ("FONT", (col, r), (col, r), "KG-Bold", 7.6), ("TEXTCOLOR", (col, r), (col, r), colors.HexColor(UP))]
        rows.append(row)
    rows.append(["Сер."] + [rd.fmt(rd.avg(sums[(dr, z)]), 1, sign=True) for dr, z, _ in DIRS])
    rows.append(["Вигід."] + [f"{plus[(dr, z)]} год" for dr, z, _ in DIRS])
    w = CONTENT_W / (len(DIRS) + .9)
    t = Table(rows, colWidths=[w * .9] + [w] * len(DIRS), repeatRows=2)
    t.setStyle(TableStyle([
        ("FONT", (0, 2), (-1, -1), "KG", 7.4), ("ALIGN", (1, 2), (-1, -1), "RIGHT"),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("ROWBACKGROUNDS", (0, 2), (-1, -1), [colors.white, colors.HexColor("#F3F6FB")]),
        ("LINEBELOW", (0, 0), (-1, -1), .3, colors.HexColor(GRID)),
        ("TOPPADDING", (0, 0), (-1, -1), 2.5), ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5),
        ("FONT", (0, 2), (0, -1), "KG-Bold", 7.4), ("FONT", (0, 26), (-1, 27), "KG-Bold", 7.4),
        ("LINEABOVE", (0, 26), (-1, 26), .8, colors.HexColor(NAVY)),
    ] + style))
    return t


def _detail(p: rd.Prices, rep: dict) -> tuple[str, Table]:
    per = rep["period"]
    if per.kind == "day":
        return "Погодинні ціни РДН, €/МВт·год (години CET)", _day_prices(p, per.start.isoformat())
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
        return [("Погодинні ціни РДН, €/МВт·год (CET)", _chart(lambda ax: _lines(ax, x, prices, "€/МВт·год")))]
    days = rep["days"]
    x = _x_labels(per.kind, days)
    daily = {z: ([rd.avg(p.hours(z, d)) for d in days], ZONE_COLORS[z]) for z in rd.ZONES}
    profile = {z: ([rd.avg(p.hours(z, d)[h] for d in days) for h in range(24)], ZONE_COLORS[z]) for z in rd.ZONES}

    def thin(ax):  # для року — підписи рідше
        if len(x) > 40:
            ax.set_xticks(range(0, len(x), max(1, len(x) // 12)))
    hx = [str(h + 1) for h in range(24)]
    return [("Base-ціна за добу, €/МВт·год", _chart(lambda ax: (_lines(ax, x, daily, "€/МВт·год"), thin(ax)))),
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
    story += [Paragraph("Вигідні години: напрямок і години з маржею > 0", st["h2"]),
              Paragraph("Маржа = ціна продажу − ціна купівлі − ціна перетину; лише години з фізичним перетином.",
                        st["small"]), Spacer(1, 2 * mm), *_profit_section(rep, st)]
    heat_title = ("Теплова карта маржі по годинах, €/МВт·год" if per.kind == "day"
                  else "Теплова карта: середня маржа за годину доби, €/МВт·год")
    story.append(KeepTogether([Paragraph(heat_title, st["h2"]),
                               Paragraph("Зелене — вигідно (маржа > 0), червоне — збиток. " + NO_CROSS_NOTE.replace("«—» / сірий", "«×» / сірий"),
                                         st["small"]), _heatmap(p, rep)]))
    for title, img in _charts(p, rep):
        story.append(KeepTogether([Paragraph(title, st["h2"]), img]))
    story += [KeepTogether([Paragraph("Арбітраж: маржа після оплати перетину", st["h2"]),
              Paragraph("Маржа = ціна продажу − ціна купівлі − ціна перетину; рахується лише в години з потужністю на перетині. "
                        "«Прибуток на 1 МВт» — сума додатних маржей за всі вигідні години.", st["small"]),
              Spacer(1, 2 * mm), _arb_table(rep, "exp")]), Spacer(1, 3 * mm), _arb_table(rep, "imp"),
              KeepTogether([Paragraph("Перетини: потужність і ціни аукціонів", st["h2"]), _cross_table(rep)])]
    title, table = _detail(p, rep)
    story += [PageBreak(), Paragraph(title, st["h2"]), table]
    if per.kind == "day":
        story += [PageBreak(), Paragraph("Погодинний спред по напрямках, €/МВт·год (години CET)", st["h2"]),
                  Paragraph("Спред = ціна продажу − ціна купівлі. Зелене — вигідна година (маржа після оплати перетину > 0). "
                            + NO_CROSS_NOTE, st["small"]), Spacer(1, 2 * mm), _day_spreads(p, per.start.isoformat())]
    doc.build(story, onFirstPage=_page(rep), onLaterPages=_page(rep))
    return path
