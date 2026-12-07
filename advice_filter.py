"""매매 조언으로 읽히는 문장 사후 제거 — 금지어 목록은 여기 한 곳에서 관리한다.

배경(2026-12-02): 프로젝트 검증에서 비용 후 우위가 확인되지 않았다. 따라서 텔레그램
메시지 어디에도 매수·매도·진입·목표가·손절·추천·밸류에이션 판정(저평가/고평가)·
리스크/리워드 비율 같은 실행 조언이 나가면 안 된다. 프롬프트로 1차 금지하고,
LLM 이 어겨도 이 필터가 해당 '문장'을 떨어뜨린다.

부정형("추천 아님", "매수 후보가 아니라", "…지시 금지")은 안내 문구이므로 남긴다.
"""
from __future__ import annotations

import re

BANNED_TERMS = (
    "매수", "매도", "진입", "청산", "추천", "목표가", "목표 주가", "손절", "익절",
    "저평가", "고평가", "리스크/리워드", "리스크 리워드", "리워드", "손익비",
    "비중 확대", "비중 축소", "비중을 늘", "비중을 줄", "사야", "팔아야", "담아",
    "강력", "앙상블 신호",
)
_NEGATION = re.compile(r"(아님|아니|않|금지|없습니다|없음|불가)")
_SENT_SPLIT = re.compile(r"(?<=[.!?。])\s+|(?<=다\.)\s*")


def _is_advice(sentence: str) -> bool:
    for term in BANNED_TERMS:
        i = sentence.find(term)
        if i < 0:
            continue
        # 같은 문장 안에서 용어 뒤 15자 안에 부정형이 오면 안내 문구로 본다
        if _NEGATION.search(sentence[i:i + len(term) + 15]):
            continue
        return True
    return False


def drop_advice_sentences(text: str) -> tuple[str, list[str]]:
    """금지어가 든 문장을 줄 단위·문장 단위로 제거. (정리된 텍스트, 제거된 문장들) 반환."""
    if not text:
        return text, []
    removed, out_lines = [], []
    for line in text.split("\n"):
        if not _is_advice(line):
            out_lines.append(line)
            continue
        parts = [p for p in _SENT_SPLIT.split(line) if p is not None]
        kept = []
        for p in parts:
            if _is_advice(p):
                removed.append(p.strip())
            else:
                kept.append(p)
        kept_line = " ".join(k.strip() for k in kept if k.strip())
        # 목록 기호만 남거나 내용이 사라진 줄은 통째로 버린다
        if re.sub(r"[\s\-•·*0-9.)#>]+", "", kept_line):
            out_lines.append(kept_line)
    return "\n".join(out_lines), removed
