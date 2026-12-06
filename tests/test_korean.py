"""Korean mode: the bot's own messages are translated, and Claude answers in Korean."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from app.ask import ask
from tests.test_round3 import FakeClaude, engine_at_setup

ROOT = Path(__file__).resolve().parents[1]

SAMPLES = {
    "skipped: bot paused": "건너뜀: 봇 일시정지 중",
    "blocked by risk: max open positions reached (3)": "위험 관리로 차단: 최대 보유 종목 수 도달 (3개)",
    "trailing stop hit (1.23 ≤ 1.25) [real-time]": "추적 손절가 도달 (1.23 ≤ 1.25) [실시간]",
    "Grid XRPUSDT buy step 2/10": "그리드 XRPUSDT 매수 단계 2/10",
    "funding 0.012%/8h — longs are crowded": "펀딩비 0.012%/8시간 — 매수 포지션 과열",
    "no event today · next: FOMC rate decision on 2026-12-16": "오늘 일정 없음 · 다음: 2026-12-16 FOMC 금리 결정",
    "trend mode (ADX 31): fast EMA crossed above slow EMA, but RSI 74 is overbought":
        "추세 모드 (ADX 31): 단기 EMA가 장기 EMA 위로 올라감, 하지만 RSI 74 과매수",
}


def test_bot_messages_translate_to_korean():
    node = shutil.which("node")
    if not node:
        pytest.skip("node not installed")
    script = (
        "global.window={I18N:{},confirm(){}};global.localStorage={getItem:()=>'ko'};"
        "global.document={documentElement:{},body:null,addEventListener(){}};"
        f"require({json.dumps(str(ROOT / 'dashboard' / 'i18n.js'))});"
        f"console.log(JSON.stringify({json.dumps(list(SAMPLES))}.map(window.I18N.t)))"
    )
    out = json.loads(subprocess.run([node, "-e", script], capture_output=True, text=True, encoding="utf-8",
                                    check=True).stdout)
    assert dict(zip(SAMPLES, out)) == SAMPLES


def test_claude_answers_in_korean_when_asked():
    eng, _ = engine_at_setup()
    fc = FakeClaude()
    eng.ai.client = fc
    ask(eng, "How am I doing?")
    assert "Korean" not in fc.seen["messages"][0]["content"]
    ask(eng, "How am I doing?", lang="ko")
    assert "plain Korean" in fc.seen["messages"][0]["content"]
