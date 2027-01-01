from __future__ import annotations

import html
from datetime import datetime
from pathlib import Path

from investment_engine import load_analysis, save_history_snapshot


BASE_DIR = Path(__file__).resolve().parent
REPORT_DIR = BASE_DIR / "reports"


def create_weekly_report() -> Path:
    analysis = load_analysis()
    save_history_snapshot(analysis)
    REPORT_DIR.mkdir(exist_ok=True)
    today = datetime.now().strftime("%Y%m%d")
    output = REPORT_DIR / f"weekly_report_{today}.html"

    forecast = analysis.get("forecast", {})
    headline = forecast.get("headline", {})
    top_scenarios = forecast.get("scenarios", {}).get("top_scenarios", [])
    drivers = forecast.get("drivers", [])

    scenario_rows = "\n".join(
        f"""
        <tr>
          <td><strong>{html.escape(s.get('rank_label', ''))}</strong><br>{s.get('probability', 0)}%</td>
          <td><strong>{html.escape(s.get('name', ''))}</strong><br><small>{html.escape(s.get('summary', ''))}</small></td>
          <td>{html.escape(s.get('beneficiaries', ''))}</td>
          <td>{html.escape(s.get('action_plan', ''))}<br><strong>{html.escape(s.get('cash_guide', ''))}</strong></td>
        </tr>
        """
        for s in top_scenarios
    )

    driver_rows = "\n".join(
        f"<li><strong>{html.escape(d.get('title', ''))} ({d.get('score', 0)}점 · {html.escape(d.get('state_label', ''))})</strong> — {html.escape(d.get('key_figure', ''))}<br>{html.escape(d.get('meaning', ''))}</li>"
        for d in drivers
    )

    stocks = "\n".join(
        f"""
        <tr>
          <td><strong>{html.escape(row.get('name', ''))}</strong> ({html.escape(row.get('ticker', ''))})</td>
          <td><strong>{row.get('score', 0)}점</strong></td>
          <td>{html.escape(row.get('opinion', ''))}</td>
          <td>{html.escape(row.get('thesis', ''))}</td>
        </tr>
        """
        for row in analysis.get("research_desk", {}).get("equity_research", [])[:10]
    )

    body = f"""<!doctype html>
<html lang="ko">
<head>
  <meta charset="utf-8">
  <title>주간 투자 전망 및 시나리오 리포트 ({today})</title>
  <style>
    body {{ font-family: "Pretendard", "Malgun Gothic", "Noto Sans KR", sans-serif; max-width: 1060px; margin: 36px auto; padding: 0 20px; color: #132238; line-height: 1.65; }}
    .hero {{ background: #f3f7fc; border-left: 5px solid #0f766e; padding: 20px 24px; border-radius: 10px; margin-bottom: 26px; }}
    h1 {{ margin: 0 0 6px; font-size: 26px; }}
    h2 {{ margin-top: 30px; border-bottom: 2px solid #d9e2ec; padding-bottom: 6px; font-size: 19px; }}
    table {{ border-collapse: collapse; width: 100%; margin-top: 12px; font-size: 14px; }}
    th, td {{ border: 1px solid #d9e2ec; padding: 10px 12px; text-align: left; vertical-align: top; }}
    th {{ background: #edf2f8; white-space: nowrap; }}
    li {{ margin-bottom: 10px; }}
    small {{ color: #5a6b82; }}
  </style>
</head>
<body>
  <div class="hero">
    <small>생성일: {datetime.now().strftime('%Y-%m-%d %H:%M')} · 시장 온도 {analysis['market'].score}점 ({html.escape(analysis['market'].label)})</small>
    <h1>{html.escape(headline.get('title', '주간 투자 방향 리포트'))}</h1>
    <p>{html.escape(headline.get('meaning', analysis['market'].explanation))}</p>
    <p><strong>{html.escape(headline.get('cash_guide', ''))}</strong></p>
  </div>

  <h2>1. 향후 유력 미래 시나리오 (729개 국면 조합 분석)</h2>
  <table>
    <thead><tr><th>순위·확률</th><th>시나리오 및 전개 방향</th><th>유리한 업종</th><th>권장 대응 전략</th></tr></thead>
    <tbody>{scenario_rows}</tbody>
  </table>

  <h2>2. 시장을 움직이는 6대 핵심 동력과 의미</h2>
  <ul>{driver_rows}</ul>

  <h2>3. 관심종목 전망 및 핵심 의미</h2>
  <table>
    <thead><tr><th>종목</th><th>점수</th><th>판단</th><th>핵심 의미 해석</th></tr></thead>
    <tbody>{stocks}</tbody>
  </table>
</body>
</html>"""
    output.write_text(body, encoding="utf-8")
    return output


def main() -> None:
    print(create_weekly_report())


if __name__ == "__main__":
    main()
