import logging
import smtplib
from datetime import datetime, timezone, timedelta
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

import requests

import config

_BOT_HEADER = "📰 [브리핑봇]\n"   # briefing-bot-server 식별 헤더


# ★ 2026-12-02: 발송마다 message_id 를 남긴다 (예전엔 brief 발송 ID가 전혀 없어 수신 검증 불가).
#   LAST_MESSAGE_IDS: 직전 send_telegram 호출의 조각별 message_id.
#   performance.db telegram_send_log 에 조각마다 1행 (kind=호출측 구분).
LAST_MESSAGE_IDS: list = []

import re as _re
_PLAIN_TAGS = _re.compile(r"</?(b|i|u|code|pre)>")   # parse_mode 없이 보내므로 태그가 그대로 보였다


def _log_send(kind, seq, total, ok, message_id, status, length):
    try:
        import sqlite3
        conn = sqlite3.connect(config.DB_PATH)
        conn.execute("""CREATE TABLE IF NOT EXISTS telegram_send_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT, sent_at TEXT, kind TEXT,
            chunk_seq INTEGER, chunk_total INTEGER, ok INTEGER,
            message_id INTEGER, http_status INTEGER, length INTEGER)""")
        conn.execute("INSERT INTO telegram_send_log (sent_at, kind, chunk_seq, chunk_total, ok,"
                     " message_id, http_status, length) VALUES (?,?,?,?,?,?,?,?)",
                     (datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
                      kind, seq, total, (-1 if (ok == -1 and not isinstance(ok, bool)) else int(bool(ok))),
                      message_id, status, length))   # ok=-1: 스위치로 꺼짐
        conn.commit()
        conn.close()
    except Exception as e:
        logging.error(f"[발송기록] telegram_send_log 기록 실패: {type(e).__name__}")


def send_telegram(message: str, kind: str = "misc") -> bool:
    LAST_MESSAGE_IDS.clear()
    # ★ 2026-12-02: 종류별 발송 스위치 (telegram_sends.py). 꺼진 종류는 기록만 남기고 True.
    try:
        from telegram_sends import enabled as _tg_enabled
        _on = _tg_enabled(kind)
    except Exception:
        _on = False
    if not _on:
        print(f"[발송 꺼짐] kind={kind} ({len(message)}자) — telegram_sends.py")
        _log_send(kind, 0, 0, -1, None, None, len(message))
        return True
    url = f"https://api.telegram.org/bot{config.TELEGRAM_TOKEN}/sendMessage"
    # 텔레그램 최대 4096자 제한으로 분할 발송
    tagged  = _BOT_HEADER + _PLAIN_TAGS.sub("", message)
    chunks = [tagged[i:i+4000] for i in range(0, len(tagged), 4000)]
    for n, chunk in enumerate(chunks, 1):
        try:
            res = requests.post(
                url,
                json={
                    "chat_id": config.TELEGRAM_CHAT_ID,
                    "text": chunk,
                },
                timeout=30,
            )
            if res.status_code != 200:
                print(f"Telegram send failed: status={res.status_code} {res.text[:200]}")
                _log_send(kind, n, len(chunks), False, None, res.status_code, len(chunk))
                return False
            try:
                mid = res.json().get("result", {}).get("message_id")
            except Exception:
                mid = None
            LAST_MESSAGE_IDS.append(mid)
            _log_send(kind, n, len(chunks), True, mid, 200, len(chunk))
        except Exception as e:
            # 예외 문자열에는 요청 URL(토큰 포함)이 들어간다 — 클래스명만 남긴다
            print(f"Telegram send error: {type(e).__name__}")
            _log_send(kind, n, len(chunks), False, None, None, len(chunk))
            return False

    return True


# ── 이메일 발송 잠정 중단 (2026-08-13 사용자 결정) ────────────
#   사유: Gmail 앱 비밀번호 만료로 매 발송마다 SMTP 534 오류가 누적됨.
#         텔레그램이 주 채널이므로 이메일은 잠정 중단한다.
#   재개: config.py에 EMAIL_ENABLED = True 를 두거나 아래 기본값을 True로.
#   ★ '비활성'과 '실패'를 구분한다 — 의도된 중단을 실패로 기록하면
#     조용한 실패(B유형) 감시가 오염된다. 비활성은 None을 반환한다.
def _email_enabled() -> bool:
    return bool(getattr(config, "EMAIL_ENABLED", False))


def send_email(subject: str, message: str):
    """반환: True=성공 / False=실패 / None=비활성(의도된 중단)"""
    if not _email_enabled():
        logging.info("[이메일] 비활성 상태 — 발송 생략 (config.EMAIL_ENABLED=False)")
        return None
    try:
        msg = MIMEMultipart("alternative")
        msg["Subject"] = subject
        msg["From"] = config.SMTP_USER
        msg["To"] = ", ".join(config.EMAIL_RECIPIENTS)

        html = f"""
<html>
<body style="font-family: Arial, sans-serif; background:#0f0f17; color:#e2e8f0; padding:20px;">
<div style="max-width:600px; margin:0 auto; background:#1a1a2e; padding:24px; border-radius:12px;">
<pre style="white-space: pre-wrap; color:#e2e8f0; font-size:14px; line-height:1.6;">
{message}
</pre>
</div>
</body>
</html>"""

        msg.attach(MIMEText(message, "plain", "utf-8"))
        msg.attach(MIMEText(html, "html", "utf-8"))

        with smtplib.SMTP_SSL("smtp.gmail.com", 465) as server:
            server.login(config.SMTP_USER, config.SMTP_PASSWORD)
            server.sendmail(config.SMTP_USER, config.EMAIL_RECIPIENTS, msg.as_string())

        logging.info("Email send succeeded")
        return True
    except Exception as e:
        logging.error(f"Email send error: {e}")
        return False


def send_all(message: str, subject: str | None = None, kind: str = "report") -> dict:
    if subject is None:
        subject = f"Investment briefing {datetime.now(timezone(timedelta(hours=9))).strftime('%Y.%m.%d')}"

    tg = send_telegram(message, kind=kind)
    em = send_email(subject, message)      # None이면 비활성 (실패 아님)
    return {
        "telegram": tg,
        "email": em,
        "email_status": ("sent" if em else "disabled" if em is None else "failed"),
    }


if __name__ == "__main__":
    from analyzer import analyze
    from collector import get_market_data

    data = get_market_data()
    msg = analyze(data)
    ok = send_telegram(msg)
    print("Telegram send succeeded" if ok else "Telegram send failed")
