/* KEGEN Import/Export Hub — вкладки, фільтри, графіки, аналітика. Дані: window.DATA з data.js (build_site.py). */
(() => {
  "use strict";
  const D = window.DATA;
  if (!D) { document.querySelector("main").innerHTML = '<p class="empty">Немає data.js</p>'; return; }

  const ZONES = [
    { id: "UA", name: "Україна", c: "--s1" }, { id: "SK", name: "Словаччина", c: "--s2" },
    { id: "PL", name: "Польща", c: "--s3" }, { id: "HU", name: "Угорщина", c: "--s4" },
    { id: "RO", name: "Румунія", c: "--s5" }, { id: "MD", name: "Молдова", c: "--s6" },
  ];
  const ZONE = Object.fromEntries(ZONES.map(z => [z.id, z]));
  const NEIGH = ZONES.slice(1);
  const HOURS = [...Array(24).keys()];
  const HOUR_LABELS = HOURS.map(h => String(h + 1));
  const PEAK = h => h >= 8 && h <= 19; // індекси 8..19 = години 9..20 CET
  const HOURSEL = { all: () => true, peak: PEAK, off: h => !PEAK(h) };
  const TABS = ["overview", "day", "spread", "arb"];
  const SPARK_DAYS = 14, HEAT_DAYS = 31;

  // ---------- утиліти
  const $ = id => document.getElementById(id);
  const iso = d => d.toISOString().slice(0, 10);
  const addDays = (s, n) => { const d = new Date(s + "T00:00:00Z"); d.setUTCDate(d.getUTCDate() + n); return iso(d); };
  const dm = s => `${s.slice(8)}.${s.slice(5, 7)}`;
  const css = v => getComputedStyle(document.documentElement).getPropertyValue(v).trim();
  const fmt = (v, p = 1) => v == null || !isFinite(v) ? "—" :
    v.toLocaleString("uk-UA", { minimumFractionDigits: p, maximumFractionDigits: p });
  const mean = a => a.length ? a.reduce((s, x) => s + x, 0) / a.length : null;
  const std = a => { const m = mean(a); return a.length > 1 ? Math.sqrt(a.reduce((s, x) => s + (x - m) ** 2, 0) / (a.length - 1)) : null; };
  const pct = (a, b) => a == null || b == null || !b ? null : (a - b) / Math.abs(b) * 100;
  const pill = (p, digits = 1) => p == null ? "—" :
    `<span class="pill ${p > 0 ? "up" : p < 0 ? "down" : ""}">${p > 0 ? "▲ +" : p < 0 ? "▼ " : ""}${fmt(p, digits)}%</span>`;
  const colored = (v, p = 2) => `<td class="${v > 0 ? "up" : v < 0 ? "down" : ""}">${v > 0 ? "+" : ""}${fmt(v, p)}</td>`;
  const swatch = z => `<i style="background:var(${z.c})"></i>`;
  const store = {
    get: (k, def) => { try { const v = localStorage.getItem(k); return v == null ? def : JSON.parse(v); } catch (e) { return def; } },
    set: (k, v) => { try { localStorage.setItem(k, JSON.stringify(v)); } catch (e) { /* приватне вікно */ } },
  };
  /** Колір із прозорістю: "#00B8D9" + 0.2 → rgba(...). */
  const alpha = (hex, a) => {
    const m = hex.replace("#", "").match(/.{2}/g);
    return m ? `rgba(${m.map(x => parseInt(x, 16)).join(",")},${a})` : hex;
  };

  // ---------- дані
  const allDates = [...new Set(Object.values(D.rdn).flatMap(s => Object.keys(s)))].sort();
  const firstDate = allDates[0], lastDate = allDates[allDates.length - 1];
  const fxDates = Object.keys(D.fx).sort();
  const fxCache = {};
  function fx(d) {
    if (d in fxCache) return fxCache[d];
    let lo = 0, hi = fxDates.length - 1, r = fxDates[0];
    while (lo <= hi) { const m = (lo + hi) >> 1; if (fxDates[m] <= d) { r = fxDates[m]; lo = m + 1; } else hi = m - 1; }
    return (fxCache[d] = D.fx[r]);
  }

  // остання доба, на яку опубліковані ціни всіх країн (сусіди публікують D+1 пізніше за Україну)
  const fullDate = [...allDates].reverse().find(d => ZONES.every(z => D.rdn[z.id][d])) || lastDate;
  const saved = store.get("hub-view", {});
  const hashTab = location.hash.slice(1);
  const state = {
    tab: TABS.includes(hashTab) ? hashTab : TABS.includes(saved.tab) ? saved.tab : "overview",
    from: addDays(lastDate, -29), to: lastDate, preset: "30",
    agg: saved.agg || "day", hours: saved.hours || "all", cur: saved.cur || "EUR",
    zones: new Set(ZONES.map(z => z.id)), day: fullDate,
    heatZone: saved.heatZone || "HU", crossDir: saved.crossDir || "imp",
  };

  /** Ціна РДН зони z за добу d і годину h (0..23) у вибраній валюті. */
  function price(z, d, h) {
    const row = D.rdn[z][d]; const v = row && row[h];
    if (v == null) return null;
    const uah = z === "UA";
    if (state.cur === "EUR") return uah ? v / fx(d) : v;
    return uah ? v : v * fx(d);
  }
  /** Ціна перетину k ("UA-PL"); null — немає потужності або даних. */
  function cross(k, d, h) {
    const row = D.cross[k] && D.cross[k][d]; const v = row && row[h];
    return v == null ? null : state.cur === "EUR" ? v : v * fx(d);
  }
  const crossKey = (a, b) => D.cross[`${a}-${b}`] ? `${a}-${b}` : null;
  const unit = () => state.cur === "EUR" ? "EUR/МВт·год" : "грн/МВт·год";
  const money = () => state.cur === "EUR" ? "€" : "грн";
  const datesIn = (a, b) => allDates.filter(d => d >= a && d <= b);
  /**
   * Спред напрямку: exp — продаж у сусіда z, купівля в UA; imp — продаж в UA, купівля в z.
   * Лише в години з фізичним перетином: у таблиці перетинів число (0 — перетин був, ціна 0);
   * #DIV/0! (null) — перетину не було, спред некоректний → null.
   */
  function dirSpread(dir, z, d, h) {
    const [buy, sell] = dir === "exp" ? ["UA", z] : [z, "UA"];
    const c = cross(`${buy}-${sell}`, d, h), b = price(buy, d, h), s = price(sell, d, h);
    return c == null || b == null || s == null ? null : s - b;
  }
  /** Маржа після оплати перетину; null — немає фізичного перетину або цін. */
  function dirMargin(dir, z, d, h) {
    const sp = dirSpread(dir, z, d, h);
    return sp == null ? null : sp - cross(dir === "exp" ? `UA-${z}` : `${z}-UA`, d, h);
  }
  const DIR_NAME = { exp: "Експорт UA →", imp: "Імпорт → UA" };
  const dirLabel = (dir, z) => dir === "exp" ? `UA → ${z}` : `${z} → UA`;
  /** Клітинка спреду: «—» без фізичного перетину, зелена рамка — вигідна година (маржа > 0). */
  function spreadCell(dir, z, v, m) {
    if (v == null) return `<td class="nocross" title="Фізичного перетину не було (#DIV/0!)">—</td>`;
    const win = m != null && m > 0;
    return `<td class="${v > 0 ? "up" : v < 0 ? "down" : ""}${win ? " win" : ""}" title="${dirLabel(dir, z)}: спред ${(v > 0 ? "+" : "") + fmt(v, 2)}` +
      `${m == null ? "" : ", маржа після перетину " + (m > 0 ? "+" : "") + fmt(m, 2)}">${v > 0 ? "+" : ""}${fmt(v, 1)}</td>`;
  }

  function bucketOf(d, h, single) {
    if (state.agg === "hour") return single ? String(h + 1) : `${dm(d)} ${String(h + 1).padStart(2, "0")}`;
    return state.agg === "day" ? dm(d) + "." + d.slice(2, 4) : state.agg === "month" ? d.slice(0, 7) : d.slice(0, 4);
  }
  function series(getter, dates) {
    const sel = HOURSEL[state.hours], acc = new Map(), single = dates.length === 1;
    for (const d of dates) for (const h of HOURS) {
      if (!sel(h)) continue;
      const b = bucketOf(d, h, single); if (!acc.has(b)) acc.set(b, []);
      const v = getter(d, h); if (v != null) acc.get(b).push(v);
    }
    return { labels: [...acc.keys()], values: [...acc.values()].map(mean) };
  }

  // ---------- графіки (стиль KEGEN: моноширинні підписи, тонка сітка, градієнтна заливка під лініями)
  const charts = {};
  /** Вертикальний градієнт під лінією (для 1–2 серій, щоб не захаращувати). */
  const areaFill = color => ctx => {
    const { chart } = ctx, a = chart.chartArea;
    if (!a) return "transparent";
    const g = chart.ctx.createLinearGradient(0, a.top, 0, a.bottom);
    g.addColorStop(0, alpha(color, .28)); g.addColorStop(1, alpha(color, 0));
    return g;
  };
  /**
   * opts.allTicks — показати всі підписи осі X (1..24 для погодинних графіків).
   * opts.type — "line" | "bar"; для bar кожен стовпчик може мати свій колір (set.colors).
   * opts.zeroLine — підсвітити нуль на осі значень (спреди, маржа).
   */
  function drawChart(id, labels, sets, opts = {}) {
    const muted = css("--muted"), grid = css("--grid"), type = opts.type || "line";
    const mono = { family: "JetBrains Mono", size: 10.5 }, fill = type === "line" && sets.length <= 2;
    const data = {
      labels, datasets: sets.map(s => type === "bar" ? {
        label: s.label, data: s.data, backgroundColor: s.colors || css(s.c), borderRadius: 5, borderSkipped: false,
        maxBarThickness: 18, categoryPercentage: .82, barPercentage: .9,
      } : {
        label: s.label, data: s.data, borderColor: css(s.c), borderWidth: 2,
        backgroundColor: fill ? areaFill(css(s.c)) : css(s.c), fill: fill ? "origin" : false,
        pointRadius: labels.length <= 31 ? 2.5 : 0, pointHoverRadius: 5, tension: .3, spanGaps: false,
        pointBackgroundColor: css(s.c), pointBorderColor: css("--surface"), pointBorderWidth: 1.5,
      }),
    };
    const horiz = !!opts.horizontal; // горизонтальні стовпчики: години 1..24 по вертикалі
    const options = {
      indexAxis: horiz ? "y" : "x",
      responsive: true, maintainAspectRatio: false, animation: { duration: 250 },
      interaction: { mode: "index", intersect: false, axis: horiz ? "y" : "x" },
      plugins: {
        legend: { display: sets.length > 1 && opts.legend !== false, align: "end",
          labels: { color: css("--text-2"), boxWidth: 8, boxHeight: 8, usePointStyle: true, pointStyle: "circle", padding: 14,
            font: { family: "Plus Jakarta Sans", size: 12, weight: "600" } } },
        tooltip: { backgroundColor: css("--navy"), titleColor: css("--text"), bodyColor: css("--text-2"),
          borderColor: css("--border"), borderWidth: 1, padding: 10, cornerRadius: 10, boxPadding: 4, usePointStyle: true,
          titleFont: { family: "Plus Jakarta Sans", weight: "700" }, bodyFont: mono,
          callbacks: { title: it => opts.titlePrefix ? `${opts.titlePrefix} ${it[0].label}` : it[0].label,
            label: c => ` ${c.dataset.label}: ${fmt(horiz ? c.parsed.x : c.parsed.y, 2)}` } },
      },
    };
    const catAxis = { ticks: { color: muted, maxRotation: 0, autoSkip: !opts.allTicks, maxTicksLimit: opts.allTicks ? undefined : 12, font: mono },
      grid: { display: false }, border: { color: css("--border") },
      title: opts.xTitle ? { display: true, text: opts.xTitle, color: muted, font: { size: 11 } } : undefined };
    const valAxis = { ticks: { color: muted, callback: v => fmt(v, 0), font: mono, maxTicksLimit: 7 },
      grid: { color: c => opts.zeroLine && c.tick.value === 0 ? css("--muted") : grid, lineWidth: c => opts.zeroLine && c.tick.value === 0 ? 1.2 : 1 },
      border: { display: false },
      title: { display: true, text: opts.unit || unit(), color: muted, font: { size: 11 } } };
    options.scales = horiz ? { y: catAxis, x: valAxis } : { x: catAxis, y: valAxis };
    if (charts[id]) charts[id].destroy();
    charts[id] = new Chart($(id), { type, data, options });
  }

  // ---------- вкладки
  function showTab(t) {
    state.tab = t;
    document.querySelectorAll(".tab").forEach(b => b.setAttribute("aria-selected", String(b.dataset.tab === t)));
    TABS.forEach(x => { $("tab-" + x).hidden = x !== t; });
    document.querySelectorAll(".toolbar [data-for]").forEach(f => { f.hidden = !f.dataset.for.split(" ").includes(t); });
    if (location.hash.slice(1) !== t) history.replaceState(null, "", "#" + t);
    render();
  }
  document.querySelectorAll(".tab").forEach(b => b.addEventListener("click", () => showTab(b.dataset.tab)));

  // ---------- елементи керування
  function segmented(boxId, items, isOn, onPick) {
    const box = $(boxId);
    items.forEach(([v, label]) => {
      const b = document.createElement("button"); b.type = "button"; b.textContent = label; b.dataset.v = v;
      b.addEventListener("click", () => onPick(v));
      box.appendChild(b);
    });
    return () => box.querySelectorAll("button").forEach(b => b.setAttribute("aria-pressed", String(isOn(b.dataset.v))));
  }
  const PRESETS = [["1", "День"], ["7", "7 дн"], ["30", "30 дн"], ["90", "90 дн"], ["ytd", "З поч. року"], ["365", "Рік"], ["all", "Усе"]];
  const syncers = [
    segmented("presets", PRESETS, v => v === state.preset, v => {
      state.to = v === "1" ? fullDate : lastDate;
      state.from = v === "1" ? fullDate : v === "all" ? firstDate : v === "ytd" ? lastDate.slice(0, 4) + "-01-01" : addDays(lastDate, 1 - +v);
      if (v === "1") state.agg = "hour";
      else if (state.agg === "hour" && +v > 31) state.agg = "day";
      state.preset = v; render();
    }),
    segmented("aggs", [["hour", "Година"], ["day", "День"], ["month", "Місяць"], ["year", "Рік"]], v => v === state.agg,
      v => { state.agg = v; render(); }),
    segmented("hours", [["all", "Усі"], ["peak", "Пік"], ["off", "Поза піком"]], v => v === state.hours,
      v => { state.hours = v; render(); }),
    segmented("cur", [["EUR", "EUR"], ["UAH", "грн"]], v => v === state.cur, v => { state.cur = v; render(); }),
    segmented("heatZone", NEIGH.map(z => [z.id, z.id]), v => v === state.heatZone, v => { state.heatZone = v; render(); }),
    segmented("crossDir", [["imp", "Імпорт → UA"], ["exp", "Експорт UA →"]], v => v === state.crossDir,
      v => { state.crossDir = v; render(); }),
    segmented("spreadDir", [["exp", "Експорт UA →"], ["imp", "Імпорт → UA"]], v => v === state.crossDir,
      v => { state.crossDir = v; render(); }),
  ];
  ZONES.forEach(z => {
    const b = document.createElement("button"); b.type = "button"; b.className = "chip"; b.dataset.z = z.id;
    b.innerHTML = swatch(z); b.append(z.name);
    b.addEventListener("click", () => { state.zones.has(z.id) ? state.zones.delete(z.id) : state.zones.add(z.id); render(); });
    $("zones").appendChild(b);
  });
  const fromEl = $("from"), toEl = $("to"), oneEl = $("oneDay");
  [fromEl, toEl, oneEl, $("day")].forEach(el => { el.min = firstDate; el.max = lastDate; });
  // режим «одна доба» (пресет «День» або from = to): одне поле дати з кроками ◀ ▶ замість двох
  const setOneDay = d => { if (d >= firstDate && d <= lastDate) { state.from = state.to = d; state.preset = "1"; render(); } };
  $("oneDayPrev").addEventListener("click", () => setOneDay(addDays(state.from, -1)));
  $("oneDayNext").addEventListener("click", () => setOneDay(addDays(state.from, 1)));
  oneEl.addEventListener("change", () => { if (oneEl.value) setOneDay(oneEl.value); });
  fromEl.addEventListener("change", () => { if (fromEl.value) { state.from = fromEl.value; state.preset = null; render(); } });
  toEl.addEventListener("change", () => { if (toEl.value) { state.to = toEl.value; state.preset = null; render(); } });

  /** Кроки ◀ ▶ для поля дати, що зберігає значення в state[key]. */
  function dayStepper(inputId, prevId, nextId, key) {
    const shift = n => { const v = addDays(state[key], n); if (v >= firstDate && v <= lastDate) { state[key] = v; render(); } };
    $(prevId).addEventListener("click", () => shift(-1));
    $(nextId).addEventListener("click", () => shift(1));
    $(inputId).addEventListener("change", e => { if (e.target.value) { state[key] = e.target.value; render(); } });
  }
  dayStepper("day", "dayPrev", "dayNext", "day");

  // ---------- тема (за замовчуванням темна KEGEN)
  const isDark = () => document.documentElement.dataset.theme !== "light";
  function syncThemeIcon() { $("themeIcon").textContent = isDark() ? "light_mode" : "dark_mode"; }
  $("theme").addEventListener("click", () => {
    const t = isDark() ? "light" : "dark";
    document.documentElement.dataset.theme = t;
    try { localStorage.setItem("hub-theme-v2", t); } catch (e) { /* без збереження */ }
    syncThemeIcon(); render();
  });

  // кнопка «Оновити дані» — у update.js (запуск workflow через GitHub API + прогрес)

  // ---------- Огляд
  const dayAvg = (z, d, sel = () => true) => mean(HOURS.filter(sel).map(h => price(z, d, h)).filter(v => v != null));

  /** Мініграфік (SVG) середньодобових цін за останні дні. */
  function sparkline(values, color) {
    const pts = values.map((v, i) => [i, v]).filter(p => p[1] != null);
    if (pts.length < 2) return "";
    const ys = pts.map(p => p[1]), lo = Math.min(...ys), hi = Math.max(...ys), W = 200, H = 34, n = values.length - 1 || 1;
    const xy = pts.map(([i, v]) => [i / n * W, H - 3 - (hi === lo ? .5 : (v - lo) / (hi - lo)) * (H - 6)]);
    const line = xy.map(p => p.map(x => x.toFixed(1)).join(",")).join(" ");
    const area = `0,${H} ${line} ${xy[xy.length - 1][0].toFixed(1)},${H}`;
    return `<svg class="spark" viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" aria-hidden="true">
      <polygon points="${area}" fill="${alpha(color, .16)}"/><polyline points="${line}" fill="none" stroke="${color}" stroke-width="1.6" vector-effect="non-scaling-stroke"/></svg>`;
  }

  function renderTiles(dates) {
    $("tiles").innerHTML = ZONES.filter(z => state.zones.has(z.id)).map(z => {
      const d = [...dates].reverse().find(x => D.rdn[z.id][x]); // сусіди публікують D+1 пізніше
      if (!d) return "";
      const dPrev = addDays(d, -1), wk = datesIn(addDays(d, -7), dPrev);
      const v = dayAvg(z.id, d), p = dayAvg(z.id, dPrev), w = mean(wk.map(x => dayAvg(z.id, x)).filter(x => x != null));
      const spark = Array.from({ length: SPARK_DAYS }, (_, i) => dayAvg(z.id, addDays(d, i - SPARK_DAYS + 1)));
      return `<div class="tile" style="--c:var(${z.c})"><div class="k"><span>${z.name}</span><span class="when">base ${dm(d)}</span></div>
        <div class="v">${fmt(v)}<small>${state.cur === "EUR" ? "€" : "грн"}</small></div>
        <div class="d">д/д ${pill(pct(v, p))} до 7 дн ${pill(pct(v, w))}</div>${sparkline(spark, css(z.c))}</div>`;
    }).join("");
  }

  function zoneStats(z, dates) {
    const sel = HOURSEL[state.hours], all = [], daily = [], ranges = [], base = [], peak = [];
    for (const d of dates) {
      const day = [];
      for (const h of HOURS) {
        const v = price(z, d, h); if (v == null) continue;
        base.push(v); if (PEAK(h)) peak.push(v); if (sel(h)) { all.push(v); day.push(v); }
      }
      if (day.length) { daily.push(mean(day)); ranges.push(Math.max(...day) - Math.min(...day)); }
    }
    return { avg: mean(all), min: all.length ? Math.min(...all) : null, max: all.length ? Math.max(...all) : null,
      base: mean(base), peak: mean(peak), vol: std(daily), range: mean(ranges) };
  }
  function renderStats(dates) {
    const prev = datesIn(addDays(state.from, -dates.length), addDays(state.from, -1));
    const rows = ZONES.filter(z => state.zones.has(z.id)).map(z => {
      const s = zoneStats(z.id, dates), p = zoneStats(z.id, prev);
      return `<tr><td>${swatch(z).replace("<i ", '<i class="sw" ')}${z.name}</td><td>${fmt(s.avg)}</td><td>${pill(pct(s.avg, p.avg))}</td><td>${fmt(s.base)}</td><td>${fmt(s.peak)}</td>
        <td>${fmt(s.min)}</td><td>${fmt(s.max)}</td><td>${fmt(s.vol)}</td><td>${fmt(s.range)}</td></tr>`;
    }).join("");
    $("tStats").innerHTML = `<thead><tr><th>Країна</th><th>Середня</th><th>Δ</th><th>Base</th><th>Peak</th>
      <th>Мін</th><th>Макс</th><th>Волат.</th><th>Розмах</th></tr></thead><tbody>${rows}</tbody>`;
  }

  function renderOverview(dates, labels, hourOpts, zs) {
    const rdn = zs.map(z => ({ z, s: series((d, h) => price(z.id, d, h), dates) }));
    drawChart("cRdn", labels, rdn.map(({ z, s }) => ({ label: z.name, c: z.c, data: s.values })), hourOpts);
    const aggName = { hour: "годину", day: "добу", month: "місяць", year: "рік" }[state.agg];
    $("rdnSub").textContent = `${dates.length === 1 ? dm(dates[0]) : `${dm(dates[0])}–${dm(dates[dates.length - 1])}`} · ${unit()} · середнє за ${aggName}`;
    const sel = HOURSEL[state.hours];
    drawChart("cProfile", HOUR_LABELS, zs.map(z => ({ label: z.name, c: z.c,
      data: HOURS.map(h => sel(h) ? mean(dates.map(d => price(z.id, d, h)).filter(v => v != null)) : null) })),
      { allTicks: true, xTitle: "Година (CET)", titlePrefix: "Година" });
    renderTiles(dates); renderStats(dates);
  }

  // ---------- Погодинно (ціни + спред до України в одній таблиці)
  function renderDay() {
    const d = state.day; $("day").value = d;
    const zs = ZONES.filter(z => state.zones.has(z.id)), ns = zs.filter(z => z.id !== "UA"), hasUA = state.zones.has("UA");
    drawChart("cDay", HOUR_LABELS, zs.map(z => ({ label: z.name, c: z.c, data: HOURS.map(h => price(z.id, d, h)) })),
      { allTicks: true, xTitle: "Година (CET)", titlePrefix: "Година" });
    const dirs = hasUA && ns.length ? ["exp", "imp"] : [];
    const group = dirs.map(dir => `<th colspan="${ns.length}" class="grp ${dir}">${dir === "exp" ? "ЕКСПОРТ UA → сусід" : "ІМПОРТ сусід → UA"}</th>`).join("");
    const head = `<tr><th rowspan="${dirs.length ? 2 : 1}">Година</th><th colspan="${zs.length}" class="grp">Ціна РДН</th>${group}</tr>` +
      (dirs.length ? `<tr>${zs.map(z => `<th>${z.id}</th>`).join("")}${dirs.map(dir => ns.map((z, i) =>
        `<th class="${i === 0 ? "sep" : ""}">${z.id}</th>`).join("")).join("")}</tr>` : "");
    const spreads = h => dirs.map(dir => ns.map(z => spreadCell(dir, z.id, dirSpread(dir, z.id, d, h), dirMargin(dir, z.id, d, h)))
      .join("")).join("");
    const body = HOURS.map(h => `<tr class="${PEAK(h) ? "peak" : ""}"><td>${h + 1}</td>` +
      `${zs.map(z => `<td>${fmt(price(z.id, d, h), 2)}</td>`).join("")}${spreads(h)}</tr>`).join("");
    const avgSpread = (dir, z, sel) => mean(HOURS.filter(sel).map(h => dirSpread(dir, z, d, h)).filter(v => v != null));
    const total = (label, sel) => `<tr class="total"><td>${label}</td>${zs.map(z => `<td>${fmt(dayAvg(z.id, d, sel), 2)}</td>`).join("")}` +
      dirs.map(dir => ns.map(z => { const v = avgSpread(dir, z.id, sel); return v == null ? `<td class="nocross">—</td>` : colored(v, 1); }).join("")).join("") + "</tr>";
    const wins = dirs.length ? `<tr class="total"><td>Вигідних год</td>${zs.map(() => "<td></td>").join("")}` +
      dirs.map(dir => ns.map(z => { const n = HOURS.filter(h => (dirMargin(dir, z.id, d, h) ?? 0) > 0).length;
        return `<td class="${n ? "up" : ""}">${n}</td>`; }).join("")).join("") + "</tr>" : "";
    $("tDay").innerHTML = `<thead>${head}</thead><tbody>${body}${total("Base", () => true)}${total("Peak 9–20", PEAK)}${wins}</tbody>`;
    // вертикальні розділювачі між блоками «Ціна / Експорт / Імпорт»
    $("tDay").querySelectorAll("tbody tr").forEach(tr => {
      [1 + zs.length, 1 + zs.length + ns.length].forEach(i => tr.children[i] && tr.children[i].classList.add("sep"));
    });
  }

  // ---------- Спреди й перетини
  function renderHeat(dates) {
    const z = state.heatZone, dir = state.crossDir;
    const spread = (zz, d, h) => dirSpread(dir, zz, d, h);
    const hasPrices = d => HOURS.some(h => price(z, d, h) != null && price("UA", d, h) != null);
    const ds = dates.filter(hasPrices).slice(-HEAT_DAYS).reverse();
    // шкала за 95-м перцентилем модуля, щоб поодинокі викиди не «вибілювали» решту клітинок
    const abs = ds.flatMap(d => HOURS.map(h => spread(z, d, h))).filter(v => v != null).map(Math.abs).sort((a, b) => a - b);
    const lim = abs.length ? abs[Math.floor((abs.length - 1) * .95)] || 1 : 1;
    const up = css("--up"), down = css("--down");
    const color = v => v == null ? "transparent" : alpha(v > 0 ? up : down, .12 + .78 * Math.min(1, Math.abs(v) / lim));
    $("heatMin").textContent = fmt(-lim, 0); $("heatMax").textContent = "+" + fmt(lim, 0);
    $("tHeat").innerHTML = `<thead><tr><th>Доба</th>${HOUR_LABELS.map(l => `<th>${l}</th>`).join("")}</tr></thead><tbody>` +
      ds.map(d => `<tr><td>${dm(d)}</td>${HOURS.map(h => {
        const v = spread(z, d, h), m = dirMargin(dir, z, d, h);
        if (v == null) return `<td class="cell nocross" title="${dm(d)}, година ${h + 1}: фізичного перетину не було (#DIV/0!)">×</td>`;
        return `<td class="cell${Math.abs(v) > lim * .55 ? " strong" : ""}${m > 0 ? " win" : ""}" style="background:${color(v)}" ` +
          `title="${dm(d)}, година ${h + 1}, ${dirLabel(dir, z)}: спред ${(v > 0 ? "+" : "") + fmt(v, 2)}, маржа після перетину ${(m > 0 ? "+" : "") + fmt(m, 2)} ${unit()}">${fmt(v, 0)}</td>`;
      }).join("")}</tr>`).join("") + "</tbody>";
  }

  function renderSpread(dates, labels, hourOpts, ns) {
    const dir = state.crossDir;
    $("spreadSub").textContent = (dir === "exp" ? "Ціна сусіда − ціна України" : "Ціна України − ціна сусіда") +
      " · лише години з фізичним перетином (#DIV/0! у таблиці перетинів не враховується)";
    drawChart("cSpread", labels, ns.map(z => ({ label: dirLabel(dir, z.id), c: z.c,
      data: series((d, h) => dirSpread(dir, z.id, d, h), dates).values })), { ...hourOpts, zeroLine: true });
    renderHeat(dates);
    const exp = state.crossDir === "exp";
    const sets = ns.map(z => ({ label: exp ? `UA → ${z.id}` : `${z.id} → UA`, c: z.c,
      data: series((d, h) => cross(exp ? `UA-${z.id}` : `${z.id}-UA`, d, h), dates).values }))
      .filter(s => s.data.some(v => v != null));
    const none = !sets.length;
    $("cCrossChart").parentElement.hidden = none;
    $("crossEmpty").hidden = !none;
    $("crossEmpty").textContent = none ? `За обраний період немає цін аукціону на ${exp ? "експорт з України" : "імпорт в Україну"}` +
      " (перетин без потужності або дані ще не опубліковані)." : "";
    if (!none) drawChart("cCrossChart", labels, sets, hourOpts);
  }

  /** Маржа торгівлі «купую в a, продаю в b» за годину; m = null, якщо на перетині немає потужності. */
  function margin(a, b, d, h, opts = {}) {
    const pa = price(a, d, h), pb = price(b, d, h), k = crossKey(a, b);
    if (pa == null || pb == null) return { buy: pa, sell: pb, spread: null, c: null, m: null };
    const c = opts.manualCross != null ? opts.manualCross : k ? cross(k, d, h) : 0;
    const m = c == null ? null : pb - pa - c - (opts.cost || 0);
    return { buy: pa, sell: pb, spread: pb - pa, c, m, noCrossData: !k && opts.manualCross == null };
  }

  // ---------- головний рендер: малюємо лише активну вкладку
  const listeners = [];
  function render() {
    if (state.from > state.to) [state.from, state.to] = [state.to, state.from];
    const dates = datesIn(state.from, state.to);
    if (state.agg === "hour" && dates.length > 31) state.agg = "day";
    store.set("hub-view", { tab: state.tab, agg: state.agg === "hour" ? "day" : state.agg, hours: state.hours, cur: state.cur,
      heatZone: state.heatZone, crossDir: state.crossDir });
    fromEl.value = state.from; toEl.value = state.to; oneEl.value = state.from;
    const oneDay = state.from === state.to, onTab = f => f.dataset.for.split(" ").includes(state.tab);
    $("rangeField").hidden = oneDay || !onTab($("rangeField"));
    $("oneDayField").hidden = !oneDay || !onTab($("oneDayField"));
    syncers.forEach(f => f());
    document.querySelectorAll("#zones .chip").forEach(b => b.setAttribute("aria-pressed", String(state.zones.has(b.dataset.z))));

    if (state.tab === "day") renderDay();
    if (state.tab === "arb") listeners.forEach(f => f());
    if (!dates.length || (state.tab !== "overview" && state.tab !== "spread")) return;
    const zs = ZONES.filter(z => state.zones.has(z.id)), ns = zs.filter(z => z.id !== "UA");
    const single = dates.length === 1 && state.agg === "hour";
    const hourOpts = single ? { allTicks: true, xTitle: "Година (CET)", titlePrefix: "Година" } : {};
    const labels = series(() => null, dates).labels;
    if (state.tab === "overview") renderOverview(dates, labels, hourOpts, zs);
    else renderSpread(dates, labels, hourOpts, ns);
  }

  $("freshText").textContent = `Дані до ${dm(lastDate)} · оновлено ${D.updated.slice(8, 10)}.${D.updated.slice(5, 7)} ${D.updated.slice(11)}`;
  syncThemeIcon();

  // спільне API для калькулятора (calc.js)
  window.Hub = { D, ZONES, ZONE, HOURS, HOUR_LABELS, PEAK, HOURSEL, state, firstDate, lastDate, addDays, datesIn, fmt, mean,
    price, cross, crossKey, margin, unit, money, drawChart, segmented, colored, swatch, css, onRender: f => listeners.push(f), render };
  document.addEventListener("DOMContentLoaded", () => showTab(state.tab));
})();
