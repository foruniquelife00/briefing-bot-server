"""로그·표준출력에서 텔레그램 봇 토큰을 가린다 (2026-12-02 토큰 노출 사고 대응).

requests 예외 메시지에는 요청 URL(…/bot<TOKEN>/getUpdates)이 그대로 들어간다.
briefing.log 에 150줄이 평문으로 남았다. install() 은
  - root logger 의 모든 handler 에 마스킹 필터를 달고
  - sys.stdout / sys.stderr(systemd 가 bot.log·timer.log 로 append)를 마스킹 래퍼로 감싼다.
"""
from __future__ import annotations

import logging
import re
import sys

TOKEN_RE = re.compile(r"bot\d{6,}:[A-Za-z0-9_-]{20,}")
BARE_TOKEN_RE = re.compile(r"\b\d{8,10}:[A-Za-z0-9_-]{30,}\b")
MASK = "bot<REDACTED>"


def redact(text: str) -> str:
    if not isinstance(text, str):
        return text
    text = TOKEN_RE.sub(MASK, text)
    return BARE_TOKEN_RE.sub("<REDACTED>", text)


def safe_exc(e: BaseException) -> str:
    """예외를 URL 없이 요약: 예외 클래스 + (있으면) HTTP 상태코드."""
    status = getattr(getattr(e, "response", None), "status_code", None)
    return f"{type(e).__name__}" + (f" status={status}" if status else "")


class RedactFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        try:
            msg = record.getMessage()
        except Exception:
            return True
        red = redact(msg)
        if red != msg:
            record.msg, record.args = red, ()
        if record.exc_text:
            record.exc_text = redact(record.exc_text)
        return True


class _RedactStream:
    def __init__(self, stream):
        self._s = stream

    def write(self, s):
        return self._s.write(redact(s))

    def __getattr__(self, name):
        return getattr(self._s, name)


def install() -> None:
    root = logging.getLogger()
    for h in root.handlers:
        if not any(isinstance(f, RedactFilter) for f in h.filters):
            h.addFilter(RedactFilter())
    if not isinstance(sys.stdout, _RedactStream):
        sys.stdout = _RedactStream(sys.stdout)
    if not isinstance(sys.stderr, _RedactStream):
        sys.stderr = _RedactStream(sys.stderr)
