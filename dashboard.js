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
    "temp-trend": "outlook",
    scenarios: "outlook",
    backtest: "outlook",
    drivers: "outlook",
    market: "outlook",
    sectors: "stocks",
    screener: "stocks",
    "stock-compare-box": "stocks",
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

  // Main 4-Tab Switching (Desktop Top Tabs + Mobile Bottom App Bar synced, with per-tab scroll memory)
  const tabScrollMemory = { outlook: 0, stocks: 0, action: 0, news: 0 };
  const visitedTabs = new Set();
  let activeTabName = "outlook";
  let isSwitchingTab = false;

  function getScrollTop() {
    return Math.max(
      window.scrollY || 0,
      window.pageYOffset || 0,
      document.scrollingElement ? document.scrollingElement.scrollTop : 0,
      document.documentElement ? document.documentElement.scrollTop : 0,
      document.body ? document.body.scrollTop : 0
    );
  }

  function setScrollTop(y, smooth = false) {
    const target = Math.max(0, Math.round(Number(y) || 0));
    if (smooth) {
      window.scrollTo({ top: target, behavior: "smooth" });
      if (document.body && document.body.scrollTop > 0 && document.body.scrollTo) {
        document.body.scrollTo({ top: target, behavior: "smooth" });
      }
      return;
    }
    const root = document.documentElement;
    const prevBehavior = root ? root.style.scrollBehavior : "";
    if (root) root.style.scrollBehavior = "auto";
    window.scrollTo(0, target);
    if (document.scrollingElement) document.scrollingElement.scrollTop = target;
    if (root) root.scrollTop = target;
    if (document.body) document.body.scrollTop = target;
    requestAnimationFrame(() => {
      window.scrollTo(0, target);
      if (document.scrollingElement) document.scrollingElement.scrollTop = target;
      if (root) {
        root.scrollTop = target;
        root.style.scrollBehavior = prevBehavior;
      }
      if (document.body && document.body.scrollTop !== target) {
        document.body.scrollTop = target;
      }
    });
  }

  function recordCurrentScroll() {
    if (!isSwitchingTab && VALID_TABS.includes(activeTabName)) {
      tabScrollMemory[activeTabName] = getScrollTop();
    }
  }
  window.addEventListener("scroll", recordCurrentScroll, { passive: true });
  document.addEventListener("scroll", recordCurrentScroll, { passive: true, capture: true });

  function activateTab(tabName, updateHash = true, scrollTargetId = null) {
    const chosen = VALID_TABS.includes(tabName) ? tabName : "outlook";
    const isSameTabClick = updateHash && chosen === activeTabName && !scrollTargetId && visitedTabs.has(chosen);
    if (VALID_TABS.includes(activeTabName) && activeTabName !== chosen && visitedTabs.has(activeTabName)) {
      tabScrollMemory[activeTabName] = Math.max(tabScrollMemory[activeTabName] || 0, getScrollTop());
    }
    const firstVisitToChosen = !visitedTabs.has(chosen);
    visitedTabs.add(chosen);
    isSwitchingTab = true;
    activeTabName = chosen;
    document.querySelectorAll(".tab-btn, .mobile-nav-btn[data-tab-target]").forEach((btn) => {
      const active = btn.dataset.tabTarget === chosen;
      btn.classList.toggle("active", active);
      if (btn.hasAttribute("aria-selected")) btn.setAttribute("aria-selected", active ? "true" : "false");
    });
    document.querySelectorAll(".tab-panel").forEach((panel) => {
      panel.classList.toggle("active", panel.id === `tab-${chosen}`);
    });
    safeSet(PREF_TAB, chosen);
    if (updateHash) {
      const targetHash = `#tab-${chosen}`;
      if (location.hash && location.hash !== targetHash) {
        history.pushState({ tab: chosen }, "", targetHash);
      } else {
        history.replaceState({ tab: chosen }, "", targetHash);
      }
    }
    if (scrollTargetId) {
      const el = document.getElementById(scrollTargetId);
      if (el) setTimeout(() => el.scrollIntoView({ behavior: "smooth", block: "start" }), 40);
    } else if (isSameTabClick) {
      tabScrollMemory[chosen] = 0;
      setScrollTop(0, true);
    } else if (updateHash) {
      const targetY = firstVisitToChosen ? 0 : tabScrollMemory[chosen] || 0;
      setScrollTop(targetY, false);
    }
    setTimeout(() => {
      isSwitchingTab = false;
    }, 60);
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
  document.querySelectorAll("[data-jump-id]").forEach((btn) => {
    btn.addEventListener("click", (e) => {
      e.preventDefault();
      const targetId = btn.dataset.jumpId;
      const el = targetId ? document.getElementById(targetId) : null;
      if (el) {
        if (el.tagName === "DETAILS") el.open = true;
        el.scrollIntoView({ behavior: "smooth", block: "start" });
      }
    });
  });

  window.addEventListener("hashchange", syncFromHash);
  window.addEventListener("popstate", syncFromHash);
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
          const cashK = Number(params.get("cash") || 0);
          const cashU = Number(params.get("usd") || 0);
          const accM = params.get("acc") || "실계좌";
          const nf0 = new Intl.NumberFormat("ko-KR", { maximumFractionDigits: 0 });
          const cashParts = [];
          if (cashK > 0) cashParts.push(`원화 예수금 ${nf0.format(cashK)}원`);
          if (cashU > 0) cashParts.push(`외화 $${cashU.toFixed(2)}`);
          const cashTxt = cashParts.length > 0 ? `${cashParts.join(" · ")}을 확인하여 분할매수·손실예산 계산기에 자동 반영했습니다.` : "현재 조회된 주문가능 예수금은 0원입니다.";
          pNotice.style.background = "var(--good-bg)";
          pNotice.style.border = "1.5px solid var(--good-line)";
          pNotice.style.color = "var(--good)";
          pNotice.textContent =
            cnt === "0"
              ? `✅ 한투 계좌(${accM}) 연결 성공! 현재 보유 주식은 0주이며, ${cashTxt}`
              : `✅ 한투 계좌(${accM})에서 보유주식 ${cnt}종목과 예수금 정보를 읽기 전용으로 불러왔습니다! (${cashTxt})`;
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

  // Checklist (scoped to current as_of date so prior day's 5/5 doesn't persist stale)
  function initChecklist() {
    const currentAsOf = document.documentElement.dataset.asOf || document.body.dataset.asOf || "";
    let saved = [];
    try {
      const parsed = JSON.parse(safeGet(PREF_CHECKLIST, "{}"));
      if (parsed && !Array.isArray(parsed) && parsed.date === currentAsOf && Array.isArray(parsed.items)) {
        saved = parsed.items;
      }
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
      safeSet(PREF_CHECKLIST, JSON.stringify({ date: currentAsOf, items: checkedIds }));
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

  // 36-Stock Auto-Discovery Screener Filter
  const screenerCards = Array.from(document.querySelectorAll(".screener-card[data-sc-market]"));
  function applyScreenerFilter(mode) {
    let shown = 0;
    screenerCards.forEach((card) => {
      const mkt = card.dataset.scMarket || "";
      const cat = card.dataset.scCat || "";
      let match = true;
      if (mode === "KR") match = mkt === "Korea";
      else if (mode === "US") match = mkt === "US";
      else if (mode === "LEAD") match = cat.includes("주도주") || cat.includes("추세 회복");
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
    const metricVal = (card) => {
      const raw = card.dataset[sortBy];
      if (raw === undefined || raw === null || raw === "") return -999999;
      const num = Number(raw);
      return Number.isFinite(num) ? num : -999999;
    };
    const sorted = [...stockCards].sort((a, b) => metricVal(b) - metricVal(a));
    let visibleCount = 0;
    sorted.forEach((card) => {
      const matchMarket =
        marketFilter === "ALL" ||
        (marketFilter === "KR" && card.dataset.market === "Korea") ||
        (marketFilter === "US" && card.dataset.market !== "Korea");
      const matchQuery = !query || (card.dataset.search || "").toLowerCase().includes(query);
      const show = matchMarket && matchQuery;
      card.hidden = !show;
      if (show) visibleCount += 1;
      grid.appendChild(card);
    });
    const emptyGuide = document.getElementById("stock-empty-guide");
    if (emptyGuide) emptyGuide.hidden = visibleCount > 0 || stockCards.length === 0;
  }
  document.getElementById("stock-reset-filter")?.addEventListener("click", () => {
    marketFilter = "ALL";
    const inp = document.getElementById("stock-search");
    if (inp) inp.value = "";
    document.querySelectorAll("[data-stock-filter]").forEach((b) =>
      b.classList.toggle("on", b.dataset.stockFilter === "ALL")
    );
    applyStockFilterAndSort();
  });

  const MAX_REC_AGE_MS = 84 * 3600 * 1000;
  function evaluateRecommendationGateState(updatedIso, decisionReady, nowMs, expiresIso, decisionMode) {
    if (decisionReady !== true) return { valid: false, reason: "판단 보류" };
    if (decisionMode !== undefined && decisionMode !== "" && decisionMode !== "full" && decisionMode !== "limited") {
      return { valid: false, reason: "판단 보류 (허용 모드 외)" };
    }
    const raw = typeof updatedIso === "string" ? updatedIso.trim() : "";
    if (!raw) return { valid: false, reason: "판단 보류 (생성 시각 누락)" };
    const ts = Date.parse(raw);
    if (!Number.isFinite(ts)) return { valid: false, reason: "판단 보류 (시각 파싱 오류)" };
    const now = Number.isFinite(nowMs) ? nowMs : Date.now();
    if (expiresIso !== undefined && expiresIso !== null && String(expiresIso).trim() !== "") {
      const expTs = Date.parse(String(expiresIso).trim());
      if (!Number.isFinite(expTs) || now > expTs) return { valid: false, reason: "판단 보류 (기한 만료)" };
    }
    const ageMs = now - ts;
    if (ageMs < 0) return { valid: false, reason: "판단 보류 (미래 시각 오류)" };
    if (ageMs > 84 * 3600 * 1000) return { valid: false, reason: "판단 보류 (기한 만료)" };
    return { valid: true, reason: "" };
  }

  function currentRecommendationGate() {
    const root = document.documentElement;
    const updatedIso = root.getAttribute("data-updated-at") || "";
    const expiresIso = root.getAttribute("data-expires-at") || "";
    const decisionMode = root.getAttribute("data-decision-mode") || "";
    const decisionReady = root.getAttribute("data-decision-ready") === "1";
    return evaluateRecommendationGateState(updatedIso, decisionReady, Date.now(), expiresIso, decisionMode);
  }

  const compareChecks = Array.from(document.querySelectorAll(".compare-check"));
  function renderComparisonTable() {
    const box = document.getElementById("stock-compare-box");
    const wrap = document.getElementById("stock-compare-body");
    const limitHint = document.getElementById("compare-limit-hint");
    if (!box || !wrap) return;
    const checkedBoxes = compareChecks.filter((c) => c.checked);
    const atLimit = checkedBoxes.length >= 4;
    compareChecks.forEach((chk) => {
      chk.disabled = !chk.checked && atLimit;
      const lbl = chk.closest("label");
      if (lbl) lbl.style.opacity = chk.disabled ? "0.48" : "1";
    });
    if (limitHint) limitHint.hidden = !atLimit;
    const selected = checkedBoxes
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
    const recOk = currentRecommendationGate().valid;
    const metrics = [
      ["기업 체력 점수", (s) => `<strong>${s.score}점</strong>`],
      ["투자 판단", (s) => (recOk ? `<b class="tag ${s.tone}">${s.opinion}</b>` : `<b class="tag caution">판단 보류</b>`)],
      ["1순위 시나리오 비중", (s) => s.top_scen],
      ["현재가 · 21거래일 등락", (s) => `${s.price} (<span class="${s.ret1m_num >= 0 ? "gain" : "loss"}">${s.ret1m}</span>)`],
      ["향후 1개월 예상 등락폭", (s) => s.band],
      ["공시 매출 성장률(YoY)", (s) => s.rev_yoy],
      ["공시 영업이익률", (s) => s.op_margin],
      ["PER / PBR", (s) => `${s.per} / ${s.pbr}`],
      ["권장 행동", (s) => (recOk ? s.action : "판단 보류 (기한 만료·검증 대기)")],
    ];
    const headCols = selected.map((s) => `<th><strong>${s.ko_name}</strong><span>${s.ticker} · ${s.sector}</span></th>`).join("");
    const bodyRows = metrics
      .map(([label, fn]) => `<tr><th>${label}</th>${selected.map((s) => `<td>${fn(s)}</td>`).join("")}</tr>`)
      .join("");
    wrap.innerHTML = `<div class="table-wrap"><table><thead><tr><th>비교 항목</th>${headCols}</tr></thead><tbody>${bodyRows}</tbody></table></div>`;
  }
  function clearAllCompare() {
    compareChecks.forEach((c) => {
      c.checked = false;
      c.disabled = false;
    });
    renderComparisonTable();
  }
  compareChecks.forEach((chk) => chk.addEventListener("change", renderComparisonTable));
  document.getElementById("clear-compare")?.addEventListener("click", clearAllCompare);
  document.getElementById("clear-compare-inline")?.addEventListener("click", clearAllCompare);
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
    const emptyBox = document.getElementById("news-empty-guide");
    if (emptyBox) emptyBox.hidden = visibleThemes > 0;
  }
  document.getElementById("news-reset-filter")?.addEventListener("click", () => {
    selectedThemeFilter = "ALL";
    const inp = document.getElementById("news-search");
    if (inp) inp.value = "";
    document.querySelectorAll("[data-theme-filter]").forEach((b) =>
      b.classList.toggle("on", b.dataset.themeFilter === "ALL")
    );
    filterNewsThemes();
  });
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
      if (inp) inp.value = btn.dataset.schedulePreset || "00:30, 03:30, 07:30, 09:25, 12:15, 16:10";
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

  // Calculators (Position Size + 3-Step Split-Buy with direct String-to-BigInt parsing & zero float drift)
  function parseScaledBigInt(id, maxDecimals, targetDecimals) {
    const rawOrig = String(document.getElementById(id)?.value ?? "").trim();
    if (rawOrig === "") return { ok: false, empty: true, reason: "empty", maxDecimals, value: 0n };
    if (rawOrig.includes(",")) {
      if (!/^\d{1,3}(?:,\d{3})+(?:\.\d+)?$/.test(rawOrig)) {
        return { ok: false, empty: false, reason: "comma", maxDecimals, value: 0n };
      }
    }
    const cleaned = rawOrig.replace(/,/g, "");
    if (!/^\d+(?:\.\d+)?$/.test(cleaned)) {
      return { ok: false, empty: false, reason: "format", maxDecimals, value: 0n };
    }
    const parts = cleaned.split(".");
    const intPart = parts[0].replace(/^0+(?=\d)/, "");
    const fracPart = parts[1] || "";
    if (intPart.length > 15) {
      return { ok: false, empty: false, reason: "range", maxDecimals, value: 0n };
    }
    if (fracPart.length > maxDecimals) {
      return { ok: false, empty: false, reason: "decimals", maxDecimals, value: 0n };
    }
    const paddedFrac = fracPart.padEnd(targetDecimals, "0").slice(0, targetDecimals);
    const combined = (intPart + paddedFrac).replace(/^0+(?=\d)/, "") || "0";
    const bigVal = BigInt(combined);
    const maxAllowed = 100000000000000n * 10n ** BigInt(targetDecimals);
    if (bigVal > maxAllowed) {
      return { ok: false, empty: false, reason: "range", maxDecimals, value: 0n };
    }
    return { ok: true, empty: false, reason: "", maxDecimals, value: bigVal };
  }

  function describeCalcParseError(parsed, fieldLabel) {
    if (parsed.reason === "comma") return `${fieldLabel}: 천 단위 쉼표(,) 구분 형식이 잘못되었습니다`;
    if (parsed.reason === "decimals") {
      return parsed.maxDecimals === 0
        ? `${fieldLabel}: 원화(KRW)는 소수점 없는 정수로 입력해 주세요`
        : `${fieldLabel}: 소수 ${parsed.maxDecimals}자리까지만 입력 가능합니다`;
    }
    if (parsed.reason === "range") return `${fieldLabel}: 허용 입력 범위를 초과했습니다`;
    return `${fieldLabel}을(를) 양수 숫자로 입력해 주세요`;
  }

  function formatScaledMinorPrice(minorVal, scaleDigits, nfInt) {
    if (scaleDigits <= 0) return nfInt.format(minorVal);
    const base = 10n ** BigInt(scaleDigits);
    const whole = minorVal / base;
    const rem = minorVal % base;
    let frac = rem.toString().padStart(scaleDigits, "0");
    if (scaleDigits > 2) {
      frac = frac.replace(/0+$/, "");
      if (frac.length < 2) frac = frac.padEnd(2, "0");
    }
    return `${nfInt.format(whole)}.${frac}`;
  }

  function formatBpsPct(bpsBig) {
    const whole = bpsBig / 100n;
    const frac2 = (bpsBig % 100n).toString().padStart(2, "0");
    const trimmed = frac2.endsWith("0") ? frac2.slice(0, 1) : frac2;
    return `${whole}.${trimmed}`;
  }

  function syncFxInputState(currencySelectId, fxInputId) {
    const curEl = document.getElementById(currencySelectId);
    const fxEl = document.getElementById(fxInputId);
    if (!curEl || !fxEl) return;
    const isUsd = curEl.value === "USD";
    fxEl.disabled = !isUsd;
    fxEl.style.opacity = isUsd ? "1" : "0.52";
    fxEl.title = isUsd ? "적용 원/달러 환율" : "원화(KRW) 계산 시에는 환율이 적용되지 않습니다";
  }

  function calculatePosition() {
    if (!document.getElementById("calc-account")) return;
    syncFxInputState("calc-currency", "calc-fx");
    const currency = document.getElementById("calc-currency")?.value || "KRW";
    const isUsd = currency === "USD";
    const priceScaleDigits = isUsd ? 4 : 0;
    const priceScale = 10n ** BigInt(priceScaleDigits);
    const output = (id) => document.getElementById(id);
    const clearOut = (reason) => {
      output("calc-qty").textContent = "-";
      output("calc-position").textContent = "-";
      output("calc-loss").textContent = "-";
      output("calc-constraint").textContent = reason;
    };

    try {
      const account = parseScaledBigInt("calc-account", 0, 0);
      const riskPct = parseScaledBigInt("calc-risk-pct", 4, 4); // 100% = 1,000,000n
      const maxWeight = parseScaledBigInt("calc-max-weight", 4, 4);
      const fx = isUsd ? parseScaledBigInt("calc-fx", 4, 4) : { ok: true, empty: false, reason: "", maxDecimals: 0, value: 10000n };
      const entry = parseScaledBigInt("calc-entry", priceScaleDigits, priceScaleDigits);
      const stop = parseScaledBigInt("calc-stop", priceScaleDigits, priceScaleDigits);

      if (!account.ok || account.value <= 0n) return clearOut(account.ok ? "계좌 평가액을 양수로 입력" : describeCalcParseError(account, "계좌 평가액"));
      if (!riskPct.ok || riskPct.value <= 0n || riskPct.value > 1000000n) {
        return clearOut(riskPct.ok ? "손실 한도는 0 초과 ~ 100% 이하" : describeCalcParseError(riskPct, "손실 한도"));
      }
      if (!maxWeight.ok || maxWeight.value <= 0n || maxWeight.value > 1000000n) {
        return clearOut(maxWeight.ok ? "최대 비중은 0 초과 ~ 100% 이하" : describeCalcParseError(maxWeight, "최대 비중"));
      }
      if (isUsd && (!fx.ok || fx.value <= 0n)) {
        return clearOut(fx.ok ? "USD 환율을 0보다 크게 입력" : describeCalcParseError(fx, "USD 환율"));
      }
      if (entry.empty && stop.empty) return clearOut("진입가·손절가 입력 대기");
      if (!entry.ok || entry.value <= 0n) return clearOut(entry.ok ? "매수 진입가를 양수로 입력" : describeCalcParseError(entry, "매수 진입가"));
      if (!stop.ok || stop.value <= 0n) return clearOut(stop.ok ? "예상 손절가를 0보다 크게 입력" : describeCalcParseError(stop, "예상 손절가"));
      if (stop.value >= entry.value) return clearOut("진입가보다 낮은 손절가 입력");

      const diffMinor = entry.value - stop.value;
      const denomScale = priceScale * 10000n;
      const lossDenom = 1000000n * diffMinor * fx.value;
      const weightDenom = 1000000n * entry.value * fx.value;
      if (lossDenom <= 0n || weightDenom <= 0n || denomScale <= 0n) {
        return clearOut("계산 분모가 0 이하입니다 (환율·가격 확인)");
      }

      const byLoss = (account.value * riskPct.value * denomScale) / lossDenom;
      const byWeight = (account.value * maxWeight.value * denomScale) / weightDenom;
      const rawQty = byLoss <= byWeight ? byLoss : byWeight;
      const qtyBig = rawQty < 0n ? 0n : rawQty;
      const posWonBig = (qtyBig * entry.value * fx.value + denomScale / 2n) / denomScale;
      const lossWonBig = (qtyBig * diffMinor * fx.value + denomScale / 2n) / denomScale;

      const nf = new Intl.NumberFormat("ko-KR", { maximumFractionDigits: 0 });
      output("calc-qty").textContent = `${nf.format(qtyBig)}주`;
      output("calc-position").textContent = `${nf.format(posWonBig)}원`;
      output("calc-loss").textContent = `${nf.format(lossWonBig)}원`;
      if (qtyBig === 0n) {
        output("calc-constraint").textContent =
          byLoss === 0n ? "손실예산이 1주당 손실폭보다 작음" : "최대 비중 한도가 1주 금액보다 작음";
      } else {
        output("calc-constraint").textContent = byLoss <= byWeight ? "손실 한도 기준" : "최대 비중 기준";
      }
    } catch {
      clearOut("입력값 형식을 다시 확인해 주세요");
    }
  }
  let lastCalcCurrency = document.getElementById("calc-currency")?.value || "KRW";
  document.getElementById("calc-currency")?.addEventListener("change", () => {
    const nextCur = document.getElementById("calc-currency")?.value || "KRW";
    if (nextCur !== lastCalcCurrency) {
      lastCalcCurrency = nextCur;
      const entryEl = document.getElementById("calc-entry");
      const stopEl = document.getElementById("calc-stop");
      if (entryEl) {
        entryEl.value = "";
        entryEl.placeholder = nextCur === "USD" ? "예: 185.50 (소수 4자리까지)" : "예: 80000 (원화 정수)";
      }
      if (stopEl) {
        stopEl.value = "";
        stopEl.placeholder = nextCur === "USD" ? "예: 172.00 (소수 4자리까지)" : "예: 74000 (원화 정수)";
      }
    }
  });
  ["calc-account", "calc-risk-pct", "calc-currency", "calc-entry", "calc-stop", "calc-fx", "calc-max-weight"].forEach(
    (id) => {
      document.getElementById(id)?.addEventListener("input", calculatePosition);
      document.getElementById(id)?.addEventListener("change", calculatePosition);
    }
  );
  calculatePosition();
  document.querySelectorAll("[data-preset-account]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const el = document.getElementById("calc-account");
      if (el) {
        el.value = btn.dataset.presetAccount;
        calculatePosition();
      }
    });
  });
  document.querySelectorAll("[data-preset-split]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const el = document.getElementById("split-budget");
      if (el) {
        el.value = btn.dataset.presetSplit;
        calculateSplitPlan();
      }
    });
  });

  function calculateSplitPlan() {
    const tbody = document.getElementById("split-plan-body");
    const summaryEl = document.getElementById("split-plan-summary");
    if (!tbody || !summaryEl) return;
    syncFxInputState("split-currency", "split-fx");
    const mode = document.getElementById("split-mode")?.value || "equal";
    const currency = document.getElementById("split-currency")?.value || "KRW";
    const isUsd = currency === "USD";
    const priceScaleDigits = isUsd ? 4 : 0;
    const priceScale = 10n ** BigInt(priceScaleDigits);
    const denomScale = priceScale * 10000n;

    const failSplit = (msg) => {
      tbody.innerHTML = `<tr><td colspan="5">${msg}</td></tr>`;
      summaryEl.textContent = msg;
    };

    try {
      const budgetObj = parseScaledBigInt("split-budget", 0, 0);
      const priceObj = parseScaledBigInt("split-price", priceScaleDigits, priceScaleDigits);
      const gapObj = parseScaledBigInt("split-gap", 2, 2); // 1% = 100n, 45% = 4500n
      const fxObj = isUsd ? parseScaledBigInt("split-fx", 4, 4) : { ok: true, empty: false, reason: "", maxDecimals: 0, value: 10000n };

      if (!budgetObj.ok || budgetObj.value <= 0n) return failSplit(budgetObj.ok ? "총 예산을 양수로 입력해 주세요." : describeCalcParseError(budgetObj, "총 예산"));
      if (priceObj.empty) return failSplit(`1차 매수 기준가를 ${isUsd ? "달러(USD, 소수 4자리까지)" : "원화(KRW, 정수)"} 단위로 입력해 주세요.`);
      if (!priceObj.ok || priceObj.value <= 0n) return failSplit(priceObj.ok ? "1차 기준 가격을 양수로 입력해 주세요." : describeCalcParseError(priceObj, "1차 기준가"));
      if (!gapObj.ok || gapObj.value <= 0n || gapObj.value >= 4500n) {
        return failSplit(gapObj.ok ? "하락 간격은 0% 초과 ~ 45% 미만으로 입력해 주세요." : describeCalcParseError(gapObj, "하락 간격"));
      }
      if (isUsd && (!fxObj.ok || fxObj.value <= 0n)) {
        return failSplit(fxObj.ok ? "USD 환율을 0보다 크게 입력해 주세요." : describeCalcParseError(fxObj, "USD 환율"));
      }

      const budgetWon = budgetObj.value;
      const price1Minor = priceObj.value < 1n ? 1n : priceObj.value;
      const gapBps = gapObj.value;
      const fxScaled = fxObj.value;
      const ratioPcts = mode === "pyramid" ? [20n, 30n, 50n] : mode === "front" ? [50n, 30n, 20n] : [34n, 33n, 33n];
      const nfKrw = new Intl.NumberFormat("ko-KR", { maximumFractionDigits: 0 });

      let totalShares = 0n;
      let totalSpentKrw = 0n;
      let totalSpentMinor = 0n;

      tbody.innerHTML = ratioPcts
        .map((pctBig, idx) => {
          const keepBps = 10000n - BigInt(idx) * gapBps;
          const rawTargetMinor = (price1Minor * keepBps + 5000n) / 10000n;
          const targetMinor = rawTargetMinor < 1n ? 1n : rawTargetMinor;
          const unitCostScaled = targetMinor * fxScaled;
          const trancheWon = (budgetWon * pctBig) / 100n;
          const qtyBig = unitCostScaled > 0n ? (trancheWon * denomScale) / unitCostScaled : 0n;
          const spentMinor = qtyBig * targetMinor;
          const spentKrw = (spentMinor * fxScaled + denomScale / 2n) / denomScale;
          totalShares += qtyBig;
          totalSpentKrw += spentKrw;
          totalSpentMinor += spentMinor;

          const cfgDropBps = BigInt(idx) * gapBps;
          const cfgDropStr = formatBpsPct(cfgDropBps);
          const dropMinor = price1Minor > targetMinor ? price1Minor - targetMinor : 0n;
          const actualDropBps = (dropMinor * 10000n + price1Minor / 2n) / price1Minor;
          const actualDropStr = `${actualDropBps / 100n}.${(actualDropBps % 100n).toString().padStart(2, "0")}`;
          const label = idx === 0 ? "1차 진입" : `${idx + 1}차 (-${cfgDropStr}%)`;
          const subMeta = idx === 0 ? `비중 ${pctBig.toString()}%` : `비중 ${pctBig.toString()}% · 실제 -${actualDropStr}%`;
          const avgMinorNow = totalShares > 0n ? (totalSpentMinor + totalShares / 2n) / totalShares : 0n;
          return `<tr>
          <td><strong>${label}</strong><span>${subMeta}</span></td>
          <td>${formatScaledMinorPrice(targetMinor, priceScaleDigits, nfKrw)} ${currency}</td>
          <td><strong>${nfKrw.format(qtyBig)}주</strong></td>
          <td>${nfKrw.format(spentKrw)}원</td>
          <td>${totalShares > 0n ? formatScaledMinorPrice(avgMinorNow, priceScaleDigits, nfKrw) + " " + currency : "-"}</td>
        </tr>`;
        })
        .join("");

      if (totalShares > 0n) {
        const avgMinorFinal = (totalSpentMinor + totalShares / 2n) / totalShares;
        const discDenom = totalShares * price1Minor;
        const savedNumer = discDenom > totalSpentMinor ? discDenom - totalSpentMinor : 0n;
        const discTenths = discDenom > 0n ? (savedNumer * 1000n + discDenom / 2n) / discDenom : 0n;
        const discountStr = `${discTenths / 10n}.${discTenths % 10n}`;
        const remKrw = budgetWon > totalSpentKrw ? budgetWon - totalSpentKrw : 0n;
        const avgFormatted = formatScaledMinorPrice(avgMinorFinal, priceScaleDigits, nfKrw);
        summaryEl.innerHTML = `3차 완료 시 총 <strong>${nfKrw.format(totalShares)}주</strong> · 최종 평단가 <strong>${avgFormatted} ${currency}</strong> (1차 대비 -${discountStr}%) · 총 투입 <strong>${nfKrw.format(totalSpentKrw)}원</strong> · 미사용 예비 현금 <strong>${nfKrw.format(remKrw)}원</strong>`;
      } else {
        const oneShareKrw = (price1Minor * fxScaled + denomScale / 2n) / denomScale;
        if (budgetWon >= oneShareKrw) {
          const maxRatio = mode === "equal" ? 34n : 50n;
          const maxTranche = (budgetWon * maxRatio) / 100n;
          summaryEl.textContent = `회차별 배정 예산(최대 ${nfKrw.format(maxTranche)}원)이 1주 가격(${nfKrw.format(oneShareKrw)}원)보다 작아 3회 분할이 불가합니다. 총 예산을 늘리거나 1회 매수를 검토하세요.`;
        } else {
          summaryEl.textContent = `총 예산이 1주 매수 금액(${nfKrw.format(oneShareKrw)}원)보다 작습니다.`;
        }
      }
    } catch {
      failSplit("양수 예산·1차 기준가(및 USD 환율)를 올바른 숫자로 입력해 주세요.");
    }
  }
  let lastSplitCurrency = document.getElementById("split-currency")?.value || "KRW";
  document.getElementById("split-currency")?.addEventListener("change", () => {
    const nextCur = document.getElementById("split-currency")?.value || "KRW";
    if (nextCur !== lastSplitCurrency) {
      lastSplitCurrency = nextCur;
      const priceEl = document.getElementById("split-price");
      if (priceEl) {
        priceEl.value = "";
        priceEl.placeholder = nextCur === "USD" ? "예: 185.50 (소수 4자리까지)" : "예: 75000 (원화 정수)";
      }
    }
  });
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
  document.getElementById("cloud-sync-button")?.addEventListener("click", (e) =>
    runPanelAction(e.currentTarget, "/api/cloud/sync", "스마트폰 동기화 중...")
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

  // Interactive Historical Market Temperature Trend Chart (1M / 3M / 6M / 1Y / 3Y / 10Y)
  function initMarketTempChart() {
    const jsonEl = document.getElementById("market-temp-json");
    const stageEl = document.getElementById("temp-chart-stage");
    const inspectorEl = document.getElementById("temp-chart-inspector");
    if (!jsonEl || !stageEl) return;

    let payload = null;
    try {
      payload = JSON.parse(jsonEl.textContent || "{}");
    } catch {
      return;
    }
    const daily = Array.isArray(payload.daily) ? payload.daily : [];
    const weekly = Array.isArray(payload.weekly) ? payload.weekly : [];
    const milestones = Array.isArray(payload.milestones) ? payload.milestones : [];
    if (daily.length < 2 && weekly.length < 2) return;

    let currentPeriod = "1Y";
    let currentOverlay = "sp";

    const PERIOD_META = {
      "1M": { src: "daily", count: 22, label: "최근 1개월" },
      "3M": { src: "daily", count: 65, label: "최근 3개월" },
      "6M": { src: "daily", count: 130, label: "최근 6개월" },
      "1Y": { src: "daily", count: 252, label: "최근 1년" },
      "3Y": { src: "weekly", count: 156, label: "최근 3년" },
      "10Y": { src: "weekly", count: 9999, label: "과거 10년 전체" },
    };

    const nf1 = new Intl.NumberFormat("ko-KR", { minimumFractionDigits: 1, maximumFractionDigits: 1 });
    const nf0 = new Intl.NumberFormat("ko-KR", { maximumFractionDigits: 0 });

    function regimeInfo(sc) {
      if (sc >= 60) return { name: "우호 구간", color: "#047857", dot: "#10b981", emoji: "🟢" };
      if (sc >= 48) return { name: "중립·선별 구간", color: "#b45309", dot: "#f59e0b", emoji: "🟡" };
      return { name: "방어·경계 구간", color: "#be123c", dot: "#f43f5e", emoji: "🔴" };
    }

    function escHtml(s) {
      return String(s || "")
        .replace(/&/g, "&amp;")
        .replace(/</g, "&lt;")
        .replace(/>/g, "&gt;")
        .replace(/"/g, "&quot;");
    }

    function parseValidScore(rawVal) {
      if (rawVal === null || rawVal === undefined || rawVal === "") return null;
      if (typeof rawVal === "boolean") return null;
      const str = String(rawVal).trim();
      if (str === "") return null;
      const num = Number(str);
      return Number.isFinite(num) ? num : null;
    }

    function updateInspector(pt, isLatest) {
      if (!inspectorEl || !pt) return;
      const sc = parseValidScore(pt.s);
      const srcBadge = pt.live === 1 ? "실측 저장 온도" : "6종 대용치 재구성";
      const tagText = isLatest ? `현재 (${escHtml(pt.d)} · ${srcBadge})` : `과거 시점 (${escHtml(pt.d)} · ${srcBadge})`;
      const spTxt = pt.sp ? nf1.format(pt.sp) : "-";
      const ksTxt = pt.ks ? nf1.format(pt.ks) : "-";
      const y10Txt = pt.y10 ? Number(pt.y10).toFixed(2) + "%" : "-";
      const vixTxt = pt.vix ? nf1.format(pt.vix) : "-";
      const fxTxt = pt.fx ? nf0.format(pt.fx) + "원" : "-";
      if (sc === null) {
        inspectorEl.innerHTML =
          `<span>📍 <strong>${tagText}</strong> · 시장 온도 <strong>미산출</strong></span>` +
          `<span>🇺🇸 S&amp;P500 <b>${spTxt}</b> · 🇰🇷 코스피 <b>${ksTxt}</b> · 미10년금리 <b>${y10Txt}</b> · VIX <b>${vixTxt}</b> · 환율 <b>${fxTxt}</b></span>`;
        return;
      }
      const rg = regimeInfo(sc);
      inspectorEl.innerHTML =
        `<span>📍 <strong>${tagText}</strong> · 시장 온도 <strong style="color:${rg.color}">${rg.emoji} ${sc.toFixed(1)}점 (${rg.name})</strong></span>` +
        `<span>🇺🇸 S&amp;P500 <b>${spTxt}</b> · 🇰🇷 코스피 <b>${ksTxt}</b> · 미10년금리 <b>${y10Txt}</b> · VIX <b>${vixTxt}</b> · 환율 <b>${fxTxt}</b></span>`;
    }

    function renderChart() {
      const meta = PERIOD_META[currentPeriod] || PERIOD_META["1Y"];
      const base = meta.src === "weekly" && weekly.length >= 2 ? weekly : daily;
      const sliceRows = base.slice(-meta.count);
      if (sliceRows.length === 0) return;

      const titleRange = document.getElementById("temp-range-kpi-title");
      const valRange = document.getElementById("temp-range-kpi-val");
      const subRange = document.getElementById("temp-range-kpi-sub");
      const titleZone = document.getElementById("temp-zone-kpi-title");
      const barZone = document.getElementById("temp-zone-mini-bar");
      const subZone = document.getElementById("temp-zone-kpi-sub");
      if (titleRange) titleRange.textContent = `${meta.label} 온도 범위`;
      if (titleZone) titleZone.textContent = `${meta.label} 구간별 체류 비중`;

      const rows = sliceRows.filter((r) => parseValidScore(r.s) !== null);
      if (rows.length === 0) {
        if (valRange) valRange.textContent = "미산출";
        if (subRange) subRange.textContent = "유효한 시장 온도 데이터가 없습니다";
        if (barZone) barZone.innerHTML = "";
        if (subZone) subZone.textContent = "데이터 미산출";
        stageEl.innerHTML = '<p style="color:var(--muted);padding:1.2rem 0">시장 온도 미산출 (유효 시계열 데이터 없음)</p>';
        if (inspectorEl) inspectorEl.innerHTML = "<span>📍 <strong>시장 온도 미산출</strong> · 유효 시계열 데이터가 없습니다.</span>";
        return;
      }

      const scores = rows.map((r) => parseValidScore(r.s));
      const curVal = scores[scores.length - 1];
      const minVal = Math.min(...scores);
      const maxVal = Math.max(...scores);
      const avgVal = scores.reduce((a, b) => a + b, 0) / scores.length;
      const diffAvg = curVal - avgVal;

      const bullCnt = scores.filter((v) => v >= 60).length;
      const defCnt = scores.filter((v) => v < 48).length;
      const bullPct = Math.round((bullCnt / scores.length) * 100);
      const defPct = Math.round((defCnt / scores.length) * 100);
      const neuPct = Math.max(0, 100 - bullPct - defPct);

      if (valRange) valRange.textContent = `${minVal.toFixed(1)}점 ~ ${maxVal.toFixed(1)}점`;
      if (subRange) {
        const signStr = diffAvg > 0 ? `+${diffAvg.toFixed(1)}점` : `${diffAvg.toFixed(1)}점`;
        subRange.innerHTML = `기간 평균 <b>${avgVal.toFixed(1)}점</b> · 현재 평균 대비 ${signStr}`;
      }
      if (barZone) {
        barZone.innerHTML =
          `<i style="width:${bullPct}%;background:#10b981"></i>` +
          `<i style="width:${neuPct}%;background:#f59e0b"></i>` +
          `<i style="width:${defPct}%;background:#f43f5e"></i>`;
      }
      if (subZone) {
        subZone.textContent = `🟢 우호 ${bullPct}% · 🟡 중립 ${neuPct}% · 🔴 방어 ${defPct}%`;
      }

      const legOverlay = document.getElementById("temp-overlay-legend");
      if (legOverlay) {
        if (currentOverlay === "none") {
          legOverlay.hidden = true;
        } else {
          legOverlay.hidden = false;
          const firstIdxVal = Number(rows[0][currentOverlay] || 0);
          const lastIdxVal = Number(rows[rows.length - 1][currentOverlay] || 0);
          const chgPct = firstIdxVal > 0 ? (((lastIdxVal / firstIdxVal) - 1) * 100).toFixed(1) : "0.0";
          const chgStr = Number(chgPct) >= 0 ? `+${chgPct}%` : `${chgPct}%`;
          const idxName = currentOverlay === "ks" ? "코스피 지수" : "S&P 500 지수";
          legOverlay.innerHTML = `<i class="leg-line idx"></i> ${idxName} 비교선 (${meta.label} ${chgStr})`;
        }
      }

      if (rows.length < 2) {
        updateInspector(rows[0], true);
        stageEl.innerHTML = `<p style="color:var(--muted);padding:1.2rem 0">단일 관측점 (${escHtml(rows[0].d)}: ${curVal.toFixed(1)}점)</p>`;
        return;
      }

      const W = 860, H = 276, padL = 42, padR = 58, padT = 20, padB = 32;
      const plotW = W - padL - padR;
      const plotH = H - padT - padB;
      const yMin = minVal < 15 ? 0 : 15, yMax = Math.max(90, Math.ceil(maxVal));
      const xOf = (i) => +(padL + (plotW * i) / Math.max(1, rows.length - 1)).toFixed(1);
      const yOf = (sc) => {
        const c = Math.max(yMin, Math.min(yMax, sc));
        return +(padT + plotH * (1 - (c - yMin) / (yMax - yMin))).toFixed(1);
      };

      const y60 = yOf(60), y50 = yOf(50), y48 = yOf(48), yBot = +(padT + plotH).toFixed(1);
      const pts = rows.map((r, i) => ({ x: xOf(i), y: yOf(scores[i]), r, sc: scores[i], i }));
      const poly = pts.map((p) => `${p.x},${p.y}`).join(" ");
      const area = `${pts[0].x},${yBot} ${poly} ${pts[pts.length - 1].x},${yBot}`;

      const maWin = Math.min(12, Math.max(3, Math.floor(rows.length / 12)));
      const maPoly = pts
        .map((p, i) => {
          const sIdx = Math.max(0, i - maWin + 1);
          let sum = 0;
          for (let k = sIdx; k <= i; k++) sum += scores[k];
          return `${p.x},${yOf(sum / (i - sIdx + 1))}`;
        })
        .join(" ");

      let overlayLine = "";
      if (currentOverlay === "sp" || currentOverlay === "ks") {
        const vals = rows.map((r) => Number(r[currentOverlay] || 0));
        if (vals.every((v) => v > 0)) {
          const lo = Math.min(...vals), hi = Math.max(...vals);
          const span = hi - lo || 1;
          const oPts = vals
            .map((v, i) => {
              const oy = +(padT + 16 + (plotH - 32) * (1 - (v - lo) / span)).toFixed(1);
              return `${xOf(i)},${oy}`;
            })
            .join(" ");
          overlayLine = `<polyline points="${oPts}" fill="none" stroke="#64748b" stroke-opacity="0.58" stroke-width="1.6" stroke-dasharray="4 3"/>`;
        }
      }

      // Peak & Trough markers + Historical Milestones on 3Y / 10Y
      let minIdx = 0, maxIdx = 0;
      scores.forEach((v, i) => {
        if (v < scores[minIdx]) minIdx = i;
        if (v > scores[maxIdx]) maxIdx = i;
      });
      let annotations = "";
      if (rows.length >= 15) {
        const pMin = pts[minIdx], pMax = pts[maxIdx];
        const minAnchor = pMin.x < 120 ? "start" : pMin.x > W - 130 ? "end" : "middle";
        const maxAnchor = pMax.x < 120 ? "start" : pMax.x > W - 130 ? "end" : "middle";
        annotations +=
          `<circle cx="${pMin.x}" cy="${pMin.y}" r="3.4" fill="#e11d48"/>` +
          `<text x="${pMin.x}" y="${Math.min(yBot - 3, pMin.y + 13)}" font-size="10" font-weight="700" fill="#be123c" text-anchor="${minAnchor}">최저 ${scores[minIdx].toFixed(1)}점</text>` +
          `<circle cx="${pMax.x}" cy="${pMax.y}" r="3.4" fill="#047857"/>` +
          `<text x="${pMax.x}" y="${Math.max(padT + 11, pMax.y - 7)}" font-size="10" font-weight="700" fill="#047857" text-anchor="${maxAnchor}">최고 ${scores[maxIdx].toFixed(1)}점</text>`;
      }

      if (meta.src === "weekly") {
        const startD = String(rows[0].d || "");
        const endD = String(rows[rows.length - 1].d || "");
        milestones.forEach((ms) => {
          if (ms.d >= startD && ms.d <= endD) {
            let bestI = 0, bestDiff = 999999999;
            const targetTs = Date.parse(ms.d);
            rows.forEach((rw, idx) => {
              const df = Math.abs(Date.parse(rw.d) - targetTs);
              if (df < bestDiff) {
                bestDiff = df;
                bestI = idx;
              }
            });
            if (Math.abs(bestI - minIdx) > 6 && Math.abs(bestI - maxIdx) > 6) {
              const mp = pts[bestI];
              const anc = mp.x < 130 ? "start" : mp.x > W - 140 ? "end" : "middle";
              annotations +=
                `<line x1="${mp.x}" y1="${padT}" x2="${mp.x}" y2="${yBot}" stroke="#94a3b8" stroke-opacity="0.32" stroke-dasharray="2 3"/>` +
                `<circle cx="${mp.x}" cy="${mp.y}" r="3" fill="#6366f1"/>` +
                `<text x="${mp.x}" y="${padT + 11}" font-size="9.5" fill="#64748b" text-anchor="${anc}">${escHtml(ms.label)}</text>`;
            }
          }
        });
      }

      const tickSet = Array.from(
        new Set([0, Math.floor(rows.length / 4), Math.floor(rows.length / 2), Math.floor((rows.length * 3) / 4), rows.length - 1])
      ).sort((a, b) => a - b);
      const xTicks = tickSet
        .map((ti, idx) => {
          const rawD = String(rows[ti].d || "");
          const label = meta.src === "weekly" ? rawD.slice(0, 7).replace("-", ".") : rawD.slice(2).replace(/-/g, ".");
          const anchor = idx === 0 ? "start" : idx === tickSet.length - 1 ? "end" : "middle";
          return `<text x="${pts[ti].x}" y="${H - 8}" font-size="11" fill="#64748b" text-anchor="${anchor}">${escHtml(label)}</text>`;
        })
        .join("");

      const lastPt = pts[pts.length - 1];
      const endInfo = regimeInfo(curVal);

      stageEl.innerHTML = `
      <svg id="temp-trend-svg" viewBox="0 0 ${W} ${H}" class="temp-trend-svg" aria-label="시장 온도 과거 추세 차트">
        <defs>
          <linearGradient id="tempAreaGrad" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stop-color="#0f766e" stop-opacity="0.28"/>
            <stop offset="100%" stop-color="#0f766e" stop-opacity="0.02"/>
          </linearGradient>
        </defs>
        <rect x="${padL}" y="${padT}" width="${plotW}" height="${+(y60 - padT).toFixed(1)}" fill="#10b981" fill-opacity="0.10"/>
        <rect x="${padL}" y="${y60}" width="${plotW}" height="${+(y48 - y60).toFixed(1)}" fill="#f59e0b" fill-opacity="0.10"/>
        <rect x="${padL}" y="${y48}" width="${plotW}" height="${+(yBot - y48).toFixed(1)}" fill="#f43f5e" fill-opacity="0.09"/>
        <line x1="${padL}" y1="${y60}" x2="${W - padR}" y2="${y60}" stroke="#10b981" stroke-opacity="0.55" stroke-dasharray="4 3" stroke-width="1.1"/>
        <line x1="${padL}" y1="${y50}" x2="${W - padR}" y2="${y50}" stroke="#94a3b8" stroke-opacity="0.45" stroke-dasharray="2 3" stroke-width="1"/>
        <line x1="${padL}" y1="${y48}" x2="${W - padR}" y2="${y48}" stroke="#f43f5e" stroke-opacity="0.55" stroke-dasharray="4 3" stroke-width="1.1"/>
        <text x="${padL - 6}" y="${padT + 9}" font-size="10.5" fill="#64748b" text-anchor="end">${yMax}</text>
        <text x="${padL - 6}" y="${y60 + 4}" font-size="10.5" fill="#047857" font-weight="700" text-anchor="end">60</text>
        <text x="${padL - 6}" y="${y48 + 4}" font-size="10.5" fill="#be123c" font-weight="700" text-anchor="end">48</text>
        <text x="${padL - 6}" y="${yBot}" font-size="10.5" fill="#64748b" text-anchor="end">${yMin}</text>
        <text x="${W - padR + 5}" y="${+((padT + y60) / 2 + 4).toFixed(1)}" font-size="10.5" font-weight="700" fill="#047857">우호</text>
        <text x="${W - padR + 5}" y="${+((y60 + y48) / 2 + 4).toFixed(1)}" font-size="10.5" font-weight="700" fill="#b45309">중립</text>
        <text x="${W - padR + 5}" y="${+((y48 + yBot) / 2 + 4).toFixed(1)}" font-size="10.5" font-weight="700" fill="#be123c">방어</text>
        ${overlayLine}
        <polygon points="${area}" fill="url(#tempAreaGrad)"/>
        <polyline points="${maPoly}" fill="none" stroke="#d97706" stroke-opacity="0.75" stroke-width="1.5"/>
        <polyline points="${poly}" fill="none" stroke="#0f766e" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"/>
        ${annotations}
        <circle cx="${lastPt.x}" cy="${lastPt.y}" r="7.5" fill="${endInfo.dot}" fill-opacity="0.24"/>
        <circle cx="${lastPt.x}" cy="${lastPt.y}" r="4.3" fill="${endInfo.dot}" stroke="#ffffff" stroke-width="1.5"/>
        <line id="temp-crosshair-line" x1="${lastPt.x}" y1="${padT}" x2="${lastPt.x}" y2="${yBot}" stroke="#0f172a" stroke-opacity="0.4" stroke-dasharray="3 3" stroke-width="1.2" visibility="hidden"/>
        <circle id="temp-crosshair-dot" cx="${lastPt.x}" cy="${lastPt.y}" r="5.2" fill="#0f766e" stroke="#ffffff" stroke-width="2" visibility="hidden"/>
        ${xTicks}
        <rect id="temp-hit-area" x="${padL}" y="${padT}" width="${plotW}" height="${plotH}" fill="transparent" style="cursor:crosshair"/>
      </svg>`;

      updateInspector(rows[rows.length - 1], true);

      const svgEl = document.getElementById("temp-trend-svg");
      const hitEl = document.getElementById("temp-hit-area");
      const chLine = document.getElementById("temp-crosshair-line");
      const chDot = document.getElementById("temp-crosshair-dot");

      function inspectClientX(clientX) {
        if (!svgEl) return;
        const rect = svgEl.getBoundingClientRect();
        if (!rect.width) return;
        const svgX = ((clientX - rect.left) / rect.width) * W;
        const ratio = Math.max(0, Math.min(1, (svgX - padL) / plotW));
        const idx = Math.round(ratio * (rows.length - 1));
        const p = pts[idx];
        if (!p) return;
        const rg = regimeInfo(p.sc);
        if (chLine && chDot) {
          chLine.setAttribute("x1", p.x);
          chLine.setAttribute("x2", p.x);
          chLine.setAttribute("visibility", "visible");
          chDot.setAttribute("cx", p.x);
          chDot.setAttribute("cy", p.y);
          chDot.setAttribute("fill", rg.dot);
          chDot.setAttribute("visibility", "visible");
        }
        updateInspector(p.r, idx === rows.length - 1);
      }

      hitEl?.addEventListener("mousemove", (ev) => inspectClientX(ev.clientX));
      hitEl?.addEventListener("click", (ev) => inspectClientX(ev.clientX));
      hitEl?.addEventListener(
        "touchstart",
        (ev) => {
          if (ev.touches && ev.touches[0]) inspectClientX(ev.touches[0].clientX);
        },
        { passive: true }
      );
      hitEl?.addEventListener(
        "touchmove",
        (ev) => {
          if (ev.touches && ev.touches[0]) inspectClientX(ev.touches[0].clientX);
        },
        { passive: true }
      );
      hitEl?.addEventListener("mouseleave", () => {
        chLine?.setAttribute("visibility", "hidden");
        chDot?.setAttribute("visibility", "hidden");
        updateInspector(rows[rows.length - 1], true);
      });
    }

    document.querySelectorAll("[data-temp-period]").forEach((btn) => {
      btn.addEventListener("click", () => {
        currentPeriod = btn.dataset.tempPeriod || "1Y";
        document.querySelectorAll("[data-temp-period]").forEach((b) =>
          b.classList.toggle("active", b.dataset.tempPeriod === currentPeriod)
        );
        renderChart();
      });
    });

    document.querySelectorAll("[data-temp-overlay]").forEach((btn) => {
      btn.addEventListener("click", () => {
        currentOverlay = btn.dataset.tempOverlay || "sp";
        document.querySelectorAll("[data-temp-overlay]").forEach((b) =>
          b.classList.toggle("active", b.dataset.tempOverlay === currentOverlay)
        );
        renderChart();
      });
    });

    renderChart();
  }
  initMarketTempChart();

  // Mobile toolbar toggle & Floating Back-to-Top button
  const mobileToolsBtn = document.getElementById("mobile-tools-toggle");
  const toolbarGrp = document.getElementById("top-toolbar-group");
  mobileToolsBtn?.addEventListener("click", () => {
    const open = toolbarGrp?.classList.toggle("mobile-open");
    mobileToolsBtn.setAttribute("aria-expanded", open ? "true" : "false");
  });
  const backTopBtn = document.getElementById("back-to-top-btn");
  if (backTopBtn) {
    const toggleBackTop = () => {
      backTopBtn.hidden = getScrollTop() < 420;
    };
    window.addEventListener("scroll", toggleBackTop, { passive: true });
    document.addEventListener("scroll", toggleBackTop, { passive: true, capture: true });
    backTopBtn.addEventListener("click", () => {
      tabScrollMemory[activeTabName] = 0;
      setScrollTop(0, true);
    });
  }

  const isStandalone = document.body.dataset.standalone === "1" || location.protocol === "file:";

  // Live Elapsed-Time Counter & New-Data Arrival Watcher (PC & Cloud Smartphone PWA)
  function initFreshnessAndAutoUpdate() {
    const PREF_AUTORELOAD = "inv_dash_autoreload_v1";
    const initialStamp = document.body.dataset.stamp || "";
    const initialUpdatedIso = document.body.dataset.updatedAt || "";
    const ageEl = document.getElementById("js-elapsed-age");
    const bannerEl = document.getElementById("new-data-banner");
    const bannerTextEl = document.getElementById("new-data-banner-text");
    const reloadBtn = document.getElementById("new-data-reload-btn");
    const dismissBtn = document.getElementById("new-data-dismiss-btn");
    const autoCheck = document.getElementById("auto-reload-check");

    let latestDetectedStamp = initialStamp;
    let dismissedStamp = "";

    if (autoCheck) {
      autoCheck.checked = safeGet(PREF_AUTORELOAD, "0") === "1";
      autoCheck.addEventListener("change", () => {
        safeSet(PREF_AUTORELOAD, autoCheck.checked ? "1" : "0");
      });
    }

    let lastRecValidState = null;

    function formatElapsed(isoStr) {
      if (!isoStr) return "생성 시각 미상";
      const ts = Date.parse(isoStr);
      if (!Number.isFinite(ts)) return "시각 확인 필요";
      const diffMs = Date.now() - ts;
      if (diffMs < 0) return "시각 오류(미래)";
      const compact = window.innerWidth <= 768;
      const diffSec = Math.floor(diffMs / 1000);
      if (diffSec < 90) return compact ? "방금 갱신" : "방금 갱신됨";
      const mins = Math.floor(diffSec / 60);
      if (mins < 60) return compact ? `${mins}분 전` : `${mins}분 전 갱신`;
      const hrs = Math.floor(mins / 60);
      const remMins = mins % 60;
      if (hrs < 24) {
        if (compact) return `${hrs}시간 전`;
        return remMins > 0 ? `${hrs}시간 ${remMins}분 전 갱신` : `${hrs}시간 전 갱신`;
      }
      const days = Math.floor(hrs / 24);
      return compact ? `${days}일 전` : `${days}일 전 갱신`;
    }

    function updateStalenessAndDdays() {
      // 1. Fail-closed 84h / missing / unparseable / future / hold gate across ALL tabs, print & comparison table
      const root = document.documentElement;
      const gate = currentRecommendationGate();
      if (gate.valid) {
        root.setAttribute("data-rec-valid", "1");
        root.removeAttribute("data-stale-expired");
        const fullLabel = root.getAttribute("data-decision-label") || "의사결정 보조 사용 가능";
        const shortLabel = root.getAttribute("data-decision-short") || "보조 사용 가능";
        const toneCls = root.getAttribute("data-decision-tone") || "positive";
        document.querySelectorAll(".js-decision-status").forEach((el) => (el.textContent = fullLabel));
        document.querySelectorAll(".js-decision-short").forEach((el) => (el.textContent = shortLabel));
        document.querySelectorAll(".js-decision-dot").forEach((el) => {
          el.classList.remove("positive", "caution", "negative");
          el.classList.add(toneCls);
        });
      } else {
        root.removeAttribute("data-rec-valid");
        root.setAttribute("data-stale-expired", "1");
        document.querySelectorAll(".js-decision-status").forEach((el) => (el.textContent = gate.reason));
        document.querySelectorAll(".js-decision-short").forEach((el) => (el.textContent = "판단 보류"));
        document.querySelectorAll(".js-decision-dot").forEach((el) => {
          el.classList.remove("positive", "caution");
          el.classList.add("negative");
        });
      }
      if (lastRecValidState !== gate.valid) {
        lastRecValidState = gate.valid;
        renderComparisonTable();
      }
      // 2. Dynamic KST D-Day recalculation against viewer's real clock
      try {
        const kstTodayStr = new Intl.DateTimeFormat("sv-SE", { timeZone: "Asia/Seoul" }).format(new Date());
        const todayMidnight = Date.parse(`${kstTodayStr}T00:00:00+09:00`);
        if (!Number.isNaN(todayMidnight)) {
          document.querySelectorAll("[data-dday-date]").forEach((badge) => {
            const dStr = (badge.dataset.ddayDate || "").slice(0, 10);
            const targetMidnight = Date.parse(`${dStr}T00:00:00+09:00`);
            if (Number.isNaN(targetMidnight)) return;
            const delta = Math.round((targetMidnight - todayMidnight) / 86400000);
            badge.classList.remove("negative", "caution", "positive");
            if (delta === 0) {
              badge.classList.add("negative");
              badge.textContent = "오늘(D-Day)";
            } else if (delta > 0 && delta <= 3) {
              badge.classList.add("negative");
              badge.textContent = `D-${delta} 임박`;
            } else if (delta > 3 && delta <= 14) {
              badge.classList.add("caution");
              badge.textContent = `D-${delta}`;
            } else if (delta > 14) {
              badge.textContent = `D-${delta}`;
            } else if (delta >= -7) {
              badge.textContent = `${Math.abs(delta)}일 전`;
            } else {
              badge.textContent = "종료";
            }
          });
        }
      } catch {}
    }

    function updateAgeDisplay() {
      if (ageEl) {
        const curIso =
          document.documentElement.getAttribute("data-file-updated-at") ||
          document.documentElement.getAttribute("data-updated-at") ||
          initialUpdatedIso;
        ageEl.textContent = formatElapsed(curIso);
      }
      updateStalenessAndDdays();
    }
    updateAgeDisplay();
    setInterval(updateAgeDisplay, 15000);
    window.addEventListener("focus", updateAgeDisplay);
    window.addEventListener("pageshow", updateAgeDisplay);
    window.addEventListener("beforeprint", updateAgeDisplay);

    function triggerCleanReload(newStamp) {
      const hash = location.hash || "";
      if (isStandalone && location.protocol.startsWith("http")) {
        const verTag = encodeURIComponent(String(newStamp || Date.now()).slice(0, 22));
        location.replace(`${location.pathname}?v=${verTag}${hash}`);
      } else {
        location.reload();
      }
    }

    reloadBtn?.addEventListener("click", () => triggerCleanReload(latestDetectedStamp));
    dismissBtn?.addEventListener("click", () => {
      dismissedStamp = latestDetectedStamp;
      if (bannerEl) bannerEl.hidden = true;
    });

    function isUserTyping() {
      const el = document.activeElement;
      if (!el) return false;
      const tag = (el.tagName || "").toUpperCase();
      return tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT";
    }

    async function checkRemoteFreshness() {
      if (location.protocol === "file:") return;
      const endpoint = isStandalone ? `./version.json?t=${Date.now()}` : `/api/freshness?t=${Date.now()}`;
      try {
        const resp = await fetch(endpoint, { cache: "no-store" });
        if (!resp.ok) return;
        const info = await resp.json();
        if (!info || !info.stamp || info.running) return;
        if (initialStamp && info.stamp !== initialStamp) {
          latestDetectedStamp = info.stamp;
          if (autoCheck?.checked && !isUserTyping()) {
            triggerCleanReload(info.stamp);
            return;
          }
          if (dismissedStamp === info.stamp) return;
          if (bannerTextEl) {
            const scorePart =
              info.market_score !== null && info.market_score !== undefined
                ? ` · 시장 온도 <strong>${Number(info.market_score).toFixed(1)}점</strong>`
                : "";
            const hmPart = info.updated_hm ? ` (${info.updated_hm} 기준)` : "";
            bannerTextEl.innerHTML = `🔔 <strong>새 시장 데이터가 업데이트되었습니다!</strong>${hmPart}${scorePart} — 원터치로 최신 화면을 반영하세요.`;
          }
          if (bannerEl) bannerEl.hidden = false;
        }
      } catch {}
    }

    const pollIntervalMs = isStandalone ? 60000 : 45000;
    setInterval(checkRemoteFreshness, pollIntervalMs);
    document.addEventListener("visibilitychange", () => {
      if (document.visibilityState === "visible") {
        updateAgeDisplay();
        checkRemoteFreshness();
      }
    });
  }
  initFreshnessAndAutoUpdate();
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
