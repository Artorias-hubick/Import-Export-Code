/* Кнопка «Оновити дані»: запускає workflow update-prices (репо kt_bot, self-hosted runner) через GitHub API
   і показує прогрес 0–100 % за кроками job. Токен (fine-grained PAT, Actions: read & write лише на kt_bot)
   зберігається тільки в localStorage цього браузера. */
(() => {
  "use strict";
  const GH = {
    api: "https://api.github.com/repos/Artorias-hubick/kt_bot",
    workflow: "update-prices.yml",
    ref: "main",
    newTokenUrl: "https://github.com/settings/personal-access-tokens/new",
  };
  const TOKEN_KEY = "hub-gh-token", RUN_KEY = "hub-update-run", DONE_KEY = "hub-update-done";
  const POLL_MS = 5000, SITE_POLL_MS = 15000, SITE_WAIT_MS = 5 * 60 * 1000;
  // Кроки workflow (префікс назви → частка шкали, очікувана тривалість у секундах, підпис)
  const STEPS = [
    { prefix: "1.", share: 20, sec: 90, label: "Перетини JAO" },
    { prefix: "2.", share: 20, sec: 60, label: "Ціни РДН" },
    { prefix: "3.", share: 40, sec: 240, label: "Перетини eap-office" },
    { prefix: "4.", share: 15, sec: 60, label: "Оновлення сайту" },
  ];
  const SETUP_SHARE = 3; // решта до 100 — завершення job

  const $ = id => document.getElementById(id);
  const btn = $("refresh"), box = $("upd"), bar = $("updBar"), pctEl = $("updPct"), txt = $("updText");
  const ls = {
    get: k => { try { return localStorage.getItem(k); } catch (e) { return null; } },
    set: (k, v) => { try { localStorage.setItem(k, v); } catch (e) { /* приватне вікно */ } },
    del: k => { try { localStorage.removeItem(k); } catch (e) { /* приватне вікно */ } },
  };
  let timer = null;

  function show(pct, text, kind = "") {
    box.hidden = false;
    box.className = "upd " + kind;
    const p = Math.max(0, Math.min(100, Math.round(pct)));
    bar.style.width = p + "%";
    box.querySelector(".upd-track").setAttribute("aria-valuenow", String(p));
    pctEl.textContent = p + "%";
    txt.textContent = text;
  }
  const busy = on => { btn.disabled = on; btn.classList.toggle("busy", on); };

  async function gh(path, opts = {}) {
    const token = ls.get(TOKEN_KEY);
    const res = await fetch(GH.api + path, {
      ...opts,
      headers: { Accept: "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28",
        Authorization: "Bearer " + token, ...(opts.body ? { "Content-Type": "application/json" } : {}) },
    });
    if (res.status === 401 || res.status === 403 || res.status === 404) {
      const err = new Error(res.status === 401 ? "Токен недійсний або прострочений" :
        "Токену бракує прав (потрібно Actions: Read and write для репозиторію kt_bot)");
      err.auth = true;
      throw err;
    }
    if (!res.ok) throw new Error(`GitHub API ${res.status}`);
    return res.status === 204 ? null : res.json();
  }

  // ---------- токен
  function askToken() {
    return new Promise(resolve => {
      const dlg = $("tokenDlg"), input = $("tokenInput");
      input.value = "";
      dlg.returnValue = "";
      dlg.addEventListener("close", function onClose() {
        dlg.removeEventListener("close", onClose);
        const v = input.value.trim();
        if (dlg.returnValue === "ok" && v) { ls.set(TOKEN_KEY, v); resolve(true); } else resolve(false);
      });
      dlg.showModal();
    });
  }

  // ---------- запуск
  async function findNewRun(since) {
    const r = await gh(`/actions/workflows/${GH.workflow}/runs?event=workflow_dispatch&per_page=5`);
    return (r.workflow_runs || []).find(x => Date.parse(x.created_at) >= since - 15000);
  }

  async function start() {
    if (!ls.get(TOKEN_KEY) && !(await askToken())) return;
    busy(true);
    show(0, "Запускаю завантаження…");
    try {
      const since = Date.now();
      const r = await gh(`/actions/workflows/${GH.workflow}/dispatches`, {
        method: "POST", body: JSON.stringify({ ref: GH.ref, return_run_details: true }) });
      let runId = r && r.workflow_run_id;
      for (let i = 0; !runId && i < 12; i++) {
        await new Promise(ok => setTimeout(ok, 2500));
        const run = await findNewRun(since);
        runId = run && run.id;
      }
      if (!runId) throw new Error("Запуск не знайдено — перевірте, чи працює runner на сервері");
      ls.set(RUN_KEY, String(runId));
      track(runId);
    } catch (e) { fail(e); }
  }

  function fail(e) {
    busy(false);
    ls.del(RUN_KEY);
    if (e.auth) ls.del(TOKEN_KEY);
    show(100, "Помилка: " + e.message + (e.auth ? ". Натисніть «Оновити дані» ще раз і введіть новий токен." : ""), "err");
  }

  // ---------- прогрес
  function progress(job) {
    if (!job || job.status === "queued") return { pct: 1, text: "У черзі — чекаю на сервер…" };
    let pct = SETUP_SHARE, text = "Підготовка…";
    for (const s of STEPS) {
      const st = (job.steps || []).find(x => x.name.startsWith(s.prefix));
      if (!st) continue;
      if (st.status === "completed") { pct += s.share; continue; }
      if (st.status === "in_progress") {
        const sec = st.started_at ? (Date.now() - Date.parse(st.started_at)) / 1000 : 0;
        pct += s.share * Math.min(0.95, sec / s.sec);
        text = s.label + "…";
      }
      break;
    }
    if (STEPS.every(s => (job.steps || []).some(x => x.name.startsWith(s.prefix) && x.status === "completed")))
      text = "Завершення…";
    return { pct, text };
  }

  async function poll(runId) {
    const run = await gh(`/actions/runs/${runId}`);
    if (run.status === "completed") {
      clearInterval(timer);
      ls.del(RUN_KEY);
      busy(false);
      if (run.conclusion === "success") { show(100, "Дані занесено", "ok"); waitForSite(); }
      else show(100, `Помилка завантаження (${run.conclusion}). Деталі — в GitHub Actions.`, "err");
      return;
    }
    const jobs = await gh(`/actions/runs/${runId}/jobs`);
    const { pct, text } = progress((jobs.jobs || [])[0]);
    show(pct, text);
  }

  function track(runId) {
    busy(true);
    clearInterval(timer);
    const tick = () => poll(runId).catch(e => { clearInterval(timer); fail(e); });
    tick();
    timer = setInterval(tick, POLL_MS);
  }

  // Після успіху GitHub Pages публікує новий data.js ~1–2 хв — тоді перезавантажуємо сторінку.
  function waitForSite() {
    const was = window.DATA && window.DATA.updated, until = Date.now() + SITE_WAIT_MS;
    const t = setInterval(async () => {
      if (Date.now() > until) { clearInterval(t); return; }
      try {
        const s = await (await fetch("data.js?t=" + Date.now(), { cache: "no-store" })).text();
        const m = s.match(/"updated":"([^"]+)"/);
        if (m && m[1] !== was) {
          clearInterval(t);
          try { sessionStorage.setItem(DONE_KEY, "1"); } catch (e) { /* без позначки */ }
          location.reload();
        }
      } catch (e) { /* наступна спроба */ }
    }, SITE_POLL_MS);
  }

  btn.addEventListener("click", start);
  $("tokenHelp").href = GH.newTokenUrl;

  // Відновлення: сторінку перезавантажили під час запуску або після нього
  try {
    if (sessionStorage.getItem(DONE_KEY)) {
      sessionStorage.removeItem(DONE_KEY);
      show(100, "Дані занесено", "ok");
      setTimeout(() => { box.hidden = true; }, 15000);
    }
  } catch (e) { /* без sessionStorage */ }
  const pending = ls.get(RUN_KEY);
  if (pending && ls.get(TOKEN_KEY)) track(pending);
})();
