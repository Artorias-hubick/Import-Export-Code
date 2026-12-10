"""Розрахунки для звітів (Telegram і PDF): ціни РДН, спреди, перетини й арбітраж за добу / місяць / рік.

Усі ціни — EUR/МВт·год; ціни UA переводяться з грн за курсом купівлі EUR (лист «Архів курсу»).
Години — CET, індекси 0..23 (пік — години 9–20, індекси 8..19).
"""
from __future__ import annotations

import calendar
import datetime as dt
from dataclasses import dataclass
from statistics import mean, pstdev

ZONES = ["UA", "SK", "PL", "HU", "RO", "MD"]
NEIGHBOURS = ZONES[1:]
NAMES = {"UA": "Україна", "SK": "Словаччина", "PL": "Польща", "HU": "Угорщина", "RO": "Румунія", "MD": "Молдова"}
PEAK = range(8, 20)
MONTHS = ["січень", "лютий", "березень", "квітень", "травень", "червень",
          "липень", "серпень", "вересень", "жовтень", "листопад", "грудень"]
MONTHS_GEN = ["січня", "лютого", "березня", "квітня", "травня", "червня",
              "липня", "серпня", "вересня", "жовтня", "листопада", "грудня"]
WEEKDAYS = ["пн", "вт", "ср", "чт", "пт", "сб", "нд"]


def avg(values) -> float | None:
    vals = [v for v in values if v is not None]
    return mean(vals) if vals else None


def pct(a, b) -> float | None:
    return None if a is None or not b else (a - b) / abs(b) * 100


def fmt(v, digits: int = 1, sign: bool = False) -> str:
    if v is None:
        return "—"
    s = f"{v:+,.{digits}f}" if sign else f"{v:,.{digits}f}"
    return s.replace(",", " ").replace(".", ",").replace("-", "−")


class Prices:
    """Доступ до погодинних цін у EUR."""

    def __init__(self, data: dict):
        self.data = data
        self.fx_dates = sorted(data["fx"])

    def fx(self, day: str) -> float:
        past = [d for d in self.fx_dates if d <= day]
        return self.data["fx"][past[-1] if past else self.fx_dates[0]]

    def hours(self, zone: str, day: str) -> list:
        row = self.data["rdn"][zone].get(day)
        if not row:
            return [None] * 24
        k = self.fx(day) if zone == "UA" else 1.0
        return [None if v is None else v / k for v in row]

    def cross(self, key: str, day: str) -> list:
        return self.data["cross"].get(key, {}).get(day) or [None] * 24

    def has_day(self, zone: str, day: str) -> bool:
        return day in self.data["rdn"][zone]

    def last_full_day(self) -> str | None:
        common = set.intersection(*(set(self.data["rdn"][z]) for z in ZONES))
        return max(common) if common else None


# ---------- період

@dataclass(frozen=True)
class Period:
    kind: str          # "day" | "month" | "year" | "range"
    start: dt.date
    end: dt.date       # включно

    @property
    def days(self) -> list[str]:
        n = (self.end - self.start).days + 1
        return [(self.start + dt.timedelta(days=i)).isoformat() for i in range(n)]

    @property
    def title(self) -> str:
        if self.kind == "day":
            return f"{self.start:%d.%m.%Y} ({WEEKDAYS[self.start.weekday()]})"
        if self.kind == "month":
            return f"{MONTHS[self.start.month - 1]} {self.start.year}"
        if self.kind == "range":
            return f"{self.start:%d.%m.%Y} – {self.end:%d.%m.%Y}"
        return f"{self.start.year} рік"

    @property
    def slug(self) -> str:
        return {"day": f"{self.start:%Y-%m-%d}", "month": f"{self.start:%Y-%m}", "year": f"{self.start:%Y}",
                "range": f"{self.start:%Y-%m-%d}_{self.end:%Y-%m-%d}"}[self.kind]

    def previous(self) -> "Period":
        if self.kind == "day":
            d = self.start - dt.timedelta(days=1)
            return Period("day", d, d)
        if self.kind == "month":
            end = self.start - dt.timedelta(days=1)
            start = end.replace(day=1)
            # той самий відрізок місяця (1..N), щоб порівняння «місяць до дати» було чесним
            span = (self.end - self.start).days
            return Period("month", start, min(end, start + dt.timedelta(days=span)))
        if self.kind == "range":  # такий самий за довжиною відрізок безпосередньо перед
            span = self.end - self.start
            end = self.start - dt.timedelta(days=1)
            return Period("range", end - span, end)
        start = self.start.replace(year=self.start.year - 1)
        return Period("year", start, self.end.replace(year=self.end.year - 1))


def make_period(kind: str, ref: str | None, last_day: str) -> Period:
    """kind=day: ref 'YYYY-MM-DD'; month: 'YYYY-MM'; year: 'YYYY'; range: 'YYYY-MM-DD..YYYY-MM-DD'.
    Без ref — останній доступний період.
    Кінець обрізається датою останніх даних (місяць/рік «до дати»)."""
    last = dt.date.fromisoformat(last_day)
    if kind == "day":
        d = dt.date.fromisoformat(ref) if ref else last
        return Period("day", d, d)
    if kind == "range":
        a, b = sorted(dt.date.fromisoformat(x) for x in ref.split(".."))
        return Period("range", a, min(b, last))
    if kind == "month":
        y, m = (int(x) for x in ref.split("-")) if ref else (last.year, last.month)
        start = dt.date(y, m, 1)
        end = dt.date(y, m, calendar.monthrange(y, m)[1])
        return Period("month", start, min(end, last))
    y = int(ref) if ref else last.year
    return Period("year", dt.date(y, 1, 1), min(dt.date(y, 12, 31), last))


# ---------- показники

def zone_stats(p: Prices, zone: str, days: list[str]) -> dict:
    allv, peak, off, daily = [], [], [], []
    lo = hi = None
    for d in days:
        row = p.hours(zone, d)
        vals = [v for v in row if v is not None]
        if not vals:
            continue
        daily.append(mean(vals))
        for h, v in enumerate(row):
            if v is None:
                continue
            allv.append(v)
            (peak if h in PEAK else off).append(v)
            if lo is None or v < lo[0]:
                lo = (v, d, h)
            if hi is None or v > hi[0]:
                hi = (v, d, h)
    return {"base": avg(allv), "peak": avg(peak), "off": avg(off), "min": lo, "max": hi,
            "vol": pstdev(daily) if len(daily) > 1 else None, "days": len(daily), "daily": daily}


def hour_margin(p: Prices, buy: str, sell: str, day: str, h: int) -> tuple[float | None, float | None]:
    """(спред, маржа) за годину для «купую в buy, продаю в sell».
    Перетин у таблиці: число (зокрема 0) — фізичний перетин був; #DIV/0! (None) — перетину не було,
    тоді спред некоректний і повертається (None, None)."""
    b, s, c = p.hours(buy, day)[h], p.hours(sell, day)[h], p.cross(f"{buy}-{sell}", day)[h]
    if b is None or s is None or c is None:
        return None, None
    return s - b, s - b - c


def margins(p: Prices, buy: str, sell: str, days: list[str]) -> dict:
    """Купівля на РДН `buy`, продаж на РДН `sell` з оплатою перетину buy→sell.
    Спред і маржа рахуються лише в години з фізичним перетином (у таблиці є число, не #DIV/0!)."""
    key = f"{buy}-{sell}"
    cap = hours = 0
    plus_list, spreads, cross_vals = [], [], []
    for d in days:
        b, s, c = p.hours(buy, d), p.hours(sell, d), p.cross(key, d)
        for h in range(24):
            if b[h] is None or s[h] is None:
                continue
            hours += 1
            if c[h] is None:  # #DIV/0! — фізичного перетину не було
                continue
            cap += 1
            spreads.append(s[h] - b[h])
            cross_vals.append(c[h])
            m = s[h] - b[h] - c[h]
            if m > 0:
                plus_list.append((m, d, h))
    plus_m = [x[0] for x in plus_list]
    return {"key": key, "spread": avg(spreads), "cap_hours": cap, "plus_hours": len(plus_list),
            "avg_margin": avg(plus_m), "profit_1mw": sum(plus_m), "best": max(plus_list, default=None),
            "plus_list": plus_list, "cross_avg": avg(cross_vals), "hours": hours}


def hour_ranges(hours: list[int]) -> str:
    """[7, 8, 9, 17] (індекси 0..23) → «8–10, 18» (години 1..24)."""
    hs = sorted(set(h + 1 for h in hours))
    parts, i = [], 0
    while i < len(hs):
        j = i
        while j + 1 < len(hs) and hs[j + 1] == hs[j] + 1:
            j += 1
        parts.append(str(hs[i]) if i == j else f"{hs[i]}–{hs[j]}")
        i = j + 1
    return ", ".join(parts)


def build_report(p: Prices, period: Period) -> dict:
    days, prev_days = period.days, period.previous().days
    zones = {z: zone_stats(p, z, days) for z in ZONES}
    prev = {z: zone_stats(p, z, prev_days) for z in ZONES}
    arb = {z: {"exp": margins(p, "UA", z, days), "imp": margins(p, z, "UA", days)} for z in NEIGHBOURS}
    fx_vals = [p.fx(d) for d in days if p.has_day("UA", d)]
    return {"period": period, "zones": zones, "prev": prev, "arb": arb,
            "fx": avg(fx_vals), "days": [d for d in days if any(p.has_day(z, d) for z in ZONES)]}


def direction_summary(arb: dict, direction: str) -> str:
    """Одне речення простою мовою: чи вигідний експорт/імпорт і чому."""
    rows = [(z, a[direction]) for z, a in arb.items()]
    good = sorted([(z, m) for z, m in rows if m["plus_hours"]], key=lambda x: -x[1]["profit_1mw"])
    if good:
        parts = [f"{z} {m['plus_hours']} год (сер. +{fmt(m['avg_margin'], 0)} €)" for z, m in good[:4]]
        return "вигідний: " + ", ".join(parts)
    if all(m["cap_hours"] == 0 for _, m in rows):
        return "фізичного перетину не було в жодному напрямку (#DIV/0!) — торгівля неможлива"
    # спред — лише в години з фізичним перетином
    pos = [m["spread"] for _, m in rows if m["spread"] is not None and m["spread"] > 0]
    if pos:
        rng = f"{fmt(min(pos), 0)}–{fmt(max(pos), 0)} €" if len(pos) > 1 else f"{fmt(pos[0], 0)} €"
        who = "сусіди дорожчі" if direction == "exp" else "Україна дорожча"
        return f"{who} на {rng}, але після оплати перетину маржа ≤ 0"
    return "невигідний — ціна в Україні " + ("нижча" if direction == "imp" else "вища") + " за сусідів"
