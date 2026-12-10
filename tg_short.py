"""Короткий звіт РДН і перетинів для Telegram (повний — у PDF, report_pdf.py).

Три варіанти оформлення (STYLES):
  A — «списком»: ціни, далі окремо Експорт і Імпорт, у кожному — спред, перетин і вигідні години;
  B — «таблицями»: моноширинні таблиці Експорт / Імпорт (усе по напрямку в одному рядку);
  C — «по країнах»: картка на кожного сусіда, в ній рядок експорту і рядок імпорту.
Зміни цін: 🔼 — зростання, 🔻 — падіння, ▫️ — без змін.
"""
from __future__ import annotations

import datetime as dt

import report_data as rd

FLAGS = {"UA": "🇺🇦", "SK": "🇸🇰", "PL": "🇵🇱", "HU": "🇭🇺", "RO": "🇷🇴", "MD": "🇲🇩"}
AVG_DAYS = 7
UP, DOWN = "🔼", "🔻"
FLAT_PCT = 0.05  # |зміна| менше — «без змін»
STYLES = ("A", "B", "C")


def chg(pct: float | None) -> str:
    """🔼 +6,9% / 🔻 −7,0% / ▫️ 0,0%."""
    if pct is None:
        return "—"
    mark = "▫️" if abs(pct) < FLAT_PCT else (UP if pct > 0 else DOWN)
    return f"{mark} {rd.fmt(pct, 1, sign=True)}%"


def _week_avg(p: rd.Prices, zone: str, day: dt.date) -> float | None:
    days = [(day - dt.timedelta(days=i)).isoformat() for i in range(1, AVG_DAYS + 1)]
    return rd.zone_stats(p, zone, days)["base"]


def _cross(m: dict) -> str:
    """Перетин: середня ціна аукціону · годин з потужністю."""
    price = "немає потужності" if not m["cap_hours"] else f"{rd.fmt(m['cross_avg'], 2)} €"
    return f"{price} · {_cap(m)}"


def _cap(m: dict) -> str:
    """Годин з потужністю / усього годин з цінами (доба — 24, місяць — ~720)."""
    return f"{m['cap_hours']}/{m['hours'] or 24} год"


def _profit(m: dict) -> str:
    if not m["plus_hours"]:
        return "вигідних годин немає"
    return f"✅ вигідно {m['plus_hours']} год, сер. маржа +{rd.fmt(m['avg_margin'], 1)} €"


def _header(rep: dict) -> list[str]:
    per = rep["period"]
    title = f"на {per.title}" if per.kind == "day" else f"за {per.title}"
    return [f"📊 <b>Ціни РДН і перетини {title}</b>",
            "<i>EUR/МВт·год · base / peak (9–20 CET)</i>"]


def _prices(rep: dict, p: rd.Prices) -> list[str]:
    per = rep["period"]
    is_day = per.kind == "day"
    cols = "до вчора · до сер. 7 дн" if is_day else "до попереднього такого ж періоду"
    lines = ["", f"<b>💶 Ціни РДН</b>  <i>base / peak · {cols}</i>"]
    for z in rd.ZONES:
        s = rep["zones"][z]
        uah = f" ({rd.fmt(s['base'] * rep['fx'], 0)} грн)" if z == "UA" and s["base"] and rep["fx"] else ""
        line = (f"{FLAGS[z]} {z}: <b>{rd.fmt(s['base'])}</b> / {rd.fmt(s['peak'])}{uah} · "
                f"{chg(rd.pct(s['base'], rep['prev'][z]['base']))}")
        if is_day:
            line += f" · {chg(rd.pct(s['base'], _week_avg(p, z, per.start)))}"
        lines.append(line)
    return lines


def _footer(rep: dict, mtd: dict | None) -> list[str]:
    lines = []
    if mtd:
        m, pm = mtd["zones"]["UA"]["base"], mtd["prev"]["UA"]["base"]
        lines += ["", f"📅 <b>UA з початку місяця:</b> {rd.fmt(m)} € · до того ж періоду мин. місяця {chg(rd.pct(m, pm))}"]
    if rep["fx"]:
        lines.append(f"<i>Курс EUR {rd.fmt(rep['fx'], 2)} грн · 📎 деталі — у PDF нижче</i>")
    return lines


# ---------- A: списком

def _style_a(rep: dict) -> list[str]:
    out = []
    for direction, title, arrow in (("exp", "📤 ЕКСПОРТ  UA → сусід", "UA→{z}"), ("imp", "📥 ІМПОРТ  сусід → UA", "{z}→UA")):
        out += ["", f"<b>{title}</b>", "<i>спред = ціна продажу − ціна купівлі · перетин: ціна · години з потужністю</i>"]
        for z in rd.NEIGHBOURS:
            m = rep["arb"][z][direction]
            out.append(f"{FLAGS[z]} <b>{arrow.format(z=z)}</b>: спред {rd.fmt(m['spread'], 1, sign=True)} € · "
                       f"перетин {_cross(m)} · {_profit(m)}")
    return out


# ---------- B: таблицями

def _style_b(rep: dict) -> list[str]:
    out = []
    for direction, title, arrow in (("exp", "📤 ЕКСПОРТ  UA → сусід", "UA→{z}"), ("imp", "📥 ІМПОРТ  сусід → UA", "{z}→UA")):
        rows = [f"{'':7}{'Спред':>8}{'Перетин':>9}{'Потужність':>14}{'Вигідно':>10}"]
        for z in rd.NEIGHBOURS:
            m = rep["arb"][z][direction]
            cross = rd.fmt(m["cross_avg"], 2) if m["cap_hours"] else "—"
            rows.append(f"{arrow.format(z=z):7}{rd.fmt(m['spread'], 1, sign=True):>8}{cross:>9}"
                        f"{_cap(m):>14}{str(m['plus_hours']) + ' год':>10}")
        out += ["", f"<b>{title}</b>", "<pre>" + "\n".join(rows) + "</pre>"]
    out.append("<i>Спред — продаж мінус купівля, €; Перетин — сер. ціна аукціону, €; "
               "Потужність — годин із доступною потужністю; Вигідно — годин з маржею > 0 після оплати перетину</i>")
    return out


# ---------- C: по країнах

def _style_c(rep: dict) -> list[str]:
    out = ["", "<b>🔀 Напрямки по країнах</b>  <i>спред · перетин (ціна · години з потужністю) · вигідні години</i>"]
    for z in rd.NEIGHBOURS:
        e, i = rep["arb"][z]["exp"], rep["arb"][z]["imp"]
        out += ["", f"{FLAGS[z]} <b>{rd.NAMES[z]}</b>",
                f"   📤 Експорт UA→{z}: {rd.fmt(e['spread'], 1, sign=True)} € · {_cross(e)} · {_profit(e)}",
                f"   📥 Імпорт {z}→UA: {rd.fmt(i['spread'], 1, sign=True)} € · {_cross(i)} · {_profit(i)}"]
    return out


BODY = {"A": _style_a, "B": _style_b, "C": _style_c}


DEFAULT_STYLE = "B"  # обрано 10.12.2026


def build(rep: dict, p: rd.Prices, mtd: dict | None = None, style: str = DEFAULT_STYLE) -> str:
    lines = _header(rep) + _prices(rep, p) + BODY[style](rep) + _footer(rep, mtd)
    return "\n".join(lines)
