"""Звіт у Telegram про ціни РДН і перетини: коротке повідомлення + детальний PDF.

  python tg_report.py                       # добовий звіт на завтра (текст + PDF)
  python tg_report.py 2026-11-26            # добовий звіт на конкретну дату
  python tg_report.py --period month        # PDF за поточний місяць (до останньої дати з даними)
  python tg_report.py --period month 2026-11
  python tg_report.py --period year 2025
  python tg_report.py --period range 2026-11-01..2026-11-15
  python tg_report.py --dry-run [...]       # не надсилати: показати текст і зберегти PDF у reports/
Автоматично (run_all.py): щодня — звіт на завтра; 1-го числа — за минулий місяць; 1 січня — за минулий рік.

Налаштування (необов'язково, у .env поруч або в KT_bot/.env):
  TELEGRAM_TOKEN      токен бота (той самий, що в KT_bot)
  REPORT_CHAT_ID      за замовчуванням -1004400604747
  REPORT_THREAD_ID    за замовчуванням 2159
  SITE_URL            посилання для кнопки «Відкрити сайт»
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys

import requests

import report_data as rd
import site_data

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_CHAT_ID = "-1004400604747"
DEFAULT_THREAD_ID = "2159"
DEFAULT_SITE_URL = "https://artorias-hubick.github.io/Import-Export-Code/"
TG_TIMEOUT = 60
PERIOD_MARK = os.path.join(HERE, "period_reports_sent.json")


def load_env() -> dict:
    env = {}
    for path in (os.path.join(os.path.dirname(HERE), ".env"), os.path.join(HERE, ".env")):
        if os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                for line in f:
                    if "=" in line and not line.lstrip().startswith("#"):
                        k, v = line.split("=", 1)
                        env[k.strip()] = v.strip().strip('"')
    env.update({k: v for k, v in os.environ.items() if k in ("TELEGRAM_TOKEN", "REPORT_CHAT_ID", "REPORT_THREAD_ID", "SITE_URL")})
    return env


# ---------- коротке повідомлення

def _delta(p) -> str:
    return "—" if p is None else f"{'▲' if p > 0 else '▼' if p < 0 else ''}{abs(p):.0f}%"


def build_text(rep: dict, mtd: dict | None = None) -> str:
    """Стисле повідомлення: таблиця цін, висновок щодо експорту/імпорту, місяць до дати."""
    per, zones, prev = rep["period"], rep["zones"], rep["prev"]
    rows = [f"{'':3}{'Base':>7}{'Peak':>7}{'д/д' if per.kind == 'day' else 'Δ':>7}"]
    for z in rd.ZONES:
        s = zones[z]
        rows.append(f"{z:3}{rd.fmt(s['base']):>7}{rd.fmt(s['peak']):>7}{_delta(rd.pct(s['base'], prev[z]['base'])):>7}")
    ua = zones["UA"]["base"]
    lines = [f"📊 <b>РДН · {per.title}</b>", "<i>EUR/МВт·год · peak — години 9–20 CET</i>",
             "<pre>" + "\n".join(rows) + "</pre>"]
    if ua is not None and rep["fx"]:
        lines.append(f"🇺🇦 UA: <b>{rd.fmt(ua * rep['fx'], 0)} грн</b> · курс EUR {rd.fmt(rep['fx'], 2)}")
    lines += ["", f"↗️ <b>Експорт UA → ЄС</b>: {rd.direction_summary(rep['arb'], 'exp')}",
              f"↙️ <b>Імпорт → UA</b>: {rd.direction_summary(rep['arb'], 'imp')}"]
    if mtd:
        m, pm = mtd["zones"]["UA"]["base"], mtd["prev"]["UA"]["base"]
        lines.append(f"📅 UA з початку місяця: <b>{rd.fmt(m)} €</b> ({_delta(rd.pct(m, pm))} до того ж періоду мин. місяця)")
    lines.append("\n📎 Детальний звіт — у PDF нижче.")
    return "\n".join(lines)


# ---------- надсилання

def _tg(env: dict, method: str, data: dict, files: dict | None = None) -> None:
    token = env.get("TELEGRAM_TOKEN")
    if not token:
        raise RuntimeError("Немає TELEGRAM_TOKEN у .env")
    payload = {"chat_id": env.get("REPORT_CHAT_ID", DEFAULT_CHAT_ID),
               "message_thread_id": env.get("REPORT_THREAD_ID", DEFAULT_THREAD_ID), **data}
    resp = requests.post(f"https://api.telegram.org/bot{token}/{method}", timeout=TG_TIMEOUT, data=payload, files=files)
    if not resp.ok:
        raise RuntimeError(f"Telegram {resp.status_code}: {resp.text[:300]}")


def make(kind: str, ref: str | None, data: dict | None = None) -> tuple[str, str, "rd.Period"]:
    """Повертає (текст повідомлення, шлях до PDF, період)."""
    import report_pdf
    until = dt.date.fromisoformat(ref) if kind == "day" and ref else None
    data = data or site_data.load(until=until)
    p = rd.Prices(data)
    last = max(set().union(*(data["rdn"][z] for z in rd.ZONES)))
    if kind == "day" and not ref:  # «остання доба» — та, на яку вже є ціни всіх країн
        last = p.last_full_day() or last
    period = rd.make_period(kind, ref, last)
    rep = rd.build_report(p, period)
    mtd = None
    if kind == "day":
        mtd = rd.build_report(p, rd.make_period("month", f"{period.start:%Y-%m}", period.start.isoformat()))
    return build_text(rep, mtd), report_pdf.render(p, rep), period


def send(day: dt.date | None = None, dry_run: bool = False, kind: str = "day", ref: str | None = None,
         thread_id: str | None = None) -> str:
    if kind == "day":
        ref = (day or dt.date.today() + dt.timedelta(days=1)).isoformat() if not ref else ref
    text, pdf, period = make(kind, ref)
    if dry_run:
        print(f"PDF: {pdf}")
        return text
    env = load_env()
    if thread_id:
        env["REPORT_THREAD_ID"] = str(thread_id)
    markup = {"inline_keyboard": [[{"text": "📈 Відкрити сайт з графіками", "url": env.get("SITE_URL", DEFAULT_SITE_URL)}]]}
    _tg(env, "sendMessage", {"text": text, "parse_mode": "HTML", "disable_web_page_preview": "true",
                             "reply_markup": json.dumps(markup)})
    caption = f"📎 Детальний звіт РДН і перетини: {period.title}"
    with open(pdf, "rb") as f:
        _tg(env, "sendDocument", {"caption": caption, "reply_markup": json.dumps(markup)},
            files={"document": (os.path.basename(pdf), f, "application/pdf")})
    print(f"Звіт ({kind} {ref or ''}) надіслано в Telegram")
    return text


def send_due_period_reports(today: dt.date | None = None) -> list[str]:
    """1-го числа — звіт за попередній місяць, 1 січня — ще й за попередній рік. Кожен лише раз
    (позначки в period_reports_sent.json), тож повторні запуски run_all у той самий день не дублюють."""
    today = today or dt.date.today()
    if today.day != 1:
        return []
    prev = today - dt.timedelta(days=1)
    due = [("month", f"{prev:%Y-%m}")] + ([("year", str(prev.year))] if today.month == 1 else [])
    sent = json.load(open(PERIOD_MARK, encoding="utf-8")) if os.path.exists(PERIOD_MARK) else []
    done = []
    for kind, ref in due:
        key = f"{kind}:{ref}"
        if key in sent:
            continue
        send(kind=kind, ref=ref)
        sent.append(key)
        done.append(key)
        with open(PERIOD_MARK, "w", encoding="utf-8") as f:
            json.dump(sent[-50:], f)
    return done


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("ref", nargs="?", help="дата YYYY-MM-DD, місяць YYYY-MM, рік YYYY або діапазон YYYY-MM-DD..YYYY-MM-DD")
    ap.add_argument("--period", choices=("day", "month", "year", "range"), default="day")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    text = send(dry_run=a.dry_run, kind=a.period, ref=a.ref)
    if a.dry_run:
        sys.stdout.reconfigure(encoding="utf-8")
        print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
