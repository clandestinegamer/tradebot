"""The 60-second (1-minute candle) strategy: rules, engine wiring, config and backtest."""
import numpy as np
import pytest

from app.backtest import expand_grid, run_backtest
from app.config import Config, RiskCfg, SymbolCfg, validate
from app.models import Position
from app.strategies import Minute, get_strategy
from tests.test_bot import candles_from, make_engine


def rising(n=300, spike=1.003, vol=5000.0, seed=4):
    """A steady climb with noise, then one minute that breaks the recent high on heavy volume."""
    base = 100 * np.exp(np.linspace(0, 0.02, n) + np.random.default_rng(seed).normal(0, 0.002, n))
    df = candles_from(np.r_[base, base.max() * spike])
    df.iloc[-1, df.columns.get_loc("volume")] = vol
    return df


def test_minute_buys_a_breakout_on_volume_and_filters_light_volume():
    s = Minute(breakout=240, vol_mult=3)
    df = rising()
    sig = s.evaluate(df, None, float(df["close"].iloc[-1]))
    assert sig.action == "BUY", sig.reason
    assert "4-hour high" in sig.reason and sig.snapshot["volume_x"] >= 3
    assert "75-minute high" in Minute(breakout=75).evaluate(df, None, 1.0).reason
    light = s.evaluate(rising(vol=1000.0), None, 1.0)
    assert light.action == "HOLD" and light.filtered and "volume is light" in light.reason
    assert s.evaluate(rising(spike=0.99), None, 1.0).action == "HOLD"          # no fresh high
    down = candles_from(100 * np.exp(np.linspace(0, -0.05, 300)))
    down.iloc[-1, down.columns.get_loc("volume")] = 5000.0
    assert s.evaluate(down, None, 1.0).action == "HOLD"


def test_minute_stops_are_widened_for_fees_and_exits_on_time():
    df = rising()
    wide, narrow = (Minute(breakout=240, atr_scale=30).evaluate(df, None, 1.0),
                    Minute(breakout=240, atr_scale=1).evaluate(df, None, 1.0))
    assert wide.atr == pytest.approx(30 * narrow.atr)
    s = Minute(breakout=240, max_hold=60)
    pos = Position("k", "s", "coinbase", 1, 100, 0, 0, "", str(df.index[-61]))
    assert s.evaluate(df, pos, 1.0).action == "SELL"
    pos.entry_bar = str(df.index[-10])
    assert s.evaluate(df, pos, 1.0).action == "HOLD"


def test_minute_defaults_skip_regime_and_claude():
    s = get_strategy("minute")
    assert not s.use_regime and not s.claude_review and s.take_profit_pct > 2 * 1.2   # clears Coinbase round trip
    assert get_strategy("minute", {"use_regime": 1, "claude_review": 1}).claude_review
    assert expand_grid("minute")


def test_config_forces_one_minute_candles_and_crypto_only():
    cfg = Config(symbols=[SymbolCfg("BTC-USD", "coinbase", "60m", "minute")])
    validate(cfg)
    assert cfg.symbols[0].interval == "1m"
    with pytest.raises(ValueError, match="crypto only"):
        validate(Config(symbols=[SymbolCfg("AAPL", "etrade", "day", "minute")]))


def engine_with_breakout(**params):
    df = rising()
    eng, ai = make_engine(df["close"].to_numpy(), risk=RiskCfg(max_position_pct=50, weekend_crypto_mult=1.0))
    eng.data.df = df
    s = eng.cfg.symbols[0]
    eng.strategies[s.key] = Minute(**{"breakout": 240, **params})
    return eng, ai, s


def test_engine_buys_without_claude_or_regime_and_sets_take_profit():
    eng, ai, s = engine_with_breakout()
    eng.data.regime_ok = False                       # BTC below its 50-day average, like now
    eng.tick()
    pos = eng.store.position(s.key)
    assert pos is not None and ai.calls == 0
    assert eng.store.trades()[0]["ai_decision"] == "skipped"
    assert pos.target == pytest.approx(pos.avg_price * 1.06, rel=0.01)
    eng.data.px = pos.target * 1.001                 # target is checked on every tick
    eng.tick()
    assert eng.store.position(s.key) is None and "take-profit" in eng.store.trades()[0]["reason"]


def test_engine_can_opt_back_in_to_regime_and_claude():
    eng, ai, s = engine_with_breakout(use_regime=1, claude_review=1)
    eng.data.regime_ok = False
    eng.tick()
    assert eng.store.position(s.key) is None and "market regime" in eng.store.signals()[0]["outcome"]
    eng, ai, s = engine_with_breakout(claude_review=1)
    eng.tick()
    assert eng.store.position(s.key) is not None and ai.calls == 1


def test_backtest_applies_the_take_profit():
    df = rising()
    up = candles_from(np.r_[df["close"].to_numpy(), df["close"].iloc[-1] * np.linspace(1, 1.1, 30)])
    up.iloc[-31, up.columns.get_loc("volume")] = 5000.0
    r = run_backtest(up, "minute", "coinbase", RiskCfg(trail_atr=0, breakeven_r=0), 0.0, params={"breakout": 240})
    assert r["trades"] == 1 and r["log"][0]["why"] == "target"
