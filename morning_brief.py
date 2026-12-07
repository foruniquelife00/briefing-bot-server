"""아침 메시지 A — 평일 06:50 KST, 결정적(LLM 없음), 15줄 이내.

2026-12-02 사용자 결정: 증권사 앱 브리핑보다 나은 것만 보낸다.
  - 미국 마감(S&P500·나스닥·필라델피아 반도체·VIX), 원/달러
  - KOSPI 직전 완료 거래일 종가 (아침 'KOSPI 0' 사고 대응: 완료 거래일까지 자른 값만)
  - 오늘 미국 주요 경제지표 발표(FRED, 검증된 일정만)
  - 우리 경고: 시장 위험등급 3~4 (RISK_OVERLAY_V1 휴리스틱과 같은 임계) / 과열 시 '추격 매수 주의'
  - 없는 숫자는 '데이터 없음'. 0으로 쓰지 않는다. 종목 추천·밸류에이션 판정·신뢰도 점수 없음.
"""
from __future__ import annotations

from datetime import datetime, timedelta

from market_calendar import KST, latest_completed_session, now_kst, session

WEEKDAY = "월화수목금토일"

# stock-signal data/risk_overlay.py RISK_OVERLAY_V1_HEURISTIC 와 같은 상수 (2010~2026-06 사전표본 고정)
VOL_HI, VOL_MID = 1.59, 1.15
GAP_HI, GAP_MID, GAP_LO = 30.0, 20.0, 10.0
LEVEL_PROB = {1: 4.9, 2: 5.8, 3: 18.3, 4: 57.0}


def _history(ticker_factory, code, end_day: str, days: int = 20):
    """end_day(포함)까지의 일별 종가. 완료되지 않은 이후 행은 잘라낸다."""
    start = (datetime.fromisoformat(end_day) - timedelta(days=days)).date().isoformat()
    end = (datetime.fromisoformat(end_day) + timedelta(days=1)).date().isoformat()
    h = ticker_factory(code).history(start=start, end=end, auto_adjust=False)
    close = h["Close"].dropna()
    close = close[[d.strftime("%Y-%m-%d") <= end_day for d in close.index]]
    return close


def _quote(ticker_factory, code, expected: str | None):
    """(종가, 전일대비%) — 마지막 행이 expected 완료 거래일이 아니면 None."""
    try:
        if not expected:
            return None
        c = _history(ticker_factory, code, expected)
        if len(c) < 2 or c.index[-1].strftime("%Y-%m-%d") != expected:
            return None
        last, prev = float(c.iloc[-1]), float(c.iloc[-2])
        if last <= 0 or prev <= 0:
            return None
        return last, (last / prev - 1) * 100
    except Exception:
        return None


def _fx(ticker_factory):
    """원/달러 — 가장 최근 관측(날짜 표기). 실패 시 None."""
    try:
        h = ticker_factory("KRW=X").history(period="10d", auto_adjust=False)["Close"].dropna()
        if len(h) < 2:
            return None
        last, prev = float(h.iloc[-1]), float(h.iloc[-2])
        if last <= 0 or prev <= 0:
            return None
        return last, (last / prev - 1) * 100, h.index[-1].strftime("%m/%d")
    except Exception:
        return None


def risk_level(closes) -> dict | None:
    """KOSPI 종가 시계열(완료 거래일까지) → 위험등급 1~4. 표본 부족이면 None."""
    if closes is None or len(closes) < 210:
        return None
    ret = closes.pct_change() * 100
    gap = float((closes.iloc[-1] / closes.tail(200).mean() - 1) * 100)
    vol20 = float(ret.tail(20).std())
    rc = bool((ret.tail(5) <= -3).any())
    if gap >= GAP_HI or (rc and vol20 >= VOL_HI):
        lvl = 4
    elif vol20 >= VOL_HI or gap >= GAP_MID or rc:
        lvl = 3
    elif vol20 >= VOL_MID or gap >= GAP_LO:
        lvl = 2
    else:
        lvl = 1
    factors = []
    if gap >= GAP_LO:
        factors.append(f"200일선 대비 {gap:+.1f}%")
    if vol20 >= VOL_MID:
        factors.append(f"20일 변동성 {vol20:.2f}%")
    if rc:
        factors.append("최근 5일 내 -3% 급락")
    return {"level": lvl, "gap": gap, "vol20": vol20, "recent_crash": rc, "factors": factors}


def _fmt(q, digits=2, suffix=""):
    if q is None:
        return "데이터 없음"
    return f"{q[0]:,.{digits}f}{suffix} ({q[1]:+.2f}%)"


def _us_events_today(kst_day: str, events_fn=None) -> str | None:
    """오늘(KST 날짜 = 미국 현지 같은 날) 발표 예정인 주요 미국 지표. 확인 실패 시 None."""
    try:
        if events_fn is None:
            from eco_calendar import get_fred_calendar as events_fn
        events = events_fn()
        if events is None:
            return None
        names = [e["event"] for e in events if e.get("raw_date") == kst_day]
        return ", ".join(names) if names else "주요 발표 없음"
    except Exception:
        return None


def build_morning_brief(now=None, ticker_factory=None, events_fn=None) -> str:
    now = now or now_kst()
    if ticker_factory is None:
        import yfinance as yf
        ticker_factory = yf.Ticker
    day = now.astimezone(KST).date().isoformat()
    head = f"☀️ 아침 브리핑 | {day} ({WEEKDAY[now.astimezone(KST).weekday()]})"

    try:
        us_day = latest_completed_session(now, "XNYS")
    except Exception:
        us_day = None
    try:
        kr_day = latest_completed_session(now, "XKRX")
    except Exception:
        kr_day = None

    spx = _quote(ticker_factory, "^GSPC", us_day)
    ndx = _quote(ticker_factory, "^IXIC", us_day)
    sox = _quote(ticker_factory, "^SOX", us_day)
    vix = _quote(ticker_factory, "^VIX", us_day)
    fx = _fx(ticker_factory)

    kospi_q, risk = None, None
    if kr_day:
        try:
            closes = _history(ticker_factory, "^KS11", kr_day, days=400)
            if len(closes) >= 2 and closes.index[-1].strftime("%Y-%m-%d") == kr_day:
                last, prev = float(closes.iloc[-1]), float(closes.iloc[-2])
                if last > 0 and prev > 0:
                    kospi_q = (last, (last / prev - 1) * 100)
                    risk = risk_level(closes)
        except Exception:
            pass

    us_label = f"{us_day[5:].replace('-', '/')}" if us_day else "날짜 확인 불가"
    kr_label = f"{kr_day[5:].replace('-', '/')}" if kr_day else "날짜 확인 불가"
    lines = [
        head,
        f"🇺🇸 미국 마감 ({us_label})",
        f"  S&P500 {_fmt(spx)} · 나스닥 {_fmt(ndx)}",
        f"  반도체(SOX) {_fmt(sox)} · VIX {_fmt(vix)}",
        "  원/달러 " + (f"{fx[0]:,.1f}원 ({fx[1]:+.2f}%, {fx[2]})" if fx else "데이터 없음"),
        f"🇰🇷 KOSPI {_fmt(kospi_q)} — {kr_label} 종가",
    ]

    st = session(day)
    if st.get("status") == "OPEN_SESSION":
        try:
            o = datetime.fromisoformat(st["open"]).astimezone(KST)
            c = datetime.fromisoformat(st["close"]).astimezone(KST)
            special = "" if (o.hour, o.minute, c.hour, c.minute) == (9, 0, 15, 30) else " ⚠️ 특별 운영시간"
            lines.append(f"🕘 오늘 국내 정규장 {o:%H:%M}~{c:%H:%M}{special}")
        except Exception:
            lines.append("🕘 오늘 국내 정규장: 운영시간 확인 필요")
    else:
        lines.append("🕘 오늘 국내 장 운영시간 확인 필요")

    ev = _us_events_today(day, events_fn)
    lines.append("📅 오늘 미국 지표: " + (ev if ev is not None else "데이터 없음"))

    if risk is None:
        lines.append("⚠️ 우리 경고: 위험등급 산출 불가(지수 데이터 없음)")
    elif risk["level"] >= 3:
        lab = {3: "🟠 3단계(위험)", 4: "🔴 4단계(고위험)"}[risk["level"]]
        lines.append(f"⚠️ 우리 경고: 시장 위험등급 {lab} — {', '.join(risk['factors']) or '복합 요인'}")
        lines.append(f"  과거 이 등급의 10거래일 내 -3% 급락일 비율 {LEVEL_PROB[risk['level']]}% (휴리스틱, 예측 아님)")
        if risk["gap"] >= GAP_MID:
            lines.append("  과열 구간 — 추격 매수 주의")
    else:
        lines.append("✅ 우리 경고: 특이 경고 없음 (시장 위험등급 1~2단계)")

    lines.append("※ 관찰 정보입니다. 종목 추천·매매 지시가 아닙니다.")
    return "\n".join(lines)
