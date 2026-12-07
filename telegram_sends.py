"""텔레그램 발송 스위치 — 브리핑봇이 '무엇을 사용자에게 보내는가'를 여기 한 곳에서 정한다.

2026-12-02 사용자 결정: "증권사 앱 브리핑보다 낫지 않으면 불편한 정보만 넘친다" →
평일 아침 1건 + 문제 있을 때만 장애 알림 + 토요일 검증 노트 1건으로 줄인다.

- 꺼진 종류는 텔레그램 발송만 건너뛰고 로그(telegram_send_log, kind=…, ok=-1)만 남긴다.
- 보고서(주간·금요일·월간)는 꺼져 있으면 LLM 생성 자체를 하지 않는다(비용·노이즈).
- 다시 켜려면 값을 True로 바꾸거나 환경변수 TELEGRAM_SEND_<종류 대문자>=1.
- 사용자 명령(/목록 등)에 대한 응답(bot.send_message)은 사용자가 요청한 것이므로 스위치 대상 아님.

종류              | 시각(KST)               | 내용                                   | 상태
daily             | 평일 06:50              | 아침 메시지 A (미국 마감·KOSPI·일정·경고) | 켜짐
weekly_note       | 토 08:00                | 전략 검증 진행 노트 C                   | 켜짐
failure           | 문제 발생 시(하루 1회)  | 브리핑 생성·발송 실패, 전체 차단          | 켜짐
report_blocked    | 보고서 차단 시          | 보고서 차단 알림                        | 켜짐
nontrading        | 휴장일 06:50            | 휴장 안내                              | 꺼짐 (휴장일엔 아무것도 안 보냄)
weekly            | 화 07:20                | 주간 뉴스레터(LLM)                      | 꺼짐
friday            | 금 23:00                | 금요일 마감 리포트(LLM)                 | 꺼짐
monthly           | 매월 1일 07:20          | 월간 리포트(LLM)                        | 꺼짐
alert             | 장중 30분               | 감시종목 ±5% 급등락                     | 꺼짐
alert_unreliable  | 장중                    | 급등락 시세 확인 불가 안내               | 꺼짐
redact_notice     | 아침                    | 문장 제거 안내                          | 꺼짐
misc              | -                       | 종류 미지정 발송                         | 꺼짐
"""
import os

SENDS = {
    "daily": True,
    "weekly_note": True,
    "failure": True,
    "report_blocked": True,
    "nontrading": False,
    "weekly": False,
    "friday": False,
    "monthly": False,
    "alert": False,
    "alert_unreliable": False,
    "redact_notice": False,
    "misc": False,
}


def enabled(kind: str) -> bool:
    env = os.getenv(f"TELEGRAM_SEND_{kind.upper()}")
    if env is not None:
        return env.strip().lower() in ("1", "true", "yes", "on")
    return SENDS.get(kind, False)
