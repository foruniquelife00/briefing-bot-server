import ast, importlib.util, sys, unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch, Mock
from types import SimpleNamespace, ModuleType

ROOT=Path(__file__).resolve().parent
CODE_ROOT=ROOT/'patch' if (ROOT/'patch').is_dir() else ROOT
sys.path.insert(0,str(CODE_ROOT))
if CODE_ROOT != ROOT:
    sys.path.insert(1,str(ROOT.parents[1]))
from market_calendar import KST
from market_notice import build_market_notice


class MarketNoticeTests(unittest.TestCase):
    def test_kr_closed_us_open(self):
        text=build_market_notice(datetime(2026,9,25,6,50,tzinfo=KST))
        self.assertIn('한국 2026-09-25 — 휴장',text)
        self.assertIn('미국 현지일 2026-09-24 — 거래일',text)
        self.assertIn('다가오는 미국 현지일 2026-09-25 — 거래일',text)
        self.assertIn('다음 거래일 2026-09-28',text)

    def test_us_holiday_announced_before_and_after(self):
        before=build_market_notice(datetime(2026,9,7,6,50,tzinfo=KST))
        after=build_market_notice(datetime(2026,9,8,6,50,tzinfo=KST))
        self.assertIn('다가오는 미국 현지일 2026-09-07 — 휴장',before)
        self.assertIn('미국 현지일 2026-09-07 — 휴장',after)
        self.assertIn('한국 2026-09-08 — 거래일',after)
        self.assertIn('미국 최근 완료 거래일(달력 기준): 2026-09-04',after)

    def test_both_closed_and_shortened_us_session(self):
        text=build_market_notice(datetime(2026,12,25,6,50,tzinfo=KST))
        self.assertIn('한국 2026-12-25 — 휴장',text)
        self.assertIn('다가오는 미국 현지일 2026-12-25 — 휴장',text)
        self.assertIn('미국 현지일 2026-12-24 — 거래일 · 단축장',text)

    def test_dst_times_and_dates_are_explicit(self):
        summer=build_market_notice(datetime(2026,9,8,6,50,tzinfo=KST))
        winter=build_market_notice(datetime(2026,12,24,6,50,tzinfo=KST))
        self.assertIn('09/08 22:30~09/09 05:00',summer)
        self.assertIn('12/23 23:30~12/24 06:00',winter)

    def test_unknown_or_corrupt_calendar_does_not_claim_open(self):
        text=build_market_notice(datetime(2028,1,4,6,50,tzinfo=KST))  # 2026-12-02: 달력이 2027-12-31까지 확장됨
        self.assertIn('확인 불가',text)
        self.assertNotIn('— 거래일',text)
        with patch('market_notice.session',side_effect=ValueError('broken')):
            self.assertNotIn('— 거래일',build_market_notice(datetime(2026,9,8,6,50,tzinfo=KST)))

    def test_nontrading_message_contains_both_markets_even_without_quotes(self):
        spec=importlib.util.spec_from_file_location('notice_holiday',CODE_ROOT/'nontrading_brief.py')
        module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        factory=Mock(side_effect=RuntimeError('offline'))
        text=module.build_nontrading_brief(datetime(2026,9,25,6,50,tzinfo=KST),factory)
        self.assertEqual(text.count('📅 국장·미장 운영 안내'),1)
        self.assertIn('미국 현지일 2026-09-24',text)
        self.assertIn('최신 거래일 시세 확인 불가',text)

    def _run_briefing_env(self, status, tmpdir):
        """★ 2026-12-02: 새 발송 흐름 — 평일엔 아침 메시지 A 1건만, LLM 본문은 보내지 않는다."""
        tree=ast.parse((CODE_ROOT/'bot.py').read_text(encoding='utf-8'))
        fns=[n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name in ('run_briefing','_calendar_unknown_notice_once')]
        modules={n:ModuleType(n) for n in ['collector','analyzer','sender','delivery_status','morning_brief']}
        modules['collector'].get_market_data=lambda:{}
        modules['analyzer'].analyze_and_save=lambda data:'LLM body'
        sent=[]
        modules['sender'].send_telegram=lambda text,kind='misc':sent.append((kind,text)) or True
        modules['sender'].LAST_MESSAGE_IDS=[777]
        modules['morning_brief'].build_morning_brief=lambda:'A BODY'
        ds=modules['delivery_status'];ds.record=Mock();ds.SENT_FULL='sent_full';ds.FAILED_DELIVERY='failed_delivery';ds.FAILED_GEN='failed_gen'
        import logging
        from pathlib import Path
        env={'logging':logging,'Path':Path,'CAL_NOTICE_MARKER':Path(tmpdir)/'marker.txt'}
        exec(compile(ast.Module(body=fns,type_ignores=[]),'bot.py','exec'),env)
        now=datetime(2026,12,3,6,50,tzinfo=KST)
        with patch.dict(sys.modules,modules),patch('market_calendar.session',return_value={'status':status}),patch('market_calendar.now_kst',return_value=now):
            env['run_briefing']()
            env['run_briefing']()   # 같은 날 재실행: 달력 알림은 1회만
        return sent, ds.record

    def test_open_day_sends_only_morning_message_a(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            sent,rec=self._run_briefing_env('OPEN_SESSION',d)
        self.assertEqual(sent,[('daily','A BODY'),('daily','A BODY')])
        self.assertNotIn('LLM body',[t for _,t in sent])
        self.assertEqual(rec.call_args.kwargs['telegram_message_id'],777)

    def test_closed_day_sends_nothing(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            sent,rec=self._run_briefing_env('CLOSED',d)
        self.assertEqual(sent,[])
        self.assertEqual(rec.call_args.kwargs['final_delivery_status'],'skipped_market_closed')

    def test_unknown_calendar_one_line_notice_once(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            sent,rec=self._run_briefing_env('UNKNOWN',d)
        self.assertEqual(len(sent),1)
        self.assertEqual(sent[0][0],'failure')
        self.assertIn('거래일 확인 불가',sent[0][1])
        self.assertNotIn('휴장',sent[0][1])


if __name__=='__main__':unittest.main(verbosity=2)
