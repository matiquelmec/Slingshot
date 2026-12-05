"""
engine/core/execution_kernel.py — v1.0 (SHARED EXECUTION KERNEL - SSoT)
=============================================================================
Núcleo determinista de ejecución cuantitativa compartido entre el motor en vivo
(Nexus/MarketScanner) y el motor de Replay Histórico (UnifiedBacktestEngine).
Elimina el Parity Drift asegurando que las reglas matemáticas de entrada,
invalidación temprana (SOP-25) y harvesting de ganancias (SOP-26) sean idénticas.
=============================================================================
"""

from typing import Dict, Any, List, Tuple, Optional


class ExecutionKernel:
    """
    [SHARED EXECUTION KERNEL SSoT]
    Cálculos puros y deterministas sin dependencias de I/O de red.
    """

    @staticmethod
    def calculate_optimal_limit_entry(
        direction: str,
        current_price: float,
        smc_map: Optional[Dict[str, Any]] = None
    ) -> float:
        """
        Calcula el punto de entrada límite óptimo en zona de descuento FVG u Order Block.
        Si no hay bloques válidos con descuento, retorna el current_price.
        """
        direction = direction.upper()
        if not smc_map or current_price <= 0:
            return current_price

        optimal_entry = current_price

        if direction == "LONG":
            bull_obs = smc_map.get("order_blocks", {}).get("bullish", []) if isinstance(smc_map, dict) else []
            valid_obs = [ob for ob in bull_obs if isinstance(ob, dict) and ob.get("top", 0) < current_price]
            if valid_obs:
                optimal_entry = max(valid_obs, key=lambda ob: ob.get("top", 0))["top"]
            else:
                bull_fvgs = smc_map.get("fvgs", {}).get("bullish", []) if isinstance(smc_map, dict) else []
                valid_fvgs = [fvg for fvg in bull_fvgs if isinstance(fvg, dict) and fvg.get("top", 0) < current_price]
                if valid_fvgs:
                    optimal_entry = max(valid_fvgs, key=lambda fvg: fvg.get("top", 0))["top"]
        else: # SHORT
            bear_obs = smc_map.get("order_blocks", {}).get("bearish", []) if isinstance(smc_map, dict) else []
            valid_obs = [ob for ob in bear_obs if isinstance(ob, dict) and ob.get("bottom", 0) > current_price]
            if valid_obs:
                optimal_entry = min(valid_obs, key=lambda ob: ob.get("bottom", 0))["bottom"]
            else:
                bear_fvgs = smc_map.get("fvgs", {}).get("bearish", []) if isinstance(smc_map, dict) else []
                valid_fvgs = [fvg for fvg in bear_fvgs if isinstance(fvg, dict) and fvg.get("bottom", 0) > current_price]
                if valid_fvgs:
                    optimal_entry = min(valid_fvgs, key=lambda fvg: fvg.get("bottom", 0))["bottom"]

        return float(optimal_entry)

    MAX_SL_PCT_BY_INTERVAL: Dict[str, float] = {
        "1m": 0.02,
        "5m": 0.03,
        "15m": 0.04,
        "1h": 0.07,
        "4h": 0.12,
        "1d": 0.18,
    }

    @staticmethod
    def get_max_sl_pct(interval: str = "15m") -> float:
        return ExecutionKernel.MAX_SL_PCT_BY_INTERVAL.get((interval or "15m").lower(), 0.07)

    @staticmethod
    def sanitize_bracket_levels(
        direction: str,
        entry_price: float,
        stop_loss: float,
        tp1: float,
        tp2: float,
        tp3: float,
        be_price: Optional[float] = None,
        min_short_price_ratio: float = 0.15,
    ) -> Dict[str, float]:
        """
        [SOP-161 INVARIANTE GEOMÉTRICO DE POSITIVIDAD Y MONOTONICIDAD]
        Garantiza matemáticamente:
        - LONG:  0 < SL < Entry < TP1 < TP2 < TP3
        - SHORT: SL > Entry > TP1 > TP2 > TP3 >= Entry * min_short_price_ratio > 0
        """
        entry = max(float(entry_price), 1e-8)
        is_long = "LONG" in str(direction or "LONG").upper()

        if is_long:
            min_sl = entry * 0.50
            sl = float(stop_loss)
            if sl <= 0 or sl >= entry:
                sl = entry * 0.98
            sl = max(min_sl, min(sl, entry * 0.999))
            sl_dist = max(entry - sl, entry * 0.001)

            t1 = float(tp1) if float(tp1) > entry else entry + sl_dist * 1.2
            t2 = float(tp2) if float(tp2) > t1 else max(t1 + sl_dist * 0.8, entry + sl_dist * 2.0)
            t3 = float(tp3) if float(tp3) > t2 else max(t2 + sl_dist * 1.0, entry + sl_dist * 3.5)
            be = float(be_price) if (be_price is not None and entry < float(be_price) < t1) else (entry + sl_dist)
        else:
            sl = float(stop_loss)
            if sl <= entry:
                sl = entry * 1.02
            sl_dist = max(sl - entry, entry * 0.001)
            floor_p = entry * max(0.05, min(min_short_price_ratio, 0.50))
            max_span = max(entry - floor_p, entry * 0.01)

            t1 = float(tp1) if (floor_p < float(tp1) < entry) else (entry - min(sl_dist * 1.2, max_span * 0.35))
            t2 = float(tp2) if (floor_p < float(tp2) < t1) else (entry - min(sl_dist * 2.0, max_span * 0.65))
            t3 = float(tp3) if (floor_p <= float(tp3) < t2) else (entry - min(sl_dist * 3.5, max_span * 0.98))

            # Garantía estricta de jerarquía monótona > floor_p > 0
            if t3 < floor_p or not (entry > t1 > t2 > t3 >= floor_p):
                t1 = entry - max_span * 0.35
                t2 = entry - max_span * 0.65
                t3 = entry - max_span * 0.98

            be_raw = float(be_price) if be_price is not None else (entry - sl_dist)
            be = be_raw if (t1 < be_raw < entry) else (entry - (entry - t1) * 0.8)

        rr_tp3 = round(abs(t3 - entry) / max(abs(entry - sl), 1e-8), 2)
        return {
            "entry_price": float(entry),
            "stop_loss": float(sl),
            "sl_distance": float(abs(entry - sl)),
            "be_price": float(be),
            "tp1": float(t1),
            "tp2": float(t2),
            "tp3": float(t3),
            "rr_ratio_tp3": float(rr_tp3),
        }

    @staticmethod
    def calculate_bracket_levels(
        direction: str,
        entry_price: float,
        stop_loss: float,
        rr_tp1: float = 1.2,
        rr_tp2: float = 2.0,
        rr_tp3: float = 3.5
    ) -> Dict[str, float]:
        """
        Calcula con precisión matemática los niveles de Take Profit y Breakeven
        basados en la distancia del Stop Loss (1.0R), protegidos por SOP-161.
        """
        direction = direction.upper()
        sl_dist = abs(entry_price - stop_loss)
        if sl_dist <= 0:
            sl_dist = entry_price * 0.01

        is_long = (direction == "LONG")

        if is_long:
            tp1 = entry_price + (sl_dist * rr_tp1)
            tp2 = entry_price + (sl_dist * rr_tp2)
            tp3 = entry_price + (sl_dist * rr_tp3)
            be_price = entry_price + (sl_dist * 1.0)
        else:
            tp1 = entry_price - (sl_dist * rr_tp1)
            tp2 = entry_price - (sl_dist * rr_tp2)
            tp3 = entry_price - (sl_dist * rr_tp3)
            be_price = entry_price - (sl_dist * 1.0)

        return ExecutionKernel.sanitize_bracket_levels(
            direction=direction,
            entry_price=entry_price,
            stop_loss=stop_loss,
            tp1=tp1,
            tp2=tp2,
            tp3=tp3,
            be_price=be_price,
        )

    @staticmethod
    def evaluate_structural_invalidation_sop25(
        direction: str,
        entry_price: float,
        stop_loss: float,
        current_low: float,
        current_high: float,
        threshold_r: float = 0.65
    ) -> Tuple[bool, float]:
        """
        [SOP-25 EARLY STRUCTURAL INVALIDATION]
        Determina si una posición debe invalidarse tempranamente a -0.65R
        antes de que toque el Stop Loss completo (-1.0R), ahorrando +0.35R.
        """
        direction = direction.upper()
        sl_dist = abs(entry_price - stop_loss)
        if sl_dist <= 0:
            return False, entry_price

        cutoff_dist = sl_dist * threshold_r

        if direction == "LONG":
            invalidation_price = entry_price - cutoff_dist
            if current_low <= invalidation_price:
                return True, invalidation_price
        else: # SHORT
            invalidation_price = entry_price + cutoff_dist
            if current_high >= invalidation_price:
                return True, invalidation_price

        return False, entry_price


# Instancia singleton
execution_kernel = ExecutionKernel()
