"""
engine/tests/test_sop161_tp_sl_geometric_invariants.py
========================================================================================
Suite de Auditoría Multi-Timeframe SOP-161:
Certifica que ningún activo ni temporalidad (15m, 1h, 4h, 1d) pueda generar jamás
precios negativos, cero o invertidos en SL, BE, TP1, TP2 o TP3.
"""
import pytest
from engine.core.execution_kernel import ExecutionKernel
from engine.risk.risk_manager import RiskManager


@pytest.mark.parametrize("interval", ["15m", "1h", "4h", "1d"])
@pytest.mark.parametrize("direction", ["LONG", "SHORT"])
@pytest.mark.parametrize("asset,price,extreme_atr", [
    ("TIAUSDT", 2.50, 0.90),    # ATR extremo 36% en 1d
    ("SUIUSDT", 1.80, 0.55),    # ATR extremo 30%
    ("FETUSDT", 0.65, 0.25),    # ATR extremo 38%
    ("XAUUSDT", 3550.0, 420.0), # Oro volátil
    ("BTCUSDT", 60000.0, 9500.0),
])
def test_risk_manager_never_produces_negative_or_inverted_levels(interval, direction, asset, price, extreme_atr):
    rm = RiskManager(account_balance=10000.0)
    sig = rm.calculate_position(
        current_price=price,
        signal_type=direction,
        atr_value=extreme_atr,
        market_regime="CHOPPY",
        interval=interval,
        asset=asset,
        confluence_score=80,
    )
    sl = float(sig["stop_loss"])
    tp1 = float(sig["tp1"])
    tp2 = float(sig["tp2"])
    tp3 = float(sig["take_profit_3r"])

    assert sl > 0 and tp1 > 0 and tp2 > 0 and tp3 > 0, f"Nivel <= 0 en {asset}:{interval} {direction}: {sig}"
    if direction == "LONG":
        assert sl < price < tp1 < tp2 < tp3
    else:
        assert sl > price > tp1 > tp2 > tp3 >= price * 0.15


def test_execution_kernel_sanitize_bracket_levels_short_floor():
    # SL enorme de 45% en SHORT: 3.5R nominal daría negativo sin SOP-161
    res = ExecutionKernel.calculate_bracket_levels("SHORT", entry_price=10.0, stop_loss=14.5)
    assert res["stop_loss"] == pytest.approx(14.5)
    assert res["entry_price"] > res["tp1"] > res["tp2"] > res["tp3"] >= 1.5
    assert res["tp3"] > 0


def test_xau_uses_low_volatility_min_sl_060pct():
    rm = RiskManager(account_balance=10000.0)
    sig = rm.calculate_position(
        current_price=3500.0,
        signal_type="LONG",
        atr_value=5.0,  # ATR muy bajo para disparar dynamic_min_sl_pct
        market_regime="TRENDING",
        interval="15m",
        asset="XAUUSDT",
        confluence_score=80,
    )
    sl_pct = abs(3500.0 - float(sig["stop_loss"])) / 3500.0
    assert sl_pct <= 0.008  # 0.60% (no 1.80% de altcoin)
