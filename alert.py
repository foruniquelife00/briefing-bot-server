import yfinance as yf
import json
import os
from pathlib import Path
from datetime import datetime, timezone, timedelta
from watchlist import load_watchlist, STOCK_MAP
from alert_quote_guard import validate_kr_quote
# ★ requests / config 직접 import 제거 (2026-09-04)
#   자체 requests.post로 텔레그램을 발송하던 코드가 버그의 원인이었다.
#   발송은 sender.send_telegram(검증된 경로)에 위임한다 — check_alerts()에서 지연 import.

BASE_DIR = Path(__file__).resolve().parent
ALERT_LOG_FILE      = str(BASE_DIR / "alert_log.json")
ALERT_SETTINGS_FILE = str(BASE_DIR / "alert_settings.json")
# ★ 2026-09-04 — "확신 있는 것만" 기준으로 상향 (사용자 결정: "정보가 난무함")
#   ±3%는 코스피 개별종목에서 흔해 34종목 감시 시 하루 10~30건이 발생한다.
#   임계값을 올려 '확실히 특이한 움직임'만 남긴다. 종목별 개별 설정
#   (alert_settings.json)은 그대로 우선 적용되므로 필요한 종목만 낮출 수 있다.
DEFAULT_THRESHOLD   = 5.0  # 기본 임계값 5% (이전 3%)

# 한 번의 스캔에서 개별 발송할 최대 건수. 초과하면 요약 1건으로 묶는다.
# 변동성이 큰 날(예: 2026-07-28 KOSPI -10.84%)에는 감시 종목 대부분이 임계값을
# 넘길 수 있고, 그때 개별 발송하면 메시지 폭탄이 된다.
MAX_INDIVIDUAL_ALERTS = 5

QUOTE_REJECT_LIMIT = 0.5   # 시세 거부 비율이 이보다 크면 '확인 불가'
_UNRELIABLE_KEY = "__quote_unreliable_notice__"


def _notify_unreliable_once(today: str, rejected: int, checked: int, sender=None) -> bool:
    """시세 신뢰 불가 공지 — 하루 1회 (alert_log 에 날짜 기록, 발송 성공 후에만)."""
    log = load_alert_log()
    if log.get(_UNRELIABLE_KEY) == today:
        return False
    if sender is None:
        from sender import send_telegram
        sender = lambda m: send_telegram(m, kind="alert_unreliable")
    ok = bool(sender(f"⚠️ 급등락 알림 확인 불가 ({today})\n"
                     f"감시 종목 {checked}개 중 {rejected}개 시세가 지연·불일치로 거부됐습니다.\n"
                     "오늘 급등락 알림이 빠질 수 있습니다. (가격 사실 통보 기능의 상태 안내)"))
    if ok:
        log[_UNRELIABLE_KEY] = today
        save_alert_log(log)
    return ok


def load_alert_log() -> dict:
    if os.path.exists(ALERT_LOG_FILE):
        with open(ALERT_LOG_FILE, "r") as f:
            return json.load(f)
    return {}

def save_alert_log(log: dict):
    with open(ALERT_LOG_FILE, "w") as f:
        json.dump(log, f, ensure_ascii=False, indent=2)

def load_alert_settings() -> dict:
    """종목별 개인화 임계값 로드"""
    if os.path.exists(ALERT_SETTINGS_FILE):
        with open(ALERT_SETTINGS_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    return {}

def save_alert_settings(settings: dict):
    with open(ALERT_SETTINGS_FILE, "w", encoding="utf-8") as f:
        json.dump(settings, f, ensure_ascii=False, indent=2)

def set_alert_threshold(name: str, threshold: float) -> str:
    """종목 알림 임계값 설정"""
    if name not in STOCK_MAP:
        return f"❌ '{name}' 는 지원하지 않는 종목이에요."
    if threshold < 1 or threshold > 20:
        return f"❌ 임계값은 1~20% 사이로 설정해주세요."
    settings = load_alert_settings()
    settings[name] = threshold
    save_alert_settings(settings)
    return f"✅ '{name}' 알림 임계값을 ±{threshold}%로 설정했어요."

def delete_alert_threshold(name: str) -> str:
    """종목 알림 임계값 삭제 (기본값으로 복원)"""
    settings = load_alert_settings()
    if name not in settings:
        return f"⚠️ '{name}' 는 개인 설정이 없어요. (기본값 ±{DEFAULT_THRESHOLD}% 적용 중)"
    del settings[name]
    save_alert_settings(settings)
    return f"✅ '{name}' 알림 설정을 삭제했어요. (기본값 ±{DEFAULT_THRESHOLD}%로 복원)"

def get_alert_settings_text() -> str:
    """현재 알림 설정 목록"""
    settings  = load_alert_settings()
    watchlist = load_watchlist()

    lines = [f"🔔 알림 임계값 설정\n(기본값: ±{DEFAULT_THRESHOLD}%)\n"]

    custom = {k: v for k, v in settings.items() if k in watchlist}
    default = [s for s in watchlist if s not in settings]

    if custom:
        lines.append("⚙️ 개인 설정")
        for name, val in custom.items():
            lines.append(f"  • {name}: ±{val}%")

    if default:
        lines.append(f"\n📋 기본값 적용 ({len(default)}개)")
        lines.append(f"  ±{DEFAULT_THRESHOLD}% 적용 중")

    lines.append("\n명령어: /알림설정 종목명 숫자 | /알림삭제 종목명")
    return "\n".join(lines)

def is_market_hours() -> bool:
    from market_calendar import is_open_now
    return is_open_now()


def already_alerted(name: str, today: str) -> bool:
    log = load_alert_log()
    return log.get(name) == today

def mark_alerted(name: str, today: str):
    """
    '오늘 이 종목 알림을 이미 보냈다'고 기록만 한다. 발송은 하지 않는다.

    ★ 2026-09-04 수정 — 이 함수가 기록과 발송을 겸하면서 3중 실패가 있었다:
        1) 미정의 변수 `message`를 참조해 NameError → 알림이 실제로 발송되지 않음
        2) 그런데 save_alert_log()가 먼저 실행되어 '오늘 보냄'으로 기록 → 재시도 차단
        3) 호출측은 그대로 "알림 발송" 로그를 출력 → 성공처럼 보임
      except가 NameError를 삼켜 몇 달간 조용히 미발송 상태였다.
      → 발송 책임을 sender.send_telegram(검증된 경로: HTTP status 확인·bool 반환)으로
        옮기고, 이 함수는 기록만 한다. 기록은 '발송 성공 후'에만 호출한다.
      (CLAUDE.md 보고 원칙: "완료 로그 ≠ 성공", "실패는 조용히 넘기지 않는다")
    """
    log = load_alert_log()
    log[name] = today
    save_alert_log(log)

def check_alerts():
    """워치리스트 전체 스캔 후 급등락 알림"""
    if not is_market_hours():
        print("장 시간 외 — 스킵")
        return

    today     = datetime.now(timezone(timedelta(hours=9))).strftime("%Y-%m-%d")
    watchlist = load_watchlist()
    settings  = load_alert_settings()
    alerts    = []

    # ★ 티커가 '그 종목'을 가리키는지 독립 소스(FDR)로 하루 1회 확인 (2026-09-10).
    #   아래 ±30% 가드만으로는 부족하다 — yfinance 가 last·prev 를 둘 다
    #   다른 종목 값으로 주면 등락률이 정상 범위로 나와 가드를 통과한다.
    #   FDR 이 죽어도 알림을 막지 않는다(판단 보류). 검증 실패는 알림보다 덜 중요하다.
    try:
        from ticker_verify import unreliable_today
        unreliable = unreliable_today()
    except Exception as e:
        print(f"  [티커검증] 생략(알림은 계속): {e}")
        unreliable = set()

    checked, rejected = 0, 0   # ★ 2026-12-02: 시세 거부 비율 집계
    for name in watchlist:
        ticker = STOCK_MAP.get(name)
        if not ticker:
            continue
        if already_alerted(name, today):
            continue
        checked += 1
        if ticker in unreliable:
            print(f"  [급등락] {name}({ticker}) 티커 검증 실패 — 발송 생략")
            continue

        # 종목별 임계값 (개인 설정 or 기본값)
        threshold = settings.get(name, DEFAULT_THRESHOLD)

        try:
            t      = yf.Ticker(ticker)
            info   = t.fast_info
            price  = info.last_price
            prev   = info.regular_market_previous_close
            is_kr  = ticker.endswith(".KS") or ticker.endswith(".KQ")
            quote_at = None
            if is_kr:
                # Missing timestamps and provider failures must not reuse an old quote.
                quote_at = validate_kr_quote(ticker, t.get_history_metadata(), price, prev)
            rate   = (price - prev) / prev * 100

            # ★ 2026-09-10 사고 방어 — 국내주식 가격제한폭은 ±30% 다.
            #   그보다 큰 값은 시장 움직임이 아니라 **데이터 오류**다.
            #   에코프로비엠(코스닥)이 247540.KS 로 매핑돼 yfinance 가
            #   전혀 다른 종목 가격(194,000 / 실제 118,700)을 돌려줬고,
            #   +68.84% 가 임계 ±5% 를 매일 넘어 알림이 반복 발송됐다.
            #   티커 매핑은 고쳤지만, 같은 종류의 오류가 다시 나도
            #   **쓰레기 값이 사용자에게 도달하지 않도록** 여기서 막는다.
            if is_kr and abs(rate) > 30.0:
                print(f"  [급등락] {name}({ticker}) 등락 {rate:+.1f}% — "
                      f"가격제한폭(±30%) 초과. 데이터 오류로 판단해 발송 생략 "
                      f"(현재가 {price} / 기준가 {prev})")
                continue

            if abs(rate) < threshold:
                continue

            arrow  = "🚀" if rate >= 5 else "▲" if rate > 0 else "💥" if rate <= -5 else "▼"
            fmt    = lambda x: f"{int(x):,}원" if is_kr else f"${x:.2f}"

            high52 = info.year_high
            low52  = info.year_low
            extra  = ""
            if price >= high52 * 0.98:
                extra = "\n  🏆 52주 신고가 근접!"
            elif price <= low52 * 1.02:
                extra = "\n  ⚠️ 52주 신저가 근접!"

            msg = (
                f"🚨 급등락 알림\n"
                f"━━━━━━━━━━━━━━━━━━━━━\n"
                f"{arrow} {name} ({ticker})\n"
                f"  현재가: {fmt(price)}\n"
                f"  등락:   {rate:+.2f}% (임계값 ±{threshold}%){extra}\n"
                f"  기준가: {fmt(prev)}\n"
                + (f"  시세 기준: {quote_at:%Y-%m-%d %H:%M:%S} KST\n" if quote_at else "") +
                f"━━━━━━━━━━━━━━━━━━━━━\n"
                f"※ 가격 변동 사실 통보입니다. 매매 판단이 아닙니다."
            )
            # 세 번째 항목은 요약용 한 줄 (건수 초과 시 묶음 발송에 사용)
            stamp = f" · {quote_at:%Y-%m-%d %H:%M:%S} KST" if quote_at else ""
            alerts.append((name, msg, f"{arrow} {name} {rate:+.2f}%  {fmt(price)}{stamp}"))

        except Exception as e:
            rejected += 1
            print(f"{name} 오류: {e}")

    # ★ 2026-12-02: 시세 대부분이 거부(stale_intraday_quote 등)된 스캔을 '급등락 없음'으로
    #   기록하지 않는다 — 큰 장에서 알림이 조용히 빠질 수 있다. 50% 초과면 '확인 불가'로 남기고
    #   장중 하루 1회만 짧게 알린다.
    if checked and rejected / checked > QUOTE_REJECT_LIMIT:
        print(f"급등락 확인 불가 — 시세 거부 {rejected}/{checked}")
        notified = _notify_unreliable_once(today, rejected, checked)
        if not alerts:
            return {"attempted": 0, "sent": 0, "failed": 0, "errors": [],
                    "status": "확인 불가", "rejected": rejected, "checked": checked,
                    "notified": notified}

    if not alerts:
        print(f"급등락 없음 ({len(watchlist)}개 스캔)")
        return {"attempted": 0, "sent": 0, "failed": 0, "errors": [], "status": "급등락 없음"}

    # ── 정보 난무 방지: 건수가 많으면 개별 발송 대신 요약 1건 (2026-09-04) ──
    if len(alerts) > MAX_INDIVIDUAL_ALERTS:
        names = [a[0] for a in alerts]
        summary = (
            f"🚨 급등락 {len(alerts)}건 (임계 ±{DEFAULT_THRESHOLD}% 기준)\n"
            f"━━━━━━━━━━━━━━━━━━━━━\n"
            + "\n".join(a[2] for a in alerts) + "\n"
            f"━━━━━━━━━━━━━━━━━━━━━\n"
            f"※ 변동 폭이 큰 장입니다. 가격 사실 통보이며 매매 판단이 아닙니다.\n"
            f"   종목 판단은 07:00 시그널봇의 관심목록을 확인하세요."
        )
        print(f"급등락 {len(alerts)}건 → 요약 1건으로 묶어 발송")
        return dispatch_alerts([(names, summary)], today)

    return dispatch_alerts([(a[0], a[1]) for a in alerts], today)


def dispatch_alerts(alerts: list, today: str, sender=None) -> dict:
    """
    급등락 알림 발송 → **성공한 것만** 기록.

    ★ 2026-09-04 신설 — 순서가 이 함수의 존재 이유다.
      기록을 먼저 하면 발송 실패 시 그날 재시도가 영구히 막힌다(직전 버그의 핵심).
      반드시 '발송 성공 확인 → 기록' 순서를 지킨다.

    alerts: [(종목명, 메시지), ...]
            종목명 자리에 리스트를 넣으면 그 종목들을 한 메시지로 묶어 발송하고,
            성공 시 리스트의 모든 종목을 기록한다(요약 발송용).
    sender: 발송 함수(msg)->bool. 기본값은 sender.send_telegram.
            테스트에서 주입할 수 있도록 인자로 분리했다.
    반환: {"attempted","sent","failed","errors"}
    실패가 1건이라도 있으면 RuntimeError — 조용히 넘기지 않는다.
    """
    if sender is None:
        from sender import send_telegram   # 헤더·4096자 분할·상태확인 포함
        sender = lambda m: send_telegram(m, kind="alert")

    sent = failed = 0
    errors = []
    for name, msg in alerts:
        names = [name] if isinstance(name, str) else list(name)
        label = name if isinstance(name, str) else f"{len(names)}건 묶음"
        if sender(msg):
            for n in names:
                mark_alerted(n, today)         # ★ 성공했을 때만 '보냄' 기록
            sent += 1
            print(f"알림 발송 성공: {label}")
        else:
            failed += 1
            errors.extend(names)
            # 기록하지 않으므로 다음 30분 주기에 자동 재시도된다
            print(f"[ERROR] 알림 발송 실패: {label} — 미기록(다음 주기 재시도)")

    result = {"attempted": len(alerts), "sent": sent,
              "failed": failed, "errors": errors}
    if failed:
        # 조용히 넘기지 않는다 — 호출측(bot.run_alert)이 logging.error로 남긴다
        raise RuntimeError(
            f"급등락 알림 발송 실패 {failed}/{len(alerts)}건: {', '.join(errors)}")
    return result

if __name__ == "__main__":
    print(get_alert_settings_text())
    print(f"\n장 시간 여부: {is_market_hours()}")
