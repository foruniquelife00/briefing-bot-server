"""토요일 08:00 KST '전략 검증 진행' 노트 C — 짧게, 루틴별 건강 상태 한 줄씩.

2026-12-02 사용자 결정: 금요일 '주간 검증 요약'(7월 페이퍼 기반 2.5천 자 반복)과
주간·월간 LLM 리포트를 이것으로 대체한다. 새 검증 결과가 없으면 그렇게 한 줄로 말한다.
(이후 전략랩 결과가 생기면 LAB_RESULTS 파일을 읽어 여기에 싣는다.)
"""
from __future__ import annotations

import json
import sqlite3
from datetime import timedelta
from pathlib import Path

from market_calendar import adjacent_session, now_kst

SIGNAL_DB = "/root/stock-signal/data/stock_signal.db"
LAB_RESULTS = Path("/root/stock-signal/lab_results/latest.json")   # 없으면 '새 검증 결과 없음'


def _weekdays_back(today, n=7):
    return (today - timedelta(days=n)).isoformat()


def build_weekly_note(now=None, signal_db=SIGNAL_DB, briefing_db=None, lab_results=LAB_RESULTS) -> str:
    now = now or now_kst()
    today = now.date()
    since = _weekdays_back(today)
    lines = [f"🧪 전략 검증 진행 | {today.isoformat()} 주간"]

    # 지난 7일 국내 거래일 수 (달력 기준)
    try:
        sessions, d = 0, today.isoformat()
        for _ in range(10):
            d = adjacent_session(d, -1)
            if d < since:
                break
            sessions += 1
    except Exception:
        sessions = None

    try:
        c = sqlite3.connect(f"file:{signal_db}?mode=ro", uri=True)
        for routine, label in (("evening", "수급 수집·채점(16:30)"), ("morning", "아침 관심목록 생성(07:00)"),
                               ("closing", "장마감 결산 생성(17:30)")):
            ok, total = c.execute(
                "SELECT SUM(status='success'), COUNT(*) FROM routine_run_log "
                "WHERE routine_type=? AND run_date>?", (routine, since)).fetchone()
            ok, total = int(ok or 0), int(total or 0)
            base = sessions if sessions is not None else total
            mark = "✅" if base and ok >= base else ("⚠️" if total else "❌")
            lines.append(f"  {mark} {label}: 정상 {ok}/{base}")
        c.close()
    except Exception as e:
        lines.append(f"  ❌ 시그널봇 기록 확인 불가 ({type(e).__name__})")

    if briefing_db:
        try:
            c = sqlite3.connect(f"file:{briefing_db}?mode=ro", uri=True)
            ok, total = c.execute(
                "SELECT SUM(telegram_ok=1), COUNT(*) FROM briefing_delivery_log "
                "WHERE kind='daily' AND run_date>?", (since,)).fetchone()
            c.close()
            lines.append(f"  {'✅' if (ok or 0) == (total or 0) and total else '⚠️'} 아침 브리핑 발송: {int(ok or 0)}/{int(total or 0)}")
        except Exception as e:
            lines.append(f"  ❌ 브리핑 기록 확인 불가 ({type(e).__name__})")

    result = None
    try:
        if Path(lab_results).exists():
            result = json.loads(Path(lab_results).read_text(encoding="utf-8"))
    except Exception:
        result = None
    if result and str(result.get("asof", "")) > since and result.get("summary"):
        lines.append(f"📊 새 검증 결과: {result['summary']}")
    else:
        lines.append("📊 새 검증 결과 없음")
    return "\n".join(lines)
