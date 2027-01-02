const main = document.querySelector("main")
const modal = document.querySelector("dialog")
let snapshot, days, companies, asOf, selected
let historyRows = []

// Sync font & dark preferences with main dashboard
const PREF_DARK = "inv_dash_dark_v2"
const PREF_FONT = "inv_dash_font_v2"

function applyPrefs() {
  try {
    const dark = localStorage.getItem(PREF_DARK) === "1"
    document.body.classList.toggle("dark", dark)
    const themeBtn = document.getElementById("theme")
    if (themeBtn) themeBtn.textContent = dark ? "☀️ 낮 모드" : "🌙 밤 모드"

    const font = localStorage.getItem(PREF_FONT) || "md"
    document.body.dataset.font = ["md", "lg", "xl"].includes(font) ? font : "md"
    document.querySelectorAll("[data-font]").forEach(b => {
      b.classList.toggle("on", b.dataset.font === document.body.dataset.font)
    })
  } catch {}
}
applyPrefs()

function rememberMarket() {
  const key = "industry.market.v1"
  historyRows = readSaved(key)
  if (!snapshot.collected) return
  const rows = snapshot.market.filter(r => !r.cache_retained).map(({ name, date, value, unit }) => ({ name, date, value, unit }))
  historyRows = [{ time: snapshot.collected, rows }, ...historyRows.filter(h => h.time !== snapshot.collected)].slice(0, 30)
  try { localStorage.setItem(key, JSON.stringify(historyRows)) } catch { historyRows = [] }
}

function formatEasyMoney(n, isKorea) {
  if (!Number.isFinite(n)) return "확인 필요"
  const abs = Math.abs(n)
  const sign = n < 0 ? "-" : ""
  if (isKorea) {
    if (abs >= 1e12) return `${sign}${(abs / 1e12).toLocaleString("ko-KR", { maximumFractionDigits: 2 })}조 원`
    if (abs >= 1e8) return `${sign}${Math.round(abs / 1e8).toLocaleString("ko-KR")}억 원`
    return `${n.toLocaleString("ko-KR")} 원`
  } else {
    if (abs >= 1e9) return `${sign}${(abs / 1e9).toLocaleString("ko-KR", { maximumFractionDigits: 2 })}십억 달러`
    if (abs >= 1e6) return `${sign}${Math.round(abs / 1e6).toLocaleString("ko-KR")}백만 달러`
    return `${n.toLocaleString("ko-KR")} USD`
  }
}

function isIndustryRecValid(snap, nowMs) {
  if (!snap || snap.decisionReady !== true) return false
  if (snap.decisionMode !== undefined && snap.decisionMode !== "full" && snap.decisionMode !== "limited") return false
  const raw = typeof snap.updatedAt === "string" ? snap.updatedAt.trim() : ""
  if (!raw) return false
  const ts = Date.parse(raw)
  if (!Number.isFinite(ts)) return false
  const now = Number.isFinite(nowMs) ? nowMs : Date.now()
  if (snap.expiresAt !== undefined && snap.expiresAt !== null && String(snap.expiresAt).trim() !== "") {
    const expTs = Date.parse(String(snap.expiresAt).trim())
    if (!Number.isFinite(expTs) || now > expTs) return false
  }
  const age = now - ts
  return age >= 0 && age <= 84 * 3600 * 1000
}

function briefing() {
  const items = snapshot.market
  const fh = snapshot.forecastHeadline || {}
  const topScens = snapshot.topScenarios || []
  const recOk = isIndustryRecValid(snapshot)
  const highlights = [/10년물 금리|10Y Yield/, /하이일드|HY OAS/, /순유동성|Net Liquidity/]
    .map(pattern => items.find(r => pattern.test(r.name))).filter(Boolean)
  const lines = items.map(r => {
    const prior = historyRows.flatMap(h => h.rows).find(p => p.name === r.name && p.unit === r.unit && p.date < r.date)
    return `<div class="story"><div class="row"><b>${escapeText(r.name)}</b><span class="badge">${escapeText(r.signal || "수준 확인")}</span></div>
    <div style="margin:0.25rem 0">${prior ? `<small style="display:inline">${escapeText(prior.date)} (${escapeText(prior.value)}) → </small>` : ""}
    <strong style="font-size:1.15rem">${escapeText(r.value)} ${escapeText(r.unit)}</strong></div>
    <small>관측일 ${escapeText(r.date)} · ${link(r.source_url, r.source)} ${r.cache_retained ? "· 이전 캐시값" : ""}</small></div>`
  })
  const scenCards = topScens.map((s, idx) => `<div style="background:rgba(255,255,255,0.1);padding:0.9rem 1rem;border-radius:10px;border:1px solid rgba(255,255,255,0.18)">
    <small style="color:#fde68a;font-weight:700">${idx + 1}순위 · 모형 비중 ${escapeText(s.probability)}%</small>
    <b style="display:block;font-size:1.02rem;color:#fff;margin:0.2rem 0">${escapeText(s.name)}</b>
    <small style="color:${recOk ? "#dbeafe" : "#fda4af"}">${recOk ? escapeText(s.cash_guide || "") : "판단 보류 — 데이터 기한 만료·갱신 확인 후 비중 권고 표시"}</small>
  </div>`).join("")
  const staleBanner = recOk
    ? ""
    : `<div style="margin:0.55rem 0 0.9rem;padding:0.75rem 0.95rem;border-radius:10px;background:rgba(190,18,60,0.92);border:1px solid #fda4af;color:#fff;font-size:0.88rem" role="alert"><strong>⚠️ 데이터 기한 만료(84시간 경과) 또는 판단 보류 전환됨:</strong> 시나리오별 투자 비중 권고를 자동으로 숨겼습니다. 최신 데이터로 새로고침된 뒤 확인하세요.</div>`
  const todayIso = kstDay()
  const upcomingCal = (snapshot.calendar || []).filter(e => String(e.date || "").slice(0, 10) >= todayIso)
  const pastCal = (snapshot.calendar || []).filter(e => String(e.date || "").slice(0, 10) < todayIso)
  const calHtml = (
    (upcomingCal.length
      ? upcomingCal.map(e => `<div class="story"><span class="badge gain">예정</span> ${escapeText(e.date)}<br><strong>${link(e.source_url, e.name)}</strong></div>`).join("")
      : "<p>현재 예정된 주요 경제 발표 일정이 없습니다.</p>") +
    (pastCal.length
      ? `<details style="margin-top:0.5rem"><summary>최근 발표 완료 일정 (${pastCal.length}건)</summary>${pastCal.map(e => `<div class="story"><small>${escapeText(e.date)} · 발표 완료</small><br>${link(e.source_url, e.name)}</div>`).join("")}</details>`
      : "")
  )
  return `<section class="outlook"><small>시장 자료 수집 시각　${escapeText(snapshot.fileUpdatedAt || snapshot.collected || snapshot.updatedAt || "-")} · 729개 국면 시나리오 연동</small>
  ${staleBanner}
  <h1>${escapeText(fh.title || "금리·신용·시중 유동성은 어떻게 움직였나")}</h1>
  <p style="color:#dbeafe;margin-bottom:1rem">${escapeText(fh.meaning || "주식시장의 큰 물줄기를 결정하는 핵심 거시 지표와 유력 시나리오를 한눈에 점검합니다.")}</p>
  ${scenCards ? `<div class="grid" style="margin-bottom:1rem">${scenCards}</div>` : ""}
  <div class="grid">${highlights.map(r => `<div><small>${escapeText(r.name)}</small><h3>${escapeText(r.value)} ${escapeText(r.unit)}</h3><span>${escapeText(r.signal)} · ${escapeText(r.date)}</span></div>`).join("")}</div></section>
  <div class="split"><section><h2 class="rule">전체 지표별 최근 변화</h2><small style="margin-bottom:0.8rem">이 브라우저에서 열어 본 최근 30회 수집 기록 중 이전 관측값이 있으면 화살표(→)로 변화를 함께 보여줍니다.</small>${lines.join("") || "시장 자료가 없습니다."}</section>
  <aside><div class="panel"><h2 style="margin-top:0" class="rule">📅 주요 경제 발표 일정</h2>${calHtml}</div>
  <div class="panel" style="margin-top:1rem"><h2 style="margin-top:0" class="rule">🗞️ 수집일별 거시경제 뉴스</h2>${Object.keys(days).sort().reverse().map(day => {
    const hits = matches("금리|유동성|환율|유가|물가|yield|interest rate|liquidity|crude oil|inflation", day)
    return hits.length ? `<details style="margin-bottom:0.5rem"><summary>${dateLabel(day)} · ${hits.length}건</summary>${news(hits)}</details>` : ""
  }).join("")}</div></aside></div>`
}

const kstDay = () => new Intl.DateTimeFormat("sv-SE", { timeZone: "Asia/Seoul" }).format(new Date())
const linked = sector => companies.filter(c => sector[6].split(" ").includes(c.ticker))
const themes = c => sectors.filter(s => linked(s).includes(c))

function mentions(c, day = selected) {
  const words = [c.label, c.name, c.ticker.split(".")[0], c.label.replace("SK", "")]
  return (days[day] || []).filter(([title]) => words.some(word => word && title.toLowerCase().includes(word.toLowerCase())))
}

function ranking(day) {
  return sectors.map((s, i) => ({ i, items: matches(s[5], day), s })).filter(r => r.items.length)
    .sort((a, b) => b.items.length - a.items.length)
}

function focusPanel() {
  const top = ranking(selected)[0]
  if (!top) return ""
  const picks = companies.map(c => ({ c, list: mentions(c) })).filter(r => r.list.length)
    .sort((a, b) => b.list.length - a.list.length).slice(0, 3)
  return `<section class="focus"><div class="band row" style="margin-bottom:0;border-radius:12px 12px 0 0"><b>💡 오늘 집중해서 볼 산업과 기업</b>${button("1", "오늘의 공부 리포트 →", "gold")}</div>
  <div class="tabs">${[top.s[1] + " (1위 화제 산업)", ...picks.map(p => p.c.label)].map((label, i) => `<button class="${i ? "" : "on"}" data-focus="${i}">${escapeText(label)}</button>`).join("")}</div>
  <article><h3>${top.s[1]} — ${top.s[2]}</h3><p>공급망 흐름: ${top.s[3]}</p><mark>실적 핵심 체크포인트: ${top.s[4]}</mark>${news(top.items.slice(0, 2))}${button("sector/" + top.i, "이 산업 자세히 공부하기 →", "primary")}</article>
  ${picks.map(({ c, list }) => `<article hidden><div class="split"><div><h3>${escapeText(c.label)} 관련 최신 기사</h3>${news(list.slice(0, 3))}</div><div class="panel">${chart([c])}<small style="margin-top:0.5rem">최근 공시 (${escapeText(c.period || "기간 미상")}) 매출 전년 대비 <b>${pct(c.revenue_yoy)}</b></small><div style="margin-top:0.6rem">${button("company/" + c.ticker, c.label + " 실적·노트 보기 →", "primary")}</div></div></div></article>`).join("")}</section>`
}

main.addEventListener("click", e => {
  if (e.target.dataset.focus === undefined) return
  main.querySelectorAll(".focus article").forEach((el, i) => el.hidden = i !== Number(e.target.dataset.focus))
  main.querySelectorAll("[data-focus]").forEach(el => el.classList.toggle("on", el === e.target))
})

function dailyStudy() {
  const topics = ranking(selected)
  return `<div class="panel" style="margin-bottom:1.2rem"><div class="row"><h2 style="margin:0">🎓 오늘의 3분 산업 공부 포인트</h2><button onclick="window.print()">🖨️ 인쇄 / PDF 저장</button></div>
  <p style="margin-top:0.3rem">선택한 날짜(${selected ? dateLabel(selected) : "-"})의 뉴스에서 가장 많이 언급된 상위 3개 산업과 핵심 확인 지표입니다.</p></div>
  <div class="split"><section>${topics.slice(0, 3).map(({ s, items, i }, idx) => `<div class="story"><div class="row">${button("sector/" + i, `${idx + 1}위 · ${s[1]}`, "primary")}<span class="badge">관련 기사 ${items.length}건</span></div><p style="margin-top:0.5rem">대표 기사: ${link(items[0][2], items[0][0])}</p><mark style="margin:0.4rem 0 0">함께 볼 지표: ${s[4]}</mark></div>`).join("") || "<p>분류된 기사가 없습니다.</p>"}
  <details style="margin-top:0.8rem"><summary>나머지 산업 기사 건수 보기</summary><p style="margin:0.5rem 0">기사 제목에 산업별 키워드가 등장한 횟수 기준입니다.</p>
  <div style="display:flex;gap:0.45rem;flex-wrap:wrap">${topics.slice(3).map(r => button("sector/" + r.i, `${r.s[1]} (${r.items.length}건)`)).join("")}</div></details></section>
  <aside class="panel"><h3 style="margin-top:0">📅 날짜별 화제 산업 기록</h3><p style="font-size:0.86rem">날짜를 누르면 그날 가장 뜨거웠던 산업 토픽으로 바뀝니다.</p>${Object.keys(days).sort().reverse().map(d => button("study/" + d, dateLabel(d) + "　" + (ranking(d).slice(0, 2).map(r => r.s[1]).join(" · ") || "일반"), d === selected ? "primary idea" : "idea")).join("")}</aside></div>
  ${focusPanel()}<h2>🔬 기초부터 쉽게 배우기 · AI 메모리와 반도체</h2>${sector(0)}`
}

function mapView() {
  const groups = [...new Set(sectors.map(s => s[0]))]
  return `<div class="panel" style="margin-bottom:1.2rem">
    <h2 style="margin-top:0">🗺️ 13대 핵심 산업 밸류체인 지도</h2>
    <p>어려운 산업 구조를 <b>'원재료 → 제조 → 최종 고객'</b> 순서로 쉽게 정리했습니다. 산업 줄을 클릭하면 상세 해설과 관련 뉴스를 볼 수 있습니다.</p>
    <div style="margin-top:0.8rem;padding:0.85rem 1rem;background:var(--paper);border-radius:10px;border:1px solid var(--line)">
      <strong>⚡ AI 데이터센터 연결 고리 한눈에 보기:</strong>　${[0, 2, 3, 4].map(i => button("sector/" + i, sectors[i][1])).join(" ＋ ")} ➡️ ${button("sector/1", "데이터센터·클라우드", "primary")}
    </div>
  </div>` +
  groups.map(group => `<h2 class="rule">${group} 분야</h2>` + sectors.map((s, i) => {
    if (s[0] !== group) return ""
    const rows = linked(s)
    const domestic = rows.filter(c => c.market === "Korea").length
    const values = rows.map(c => c.month).filter(Number.isFinite)
    const total = values.reduce((sum, n) => sum + Math.round(n * 100), 0)
    const avg = values.length ? `관심종목 ${values.length}개 평균 ${pct(Math.round(total / values.length) / 100)}` : "연결 관심종목 없음"
    return `<button class="industryLine" data-route="sector/${i}">
      <b style="font-size:1.05rem">${s[1]}</b>
      <strong class="badge ${values.length && total < 0 ? "loss" : values.length && total > 0 ? "gain" : ""}">1개월 ${avg}</strong>
      <span><b style="color:var(--ink)">${s[2]}</b><small>흐름: ${s[3]} · 핵심지표: ${s[4]}</small></span>
      <small>연결 관심기업: 국내 ${domestic} · 미국 ${rows.length - domestic}<br>선택일 기사 ${matches(s[5]).length}건</small>
    </button>`
  }).join("")).join("")
}

function readSaved(key) {
  try { return JSON.parse(localStorage.getItem(key)) || [] } catch { return [] }
}

const notesKey = "industry.notes.v1"
function notesPanel(rows, edit = false) {
  const allNotes = readSaved(notesKey)
  const notes = allNotes
    .map((n, idx) => ({ ...n, _idx: idx }))
    .filter(n => rows.some(c => c.ticker === n.ticker))
    .sort((a, b) => b.date.localeCompare(a.date))
  const months = [...new Set(notes.map(n => n.date.slice(0, 7)))]
  return `<div class="panel" style="margin-top:1.4rem">
    <h2 style="margin-top:0" class="rule">📝 날짜별 기업 공부·실적 발표 메모 (${notes.length}건)</h2>
    ${edit ? `<form id="memo"><input name="date" type="date" required value="${kstDay()}"><input name="text" maxlength="1500" required placeholder="실적 발표 핵심, 뉴스 요약, 내 생각을 자유롭게 메모하세요"><button class="primary" value="${escapeText(rows[0].ticker)}">💾 메모 저장</button></form>` : ""}
    ${months.length ? `<div style="margin-bottom:0.8rem"><label style="font-size:0.88rem;color:var(--muted)">월별 모아보기: <select id="month" aria-label="노트 월">${months.map(m => `<option>${escapeText(m)}</option>`).join("")}</select></label></div>` : "<small>각 기업 상세 화면에서 나만의 투자 공부 노트를 남길 수 있습니다(현재 브라우저에 안전하게 저장됨).</small>"}
    ${notes.map(n => `<div class="story row" data-month="${escapeText(n.date.slice(0, 7))}">
      <div><small>${escapeText(n.date)} · ${escapeText(n.ticker)}</small><div>${escapeText(n.text)}</div></div>
      <div style="display:flex;gap:0.4rem">${button("company/" + n.ticker, "기업 보기")}<button type="button" data-del-note="${n._idx}" style="color:var(--loss);border-color:transparent">삭제</button></div>
    </div>`).join("")}
  </div>`
}

function bindNotes() {
  const month = main.querySelector("#month")
  if (month) {
    month.onchange = () => main.querySelectorAll("[data-month]").forEach(el => el.hidden = el.dataset.month !== month.value)
    month.onchange()
  }
  const form = main.querySelector("#memo")
  if (form) form.onsubmit = e => {
    e.preventDefault()
    const note = Object.fromEntries(new FormData(form))
    if (!note.text.trim()) return
    note.ticker = form.querySelector("button").value
    try { localStorage.setItem(notesKey, JSON.stringify([...readSaved(notesKey), note])) }
    catch { alert("브라우저 저장 공간을 확인하세요."); return }
    render()
  }
  main.querySelectorAll("[data-del-note]").forEach(btn => {
    btn.onclick = () => {
      const idx = Number(btn.dataset.delNote)
      const list = readSaved(notesKey).filter((_, i) => i !== idx)
      try { localStorage.setItem(notesKey, JSON.stringify(list)) } catch {}
      render()
    }
  })
}

function directory(rows, isKorea) {
  return `<div class="panel" style="margin-bottom:1.1rem">
    <div class="row"><h2 style="margin:0">${isKorea ? "🇰🇷 국내 관심 기업 연구" : "🇺🇸 미국 관심 기업 연구"} (${rows.length}개사)</h2><a href="/#tab-stocks" class="badge">메인 점검판에서 관심종목 추가/관리 ↗</a></div>
    <input type="search" id="find" placeholder="회사명 · 영문명 · 티커 · 연결 산업 검색..." style="margin-top:0.8rem">
    <div style="display:flex;gap:0.45rem;flex-wrap:wrap;margin-top:0.65rem">
      ${["전체 기업", "실적 발표 7일 이내", "최근 2주 공시 있음", "오늘 기사 2건 이상", "내 메모 있음"].map((t, i) => `<button type="button" data-filter="${i}">${t}</button>`).join("")}
    </div>
  </div>
  <div id="results"></div>${notesPanel(rows)}`
}

function bindDirectory() {
  const input = main.querySelector("#find")
  const today = Date.parse(kstDay() + "T00:00:00+09:00")
  const offset = date => (Date.parse(String(date).slice(0, 10) + "T00:00:00+09:00") - today) / 86400000
  const notes = readSaved(notesKey)
  let filter = 0
  function update() {
    const isKoreaTab = location.hash === "#2"
    const rows = companies.filter(c => (c.market === "Korea") === isKoreaTab).filter(c => {
      const key = [c.label, c.name, c.ticker, ...themes(c).flatMap(s => s.slice(0, 4))].join(" ").toLowerCase()
      const delta = offset(c.earnings)
      return key.includes(input.value.trim().toLowerCase()) && [
        true,
        delta >= 0 && delta <= 7,
        c.events.some(e => offset(e.date) > -14 && offset(e.date) <= 0),
        mentions(c).length >= 2,
        notes.some(n => n.ticker === c.ticker)
      ][filter]
    })
    main.querySelector("#results").innerHTML = rows.map(c => {
      const isKr = c.market === "Korea"
      const priceStr = Number.isFinite(c.price) ? `${c.price.toLocaleString("ko-KR")} ${c.currency || (isKr ? "KRW" : "USD")}` : ""
      return `<div class="story split">
        <div>
          <div class="row" style="justify-content:flex-start">
            ${button("company/" + c.ticker, `${c.label} (${c.ticker})`, "primary")}
            <span class="badge ${(c.month || 0) >= 0 ? "gain" : "loss"}">1개월 ${pct(c.month)}</span>
          </div>
          <small style="margin-top:0.45rem">${priceStr ? `현재가 <b>${escapeText(priceStr)}</b> · ` : ""}공시 매출${c.period_basis ? `(${escapeText(c.period_basis)})` : ""} <b>${formatEasyMoney(c.revenue, isKr)}</b> (전년비 ${pct(c.revenue_yoy)})</small>
          ${c.meaning ? `<p style="font-size:0.88rem;color:var(--ink);margin-top:0.45rem">💡 ${escapeText(c.meaning)}</p>` : ""}
        </div>
        <div>
          <div><strong>연결 산업 및 핵심 지표:</strong><br>${themes(c).map(s => `<span class="badge" style="margin:2px 4px 2px 0">${escapeText(s[1])}: ${escapeText(s[4])}</span>`).join("") || "공시 실적과 주가 추이 비교"}</div>
          <small style="margin-top:0.35rem">다음 실적: <b>${escapeText(c.earnings ? (c.earnings_estimated ? `${c.earnings} (예정·추정)` : c.earnings) : "미정")}</b> · 선택일 관련 기사 <b>${mentions(c).length}건</b></small>
          ${c.events.length ? `<details style="margin-top:0.45rem;padding:0.5rem 0.75rem"><summary style="font-size:0.88rem">최근 공시 기록 (${c.events.length}건)</summary>${c.events.map(e => `<p style="font-size:0.85rem;margin:0.3rem 0">${escapeText(e.date)} · ${link(e.url, e.title || e.type)}</p>`).join("")}</details>` : ""}
        </div>
      </div>`
    }).join("") || '<div class="panel"><p>조건에 맞는 기업이 없습니다. 검색어나 필터를 초기화해 보세요.</p></div>'
    main.querySelectorAll("[data-filter]").forEach(el => el.classList.toggle("primary", Number(el.dataset.filter) === filter))
  }
  input.oninput = update
  main.querySelectorAll("[data-filter]").forEach(el => el.onclick = () => { filter = Number(el.dataset.filter); update() })
  update()
}

const tabs = ["📰 날짜별 브리핑", "🎓 오늘의 공부", "🇰🇷 국내 기업", "🇺🇸 미국 기업", "🗺️ 산업 지도", "🌡️ 시장 브리핑"]
const names = {
  "005930.KS": "삼성전자", "000660.KS": "SK하이닉스", "035420.KS": "네이버",
  "035720.KS": "카카오", "005380.KS": "현대차", "373220.KS": "LG에너지솔루션",
  MSFT: "마이크로소프트", NVDA: "엔비디아", AAPL: "애플", GOOGL: "알파벳(구글)", AMZN: "아마존", TSLA: "테슬라"
}

const sectors = [
  ["AI 인프라", "반도체", "칩을 설계하고 웨이퍼에 회로를 만든 뒤 조립·검사합니다.", "설계·소재 → 메모리와 연산 칩 → 서버·스마트폰", "메모리 가격 · 수율 · 재고", "반도체|HBM|DRAM|semiconductor|chip", "005930.KS 000660.KS NVDA"],
  ["AI 인프라", "데이터센터", "서버와 네트워크를 묶어 계산 능력과 저장 공간을 제공합니다.", "가속기·전력 → 서버 운영 → 클라우드 고객", "가동률 · 전력비 · 설비투자", "데이터센터|data cent(?:er|re)|클라우드|cloud", "MSFT 035420.KS NVDA"],
  ["AI 인프라", "광통신", "전기 신호를 빛으로 바꿔 서버 사이에 초고속으로 데이터를 보냅니다.", "광소자 → 광모듈 → 데이터센터 네트워크", "전송 속도 · 모듈 단가", "광통신|광모듈|photonics|optical network", ""],
  ["AI 인프라", "전력 인프라", "전기를 생산하고 변압기와 송전망을 통해 데이터센터·공장에 공급합니다.", "발전 → 변압기·송배전 → 공장·데이터센터", "수주 잔고 · 납기 · 구리 가격", "변압기|송전|전력망|power grid", ""],
  ["AI 인프라", "서버 냉각", "AI 연산 과정에서 발생하는 뜨거운 열을 식혀 칩을 보호합니다.", "펌프·열교환기 → 수랭·액침 냉각 → 서버실", "랙당 발열 · 냉각 효율", "액침|수랭|liquid cooling", ""],
  ["소비", "화장품", "제조사가 개발한 화장품을 브랜드와 글로벌 유통사가 판매합니다.", "원료 → ODM 위탁 생산 → 온라인·해외 매장", "국가별 수출액 · 채널별 마진", "화장품|cosmetics|skincare", ""],
  ["소비", "식음료", "농축산물을 가공해 식품과 음료를 국내외에 판매합니다.", "곡물·포장재 → 식품 가공 → 대형마트·수출", "원재료 가격 · 해외 판매량", "식품|식음료|beverage", ""],
  ["수출·제조", "조선·기계", "선주가 주문한 친환경·LNG 선박을 설계하고 건조합니다.", "후판 강재·엔진 → 조선소 건조 → 글로벌 해운사", "신조선가 · 인도 일정 · 후판 가격", "조선소|선박|shipbuild", ""],
  ["수출·제조", "자동차", "수만 개 부품을 조립해 내연기관·하이브리드·전기차를 만듭니다.", "부품사 → 완성차 조립 → 글로벌 판매·금융", "글로벌 출하량 · 인센티브(할인)", "자동차|완성차|automotive", "005380.KS TSLA"],
  ["수출·제조", "배터리", "양극재 등 소재로 셀을 조립해 전기차와 ESS 배터리를 만듭니다.", "광물·활물질 → 배터리 셀·팩 → 전기차·ESS", "셀 판가 · 공장 가동률 · 리튬 가격", "배터리|battery|batteries", "373220.KS TSLA"],
  ["디지털", "인터넷·소프트웨어", "검색·커머스·AI 업무 도구를 제공해 광고비나 구독료를 받습니다.", "클라우드 인프라 → 플랫폼 서비스 → 기업·개인 구독", "구독 유지율 · 광고 단가 · AI 과금", "소프트웨어|software|검색광고", "MSFT 035420.KS"],
  ["수출·제조", "정유·화학", "원유를 정제해 연료를 만들고 플라스틱·화학 원료를 생산합니다.", "원유 수입 → 정제·나프타 분해 → 운송·산업재", "정제 마진 · 에틸렌 스프레드 · 재고", "정유|석유화학|refinery|petrochemical", ""],
  ["헬스케어", "제약·바이오", "신약을 연구개발하거나 글로벌 제약사 의약품을 위탁 생산(CDMO)합니다.", "신약 후보 탐색 → 임상 1~3상·FDA 허가 → 생산·유통", "임상 통과 여부 · 기술수출 · 공장 가동률", "제약|바이오|신약|biotech|pharma", "207940.KS 068270.KS"]
]

const lessons = [
  ["메모리를 어디에 쓰나요?", "SK하이닉스의 메모리 사업은 작업 중인 데이터를 빠르게 읽고 쓰는 D램(DRAM)과, 전원이 꺼져도 사진을 보관하는 낸드(NAND)로 나뉩니다.", "공시에서 D램과 낸드의 매출 비중을 구분해 보세요."],
  ["D램은 책상 위 작업 공간입니다", "요리사가 도마 위에 재료를 올려두듯, 프로세서가 당장 계산할 데이터를 올려두는 공간입니다.", "용량 증가(비트 그로스)와 평균 판매가격(ASP) 변화를 함께 보세요."],
  ["HBM은 D램을 아파트처럼 위로 쌓습니다", "D램 여러 장을 아파트처럼 수직으로 쌓고 엘리베이터(TSV 수직 통로)를 뚫어 한 번에 엄청난 데이터를 AI 칩에 전달합니다.", "층수가 8단 → 12단 → 16단으로 높아질수록 왜 기술 격차가 벌어질까요?"],
  ["서버용 D램", "데이터센터 서버 한 대에 여러 개의 고용량 메모리 모듈이 꽂힙니다. HBM과 일반 서버용 DDR5 메모리는 함께 성장합니다.", "일반 서버 교체 주기와 AI 서버 투자 규모를 함께 살펴보세요."],
  ["모바일·온디바이스 AI D램", "스마트폰에서 AI를 돌리려면 배터리는 적게 쓰고 속도는 빠른 저전력 메모리(LPDDR) 용량이 더 많이 필요합니다.", "최신 스마트폰의 기본 RAM 용량이 늘어나는지 확인하세요."],
  ["낸드와 기업용 SSD", "AI 데이터센터가 방대한 학습 데이터를 저장하면서 고용량 기업용 SSD(eSSD) 수요도 중요해졌습니다.", "소비자용 PC 수요와 데이터센터용 eSSD 수요를 구분해 보세요."],
  ["웨이퍼 위에 나노 회로 그리기", "실리콘 원판(웨이퍼) 위에 얇은 막을 입히고 빛으로 미세 회로를 그린 뒤 깎아내는 과정을 수백 번 반복합니다.", "장비를 주문하고 실제 칩이 쏟아져 나오기까지는 긴 시차가 있습니다."],
  ["칩을 종이처럼 얇게 갈아 연결하기", "12층을 쌓아도 전체 높이는 제한되어 있어 칩을 아주 얇게 갈고 미세 전극으로 정확히 이어 붙여야 합니다.", "접합(본딩) 공정과 발열 제어가 핵심 경쟁력입니다."],
  ["수율(합격률)이 곧 이익률입니다", "100개를 만들었을 때 불량 없이 합격한 비율이 '수율'입니다. 수율이 높을수록 칩 1개당 원가가 크게 내려갑니다.", "매출이 늘 때 영업이익률이 더 가파르게 오르는지 확인하세요."],
  ["까다로운 고객 품질 인증", "엔비디아 같은 AI 칩 설계 회사의 가속기와 한 몸처럼 합쳐지기 때문에 사전 인증 통과가 매우 까다롭습니다.", "샘플(시제품) 전달 뉴스와 실제 대량 양산 매출을 꼭 구분하세요."],
  ["3강 경쟁 구도 비교법", "SK하이닉스·삼성전자·마이크론을 비교할 때는 회계 마감월과 메모리 외 사업(스마트폰·파운드리) 포함 여부를 감안해야 합니다.", "메모리 부문만의 영업이익률 추이를 비교해 보세요."],
  ["실적이 출렁이는 이유(사이클)", "메모리 산업은 공급이 부족할 때 가격이 급등하고, 공장을 너무 많이 지으면 가격이 내려가는 사이클 특성이 있습니다.", "다만 맞춤형 주문 생산 비중이 커진 HBM이 사이클을 어떻게 바꾸는지 주목하세요."],
  ["다음 분기 실적 발표에서 꼭 볼 3가지", "빅테크 고객사들의 AI 설비투자(CAPEX)가 줄지 않는지, 재고가 건전한지, 현금이 실제로 쌓이는지 확인합니다.", "매출 증가율 · 영업이익률 · 설비투자(CAPEX) 3가지를 노트에 기록해 보세요."]
]

const escapeText = value => String(value ?? "").replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll(">", "&gt;").replaceAll('"', "&quot;")
const dateLabel = day => day.slice(0, 4) + "." + day.slice(4, 6) + "." + day.slice(6)
const pct = n => Number.isFinite(n) ? (n > 0 ? "+" : "") + n + "%" : "확인 필요"
const button = (hash, label, style = "") => `<button type="button" class="${style}" data-route="${escapeText(hash)}">${escapeText(label)}</button>`
const link = (url, label) => /^https?:\/\//i.test(url) ? `<a target="_blank" rel="noopener noreferrer" href="${escapeText(url)}">${escapeText(label)} ↗</a>` : escapeText(label)

function news(items) {
  return items.map(([title, source, url, time]) => `<div class="story"><strong>${link(url, title)}</strong><small style="margin-top:0.25rem">${escapeText(source)} · ${escapeText((time || "발행일 미상").slice(0, 16))}</small></div>`).join("") || "<p>해당 수집일에 일치하는 기사가 없습니다.</p>"
}

function matches(pattern, day = selected) {
  const regex = new RegExp(pattern, "i")
  return (days[day] || []).filter(item => regex.test(item[0]))
}

function chart(rows) {
  const max = Math.max(1, ...rows.map(c => Math.abs(c.month || 0)))
  return `<h3 style="margin-top:0">📊 관심 기업 · 최근 1개월 등락률</h3>` + rows.map(c => `
    <div class="row" style="margin-top:0.45rem">${button("company/" + c.ticker, c.label)}<b class="${(c.month || 0) >= 0 ? "gain" : "loss"}">${pct(c.month)}</b></div>
    <div class="track"><i class="${c.month < 0 ? "down" : ""}" style="width:${Math.max(4, Math.abs(c.month || 0) / max * 100)}%"></i></div>`).join("") +
    `<small>최근 수집 시세 기준 (${escapeText(rows[0]?.updated?.slice(0, 10) || "기준일 확인")})</small>`
}

function updates() {
  const dates = Object.keys(days).sort().reverse()
  return `<div class="panel" style="margin-bottom:1.1rem">
      <div class="row"><strong style="font-size:1.05rem">📅 뉴스 수집일 선택 (최근 14회)</strong><small>날짜 버튼을 누르면 그날의 산업별 기사로 전환됩니다</small></div>
      <div class="dates" style="margin-top:0.6rem">${dates.map(d => button("day/" + d, dateLabel(d) + " (" + days[d].length + "건)", d === selected ? "on" : "")).join("")}</div>
    </div>
    ${focusPanel()}
    <div class="band row"><b>🗞️ ${selected ? dateLabel(selected) : ""} 산업별 핵심 기사 모음</b>${button("4", "13대 산업 지도 보기 →", "gold")}</div>
    <div class="split">
      <section>
        <input type="search" id="article-search" placeholder="기사 제목 키워드 검색 (예: HBM, 금리, 클라우드, 전기차...)" aria-label="기사 제목 검색" style="width:100%;margin-bottom:0.9rem">
        <div id="articles"></div>
      </section>
      <aside>
        <div class="panel">${chart(companies)}</div>
        <div class="panel" style="margin-top:1.1rem">
          <h3 style="margin-top:0">🧊 초보자 추천 입체 학습</h3>
          ${scene(true)}
          <h3 style="margin-top:0.8rem">HBM 메모리는 왜 위로 쌓을까?</h3>
          <p style="font-size:0.9rem">마우스로 각도를 돌려보며 반도체 구조를 직관적으로 이해해 보세요.</p>
          <div style="display:flex;gap:0.5rem;flex-wrap:wrap">${button("1", "반도체 기초 가이드 →", "primary")}<button type="button" class="gold" data-step="0">13단계 입체 슬라이드</button></div>
        </div>
      </aside>
    </div>`
}

function articles(query) {
  const items = days[selected] || []
  const groups = sectors.map(([, name, , , , pattern], i) => {
    const list = matches(pattern)
    return list.length ? `<div class="panel" style="margin-bottom:0.9rem"><div class="row" style="margin-bottom:0.55rem">${button("sector/" + i, name + " 산업 자세히 ↗", "primary")}<span class="badge">${list.length}건</span></div>${news(list.slice(0, 3))}</div>` : ""
  })
  document.querySelector("#articles").innerHTML = query
    ? news(items.filter(([title]) => title.toLowerCase().includes(query.toLowerCase())))
    : groups.join("") + `<details style="margin-top:0.8rem"><summary>선택일 전체 기사 모두 보기 (${items.length}건)</summary><div style="margin-top:0.75rem">${news(items)}</div></details>`
}

function company(c) {
  const isKr = c.market === "Korea"
  const related = sectors.flatMap((s, i) => s[6].split(" ").includes(c.ticker) ? [button("sector/" + i, "🏭 " + s[1])] : [])
  const list = mentions(c)
  const priceText = Number.isFinite(c.price) ? `${c.price.toLocaleString("ko-KR")} ${c.currency || (isKr ? "KRW" : "USD")}` : "확인 필요"
  const earnText = c.earnings ? (c.earnings_estimated ? `${c.earnings} (정기시즌 추정)` : c.earnings) : "미정"
  return `<div class="panel" style="margin-bottom:1.2rem">
      <div class="row">
        <div>
          <h1>${escapeText(c.label)} <small style="display:inline;font-weight:500">(${escapeText(c.ticker)} · ${escapeText(c.name)})</small></h1>
          <p style="margin:0">현재가 <b>${escapeText(priceText)}</b> · 최근 1개월 <span class="${(c.month || 0) >= 0 ? "gain" : "loss"}">${pct(c.month)}</span> · 다음 실적 <b>${escapeText(earnText)}</b></p>
        </div>
        <div style="display:flex;gap:0.45rem;flex-wrap:wrap">
          ${related.join("")}
          ${c.ticker === "000660.KS" ? '<button type="button" class="gold" data-step="0">🧊 SK하이닉스 13단계 입체 해설</button>' : ""}
          <a class="button primary" href="/#tab-stocks" style="padding:0.55rem 0.95rem;border-radius:10px;background:var(--accent);color:#fff;font-weight:700">메인 종목 전망 ↗</a>
        </div>
      </div>
      ${c.meaning ? `<div style="margin-top:0.85rem;padding:0.85rem 1rem;background:var(--paper);border-left:4px solid var(--accent);border-radius:9px"><strong>💡 이 기업 실적이 뜻하는 의미:</strong> ${escapeText(c.meaning)}${c.topScenario?.name ? `<br><small style="color:var(--blue);font-weight:700;margin-top:0.25rem">🔮 1순위 유력 시나리오 (${escapeText(c.topScenario.prob)}%): ${escapeText(c.topScenario.name)} — ${escapeText(c.topScenario.desc)}</small>` : ""}</div>` : ""}
    </div>

    <div class="panel" style="margin-bottom:1.2rem">
      <div class="row"><h2 style="margin:0">📊 최근 공식 공시 실적 (${escapeText(c.period_basis || "공시 기준")})</h2><span>${escapeText(c.period || "기간 확인 필요")} · ${escapeText(c.statement_type || "")} · ${link(c.source_url, c.source || "공시 원문")}</span></div>
      <div class="grid" style="margin-top:0.9rem">
        ${[
          ["공시 매출액", formatEasyMoney(c.revenue, isKr)],
          ["공시 영업이익", formatEasyMoney(c.operating_income, isKr)],
          ["공시 당기순이익", formatEasyMoney(c.net_income, isKr)],
          ["전년 동기 대비 매출 증감", pct(c.revenue_yoy)]
        ].map(([label, value]) => `<div class="tile" style="background:var(--paper)"><small>${label}</small><b style="font-size:1.3rem;margin-top:0.2rem">${value}</b></div>`).join("")}
      </div>
      <small style="margin-top:0.7rem">공시 수집 시각: ${escapeText(asOf || "-")} · 비교 기준 기간: ${escapeText(c.comparison_period || "확인 필요")}</small>
    </div>

    <div class="split">
      <section class="panel"><h2 style="margin-top:0" class="rule">🗞️ 관련 뉴스 (${selected ? dateLabel(selected) : "기록 없음"} · ${list.length}건)</h2>${news(list)}</section>
      <aside class="panel">${chart([c])}</aside>
    </div>`
}

function scene(stack) {
  return `<div class="scene"><div class="${stack ? "stack" : "board"}">${Array.from({ length: stack ? 13 : 8 }, (_, i) => `<i style="--i:${i}"></i>`).join("")}</div><small>${stack ? "HBM 개념도 · D램 12층 적층과 하단 베이스 칩" : "서버 메모리 모듈 개념도"}</small></div>`
}

function cards(rows) {
  return '<div class="grid">' + rows.map(([title, desc, examples]) => `<details open><summary>${title}</summary><p style="margin-top:0.45rem">${desc}</p><small style="color:var(--blue);font-weight:700">${examples}</small></details>`).join("") + "</div>"
}

function study() {
  return `<div class="split panel">${scene(true)}<div><small>반도체 기초 가이드 · 메모리</small><h1>AI 칩 바로 옆에 D램을 아파트처럼 쌓는 이유</h1><p>GPU 연산 속도가 아무리 빨라도 데이터를 가져오는 길이 좁으면 칩이 대기하게 됩니다. HBM은 여러 층의 D램을 수직 통로로 연결해 한 번에 방대한 데이터를 공급합니다.</p>
  <div style="display:flex;gap:0.5rem;flex-wrap:wrap;margin-top:0.9rem"><button type="button" class="gold" data-step="2">🧊 HBM 3D로 돌려보기</button> <button type="button" class="primary" data-step="0">📖 SK하이닉스 사업 13단계 투어</button></div></div></div>
  <h2>1. 반도체 제품별 쉬운 역할 구분</h2>${cards([["GPU·CPU (두뇌)", "데이터를 받아 실제로 계산하고 추론합니다.", "대표 기업: 엔비디아 · AMD"], ["HBM (초고속 전용 창고)", "AI 가속기 바로 옆에 붙어 초고속으로 데이터를 공급합니다.", "대표 기업: SK하이닉스 · 삼성전자 · 마이크론"], ["서버·모바일 D램 (작업 책상)", "실행 중인 앱과 서버 데이터를 임시 보관합니다.", "대표 제품: 서버 DDR5 · 스마트폰 LPDDR"], ["낸드·SSD (영구 책장)", "전원을 꺼도 데이터가 지워지지 않는 대용량 저장 공간입니다.", "대표 제품: 데이터센터 기업용 eSSD"]])}
  <h2>2. 산업 연결 고리 · 누가 사고 누가 만드나?</h2>
  ${cards([["AI 데이터센터 (최대 수요처)", "클라우드 빅테크들이 AI 학습·서비스를 위해 대규모 서버를 구축합니다.", "마이크로소프트 · 구글 · 아마존 · 메타"], ["스마트폰·AI PC", "배터리 소모를 줄이면서 기기 자체에서 AI를 돌리기 위해 고용량 메모리를 탑재합니다.", "애플 · 삼성 갤럭시 · AI 노트북"], ["자동차·로봇", "자율주행과 전장화로 영하~고온을 견디는 고신뢰성 칩 수요가 꾸준히 증가합니다.", "전기차 · 자율주행 제어기"]])}
  <div class="band">⬆️ 위 수요처에 칩을 공급하기 위해 아래 분업 생태계가 움직입니다</div>
  ${cards([["팹리스 (설계 전문)", "공장 없이 칩 회로 설계에만 집중합니다.", "엔비디아 · 브로드컴 · AMD"], ["파운드리 & 종합반도체 (제조)", "설계도를 받아 위탁 생산하거나(파운드리) 메모리 설계·제조를 함께 합니다.", "TSMC · 삼성전자 · SK하이닉스"], ["패키징·테스트 (조립·검수)", "여러 칩을 한 패키지로 묶고 전기·발열 불량을 걸러냅니다.", "후공정 · 기판 · 테스트 소켓"]])}
  <h2>3. 실적 발표에서 일반인이 꼭 확인할 포인트</h2>${cards([["평균 판매가격(ASP) 상승", "출하 개수가 같아도 비싼 HBM·고용량 DDR5 비중이 늘면 이익이 크게 증가합니다.", "체크: 분기 영업이익률 변화"], ["맞춤형(커스텀) HBM 전환", "고객사 입맛에 맞춘 주문형 제품 비중이 커지면 가격 변동성이 완화될 수 있습니다.", "체크: 주요 고객사 품질 인증 및 장기 공급 계약"], ["수율과 설비투자(CAPEX)", "공장을 무리하게 늘리면 공급 과잉이 오고, 수율이 낮으면 원가가 올라갑니다.", "체크: 공시 현금흐름과 재고자산 추이"]])}`
}

function sector(i) {
  const [group, name, desc, chain, metrics, pattern, symbols] = sectors[i]
  const rows = companies.filter(c => symbols.split(" ").includes(c.ticker))
  return `<div class="band row"><b>🏭 [${escapeText(group)}] ${escapeText(name)} 산업 연구</b>${button("4", "← 13대 산업 전체 지도")}</div>
  ${i === 0 ? study() : `<div class="panel"><h1>${escapeText(name)} — ${escapeText(desc)}</h1><p style="font-size:1.02rem;margin:0.5rem 0"><strong>밸류체인 흐름:</strong> ${escapeText(chain)}</p><mark>실적에서 꼭 볼 핵심 지표: ${escapeText(metrics)}</mark></div>`}
  <h2>관련 관심 기업 및 최신 뉴스</h2><div class="split"><div class="panel"><h3 style="margin-top:0">관련 기사 (${selected ? dateLabel(selected) : "수집 기록 없음"})</h3>${news(matches(pattern))}</div>
  <aside class="panel">${rows.length ? chart(rows) : "<p>현재 관심종목 중 이 산업에 직접 연결된 종목이 없습니다. 메인 화면에서 관심종목을 추가해 보세요.</p>"}</aside></div>`
}

function render() {
  const [route, id] = location.hash.slice(1).split("/")
  if ((route === "day" || route === "study") && Object.hasOwn(days, id)) {
    selected = id
    try { sessionStorage.setItem("industry.selected.day", id) } catch {}
  }
  const item = companies.find(c => c.ticker === id)
  let tab = Number(route) || 0
  let html
  if (route === "company" && item) {
    tab = item.market === "Korea" ? 2 : 3
    html = company(item) + notesPanel([item], true)
  } else if (route === "sector" && sectors[Number(id)]) {
    tab = 4
    html = sector(Number(id))
  } else if (tab === 1 || route === "study") {
    tab = 1
    if (Object.hasOwn(days, id)) selected = id
    html = dailyStudy()
  } else if (tab === 5) html = briefing()
  else if (tab === 4) html = mapView()
  else if (tab === 2 || tab === 3) {
    const rows = companies.filter(c => (c.market === "Korea") === (tab === 2))
    html = rows.length ? directory(rows, tab === 2) : '<div class="panel"><p>등록된 관심 기업이 없습니다.</p><a href="/#tab-stocks">메인 점검판에서 관심 종목 추가하기 →</a></div>'
  } else html = updates()

  main.innerHTML = `<div class="row">
      <div><h1>🔬 산업·기업 연구실</h1><p style="margin:0">어려운 산업 구조와 기업 공시 실적을 쉬운 말과 입체 그림으로 공부하는 공간입니다.</p></div>
      <span class="badge">기준 뉴스 수집일: ${selected ? dateLabel(selected) : "자료 없음"}</span>
    </div>
    <div class="tabs">${tabs.map((label, i) => button(String(i), label, i === tab ? "on" : "")).join("")}</div>${html}`

  const searchInput = main.querySelector("#article-search")
  if (main.querySelector("#articles") && searchInput) {
    articles("")
    searchInput.oninput = event => articles(event.target.value)
    const active = main.querySelector(".dates .on")
    if (active) active.parentElement.scrollLeft = active.offsetLeft - active.parentElement.offsetLeft
  }
  if (main.querySelector("#find")) bindDirectory()
  bindNotes()
  window.scrollTo(0, 0)
}

function showStep(i, overview = false) {
  const [title, body, question] = lessons[i]
  const stack = [2, 7, 8, 9, 10, 11, 12].includes(i)
  modal.innerHTML = `<div class="row" style="margin-bottom:0.6rem"><button type="button" data-close>✕ 닫기</button><strong>🧊 SK하이닉스·AI 메모리 사업 13단계 입체 투어 (${i + 1}/13)</strong><button type="button" data-step="${i}" data-mode="${overview ? "scene" : "all"}">${overview ? "입체 슬라이드로 보기" : "13단계 전체 목차 보기"}</button></div>
  <progress max="13" value="${i + 1}"></progress>
  ${overview ? '<div class="grid" style="margin-top:1rem">' + lessons.map(([t, b], j) => `<button type="button" class="tile" data-step="${j}"><b>${j + 1}. ${t}</b><span style="font-size:0.88rem;color:var(--muted)">${b}</span></button>`).join("") + "</div>" : `
  <div class="split" style="margin-top:1rem"><section>${scene(stack)}
  <div class="panel" style="margin-top:0.8rem;display:flex;gap:1rem;flex-wrap:wrap">
    <label style="flex:1">좌우 회전 각도 <input type="range" min="-180" max="180" value="-28" id="angle" style="width:100%"></label>
    ${stack ? '<label style="flex:1">적층 간격 넓히기 <input type="range" min="5" max="17" value="10" id="gap" style="width:100%"></label>' : ""}
  </div></section>
  <aside class="panel"><span class="badge">단계 ${i + 1} / 13</span><h2 style="margin-top:0.6rem">${title}</h2><p style="font-size:1.02rem;color:var(--ink)">${body}</p><div class="band">💡 투자자 체크포인트: ${question}</div>
  ${companies.some(c => c.ticker === "000660.KS") ? button("company/000660.KS", "SK하이닉스 공시 실적 바로 보기 ↗") : ""}
  <div class="row" style="margin-top:1.4rem"><button type="button" data-step="${i - 1}" ${i === 0 ? "disabled" : ""}>← 이전 단계</button><button type="button" data-step="${(i + 1) % 13}" class="gold">${i === 12 ? "처음부터 다시" : "다음 단계 →"}</button></div></aside></div>`}`
  if (!modal.open) modal.showModal()
  modal.scrollTop = 0
  modal.oninput = e => {
    const model = modal.querySelector(".scene div")
    if (e.target.id === "angle") model.style.transform = `rotateX(${stack ? 61 : 35}deg) rotateZ(${e.target.value}deg)`
    else model.style.setProperty("--gap", e.target.value + "px")
  }
}

document.onclick = event => {
  const target = event.target.closest("button")
  if (!target) return
  const { route, step, mode, close, font } = target.dataset
  if (target.id === "theme") {
    const nextDark = !document.body.classList.contains("dark")
    try { localStorage.setItem(PREF_DARK, nextDark ? "1" : "0") } catch {}
    applyPrefs()
  }
  if (font) {
    try { localStorage.setItem(PREF_FONT, font) } catch {}
    applyPrefs()
  }
  if (close !== undefined || route) modal.close()
  if (route) location.hash = route
  if (step !== undefined) showStep(Number(step), mode === "all")
}

async function start() {
  try {
    const response = await fetch("/api/industry", { signal: AbortSignal.timeout(15000) })
    if (!response.ok) throw Error()
    const data = await response.json()
    snapshot = data
    rememberMarket()
    days = data.days
    let savedDay = ""
    try { savedDay = sessionStorage.getItem("industry.selected.day") || "" } catch {}
    selected = (savedDay && Object.hasOwn(days, savedDay)) ? savedDay : Object.keys(days).sort().pop()
    asOf = data.asOf
    companies = data.companies.map(c => ({ ...c, label: names[c.ticker] || c.name || c.ticker }))
    let lastRecState = isIndustryRecValid(snapshot)
    const recheckRecGate = () => {
      const cur = isIndustryRecValid(snapshot)
      if (cur !== lastRecState) {
        lastRecState = cur
        if (location.hash === "#5") render()
      }
    }
    setInterval(recheckRecGate, 15000)
    document.addEventListener("visibilitychange", () => { if (document.visibilityState === "visible") recheckRecGate() })
    window.addEventListener("focus", recheckRecGate)
    window.addEventListener("pageshow", recheckRecGate)
    window.addEventListener("beforeprint", recheckRecGate)
    window.onhashchange = render
    render()
  } catch {
    main.innerHTML = '<div class="panel"><p>자료를 불러오지 못했습니다.</p><a href="/industry">다시 시도 ↻</a></div>'
  }
}
start()
