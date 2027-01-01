(function () {
  const PREF_FONT = "inv_dash_font_v2";
  const PREF_DARK = "inv_dash_dark_v2";
  const PREF_EXPAND = "inv_dash_expand_v3";
  const PREF_TAB = "inv_dash_tab_v3";
  const PREF_CHECKLIST = "inv_dash_checks_v2";

  const VALID_TABS = ["outlook", "stocks", "action", "news"];
  const SECTION_TO_TAB = {
    decision: "outlook",
    outlook: "outlook",
    scenarios: "outlook",
    drivers: "outlook",
    market: "outlook",
    sectors: "stocks",
    research: "stocks",
    stocks: "stocks",
    watchlist: "stocks",
    action: "action",
    portfolio: "action",
    "position-calculator": "action",
    journal: "action",
    events: "news",
    news: "news",
    quality: "news",
    settings: "news",
  };

  function safeGet(key, fallback) {
    try {
      const v = localStorage.getItem(key);
      return v === null ? fallback : v;
    } catch {
      return fallback;
    }
  }
  function safeSet(key, value) {
    try {
      localStorage.setItem(key, value);
    } catch {}
  }

  function applyFont(size) {
    const chosen = ["md", "lg", "xl"].includes(size) ? size : "md";
    document.body.dataset.font = chosen;
    document.querySelectorAll("[data-font-btn]").forEach((btn) => {
      btn.classList.toggle("on", btn.dataset.fontBtn === chosen);
    });
    safeSet(PREF_FONT, chosen);
  }
  function applyDark(isDark) {
    document.body.classList.toggle("dark", isDark);
    const btn = document.getElementById("theme-toggle");
    if (btn) btn.textContent = isDark ? "☀️ 밝은 화면" : "🌙 어두운 화면";
    safeSet(PREF_DARK, isDark ? "1" : "0");
  }
  function applyExpand(expandAll) {
    document.body.classList.toggle("expand-all", expandAll);
    const btn = document.getElementById("expand-toggle");
    if (btn) btn.textContent = expandAll ? "📑 탭별로 보기" : "📜 한 페이지로 펼치기";
    safeSet(PREF_EXPAND, expandAll ? "1" : "0");
  }

  applyFont(safeGet(PREF_FONT, "md"));
  applyDark(safeGet(PREF_DARK, "0") === "1");
  applyExpand(safeGet(PREF_EXPAND, "0") === "1");

  document.querySelectorAll("[data-font-btn]").forEach((btn) =>
    btn.addEventListener("click", () => applyFont(btn.dataset.fontBtn))
  );
  document.getElementById("theme-toggle")?.addEventListener("click", () =>
    applyDark(!document.body.classList.contains("dark"))
  );
  document.getElementById("expand-toggle")?.addEventListener("click", () =>
    applyExpand(!document.body.classList.contains("expand-all"))
  );

  // Main 4-Tab Switching (Desktop Top Tabs + Mobile Bottom App Bar synced)
  function activateTab(tabName, updateHash = true, scrollTargetId = null) {
    const chosen = VALID_TABS.includes(tabName) ? tabName : "outlook";
    document.querySelectorAll(".tab-btn, .mobile-nav-btn[data-tab-target]").forEach((btn) => {
      const active = btn.dataset.tabTarget === chosen;
      btn.classList.toggle("active", active);
      if (btn.hasAttribute("aria-selected")) btn.setAttribute("aria-selected", active ? "true" : "false");
    });
    document.querySelectorAll(".tab-panel").forEach((panel) => {
      panel.classList.toggle("active", panel.id === `tab-${chosen}`);
    });
    safeSet(PREF_TAB, chosen);
    if (updateHash) history.replaceState(null, "", `#tab-${chosen}`);
    if (scrollTargetId) {
      const el = document.getElementById(scrollTargetId);
      if (el) setTimeout(() => el.scrollIntoView({ behavior: "smooth", block: "start" }), 40);
    } else if (updateHash) {
      window.scrollTo({ top: 0, behavior: "smooth" });
    }
  }

  document.querySelectorAll("[data-tab-target]").forEach((btn) => {
    btn.addEventListener("click", (e) => {
      e.preventDefault();
      if (document.body.classList.contains("expand-all")) applyExpand(false);
      activateTab(btn.dataset.tabTarget, true, btn.dataset.scrollTo || null);
    });
  });

  function syncFromHash() {
    const raw = location.hash.replace(/^#/, "");
    if (!raw) {
      activateTab(safeGet(PREF_TAB, "outlook"), false);
      return;
    }
    if (raw.startsWith("tab-")) {
      const t = raw.slice(4);
      if (VALID_TABS.includes(t)) {
        activateTab(t, false);
        return;
      }
      if (SECTION_TO_TAB[t]) {
        activateTab(SECTION_TO_TAB[t], false);
        return;
      }
    }
    if (SECTION_TO_TAB[raw]) {
      activateTab(SECTION_TO_TAB[raw], false, raw);
      return;
    }
    activateTab(safeGet(PREF_TAB, "outlook"), false);
  }
  window.addEventListener("hashchange", syncFromHash);
  syncFromHash();

  // API Key Saved & KIS Account Import Toast Notices
  try {
    const params = new URLSearchParams(location.search);
    if (params.get("saved") === "api") {
      activateTab("news", false, "settings");
      const notice = document.getElementById("api-save-notice");
      if (notice) notice.hidden = false;
      history.replaceState(null, "", "#tab-news");
    } else if (params.get("kis_import") === "need_acc") {
      activateTab("news", false, "settings");
      const drawer = document.getElementById("api-keys-drawer");
      if (drawer) drawer.open = true;
      const notice = document.getElementById("api-save-notice");
      if (notice) {
        notice.hidden = false;
        notice.textContent =
          "ℹ️ 한투 실계좌 잔고를 불러오려면 아래 '🏦 한국투자 계좌번호 (예: 12345678-01)' 칸에 계좌번호를 입력하고 [API 키 저장]을 먼저 눌러주세요. (주문 기능 없는 읽기 전용 조회입니다)";
      }
      history.replaceState(null, "", "#tab-news");
    } else if (params.get("kis_import") === "ok" || params.get("kis_import") === "err") {
      activateTab("action", false, "portfolio");
      const pNotice = document.getElementById("portfolio-notice");
      if (pNotice) {
        pNotice.hidden = false;
        if (params.get("kis_import") === "ok") {
          const cnt = params.get("cnt") || "0";
          pNotice.style.background = "var(--good-bg)";
          pNotice.style.border = "1.5px solid var(--good-line)";
          pNotice.style.color = "var(--good)";
          pNotice.textContent =
            cnt === "0"
              ? "ℹ️ 한투 계좌 조회에 성공했으나 현재 체결·보유 중인 주식 수량이 0건입니다."
              : `✅ 한국투자증권 실계좌에서 보유주식 ${cnt}종목을 읽기 전용으로 불러왔습니다!`;
        } else {
          pNotice.style.background = "var(--bad-bg)";
          pNotice.style.border = "1.5px solid var(--bad-line)";
          pNotice.style.color = "var(--bad)";
          pNotice.textContent = `⚠️ 한투 잔고 조회 안내: ${params.get("msg") || "계좌번호와 실전/모의 키 일치 여부를 확인해 주세요."}`;
        }
      }
      history.replaceState(null, "", "#tab-action");
    }
  } catch {}

  // Checklist
  function initChecklist() {
    let saved = [];
    try {
      saved = JSON.parse(safeGet(PREF_CHECKLIST, "[]")) || [];
    } catch {
      saved = [];
    }
    const boxes = document.querySelectorAll(".sanity-check-input");
    const summary = document.getElementById("checklist-status");
    function refreshStatus() {
      const checkedIds = [];
      let count = 0;
      boxes.forEach((box) => {
        const item = box.closest(".check-item");
        if (box.checked) {
          count += 1;
          checkedIds.push(box.value);
        }
        if (item) item.classList.toggle("checked", box.checked);
      });
      safeSet(PREF_CHECKLIST, JSON.stringify(checkedIds));
      if (summary) {
        summary.className = count === boxes.length && boxes.length > 0 ? "tag positive" : "tag caution";
        summary.textContent =
          count === boxes.length && boxes.length > 0
            ? `✅ ${count}/${boxes.length} 점검 완료 · 원칙 있는 매매 준비 완료!`
            : `점검 ${count}/${boxes.length} · 주문 전 체크해 보세요`;
      }
    }
    boxes.forEach((box) => {
      box.checked = saved.includes(box.value);
      box.addEventListener("change", refreshStatus);
    });
    document.getElementById("checklist-reset")?.addEventListener("click", () => {
      boxes.forEach((b) => (b.checked = false));
      refreshStatus();
    });
    refreshStatus();
  }
  initChecklist();

  // Glossary Modal
  const glossaryModal = document.getElementById("glossary-modal");
  document.getElementById("open-glossary")?.addEventListener("click", () => {
    glossaryModal?.showModal();
    document.getElementById("glossary-search")?.focus();
  });
  document.getElementById("close-glossary")?.addEventListener("click", () => glossaryModal?.close());
  glossaryModal?.addEventListener("click", (e) => {
    if (e.target === glossaryModal) glossaryModal.close();
  });
  document.getElementById("glossary-search")?.addEventListener("input", (e) => {
    const q = e.target.value.trim().toLowerCase();
    document.querySelectorAll(".glossary-item").forEach((el) => {
      el.hidden = q !== "" && !el.textContent.toLowerCase().includes(q);
    });
  });

  // Mobile / Cloud Access Guide Modal
  const mobileModal = document.getElementById("mobile-modal");
  document.querySelectorAll(".open-mobile-guide").forEach((btn) => {
    btn.addEventListener("click", () => mobileModal?.showModal());
  });
  document.getElementById("close-mobile-modal")?.addEventListener("click", () => mobileModal?.close());
  mobileModal?.addEventListener("click", (e) => {
    if (e.target === mobileModal) mobileModal.close();
  });

  // 24-Stock Auto-Discovery Screener Filter
  const screenerCards = Array.from(document.querySelectorAll(".screener-card[data-sc-market]"));
  function applyScreenerFilter(mode) {
    let shown = 0;
    screenerCards.forEach((card) => {
      const mkt = card.dataset.scMarket || "";
      const cat = card.dataset.scCat || "";
      let match = true;
      if (mode === "KR") match = mkt === "Korea";
      else if (mode === "US") match = mkt === "US";
      else if (mode === "LEAD") match = cat.includes("주도주");
      else if (mode === "VALUE") match = cat.includes("저평가") || cat.includes("눌림목");
      if (mode === "ALL" && shown >= 12) match = false;
      card.hidden = !match;
      if (match) shown += 1;
    });
    const counter = document.getElementById("screener-visible-count");
    if (counter) counter.textContent = `${shown}개 유망 후보 표시 중`;
  }
  document.querySelectorAll("[data-screener-filter]").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll("[data-screener-filter]").forEach((b) => b.classList.toggle("on", b === btn));
      applyScreenerFilter(btn.dataset.screenerFilter || "ALL");
    });
  });
  if (screenerCards.length > 0) applyScreenerFilter("ALL");

  // Stock Filter, Sort & Side-by-Side Comparison
  const stockCards = Array.from(document.querySelectorAll(".stock-card[data-ticker]"));
  let marketFilter = "ALL";
  document.querySelectorAll("[data-stock-filter]").forEach((btn) => {
    btn.addEventListener("click", () => {
      marketFilter = btn.dataset.stockFilter;
      document.querySelectorAll("[data-stock-filter]").forEach((b) => b.classList.toggle("on", b === btn));
      applyStockFilterAndSort();
    });
  });
  document.getElementById("stock-sort")?.addEventListener("change", applyStockFilterAndSort);
  document.getElementById("stock-search")?.addEventListener("input", applyStockFilterAndSort);

  function applyStockFilterAndSort() {
    const grid = document.getElementById("stock-cards-grid");
    if (!grid) return;
    const query = (document.getElementById("stock-search")?.value || "").trim().toLowerCase();
    const sortBy = document.getElementById("stock-sort")?.value || "score";
    const sorted = [...stockCards].sort((a, b) => Number(b.dataset[sortBy] || -9999) - Number(a.dataset[sortBy] || -9999));
    sorted.forEach((card) => {
      const matchMarket =
        marketFilter === "ALL" ||
        (marketFilter === "KR" && card.dataset.market === "Korea") ||
        (marketFilter === "US" && card.dataset.market !== "Korea");
      const matchQuery = !query || (card.dataset.search || "").toLowerCase().includes(query);
      card.hidden = !(matchMarket && matchQuery);
      grid.appendChild(card);
    });
  }

  const compareChecks = Array.from(document.querySelectorAll(".compare-check"));
  function renderComparisonTable() {
    const box = document.getElementById("stock-compare-box");
    const wrap = document.getElementById("stock-compare-body");
    if (!box || !wrap) return;
    const selected = compareChecks
      .filter((c) => c.checked)
      .slice(0, 4)
      .map((c) => {
        try {
          return JSON.parse(c.dataset.stockJson);
        } catch {
          return null;
        }
      })
      .filter(Boolean);
    if (selected.length < 2) {
      box.hidden = true;
      return;
    }
    box.hidden = false;
    const metrics = [
      ["종합 체력 점수", (s) => `<strong>${s.score}점</strong>`],
      ["투자 판단", (s) => `<b class="tag ${s.tone}">${s.opinion}</b>`],
      ["1순위 유력 시나리오", (s) => s.top_scen],
      ["현재가 · 1개월 등락", (s) => `${s.price} (<span class="${s.ret1m_num >= 0 ? "gain" : "loss"}">${s.ret1m}</span>)`],
      ["향후 1개월 예상 등락폭", (s) => s.band],
      ["공시 매출 성장률", (s) => s.rev_yoy],
      ["공시 영업이익률", (s) => s.op_margin],
      ["Forward PER / PBR", (s) => `${s.per} / ${s.pbr}`],
      ["권장 행동", (s) => s.action],
    ];
    const headCols = selected.map((s) => `<th><strong>${s.ko_name}</strong><span>${s.ticker} · ${s.sector}</span></th>`).join("");
    const bodyRows = metrics
      .map(([label, fn]) => `<tr><th>${label}</th>${selected.map((s) => `<td>${fn(s)}</td>`).join("")}</tr>`)
      .join("");
    wrap.innerHTML = `<div class="table-wrap"><table><thead><tr><th>비교 항목</th>${headCols}</tr></thead><tbody>${bodyRows}</tbody></table></div>`;
  }
  compareChecks.forEach((chk) => chk.addEventListener("change", renderComparisonTable));
  document.getElementById("clear-compare")?.addEventListener("click", () => {
    compareChecks.forEach((c) => (c.checked = false));
    renderComparisonTable();
  });
  renderComparisonTable();

  // Thematic News Category & Keyword Filter
  let selectedThemeFilter = "ALL";
  function filterNewsThemes() {
    const q = (document.getElementById("news-search")?.value || "").trim().toLowerCase();
    let visibleThemes = 0;
    document.querySelectorAll(".theme-card[data-theme-id]").forEach((card) => {
      const matchTheme = selectedThemeFilter === "ALL" || card.dataset.themeId === selectedThemeFilter;
      const matchQuery = !q || card.textContent.toLowerCase().includes(q);
      const show = matchTheme && matchQuery;
      card.hidden = !show;
      if (show) visibleThemes += 1;
    });
    const counter = document.getElementById("news-visible-count");
    if (counter) counter.textContent = `${visibleThemes}개 분류 브리핑 표시 중`;
  }
  document.querySelectorAll("[data-theme-filter]").forEach((btn) => {
    btn.addEventListener("click", () => {
      selectedThemeFilter = btn.dataset.themeFilter;
      document.querySelectorAll("[data-theme-filter]").forEach((b) => b.classList.toggle("on", b === btn));
      filterNewsThemes();
    });
  });
  document.getElementById("news-search")?.addEventListener("input", filterNewsThemes);

  // Ticker Auto-Lookup
  const TEXT = { searching: "티커 조회 중...", filled: "자동입력 완료", failed: "조회 실패, 직접 입력" };
  function field(form, key) {
    return form.querySelector(`[data-autofill="${key}"]`);
  }
  function setField(form, key, value, overwrite = false) {
    const el = field(form, key);
    if (!el || value === undefined || value === null || value === "") return;
    if (overwrite || !el.value) el.value = value;
  }
  function setStatus(form, message) {
    const el = form.querySelector("[data-autofill-status]");
    if (el) el.placeholder = message;
  }
  async function fillTicker(form, overwrite = false) {
    const ticker = field(form, "ticker") || form.querySelector('[name="ticker"]');
    if (!ticker || !ticker.value.trim()) return;
    const button = form.querySelector(".lookup-button");
    if (button) button.disabled = true;
    setStatus(form, TEXT.searching);
    try {
      const response = await fetch(`/api/ticker?ticker=${encodeURIComponent(ticker.value.trim())}`);
      const info = await response.json();
      if (info.error) throw new Error(info.error);
      for (const key of ["ticker", "name", "market", "exchange", "sector", "currency", "price"]) {
        setField(form, key, info[key], overwrite || key === "ticker");
      }
      setStatus(form, `${TEXT.filled}: ${info.source || "시세 확인"}`);
    } catch {
      setStatus(form, TEXT.failed);
    } finally {
      if (button) button.disabled = false;
    }
  }
  document.querySelectorAll(".auto-ticker-form").forEach((form) => {
    const ticker = field(form, "ticker") || form.querySelector('[name="ticker"]');
    const button = form.querySelector(".lookup-button");
    if (ticker) ticker.addEventListener("change", () => fillTicker(form, false));
    if (button) button.addEventListener("click", () => fillTicker(form, true));
  });

  // Refresh Pipeline Polling
  const refreshButtons = Array.from(document.querySelectorAll(".trigger-refresh-btn"));
  let refreshTimer = null;
  function renderRefresh(data) {
    document.querySelectorAll(".js-refresh-status").forEach((el) => (el.textContent = data.status || "진행 중"));
    document.querySelectorAll(".js-refresh-step").forEach(
      (el) => (el.textContent = data.current_step || data.finished_at || "")
    );
    const pct = Math.max(0, Math.min(100, data.progress || 0));
    document.querySelectorAll(".js-refresh-bar").forEach((el) => (el.style.width = `${pct}%`));
    const list = document.getElementById("refresh-steps");
    if (list && Array.isArray(data.steps)) {
      list.innerHTML = data.steps
        .map((row) => {
          const duration = row.duration_ms
            ? row.duration_ms >= 1000
              ? ` · ${(row.duration_ms / 1000).toFixed(1)}초`
              : ` · ${row.duration_ms}ms`
            : "";
          return `<li style="padding:0.45rem 0.7rem;background:var(--panel);border:1px solid var(--line);border-radius:8px;display:flex;justify-content:space-between"><span>${row.name}</span><b>${row.status || "완료"} · ${row.count || 0}건${duration}</b></li>`;
        })
        .join("");
    }
    refreshButtons.forEach((b) => (b.disabled = !!data.running));
    if (!data.running && refreshTimer) {
      clearInterval(refreshTimer);
      refreshTimer = null;
      setTimeout(() => location.reload(), 900);
    }
  }
  async function pollRefresh() {
    try {
      const response = await fetch("/api/refresh-status", { cache: "no-store" });
      renderRefresh(await response.json());
    } catch {}
  }
  refreshButtons.forEach((btn) => {
    btn.addEventListener("click", async () => {
      refreshButtons.forEach((b) => (b.disabled = true));
      await fetch("/refresh/all", { method: "POST", headers: { Accept: "application/json" } });
      await pollRefresh();
      if (!refreshTimer) refreshTimer = setInterval(pollRefresh, 1800);
    });
  });

  // Fast 5-Second Market/Supply/Portfolio Quote Sync Button
  const quickButtons = Array.from(document.querySelectorAll(".trigger-quick-refresh-btn"));
  let quickTimer = null;
  async function pollQuickRefresh() {
    try {
      const resp = await fetch("/api/quick-status", { cache: "no-store" });
      const qd = await resp.json();
      if (qd.running) {
        document.querySelectorAll(".js-refresh-status").forEach((el) => (el.textContent = "⚡ 시세·수급 고속 갱신 중..."));
      } else if (quickTimer) {
        clearInterval(quickTimer);
        quickTimer = null;
        const sec = qd.duration_ms ? `${(qd.duration_ms / 1000).toFixed(1)}초` : "완료";
        document.querySelectorAll(".js-refresh-status").forEach((el) => (el.textContent = `⚡ 시세·수급 완료 (${sec})`));
        setTimeout(() => location.reload(), 450);
      }
    } catch {}
  }
  quickButtons.forEach((btn) => {
    btn.addEventListener("click", async () => {
      quickButtons.forEach((b) => {
        b.disabled = true;
        b.textContent = "⚡ 시세·수급 갱신 중...";
      });
      await fetch("/refresh/quick", { method: "POST", headers: { Accept: "application/json" } });
      await pollQuickRefresh();
      if (!quickTimer) quickTimer = setInterval(pollQuickRefresh, 850);
    });
  });

  document.querySelectorAll("[data-schedule-preset]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const inp = document.getElementById("schedule-times-input");
      if (inp) inp.value = btn.dataset.schedulePreset || "07:30, 12:15, 16:10, 22:00";
    });
  });

  // Help Tooltip
  const helpTooltip = document.createElement("div");
  helpTooltip.id = "help-tooltip";
  helpTooltip.setAttribute("role", "tooltip");
  document.body.appendChild(helpTooltip);
  function showHelp(target) {
    helpTooltip.textContent = target.dataset.help || target.title || "";
    const rect = target.getBoundingClientRect();
    helpTooltip.style.display = "block";
    const width = helpTooltip.offsetWidth;
    const height = helpTooltip.offsetHeight;
    const left = Math.max(12, Math.min(window.innerWidth - width - 12, rect.left + rect.width / 2 - width / 2));
    const top = rect.bottom + height + 10 < window.innerHeight ? rect.bottom + 7 : Math.max(8, rect.top - height - 7);
    helpTooltip.style.left = `${left}px`;
    helpTooltip.style.top = `${top}px`;
  }
  function hideHelp() {
    helpTooltip.style.display = "none";
  }
  document.addEventListener("pointerover", (e) => {
    const t = e.target.closest("[data-help]");
    if (t) showHelp(t);
  });
  document.addEventListener("pointerout", (e) => {
    if (e.target.closest("[data-help]")) hideHelp();
  });
  document.addEventListener("click", (e) => {
    const t = e.target.closest("[data-help]");
    if (t) {
      e.preventDefault();
      showHelp(t);
    } else {
      hideHelp();
    }
  });

  // Calculators (Position Size + 3-Step Split-Buy)
  function numeric(id) {
    return Number(String(document.getElementById(id)?.value || "").replaceAll(",", ""));
  }
  function calculatePosition() {
    if (!document.getElementById("calc-account")) return;
    const account = numeric("calc-account"),
      riskPct = numeric("calc-risk-pct"),
      entry = numeric("calc-entry"),
      stop = numeric("calc-stop"),
      fx = numeric("calc-fx"),
      maxWeight = numeric("calc-max-weight"),
      currency = document.getElementById("calc-currency").value;
    const multiplier = currency === "USD" ? fx : 1;
    const output = (id) => document.getElementById(id);
    if (!(account > 0 && riskPct > 0 && entry > 0 && stop >= 0 && entry > stop && multiplier > 0 && maxWeight > 0)) {
      output("calc-qty").textContent = "-";
      output("calc-position").textContent = "-";
      output("calc-loss").textContent = "-";
      output("calc-constraint").textContent = "진입가 > 손절가 입력";
      return;
    }
    const lossBudget = (account * riskPct) / 100;
    const lossPerShare = (entry - stop) * multiplier;
    const byLoss = Math.floor(lossBudget / lossPerShare);
    const byWeight = Math.floor((account * maxWeight) / 100 / (entry * multiplier));
    const qty = Math.max(0, Math.min(byLoss, byWeight));
    const nf = new Intl.NumberFormat("ko-KR", { maximumFractionDigits: 0 });
    output("calc-qty").textContent = `${nf.format(qty)}주`;
    output("calc-position").textContent = `${nf.format(qty * entry * multiplier)}원`;
    output("calc-loss").textContent = `${nf.format(qty * lossPerShare)}원`;
    output("calc-constraint").textContent = byLoss <= byWeight ? "손실 한도 기준" : "최대 비중 기준";
  }
  ["calc-account", "calc-risk-pct", "calc-currency", "calc-entry", "calc-stop", "calc-fx", "calc-max-weight"].forEach(
    (id) => {
      document.getElementById(id)?.addEventListener("input", calculatePosition);
      document.getElementById(id)?.addEventListener("change", calculatePosition);
    }
  );
  document.querySelectorAll("[data-preset-account]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const el = document.getElementById("calc-account");
      if (el) {
        el.value = btn.dataset.presetAccount;
        calculatePosition();
      }
    });
  });

  function calculateSplitPlan() {
    const tbody = document.getElementById("split-plan-body");
    const summaryEl = document.getElementById("split-plan-summary");
    if (!tbody || !summaryEl) return;
    const budget = numeric("split-budget");
    const price1 = numeric("split-price");
    const gapPct = numeric("split-gap");
    const mode = document.getElementById("split-mode")?.value || "equal";
    const currency = document.getElementById("split-currency")?.value || "KRW";
    const fx = currency === "USD" ? numeric("split-fx") : 1;
    if (!(budget > 0 && price1 > 0 && gapPct > 0 && gapPct < 45 && fx > 0)) {
      tbody.innerHTML = '<tr><td colspan="5">예산과 1차 기준가를 입력하면 1~3차 분할매수 표가 계산됩니다.</td></tr>';
      summaryEl.textContent = "예산과 기준 가격을 입력해 주세요.";
      return;
    }
    const ratios = mode === "pyramid" ? [0.2, 0.3, 0.5] : mode === "front" ? [0.5, 0.3, 0.2] : [0.34, 0.33, 0.33];
    const nfKrw = new Intl.NumberFormat("ko-KR", { maximumFractionDigits: 0 });
    const nfPrice = new Intl.NumberFormat("ko-KR", { maximumFractionDigits: currency === "USD" ? 2 : 0 });
    let totalShares = 0,
      totalSpentKrw = 0,
      totalSpentNative = 0;
    tbody.innerHTML = ratios
      .map((ratio, idx) => {
        const targetPrice = price1 * (1 - idx * (gapPct / 100));
        const unitKrw = targetPrice * fx;
        const qty = Math.max(0, Math.floor((budget * ratio) / unitKrw));
        const spentKrw = qty * unitKrw;
        totalShares += qty;
        totalSpentKrw += spentKrw;
        totalSpentNative += qty * targetPrice;
        const label = idx === 0 ? "1차 진입" : `${idx + 1}차 (-${(idx * gapPct).toFixed(1)}%)`;
        return `<tr>
          <td><strong>${label}</strong><span>비중 ${Math.round(ratio * 100)}%</span></td>
          <td>${nfPrice.format(targetPrice)} ${currency}</td>
          <td><strong>${nfKrw.format(qty)}주</strong></td>
          <td>${nfKrw.format(spentKrw)}원</td>
          <td>${totalShares > 0 ? nfPrice.format(totalSpentNative / totalShares) + " " + currency : "-"}</td>
        </tr>`;
      })
      .join("");
    if (totalShares > 0) {
      const avgNative = totalSpentNative / totalShares;
      const discount = ((1 - avgNative / price1) * 100).toFixed(1);
      summaryEl.innerHTML = `3차 완료 시 총 <strong>${nfKrw.format(totalShares)}주</strong> · 최종 평단가 <strong>${nfPrice.format(avgNative)} ${currency}</strong> (1차 대비 -${discount}%) · 총 투입 <strong>${nfKrw.format(totalSpentKrw)}원</strong>`;
    } else {
      summaryEl.textContent = "1주 가격보다 총 예산이 작습니다.";
    }
  }
  ["split-budget", "split-price", "split-gap", "split-mode", "split-currency", "split-fx"].forEach((id) => {
    document.getElementById(id)?.addEventListener("input", calculateSplitPlan);
    document.getElementById(id)?.addEventListener("change", calculateSplitPlan);
  });
  calculateSplitPlan();

  async function runPanelAction(button, path, label) {
    if (!button) return;
    const original = button.textContent;
    button.disabled = true;
    button.textContent = label;
    try {
      const response = await fetch(path, { method: "POST", headers: { Accept: "application/json" } });
      let data = {};
      try {
        data = await response.json();
      } catch {}
      if (!response.ok) throw new Error(data.error || "요청 실패");
      location.reload();
    } catch (error) {
      button.disabled = false;
      button.textContent = `실패: ${error.message}`;
      setTimeout(() => (button.textContent = original), 3000);
    }
  }
  document.getElementById("api-diagnostics-button")?.addEventListener("click", (e) =>
    runPanelAction(e.currentTarget, "/api/api-diagnostics/run", "연결 확인 중...")
  );
  document.getElementById("opensource-export-button")?.addEventListener("click", (e) =>
    runPanelAction(e.currentTarget, "/api/opensource/export", "CSV 생성 중...")
  );
  document.getElementById("telegram-test-button")?.addEventListener("click", async (e) => {
    const btn = e.currentTarget;
    const out = document.getElementById("telegram-test-result");
    btn.disabled = true;
    if (out) out.textContent = "발송 중...";
    try {
      const resp = await fetch("/api/alerts/test", { method: "POST", headers: { Accept: "application/json" } });
      const data = await resp.json();
      if (out) {
        out.style.color = data.ok ? "var(--good)" : "var(--warn)";
        out.textContent = data.message || data.status || "확인 필요";
      }
    } catch (err) {
      if (out) {
        out.style.color = "var(--bad)";
        out.textContent = `오류: ${err.message}`;
      }
    } finally {
      btn.disabled = false;
    }
  });

  const isStandalone = document.body.dataset.standalone === "1" || location.protocol === "file:";
  if (isStandalone) {
    document.addEventListener("submit", (e) => {
      const form = e.target.closest("form");
      if (form && String(form.method || "").toLowerCase() === "post") {
        e.preventDefault();
        alert(
          "현재 스마트폰 독립 열람판(오프라인·클라우드 모드)을 보고 계십니다.\n데이터 수집·설정 저장은 PC 서버 또는 GitHub 클라우드 자동 스케줄에서 처리되며, 스마트폰에서는 모든 전망·시나리오·뉴스 종합의견 조회와 분할매수·손실예산 계산기를 자유롭게 이용하실 수 있습니다."
        );
      }
    });
  } else {
    pollRefresh();
  }
})();
