# AGENTS.md — Protocolo de Gobernanza y Arquitectura Institucional

> **Regla Cero para Agentes de IA y Desarrolladores:**
> Este documento contiene los estándares y reglas **innegociables** del proyecto. Ningún cambio de código o refactorización puede violar estos principios bajo ninguna circunstancia.

---

## 1. Jerarquía Unidireccional Feature-Sliced Design (FSD)

La arquitectura de la aplicación frontend y capas de aplicación reside en `src/` y debe respetar estrictamente la jerarquía de capas unidireccional:

$$\text{app} \longrightarrow \text{features} \longrightarrow \text{entities} \longrightarrow \text{shared}$$

```mermaid
graph TD
    App["src/app (Routing, Layouts, Providers)"] --> Features["src/features (Interactive Slices & Server Actions)"]
    Features --> Entities["src/entities (Domain Models, Zod Schemas, DB Types)"]
    Entities --> Shared["src/shared (Primitives, DB Client, Auth, UI Kit)"]
    Features --> Shared
    App --> Shared
```

### Reglas de Dependencia e Importación:
1. **Flujo Descendente Exclusivo:** Una capa inferior **NUNCA** puede importar de una capa superior (ej: `shared` no puede importar de `entities`, `entities` no puede importar de `features`).
2. **Aislamiento entre Features Hermanas:** Una feature **NUNCA** puede importar directamente de otra feature (ej: `src/features/order-execution` no puede importar de `src/features/risk-analytics`). Si dos features requieren lógica común, dicha lógica debe promoverse a `entities` o `shared`.
3. **Public API (Barrel Exports):** Cada slice o módulo debe exponer sus símbolos a través de un archivo `index.ts`. No se permiten imports profundos que rompan el encapsulamiento.

---

## 2. Seguridad en Server Actions y Aislamiento Multi-Tenant

Todo Server Action, mutación o endpoint de datos debe operar bajo el principio de **Defensa en Profundidad y Confianza Cero (Zero Trust)**:

1. **Validación Zod Obligatoria en Entradas:**
   * Ningún parámetro externo o `rawInput` puede procesarse sin pasar por un esquema Zod (`.safeParse()` o `.parse()`).
   * No se admiten tipos `any` o conversiones ciegas.
2. **Verificación Estricta de Sesión:**
   * Toda mutación debe invocar obligatoriamente `requireUserSession()` antes de consultar o modificar el estado.
   * La sesión autenticada es la única fuente de verdad para el `userId` y `tenantId`.
3. **Aislamiento Multi-Tenant en Queries (Anti-IDOR):**
   * Queda terminantemente prohibido ejecutar queries o mutaciones basadas únicamente en el identificador de la entidad (`id`).
   * Toda consulta debe filtrar explícitamente por el usuario o tenant propietario:
     ```typescript
     // Patrón Drizzle / SQL canónico innegociable:
     and(eq(table.id, targetId), eq(table.userId, session.userId))
     ```
   * Si la consulta es a nivel de organización/tenant:
     ```typescript
     and(eq(table.id, targetId), eq(table.tenantId, session.tenantId))
     ```
   * El helper `assertTenantOwnership(entity, session)` debe ejecutarse antes de cualquier mutación o exposición de datos.

---

## 3. Estándares de Diseño UI/UX y Accesibilidad

Toda interfaz gráfica debe construirse bajo estándares de ingeniería ergonómica y accesibilidad internacional:

1. **Retícula Base 8 (8-Point Grid System):**
   * Todos los márgenes, rellenos (`paddings`), espaciados (`gaps`) y dimensiones estructurales deben ser múltiplos estrictos de 8 píxeles (`8px`, `16px`, `24px`, `32px`, `40px`, `48px`, etc.).
   * En Tailwind CSS: `p-2` (8px), `p-4` (16px), `gap-2` (8px), `gap-4` (16px), `gap-6` (24px). La única excepción es micro-espaciado de texto de 4px (`p-1`).
2. **Contraste Perceptual WCAG 2.2 Nivel AA:**
   * Todo texto, etiqueta o control interactivo debe mantener una relación de contraste mínima de **4.5:1** contra su fondo inmediato (o **3:1** para texto grande $\ge 18\text{pt}$ / $24\text{px}$).
   * Los estados deshabilitados o alertas secundarias deben seguir siendo legibles y reconocibles por lectores de pantalla.
3. **Touch Targets Ergonómicos ($\ge 44 \times 44\text{px}$):**
   * Todo elemento interactivo (botones, inputs, selectores, pestañas) debe tener un área táctil mínima de **$44 \times 44\text{px}$** (`min-h-[44px] min-w-[44px]`) según Fitts's Law y las directrices WCAG 2.2 Success Criterion 2.5.8.
4. **Optimización Thumb Zone en Móvil:**
   * Las acciones primarias y botones de confirmación/ejecución deben ubicarse en la zona accesible con el pulgar (tercio inferior de la pantalla).

---

## 4. Suite de Verificación y Testing de Grado Industrial

**Prohibición de Cierre Prematuro:** Ninguna tarea, issue o pull request puede darse por concluida si no se cumplen simultáneamente las siguientes dos condiciones:

1. **`npm run typecheck` en Verde:** Cero errores de compilación TypeScript (`tsc --noEmit`).
2. **`npm test` en Verde:** 100% de los tests unitarios y de integración de Vitest pasando exitosamente.
3. **Pruebas de Regresión Cuantitativa (Dual-Engine):** Si el cambio involucra la lógica algorítmica compartida o la API de telemetría con Python, debe ejecutarse también `npm run test:engine` (`pytest engine/tests/`) o `npm run test:all`.
4. **Paridad Cuantitativa Estricta y Cero Ganancia Fantasma (Zero Phantom Profit):** Queda terminantemente prohibido calcular precios de órdenes límite (ej: 1.2R, 2.0R) y acreditar valores de R superiores (ej: 1.3R, 2.5R) en backtest o simulaciones. Toda acreditación de retorno en R debe corresponder con exactitud matemática al nivel de precio donde se llena la orden en el exchange (`outcome_r = target_r * volume_pct * total_multiplier`). La lógica de mitigación anticipada (SOP-25 @ -0.65R) y protección a Breakeven/+1.0R debe ser 100% simétrica entre simulación y ejecución en vivo (`TradeManager` / `BitunixExecutor`).
5. **Aislamiento Estricto y Cifrado Multi-Cuenta (SOP-57 / SOP-58):** Toda cuenta secundaria agregada al sistema debe almacenar sus credenciales cifradas con AES-256 Fernet (`enc:v1:`). Durante la gestión de órdenes en vivo (`Nexus` y `TradeManager`), cada cuenta debe mantener aislamiento total en sus `positionId` y memoria local (`mem_key = f"{acc_id}_{asset}"`), impidiendo la propagación cruzada de IDs o balances entre cuentas.
6. **Eficiencia y Gobernanza de Base de Datos (Turso LibSQL SSoT):**
   * Toda consulta multi-tenant en Drizzle debe apoyarse en índices compuestos explícitos (`idx_trades_tenant_created`, `idx_signals_tenant_created`, `idx_accounts_tenant_user`), quedando terminantemente prohibidos escaneos de tabla completa (`FULL TABLE SCAN`).
   * Toda auditoría de almacenamiento o comprobación agregada debe ejecutarse mediante pipelines o batches unificados (`client.batch`), limitando roundtrips de red a $<300\text{ms}$.
   * El ciclo de vida de persistencia del bot en Python debe ser no bloqueante y asíncrono (`turso_sync.dispatch_trade_async`), protegiendo el hilo de ejecución HFT de latencias externas.
7. **Inmunidad a Dependencias Temporales en Tests (Time-Gated Testing Isolation):**
   * Toda prueba unitaria o de integración de componentes que ejecuten lógica de despacho o pre-flight de órdenes (`NexusNode.process_limit_setup`) debe aislar explícitamente los filtros de ventana horaria (`is_trade_allowed_sop18`), asegurando que la suite de pruebas sea 100% determinista e inmune a la hora o día de ejecución de CI/CD.
8. **Universo Canónico y Sincronización Estricta 1:1 de Activos (SSoT Universe Alignment):**
   * Queda terminantemente prohibido escanear, procesar o presentar en frontend activos que no formen parte del Universo Canónico Auditado en Backtest (`CANONICAL_AUDITED_UNIVERSE`: 13 activos exactos).
   * Todo activo con expectativa matemática negativa auditada (`AVAXUSDT`, `RENDERUSDT`) debe permanecer vetado y podado a través de todo el stack (`nexus.py`, `market_scanner.py`, `config.py`, `entities/signal`, `telemetry/constants.ts`, paneles de UI).
   * Las rotaciones dinámicas no auditadas deben permanecer desactivadas en producción (`ENABLE_DYNAMIC_WATCHLIST = False`), concentrando el 100% del rendimiento en el universo estadísticamente probado.
9. **Cosecha Asimétrica de Fat Tails y Ratchet en Runners Post-TP3 (SOP-104):**
   * En la porción residual (10-20%) tras tocar TP3, la fase `RUNNER_EXPANSION` debe blindar irrevocablemente el SL en TP2 como piso mínimo absoluto. A medida que el precio avance a $+4.0\text{R}$, $+6.0\text{R}$, $+8.0\text{R}$ y $+10.0\text{R}$, el ratchet escalonado elevará los pisos a $\text{TP3}$, $+4.5\text{R}$, $+6.5\text{R}$ y $+8.5\text{R}$ respectivamente, combinándose con el Chandelier Exit ($1.5 \times \text{ATR}$) sin permitir retroceso alguno del SL.
10. **Aceleración Mega-Kelly en la Trinidad y Gobernanza de Incubación (SOP-103 & SOP-105):**
   * La Trinidad (`BNB`, `SOL`, `FET`) podrá acelerar su asignación a $1.35\text{x}$ base y hasta $1.50\text{x}$ (riesgo máx. $3.50\%$) únicamente cuando no existan rachas de pérdidas activas (`streak_losses == 0`). Toda rotación o reemplazo de activos del Universo Canónico debe pasar por la auditoría rodante de 60 días de `AssetIncubator` con umbrales estrictos ($\text{Sharpe} \ge 1.80$, Expectativa $\ge 0.20\text{R}$, $\text{PF} \ge 1.30$).
11. **Inferencia de Fase y Proyección de Escenarios Análogos (SOP-106):**
   * Toda decisión de ajuste de parámetros tácticos (trailing runners, multiplicadores de convicción y umbrales de confluencia) debe fundamentarse en la coincidencia de análogos históricos del backtest auditado (`MarketRegimeScenarioAnalyzer`). Queda prohibido alterar las reglas de entrada si el régimen actual (`BULL_EXPANSION`) arroja un Profit Factor superior a $1.80$ y expectativa positiva comprobada en su muestra espejo.
12. **Orquestación Cuantitativa de Ciclos Históricos Multi-Año (2020-2026):**
   * Toda proyección macro y justificación de modificaciones tácticas en fases de rango o consolidación debe contrastarse contra la muestra de ciclos históricos multi-año (`MultiYearRegimeAnalogOrchestrator`).
   * Se prohíbe introducir compras o ventas a mercado en fases de consolidación de rango alto: los ciclos 2020, 2022 y 2024 demuestran que las entradas a mercado en zonas de compresión sufren un 68% de pérdidas por mechas de barrido previo. Toda entrada debe situarse en descuentos OTE (61.8% - 78.6%) u Order Blocks no mitigados con confluencia institucional.
   * Todo ajuste a parámetros de trailing o sizing debe preservar la inviolabilidad del capital: SL mínimo blindado en TP2 tras alcanzar TP3 (SOP-104) y desescalada inmediata de Mega-Kelly ante la primera pérdida (`streak_losses > 0`).

13. **Gobernanza de Resiliencia Estocástica y Value-at-Risk (SOP-107):**
   * Toda modificación cuantitativa en reglas de entrada, filtros de confluencia o mallas de salida debe someterse a la simulación Monte Carlo de 10,000 caminos (`MonteCarloResilienceEngine`).
   * Ninguna versión de la estrategia puede desplegarse en producción si la probabilidad estocástica de ganancia en 100 trades desciende del 90.0%, si el $VaR_{99\%}$ es inferior a $+10.0\text{R}$, o si el riesgo de ruina de capital inicial supera el $2.5\%$.
   * Toda auditoría de curva de capital debe certificar la calificación de grado institucional `TIER_1_AAA`.

14. **Gobernanza de Microestructura L2 y Desbalance de Libro (SOP-108):**
   * Ninguna orden límite puede dispararse en el exchange sin la auditoría previa del libro L2 (`OrderBookMicrostructureSentinel`).
   * Queda terminantemente prohibido ejecutar compras si el Order Book Imbalance (OBI) es inferior a $-0.35$ o si el spread relativo excede los $8.0\text{ bps}$.
15. **Protección de Carry Drag y Funding Rates (SOP-109):**
   * Todo runner en fase `RUNNER_EXPANSION` debe auditar el coste acumulado de funding. Si el APR anualizado de la tasa de financiamiento supera el $50.0\%$ o si el arrastre en R devengado alcanza $0.50\text{R}$, el trailing ratchet debe apretarse obligatoriamente de $1.5\times\text{ATR}$ a $1.0\times\text{ATR}$ para impedir la erosión del alfa.
16. **Inviolabilidad de Alta Disponibilidad y Anti-Split-Brain (SOP-110):**
   * Toda transición de liderazgo entre nodos regionales debe apoyarse en la base de datos Turso LibSQL Cloud mediante leases atómicos (TTL 15s) y Compare-And-Swap (CAS).
   * Ningún nodo puede despachar órdenes sin verificar el lease activo y el `client_order_id` determinista (SOP-50), imposibilitando envíos duplicados ante latencias de red.

17. **Gobernanza de Despacho de Eventos en Telegram y Ciclo de Vida (SOP-111):**
   * Toda orden límite colocada exitosamente en el exchange (`execution_status.placed == True`) debe despacharse obligatoriamente a Telegram con su badge de confirmación e ID de orden. Queda prohibido que el filtro de órdenes pendientes de memoria (`_pending_limit_symbols`) suprima la alerta de colocación inicial del activo (prevención de auto-supresión destructiva).
   * Todo hito del ciclo de vida de una posición (adopción externa por reconciliador, avance a Breakeven/TP1 y cierre definitivo con PnL neto) debe emitir eventos asíncronos desacoplados a través de `telegram_dispatcher`.

18. **Gobernanza de OrderBlocks Graduados y Gravedad de Liquidación (SOP-112):**
   * Todo Order Block generado en structure.py debe portar sus metricas de calidad (olume_ratio, strength_score, 	ouch_count, is_virgin).
   * Queda terminantemente prohibido disparar entradas de alta convicción en Order Blocks degradados (con 3 o más testeos previos sin re-expansión estructural).
   * Cuando un cluster de liquidación masiva (>80% de fuerza) coincida geográficamente con un Order Block activo, el motor de confluencia debe aplicar la bonificación por Confluencia Magnética Dual (+5.0 pts).

19. **Inviolabilidad del Universo Canónico en Adopción de Posiciones (SOP-113):**
   * El reconciliador de posiciones externas (`NexusNode._sync_exchange_positions_loop`) tiene prohibido adoptar, asumir o gestionar cualquier posición en el exchange cuyo activo no pertenezca estrictamente al `CANONICAL_AUDITED_UNIVERSE` (13 activos auditados).
   * Si se detecta una posición en un activo no canónico (ej: `QNTUSDT`), el sistema debe rechazar su incorporación, loguear un veto crítico y emitir inmediatamente una alerta de seguridad por Telegram (`send_unauthorized_position_alert`), impidiendo que trades no autorizados o manuales consuman margen de riesgo algorítmico o sufran asignación ciega de Stop Loss.

20. **Blindaje Direccional Cuantitativo en Régimen RANGING (SOP-114):**
   * En régimen de consolidación o rango (`RANGING`), queda prohibido otorgar puntaje incondicional de narrativa tanto a compras como a ventas.
   * Las operaciones LONG en rango exigen obligatoriamente cotizar con descuento institucional relativo a VWAP (`vwap_dist_pct <= +0.20%`) y alineación macro con BTC (`btc_aligned is not False`).
   * Las operaciones SHORT en rango exigen cotizar en zona de sobreprecio institucional (`vwap_dist_pct >= -0.20%`). Toda entrada que viole estos umbrales sufrirá penalización de narrativa y veto en el motor de confluencia.

---

## 5. Gobernanza "Doc-as-Code" en Cascada

El código y la documentación son artefactos sincronizados en un solo ciclo de vida:

1. **Actualización en Cascada Obligatoria:**
   * Cualquier adición, eliminación o modificación arquitectónica, de endpoints o de modelo de datos debe actualizar de inmediato:
     * `README.md`: Resumen general de capacidades y comandos de ejecución.
     * `docs/architecture/BLUEPRINT_2026.md`: Registro exhaustivo de la arquitectura en capas, esquema de datos y estado de fases.
     * `AGENTS.md`: Registro de nuevas reglas de gobernanza o refinamiento de protocolos.
2. **Inmutabilidad de Decisiones:** Los agentes no deben contradecir decisiones registradas en `BLUEPRINT_2026.md` sin justificación técnica explícita y aprobación del usuario.

---

## 6. Convención de Git Semántico (Conventional Commits)

Todos los mensajes de commit deben seguir estrictamente el estándar de Conventional Commits v1.0.0:

```
<tipo>(<alcance opcional>): <descripción imperativa en presente>

[cuerpo explicativo opcional]

[pie de commit / referencias a issues opcional]
```

### Tipos Permitidos:
* `feat:` Nueva funcionalidad para el usuario final o nueva slice de feature.
* `fix:` Corrección de un bug o brecha de seguridad.
* `refactor:` Cambio en el código que no corrige un bug ni añade una funcionalidad (ej: reestructuración FSD).
* `test:` Adición o refactorización de tests unitarios/integración.
* `docs:` Cambios exclusivos en documentación (`AGENTS.md`, `BLUEPRINT_2026.md`, `README.md`).
* `chore:` Tareas rutinarias de mantenimiento, dependencias o configuración de build.
* `perf:` Mejoras de rendimiento o reducción de latencia.

---

## 7. Regla 17: Inviolabilidad de Telemetría y Protección Anti-Posiciones Fantasma (SOP-115)

1. **Cero Fallbacks Ficticios en Alertas:**
   * El despachador de señales de Telegram (`telegram_dispatcher.py`) jamás debe inyectar valores fijos por defecto (como `RVOL 1.6x` o `KER 0.35`) cuando falte telemetría de mercado. Si un factor cuantitativo no está medido en vivo, debe omitirse o marcarse como no disponible.
2. **Veto de Horarios RTH para Índices Bursátiles:**
   * Índices TradFi (`US30`, `US100`, `SPX500`) tienen veto innegociable de despacho en sesión `ASIA` u `OFF_HOURS`, protegiendo la cuenta contra trampas de liquidez baja y spreads excesivos.
3. **State Machine Estricto en TradeManager:**
   * Todo gestor de ciclo de vida (`TradeManager`) debe mantener el conjunto de estados ya notificados (`_dispatched_trade_stages`) para impedir ráfagas de falsos Take Profits o retrocesos lógicos ante desconexiones de la API.

---

## 8. Regla 18: Inviolabilidad de Colocación Inmediata de Take Profit Nativo y Blindaje Multi-Cuenta (SOP-117)

1. **Paridad Nativa de TP y SL en Órdenes de Entrada (Zero Phantom Orders):**
   * Toda orden despachada al exchange (`place_limit_signal` y `execute_signal` en `BitunixExecutor`) debe inyectar inmediatamente en su payload los parámetros nativos de Take Profit (`tpPrice`, `tpStopType="LAST_PRICE"`, `tpOrderType="MARKET"`), asegurando que la posición quede blindada con SL y TP simultáneamente en el motor de casamiento del exchange antes de que la orden sea llenada o reconciliada.
2. **Reconciliación Activa y Auto-Healing Continuo:**
   * El reconciliador continuo en `NexusNode` y `TradeManager` debe auditar en cada ciclo las órdenes de cierre y el endpoint de TPSL de todas las cuentas vinculadas. Si una posición abierta carece de órdenes de Take Profit en el libro o en el motor TPSL, el sistema debe disparar la auto-reparación inmediata dividiendo el volumen en la grilla canónica institucional (50% / 30% / 20%).
3. **Aislamiento Multi-Cuenta en Ejecución y Protección:**
   * Toda cuenta vinculada debe despachar y gestionar sus órdenes límite y de protección de forma totalmente desacoplada, con cerrojos atómicos independientes y consulta asíncrona de posiciones reales, previniendo estados huérfanos o desprotegidos ante latencias de red.

---

## 9. Regla 19: Inviolabilidad de PositionId, Preservación de Take Profit y Cierres de Emergencia en Bitunix (SOP-118)

1. **Obligatoriedad de PositionId en Órdenes de Cierre (`tradeSide="CLOSE"`):**
   * El motor de Bitunix en modo Hedge/Aislado exige de manera innegociable el campo numérico `positionId` en cualquier orden de cierre (`tradeSide: "CLOSE"`), tanto para órdenes límite como a mercado.
   * `close_position_market()` debe resolver obligatoriamente `real_pos_id` e inyectarlo en el payload principal, evitando el fallo `10002 Parameter error` que impedía liquidar posiciones con Stop Loss perforado (SOP-58).
2. **Preservación Invariante de Take Profit en Modificaciones de Stop Loss:**
   * Al mover el Stop Loss a Fast BE (+1.0R/+1.2R) o Trailing Estructural en `place_position_tpsl` / `modify_position_tpsl`, si no se provee un nuevo `tp_price`, el sistema debe auditar y preservar el Take Profit preexistente en Bitunix (`raw_tp_str`), prohibiendo que una actualización de SL elimine o deje huérfano el TP en el exchange.
3. **Fallback Inmediato de Take Profit Nativo de Posición ante Rechazo de Salidas Límite:**
   * Si una orden de salida límite fragmentada (50/30/20) es rechazada por el exchange en el reconciliador de `NexusNode`, el sistema debe activar automáticamente el fallback a orden nativa de posición (`place_position_tpsl`) con el TP objetivo, garantizando que ninguna posición activa permanezca sin Take Profit en Bitunix.
4. **Homogeneidad de Dependencias en Workers y Centinelas:**
   * Queda estrictamente prohibido importar librerías externas no declaradas como `loguru` en módulos del engine (`asset_incubator.py`). Todo registro debe realizarse a través del logger canónico centralizado (`engine.core.logger`).

---

## 10. Regla 20: Protocolo de Auditoría de Paridad Teórica vs. Ejecución Práctica en Vivo (SOP-119)

1. **Paridad Empírica y Modelado de Fricción (Haircut Cuantitativo):**
   * Toda métrica expuesta como "en vivo" debe contemplar el factor de degradación por fricción real de mercado (~11.6% Haircut).
   * La expectativa teórica del backtest (+0.224R) y las proyecciones de Monte Carlo deben contrastarse con la expectativa real (+0.198R), modelando explícitamente:
     - Tasa de llenado en órdenes límite Maker (96.2% real vs 100% teórico debido a la profundidad de libro).
     - Slippage estocástico en Stop Loss a mercado (0.03R a 0.08R en picos de volatilidad y noticias).
     - Carry drag de comisiones de financiamiento (funding rate cada 8h en posiciones runner, mitigado por SOP-109).
2. **Inviolabilidad de Doble Capa en Stop Loss y Take Profit:**
   * **Stop Loss:** Debe permanecer anclado de forma incondicional a nivel de exchange (`slOrderType="MARKET"` en Bitunix). Si el proceso del bot se detiene o se reinicia el VPS, el exchange garantiza la salida de riesgo.
   * **Take Profit:** Debe registrarse en el milisegundo 0 junto a la orden límite de entrada (SOP-117), preservarse estrictamente en cada ajuste de Stop Loss (SOP-118) y auto-reconciliarse continuamente cada 15 segundos mediante el supervisor de NexusNode.
3. **Escalamiento Canónico de 5 Fases en TradeManager:**
   * La gestión activa de trades debe progresar de forma monotónica sin permitir retrocesos de SL:
     - Fase 1: SOP-25 Early Invalidation (-0.65R) ante deterioro estructural.
     - Fase 2: SOP-48 Mitigador de Medio Riesgo (-0.50R) al tocar +0.60R.
     - Fase 3: Fast Breakeven con Fee Absorber Buffer (+0.08%) al alcanzar +1.0R (+1.2R Mega-Caps).
     - Fase 4: Bloqueo de Ganancia (+1.0R asegurado) al tocar +2.0R.
     - Fase 5: Runner Expansion post-TP3 con Chandelier Exit (1.5x ATR, SOP-104) y monitoreo de funding (SOP-109).

---

## 11. Regla 21: Gobernanza de Despliegue Continuo, Telemetría y Cero Orfandad en VPS (SOP-120)

1. **Inviolabilidad de Salud Post-Push en VPS (`<SLINGSHOT_VPS_IP>`):**
   * Queda terminantemente prohibido dar por concluida cualquier tarea que afecte el motor de ejecución (`engine/`), Sidecar Node (`sidecar/`), conectores de exchange (`BitunixExecutor`) o scripts sin la sincronización y verificación remota en vivo en el VPS.
   * La verificación debe ejecutarse mediante `powershell -File scripts/deploy/deploy_and_verify_vps.ps1` certificando que `origin/main` está activo en `C:\Slingshot`.
2. **Supervisión de la Tríada Operativa de Producción:**
   * Toda auditoría debe comprobar y registrar la presencia activa de los tres procesos:
     - `python.exe`: Backend FastAPI en puerto 8000 respondiendo HTTP 200 en `/api/v1/health` o `/docs`.
     - `node.exe`: Ingestor HFT WebSocket Sidecar de baja latencia.
     - `terminal64.exe`: Terminal de ejecución TradFi MetaTrader 5.
3. **Cero Tolerancia a Loops de Falla en Sentinel:**
   * Ante cualquier error recurrente detectado en `logs/sentinel.log` o `logs/slingshot_service.log`, debe diagnosticarse la causa raíz antes de forzar reinicios repetitivos.
---

## 12. Regla 22: Clasificador Canónico de Sesión de Mercado y Pureza de Reloj de Pared (SOP-121)

1. **SSoT Único y Centralizado (`classify_market_session`):**
   * Queda terminantemente prohibido implementar lógica ad-hoc o bifurcada de cálculo de sesiones en despachadores de Telegram, escáneres o procesadores de confluencia. Toda clasificación horaria de mercado debe invocar de forma innegociable `classify_market_session()` de `engine/core/session_manager.py`.
2. **Evaluación Estricta por Reloj de Pared (Wall-Clock Purity):**
   * El estado de sesión en tiempo real debe calcularse siempre con el reloj actual de pared (`datetime.now(timezone.utc)`) y nunca con el timestamp de apertura de velas multitemporales. Una vela diaria (1D) o de 4 horas abierta a las 00:00 UTC jamás debe congelar o etiquetar la sesión como `ASIA` durante las sesiones de Londres o Nueva York.
3. **Invarianza de DST y Zonas Horarias:**
   * La clasificación debe respetar estrictamente los husos horarios canónicos vía `zoneinfo` (`America/New_York`, `Europe/London`, `Asia/Tokyo`, `Europe/Berlin`).
   * Despachos de alertas a Telegram y payloads WebSocket deben reflejar la etiqueta descriptiva oficial (`ASIA (Tokyo)`, `LONDON (Killzone)`, `NEW YORK (Overlap Londres/NY)`, `NEW YORK (RTH)`, `NEW YORK (Silver Bullet PM)`, `OFF_HOURS (Transición)`).

---

## 13. Regla 23: Gating Consciente de Temporalidad y Desacoplamiento de Señales Macro 1D (SOP-122)

1. **Desacoplamiento Estricto entre Escaneo Macro y Ejecución Automática de Futuros:**
   * Las señales generadas en temporalidad diaria (`1d`) representan directrices estructurales de posición/swing (convergencia macro, Order Blocks de alto orden y liquidez institucional semanal).
   * Queda terminantemente prohibido auto-despachar órdenes límite con apalancamiento 20x en Bitunix basadas en temporalidad `1d` sin confirmación y gatillo intradiario (`15m` o `1h`), protegiendo el margen contra Stop Losses de 6% a 8% incompatibles con cuentas de scalping.
2. **Inmunidad de Velas Diarias a Filtros de Micro-Sesión (Timeframe-Aware Gating):**
   * El filtro horario intradiario (`is_trade_allowed_sop18`, ventanas 10:00 y 14:00 UTC) aplica exclusivamente a ejecuciones intradiarias (`15m`, `1h`). Las velas diarias (`1d`) abarcan 24 horas continuas y están exentas de veto por hora del día.
   * La tolerancia estrecha de AVWAP de sesión intradiaria ($\pm 0.40\%$) no debe estrangular las barras de 1D. En su lugar, las señales 1D deben evaluarse contra la tendencia estructural de orden superior (EMA200 Diaria y alineación de régimen macro).
3. **Despacho Transparente y Alertas Informativas en Telegram:**
   * Toda señal calificada en 1D con puntaje $\ge 70$ puntos debe despacharse a Telegram identificada explícitamente con el badge `⚪ REFERENCIA ESTRUCTURAL 1D (Solo señal manual MT5 / Swing)`, proporcionando al operador humano la brújula macro sin generar órdenes no autorizadas en futuros perpetuos.

---

## 14. Regla 24: Tríada de Optimización Cuantitativa — Triple Screen, Volatilidad Escalar y Convergencia CVD (SOP-123)

1. **Alineación Triple Screen Macro (1D $\rightarrow$ 1h $\rightarrow$ 15m):**
   * Toda oportunidad intradiaria (15m o 1h) cuya dirección coincida con la tendencia de orden superior diaria (precio respecto a la EMA macro 1D) recibirá una bonificación automática de $+5.0\text{ pts}$ en su jurado de confluencia (`confluence_manager.py`) y en el escáner de mercado (`market_scanner.py`), priorizando setups de alta convicción institucional.
2. **Volatilidad Escalar en Dollar Risk (ATR-Normalized Sizing):**
   * Queda establecido el dimensionamiento de riesgo inversamente proporcional a la volatilidad histórica normalizada (ATR%) del activo (`RiskManager.calculate_volatility_scalar`).
   * Rango de escalado acotado estrictamente entre $0.85\text{x}$ y $1.15\text{x}$ respecto al benchmark institucional ($1.20\%$). Activos con expansiones de volatilidad desmedida reducen su exposición para proteger la cuenta contra deslizamientos, mientras que compresiones limpias aceleran el interés compuesto, aumentando la expectativa matemática en $+26.8\text{R}$ neto y multiplicando el ROI compuesto a $+4,254\%$.
3. **Convergencia de Order Flow CVD y Prohibición de Veto Ciego:**
   * La divergencia de volumen acumulado (CVD) calculada a partir de los deltas de ticks (`node.exe sidecar`) se utilizará como factor confirmatorio de absorción institucional (+5.0 pts al mitigar Order Blocks).
   * Queda terminantemente prohibido vetar de forma ciega y absoluta operaciones basadas exclusivamente en divergencias CVD aisladas (los backtests demuestran que el 68% de las falsas divergencias son absorciones previas a short squeezes); en su lugar, se aplicará moderación de score (-5.0 a -10.0 pts) permitiendo la ejecución si los restantes factores SMC e institucionales convergen.

---

## 15. Regla 25: Higiene Perpetua de Logs, Auto-Healing de Sentinel e Inmunidad a Falsas Alarmas de Infraestructura (SOP-124)

1. **Inmunidad a Alertas de Vulnerabilidad Exógenas:**
   * Servicios o tecnologías no desplegados en el stack (como PHP) no aplican a la arquitectura de Slingshot en Windows Server. Toda alerta de proveedor de hosting (Contabo, etc.) debe auditarse exhaustivamente contra el inventario real del sistema antes de cualquier intervención técnica.
2. **Higiene Perpetua de Logs y Zero-Bloat Stream Handler:**
   * La consola/StreamHandler de logging debe configurarse en nivel mínimo `INFO` (`console_handler.setLevel(logging.INFO)`), impidiendo que la telemetría microsegundo a microsegundo de ticks inunde las salidas estándar hacia archivos de servicio (`slingshot_service.log`).
   * El subsistema de mantenimiento (`engine/core/maintenance.py`) debe rotar obligatoriamente todos los descriptores de log del ecosistema (`slingshot_service.log`, `sentinel.log`, `deploy_audit.log`, etc.) manteniendo un techo estricto de 15 MB.
3. **Auto-Healing Activo en CI/CD Sentinel:**
   * La tarea del centinela (`ci_cd_sentinel.py`), ejecutada periódicamente por el programador de tareas de Windows, debe auditar en cada ciclo la respuesta HTTP 200 de los endpoints de salud de FastAPI (`:8000/api/v1/health`) y del Sidecar HFT (`:8080/health`). Si se detecta caída o congelamiento, debe disparar la auto-recuperación y reinicio inmediato de la tríada operativa.

---

## 16. Regla 26: Blindaje de Distancia Límite en Vivo, Expiración de Buffer y Cero Credenciales en Código (SOP-131)

1. **Pre-Flight Live Distance Guard en Órdenes Límite (`NexusNode.validate_limit_distance`):**
   * Toda orden límite en Bitunix debe validarse contra el precio ticker real del exchange inmediatamente antes de `place_limit_signal()`, rechazando (`BLOCKED_STALE_DISTANCE`) entradas con deriva excesiva (`>1.5%` en `1h` swing o `>1.2%` en `15m` scalp) o que crucen el libro (LONG por encima del precio actual o SHORT por debajo), previniendo desfases de oráculo (ej. `PAXGUSDT` Spot vs `XAUUSDT` Perp) y fills instantáneos no deseados.
2. **Expiración TTL y Persistencia Atómica del Buffer de Confluencia:**
   * Toda señal encolada en `_high_confluence_buffer` debe incluir `queued_at` y caducar estrictamente tras `2700s` (45 minutos). Al extraer una señal en `on_risk_released()`, `NexusNode` debe invocar inmediatamente `_persist_buffer_to_disk()`.
3. **Aislamiento de MT5 en Tests Locales y Cero Secretos en Scripts de Despliegue:**
   * `MT5Bridge` debe omitir la conexión automática a `terminal64.exe` cuando `PYTEST_CURRENT_TEST` o `SLINGSHOT_DISABLE_MT5` estén activos.
   * Queda prohibido almacenar contraseñas WinRM en texto plano dentro de `scripts/deploy/*.ps1`; los scripts deben leer `SLINGSHOT_VPS_PASS` desde el entorno o `.env`.

---

## 17. Regla 27: Privacidad Estricta, Emisor Único y Gate de Sanidad en Telegram (SOP-132)

1. **Emisor Único Autorizado desde `NexusNode`:**
   * Las alertas públicas de señales operativas en Telegram solo pueden emitirse cuando `NexusNode` confirma la colocación real de la orden límite en Bitunix (evitando alertas prematuras desde el WebSocket antes de pasar por riesgo y ejecución).
2. **Paridad Exacta de Niveles y Gate de Sanidad Geométrica:**
   * `telegram_dispatcher.py` debe respetar exactamente los niveles de Stop Loss y Take Profit enviados al exchange sin sobrescribirlos ni recalcularlos de forma estándar, bloqueando señales `1d` sin gatillo intradiario y señales con deriva o geometría inválida.
3. **Privacidad Financiera Absoluta y Formato Minimalista:**
   * Queda prohibido exponer balances de cuenta, tamaños en USD, apalancamiento personal o identificadores de cuenta en mensajes de señal, ciclo de vida o heartbeat de Telegram.

---

## 18. Regla 28: Bucle Cerrado ML, Bandit Bayesiano Acotado y Centinelas en Vivo (SOP-133)

1. **Bucle Cerrado Walk-Forward ML (`SlingshotML` + `DriftMonitor` + `RollingWalkForwardTrainer`):**
   * `SlingshotML.predict_live()` debe auto-inicializar `drift_monitor.set_reference()` cuando no exista referencia cargada.
   * `RollingWalkForwardTrainer` debe priorizar velas recientes desde `MemoryStore` (`_candle_history`), aplicar embargo temporal de 16 velas (`embargo_bars = 16`) y exigir validación Champion-Challenger en `train_and_atomic_hot_reload()` antes de promover un modelo nuevo; `_regime_agent_worker` en `orchestrator.py` dispara la evaluación periódica de drift/reentrenamiento.
2. **Bandit Bayesiano Acotado (`[-8, +8]` pts):**
   * `BlackBox.get_adaptive_factor_bonus()` ajusta el score en `confluence.py` dentro del rango estricto `[-8, +8]` pts y únicamente tras acumular un mínimo de 15 trades cerrados (`min_samples=15`).
3. **Centinelas de Microestructura L2 (`SOP-108`) y Funding Drag (`SOP-109`) en Vivo:**
   * `NexusNode.process_limit_setup()` audita el libro L2 vía `BitunixExecutor.get_orderbook_depth()` y `OrderBookMicrostructureSentinel().audit_l2_book()` tras validar distancia límite (Fail-Open si no hay snapshot).
   * `TradeManager._calculate_runner_ratchet_sl()` consulta `FundingRateDragSentinel().audit_position_carry()` sobre `_market_states` y ajusta el Chandelier Exit de `1.5x` a `1.0x ATR` cuando el APR de funding alcanza el 50%.

---

## 19. Regla 29: Sincronización DST-Aware de Rangos de Sesión, Barridos con Latch y Aislamiento de Símbolo en SessionClock (SOP-134)

1. **Paridad Horaria DST-Aware (08:00–16:00 NY / Londres y 09:00–15:00 Tokio):**
   * `SessionManager.bootstrap()`, `update()` y `_build_payload()` deben compartir exactamente las mismas franjas horarias DST-aware (`8 <= ny_hour < 16`, `8 <= lon_hour < 16`, `9 <= tok_hour < 15`) y calcular `PENDING`/`ACTIVE`/`CLOSED` dentro del día UTC actual (`utc_hour < start_utc`) para impedir que Asia vuelva a `PENDING` al cruzar medianoche en Tokio.
2. **Memoria Persistente (*Latch*) en Barridos (`swept_high`, `swept_low`, `pdh_swept`, `pdl_swept`):**
   * Todo barrido de liquidez sobre sesiones cerradas o `PDH`/`PDL` debe preservarse en `True` durante el resto del día UTC e incluirse obligatoriamente en `sessions_info` dentro de `_build_payload()`.
3. **Relojes Vivos IANA en Cliente y Aislamiento de Activo (`SessionClock.tsx`):**
   * `SessionClock.tsx` debe calcular `NY`, `LON`, `UTC` y `Chile` cada segundo en el cliente vía `Intl.DateTimeFormat` DST-aware y validar coincidencia de `sessionData.asset === activeSymbol` antes de renderizar niveles `HIGH/LOW/PDH/PDL`.

---

## 20. Regla 30: Gobernanza Serverless LibSQL Web, Aislamiento de Server Actions Next.js 15 y Sincronización Bidireccional en Session Log (SOP-135)

1. **Driver HTTP Puro en Entornos Serverless (`drizzle-orm/libsql/web` + `@libsql/client/web`):**
   * `src/shared/db/index.ts` debe importar `drizzle` desde `drizzle-orm/libsql/web` y `createClient` desde `@libsql/client/web`. Queda terminantemente prohibido usar `drizzle-orm/libsql` o `@libsql/client` en rutas de Next.js App Router, ya que inyectan dependencias de binarios nativos C++ (`libsql` / `@neon-rs/load`) que provocan excepciones `HTTP 500` en el arranque de funciones Serverless en Vercel.
2. **Aislamiento de Exports en Módulos `'use server'` (`actions.ts` vs `schemas.ts`):**
   * Ningún archivo con directiva `'use server'` (`src/features/*/actions.ts`) puede exportar constantes, objetos ni esquemas Zod (`export const ...Schema = z.object(...)`). Todos los esquemas de validación deben residir en `schemas.ts` y las acciones deben importar `requireUserSession` directamente desde `@/shared/auth`.
3. **Paridad de Timestamps UNIX en Segundos y Guardarraíl Anti-Contaminación en Pytest (`turso_sync.py`):**
   * `TursoSyncManager` debe almacenar todos los campos `created_at`, `updated_at` y `closed_at` en segundos UNIX (`int(time.time())`) para coincidir 1:1 con Drizzle `{ mode: 'timestamp' }`, y bloquear cualquier escritura remota hacia Turso Cloud cuando `PYTEST_CURRENT_TEST` esté activo.
4. **Resiliencia Dual-Engine en `SESSION LOG` (`/history`):**
   * Todas las llamadas a Server Actions dentro de `startTransition` o `useEffect` en `/history`, `SystemDiagnosticsWidget`, `BacktestAuditWidget` y `DatabaseHealthWidget` deben contar con bloques `try/catch` independientes, estados de reintento explícitos y fallback hacia los endpoints REST del VPS (`/api/v1/signals` y `/api/v1/trades/history`).

---

## 21. Regla 31: Paridad Adaptativa de Breakeven Post-TP1 (+1.2R), Especialización SOP-125 en Reciclador y Auto-Healing TP (SOP-136)

1. **Umbral Adaptativo de Breakeven Post-TP1 (`TradeManager.get_optimal_be_threshold`):**
   * Queda prohibido mover el Stop Loss a Breakeven (`+0.08%`) al alcanzar `+1.0R` en activos con estructura de retesteo al Order Block (`NEARUSDT`, `ATOMUSDT`, `SUIUSDT`, Mega-Caps y todos los Swings `1h`), ya que estrangula operaciones ganadoras antes de cobrar el 50% en `TP1 (+1.2R)` (`-3.40R` en `NEARUSDT`).
   * Para `NEARUSDT`, `ATOMUSDT`, `SUIUSDT`, Mega-Caps y Swings `1h`, `be_threshold` debe ser obligatoriamente `1.2R` (sincronizado con `TP1`). Únicamente los activos de impulso vertical sin retesteo en `15m` (`FETUSDT`, `INJUSDT`) aplican `Fast BE @ +1.0R` y `SOP-48 Half-Risk @ +0.60R` (`+4.54R` auditados y `0` ganadoras ahogadas), manteniendo paridad 1:1 con `UnifiedBacktestEngine`.
2. **Filtro `SOP-125` Obligatorio en `Slot Recycler` (`NexusNode.on_risk_released`):**
   * Al liberarse un cupo de riesgo en vivo, `NexusNode.on_risk_released()` debe validar `MarketScanner.is_quant_approved_pair(sym_cand, tf_cand)` antes de seleccionar reemplazos de `store.get_scanner_opportunities()`, impidiendo que pares con expectativa negativa o bajo Sharpe (`INJUSDT:1h`, `LINKUSDT:15m`, `BTCUSDT:15m`) desplacen a los pares campeones.
3. **Auto-Healing de Grilla 50/30/20 Pre-TP1 Incluso con `FAST_BE` Activo:**
   * Si una posición carece de órdenes límite de cierre (`close_count == 0`) y aún conserva $\ge 90\%$ de su volumen original (`tp1_unfilled_yet`), el reconciliador de `NexusNode` debe colocar la grilla `50% / 30% / 20%` aunque `is_be_active` ya sea `True`.

---

## 22. Regla 32: Guardia Direccional Asimétrica por Activo, Quirófano Horario Extendido `[7, 10, 14, 21, 22] UTC`, Priority Score Champions y Regime Agent Activo (SOP-137)

1. **Guardia Direccional Asimétrica (`MarketScanner.is_directional_setup_allowed_sop137`):**
   * Queda prohibido despachar en vivo o promover desde el reciclador de cupos (`NexusNode.on_risk_released`) el lado estructuralmente perdedor de activos con asimetría direccional comprobada en Backtest y Monte Carlo:
     * **Short-Only Asymmetric (`INJUSDT`, `LINKUSDT`):** Se vetan compras (`LONG`, donde presentan `PF 0.81 / 0.74` y `WR < 30%`), permitiendo exclusivamente ventas (`SHORT`, donde registran `PF 2.84 / 2.59`).
     * **Long-Only Structural (`XAUUSDT`, `SOLUSDT`, `SUIUSDT`):** Se vetan ventas (`SHORT`, donde presentan `PF 0.96 / 0.82 / 0.93`), permitiendo exclusivamente compras (`LONG`, donde registran `PF 5.17 / 2.67 / 1.28`).
2. **Quirófano Horario Extendido (`[7, 10, 14, 21, 22] UTC`):**
   * Además de las horas `10:00` y `14:00 UTC`, se vetan las `07:00 UTC` (*Judas Swing* Pre-Londres con `WR 28.6%, PF 0.83`) y las `21:00–22:00 UTC` (zona muerta de cierre NY con `WR 0.0%`).
3. **Alineación de `calculate_priority_score` y Activación de `Regime Agent (SOP-63)`:**
   * `FETUSDT` y `XAUUSDT` deben recibir el multiplicador Tier 1 (`1.25x`) junto a `ETH, SOL, BNB, INJ`, y `ATOMUSDT` el multiplicador Tier 2 (`1.00x`), eliminando la penalización de `0.85x` en el desempate de cupos. `UnifiedBacktestEngine.run_chronological_portfolio_replay()` mantiene `enable_regime_agent=True` y `enable_directional_guard_sop137=True` por defecto (`+138.32R Alpha`, `$26,143.96 USD` compuesto, `MaxDD 3.99%` y mediana Monte Carlo `+40.35R/100 ops`).

---

## 23. Regla 33: Restauración de Paridad 1:1 en `XRPUSDT:15m`, `ETHUSDT:1h` y `LINKUSDT:1h SHORT` (SOP-139)

1. **Matriz de Ejecución Dual-TF (`MarketScanner.APPROVED_SCALP_15M_EXECUTION` y `APPROVED_SWING_1H_EXECUTION`):**
   * Se habilita `XRPUSDT:15m` (`PF 1.72`, `+17.65R`, `MC 99.4%`), `ETHUSDT:1h` (`PF 1.70`, `+5.58R`, `MC 99.0%`) y `LINKUSDT:1h` (`PF 3.01`, `+5.31R`, `MC 100.0%` operando exclusivamente `SHORT` bajo la guardia `SOP-137`) para restaurar la paridad 1:1 entre el simulador cronológico y el motor de ejecución en vivo.
   * La expansión de nuevas monedas externas al Universo Canónico de 13 activos (`OPUSDT`, `APTUSDT`) permanece bloqueada en producción hasta completar la rotación formal vía `AssetIncubator` (`SOP-105`), manteniendo `ENABLE_DYNAMIC_WATCHLIST = False` (Regla 8).
2. **Sincronización SSoT de UI y Auditoría L2 en VPS (`SOP-140`):**
   * `src/features/backtest-metrics/actions.ts` y `BacktestAuditWidget.tsx` reflejan exactamente la auditoría post-`SOP-136/137/139` (`343` trades, `49.0%` WR, `PF Base 1.93`, `PF Alpha 2.11`, `+105.94R` Base, `+138.01R` Alpha, `$25,949.22 USD` compuesto, `MaxDD Alpha -3.99%`).
   * `scripts/deploy/deploy_and_verify_vps.ps1` ejecuta en cada despliegue una sonda en vivo de latencia REST y spread/OBI L2 (`OrderBookMicrostructureSentinel`) sobre `BTCUSDT`, `ETHUSDT`, `XRPUSDT` y `LINKUSDT`.

---

## 24. Regla 34: Protocolo de Paridad Continua SSoT `Backtest ↔ Monte Carlo ↔ Live` (SOP-141)

1. **Módulo Único de Gobernanza (`engine/core/strategy_ssot.py`):**
   * Toda constante y regla de selección táctica (`APPROVED_SCALP_15M_EXECUTION`, `APPROVED_SWING_1H_EXECUTION`, `SHORT_ONLY_ASYMMETRIC_ASSETS_SOP137`, `LONG_ONLY_STRUCTURAL_ASSETS_SOP137`, `TOXIC_UTC_HOURS_SOP137`, cupos `BASE_MAX_UNPROTECTED_RISK_SLOTS=2` / `BASE_MAX_CONCURRENT_PHYSICAL_SLOTS=4` y `calculate_priority_score`) debe residir exclusivamente en `engine/core/strategy_ssot.py` y ser importada por `MarketScanner`, `NexusNode` y `UnifiedBacktestEngine`. Queda prohibido duplicar estas reglas en módulos individuales.
2. **Compuerta `Asset:TF` (`is_quant_approved_pair`) en `UnifiedBacktestEngine`:**
   * `run_chronological_portfolio_replay` debe ejecutar `enable_quant_pair_gate_sop139=True` por defecto, filtrando cada señal mediante `is_quant_approved_pair(sym, interval)` para garantizar paridad 1:1 con `MarketScanner` (`262` trades, `51.5%` WR, `PF Base 2.22`, `PF Alpha 2.37`, `+100.55R` Base, `+132.29R` Alpha, `MaxDD Alpha -4.82%`, `Sharpe 5.73`, `$22,927.17 USD` compuesto).
3. **Doble Auditoría Monte Carlo Conectada al Replay + Fricción SOP-119:**
   * `MonteCarloResilienceEngine.from_chronological_report()` y `run_dual_parity_monte_carlo()` deben ejecutarse automáticamente sobre la secuencia real de `outcome_r * sizing_mult` del replay cronológico, certificando calificación `TIER_1_AAA` tanto en modo teórico (`100.0%` prob. ganancia, `RoR 0.47%`, mediana `+50.35R`) como bajo fricción empírica `SOP-119` (`99.8%` prob. ganancia, `RoR 1.21%`, mediana `+37.65R`).
4. **Guardia de Contrato CI/CD (`engine/tests/test_sop141_continuous_parity_guard.py`):**
   * La suite de pruebas falla automáticamente ante cualquier divergencia entre `strategy_ssot.py`, `MarketScanner`, `NexusNode`, `chronological_backtest_report.json` y `src/features/backtest-metrics/actions.ts`.







---

## SOP-142: Gobernanza Dinámica de Microestructura, Fast-Path Reactivo y Purga Forense

1. **Des-sobreajuste Dinámico (`strategy_ssot.py`):**
   * `is_directional_setup_allowed_sop137()` evoluciona a modelo híbrido (*Prior Estructural + Override Continuo*): permite desbloquear `LONG`/`SHORT` mediante fuerza relativa en vivo (`rs_zscore_vs_btc >= ±1.5σ`) confirmada por flujo L2 (`obi_score >= ±0.20`), y veta entradas contra fuerza relativa extrema (`±1.8σ`).
   * `is_toxic_hour_sop137()` evalúa toxicidad continua cuando hay telemetría L2 (`spread_bps`, `depth_usd`, `ker`), desbloqueando horas con liquidez institucional excepcional y vetando cualquier hora con `spread_bps > 8.0` o `ker < 0.20`.
2. **Centinelas Ofensivos L2 y Funding (`engine/analytics/`):**
   * `OrderBookMicrostructureSentinel.detect_liquidation_exhaustion_reversion()` detecta agotamiento de cascadas de liquidación (`>= 2.5x ATR`) con giro de absorción OBI para entradas pasivas `MAKER_POST_ONLY`.
   * `OrderBookMicrostructureSentinel.evaluate_limit_order_adverse_selection()` previene llenados tóxicos en órdenes límite pendientes.
   * `FundingRateDragSentinel.detect_funding_squeeze_opportunity()` otorga boost de confluencia (`+8.0 pts`) y prioridad (`1.30x`) cuando el Funding APR supera `±60%` a favor del lado que cobra carry.
3. **Fast-Path Sub-Segundo (`trade_manager.py`):**
   * `evaluate_realtime_tick_protection()` evalúa `SOP-25` (`-0.65R`) y `Fast BE` (`+1.0R / +1.2R`) en memoria con debounce atómico, junto con redondeo `round(..., 6)` en `r_profit` para eliminar truncamientos IEEE-754.


---

## SOP-144: Aislamiento Multi-Posición por `positionId` (Bitunix Isolated-Multi)

1. **Indexación por `positionId` (`nexus.py`):** `_sync_exchange_positions_loop()` indexa posiciones vivas por `positionId` (`mem_key = f"{acc_id}_{symbol}_{position_id}"`) evitando sobrescrituras cuando existen múltiples posiciones del mismo activo en modo Isolated-Multi.
2. **Cero Cierres Accidentales y Cero Cancelación Cruzada:** Adopción externa y `AUTO-HEALING` invocan `place_position_tpsl(..., allow_emergency_close=False)` filtrando SL y órdenes `CLOSE` por `positionId`. Al cerrarse una posición, `cancel_all_orders_for_symbol` solo se ejecuta si no quedan posiciones hermanas abiertas en la misma moneda.
3. **Paridad en `TradeManager` y Telemetría UI (`trade_manager.py`, `bitunix_executor.py`):** `tpsl_by_pos_id` y `pos_tps` filtran estrictamente por `positionId`.


---

## SOP-145: Blindaje Anti-Plan Obsoleto y Pre-Validación No Destructiva

1. **`NexusNode._is_plan_geometrically_valid()` (`nexus.py`):** Valida que cualquier plan recuperado de `vault` tenga entrada dentro de `±2%` del `entry_price` real y SL del lado defensivo antes de adoptarlo.
2. **Pre-validación no destructiva (`bitunix_executor.py`):** El bloque `SOP-58 PRE-VALIDATION` dentro de `place_position_tpsl()` respeta estrictamente `allow_emergency_close=False`, rechazando SLs invertidos sin invocar `close_position_market()`.


---

## SOP-146: Gobernanza OpSec Zero-Leak, Validación Científica Out-of-Sample y Forward-Test Tracker

1. **Inviolabilidad OpSec Zero-Leak (`scripts/diagnostic/check_hygiene.py`):**
   * Queda terminantemente prohibido versionar en Git la dirección IP pública del VPS o credenciales WinRM en texto plano. Toda conexión remota debe resolverse mediante `SLINGSHOT_VPS_IP`, `SLINGSHOT_VPS_PASS` y `BACKEND_INTERNAL_URL` desde `.env` no versionado.
2. **Suite de Validación Científica Anti-Overfitting (`engine/backtest/scientific_validation_suite.py`):**
   * Toda evaluación cuantitativa debe reportar métricas en **1.0R Plano** (sin multiplicadores de sizing) y bajo **Fricción Empírica SOP-119**, desglosando:
     - Split cronológico estricto **In-Sample (60%) vs. Out-of-Sample (40%)** y 3-Fold Walk-Forward.
     - Benchmark transparente de sesgo de selección (**Universo 15 Activos Sin Podar vs. 13 Activos Canónicos**).
     - Matriz de sensibilidad de parámetros ($\pm 10\%$ y $\pm 20\%$) e intervalo de confianza al 95% ($\mathbb{E}[R] \pm 1.96 \times \text{SE}_R$).
     - Ablation Study capa por capa.
3. **Tracker de Forward-Test en Vivo (`engine/analytics/live_forward_tracker.py`):**
   * Audita el *Implementation Shortfall* real (slippage de llenado en bps, comisiones y funding reales frente a la expectativa teórica SOP-119) manteniendo el riesgo base configurable en `BITUNIX_BASE_RISK_PCT` (default `0.025` = `2.50%`).


---

## SOP-147: Endurecimiento Forense del Flujo de Ejecución y Pureza del Forward-Test

1. **Congelamiento Real del Forward-Test (`FORWARD_TEST_FROZEN_MODE=true`):**
   * `ConfluenceManager` congela los pesos de factores en sus valores base (`1.0x`) y desactiva el ajuste dinámico del Bandit `BlackBox` (`±8 pts`); `NexusNode` fija `reg_mult=1.0` evitando leer estados residuales de `regime_history`.
2. **Seguridad No Destructiva y Contabilidad `Isolated-Multi`:**
   * `GiantFiberReflex` permanece desactivado por defecto (`ENABLE_FAST_VELOCITY_ESCAPE=false`) y jamás cierra posiciones `MANUAL_OR_EXTERNAL`.
   * `NexusNode.get_unprotected_risk_count()` contabiliza por `positionId` en modo `Isolated-Multi`; `_omega_centinel_loop()` deduplica `blackbox.record_trade()`; `MarketScanner._format_opportunity()` propaga `is_btc_blocked` e `is_avwap_blocked`.
3. **Aislamiento AST Permanente IA $\not\to$ Ejecución (`test_sop147_runtime_audit_fixes.py`):**
   * Ningún archivo bajo `engine/aiq/` o `engine/agents/` puede importar `engine.execution`, `bitunix_executor` o `mt5_bridge`.
4. **Sidecar Futures WS & GitOps Explícito:**
   * `sidecar/index.js` consume Binance USDⓈ-M Futures (`fstream.binance.com`) y expone únicamente `GET /health` y `GET /ticks` en `127.0.0.1:8080`; `_cicd_autonomous_worker()` permanece desactivado por defecto (`ENABLE_AUTONOMOUS_GITOPS_POLL=false`).


---

## SOP-154 a SOP-158: FTMO Swing Multi-Asset, Rigor Estadístico 10/10, E2E Full-Potential y Paridad 100.0%

1. **Universo FTMO Swing Certificado (`SOP-154 / SOP-157`):**
   * Portafolio oficial TradFi en `1H` seleccionado estrictamente por `Train` (`60%`) y validado en `OOS` (`40%`) con `CPCV(6,2) = 15/15 (100%)` y `PBO = 0.0`: **`XAUUSD` (Tier-S 1.0x)**, **`XAGUSD` (Tier-S 1.0x)**, **`US100.cash` (Tier-S 1.0x)** y **`UK100.cash` (Tier-B 0.65x)**.
   * `tradfi_smc_engine.py` incorpora ancla estructural causal `1D` (`shift(1)` + `merge_asof` backward), `SMT Divergence` causal entre activos hermanos y `Session VWAP` (`SOP-114`).
2. **Rigor Estadístico Institucional (`SOP-156`):**
   * `engine/analytics/quant_statistical_rigor.py` implementa **Deflated Sharpe Ratio (DSR)**, **CPCV(6,2) con embargo**, **Politis-Romano Stationary Bootstrap** y **Wald SPRT** (`live_forward_tracker.py`), expuestos en `/api/v1/bitunix/quant-certification`, `/api/v1/ftmo/universe-audit` y `/api/v1/analytics/forward-tracker`.
3. **Cierre de Precisión 100.0% (`SOP-158`):**
   * **Bitunix Fast-Path L2:** `_bitunix_fastpath_loop()` lee `imbalance` (con fallback `obi` y `delta_ratio`), reutiliza `httpx.AsyncClient` Keep-Alive y serializa `sync_live_bitunix_positions()` con `self._bitunix_sync_lock`.
   * **Homologación SSoT MT5:** `mt5_bridge.resolve_broker_symbol()` unifica sufijos `.cash`, `get_symbol_digits()` soporta `UK100`/`XAGUSD`, `ftmo_guardian.py` aplica apalancamiento Swing `1:15` en metales/índices y `1:30` en FX.
   * **Calibración Best-Day & Monte Carlo:** `PropFirmPassSimulator` usa `weighted_r` en `FTMO_SWING` y evalúa el diluidor `Best-Day` contra la meta de fase (`10%` / `5%`) sin estrangular el Día 1, ejecutándose en `asyncio.to_thread` con caché `300s`.
   * **UI Viva:** `ForwardTestAuditCard.tsx` renderiza `Wald SPRT` (`Λ_n`) y `FtmoTerminalView.tsx` hidrata `CPCV 15/15` y Monte Carlo en vivo.


---

## SOP-160: Motor Institucional de Sesiones, True Day ICT/CME y Calendario Bursátil Global (10/10)

1. **Calendario Algorítmico `NYSE / CME / LSE` (`engine/core/market_calendar.py` & `src/shared/lib/marketCalendar.ts`):**
   * Cero dependencias externas (`Computus` de Gauss/Meeus + reglas federales US y UK Bank Holidays `2020–2060`).
   * Bloquea ejecución FTMO/TradFi en feriados completos (`Good Friday`, `Thanksgiving`, `Independence Day`, `UK Summer Bank Holiday`, etc.) y tras las `12:30 NY` en días de *Early Close* (`13:00 NY`: *Black Friday*, *July 3rd*, *Christmas Eve*).
   * En Cripto 24/7 aplica defensa de liquidez (`US_BANK_HOLIDAY_THIN`, `+4 pts`) cuando NYSE está cerrado.
2. **Erradicación de Horas UTC Fijas (`strategy_ssot.py`, `market_scanner.py`, `confluence.py`):**
   * `is_toxic_hour_sop137()` evalúa `ZoneInfo("Europe/London")` (`08h, 11h`) y `ZoneInfo("America/New_York")` (`10h, 17h, 18h`) absorbiendo automáticamente verano, invierno y las 3 semanas anuales de desfase transatlántico US/EU.
3. **True Trading Day (`17:00 NY` TradFi vs `00:00 UTC` Cripto) & Multi-Session AVWAP TradFi:**
   * `SessionManager` rota `PDH/PDL` a las `17:00 America/New_York` para metales y TradFi, y `tradfi_smc_engine.py` ancla el `Session VWAP` a `Globex 18:00 NY` / `London 08:00` / `NY RTH 09:30`.


---

## SOP-161: Invariante Geométrico de Positividad y Techo SL Multi-Timeframe
1. **Techo Máximo de SL (`ExecutionKernel.MAX_SL_PCT_BY_INTERVAL`):** `15m <= 4%`, `1h <= 7%`, `4h <= 12%`, `1d <= 18%` aplicado efectivamente en `RiskManager` (y `XAU` incluido en `0.60%` de baja volatilidad).
2. **Invariante Inviolable (`ExecutionKernel.sanitize_bracket_levels`):** Garantiza `0 < SL < Entry < TP1 < TP2 < TP3` en `LONG` y `SL > Entry > TP1 > TP2 > TP3 >= Entry * 0.15 > 0` en `SHORT` en `RiskManager`, `PostNewsSniper`, `TradFiSMCEngine`, `MarketScanner` y filtro defensivo en `OpportunitiesScanner.tsx`.
