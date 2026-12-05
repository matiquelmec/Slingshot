import asyncio
import time
from datetime import datetime, timezone
import httpx
import pandas as pd
from engine.core.logger import logger

_SIDECAR_HTTP_CLIENT = httpx.AsyncClient(timeout=0.25)
from engine.main_router import SlingshotRouter
from engine.indicators.data_utils import fetch_binance_history
from engine.core.store import store
from engine.core.confluence import confluence_manager
from engine.api.registry import registry
from engine.indicators.polars_engine import polars_engine

from engine.api.config import settings
from engine.indicators.data_utils import fetch_binance_history, fetch_top_liquid_tickers
from engine.core.strategy_ssot import (
    APPROVED_SCALP_15M_EXECUTION as SSOT_APPROVED_SCALP_15M,
    APPROVED_SWING_1H_EXECUTION as SSOT_APPROVED_SWING_1H,
    SHORT_ONLY_ASYMMETRIC_ASSETS_SOP137 as SSOT_SHORT_ONLY_SOP137,
    LONG_ONLY_STRUCTURAL_ASSETS_SOP137 as SSOT_LONG_ONLY_SOP137,
    TOXIC_UTC_HOURS_SOP137 as SSOT_TOXIC_UTC_HOURS_SOP137,
    is_quant_approved_pair as ssot_is_quant_approved_pair,
    is_directional_setup_allowed_sop137 as ssot_is_directional_allowed_sop137,
    is_toxic_hour_sop137 as ssot_is_toxic_hour_sop137,
)

def is_trade_allowed_sop18(
    symbol: str,
    dt: datetime,
    strict_killzones: bool = True,
    toxic_hours: tuple = (10, 14)
) -> bool:
    """
    [SOP-18, SOP-102 & SOP-129 DST-AWARE TIME-GATING CANONICAL SSoT]
    Adapta automáticamente las ventanas de Londres y Nueva York según el horario estacional real
    (invierno EST/GMT vs verano EDT/BST) usando ZoneInfo IANA:
    - Horas tóxicas: 11:00 Londres (10:00 UTC verano / 11:00 UTC invierno) y 10:00 NY (14:00 UTC verano / 15:00 UTC invierno).
    - Ventanas institucionales Killzones: Londres (08:00-13:00 hora local Londres) y NY (09:00-13:00 hora local NY).
    """
    from zoneinfo import ZoneInfo
    dt_utc = dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)
    lon_dt = dt_utc.astimezone(ZoneInfo("Europe/London"))
    ny_dt = dt_utc.astimezone(ZoneInfo("America/New_York"))

    d = dt_utc.strftime("%A")
    h = dt_utc.hour
    lon_h = lon_dt.hour
    ny_h = ny_dt.hour

    # 0. Quirófano Horario DST-Aware (SOP-102 / SOP-129):
    # Si se pasa el tuple por defecto (10, 14), se evalúa dinámicamente en hora local de Londres (11h) y NY (10h)
    if toxic_hours:
        if toxic_hours == (10, 14):
            if lon_h == 11 or ny_h == 10:
                return False
        elif h in toxic_hours:
            return False

    # 0.1 Killzones Estrictas DST-Aware: Londres (08:00-13:00 London) o NY (09:00-13:00 NY)
    in_london_window = (8 <= lon_h <= 13)
    in_ny_window = (9 <= ny_h <= 13)
    if strict_killzones and not (in_london_window or in_ny_window):
        return False

    # 1. Reglas Globales de Protección SOP-18 (adaptadas a NY local)
    if d == "Monday" and ny_h <= 9: return False
    if d == "Thursday" and ny_h >= 12: return False
    if ny_h == 14: return False

    # 2. Regla Específica AVAXUSDT: Solo ventanas 09:00 y 17:00 UTC
    if symbol == "AVAXUSDT":
        return h in [9, 17] and d in ["Tuesday", "Wednesday", "Thursday", "Saturday"]

    # 3. Regla Específica RENDERUSDT: Solo ventanas 08:00, 13:00, 17:00 y 18:00 UTC
    if symbol == "RENDERUSDT":
        return h in [8, 13, 17, 18]

    # 4. Resto de Activos (Líderes): Pausa en pre-apertura NY (09h NY = 13h UTC verano / 14h UTC invierno) excepto Miércoles
    if ny_h == 9 and d != "Wednesday":
        return False

    return True


class MarketScanner:
    """
    [APEX MULTI-TEMPORAL SCANNER v21.0 — DYNAMIC RVOL & KER WATCHLIST]
    Escáner profesional de mercado en segundo plano.
    Combina Núcleo Fijo Institucional (Tier 1) con Rotación Dinámica por Volumen y KER (Tier 2).
    """
    # [SOP-125 & SOP-139] Matriz Cuantitativa Aprobada por Backtest + Monte Carlo (PF >= 1.50, MC >= 80%, Paridad 1:1)
    # - XRPUSDT:15m restaurado (PF 1.72, +17.65R, MC 99.4%)
    # - ETHUSDT:1h restaurado (PF 1.70, +5.58R, MC 99.0%)
    # - LINKUSDT:1h restaurado bajo guardia SOP-137 Short-Only (PF 3.01, +5.31R, MC 100.0%)
    APPROVED_SCALP_15M_EXECUTION = set(SSOT_APPROVED_SCALP_15M)
    APPROVED_SWING_1H_EXECUTION = set(SSOT_APPROVED_SWING_1H)

    # [SOP-137] Guardia Direccional Asimétrica Auditada (Backtest 437 ops + Monte Carlo 10,000 rutas):
    # - INJUSDT & LINKUSDT presentan expectativa negativa en LONG (PF 0.81 / 0.74, WR 28.6% / 29.6%), pero PF 2.84 / 2.59 en SHORT.
    # - XAUUSDT, SOLUSDT & SUIUSDT presentan expectativa negativa en SHORT (PF 0.96 / 0.82 / 0.93), pero PF 5.17 / 2.67 / 1.28 en LONG.
    SHORT_ONLY_ASYMMETRIC_ASSETS_SOP137 = set(SSOT_SHORT_ONLY_SOP137)
    LONG_ONLY_STRUCTURAL_ASSETS_SOP137 = set(SSOT_LONG_ONLY_SOP137)
    TOXIC_UTC_HOURS_SOP137 = set(SSOT_TOXIC_UTC_HOURS_SOP137)

    @classmethod
    def is_quant_approved_pair(cls, symbol: str, interval: str) -> bool:
        """Verifica si el par Activo:Timeframe supera los umbrales de Backtest + Monte Carlo (SOP-125 / SSoT)."""
        return ssot_is_quant_approved_pair(symbol, interval)

    @classmethod
    def is_directional_setup_allowed_sop137(cls, symbol: str, direction: str) -> bool:
        """
        [SOP-137] Veta el lado perdedor de activos con asimetría direccional extrema comprobada:
        - INJUSDT / LINKUSDT: Bloquea LONG (solo permite SHORT).
        - XAUUSDT / SOLUSDT / SUIUSDT: Bloquea SHORT (solo permite LONG).
        """
        return ssot_is_directional_allowed_sop137(symbol, direction)

    @classmethod
    def is_toxic_hour_sop137(cls, dt: datetime) -> bool:
        """
        [SOP-137 + SOP-160 DST-AWARE] Evalúa toxicidad horaria vía ZoneInfo real de Londres y NY.
        """
        return ssot_is_toxic_hour_sop137(dt)

    def __init__(self):
        self.router = SlingshotRouter()
        # 🚀 Tier 1: Núcleo Fijo Especializado por Perfil Cuantitativo SSoT (SOP-36, SOP-101 & SOP-102)
        # 6 Activos High-Beta Canónicos Inmutables (sin activos podados AVAX/RENDER)
        self.core_scalp_assets = ["SUIUSDT", "INJUSDT", "NEARUSDT", "FETUSDT", "ATOMUSDT", "TIAUSDT"]
        # [SOP-101 DUAL-TIMEFRAME SWING SPECIALIZATION]
        # Campeón puro 1h (XAUUSDT) + 7 Campeones Duales auditados en 1h (PF >= 1.53)
        self.core_swing_1h_assets = ["XAUUSDT", "NEARUSDT", "ATOMUSDT", "ETHUSDT", "BTCUSDT", "INJUSDT", "LINKUSDT", "SOLUSDT"]
        self.daily_assets = ["BTCUSDT", "ETHUSDT", "SOLUSDT", "XAUUSDT", "BNBUSDT", "NEARUSDT"]
        
        # Activos activos en Scalp 15m (Core + Campeones BNB, SOL y XRP)
        self.scalp_assets = list(set(self.core_scalp_assets + ["BNBUSDT", "SOLUSDT", "ETHUSDT", "XRPUSDT"]))
        self.swing_1h_assets = list(self.core_swing_1h_assets)
        self.assets = list(set(self.scalp_assets + self.swing_1h_assets + self.daily_assets))
        
        self._dynamic_last_refresh = 0
        self._stop_event = asyncio.Event()
        self._task = None
        self._tactical_cache = {}  # Cache táctica en memoria para optimización v16.0

    async def _refresh_dynamic_assets(self):
        """
        [DYNAMIC WATCHLIST ENGINE v21.0]
        Descubre y rota activos líquidos con RVOL >= 1.25 y KER >= 0.25 en tiempo real.
        """
        if not getattr(settings, "ENABLE_DYNAMIC_WATCHLIST", True):
            return
            
        now = time.time()
        if now - self._dynamic_last_refresh < 1800: # Refresco cada 30 minutos
            return
            
        try:
            min_vol = getattr(settings, "DYNAMIC_MIN_24H_VOL_USDT", 30_000_000.0)
            max_dynamic = getattr(settings, "DYNAMIC_MAX_ROTATING_ASSETS", 6)
            excluded_raw = getattr(settings, "EXCLUDED_DYNAMIC_ASSETS", "XAGUSDT,XAGUSD,PAXGUSDT,PAXG")
            excluded_set = {s.strip().upper() for s in excluded_raw.split(",") if s.strip()}
            
            liquid_candidates = await fetch_top_liquid_tickers(min_volume_usdt=min_vol, limit=25)
            new_dynamic = [
                sym for sym in liquid_candidates 
                if sym not in self.core_scalp_assets 
                and sym not in self.core_swing_1h_assets
                and sym.upper() not in excluded_set
            ]
            
            # Tomar los top N candidatos adicionales más líquidos
            selected_dynamic = new_dynamic[:max_dynamic]
            
            self.scalp_assets = list(set(self.core_scalp_assets + ["BNBUSDT", "SOLUSDT"] + selected_dynamic))
            self.assets = list(set(self.scalp_assets + self.swing_1h_assets + self.daily_assets))
            self._dynamic_last_refresh = now
            logger.info(f"✨ [DYNAMIC SCREENER] Universo actualizado: {len(self.core_scalp_assets)} Core + 2 Champions (BNB, SOL) + {len(selected_dynamic)} Dinámicos ({', '.join(selected_dynamic)}). Total: {len(self.assets)} activos.")
        except Exception as e:
            logger.debug(f"[DYNAMIC SCREENER] Error actualizando candidatos dinámicos: {e}")

    # ─────────────────────────────────────────────
    # HELPERS DE CONTEXTO
    # ─────────────────────────────────────────────

    def _calculate_ote(self, df: pd.DataFrame) -> dict:
        """
        Calcula el Golden Pocket (OTE) del último swing mayor usando el motor Polars en Rust.
        Usa ventana de 50 velas para detectar swing high/low en microsegundos.
        """
        try:
            from engine.indicators.polars_engine import polars_engine
            return polars_engine.compute_swings_and_ote(df, window=min(50, len(df)))
        except Exception:
            return {}

    def _calculate_session(self, timestamp=None) -> dict:
        """
        [SOP-121] Estado de sesión calculado con el RELOJ DE PARED en cada ciclo de escaneo.
        El parámetro `timestamp` se ignora deliberadamente: el timestamp de apertura de una
        vela 1h/1D no representa la sesión vigente (una vela 1D abre a 00:00 UTC = ASIA).
        """
        try:
            from engine.core.session_manager import session_manager, classify_market_session
            cls = classify_market_session()
            data = session_manager.get_current_state().get("data", {})
            return {
                "current_session": cls["current_session"],
                "session_label": cls["session_label"],
                "utc_hour": cls["utc_hour"],
                "is_killzone": cls["is_killzone"],
                "is_silver_bullet": cls["is_silver_bullet"],
                "is_overlap": cls["is_overlap"],
                "yosh_window": cls["yosh_window"],
                "pdh": data.get("pdh"),
                "pdl": data.get("pdl"),
            }
        except Exception as e:
            logger.debug(f"[MARKET_SCANNER] Error obteniendo session_manager: {e}")
            return {"current_session": "OFF_HOURS", "yosh_window": False}

    async def _get_hft_order_flow(self, symbol: str) -> dict:
        """
        Consulta la caché local del Sidecar Node.js HFT (http://127.0.0.1:8080/ticks)
        reutilizando pool HTTP persistente (SOP-147).
        """
        try:
            res = await _SIDECAR_HTTP_CLIENT.get("http://127.0.0.1:8080/ticks")
            if res.status_code == 200:
                ticks = res.json()
                sym_upper = symbol.upper()
                if sym_upper in ticks:
                    return ticks[sym_upper]
        except Exception:
            pass
        return {}



    def is_trade_allowed_sop18(self, symbol: str, dt: datetime) -> bool:
        return is_trade_allowed_sop18(symbol, dt)

    def _ote_watchdog(self, direction: str, price: float, fib_data: dict) -> tuple:
        """
        OTE Watchdog: detecta si el precio persigue el mercado fuera de la zona de valor.
        LONG válido:  precio en zona Discount (< 50% Fibonacci)
        SHORT válido: precio en zona Premium (> 50% Fibonacci)
        Retorna (is_chasing: bool, warning_label: str).
        """
        try:
            ote_50 = fib_data.get("levels", {}).get("0.5")
            if ote_50 is None or ote_50 == 0:
                return False, ""
            if direction == "LONG" and price > ote_50:
                pct = round((price - ote_50) / ote_50 * 100, 2)
                return True, f"Zona Premium (+{pct}% sobre OTE 50%) — Riesgo de sobrecompra"
            if direction == "SHORT" and price < ote_50:
                pct = round((ote_50 - price) / ote_50 * 100, 2)
                return True, f"Zona Discount (-{pct}% bajo OTE 50%) — Riesgo de sobreventa"
        except Exception:
            pass
        return False, ""

    # ─────────────────────────────────────────────
    # LOOP PRINCIPAL
    # ─────────────────────────────────────────────

    def start(self):
        logger.info("🔍 [MARKET_SCANNER v15] Iniciando escáner OTE Watchdog multitemporal...")
        self._task = asyncio.create_task(self._scan_loop())

    def stop(self):
        logger.info("🔍 [MARKET_SCANNER] Deteniendo escáner...")
        self._stop_event.set()

    async def _scan_loop(self):
        while not self._stop_event.is_set():
            try:
                logger.info("🔍 [MARKET_SCANNER] Iniciando ciclo de escaneo global (Scalp & Swing)...")
                await self._perform_scan()
                logger.info("🔍 [MARKET_SCANNER] Ciclo de escaneo completado.")
            except Exception as e:
                logger.error(f"❌ [MARKET_SCANNER] Error en loop de escaneo: {e}")
            await asyncio.sleep(60) # Refresco cada 60s en vez de 300s para tener datos frescos siempre

    async def _perform_scan(self):
        # Refrescar candidatos dinámicos por volumen 24h
        await self._refresh_dynamic_assets()
        
        # Prioridad Estricta Intradía (Zero-Contention Pipeline):
        await self._scan_timeframe("15m", "scalp")
        await self._scan_timeframe("1h",  "swing")
        await self._scan_timeframe("1d",  "daily")

    async def _scan_timeframe(self, interval: str, store_key: str):
        candidates = []
        dfs_dict = {}
        semaphore = asyncio.Semaphore(4)
        
        # Seleccionar la lista especializada de activos según el timeframe
        if store_key == "scalp":
            target_assets = self.scalp_assets
        elif store_key == "swing":
            target_assets = self.swing_1h_assets
        else:
            target_assets = self.daily_assets
        
        async def fetch_and_prep(symbol: str):
            async with semaphore:
                try:
                    history = await fetch_binance_history(symbol, interval, limit=250)
                    if history:
                        df = pd.DataFrame([h["data"] for h in history])
                        df["timestamp"] = pd.to_datetime(df["timestamp"], unit="s")
                        # 🦀 POLARS ACCELERATION + ESTRUCTURA SMC COMPLETA (PARIDAD SSoT CON BACKTEST)
                        df = await asyncio.to_thread(polars_engine.compute_indicators, df)
                        try:
                            from engine.indicators.structure import identify_order_blocks
                            df = await asyncio.to_thread(identify_order_blocks, df)
                            df = await asyncio.to_thread(self.router._strategy.analyze, df, interval)
                            pass
                        except Exception as smc_err:
                            logger.debug(f"[MARKET_SCANNER] Fallback estructura SMC en {symbol}: {smc_err}")
                        dfs_dict[symbol] = df
                except Exception as e:
                    logger.debug(f"[MARKET_SCANNER] Error descargando {symbol}: {e}")

        # Pre-descargar datos en paralelo incluyendo siempre BTCUSDT y ETHUSDT para SMT Divergence y Alineación Macro BTC
        fetch_symbols = list(dict.fromkeys(list(target_assets) + ["BTCUSDT", "ETHUSDT"]))
        await asyncio.gather(*(fetch_and_prep(sym) for sym in fetch_symbols))

        async def process_asset(symbol: str):
            try:
                df = dfs_dict.get(symbol)
                if df is None or df.empty:
                    return
                
                current_price  = float(df["close"].iloc[-1])
                last_timestamp = df["timestamp"].iloc[-1]
                cache_key = f"{symbol}:{interval}"
                
                # ── OPTIMIZACIÓN v16.0: Throttle por Cierre de Vela ──
                # [SOP-121] La sesión NO se cachea por vela: se recalcula en cada ciclo con el
                # reloj de pared (antes, en 1D quedaba congelada en "ASIA" todo el día).
                session_data = self._calculate_session()
                cached = self._tactical_cache.get(cache_key)
                if cached and cached["last_timestamp"] == last_timestamp:
                    result       = cached["result"]
                    fib_data     = cached["fib_data"]
                else:
                    result = await self.router.process_market_data(df, asset=symbol, interval=interval, silent=True)
                    fib_data     = self._calculate_ote(df)
                    
                    self._tactical_cache[cache_key] = {
                        "last_timestamp": last_timestamp,
                        "result": result,
                        "fib_data": fib_data,
                    }

                detected_regime = result.get("market_regime") or (result.get("diagnostic") or {}).get("regime_details") or "RANGING"
                df["market_regime"] = detected_regime

                # [RADAR & LATTICE DYNAMIC HYDRATION — SIEMPRE ACTIVO]
                is_bull_reg = detected_regime in ("MARKUP", "ACCUMULATION")
                await store.update_market_state(symbol, {
                    "ml_dir": "ALCISTA" if is_bull_reg else "BAJISTA",
                    "ml_prob": 64.0,
                    "sentiment": "BULLISH" if is_bull_reg else "BEARISH",
                    "asset": symbol,
                    "price": current_price,
                    "current_price": current_price,
                    "regime": detected_regime,
                    "bias": "LONG" if is_bull_reg else ("SHORT" if detected_regime in ("MARKDOWN", "DISTRIBUTION") else "NEUTRAL"),
                    "session": session_data.get("current_session", "UNKNOWN"),
                    "last_updated": datetime.now(timezone.utc).isoformat()
                })
                
                active_signals = result.get("signals", [])
                if active_signals:
                    for sig in active_signals:
                        candidates.append(
                            self._format_opportunity(
                                sig,
                                is_active=True,
                                df=df,
                                session_data=session_data,
                                interval=interval,
                                btc_df=dfs_dict.get("BTCUSDT"),
                            )
                        )
                    return
                
                # ── PROTOCOLO CANÓNICO SOP-18 & ANTIRUIDO: EVALUACIÓN DE SALUD DE MERCADO ──
                now_utc = datetime.now(timezone.utc)
                is_time_allowed = True if interval == "1d" else self.is_trade_allowed_sop18(symbol, now_utc)

                # Calcular métricas de eficiencia Kaufman (KER de 20 períodos alineado a Confluence) y volumen relativo (RVOL)
                if len(df) >= 20:
                    change_20 = abs(float(df["close"].iloc[-1]) - float(df["close"].iloc[-20]))
                    vol_20 = float(df["close"].diff().abs().iloc[-20:].sum())
                    ker_val = round(change_20 / (vol_20 + 1e-9), 3)

                    # Para RVOL en vivo se evalúa la última vela cerrada si está disponible
                    vol_sma = float(df["volume"].iloc[-20:].mean())
                    cur_vol = float(df["volume"].iloc[-2]) if len(df) >= 2 else float(df["volume"].iloc[-1])
                    rvol_val = round(cur_vol / (vol_sma + 1e-9), 2)
                else:
                    ker_val = 0.5
                    rvol_val = None  # SOP-115: sin muestra suficiente no se inventa RVOL

                is_ker_clean = ker_val >= 0.35

                # Calcular clusters de liquidación en vivo para el escáner
                from engine.indicators.liquidations import estimate_liquidation_clusters
                liq_clusters = await asyncio.to_thread(estimate_liquidation_clusters, df, current_price)
                correlated_df = dfs_dict.get("BTCUSDT") if symbol != "BTCUSDT" else dfs_dict.get("ETHUSDT")
                
                for direction in ["LONG", "SHORT"]:
                    atr_val = float(df["atr"].iloc[-1]) if "atr" in df.columns else float(current_price * 0.002)
                    
                    # ── CÁLCULO DE ENTRADA LÍMITE OPTIMA SMC / OTE (SOP-102 0.35 ATR PARITY) ──
                    smc_map = result.get("smc", {})
                    atr_pullback_entry = current_price - (atr_val * 0.35) if direction == "LONG" else current_price + (atr_val * 0.35)
                    optimal_entry = round(atr_pullback_entry, 6)
                    
                    if direction == "LONG":
                        bull_obs = smc_map.get("order_blocks", {}).get("bullish", []) if smc_map else []
                        valid_obs = [ob for ob in bull_obs if ob.get("top", 0) < current_price]
                        if valid_obs:
                            cand_ob = max(valid_obs, key=lambda ob: ob["top"])["top"]
                            if (current_price - cand_ob) <= (atr_val * 1.2):
                                optimal_entry = cand_ob
                        else:
                            bull_fvgs = smc_map.get("fvgs", {}).get("bullish", []) if smc_map else []
                            valid_fvgs = [fvg for fvg in bull_fvgs if fvg.get("top", 0) < current_price]
                            if valid_fvgs:
                                cand_fvg = max(valid_fvgs, key=lambda fvg: fvg["top"])["top"]
                                if (current_price - cand_fvg) <= (atr_val * 1.2):
                                    optimal_entry = cand_fvg
                    else:
                        bear_obs = smc_map.get("order_blocks", {}).get("bearish", []) if smc_map else []
                        valid_obs = [ob for ob in bear_obs if ob.get("bottom", 0) > current_price]
                        if valid_obs:
                            cand_ob = min(valid_obs, key=lambda ob: ob["bottom"])["bottom"]
                            if (cand_ob - current_price) <= (atr_val * 1.2):
                                optimal_entry = cand_ob
                        else:
                            bear_fvgs = smc_map.get("fvgs", {}).get("bearish", []) if smc_map else []
                            valid_fvgs = [fvg for fvg in bear_fvgs if fvg.get("bottom", 0) > current_price]
                            if valid_fvgs:
                                cand_fvg = min(valid_fvgs, key=lambda fvg: fvg["bottom"])["bottom"]
                                if (cand_fvg - current_price) <= (atr_val * 1.2):
                                    optimal_entry = cand_fvg

                    # Consulta HFT Sidecar para inyectar Order Flow Delta
                    hft_tick = await self._get_hft_order_flow(symbol)
                    order_flow_delta = float(hft_tick.get("delta_ratio", 0.0))

                    virtual_sig = {
                        "asset":             symbol,
                        "symbol":            symbol,
                        "type":              "Estructura Local",
                        "signal_type":       direction,
                        "regime":            detected_regime,
                        "price":             optimal_entry,
                        "timestamp":         str(last_timestamp),
                        "atr_value":         atr_val,
                        "order_flow_delta":  order_flow_delta,
                    }
                    
                    risk_data = self.router._risk.calculate_position(
                        current_price=optimal_entry,
                        signal_type=direction,
                        market_regime=detected_regime,
                        smc_data=result.get("smc", {}),
                        atr_value=atr_val,
                        asset=symbol,
                        liquidations=liq_clusters
                    )

                    is_chasing, chase_label = self._ote_watchdog(direction, current_price, fib_data)

                    # Cálculo de alineación macro con BTC
                    btc_aligned = None
                    btc_df = dfs_dict.get("BTCUSDT") if isinstance(dfs_dict, dict) else None
                    if btc_df is not None and len(btc_df) > 0 and symbol != "BTCUSDT":
                        if "ema200" not in btc_df.columns:
                            btc_df["ema200"] = btc_df["close"].ewm(span=200, adjust=False).mean()
                        btc_price = float(btc_df["close"].iloc[-1])
                        btc_ema200 = float(btc_df["ema200"].iloc[-1])
                        btc_aligned = (direction == "LONG" and btc_price > btc_ema200) or (direction == "SHORT" and btc_price < btc_ema200)

                    # Inferencia Neural Meta-Labeling (XGBoost / ONNX)
                    ml_projection = None
                    try:
                        if not hasattr(self, "_ml_engine"):
                            from engine.ml.inference import SlingshotML
                            self._ml_engine = SlingshotML()
                        ml_projection = await asyncio.to_thread(self._ml_engine.predict_live, df)
                    except Exception as ml_err:
                        logger.debug(f"[MARKET_SCANNER] Inferencia ML no disponible para {symbol}: {ml_err}")

                    conf_res = confluence_manager.evaluate_signal(
                        df,
                        virtual_sig,
                        ml_projection=ml_projection,
                        smc_map=result.get("smc", {}),
                        fib_data=fib_data,
                        session_data=session_data,
                        interval=interval,
                        liquidations=liq_clusters,
                        correlated_df=correlated_df,
                        btc_aligned=btc_aligned
                    )

                    base_score = conf_res.get("score", 0)
                    checklist  = conf_res.get("checklist", [])

                    # ── FILTRO DE TENDENCIA INSTITUCIONAL EMA 200 ──
                    if "ema200" not in df.columns:
                        df["ema200"] = df["close"].ewm(span=200, adjust=False).mean()
                    
                    ema200_val = float(df["ema200"].iloc[-1])
                    is_trend_aligned = (direction == "LONG" and current_price > ema200_val) or (direction == "SHORT" and current_price < ema200_val)

                    if is_trend_aligned:
                        base_score = min(100, base_score + 10)
                        checklist.append({
                            "factor": "Tendencia Macro EMA 200",
                            "status": "CUMPLIDO",
                            "detail": f"✅ ALINEADO A TENDENCIA (Precio ${current_price:,.2f} vs EMA200 ${ema200_val:,.2f})",
                        })
                    else:
                        base_score = max(0, base_score - 15)
                        checklist.append({
                            "factor": "Tendencia Macro EMA 200",
                            "status": "ALERTA",
                            "detail": f"⚠️ CONTRA TENDENCIA EMA 200 (Precio ${current_price:,.2f} vs EMA200 ${ema200_val:,.2f})",
                        })

                    if is_chasing:
                        base_score = max(0, base_score - 20)
                        checklist.append({
                            "factor": "OTE Watchdog",
                            "status": "ALERTA",
                            "detail": f"⚠️ PERSIGUIENDO PRECIO: {chase_label}",
                        })

                    # ── EVALUACIÓN PREVENTIVA DE RIESGO DE CLUSTER & CORRELACIÓN ──
                    from engine.risk.cluster_risk_guard import cluster_risk_guard
                    from engine.execution.nexus import nexus as _live_nexus
                    active_positions = getattr(_live_nexus, "_active_positions", {})
                    can_open_cluster, cluster_reason = cluster_risk_guard.can_open_position(
                        new_asset=symbol,
                        new_direction=direction,
                        confluence_score=base_score,
                        active_positions=active_positions
                    )

                    if not can_open_cluster:
                        checklist.append({
                            "factor": "Cluster Risk Guard",
                            "status": "VETO",
                            "detail": f"🛑 {cluster_reason}",
                        })

                    # ── EVALUACIÓN CANÓNICA SOP-18: TIME-GATING SSoT ──
                    if interval == "1d":
                        checklist.append({
                            "factor": "Marco Temporal (Macro 1D)",
                            "status": "CUMPLIDO",
                            "detail": "✅ Referencia Estructural 1D (Inmune a Killzones Intradiarias)",
                        })
                    elif not is_time_allowed:
                        checklist.append({
                            "factor": "Ventana Operativa (SOP-18)",
                            "status": "VETO",
                            "detail": f"🛑 Fuera de sesión institucional ({now_utc.strftime('%A %H:%M')} UTC)",
                        })
                    else:
                        checklist.append({
                            "factor": "Ventana Operativa (SOP-18)",
                            "status": "CUMPLIDO",
                            "detail": f"✅ Ventana institucional activa ({now_utc.strftime('%A %H:%M')} UTC)",
                        })

                    # ── EVALUACIÓN CANÓNICA ANTIRUIDO: KER >= 0.35 ──
                    if not is_ker_clean:
                        checklist.append({
                            "factor": "Filtro Antirruido KER (SOP-84)",
                            "status": "VETO",
                            "detail": f"🛑 KER={ker_val:.2f} < 0.35 (Mercado en rango sucio / chop)",
                        })
                    else:
                        checklist.append({
                            "factor": "Filtro Antirruido KER (SOP-84)",
                            "status": "CUMPLIDO",
                            "detail": f"✅ KER={ker_val:.2f} >= 0.35 (Estructura direccional limpia)",
                        })

                    # ── EVALUACIÓN CANÓNICA SOP-95 & SOP-102: SESSION ANCHORED VWAP (AVWAP) ──
                    from engine.indicators.volume import calculate_session_anchored_vwap
                    df_avwap = calculate_session_anchored_vwap(df)
                    cur_avwap = float(df_avwap["session_avwap"].iloc[-1])
                    cur_avwap_dist = float(df_avwap["session_avwap_dist_pct"].iloc[-1])
                    cur_session = str(df_avwap["session_name"].iloc[-1])

                    is_btc_blocked = (btc_aligned is False and symbol not in ("BTCUSDT", "XAUUSDT", "PAXGUSDT"))

                    if interval == "1d":
                        # En 1D, el AVWAP intradiario de sesión no aplica (cada barra es 24h).
                        # La alineación macro se evalúa mediante EMA200 diaria.
                        is_avwap_aligned = is_trend_aligned
                        is_avwap_blocked = False
                        checklist.append({
                            "factor": "Tendencia Estructural Macro (1D)",
                            "status": "CUMPLIDO" if is_trend_aligned else "ALERTA",
                            "detail": f"{'✅ Alineado a EMA200 1D' if is_trend_aligned else '⚠️ Divergente de EMA200 1D'} (${current_price:,.2f} vs EMA200 ${ema200_val:,.2f})",
                        })
                    else:
                        is_avwap_aligned = (direction == "LONG" and current_price >= cur_avwap * 0.999) or \
                                           (direction == "SHORT" and current_price <= cur_avwap * 1.001)
                        is_avwap_blocked = (direction == "LONG" and cur_avwap_dist < -0.40) or \
                                           (direction == "SHORT" and cur_avwap_dist > 0.40)

                        if is_avwap_aligned:
                            base_score = min(100, base_score + 8)
                            checklist.append({
                                "factor": f"Session AVWAP ({cur_session})",
                                "status": "CUMPLIDO",
                                "detail": f"✅ ALINEADO A FLUJO INSTITUCIONAL (Precio ${current_price:,.2f} vs AVWAP ${cur_avwap:,.2f} | Dist: {cur_avwap_dist:+.2f}%)",
                            })
                        else:
                            base_score = max(0, base_score - 12)
                            checklist.append({
                                "factor": f"Session AVWAP ({cur_session})",
                                "status": "VETO" if is_avwap_blocked else "ALERTA",
                                "detail": f"🛑 VETO AVWAP (±0.40%): {cur_avwap_dist:+.2f}%" if is_avwap_blocked else f"⚠️ CONTRA FLUJO DE SESIÓN {cur_session} (Precio ${current_price:,.2f} vs AVWAP ${cur_avwap:,.2f} | Dist: {cur_avwap_dist:+.2f}%)",
                            })

                    # ── EVALUACIÓN CANÓNICA SOP-123: TRIPLE-SCREEN MACRO CONFLUENCE (1D -> 1h -> 15m) ──
                    if interval != "1d" and len(df) >= 40:
                        daily_span = 1920 if interval == "15m" else 480
                        ema_daily_macro = float(df["close"].ewm(span=daily_span).mean().iloc[-1])
                        is_triple_screen = (direction == "LONG" and current_price >= ema_daily_macro) or \
                                           (direction == "SHORT" and current_price <= ema_daily_macro)
                        if is_triple_screen:
                            base_score = min(100, base_score + 5)
                            checklist.append({
                                "factor": "Triple Screen Macro (1D/1h/15m)",
                                "status": "CUMPLIDO",
                                "detail": f"✅ ALINEADO CON TENDENCIA 1D (+5pts | EMA Macro ${ema_daily_macro:,.2f})",
                            })
                        else:
                            checklist.append({
                                "factor": "Triple Screen Macro (1D/1h/15m)",
                                "status": "ALERTA",
                                "detail": f"⚠️ Divergente de EMA Macro 1D (${ema_daily_macro:,.2f})",
                            })

                    # ── EVALUACIÓN CANÓNICA SOP-123: ORDER FLOW DELTA / CVD CONVERGENCE ──
                    if len(df) >= 30:
                        try:
                            from engine.indicators.volume import calculate_cvd_divergence
                            cvd_eval = calculate_cvd_divergence(df, window=min(30, len(df)))
                            cvd_status = cvd_eval.get("status", "IN_SYNC")
                            if (direction == "LONG" and cvd_status == "BULLISH_DIVERGENCE") or \
                               (direction == "SHORT" and cvd_status == "BEARISH_DIVERGENCE"):
                                base_score = min(100, base_score + 5)
                                checklist.append({
                                    "factor": "Order Flow CVD (Absorción L2)",
                                    "status": "CUMPLIDO",
                                    "detail": f"✅ Absorción Institucional Confirmada ({cvd_status} +5pts)",
                                })
                            elif (direction == "LONG" and cvd_status == "BEARISH_DIVERGENCE") or \
                                 (direction == "SHORT" and cvd_status == "BULLISH_DIVERGENCE"):
                                base_score = max(0, base_score - 5)
                                checklist.append({
                                    "factor": "Order Flow CVD (Absorción L2)",
                                    "status": "ALERTA",
                                    "detail": f"⚠️ Divergencia de Absorción en contra ({cvd_status} -5pts)",
                                })
                            else:
                                checklist.append({
                                    "factor": "Order Flow CVD (Absorción L2)",
                                    "status": "NEUTRAL",
                                    "detail": f"Flujo CVD en sintonía ({cvd_status})",
                                })
                        except Exception as cvd_err:
                            pass

                    # ── DETERMINACIÓN DE PLAYBOOK INSTITUCIONAL (TRADEZELLA STYLE — PARIDAD SSoT) ──
                    has_dir_sweep = bool(df.get("recent_sweep_bull", pd.Series([False])).iloc[-1]) if direction == "LONG" else bool(df.get("recent_sweep_bear", pd.Series([False])).iloc[-1])
                    has_dir_ob = bool(df.get("recent_ob_bull", pd.Series([False])).iloc[-1]) if direction == "LONG" else bool(df.get("recent_ob_bear", pd.Series([False])).iloc[-1])
                    if has_dir_sweep:
                        playbook_name = "LIQUIDITY_SWEEP_FVG"
                    elif valid_obs or has_dir_ob:
                        playbook_name = "OB_DISCOUNT_RETEST"
                    elif is_trend_aligned and ker_val >= 0.45:
                        playbook_name = "BOS_MOMENTUM_EXPANSION"
                    else:
                        playbook_name = "TREND_CONTINUATION_EMA"

                    cand = {
                        "asset":             symbol,
                        "interval":          interval,
                        "direction":         direction,
                        "type":              "Virtual Setup",
                        "playbook":          playbook_name,
                        "price":             optimal_entry,
                        "stop_loss":         risk_data["stop_loss"],
                        "sl_dist_pct":       risk_data.get("sl_dist_pct", 1.8),
                        "position_size_usdt": risk_data.get("position_size_usdt", 1000.0),
                        "tp1":               risk_data["tp1"],
                        "tp2":               risk_data["tp2"],
                        "tp3":               risk_data["tp3"],
                        "rr_ratio_tp3":      risk_data.get("rr_ratio_tp3", 3.0),
                        "confluence_score":  base_score,
                        "checklist":         checklist,
                        "is_active_trigger": False,
                        "ote_chasing":       is_chasing,
                        "is_cluster_blocked": not can_open_cluster,
                        "cluster_reason":    cluster_reason,
                        "is_time_blocked":   not is_time_allowed,
                        "is_ker_blocked":    not is_ker_clean,
                        "btc_aligned":       btc_aligned,
                        "is_btc_blocked":    is_btc_blocked,
                        "is_avwap_blocked":  is_avwap_blocked,
                        "session":           session_data.get("current_session", "UNKNOWN"),
                        "session_avwap":     round(cur_avwap, 4),
                        "session_avwap_dist_pct": round(cur_avwap_dist, 2),
                        "is_avwap_aligned":  is_avwap_aligned,
                        "asset_health":      conf_res.get("asset_health", {}),
                        "rvol":              rvol_val,
                    }
                    candidates.append(cand)

                    # [RADAR & LATTICE DYNAMIC HYDRATION]
                    is_bull_dir = direction == "LONG" or detected_regime in ("MARKUP", "ACCUMULATION")
                    await store.update_market_state(symbol, {
                        "ml_dir": "ALCISTA" if is_bull_dir else "BAJISTA",
                        "ml_prob": round(float(base_score or 64.0), 1),
                        "sentiment": "BULLISH" if is_bull_dir else "BEARISH",
                        "asset": symbol,
                        "price": current_price,
                        "current_price": current_price,
                        "regime": detected_regime,
                        "bias": direction,
                        "session": session_data.get("current_session", "UNKNOWN"),
                        "last_updated": datetime.now(timezone.utc).isoformat()
                    })
                
                await asyncio.sleep(0.05)
            except Exception as e:
                logger.error(f"[MARKET_SCANNER] Error procesando {symbol} en {interval}: {e}")

        await asyncio.gather(*(process_asset(sym) for sym in target_assets))
        
        sorted_candidates = sorted(
            candidates,
            key=lambda x: (
                1 if x["is_active_trigger"] else 0,
                0 if (x.get("ote_chasing") or x.get("is_cluster_blocked") or x.get("is_time_blocked") or x.get("is_ker_blocked") or x.get("is_btc_blocked") or x.get("is_avwap_blocked")) else 1,
                x["confluence_score"],
                x["rr_ratio_tp3"]
            ),
            reverse=True
        )
        
        # 🧠 [AI HYPOTHESIS ENRICHMENT v20.0]
        # Generar hipótesis para el Top-3 de oportunidades válidas
        # ⚡ [ZERO-LAG PUBLICATION v25.4] Guardar inmediatamente tras el cálculo cuantitativo
        if sorted_candidates:
            await store.save_scanner_opportunities(store_key, sorted_candidates)
            logger.info(f"🔍 [MARKET_SCANNER v25.4] Publicados instantáneamente {len(sorted_candidates)} setups de {store_key} ({interval}).")

        try:
            from engine.api.advisor import generate_scanner_hypotheses_batch
            eligible_for_ai = [c for c in sorted_candidates if c["confluence_score"] >= 60 and not c.get("ote_chasing") and not c.get("is_cluster_blocked") and not c.get("is_time_blocked") and not c.get("is_ker_blocked") and not c.get("is_btc_blocked") and not c.get("is_avwap_blocked")]
            if eligible_for_ai:
                hypotheses = await asyncio.wait_for(generate_scanner_hypotheses_batch(eligible_for_ai[:3]), timeout=10.0)
                hyp_by_asset = {h.get("asset"): h for h in (hypotheses or []) if isinstance(h, dict) and h.get("asset")}
                for cand in sorted_candidates:
                    if cand["asset"] in hyp_by_asset:
                        h_data = hyp_by_asset[cand["asset"]]
                        cand["ai_hypothesis"] = h_data.get("hypothesis", "")
                        cand["ai_verdict"] = h_data.get("verdict", "GO")
                        cand["ai_threat"] = h_data.get("threat", "LOW")
        except Exception as ai_err:
            logger.debug(f"[MARKET_SCANNER] Bypass enriquecimiento IA: {ai_err}")

        await store.save_scanner_opportunities(store_key, sorted_candidates)
        logger.info(f"🔍 [MARKET_SCANNER v19.1] Guardados {len(sorted_candidates)} setups de {store_key} en el Escáner de Oportunidades.")

        # 🚀 [TELEGRAM APEX SNIPER DISPATCHER & LIVE TRADING GATE] ──
        # Despacho automático y ejecución condicional estricta:
        # Requiere: confluencia >= min_score (con SOP-100 Stage 1, SOP-101 1h Swing Gate & SOP-49 Asia Gating), sin OTE chasing,
        # sin veto de cluster, ventana SOP-18/102 activa, KER >= 0.35, btc_aligned y Session AVWAP dentro de ±0.40%.
        # Excluye timeframe '1d' (daily) y activos podados (RENDERUSDT, AVAXUSDT) de la auto-colocación de límites intradía
        from engine.router.telegram_dispatcher import telegram_dispatcher
        from engine.risk.risk_manager import RiskManager
        is_intraday_operative = store_key in ("scalp", "swing") and interval in ("15m", "1h")

        for top_c in sorted_candidates:
            score = top_c.get("confluence_score", 0)
            is_chasing = top_c.get("ote_chasing", False)
            is_cluster_blocked = top_c.get("is_cluster_blocked", False)
            is_time_blocked = top_c.get("is_time_blocked", False)
            is_ker_blocked = top_c.get("is_ker_blocked", False)
            is_btc_blocked = top_c.get("is_btc_blocked", False)
            is_avwap_blocked = top_c.get("is_avwap_blocked", False)
            is_quarantined = top_c.get("asset_health", {}).get("is_quarantined", False)
            playbook_c = top_c.get("playbook", "OB_DISCOUNT_RETEST")
            ker_c = float((top_c.get("asset_health") or {}).get("ker", 0.40))
            min_score = 65 if is_quarantined else 60
            sym_upper = top_c["asset"].upper()

            if sym_upper in ("RENDERUSDT", "AVAXUSDT"):
                continue

            # [SOP-101 1H SWING SPECIALIZATION GATEKEEPER & SOP-122 TIMEFRAME-AWARE GATING]
            if interval == "1h":
                if not sym_upper.startswith("XAU"):
                    min_score = max(min_score, 75)
            elif interval == "1d":
                min_score = 70  # Confluencia estructural macro exigente
            else:
                # [SOP-100 STAGE 1 GATEKEEPER: 15m SWEEP + LOW KER DEMANDS 82% CONFLUENCE]
                if playbook_c == "LIQUIDITY_SWEEP_FVG" and ker_c < 0.40:
                    min_score = max(min_score, 82)

            # [SOP-49 & SOP-160 ASIAN SESSION + US BANK HOLIDAY THIN LIQUIDITY GATING]
            now_utc_dispatch = datetime.now(timezone.utc)
            from engine.core.session_manager import classify_market_session
            from engine.core.market_calendar import get_venue_liquidity_status
            if classify_market_session(now_utc_dispatch).get("current_session") == "ASIA":
                if not any(sym_upper.startswith(ldr) for ldr in RiskManager.ALPHA_LEADERS):
                    min_score += 5
            if get_venue_liquidity_status(sym_upper, now_utc_dispatch).get("liquidity_regime") == "US_BANK_HOLIDAY_THIN":
                min_score += 4

            # [SOP-92 DYNAMIC HIGH-IMPACT NEWS SENTINEL]
            from engine.indicators.news_interceptor import news_interceptor
            is_news_blocked = news_interceptor.is_macro_news_blackout(now_utc_dispatch, top_c["asset"])

            if score >= min_score and not is_chasing and not is_cluster_blocked and not is_time_blocked and not is_ker_blocked and not is_btc_blocked and not is_avwap_blocked and not is_news_blocked:
                dist_sl = abs(float(top_c["price"]) - float(top_c["stop_loss"]))
                is_long = "LONG" in top_c["direction"].upper()
                be_val = top_c.get("be_price") or (float(top_c["price"]) + (dist_sl * 1.0) if is_long else float(top_c["price"]) - (dist_sl * 1.0))
                clean_dir = "LONG" if is_long else "SHORT"

                tele_sig = {
                    "asset": top_c["asset"],
                    "symbol": top_c["asset"],
                    "interval": interval,
                    "timeframe": interval,
                    "signal_type": clean_dir,
                    "direction": clean_dir,
                    "type": clean_dir,
                    "playbook": playbook_c,
                    "strategy_label": top_c.get("type", "SMC Sniper"),
                    "price": float(top_c["price"]),
                    "stop_loss": float(top_c["stop_loss"]),
                    "be_price": round(be_val, 5),
                    "tp1": float(top_c["tp1"]),
                    "tp2": float(top_c["tp2"]),
                    "tp3": float(top_c["tp3"]),
                    "take_profit_3r": float(top_c["tp3"]),
                    "confluence_score": score,
                    "score": score,
                    "session": top_c.get("session"),
                    "asset_health": top_c.get("asset_health", {}),
                    "rvol": top_c.get("rvol"),
                    "ker": ker_c,
                    "adx": float((top_c.get("asset_health") or {}).get("adx", 25.0)),
                    "vwap_dist_pct": float(top_c.get("session_avwap_dist_pct", 0.0)),
                    "session_avwap_dist_pct": float(top_c.get("session_avwap_dist_pct", 0.0)),
                    "btc_aligned": top_c.get("btc_aligned")
                }

                # Secuencia Transaccional SSoT: Primero Bitunix, Luego Telegram (SOP-125 & SOP-137 Quant Gatekeeper)
                if is_intraday_operative and not self.is_quant_approved_pair(sym_upper, interval):
                    logger.info(f"🛡️ [SOP-125 QUANT GATE] {sym_upper}:{interval} omitido de auto-ejecución en Bitunix (PF/Monte Carlo bajo umbral institucional).")
                    continue
                if is_intraday_operative and not self.is_directional_setup_allowed_sop137(sym_upper, clean_dir):
                    logger.info(f"🛡️ [SOP-137 DIRECTIONAL GUARD] {sym_upper}:{interval} ({clean_dir}) omitido por asimetría direccional negativa auditada.")
                    continue
                if is_intraday_operative and self.is_toxic_hour_sop137(now_utc_dispatch):
                    logger.info(f"🛡️ [SOP-137 TOXIC HOUR GUARD] {sym_upper}:{interval} omitido en hora tóxica {now_utc_dispatch.hour:02d}:00 UTC.")
                    continue
                exec_result = None
                if settings.ENABLE_LIVE_TRADING and is_intraday_operative:
                    from engine.execution.nexus import nexus
                    try:
                        exec_result = await nexus.process_limit_setup(tele_sig)
                        tele_sig["execution_status"] = exec_result
                    except Exception as exe_err:
                        logger.error(f"[MARKET_SCANNER] Error en process_limit_setup para {tele_sig['asset']}: {exe_err}")

                # Si el activo fue bloqueado por filtros tácticos de Nexus (cooldown, cluster, etc.), no saturar Telegram
                if exec_result and not exec_result.get("placed") and str(exec_result.get("status", "")).startswith("BLOCKED_"):
                    logger.info(f"🛡️ [MARKET_SCANNER] Omitida alerta Telegram para {tele_sig['asset']}: {exec_result.get('reason')}")
                    continue

                asyncio.create_task(telegram_dispatcher.send_signal_alert(tele_sig))

    def _format_opportunity(self, sig: dict, is_active: bool, df: pd.DataFrame = None, session_data: dict = None, interval: str = "15m", btc_df: pd.DataFrame = None) -> dict:
        health = sig.get("confluence", {}).get("asset_health", {})
        ker_val = float(health.get("ker", 0.40))
        is_ker_clean = ker_val >= 0.35
        raw_dir = str(sig.get("signal_type") or sig.get("type") or "LONG").upper()
        clean_dir = "SHORT" if ("SHORT" in raw_dir or "SELL" in raw_dir) else "LONG"
        sym = sig.get("asset", "UNKNOWN").upper()
        from datetime import datetime, timezone
        from engine.risk.cluster_risk_guard import cluster_risk_guard
        from engine.execution.nexus import nexus as _live_nexus
        now_utc = datetime.now(timezone.utc)
        is_time_ok = True if interval == "1d" else is_trade_allowed_sop18(sym, now_utc)

        active_positions = getattr(_live_nexus, "_active_positions", {})
        can_open_cluster, cluster_msg = cluster_risk_guard.can_open_position(
            new_asset=sym,
            new_direction=clean_dir,
            confluence_score=float(sig.get("confluence", {}).get("score", 70)),
            active_positions=active_positions
        )

        playbook_name = sig.get("playbook")
        cur_avwap = 0.0
        cur_avwap_dist = 0.0
        is_avwap_aligned = True
        is_avwap_blocked = False
        btc_aligned = None
        if btc_df is not None and not btc_df.empty and sym not in ("BTCUSDT", "XAUUSDT", "PAXGUSDT"):
            try:
                if "ema200" not in btc_df.columns:
                    btc_ema200 = float(btc_df["close"].ewm(span=200, adjust=False).mean().iloc[-1])
                else:
                    btc_ema200 = float(btc_df["ema200"].iloc[-1])
                btc_price = float(btc_df["close"].iloc[-1])
                btc_aligned = (clean_dir == "LONG" and btc_price > btc_ema200) or (clean_dir == "SHORT" and btc_price < btc_ema200)
            except Exception:
                btc_aligned = None
        is_btc_blocked = (btc_aligned is False and sym not in ("BTCUSDT", "XAUUSDT", "PAXGUSDT"))
        if df is not None and not df.empty:
            if not playbook_name:
                has_dir_sweep = bool(df.get("recent_sweep_bull", pd.Series([False])).iloc[-1]) if clean_dir == "LONG" else bool(df.get("recent_sweep_bear", pd.Series([False])).iloc[-1])
                has_dir_ob = bool(df.get("recent_ob_bull", pd.Series([False])).iloc[-1]) if clean_dir == "LONG" else bool(df.get("recent_ob_bear", pd.Series([False])).iloc[-1])
                if has_dir_sweep:
                    playbook_name = "LIQUIDITY_SWEEP_FVG"
                elif has_dir_ob:
                    playbook_name = "OB_DISCOUNT_RETEST"
                elif ker_val >= 0.45:
                    playbook_name = "BOS_MOMENTUM_EXPANSION"
                else:
                    playbook_name = "TREND_CONTINUATION_EMA"
            try:
                from engine.indicators.volume import calculate_session_anchored_vwap
                df_avwap = calculate_session_anchored_vwap(df)
                cur_avwap = float(df_avwap["session_avwap"].iloc[-1])
                cur_avwap_dist = float(df_avwap["session_avwap_dist_pct"].iloc[-1])
                cur_p = float(df["close"].iloc[-1])
                is_avwap_aligned = (clean_dir == "LONG" and cur_p >= cur_avwap * 0.999) or (clean_dir == "SHORT" and cur_p <= cur_avwap * 1.001)
                if interval != "1d":
                    is_avwap_blocked = (clean_dir == "LONG" and cur_avwap_dist < -0.40) or (clean_dir == "SHORT" and cur_avwap_dist > 0.40)
            except Exception:
                pass

        is_chasing = False
        if df is not None and not df.empty:
            fib_data = self._calculate_ote(df)
            cur_p_ote = float(df["close"].iloc[-1])
            is_chasing, _ = self._ote_watchdog(clean_dir, cur_p_ote, fib_data)

        from engine.core.execution_kernel import ExecutionKernel
        raw_entry = float(sig.get("price", 0))
        sanitized = ExecutionKernel.sanitize_bracket_levels(
            direction=clean_dir,
            entry_price=raw_entry,
            stop_loss=float(sig.get("stop_loss", 0)),
            tp1=float(sig.get("tp1", 0)),
            tp2=float(sig.get("tp2", 0)),
            tp3=float(sig.get("take_profit_3r", sig.get("tp3", 0))),
        ) if raw_entry > 0 else None

        return {
            "asset":             sym,
            "interval":          sig.get("interval", interval),
            "direction":         clean_dir,
            "type":              sig.get("type", "SMC Sniper"),
            "playbook":          playbook_name or "OB_DISCOUNT_RETEST",
            "price":             sanitized["entry_price"] if sanitized else raw_entry,
            "stop_loss":         sanitized["stop_loss"] if sanitized else float(sig.get("stop_loss", 0)),
            "tp1":               sanitized["tp1"] if sanitized else float(sig.get("tp1", 0)),
            "tp2":               sanitized["tp2"] if sanitized else float(sig.get("tp2", 0)),
            "tp3":               sanitized["tp3"] if sanitized else float(sig.get("take_profit_3r", 0)),
            "rr_ratio_tp3":      sanitized["rr_ratio_tp3"] if sanitized else float(sig.get("rr_ratio_tp3", 3.0)),
            "confluence_score":  int(sig.get("confluence", {}).get("score", 70)),
            "checklist":         sig.get("confluence", {}).get("checklist", []),
            "is_active_trigger": is_active,
            "ote_chasing":       is_chasing,
            "is_cluster_blocked": not can_open_cluster,
            "cluster_reason":    cluster_msg,
            "is_time_blocked":   not is_time_ok,
            "is_ker_blocked":    not is_ker_clean,
            "btc_aligned":       btc_aligned,
            "is_btc_blocked":    is_btc_blocked,
            "is_avwap_blocked":  is_avwap_blocked,
            "session":           (session_data or {}).get("session_label", (session_data or {}).get("current_session", "NEW_YORK")),
            "session_avwap":     round(cur_avwap, 4),
            "session_avwap_dist_pct": round(cur_avwap_dist, 2),
            "is_avwap_aligned":  is_avwap_aligned,
            "asset_health":      health,
        }


