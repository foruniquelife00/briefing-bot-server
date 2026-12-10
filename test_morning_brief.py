"""아침 메시지 A — KOSPI 야후→FDR 폴백 (2026-12-10 'KOSPI 데이터 없음' 사고 재현)."""
import logging
import unittest
from datetime import datetime
from unittest.mock import patch

import pandas as pd

import morning_brief as mb
from market_calendar import KST

NOW = datetime(2026, 12, 10, 6, 50, tzinfo=KST)
KR_DAY = "2026-12-09"
US_DAY = "2026-12-09"


def _series(last_day: str, n: int = 260, last_value: float = 5260.88):
    idx = pd.bdate_range(end=last_day, periods=n, tz="Asia/Seoul")
    vals = [5000 + i for i in range(n - 1)] + [last_value]
    return pd.Series(vals, index=idx, dtype=float)


class FakeTicker:
    def __init__(self, data):
        self.data = data

    def __call__(self, code):
        series = self.data.get(code)
        outer = self

        class T:
            def history(self, **kw):
                if series is None:
                    raise RuntimeError("no data")
                return pd.DataFrame({"Close": series})
        return T()


def _us():
    return {c: _series(US_DAY, 30) for c in ("^GSPC", "^IXIC", "^SOX", "^VIX", "KRW=X")}


class KospiFallbackTests(unittest.TestCase):
    def setUp(self):
        p1 = patch.object(mb, "latest_completed_session",
                          side_effect=lambda now, cal: KR_DAY if cal == "XKRX" else US_DAY)
        p2 = patch.object(mb, "session", return_value={"status": "CLOSED"})
        for p in (p1, p2):
            p.start()
            self.addCleanup(p.stop)

    def build(self, yahoo_kospi, fallback):
        data = _us()
        if yahoo_kospi is not None:
            data["^KS11"] = yahoo_kospi
        return mb.build_morning_brief(now=NOW, ticker_factory=FakeTicker(data),
                                      events_fn=lambda: [], kospi_fallback=fallback)

    def test_yahoo_fresh_uses_yahoo(self):
        called = []
        msg = self.build(_series(KR_DAY), lambda s, e: called.append(1))
        self.assertIn("🇰🇷 KOSPI 5,260.88", msg)
        self.assertNotIn("위험등급 산출 불가", msg)
        self.assertEqual(called, [])

    def test_yahoo_stale_falls_back_to_fdr(self):
        """12/10 사고: 야후 마지막 행이 12/08 → FDR 값으로 채운다."""
        with self.assertLogs(level=logging.WARNING) as cm:
            msg = self.build(_series("2026-12-08"), lambda s, e: _series(KR_DAY))
        self.assertIn("🇰🇷 KOSPI 5,260.88", msg)
        self.assertIn("12/09 종가", msg)
        self.assertNotIn("위험등급 산출 불가", msg)
        self.assertTrue(any("FDR 사용" in m for m in cm.output))

    def test_yahoo_error_falls_back_to_fdr(self):
        msg = self.build(None, lambda s, e: _series(KR_DAY))
        self.assertIn("🇰🇷 KOSPI 5,260.88", msg)

    def test_both_stale_shows_no_data_and_logs_error(self):
        with self.assertLogs(level=logging.ERROR) as cm:
            msg = self.build(_series("2026-12-08"), lambda s, e: _series("2026-12-08"))
        self.assertIn("KOSPI 데이터 없음", msg)
        self.assertIn("위험등급 산출 불가", msg)
        self.assertTrue(any("종가 확보 실패" in m and "야후" in m and "FDR" in m for m in cm.output))

    def test_fallback_rows_after_kr_day_are_cut(self):
        """FDR가 오늘(미완료) 행까지 주면 잘라내고 kr_day 종가를 쓴다."""
        s = pd.concat([_series(KR_DAY), pd.Series([9999.0], index=pd.DatetimeIndex(["2026-12-10"], tz="Asia/Seoul"))])
        msg = self.build(_series("2026-12-08"), lambda a, b: s)
        self.assertIn("🇰🇷 KOSPI 5,260.88", msg)

    def test_fallback_zero_value_rejected(self):
        with self.assertLogs(level=logging.ERROR):
            msg = self.build(None, lambda a, b: _series(KR_DAY, last_value=0.0))
        self.assertIn("KOSPI 데이터 없음", msg)


if __name__ == "__main__":
    unittest.main()
