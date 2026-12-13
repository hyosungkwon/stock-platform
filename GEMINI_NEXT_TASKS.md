# GEMINI_NEXT_TASKS.md — stock-platform 다음 작업 지시서

> **읽는 사람**: PC에서 Antigravity(`agy`) / Gemini CLI로 이 저장소를 구현하는 작업자.
> **먼저 읽을 것**: `README.md` → `ROADMAP_NAS_WEB.md`(특히 §2.4 공개 등급, §7 Phase별 체크리스트) → 이 문서.
> **작성 기준**: 2026-12-14 00:35 KST · `main` = Phase 12~16 + **Phase 17-A·17-B 구현 완료** + 12-10~12-11 P0/P1/P2 QA 보강 · 라이브 <https://hyosungkwon.github.io/stock-platform/> · 테스트 **159 passed**(26개 테스트 파일) · `ES MODULE CHECK PASSED (21 modules, cycles 0)` · `npx impeccable detect` 전 뷰포트 exit 0. **다음 작업은 `17-C`(RSI-2 눌림목).**
> **작업 순서**: **Phase 1~16 PC 구현 완료**. **지금 할 작업은 §Phase 17**(몬테카를로 목표·손절 확률 · 핵심 종목 3관점 AI 토론 · **RSI-2 눌림목 신호·한국장 백테스트**)입니다. `pc-runner` 큐 `20261211-1951-a112` 한 건은 프롬프트에 **`17-A`·`17-B`만 열거**되어 있어 **`17-C`는 실행하지 않습니다** — `17-C`는 **새 큐 건**이 필요하고, 큐가 한도 대기 중입니다(`queue.json` `paused_until` · 2026-12-11 20:05 기준 `2026-12-17T16:11+09:00`). 12-09~12-11 장중 크론 실측 추적과 NAS n8n 워크플로 Import·Active는 사용자/운영 확인 항목입니다. 나머지 후보는 §16-남은 일·§17-남은 일 참고.
> **Phase 17은 건별로 10~20분 단위로 잘라 처리합니다.** `17-A` → `17-B`(큐 `a112`) → **`17-C-1` → `17-C-2`·`17-C-3`**(새 큐 건). 한 건이 20분을 넘기면 **그 건만 커밋·푸시하고 다음 건은 손대지 않은 채** 남깁니다(Phase 16-A/16-B와 같은 방식). **테스트 파일 이름 주의**: `test_phase17_snapshot_consistency.py`·`test_phase18_sim_ledger_totals.py`·`test_phase19_ui_contracts.py`는 **12-10~12-11 P0/P1/P2 QA 회귀 테스트**다(Phase 17~19 기능이 아니다). 이번 기능 테스트는 `tests/test_phase17_montecarlo.py`·`tests/test_phase17_ai_debate.py`·`tests/test_phase17_rsi2.py`로 만든다. 기존 3파일은 **건드리지 않는다**.

---

## 🧭 Phase 17 — 몬테카를로 목표·손절 도달 확률 · 핵심 종목 3관점 AI 토론 · RSI-2 눌림목 신호 (2026-12-11 신설 · **P1 · 지금 할 작업**)

> **왜 이 작업인가**: 2026-12-11 19:35 효성님이 틱톡에서 본 "주식 AI 스킬 3가지" 중 **유료 없이 적용 가능한 2개**를 고르셨다(3번 트레이딩뷰 MCP는 실시간 데이터가 유료라 제외). 지금 화면은 "무엇을 살까"(신호·매수선·백테스트·일지·리스크)에는 답하지만, **① 내 목표가·손절가에 20거래일 안에 먼저 닿을 확률이 몇 %인가**, **② 이 종목을 강세·약세·리스크 세 관점에서 보면 무엇이 걸리는가**에는 답하지 않는다. 둘 다 **0원**(①은 numpy 연산, ②는 기존 Gemini 무료 티어 3콜/일)으로 붙일 수 있고, GitHub Actions 스냅샷에 얹으면 서버·PC 추가 부담이 없다. **2026-12-12 추가(17-C)**: ③ **상승 추세 종목의 단기 과매도 눌림목을 잡는 규칙(래리 코너스 RSI-2)** 과 그 **한국장 실측 승률**에도 답하지 않는다 — 배지 + 백테스트 카드로 먼저 붙인다(점수 반영은 승률 확인 후).
>
> **시간 상한(반드시 지킬 것)**: `17-A`·`17-B`·`17-C-1`·`17-C-2` 각각 **10~20분** 안에 끝나야 한다(pc-runner 제한 30분). **17-A가 20분을 넘기면 17-A만 커밋·푸시하고 17-B는 손대지 않은 채 남긴다**(반쯤 쓴 파일·미완성 테스트를 커밋하지 않는다 — 남은 일은 §17-남은 일에 적는다). **테스트와 검증은 줄이지 않는다.**

### 17-0. 이미 있는 것과 겹치지 않게 하는 경계 (먼저 읽고 시작)

| 이미 있는 것 | 이번 Phase에서 **하지 않는 것** |
|---|---|
| `#mc-details` "🎲 간이 몬테카를로 시뮬레이션" (`docs/js/charts.js` `runMonteCarlo` — 브라우저에서 과거 수익률 **부트스트랩 200경로 × 30일**) | 이 브라우저 차트를 **서버 확률로 바꾸지 않는다**. 새 확률은 별도 JSON·별도 배지이고, 브라우저 차트는 "간이(브라우저 200경로)" 라벨만 붙여 **두 숫자가 섞이지 않게** 한다 |
| `stock_ai_briefs.json` 종목별 AI 코멘트(Phase 6.5, `summary`·`stance`·`key_points`·`risk_note`, 캐시키·룰 폴백) | 이 파일·스크립트를 **수정하지 않는다**. 3관점 토론은 **새 파일 `ai_debate.json`** 이며, 캐시·폴백 **패턴만** 참고한다(중복 호출 금지: 토론은 종목당 1콜, 하루 최대 3콜) |
| `docs/data/ai_brief.json` 일일 시장 브리핑(`scripts/build_ai_brief.py`) | 문구·프롬프트·파일을 건드리지 않는다 |
| `docs/data/risk.json` 리스크 예산·손절 이격(`core/risk.py`) | 확률·토론 계산을 `risk.py`에 넣지 않는다. 확률은 **`core/montecarlo.py` 별도 모듈** |
| `signal_performance.json`·`buyline_backtest.json`·`backtest_strategies.json` | 통계·백테스트를 다시 돌리지 않는다(읽지도 않는다) |
| `docs/data/signals.json` (**195.3KB**, 2026-12-11 19:51 실측 · 검증기 상한 **200KB**) | 확률을 `signals.json`에 **넣지 않는다**(상한 초과 위험) → 별도 `montecarlo.json` |
| `sim.json`·`sim_orders.json`(가상 장부) | **읽기 전용.** 주문·포지션·전략을 쓰지 않는다(자동 주문 생성 금지) |
| 텔레그램 알림(n8n `Stock Alert v5` 등) | 이번 Phase에서 **n8n을 건드리지 않는다**(확률 알림은 §17-남은 일 후보) |
| `backtest_strategies.json`의 **눌림목 매수**(`MA20>MA60`·20일선 눌림·`RSI14 35~60`)·`buyline_backtest.json`·`signals[].final_score` 가점 | `17-C`(RSI-2)에서 **섞거나 고치지 않는다** — 상세 경계는 §17-C 첫 표 참고 |

**역할 분담(그대로)**: 웹·파이썬·테스트·`docs/data` 생성 = **PC Gemini(pc-runner `agy`)** · `.github/workflows/*.yml` 수정은 **PC만**(Pickle은 403) · 문서·Actions 실행 확인·JSON 계약 점검 = Pickle.
**공통 금지**: `docs/data/*.json` 손편집(전부 스크립트 생성물) · `git push --force` · 실제 계좌·실보유 정보 · 토큰·키를 코드·커밋·문서에 남기기.

---

### 17-A. [P1] 몬테카를로 목표·손절 도달 확률 — `core/montecarlo.py` · `docs/data/montecarlo.json` (**✅ 완료 · 2026-12-14**)

**목표 한 줄**: 관심 16종목 + 모의투자 보유 종목(합쳐 **최대 25종목**)에 대해, **"지금 가격에서 20거래일 안에 목표가에 먼저 닿을 확률 / 손절가에 먼저 닿을 확률"** 을 10,000경로 GBM으로 계산해 **JSON 1개(≈10KB)** 로 싣고, 관심 카드·종목 상세에 **배지 1줄**로 보여 준다. **신규 네트워크 호출 0 · Actions 추가 시간 5초 이내 · 0원.**

#### 17-A-1. 엔진 `core/montecarlo.py` (신규 · 순수 함수 · `core/risk.py`와 같은 스타일)

```python
MC_HORIZON = 20            # 거래일
MC_PATHS = 10_000          # 경로 수
MC_LOOKBACK = 60           # 일간 로그수익률 표본(종가 61개 필요)
MC_SEED = 20261211
MC_DISCLAIMER = "과거 변동성 기반 시뮬레이션 · 미래 예측·투자 조언 아님"

def simulate_target_stop(
    closes: list[float], *, price: float, target: float | None, stop: float | None,
    horizon: int = MC_HORIZON, n_paths: int = MC_PATHS, lookback: int = MC_LOOKBACK,
    seed: int = MC_SEED,
) -> dict: ...

def build_montecarlo_report(
    entries: list[dict], *, now: str | None = None, seed: int = MC_SEED,
) -> dict: ...
# entries: [{"ticker","code","name","market","currency","price","target","stop","basis","is_holding"}]
```

**계산 정의(이 정의를 그대로 구현한다 — 화면 숫자의 의미가 흔들리면 안 된다)**
1. **표본**: `closes[-61:]`(최근 60거래일 로그수익률). 유효 종가 61개·수익률 60개 미만이면 **`null` + `reason:"표본 부족"`**(추정 금지).
2. **모수**: `mu = mean(log_returns)`, `sigma = std(log_returns, ddof=1)`.
   - `mu`는 하루 **±0.002(±0.2%)로 clip**한다(하루 급등락 1건이 20일 드리프트를 지배하는 것을 막는다). `mu_clipped: true|false`로 표시.
   - `sigma == 0`이거나 `sigma < 0.0005`면 **`null` + `reason:"변동성 0"`**.
3. **경로**: GBM `S_t = S_{t-1} · exp((mu − sigma²/2)·Δt + sigma·√Δt·z)`, `Δt = 1일`, `z ~ N(0,1)`, **`n_paths=10,000` × `horizon=20`일**. `np.random.default_rng(seed_for_ticker)`를 쓰고, `seed_for_ticker = int(sha256(f"{seed}|{ticker}").hexdigest()[:8], 16)` → **같은 입력이면 항상 같은 결과**(테스트 가능).
4. **first-touch(먼저 닿는 쪽)**: 각 경로를 **일 단위로** 순회하며 `low ≤ stop`이면 **손절**, `high ≥ target`이면 **목표**. 같은 날 둘 다 닿으면 **손절로 센다(보수적)**.
   - `target_hit_prob` = 목표 먼저 닿은 경로 비율(%) · `stop_hit_prob` = 손절 먼저 닿은 경로 비율(%) · `neither_prob` = 나머지(%) → **세 값의 합 = 100.0(±0.1)**.
   - **"목표가 도달 확률"이 아니라 "손절보다 목표에 먼저 닿을 확률"** 이다. UI 문구도 `목표 먼저`, `손절 먼저`로 쓴다.
5. **분포 요약**(20거래일 뒤 종가 기준): `median_20d_pct`(중앙값 수익률), `p10_20d_pct`, `p90_20d_pct`, `var_95_20d_pct` = **수익률 5분위수(%) — 음수로 표기**(`-15.6` = 5% 확률로 15.6% 이상 손실).
6. **방향 검사**: `target ≤ price` 또는 `stop ≥ price`면 확률은 **`null` + `reason:"목표·손절 방향 오류"`**(말이 안 되는 확률을 만들지 않는다). `target`/`stop`이 `None`이면 `null` + `reason:"목표·손절 미설정"`.
7. **반올림**: 확률 소수 1자리, `%` 값 소수 2자리, `mu/sigma`는 %로 소수 2자리. `NaN/Inf`는 `None`(기존 `sanitize_json` 사용).
8. **성능**: 25종목 × 20스텝 numpy 벡터 연산 → **1초 이내**. 종목별 `try/except`로 하나가 실패해도 나머지는 채운다.

#### 17-A-2. 출력 스키마 `docs/data/montecarlo.json` (**< 40KB**)

```json
{"schema":1,
 "generated_at":"2026-12-11T20:10:00+09:00",
 "horizon_days":20,"n_paths":10000,"lookback_days":60,"seed":20261211,
 "source":"charts/<코드>.json 일간 종가","disclaimer":"과거 변동성 기반 시뮬레이션 · 미래 예측·투자 조언 아님",
 "items":{
   "000660.KS":{"ticker":"000660.KS","code":"000660","name":"SK하이닉스","market":"KR","currency":"KRW",
     "price":1165000,"target":1431000,"stop":1007494,"target_pct":22.83,"stop_pct":-13.52,
     "basis":"entry_plan","is_holding":false,
     "mu_daily_pct":0.08,"sigma_daily_pct":4.92,"sample_days":60,"mu_clipped":false,
     "target_hit_prob":14.2,"stop_hit_prob":33.7,"neither_prob":52.1,
     "median_20d_pct":-0.4,"p10_20d_pct":-18.9,"p90_20d_pct":18.3,"var_95_20d_pct":-15.6,
     "reason":null}
 },
 "summary":{"count":21,"avg_target_prob":18.4,"avg_stop_prob":28.1},
 "nulls":["035900.KQ"]}
```
- `basis`: `"entry_plan"` | `"watchlist_tp"` | `"sim_strategy"` | `null`.
- `summary`는 `null`이 아닌 항목만 평균(없으면 `null`). `nulls`는 `reason`이 있는 ticker 목록.

#### 17-A-3. 검증기 확장 — `scripts/validate_snapshot.py` `_validate_montecarlo(doc, errors)`

- `schema == 1` · `horizon_days == 20` · `n_paths == 10000` · `lookback_days == 60` · `disclaimer` 비어있지 않은 문자열
- `items`는 dict · **항목 수 ≤ 25** · 키와 `ticker` 일치
- 각 항목: 확률 3종은 `null` 또는 **0~100** · 셋 다 숫자면 `target+stop+neither ≈ 100(±0.5)` · `price/target/stop`은 `null` 또는 양수 · `target_pct > 0`, `stop_pct < 0`
- `var_95_20d_pct ≤ 0` · `median/p10/p90`은 `null` 또는 숫자 · `p10 ≤ median ≤ p90`
- `basis`는 허용 4값 · `reason`은 `null` 또는 문자열
- 파일 크기 **40KB 초과 시 오류**(`risk.json` 방식 그대로)
- **`meta.json` `files[]`에 `"montecarlo.json"` 이 없으면** `[meta.json] files[]에 montecarlo.json 누락` 오류

#### 17-A-4. 배선 — `core/snapshot.py` · `scripts/build_snapshot.py` (워크플로 수정 **불필요**)

1. **대상 목록**: `watchlist_enriched`(16종목) ∪ `sim_payload["positions"]` → **ticker 기준 중복 제거**. 25개를 넘으면 관심 종목 → 보유 종목(비중 큰 순) 순으로 자른다.
2. **시계열**: 같은 실행의 `charts_map[ticker]["c"]`(in-memory). 없으면 `out_path/"charts"/f"{code}.json"`의 `"c"`. **둘 다 없으면 `null`**(새 네트워크 호출 금지).
3. **목표·손절(basis 우선순위)**:
   1. `detail/<코드>.json`(같은 실행 `detail_files` 또는 디스크)의 `entry_plan.target`·`entry_plan.stop` → `basis:"entry_plan"`
   2. 없으면 `watchlist.json`의 `tp_pct`·`sl_pct`로 현재가 기준 환산 → `basis:"watchlist_tp"`
   3. 없으면 `sim.strategy.sell`의 `EXIT_TAKE`·`EXIT_STOP` 값으로 환산 → `basis:"sim_strategy"`
   4. 셋 다 없으면 `null`
4. **생성 위치**: `risk.json` 생성 **직후** `montecarlo.json`(읽기 전용, 신규 네트워크 0). `payloads["montecarlo.json"]` 추가 + `files_list`에 `"montecarlo.json"` 추가.
5. `scripts/build_snapshot.py`는 수정 최소(로그 1줄: `몬테카를로 %d종목` 정도). 파일은 기존 루프가 자동으로 기록한다.

#### 17-A-5. 웹 UI — `docs/js/montecarlo.js`(신규 모듈) · `index.html` · `app.js` · `style.css`

1. **데이터 로딩**: `app.js` `loadAllData()`에서 `const hasMonte = !metaFiles || metaFiles.has("montecarlo.json");` → `Promise.all`에 `hasMonte ? fetchOptionalJson("data/montecarlo.json", forceBust) : Promise.resolve(null)` 추가, `state.montecarlo = mcDoc;` · `state.js`에 `montecarlo: null` 추가.
2. **관심 탭 카드**(`docs/js/market.js` `renderWatchTab`): `wl-row-3`(매수선 줄) **아래** 한 줄
   ```html
   <div class="wl-mc-line">🎯 목표 먼저 <b>14%</b> · 손절 먼저 <b>34%</b></div>
   ```
   - `state.montecarlo?.items?.[w.ticker]`가 있고 확률이 숫자일 때만 렌더, 없으면 **줄 자체를 만들지 않는다**(빈 줄·"데이터 없음" 금지).
   - `title` 툴팁: `목표 +22.8% / 손절 −13.5% · 10,000경로 20거래일 · 과거 변동성 기반(투자 조언 아님)`.
   - 글자 12px, 목표=`.text-up`, 손절=`.text-down`, 한 줄 고정(`white-space:nowrap`·넘치면 말줄임). **390px 카드 높이 증가 ≤ 20px**(측정값을 커밋 메시지에 남긴다).
3. **관심 탭 하단 면책 1줄**(`index.html` 관심 그리드 아래 `<p id="wl-mc-note" class="hint mc-note hidden"></p>`, 12px): `목표·손절 확률은 과거 변동성 기반 시뮬레이션입니다 · 미래 예측·투자 조언 아님` — 데이터가 있을 때만 보이고, **관심 목록 접기/펼치기에 영향 없음**.
4. **종목 상세**(`docs/js/montecarlo.js` `renderDetailMonteCarlo(sig)`, `renderStockDetail`에서 호출):
   - `#mc-details` `<summary>` 안 `.hint` 옆에 배지 `서버 10,000회`(데이터 있을 때만).
   - `#mc-stats` **위**에 `#mc-server-probs` 2칸 지표: `목표 +22.8% 먼저 14.2%` · `손절 −13.5% 먼저 33.7%`, 그 아래 12px `20일 중앙값 −0.4% · 5% VaR −15.6% · 기준 12-11 20:10 · 과거 변동성 기반(투자 조언 아님)`.
   - 기존 `#mc-run-btn` 컨트롤 힌트를 `브라우저 간이 200경로(서버 확률과 계산이 다릅니다)`로 수정.
   - `montecarlo.json` 없음 → 배지·블록 **모두 숨김**, 콘솔 에러 0.
5. **모듈 점검**: `python scripts/check_es_modules.py` → `21 modules, cycles 0` (모듈 수 갱신). `docs/js/montecarlo.js`는 `state`·`utils`·`nav`만 import(순환 0).

#### 17-A-6. 테스트 — `tests/test_phase17_montecarlo.py`

합성 종가 배열로 **네트워크 없이** 검증한다(케이스 10건):
1. 확률 3종이 0~100이고 합이 100(±0.1)
2. **재현성**: 같은 입력 2회 → 완전히 같은 dict(시드 고정)
3. 표본 부족(종가 20개) → 확률 `null`·`reason:"표본 부족"`
4. `target ≤ price` → `null`·`reason:"목표·손절 방향 오류"`
5. 가격 고정(σ=0) → `null`·`reason:"변동성 0"`
6. **단조성**: 목표가 가까울수록 `target_hit_prob`가 크다(+5% vs +20%)
7. 변동성 큰 종목이 `stop_hit_prob`도 크다(같은 목표·손절 기준)
8. `build_montecarlo_report`가 25종목 초과 입력을 25개로 자르고 `summary` 평균을 `null` 제외로 계산
9. 검증기: 정상 문서 PASS / 확률 `120`·`target+stop≠100`·`meta.files` 누락 → FAIL
10. **UI 계약**(HTML 문자열 검사): `index.html`에 `#mc-server-probs`·`#wl-mc-note` 존재, 면책 문구 2종 포함, `docs/js/montecarlo.js`에 `"data/montecarlo.json"` 문자열 존재

---

### 17-B. [P1] 핵심 종목 3관점 AI 토론 — `scripts/build_ai_debate.py` · `docs/data/ai_debate.json` (**✅ 완료 · 2026-12-14**)

**목표 한 줄**: 200종목 전체가 아니라 **관심 16 + 보유 중 최대 3종목**만 골라, 종목당 **LLM 1회**로 `강세론자(Bull)`·`약세론자(Bear)`·`리스크 관리자(Risk)` 세 관점과 `종합 스탠스`를 만들어 **하루 최대 3콜**(Gemini 무료 한도 내)로 유지한다. 실패·한도 초과 시 **규칙 기반 폴백**으로 항상 채워진다.

#### 17-B-1. 대상 선정 규칙 (정확히 이 순서, 최대 3종목)

후보 = `watchlist.json` 16종목 ∪ `sim.json` `positions` (ticker 중복 제거, 각 후보의 `final_score`·`composite`는 `signals.json`에서 읽는다).
1. **A**: `final_score` **최대** 종목 (매수 우위 대표 — 최대값이 5 미만이어도 그 종목)
2. **B**: `final_score` **최소** 종목 (매도·약세 대표)
3. **C**: 보유 종목 중 `weight_pct` **최대** 종목 (내 돈이 가장 많이 걸린 종목)
4. A·B·C가 겹치면 **중복 제거 후**, 남는 자리를 아직 안 뽑힌 후보 중 `|final_score|` → `composite` 내림차순으로 채운다(총 **최대 3**).
5. 보유가 없으면 C 자리는 A/B 다음 순위로 채운다.
6. 각 항목에 `selected_reason`: `"매수 우위 대표"` | `"약세 대표"` | `"보유 비중 최대"` | `"차순위 신호"`.

#### 17-B-2. 호출·캐시·폴백 (`scripts/build_stock_ai_briefs.py` 패턴을 그대로 따른다)

- **프롬프트**: 공개 지표만 넣는다 — 종목명·코드·현재가·`final_score`·`composite`·팩터 점수 6종·RSI·flags·`risk_reward.rr`·`entry_plan.target/stop`·(있으면) `montecarlo.json`의 `target_hit_prob`/`stop_hit_prob`.
  **2026-12-13 틱톡 전문가 검증법 2종 반영**:
  ① **블라인드 실적 점수 (`blind_score`)**: 브랜드/종목명 편향을 없애기 위해 순수 팩터·지표만 보았을 때의 객관적 매력도 점수(0.0~10.0, 1자리 소수점).
  ② **매도자 입장 및 손절선 검증 질문 필수화**: `bear`는 "지금 파는 사람들의 매도 논리(왜 파는가?)"를 반드시 포함하고, `risk`는 "설정된 손절선(`entry_plan.stop`)의 기술적·구조적 타당성 및 이탈 시나리오"를 반드시 짚는다.
  요구 형식(JSON 1객체, 그 외 텍스트 금지):
  ```json
  {"bull":"강세 관점 1~2문장(160자 이내)","bear":"약세 관점 및 매도자 논리 1~2문장","risk":"리스크 및 손절선 타당성 검증 1~2문장","blind_score":7.5,"stance":"buy|watch|reduce"}
  ```
  금지 문구: 매수·매도 권유("매수하세요"·"지금 사세요"·목표 수익률 약속), 가격 예측 단정. **"공개 지표 기반 점검이며 투자 조언이 아니다"** 를 프롬프트에 1줄 포함.
- **`blind_score`**: 0.0~10.0 실수(폴백/규칙 모드에서는 `round((final_score + 10) / 2, 1)`로 계산).
- **`stance`**: `final_score ≥ 5 → buy`, `≤ -5 → reduce`, 그 외 `watch`(LLM이 준 값이 enum 밖이면 이 규칙으로 덮는다).
- **캐시 키**: `sha256(code|kst_date|final_score|price_bucket|target_hit_prob_bucket)`. 같은 날·같은 조건이면 **기존 항목 재사용(호출 0)**.
- **호출 상한**: `--max-calls 3`(기본 3). 한도 초과·`llm.available()` false·빈 응답·JSON 파싱 실패 → **규칙 기반 폴백**(`source:"rule"`).
  폴백 문장: `bull` = 팩터 점수 상위 2개의 `notes` 요약, `bear` = 최하위 팩터 `notes` + RSI/flags 중 부정 신호, `risk` = 고변동성·손절 이격·flags(`falling_knife`·`high_volatility`) 기반 1문장. **빈 문자열 금지.**
- **종료 코드**: 어떤 오류에서도 **exit 0**(스냅샷 파이프라인을 실패시키지 않는다 — `build_stock_ai_briefs.py`와 동일).
- **쓰기**: `docs/data/ai_debate.json` 원자적 교체(`.tmp` → `replace`), `compare` 안 함.

#### 17-B-3. 출력 스키마 `docs/data/ai_debate.json` (**< 40KB**)

```json
{"schema":1,"generated_at":"2026-12-11T20:20:00+09:00","kst_date":"2026-12-11",
 "provider":"gemini","model":"gemini-3.6-flash","calls_used":3,"max_calls":3,
 "selection":{"candidates":21,"rule":"score_max+score_min+holding_weight"},
 "disclaimer":"AI 3관점 의견 · 공개 지표만 사용 · 투자 조언 아님",
 "items":[
  {"ticker":"000660.KS","code":"000660","name":"SK하이닉스","price":1165000,
   "final_score":0,"composite":48.3,"blind_score":7.2,"selected_reason":"보유 비중 최대",
   "bull":"…","bear":"…(매도자 논리 포함)","risk":"…(손절선 검증 포함)","stance":"watch","stance_label":"관망",
   "source":"llm","cache_key":"…","generated_at":"2026-12-11T20:20:00+09:00"}
 ]}
```
- `stance_label`: `buy→"매수 우위"`, `watch→"관망"`, `reduce→"매도 우위"`.
- `provider`·`model`: LLM을 한 번도 못 쓰면 `"rule"`.

#### 17-B-4. 검증기 확장 — `_validate_ai_debate(doc, errors)`

- `schema==1` · `kst_date` `YYYY-MM-DD` · `disclaimer` 비어있지 않음 · `items` **≤ 3개**
- 각 항목: `bull`·`bear`·`risk` **비어있지 않은 문자열 ≤ 400자** · `blind_score` 0.0~10.0 숫자 · `stance ∈ {buy,watch,reduce}` · `source ∈ {llm,rule}` · `ticker`·`name` 존재
- 같은 `ticker` 중복 금지 · 파일 **40KB 초과 오류**
- **`meta.json` `files[]`에 `"ai_debate.json"` 이 없으면** 오류

#### 17-B-5. 워크플로 배선 (PC만 · **둘 중 하나만**)

- **정답**: `.github/workflows/snapshot.yml`의 `Build per-stock AI briefs` **다음**에 step 1개 추가
  ```yaml
      - name: Build 3-perspective AI debate (max 3 calls/day)
        env:
          LLM_PROVIDER: gemini
          GEMINI_API_KEY: ${{ secrets.GEMINI_API_KEY }}
          GEMINI_MODEL: ${{ vars.GEMINI_MODEL || 'gemini-3.6-flash' }}
        run: python scripts/build_ai_debate.py --dir docs/data --max-calls 3
  ```
  (기존 `Commit if changed`가 `docs/data`를 통째로 add하므로 커밋 단계는 손대지 않는다.)
- **대체안(워크플로 푸시가 거부될 때만)**: `scripts/build_stock_ai_briefs.py` `main()` 끝에서 `build_ai_debate(...)`를 **직접 호출**한다(스크립트 import). 이 경우 워크플로 step을 **추가하지 않는다**(이중 실행 금지).
- 실제로 어느 쪽을 택했는지 **커밋 메시지와 보고에 명시**한다.

#### 17-B-6. 웹 UI — `docs/js/ai.js`에 `renderAiDebateSection()` 추가(새 모듈 만들지 않는다)

1. **요약(시장) 탭**: `#ai-brief-section` **아래**, `#action-feed-section` **위**에
   `<section id="ai-debate-section" class="section hidden" aria-labelledby="ai-debate-title">` 추가.
   - 제목: `🗣 핵심 종목 3관점 토론` + 배지 `최대 3종목 · 하루 1회` + 우측 `기준 12-11 20:20`.
   - 항목 카드(최대 3): 1행 `종목명 · 현재가 · 블라인드 점수 배지(예: 7.2점) · 종합 스탠스 배지(buy=빨강/up, reduce=파랑/down, watch=회색)`, 2행 3열 그리드 `🐂 강세론자` / `🐻 약세론자 (매도 논리)` / `🛡 리스크 관리자 (손절선 타당성)` — **390px 1열 → 480px 3열**, 각 문장 2~3줄, 12px.
   - 각주 1줄(12px `.hint`): `AI 3관점 의견 · 공개 지표만 사용 · 투자 조언 아님 · 기준 12-11 20:20`.
   - 카드 클릭 → `openTicker(ticker)`.
   - `ai_debate.json` 없음 → 섹션 **숨김**, 콘솔 0.
2. **종목 상세**: 선정된 종목이면 `#detail-ai-card` **아래**에 접이식 `<details class="card" id="detail-debate-card">` 1개(3관점 + 스탠스 + 각주). 선정되지 않은 종목은 **카드 자체를 만들지 않는다**.
3. `app.js` `loadAllData()`: `hasDebate` 게이팅 + `state.aiDebate` + `renderAiDebateSection()` 호출(`renderBriefTab()` 다음), `state.js`에 `aiDebate: null`.

#### 17-B-7. 테스트 — `tests/test_phase17_ai_debate.py` (`llm.generate` monkeypatch, 네트워크 0)

1. **선정 규칙**: 점수 최고·최저·보유 최대가 서로 다를 때 3건, `selected_reason` 정확
2. A와 C가 같은 종목이면 중복 제거 후 차순위로 채워 **정확히 3건**
3. 보유가 없으면 A·B + 차순위 신호
4. LLM 미가용 → `source:"rule"`, `bull/bear/risk` 비어있지 않고 `stance` 규칙 일치, exit 0
5. LLM 응답이 깨진 JSON → 폴백 + `source:"rule"`
6. **캐시**: 같은 날 2회 실행 시 `llm.generate` 호출 0회(monkeypatch 카운터)
7. `--max-calls 1` 이면 호출 1회, 나머지는 `rule`
8. 검증기: 정상 PASS / `stance:"hold"`·빈 `bull`·4건 → FAIL

---

### 17-C. [P1] 래리 코너스 `200·2·10·5` (RSI-2) 눌림목 신호 · 한국장 백테스트 — `core/rsi2.py` · `docs/data/rsi2_signals.json` · `docs/data/rsi2_backtest.json`

> **왜 이 작업인가**: 2026-12-12 12:20 효성님이 틱톡에서 본 **래리 코너스 `200·2·10·5`** — ① 주가가 **200일선 위**(장기 상승 추세) ② **RSI(2) ≤ 10**(단기 과매도)일 때 매수 ③ **5일선 돌파** 시 청산 — 을 Stock Platform에 붙이는 쪽을 고르셨다(「패스」 대신 「RSI(2) 신호 반영」 → 「그렇게해줘」). 12-11 주간 결산의 약점이 **변동성 장에서 눌림 확인 없이 추격 매수**(1승 4패)였고, 이 규칙은 "상승 추세 종목의 단기 과매도"만 잡는 필터라 정확히 그 구멍을 메운다. 다만 미국장 승률(≈75%)을 그대로 믿지 않고 **한국장 실측 승률을 먼저 찍어 본 뒤** 점수 반영 여부를 정한다 — 그래서 이번 범위는 **신호 배지 + 백테스트 카드**까지이고 **메인 추천 점수는 바꾸지 않는다**. **추가 유료 API·AI 호출 0원**(파이썬 계산 + yfinance 무료 일봉).
>
> **시간 상한(반드시 지킬 것)**: `17-C-1`(신호 엔진·JSON·검증·테스트)과 `17-C-2`(한국장 백테스트)·`17-C-3`(웹 UI)으로 나누되, **`17-C-1` 10~20분 · `17-C-2`+`17-C-3` 15~20분**으로 끊는다(pc-runner 제한 30분). 백테스트 수집이 8분을 넘으면 `--max-tickers 40`으로 줄여 **파일·카드 완성**을 우선하고, 남은 종목 확장은 §17-남은 일에 적는다. **테스트와 검증은 줄이지 않는다.**

#### 17-C-0. 겹치지 않게 하는 경계 (먼저 읽고 시작)

| 이미 있는 것 | RSI-2에서 **하지 않는 것** |
|---|---|
| `backtest_strategies.json`의 **눌림목 매수**(`MA20>MA60`·20일선 눌림·`RSI14 35~60`)·`recommend_levels()`·`scripts/backtest_strategies.py` | 그 전략·파일·함수를 **섞거나 고치지 않는다**. RSI-2는 **별도 엔진·별도 스크립트·별도 파일·별도 카드** |
| `buyline_backtest.json`(매수선 워크포워드) · `signal_performance.json`(신호 사후 채점) | 읽지도 쓰지도 않는다 |
| `signals[]`의 `final_score`·`composite`·`score_model.json` 가중치 | **RSI-2로 점수를 바꾸지 않는다**(가점은 백테스트 승률을 본 뒤 사용자 결정 — §17-남은 일) |
| 관심 카드의 `wl-score`·`RSI {rsi}`(RSI 14) 표시 | RSI(14)를 RSI(2)로 **덮지 않는다** — 새 줄·새 배지로만 붙인다 |
| `charts/<코드>.json` = `d`·`c` **252봉**(2026-12-12 실측 `005930` 252/252) | **백테스트에 쓰지 않는다**(MA200 워밍업 200봉을 빼면 52봉만 남아 승률을 말할 수 없다). **신호 계산에만** 쓴다 |
| `docs/data/signals.json`(195KB · 상한 200KB) | 신호 필드를 **넣지 않는다** → 별도 `rsi2_signals.json` |
| `sim.json`·`sim_orders.json`(가상 장부) | **읽기 전용.** 주문·포지션·전략을 쓰지 않는다(자동 주문 금지) |

#### 17-C-1. 신호 엔진 `core/rsi2.py` · `docs/data/rsi2_signals.json` (신규 네트워크 0 · 스냅샷 +1초 이내)

**규칙(그대로 구현 — 화면 숫자의 의미가 흔들리면 안 된다)**
```python
RSI2_PERIOD = 2
RSI2_ENTRY_MAX = 10.0     # RSI(2) ≤ 10 = 단기 과매도
RSI2_TREND_MA = 200       # 200일선 위 = 장기 상승 추세
RSI2_EXIT_MA = 5          # 5일선 위로 마감하면 청산(신호 설명·백테스트 공통)
RSI2_MAX_HOLD = 10        # 보조: 최대 보유 10거래일
RSI2_STOP_PCT = -7.0      # 보조: 진입가 −7% 손절
RSI2_NEAR_MAX = 20.0      # 배지 보조: 10 < RSI2 ≤ 20 = "눌림 임박"(신호 아님)
```

1. **입력**: `closes`(일간 종가, 오래된 → 최신). **유효 종가 201개 미만이면 계산하지 않고** `state:"insufficient"`, `rsi2`·`ma200`·`ma5`는 `None`(추정 금지).
2. **RSI(2)**: `utils.indicators.calculate_rsi(pd.Series(closes), period=2)`를 **그대로 import**해 마지막 값을 쓴다(와일더 스무딩 — 새로 구현하지 않는다. 앱의 다른 RSI와 정의가 갈라지면 안 된다).
3. **MA200/MA5**: 단순이동평균(최근 200·5개 종가). 국내 가격은 **원 단위 정수 반올림**, 이격은 % 소수 2자리.
4. **`state` 판정 순서**:
   - `insufficient` → 표본 부족(201봉 미만)
   - `below_ma200` → `close ≤ ma200` (추세 아님 — RSI(2)가 낮아도 **신호 아님**)
   - `signal` → `close > ma200` **and** `rsi2 ≤ 10.0`
   - `near` → `close > ma200` **and** `10.0 < rsi2 ≤ 20.0` (배지 보조 · `summary.signal_count`에 **넣지 않는다**)
   - `in_trend` → 그 외(추세는 위, 과매도 아님)
5. **`state:"signal"`의 뜻은 "오늘 종가 기준 규칙 성립"** 이고 **매수 권유가 아니다**. 다음 거래일 시가에 진입했을 때의 과거 통계가 `rsi2_backtest.json`이다.
6. **시계열 출처**: 같은 실행의 `charts_map[ticker]["c"]`, 없으면 `out_path/"charts"/f"{code}.json"`의 `"c"`. **둘 다 없으면 `insufficient`(새 네트워크 호출 금지)**.
7. **대상**: `signals.json` `signals[]` 중 `market == "KR"`(101종목 — `watchlist.json` 16종목은 전부 국내라 자동 포함). **미국 종목은 계산하지 않는다**(규칙·수수료·호가가 전부 국내 기준).
8. **성능**: 101종목 × 종가 252개 → **0.5초 이내**. 종목별 `try/except`로 하나가 실패해도 나머지는 채운다.

**함수(순수 함수 · `core/risk.py` 스타일)**
```python
def evaluate_signal(closes: list[float], *, trend_ma: int = RSI2_TREND_MA,
                    rsi_period: int = RSI2_PERIOD, rsi_max: float = RSI2_ENTRY_MAX,
                    exit_ma: int = RSI2_EXIT_MA) -> dict: ...

def build_rsi2_signals(entries: list[dict], *, series: dict[str, list[float]],
                       now: str | None = None, max_items: int = 60) -> dict: ...
# entries: [{"ticker","code","name","market","currency","price","in_watchlist","is_holding"}]
```

**출력 스키마 `docs/data/rsi2_signals.json` (< 20KB)**
```json
{"schema":1,"generated_at":"2026-12-12T07:40:00+09:00","as_of":"2026-12-11",
 "params":{"trend_ma":200,"rsi_period":2,"rsi_entry_max":10.0,"exit_ma":5,"max_hold_days":10,"stop_pct":-7.0},
 "universe":{"market":"KR","scanned":101,"with_history":99,"insufficient":2},
 "source":"charts/<코드>.json 일간 종가(최대 252봉)",
 "disclaimer":"과거 가격 규칙 신호 · 미래 수익 보장·투자 조언 아님",
 "summary":{"signal_count":3,"near_count":7,"below_ma200_count":48,"in_trend_count":41},
 "items":{
   "005930.KS":{"ticker":"005930.KS","code":"005930","name":"삼성전자","market":"KR","currency":"KRW",
     "price":188800,"date":"2026-12-11","state":"signal","rsi2":6.4,"ma200":201500,"ma5":193200,
     "gap_ma200_pct":-6.30,"gap_ma5_pct":-2.28,"in_watchlist":true,"is_holding":false}},
 "signals":["005930.KS","000660.KS"],
 "nulls":["035900.KQ"],"truncated":false}
```
- `items`에 넣는 종목: **① `state=="signal"` 전부 ② `in_watchlist` 전부 ③ `is_holding` 전부** → 중복 제거 후 **최대 60개**(넘으면 signal → watchlist → holding 순으로 자르고 `truncated:true`).
- `signals` = `state=="signal"` ticker 목록(스크리너 필터·배지용) · `nulls` = `state=="insufficient"` ticker.
- `summary`는 **101종목 전체 기준**으로 센다(`len(items)`와 다를 수 있다). `NaN/Inf`는 `sanitize_json`으로 `None`.

**검증기 확장 — `scripts/validate_snapshot.py` `_validate_rsi2_signals(doc, errors)`**
- `schema == 1` · `params.trend_ma==200` · `rsi_period==2` · `rsi_entry_max==10.0` · `exit_ma==5` · `disclaimer` 비어있지 않은 문자열
- `items`는 dict(**≤ 60**) · 키와 `ticker` 일치 · `state ∈ {signal, near, in_trend, below_ma200, insufficient}`
- `rsi2`는 `null` 또는 **0~100** · `ma200`·`ma5`·`price`는 `null` 또는 양수
- `signals`의 모든 ticker가 `items`에 있고 `state == "signal"` · `summary.signal_count == len(signals)`
- 파일 **20KB 초과 시 오류** · **`meta.json` `files[]`에 `"rsi2_signals.json"` 없으면** `[meta.json] files[]에 rsi2_signals.json 누락` 오류

**배선 — `core/snapshot.py`(워크플로 수정 불필요)**
- `risk.json` → `montecarlo.json` 생성 **직후** `rsi2_signals.json` 생성. 입력은 같은 실행의 `charts_map`·`signals`·`watchlist_enriched`·`sim positions`뿐(**신규 네트워크 0**).
- `payloads["rsi2_signals.json"]` + `files_list.append("rsi2_signals.json")`(현재 `files_list`는 1449행 부근). `scripts/build_snapshot.py`는 로그 1줄(`RSI-2 신호 %d종목`)만.
- `core/rsi2.py`는 `signals.json`·`sim.json`·`watchlist.json`을 **읽기만** 한다(쓰기 0).

**테스트 — `tests/test_phase17_rsi2.py` (합성 종가 · 네트워크 0 · 신호 8건)**
1. RSI(2)가 `utils.indicators.calculate_rsi(period=2)` 마지막 값과 **일치**(연속 상승 → 100, 연속 하락 → 0)
2. `close > ma200 & rsi2 ≤ 10` → `signal` / `close < ma200 & rsi2 3` → `below_ma200` / `rsi2 11` → `near`
3. 종가 200개 → `insufficient`·`rsi2 is None`·`signals` 비어 있음
4. `build_rsi2_signals`가 관심·보유·신호를 합쳐 **60개로 자르고** `truncated:true`, `summary`는 전체 기준
5. 검증기: 정상 PASS / `rsi2:150`·`signals`에 `near` ticker·`meta.files` 누락 → FAIL
6. **시계열 없음** → `insufficient`(0으로 채우지 않는다)
7. 미국 ticker는 `items`·`summary` 어디에도 없다
8. **UI 계약**(HTML 문자열 검사): `index.html`에 `#rsi2-backtest-section`·`#rsi2-note` 존재, `docs/js/rsi2.js`에 `"data/rsi2_signals.json"` 문자열 존재

#### 17-C-2. 한국장 백테스트 `scripts/backtest_rsi2.py` · `docs/data/rsi2_backtest.json`

**목표 한 줄**: RSI-2 규칙을 **한국장 101종목 × 최근 10년**에 실제로 돌려 **표본 수·승률·평균 수익률·MDD·손익비**를 숫자로 낸다. 카드가 "승률 75%"라는 남의 숫자가 아니라 **우리 데이터의 숫자**를 보여 주게 한다.

**데이터·비용**
- 대상: `signals.json` `market=="KR"` 종목(101). `--max-tickers` 기본 **0(전체)**, 시간이 모자라면 `40`.
- **`charts/<code>.json`(252봉)로는 돌리지 않는다.** `core.market.fetch_ohlcv(t, period="10y", cache_dir="cache", ttl_sec=86400)`로 10년 일봉(OHLCV · `auto_adjust=True`)을 받는다 — **yfinance 무료, 유료 API 0원**. 캐시는 기존 `cache/ohlcv_{ticker}_10y` 규약 그대로.
- 비용: `sim_config.json` `fee_policy` 그대로(`buy_bps 1.5`·`sell_bps 1.5`·`tax_bps_kr 20` = 합 **23bps = 0.23%p**)를 **거래마다 차감한 순수익**으로 계산한다.
- 실패 종목은 `warnings[]`에 남기고 계속 진행, **전체 실패일 때만 exit 1**(직전 파일 보존 — `backtest_strategies.py` 규칙).

**실행 규칙(그대로 구현)**
- 신호 판정은 **`core.rsi2.evaluate_signal`을 import**해서 쓴다(규칙 복제 금지).
- **진입**: 신호일(종가 확정) **다음 거래일 시가**. 다음날 시가가 신호일 종가보다 **+5% 넘게 갭 상승**하면 건너뛴다(`skipped_gap_up`) — 갭 추격 방지.
- **1회 1포지션·재진입 금지**: 보유 중 발생한 신호는 무시한다(같은 눌림을 두 번 세지 않는다).
- **청산 우선순위(같은 날 겹치면 위쪽이 이긴다)**:
  1. **손절**: 장중 `low ≤ 진입가 × (1 − 7/100)` → 체결가 `min(open, 손절가)`(갭다운이면 시가)
  2. **5일선 청산**: 당일 `close > MA5` → **그날 종가** 체결
  3. **보유 상한**: 진입 후 **10거래일째 종가** 청산
- **수익률**: `ret_pct = (청산가/진입가 − 1) × 100 − 0.23`
- **집계**: `trades`·`win_rate_pct`(ret>0 비율)·`avg_ret_pct`·`median_ret_pct`·`avg_win_pct`·`avg_loss_pct`·`payoff`(평균이익/평균손실)·`profit_factor`·`expectancy_pct`·`mdd_pct`(**복리 자산곡선 + 보유 중 평가손익 포함** — `backtest_strategies.py`와 같은 정의)·`best_pct`·`worst_pct`·`avg_hold_days`
- **청산 사유 분포**: `exit_reasons{ma5_pct, stop_pct, max_hold_pct}` (합 100±0.5)
- **연도별**: `by_year{"2025":{trades, win_rate_pct, avg_ret_pct}}` — 특정 한 해에 몰린 성과를 숨기지 않는다
- **진입 방식 민감도**: 같은 규칙을 `--entry close`(신호일 종가 진입)로도 돌려 `variants.close_entry{trades, win_rate_pct, avg_ret_pct}`에 함께 싣는다. 카드 본문은 **시가 진입(기본)** 만 쓰고 민감도는 접이식 1줄.
- **표본 신뢰도**: `trades < 30` → `confidence:"낮음"`, `< 100` → `"보통"`, 이상 `"높음"`. 낮으면 카드에 `표본 부족(N건)` 배지를 붙이고 **승률을 크게 쓰지 않는다**.
- **필수 caveat(지우지 말 것)**: `caveats[]`에 ① **생존편향**(현재 유니버스 = 오늘도 상장된 101종목, 상장폐지·합병 종목 미포함) ② 배당·세금 변동 미반영(자동조정 종가 + 고정 23bps) ③ 유동성·호가 슬리피지 미반영.

**출력 스키마 `docs/data/rsi2_backtest.json` (< 40KB) — 아래 값은 `형식 예시`다. 실제 값은 실행 결과로 채우고, 예시 숫자를 그대로 커밋하지 않는다**
```json
{"schema":1,"generated_at":"2026-12-12T13:10:00+09:00",
 "window":{"from":"2015-12-14","to":"2026-12-11","years":10,"bars_min":500},
 "params":{"trend_ma":200,"rsi_period":2,"rsi_entry_max":10.0,"exit_ma":5,"max_hold_days":10,"stop_pct":-7.0,
           "entry":"open_next","gap_skip_pct":5.0},
 "fees":{"buy_bps":1.5,"sell_bps":1.5,"tax_bps_kr":20.0},
 "universe":{"market":"KR","tickers":101,"tested":96,"skipped":5},
 "result":{"trades":1284,"win_rate_pct":57.8,"avg_ret_pct":0.36,"median_ret_pct":0.31,
   "avg_win_pct":2.41,"avg_loss_pct":-2.42,"payoff":1.00,"profit_factor":1.37,"expectancy_pct":0.36,
   "mdd_pct":-18.4,"best_pct":14.2,"worst_pct":-9.3,"avg_hold_days":3.4,"confidence":"높음",
   "exit_reasons":{"ma5_pct":61.0,"stop_pct":18.2,"max_hold_pct":20.8}},
 "by_year":{"2025":{"trades":142,"win_rate_pct":55.6,"avg_ret_pct":0.21}},
 "variants":{"close_entry":{"trades":1270,"win_rate_pct":59.1,"avg_ret_pct":0.44}},
 "by_ticker":{"005930":{"name":"삼성전자","trades":34,"win_rate_pct":58.8,"avg_ret_pct":0.41}},
 "skipped_gap_up":42,
 "caveats":["생존편향: 오늘도 상장된 101종목만 …","배당·세금 변동 미반영(고정 23bps)","유동성·호가 슬리피지 미반영"],
 "warnings":[],"truncated":false,
 "disclaimer":"과거 데이터 백테스트 · 미래 수익 보장 아님 · 투자 조언 아님"}
```
- `by_ticker`는 `trades` 상위 **40종목**만(크기 예산). 넘으면 `truncated:true`.
- 비율 소수 1자리, 수익률 소수 2자리. `NaN/Inf`는 `None`.

**검증기 확장 — `_validate_rsi2_backtest(doc, errors)`**
- `schema==1` · `window.years` 양수 · `params.entry ∈ {open_next, close}` · `result.trades ≥ 0`
- `win_rate_pct` 0~100 · `exit_reasons` 세 값의 합 **100(±0.5)** · `by_year` 키는 `YYYY`
- `caveats` **3개 이상**(생존편향 문구 포함) · `confidence ∈ {낮음,보통,높음}` · `by_ticker` ≤ 40 · `disclaimer` 비어있지 않음
- 파일 **40KB 초과 오류** · **`meta.json` `files[]`에 `"rsi2_backtest.json"` 없으면 오류**

**실행·갱신 절차 (스냅샷에 넣지 않는다)**
- `python scripts/backtest_rsi2.py --out docs/data/rsi2_backtest.json --years 10 --cache-dir cache`를 **PC에서 1회 실행**하고 결과 파일을 커밋한다. 10년 × 101종목 수집은 Actions 스냅샷 시간 예산(3m37s + 5초) 밖이라 **`.github/workflows/snapshot.yml`에 넣지 않는다**.
- 갱신은 **주 1회 수동**(또는 월 1회)이면 충분하다 — 규칙이 고정이라 값이 급히 변하지 않는다. 화면에는 항상 `window.to`·`generated_at`을 함께 표시해 **언제 계산한 숫자인지** 숨기지 않는다.
- `--if-stale 7`(선택 구현): `rsi2_backtest.json`의 `generated_at`이 7일 이내면 아무것도 하지 않고 exit 0.
- `data/rsi2_backtest.json`이 **없어도** 신호 배지·기존 화면은 정상이어야 한다(백테스트 카드만 숨김).

**테스트(추가 4건 — 위 8건과 합쳐 `tests/test_phase17_rsi2.py`)**
9. 합성 OHLCV 1거래 손검산: 신호 → 다음날 시가 진입 → `close > MA5`인 날 종가 청산 → `ret_pct`가 손계산과 일치(비용 0.23%p 차감)
10. 같은 날 `low`가 손절가 터치 **and** `close > MA5` → **손절로 기록**(보수적)
11. 갭 상승 +5% 초과 → `skipped_gap_up`·거래 미생성
12. 보유 중 재신호 → 거래 1건 · 최대 보유 10일 청산 · `exit_reasons` 합 100±0.5

#### 17-C-3. 웹 UI — `docs/js/rsi2.js`(신규 모듈) · `index.html` · `app.js` · `state.js` · `market.js` · `stocks.js` · `style.css`

1. **데이터 로딩**: `app.js` `loadAllData()`에서 `hasRsi2 = !metaFiles || metaFiles.has("rsi2_signals.json")` / `hasRsi2Bt = …has("rsi2_backtest.json")` 게이팅, `Promise.all`에 `fetchOptionalJson("data/rsi2_signals.json", forceBust)`·`fetchOptionalJson("data/rsi2_backtest.json", forceBust)` 추가, `state.rsi2Signals`·`state.rsi2Backtest`에 담는다(`state.js`에 둘 다 `null`). 파일이 없으면 **요청조차 하지 않는다**(콘솔 0).
2. **관심 탭 카드**(`market.js` `renderWatchTab`, `wl-row-3` 아래 · 17-A의 `wl-mc-line`이 있으면 그 아래):
   ```html
   <div class="wl-rsi2-line">📉 RSI-2 <b>6.4</b> · 200일선 +12.3% <span class="rsi2-badge">눌림목</span></div>
   ```
   - **`state==="signal"`일 때만** 배지 `눌림목`. `near`는 `RSI-2 14.2 (근접)` 회색 1줄(배지 없음). `in_trend`·`below_ma200`은 **줄을 만들지 않는다**(정상 상태를 카드마다 쓰지 않는다).
   - `title`: `RSI(2) 6.4 · 200일선 +12.3% · 5일선 +2.1% · 10년 백테스트 승률 57.8%(1,284건)`(백테스트 없으면 앞부분만).
   - 12px·한 줄 고정(`white-space:nowrap`·넘치면 말줄임), **390px 카드 높이 증가 ≤ 18px**(측정값을 커밋 메시지에 남긴다).
   - 관심 그리드 아래 면책 1줄 `<p id="rsi2-note" class="hint rsi2-note hidden">`(12px): `RSI-2는 과거 가격 규칙 신호입니다 · 미래 수익 보장 아님 · 투자 조언 아님` — 데이터가 있을 때만 보이고 **관심 목록 접기/펼치기에 영향 없음**.
3. **종목 탭(스크리너)**: 필터 칩 `📉 RSI-2` 1개(`data-filter="rsi2"` → `signals` 목록만), 목록 행 신호 종목에 `RSI-2` 배지, 정렬 옵션 `RSI-2 낮은순`(`items`의 `rsi2` 오름차순) **1개만** 추가. 기존 칩·정렬·개수를 **바꾸지 않는다**.
4. **종목 상세**: `#detail-rsi2-card`(접이식 · `items`에 있는 종목만 생성):
   `RSI(2) 6.4 · 200일선 +12.3% · 5일선 +2.1%` + `상태: 눌림목 신호(오늘 종가 기준)` + `이 종목 과거 34건 · 승률 58.8% · 평균 +0.41%`(`by_ticker` 없으면 생략) + 각주 `과거 규칙 신호 · 5일선 청산 가정 · 투자 조언 아님`.
5. **대시보드 카드** `#rsi2-backtest-section` — `#buyline-backtest-section` **아래**:
   - 제목 `📉 RSI-2 눌림목 (200·2·10·5) — 한국장 10년 백테스트` + 우측 `기준 2026-12-11` + 신뢰도 배지.
   - 규칙 1줄: `200일선 위 + RSI(2) ≤ 10 매수 → 5일선 돌파 청산 · 최대 10일 · 손절 −7% · 비용 0.23%p`
   - 지표 4칸(390px 2×2): `승률 57.8% (1,284건)` / `평균 +0.36% / 거래` / `MDD −18.4%` / `평균 보유 3.4일`
   - 접이식 `[연도별·청산사유·민감도]`: 연도별 표, 청산 사유 3칸, 종가 진입 변형 1줄.
   - 각주 2줄(12px): caveat 3종 + `과거 데이터 백테스트 · 미래 수익 보장 아님 · 투자 조언 아님 · 기준 2026-12-11`.
6. **모듈 점검**: `python scripts/check_es_modules.py` → **`22 modules, cycles 0`**(17-C-1·2 완료 시 21 → 22). `docs/js/rsi2.js`는 `state`·`utils`만 import(순환 0). 파일이 없으면 모든 블록 숨김·콘솔 0.
7. 390px·360px **가로 넘침 0** · 표 대신 카드/문장 · `npx impeccable detect` exit 0.

### 17-D. 완료 조건(DoD) · 커밋 분할 · 검증

**DoD**
- [ ] `python scripts/build_snapshot.py --out docs/data --no-cache --no-orders` → `montecarlo.json`(≈10KB < 40KB)·`ai_debate.json`(≤3항목) 생성, 스냅샷 소요 시간 **+5초 이내**(기존 `3m37s` 대비). 로컬 검증은 **`--no-orders`**(`sim_orders.json` 쓰기 0)
- [ ] `python scripts/validate_snapshot.py --dir docs/data` → **`VALIDATION PASSED`**
- [ ] `python -m pytest -q` → **기존 136 passed + 신규**, `5 skipped` 유지
- [ ] `python scripts/build_snapshot.py --out docs/data --no-cache --no-orders` → `rsi2_signals.json`(≈8KB < 20KB) 생성, 스냅샷 소요 시간 **+1초 이내**(17-C-1)
- [ ] `python scripts/backtest_rsi2.py --out docs/data/rsi2_backtest.json --years 10 --cache-dir cache` → 한국장 유효 종목 **90+**·거래 표본 **300+**·< 40KB, 실행 **10분 이내**(17-C-2)
- [ ] **손검산 1건**: `rsi2_signals.json`의 `state=="signal"` 종목 하나를 골라 252봉 종가로 RSI(2)·MA200·MA5를 다시 계산해 일치 · 같은 종목·같은 날 `rsi2_backtest.json` 신호 규칙과 state 동일
- [ ] `python scripts/check_es_modules.py` → `21 modules`(17-A·17-B 완료 시) → **`22 modules, cycles 0`**(17-C 포함)
- [ ] `node --check docs/app.js` · `npx impeccable detect` 6대상(=`docs/`·390x844 4탭·1440x900) **exit 0**
- [ ] 390x844·360x800: 관심 카드 가로 넘침 **0**·카드 높이 증가 **≤ 20px**(17-A) + RSI-2 줄 **≤ 18px**, 상세 `#mc-server-probs` 2칸 유지, 토론 카드 1열, RSI-2 줄이 없는 카드의 높이 **불변**, 콘솔 **0**
- [ ] `montecarlo.json`·`ai_debate.json`·`rsi2_signals.json`·`rsi2_backtest.json` 삭제 후 → 네 UI 모두 숨김, 콘솔 **0**
- [ ] `signals.json` **기존 키 diff 0**(추가도 하지 않았다 — 확률은 별도 파일), `sim.json`·`sim_orders.json`·`watchlist.json` **쓰기 0**
- [ ] Actions `workflow_dispatch` 1회 `success` 후 라이브 `curl -s https://hyosungkwon.github.io/stock-platform/data/montecarlo.json | head -c 300` 응답

**커밋 분할(각각 푸시)**
| # | 커밋 메시지 | 파일 |
|---|---|---|
| 1 | `feat(mc): 목표·손절 도달 확률 엔진 core/montecarlo.py + 검증기 + 테스트` | `core/montecarlo.py`·`scripts/validate_snapshot.py`·`tests/test_phase17_montecarlo.py` |
| 2 | `feat(mc): 스냅샷 배선 montecarlo.json + meta files` | `core/snapshot.py`·`scripts/build_snapshot.py` |
| 3 | `feat(web): 관심·상세 목표·손절 확률 배지 (montecarlo.js)` | `docs/index.html`·`docs/js/montecarlo.js`·`docs/js/market.js`·`docs/js/stocks.js`·`docs/js/state.js`·`docs/app.js`·`docs/style.css` |
| 4 | `feat(ai): 3관점 토론 생성기 build_ai_debate.py + 검증기 + 테스트` | `scripts/build_ai_debate.py`·`scripts/validate_snapshot.py`·`tests/test_phase17_ai_debate.py`·(`.github/workflows/snapshot.yml` — PC만) |
| 5 | `feat(web): 시장·상세 3관점 토론 카드` | `docs/index.html`·`docs/js/ai.js`·`docs/js/state.js`·`docs/app.js`·`docs/style.css` |
| 6 | `feat(rsi2): RSI-2 눌림목 신호 엔진 core/rsi2.py + rsi2_signals.json + 검증기 + 테스트` | `core/rsi2.py`·`core/snapshot.py`·`scripts/build_snapshot.py`·`scripts/validate_snapshot.py`·`tests/test_phase17_rsi2.py` |
| 7 | `feat(rsi2): 한국장 10년 백테스트 scripts/backtest_rsi2.py + rsi2_backtest.json` | `scripts/backtest_rsi2.py`·`scripts/validate_snapshot.py`·`docs/data/rsi2_backtest.json`·`tests/test_phase17_rsi2.py` |
| 8 | `feat(web): 관심·스크리너 RSI-2 배지 + 백테스트 카드 (rsi2.js)` | `docs/index.html`·`docs/js/rsi2.js`·`docs/js/market.js`·`docs/js/stocks.js`·`docs/js/state.js`·`docs/app.js`·`docs/style.css` |
| 9 | `docs: Phase 17 반영(README·ROADMAP·지시서 상태 갱신)` | `README.md`·`ROADMAP_NAS_WEB.md`·`GEMINI_NEXT_TASKS.md` |

**검증 치트시트**
```bash
git pull --rebase
python -m pytest -q                                            # 136 passed + 신규
python scripts/build_snapshot.py --out docs/data --no-cache --no-orders
ls -l docs/data/montecarlo.json docs/data/ai_debate.json        # < 40KB
python scripts/backtest_rsi2.py --out docs/data/rsi2_backtest.json --years 10 --cache-dir cache   # 17-C-2 (주 1회, 스냅샷 밖)
ls -l docs/data/rsi2_signals.json docs/data/rsi2_backtest.json  # < 20KB / < 40KB
python -c "import json;d=json.load(open('docs/data/rsi2_signals.json'));print(d['summary'], d['signals'][:5])"
python scripts/validate_snapshot.py --dir docs/data             # VALIDATION PASSED
python scripts/check_es_modules.py                              # 21 → 22 modules, cycles 0
node --check docs/app.js
python -m http.server -d docs 8000 &                            # 390px / 1440px 눈 확인
npx impeccable detect docs/
npx impeccable detect --viewport 390x844 http://localhost:8000
npx impeccable detect --viewport 1440x900 http://localhost:8000
python scripts/bump_sw_cache.py                                  # SW_VERSION 올리기(배포 시)
```

**하지 말 것**
- `signals.json`에 확률 필드를 넣지 않는다(195KB → 200KB 상한). `docs/data/*.json` 손편집 금지.
- 브라우저 `runMonteCarlo`(간이 200경로)를 서버 확률로 **덮어쓰지 않는다** — 두 계산을 섞으면 같은 화면에 다른 숫자가 뜬다.
- `stock_ai_briefs.json`·`ai_brief.json`·`risk.json`·`sim_journal.json`의 기존 키·문구를 바꾸지 않는다.
- 확률을 **미래 예측·매수 신호로 단정하는 문구**(예: "상승 확률 80%이니 매수") 금지. 모든 화면에 면책 1줄 유지.
- LLM 호출을 하루 3회 넘기지 않는다(무료 한도·비용 0 유지). 200종목 전체 토론 금지.
- `sim.json`·`sim_orders.json` 쓰기, 자동 주문 생성, n8n 워크플로 수정 금지.
- **RSI-2를 메인 추천 점수(`final_score`)·`score_model.json`에 넣지 않는다**(백테스트 승률 확인 후 사용자 결정). `signals.json`에 RSI-2 필드 금지.
- `backtest_strategies.py`·`backtest_buyline.json`·`buyline_backtest.json`을 RSI-2로 고치거나 재실행하지 않는다(별도 파일·별도 스크립트).
- **`charts/<code>.json`(252봉)으로 10년 백테스트를 흉내 내지 않는다** — 표본이 52봉뿐이라 승률이 우연이 된다. 백테스트는 `backtest_rsi2.py`의 10년 OHLCV로만.
- 백테스트 숫자를 **손으로 채우거나 예시값을 그대로 커밋하지 않는다**(`result`·`by_year`·`by_ticker` 전부 실행 산출).
- RSI-2 신호를 **매수 권유 문구로 쓰지 않는다**(“지금 사세요”·“승률 75%”). 배지·상태·통계까지만, 면책 1줄 유지.

### 17-남은 일 (이번 Phase에서 하지 않은 것)

- 텔레그램(`Stock_K`) 아침 브리핑에 확률 1줄 추가(n8n 수정 — 사용자 승인 후).
- 확률 **사후 검증**: 20거래일 뒤 실제 목표/손절 도달 여부를 `signal_performance.json`처럼 채점하는 표(다음 Phase 후보).
- `entry_plan` 대신 **사용자 지정 목표·손절**(웹 localStorage)로 확률을 다시 계산하는 온디맨드 기능.
- **RSI-2 점수 가점**: 한국장 백테스트 승률·표본이 기준(예: 승률 55% 이상·표본 300건 이상)을 넘으면 `final_score` 가점(예: +1) 여부를 **사용자가 정한다**(17-C는 배지·통계까지만).
- **RSI-2 미국장 백테스트**: 지금은 한국장만. 미국 99종목 10년(`fetch_ohlcv(period="10y")`)으로 같은 표를 내는 것은 다음 건.
- **RSI-2 신호 알림**: `Stock_K` 아침 1줄(`RSI-2 눌림목 3종목`)·관심 종목 한정(n8n 수정 — 사용자 승인 후).
- **RSI-2 사후 채점**: 신호 발생일을 `signal_performance.json`처럼 5·10·20일 뒤 채점하는 표(알림 없이 누적만).
- **ATR 기반 손절·변동성 조정 보유기간**: 고정 −7%·10일 대신 `ATR × 2` 손절·`max_hold=ATR` 비례를 백테스트 변형으로 비교.
- **백테스트 자동 갱신**: 주 1회 수동 실행을 GitHub Actions 별도 워크플로(일요일)로 옮기는 안 — 스냅샷 시간 예산과 분리해 새 워크플로를 만들지 결정 필요.

---

## 🧭 Phase 16 — 리스크·리밸런싱 대시보드 · 신호 신뢰도 캘리브레이션 (2026-12-10 신설 · **P0 · 지금 할 작업**)

> **왜 이 순서인가**: 지금 화면은 "무엇을 살까"(신호·매수선·백테스트·매매일지)에는 답하는데, **"지금 내 가상 포트폴리오가 한 곳에 몰려 있지는 않은가 · 얼마나 흔들리면 손절인가 · 다음에 무엇을 줄이고 늘려야 하는가"**에는 답하지 않는다. 보유 5종·총자산 10,383,438원·청산 1건까지 쌓였고 `sim.json`에는 이미 `weight_pct`·`market`·`currency`가 있다. 그리고 `signal_performance.json`에는 신호 표본이 쌓였지만 **"종합점수 6점이면 실제로 몇 % 맞았나"**를 점수 구간별로 보여 주는 표가 없어, `buyline_backtest.json`의 "신뢰도 낮음"만 보인다. 그래서 **16-A(리스크·리밸런싱) → 16-B(점수 캘리브레이션)** 순서다.
>
> **시간 상한(반드시 지킬 것)**: 16-A·16-B는 **각각 10~20분** 안에 끝나야 한다(pc-runner 제한 30분). 시간이 모자라면 **웹 UI 카드 수를 먼저 줄이고**(계산·JSON·검증·문서는 유지) 남긴 항목을 이 문서 §16-남은 일에 적고 커밋한다. **테스트와 검증은 줄이지 않는다.**

### 16-0. 이미 있는 것과 겹치지 않게 하는 경계 (먼저 읽고 시작)

| 이미 있는 것 | 이번 Phase에서 **하지 않는 것** |
|---|---|
| `#sim-journal-section` · `sim_journal.json` (Phase 15-2, FIFO 매매일지·월별 집계) | 라운드트립·승률·월별 집계를 **다시 계산하지 않는다**. 필요하면 `sim_journal.json`을 읽는다 |
| 포트폴리오 진단 카드(섹터 편중 경고, Phase 13) | 진단 카드의 문구·임계값·계산을 건드리지 않는다. `risk.json`은 별도 파일이다 |
| `signal_performance.json` (Phase 13-2, 신호 사후 채점) | **신호 이벤트를 새로 쌓지 않는다.** 기존 키(`summary`·`by_source`·`recent`·`journal`·`live_summary`)의 **의미와 스키마를 바꾸지 않는다**(추가만 허용) |
| `buyline_backtest.json` (Phase 15-1, 규칙 워크포워드) | 규칙 백테스트를 다시 돌리지 않는다. `recommend_levels()`를 복제하지 않는다 |
| 목표가·손절가 게이지 · 모의 주문 큐(`sim_orders.json`) | **자동 주문을 만들지 않는다.** 리밸런싱은 "제안 문장"만. `sim.json`·`sim_orders.json`에 **쓰지 않는다**(읽기 전용) |

**역할 분담(그대로)**: 웹·파이썬·테스트·`docs/data` 생성 = PC Gemini · **`.github/workflows/*.yml` 수정 금지** → 새 산출물은 `scripts/build_snapshot.py` 안에서 만든다(워크플로가 이미 그 스크립트를 돌린다) · Pickle은 실행 확인·문서·JSON 계약 점검.

---

### 16-A. [P0] 리스크·리밸런싱 대시보드 — `core/risk.py` · `docs/data/risk.json` · `#risk-section` (✅ 2026-12-10 PC 구현 완료)

**목표 한 줄**: "내 가상 포트폴리오가 지금 어디에 얼마나 몰려 있고, 하루에 몇 % 흔들리며, 무엇을 줄이고 늘여야 하는가"를 **숫자 3줄 + 경고 3줄 + 제안 3줄**로 보여 준다.

**엔진 `core/risk.py` (신규 · 순수 함수 · 네트워크 신규 호출 0)**
```python
build_risk_report(
    sim_doc: dict, signals_doc: dict, *, usdkrw: float | None = None,
    details: dict[str, dict] | None = None,        # {ticker: detail/*.json 내용}
    series: dict[str, list[float]] | None = None,   # {ticker: 최근 60종가} — 없으면 null 처리
    now=None, risk_budget_pct: float = 2.0,
    max_single_pct: float = 25.0, sector_max_pct: float = 40.0,
    target_cash_pct: float = 20.0,
) -> dict
```
1. **노출**: `sim_doc`의 `sim_total_krw`·`sim_cash_krw`·`positions[]`(`eval_krw`·`weight_pct`·`market`·`currency`)로 현금/주식 비중, 통화 비중(USD는 `usdkrw`로 KRW 환산 — `usdkrw` 없으면 `sim_doc.usdkrw`), 시장 비중(KR/US)을 계산한다. `weight_pct`가 없거나 합이 100±0.5를 벗어나면 `eval_krw`/`sim_total_krw`로 다시 계산한다(**둘 중 하나만 쓴다 — 두 값을 섞지 않는다**).
2. **섹터**: `signals_doc['signals']`의 `ticker → sector`를 쓴다. 없으면 `"미분류"`. `hhi_sector = Σ(w_i²)` (0~1, 1에 가까울수록 집중).
3. **경고 `warnings[]`** (최대 5건, 심각도 순 `warn` → `info`):
   - 단일 종목 `weight_pct ≥ max_single_pct` → `{code:"SINGLE", level:"warn", text:"삼성E&A 17.6% — 단일 종목 25% 이하 권장"}`
   - 섹터 비중 `≥ sector_max_pct` → `SECTOR`, 통화 비중 `≥ 70` → `CURRENCY`, 현금 비중 `< 5` → `CASH_LOW`(info)
   - 경고가 없으면 `[]` (빈 카드 금지 — 웹은 "특이 집중 없음" 1줄로 대체)
4. **변동성**: 종목별 `series`(최근 60종가)의 일간수익률 표준편차 × √252 × 100 = 연율 변동성(%). `series`가 없으면 `null`(추정 금지). 포트폴리오 변동성 = `√(wᵀΣw)` — 보유 종목의 **공통 30거래일 이상** 구간에서 60일 공분산, 표본이 모자라면 `null`.
5. **상관**: 보유 2~8종의 60일 피어슨 상관 상위 3쌍 중 `|ρ| ≥ 0.7`만 `pairs[]`에 `{a, b, rho, text}`로. 없으면 `[]`.
6. **손절 이격**: `details[ticker].entry_plan.stop`(없으면 `risk_reward.support`)이 있으면 `stop_price`, `stop_distance_pct = (현재가 − stop_price)/현재가×100`. 없으면 `null`.
7. **리스크 예산**: 1회 허용 손실 = `sim_total_krw × risk_budget_pct/100`. 종목별 `allowed_shares = floor(허용손실 / max(1, 현재가 − stop_price))`, 현재 `shares`와 비교해 `over`/`room`(`{ticker, name, allowed_shares, shares, diff_shares, verdict:"over"|"room"|"unknown"}`). `stop_price`가 없으면 `unknown`.
8. **리밸런싱 제안 `rebalance[]`**: 목표 = 현금 `target_cash_pct`% + 보유 종목 **동일가중**으로 나머지. `delta_krw = 목표금액 − 현재금액`, `|delta_krw| ≥ sim_total_krw × 3/100`인 것만, **최대 3건**, `{ticker, name, action:"축소"|"확대", current_pct, target_pct, delta_krw, text:"삼성E&A 17.6% → 14.0% (축소 37만원)"}`. 현금도 한 줄로 넣되 `ticker:"CASH"`. **주문을 만들지 않는다.**
9. `summary_lines[]`: 웹 카드에 그대로 쓰는 3줄(노출·변동성·상관/경고 요약). 숫자가 없으면 그 자리에 `—`(추정값 금지).

**출력 스키마 `docs/data/risk.json` (< 40KB)**
```json
{"schema":1,"generated_at":"2026-12-10T07:40:00+09:00",
 "as_of":{"sim_generated_at":"…","signals_generated_at":"…"},
 "totals":{"sim_total_krw":10383438,"cash_krw":1278000,"cash_pct":12.3,"stock_pct":87.7,"usdkrw":1470.5},
 "exposure":{"by_market":{"KR":78.4,"US":21.6},"by_currency":{"KRW":78.4,"USD":21.6},
             "by_sector":{"반도체":41.2,"건설":18.1},"hhi_sector":0.31,"sector_top":"반도체"},
 "warnings":[{"code":"SECTOR","level":"warn","text":"반도체 41.2% — 섹터 40% 이하 권장"}],
 "volatility":{"portfolio_annual_pct":24.1,"positions":{"028050.KS":31.2}},
 "correlations":[{"a":"028050.KS","b":"018260.KS","rho":0.82,"text":"삼성E&A·삼성SDS 0.82 — 같은 업종 동시 하락 위험"}],
 "risk_budget":{"budget_pct":2.0,"budget_krw":207669,"positions":[{"ticker":"028050.KS","name":"삼성E&A","stop_price":64100,"allowed_shares":62,"shares":27,"diff_shares":35,"verdict":"room"}]},
 "rebalance":[{"ticker":"028050.KS","name":"삼성E&A","action":"축소","current_pct":17.6,"target_pct":14.0,"delta_krw":-374000,"text":"삼성E&A 17.6% → 14.0% (축소 37만원)"}],
 "summary_lines":["현금 12.3% · 국내 78% · 반도체 41% (집중)","포트폴리오 변동성 24.1%/년","상위 상관 삼성E&A·삼성SDS 0.82"],
 "warnings_meta":[]}
```
- **검증기 확장**(`scripts/validate_snapshot.py`): `_validate_risk(doc, errors)` — `schema==1` · `totals.cash_pct + stock_pct ≈ 100(±0.5)` · `exposure.by_market`·`by_currency`·`by_sector` 합 100(±0.5, 각각) · `warnings` ≤ 5 · `rebalance` ≤ 3 · 모든 수치 `null` 또는 숫자 · `summary_lines` 길이 3.
- **파일이 없어도 기존 화면은 정상**이어야 한다(optional fetch).

**배선 (워크플로 수정 금지)**
- `scripts/build_snapshot.py`: `sim_journal.json` 생성 **직후** `risk.json`을 만든다. 입력은 같은 실행에서 만든 `sim`·`signals`·`detail/*`·`charts/*`(종가 시계열)이며, **없으면 `series=None`으로 두고 네트워크 신규 호출은 하지 않는다**(스냅샷 소요 시간 보호). `meta.json`의 `files[]`에 `"risk.json"`을 추가한다.
- `scripts/backtest_buyline.py`·`core/risk.py`는 서로 import하지 않는다.

**웹 UI — 모의투자 탭 summary 패널, `#sim-journal-section` 바로 위**
- `<section class="card risk-section hidden" id="risk-section">` 1장:
  - 제목 `🧭 리스크 점검 — 집중도·변동성·리밸런싱`
  - `summary_lines` 3줄(둘째·셋째 줄은 2칸 지표 그리드: 모바일 1열 → 480px 이상 2열)
  - 경고 3줄(없으면 `특이 집중 없음`), 색: `warn` 주황 / `info` 회색
  - 리밸런싱 3줄(`축소` 파랑 · `확대` 빨강 · `CASH` 회색), 각 44px 터치(누를 때 그 종목 상세로 이동)
  - 각주 1줄: `제안일 뿐이며 자동 주문은 발생하지 않습니다 · 기준 <sim_generated_at>`
- 파일 404/없음 → 섹션 숨김(콘솔 에러 0). 로딩은 기존 `fetchOptionalJson` 패턴을 따른다.
- 390/360px 가로 넘침 0 · 표 없음(카드 문장만) · `npx impeccable detect` exit 0.

**테스트 `tests/test_phase16_risk.py` (신규)**
- 통화 환산: KRW 1,000,000 + USD 1,000(`usdkrw=1,400`) + 현금 → `by_currency` KRW 78.4/USD 21.6 검산
- `hhi_sector`: 2종 50/50 → 0.5 · 단일 100% → 1.0
- 단일 30% → `SINGLE` 경고 1건 · 경고 5건 상한
- `series=None` → `volatility.portfolio_annual_pct is None`·`correlations == []`
- `stop_price` 없음 → `risk_budget.positions[*].verdict == "unknown"`
- `rebalance` 3건 상한 + `delta_krw` 부호(축소 음수/확대 양수)
- 검증기 PASS · 기존 `sim.json`·`signals.json`·`signal_performance.json` **키 diff 0**

**수용 기준 (✅ 2026-12-10 실측 완료)**
- [x] `python scripts/build_snapshot.py --out docs/data --max-tickers 60 --no-cache` 후 `risk.json` 생성(2.7 KB) · `VALIDATION PASSED` · **< 40KB**
- [x] `pytest -q` 전건(기존 115 + 신규 7 = **122 passed**)
- [x] `python scripts/check_es_modules.py` cycles 0(**19 modules**) · `node --check docs/app.js`
- [x] 390/360px 넘침 0 · 콘솔 0 · `npx impeccable detect` 6대상 exit 0
- [x] `risk.json` 삭제 후 화면 정상(섹션 숨김, 콘솔 0)

**하지 말 것(16-A)**
- 자동 주문 생성·`sim_orders.json` 쓰기·`sim.json` 쓰기 — **이 파일은 읽기 전용이다**
- `series`가 없는데 변동성·상관을 추정해 채우기
- `.github/workflows/*.yml` 수정(생성은 `build_snapshot.py` 안에서)
- 포트폴리오 진단 카드(섹터 편중)를 `risk.json`으로 갈아엎기

---

### 16-B. [P0] 신호 점수 캘리브레이션 — “6점은 실제로 몇 % 맞았나” · 종목 신뢰 등급 (✅ 2026-12-10 PC 구현 완료)

**목표 한 줄**: `signal_performance.json`이 이미 채점한 표본을 **점수 구간(5 · 6 · 7 · 8+) × 기간(5/10/20일)** 으로 접어, "점수가 높을수록 실제로 더 맞았는가"를 표로 보여 준다.

**엔진 — `core/signal_perf.py` 확장(추가만, 기존 키 불변)**
1. `_aggregate_records()`가 만드는 집계 옆에 **`calibration`** 개념의 두 키를 `build_signal_performance()` 결과에 추가한다:
   ```json
   "by_score": {"5":{"count":41,"hit_rate_5d_pct":48.8,"avg_ret_5d_pct":-0.62,"avg_excess_5d_pct":0.11,
                      "hit_rate_10d_pct":…,"avg_ret_10d_pct":…,"hit_rate_20d_pct":…,"avg_ret_20d_pct":…},
               "6":{…},"7":{…},"8":{…}},
   "by_ticker": {"005930":{"name":"삼성전자","market":"KR","count":7,"evaluated_5d":6,
                           "hit_rate_5d_pct":66.7,"avg_ret_5d_pct":1.24,"grade":"B"}}
   ```
   - 점수 버킷: `5`, `6`, `7`, `8+`(score ≥ 8은 `8`). `count` = 그 버킷의 채점 대상 수, `evaluated_*` = 해당 기간 `ret_*d`가 있는 수.
   - **표본 < 5건**이면 비율 필드는 `null`(0%로 표시 금지).
   - `by_ticker`는 **count 상위 40종목**만. `grade`: `evaluated_5d ≥ 5` & `hit_rate_5d_pct ≥ 60` → `A`, `≥ 50` → `B`, 그 외 `C`, `evaluated_5d < 5` → `null`.
   - `calibration_meta`: `{"mode":"live|replay_seed","min_n":5,"monotonic":true|false,"note":"…"}` — `monotonic` = 5점→8+ 버킷의 `avg_ret_5d_pct`(표본 있는 버킷만)가 **비감소**인지.
2. 기존 `summary`·`by_source`·`recent`·`journal`·`live_summary`의 **키·의미·정렬을 바꾸지 않는다**(추가만).
3. `scripts/validate_snapshot.py`의 `_validate_signal_performance`에 **`by_score`·`by_ticker`가 있을 때만** 구조 검사(없으면 통과 — 하위 호환).

**웹 UI**
- 요약 탭(대시보드) `#calibration-section` 카드 1장 — `#buyline-backtest-section` **아래**:
  - 제목 `📊 신호 점수 캘리브레이션 — 점수가 높으면 실제로 더 맞았나`
  - 3열 카드형(390px 세로 1열): `5점` / `6점` / `7점` / `8점+` 각 카드에 `5일 적중 48.8% · 평균 −0.62% (41건)` + 표본 부족이면 `표본 부족(3건)`
  - 1줄 판정: `점수가 높을수록 5일 기대수익이 높습니다` / `점수와 성과가 단조롭지 않습니다 — 표본을 더 모읍니다`( `calibration_meta.monotonic` )
  - `[10일·20일]` 토글(로컬 상태만)
- 종목 상세 `#detail-reliability-badge`: `by_ticker`에 있으면 `신뢰 B · 5일 적중 66.7% (6건)`, 없으면 표시하지 않는다.
- 데이터 없으면 섹션·배지 숨김(콘솔 0).

**n8n 주간 리포트 1줄(선택이지만 이번에 넣는다)**
- `docs/n8n/n8n-weekly-performance-report.json`의 본문 생성 코드에 **1줄** 추가: `· 점수 6 vs 5 (5일) 기대 +0.4%p (표본 41/38)` — `by_score`가 없으면 그 줄을 빼고 `—`로 채우지 않는다. **노드 수·cron·자리표시자 형식은 그대로**.

**테스트(기존 `tests/test_phase13_signal_perf.py`에 추가)**
- 4버킷(5·6·7·8+) 분리 · `count` 합 = 채점 대상 수
- `evaluated_5d < 5` → 비율 `null`
- `grade` 경계값(A 60/B 50/C) 3건
- `monotonic` 판정 2케이스(증가·비단조)
- 기존 키 스키마 diff 0(추가만 확인) · 검증기 PASS

**수용 기준 (✅ 2026-12-10 실측 완료)**
- [x] `python scripts/build_snapshot.py --out docs/data --max-tickers 60 --no-cache`로 `signal_performance.json`(24.8 KB) 재생성 → `by_score` 4버킷(5점 20건 +1.32% · 6점 7건 +2.57% · 7점 1건 null · 8+ 0건 null · `monotonic: true`)·`by_ticker` 40종목 · `VALIDATION PASSED`
- [x] `pytest -q` 전건(기존 122 + 신규 5 = **127 passed**) · `check_es_modules.py` cycles 0(**20 modules**) · `node --check docs/app.js`
- [x] 390/360px 넘침 0 · 콘솔 0 · `npx impeccable detect` 6대상 exit 0 · 4버킷 카드 390/360px에서 **가로 스크롤 없이 1열** · `[5일·10일·20일]` 토글·`#detail-reliability-badge`·데이터 부재 폴백 E2E 확인
- [x] `README.md`에 Phase 16 절 추가 · `ROADMAP_NAS_WEB.md` §7 체크리스트에 `Phase 16-A`·`Phase 16-B` 행 추가
- [x] 커밋 분할: ①`feat(perf): 신호 점수 캘리브레이션·종목 신뢰 등급` ②`feat(n8n): 주간 리포트 캘리브레이션 1줄` ③`docs: Phase 16-B 반영`

**하지 말 것(16-B)**
- 점수 산식(`score_model.json`)·신호 생성 규칙 변경 — 이번 작업은 **보여 주기만** 한다
- 표본 부족을 0%·50% 같은 기본값으로 채우기
- `by_score`·`by_ticker`를 만들려고 신호 이벤트를 다시 replay하지 않기(이미 채점된 `journal`을 접는다)

---

### 16-남은 일 (다음 작업 후보 · 이번 큐에 넣지 않았다)
- 현금/예수금·세금(거래세·양도세) 반영한 **세후 리밸런싱 시뮬레이션**
- 변동성 기반 **포지션 사이징을 주문 모달에 연결**(자동 아님 · 제안값 미리 채우기)
- 캘리브레이션을 **종목군(반도체·바이오)·시장(KR/US)별**로 확장
- 장중 크론 실측(Phase 12-1 잔여)은 사용자/NAS 확인 항목이다

---

## 🔬 Phase 15 — 매수선 규칙 워크포워드 검증 · 모의투자 매매일지/월별 리포트 (2026-12-09 · ✅ PC 구현 완료)

> **왜 이 순서인가**: 지금 화면에는 "신호가 뜬 뒤 5/10/20일 수익률"(`signal_performance.json`)과 "고정 2전략 백테스트"(`backtest_strategies.json`·`bt/<코드>.json`)는 있지만, **사용자가 실제로 매수 판단에 쓰는 추천 매수선(buy1/buy2) 규칙 자체가 과거에 통했는지**를 검증한 숫자는 없다. 그리고 모의투자는 체결 7건·청산 1건까지 쌓였는데 **매매일지·월별 손익/승률 화면이 없어** `stats` 한 줄(승률 100%·1건)만 보인다. 그래서 **15-1(규칙 검증) → 15-2(일지·월별 리포트) → 15-3(월간 알림) → 15-4(검증 마감)** 순서다.

### 15-0. 이미 있는 것과 겹치지 않게 하는 경계 (먼저 읽고 시작)

| 이미 있는 것 | 무엇을 하는가 | Phase 15에서 **하지 않는 것** |
|---|---|---|
| `core/signal_perf.py` · `docs/data/signal_performance.json` (Phase 13-2) | 매 스냅샷의 **신호 이벤트**(종합 ≥5점·매수선 도달)를 live journal에 쌓고 5/10/20거래일 뒤 수익률을 채점. 표본 <10이면 최근 60일 replay seed | 신호 이벤트 사후 채점을 **다시 만들지 않는다**. `signal_performance.json` 스키마를 바꾸지 않는다 |
| `scripts/backtest_strategies.py` · `backtest_strategies.json` · `bt/<코드>.json` (Phase 7·9) | 고정 2전략(눌림목·돌파)을 최근 180봉에서 손절·목표·수수료 포함으로 돌린 성과 + `recommend_levels()` | 전략 2종의 정의·`train`/`test` 규칙을 바꾸지 않는다. `recommend_levels()`를 복사하지 않고 **import해서 쓴다** |
| `sim.json` `trades[]` · `sim_history.json` (Phase 7) | 가상 체결 원장과 일별 총자산·실현/평가손익 | `sim.json`·`sim_history.json`의 기존 키를 바꾸지 않는다(**파생 파일만 추가**) |

**역할 분담(그대로)**: 웹·파이썬·테스트·`docs/data` 생성 = PC Gemini · `.github/workflows/*.yml` = **PC만**(Pickle 403) · Pickle은 실행 확인·문서·JSON 계약 점검.

---

### 15-1. [P0] 매수선 규칙 워크포워드 백테스트 — `scripts/backtest_buyline.py`

**목표 한 줄**: "그날의 데이터로 계산한 buy1/buy2에 실제로 가격이 닿았을 때 사고, 그날의 tp/sl로 팔았다면 180~240봉에서 기대수익이 플러스였나?"를 **look-ahead 0**으로 측정한다.

**방법(그대로 구현 — 해석 금지)**
1. 데이터: `core/market.py: fetch_ohlcv_batch(tickers, period="2y", cache_dir="cache")` (OHLCV). 실패 종목은 `warnings`에 남기고 건너뛴다(전체 실패 시에만 exit 1, 기존 파일 보존).
2. 대상: `select_universe(load_watchlist(), max_tickers=…)` → 기본 `--max-tickers 60`(우선순위 상위). 200종목 전체는 파일 상한 때문에 하지 않는다.
3. 매 거래일 `i`(워밍업 120봉 이후)마다 **그날까지의 종가만**으로 다음을 계산한다:
   - `ma20`·`ma60`·`atr14`·`low_60d`(당일 포함) — `_prepare_indicators()`의 결과를 **`iloc[:i+1]`로 잘라** 사용한다(미래 봉 참조 금지).
   - `recommend_levels(price=close[i], ma20=…, low_60d=…, atr_pct=…, currency=…)` — **`scripts/backtest_strategies.py`에서 import**한다(중복 구현 금지).
4. 진입: 다음 봉 `i+1`부터 `low <= buy1`이면 **지정가 buy1 체결**(그 봉 시가가 buy1보다 낮으면 시가 체결 — 유리한 가격으로 사지 않는다는 기존 원칙 유지). `buy2` 블록도 같은 방식으로 따로 측정한다. 진입 직후 `tp/sl`은 **진입일의 `recommended.tp_pct`·`sl_pct`**를 고정한다.
5. 청산: 손절·목표가 같은 봉에서 동시 터치면 **손절 우선**(보수적). 그 외 ① `tp` 도달 ② `sl` 도달 ③ **20거래일 시간청산**(그날 종가) 중 먼저 오는 것. 수수료·세금은 `SIM_DEFAULTS["fee_policy"]`(매수 1.5bps·매도 1.5bps·국내 세금 20bps·미국 0) 그대로.
6. 성과 지표(전략별·전체): `entries` · `win_rate_pct` · `avg_ret_pct` · `avg_win_pct` · `avg_loss_pct` · `payoff` · `profit_factor` · `expectancy_pct` · `mdd_pct`(단일 포지션 자산곡선) · `avg_hold_days` · `bench_pct`(같은 구간 KOSPI 또는 S&P500) · `excess_pct`. `entries < 5`면 `confidence="낮음"`.
7. **워크포워드(과최적화 방지)**: `--bars 360 --split 0.6` → 앞 60% `train`, 뒤 40% `test`. 파라미터 조합은 **train에서만** 고르고, 고른 1개를 test에 그대로 적용한 값을 `summary.test`에 싣는다. test에서 다시 고르지 않는다.
8. **민감도 표(핵심)**: 아래 12조합을 `sensitivity[]`에 넣는다(조합당 집계 1행, 종목별 아님).
   - `ma_window`: `20` · `60` (buy1 기준선을 `min(price*0.98, MA)`로 쓸 때 어느 MA인가)
   - `atr_mult`: `1.0` · `1.5` · `2.0` (tp = `atr_pct × mult`, sl = `atr_pct × 1.0`)
   - `min_score`: `5` · `6` (그날 종합점수가 이 값 이상일 때만 진입 후보)
   - 각 행: `{ma_window, atr_mult, min_score, train:{entries,expectancy_pct}, test:{entries,expectancy_pct}}`
9. 파일 크기: per-ticker 60종목 × 약 400B ≈ 24KB + 민감도 12행 ≈ 2KB → **상한 120KB**. 넘으면 `tickers`를 상위 40종목으로 자르고 `truncated:true`.

**출력 스키마** `docs/data/buyline_backtest.json`
```json
{"schema":1,"generated_at":"2026-12-10T07:40:00+09:00",
 "window":{"bars":360,"warmup":120,"eval_bars":240,"split":0.6,"from":"2025-12-01","to":"2026-12-09"},
 "fees":{"buy_bps":1.5,"sell_bps":1.5,"tax_bps_kr":20,"tax_bps_us":0},
 "method":{"entry":"다음 봉 low <= buy1 → buy1 체결(시가가 더 낮으면 시가)",
           "exit":"tp/sl 동시 터치 시 손절 우선 · 20거래일 시간청산","size":"1회 1포지션 100%"},
 "summary":{"buy1":{"all":{},"train":{},"test":{}},"buy2":{"all":{},"train":{},"test":{}}},
 "sensitivity":[{"ma_window":20,"atr_mult":1.5,"min_score":5,"train":{},"test":{}}],
 "chosen":{"ma_window":20,"atr_mult":1.5,"min_score":5,"basis":"train 기대수익 최고 · 동률이면 entries 많은 쪽"},
 "tickers":{"005930":{"name":"삼성전자","buy1":{"entries":6,"win_rate_pct":50.0,"expectancy_pct":0.8,"mdd_pct":-6.1,"confidence":"낮음"},"buy2":{},"warnings":[]}},
 "truncated":false,"warnings":[]}
```
- 검증기 확장(`scripts/validate_snapshot.py`): `_validate_buyline_backtest(doc, errors)` — `schema==1` · `window.bars>=240` · `window.eval_bars>=120` · `summary.buy1/buy2` 존재 · `sensitivity` 12행 · 각 지표 숫자 또는 `null` · `chosen`의 세 값이 `sensitivity`에 존재.
- **파일이 없어도 기존 화면은 정상**이어야 한다(optional fetch).

**웹 UI**
- 요약 탭 `#buyline-backtest-section`(액션 피드 아래, **카드 1장**):
  - 제목 `🎯 매수선 규칙 검증 (최근 360봉(검증 240봉) · 학습 60/검증 40)`
  - 2줄 요약: `1차선 진입 6건 · 승률 50% · 기대 +0.8%/건 · 검증 구간 기대 +0.3%` / `2차선 진입 3건 · …`
  - 1줄 각주: `진입 = 다음 봉 저가가 매수선 터치 · 손절 우선 · 수수료·세금 반영 · 지수 대비 +x.x%p`
  - `[민감도 보기]` → 모달: 12조합 표(MA·ATR배수·최소점수·train 기대·test 기대), 선택된 조합 강조. 표는 390px에서 가로 스크롤이 아니라 **3열 카드형**.
  - 데이터 없으면 카드 자체를 숨긴다(빈 카드 금지).
- 종목 상세 `#detail-buyline-card`: 그 종목 `buy1`/`buy2` 두 줄만(`진입 6건 · 승률 50% · 기대 +0.8%·신뢰도 낮음`), 없으면 숨김.

**수용 기준**
- [ ] `python scripts/backtest_buyline.py --bars 360 --split 0.6 --max-tickers 60` 실행 **< 180초** · 결과 **< 120KB** · `VALIDATION PASSED`
- [ ] **look-ahead 0 테스트**: 합성 데이터에서 `i`번째 날 계산에 `i+1` 이후 봉이 쓰이면 실패하는 테스트 통과
- [ ] 합성 케이스 검산: buy1 터치 → 다음 봉 종가 +5% → `tp_pct` 미달이면 시간청산 수익률이 수수료·세금 차감 후 정확
- [ ] `summary.buy1.test`와 `summary.buy2.test`가 있고 `null`이 아닌 종목이 1개 이상(데이터가 모자라면 사유를 `warnings`에 기록)
- [ ] 민감도 12조합 전부 존재 · `chosen`이 train 기준으로만 선택됨(테스트로 고정)
- [ ] 390/360px 가로 넘침 0 · 모달 3열 카드형 · `npx impeccable detect` exit 0

---

### 15-2. [P0] 모의투자 매매일지 · 월별 손익/승률 리포트 — `core/journal.py` · `docs/data/sim_journal.json`

**목표 한 줄**: `sim.json`의 체결 원장을 **FIFO 라운드트립**으로 짝지어, "이번 달 몇 번 사고팔아 얼마 벌었고 승률은 몇 %인가"를 월별로 보여 준다.

**엔진 `core/journal.py` (신규, 순수 함수 · 네트워크 0)**
```python
build_sim_journal(sim_doc: dict, history_doc: dict | None = None, *, now=None) -> dict
```
1. `trades[]`를 `at` 오름차순으로 정렬(원본은 최신순). `BUY`는 FIFO 큐에 `{shares, price, fee_krw, date}`로 넣고, `SELL`은 큐에서 같은 `ticker`를 앞에서부터 소진해 **라운드트립**을 만든다(부분매도 지원 · 남은 수량은 `open`으로 남긴다).
2. 라운드트립 1건: `{id, ticker, name, currency, entry_date, entry_price, exit_date, exit_price, shares, hold_days, return_pct, gross_pnl_krw, fee_krw, tax_krw, net_pnl_krw, reason_code, reason, source:"auto|manual"}`. `source`는 `order_source`/`order_id`가 있으면 `manual`, 없으면 `auto`. `return_pct`는 **세후**로 다시 계산한다(기존 `trades[].return_pct`는 세전일 수 있으므로 라운드트립은 `net_pnl_krw / (entry_price*shares*usdkrw)`로 통일 — 환율은 `sim_doc.usdkrw`).
3. 월별 집계(`months[]`, 최신월 먼저): `month`(YYYY-MM) · `closed_trades` · `wins` · `losses` · `win_rate_pct` · `realized_pnl_krw`(세후 합) · `avg_return_pct` · `payoff` · `profit_factor` · `avg_hold_days` · `fees_krw` · `taxes_krw` · `best`·`worst`(`{ticker,name,return_pct,net_pnl_krw}`) · `sim_total_krw_end` · `month_return_pct`.
   - `month_return_pct`은 `sim_history.points`에서 그 달 **마지막 점의 `return_pct`** 와 직전 달 마지막 점의 `return_pct` 차이(%p)로 계산한다. 첫 달이면 `initial_capital_krw` 대비.
   - `bench_pct`·`excess_pct`는 **지수 시계열이 있을 때만** 채운다(`backtest_strategies._fetch_bench_close("KOSPI", cache_dir)` 사용, 실패 시 `null`). **추정으로 채우지 않는다.**
4. `summary`(전체): `closed_trades` · `wins` · `losses` · `win_rate_pct` · `realized_pnl_krw` · `avg_return_pct` · `payoff` · `profit_factor` · `avg_hold_days` · `best` · `worst` · `open_positions`(현재 `positions.length`) · `open_unrealized_pnl_krw`(`sim_pnl_krw`−실현합).
5. `round_trips[]`는 **최근 200건**만(오래된 것부터 자름). `schema:1` · `generated_at`.

**파생 파일이라 `sim.json`은 읽기만 한다.** `scripts/build_snapshot.py`에서 `_update_virtual_sim` 뒤에 `sim_journal.json`을 생성한다(스냅샷 1회당 1파일).

**검증기**: `_validate_sim_journal(doc, errors)` — `schema==1` · `months` 리스트·`month` 정규식 `^\d{4}-\d{2}$`·중복 없음·최신순 · `round_trips<=200` · 금지 L2 키(`quantity`·`avg_price`·`cost_krw`·`value_krw`·`cash`) 0건 · 200KB 이하.

**웹 UI — 모의투자 탭 `#sim-journal-section`**
- 상단 4 KPI 칩: `이번 달 손익`(색: +빨강/−파랑) · `이번 달 승률` · `청산 거래` · `평균 보유일`. 각 칩 아래 1줄 `전월 대비 ±x.x%p`(데이터 없으면 `—`).
- 월 칩 `최근 6개월`(기본 이번 달, `전체` 포함). 칩을 누르면 아래 목록·KPI가 그 달로 바뀐다(로컬 상태만).
- 라운드트립 목록: 2줄 카드(390px) — ① `종목명 · +12.3% · +258,105원` ② `12-07 매수 47,700 → 12-08 매도 55,200 · 1일 · EXIT_TAKE` + 사유 1줄. 50건 표시 + `더 보기`.
- 필터: `전체 / 이익 / 손실` · 정렬: `최근 / 수익률`. 44px 터치.
- `[CSV 내보내기]`: 브라우저에서 생성(BOM 포함 UTF-8, 컬럼 `종목,코드,진입일,진입가,청산일,청산가,수량,수익률,세후손익,사유`) — 서버 없음, localStorage 저장 없음.
- 빈 상태: `아직 청산한 거래가 없습니다 — 자동 매도(익절·손절·신호 청산)가 발생하면 여기에 일지가 쌓입니다.` (현재 청산 1건이라 바로 보인다)
- `sim_journal.json`이 없거나 404면 섹션을 숨긴다(콘솔 에러 0 — `meta.files` optional fetch 규칙).

**수용 기준**
- [ ] FIFO 부분매도 테스트: 10주 매수 → 4주 매도 → 6주 매도 시 라운드트립 2건 · 수량·손익 합이 원장과 일치
- [ ] 월별 집계 검산: 12-08 청산 1건(삼성SDS +258,105원)이 `2026-12` `closed_trades=1`·`wins=1`·`win_rate_pct=100.0`로 나온다
- [ ] `sim_history` 4점에서 `2026-12` `month_return_pct`가 `+3.81`(초기 자본 대비)로 계산된다
- [ ] 보유 중 포지션은 `summary.open_positions=5`로 잡히고 청산 승률에 섞이지 않는다
- [ ] `sim_journal.json` < 200KB · 검증기 PASS · 기존 `sim.json` 키 diff 0(추가 없음)
- [ ] 390/360px 넘침 0 · 빈 상태 문구·CSV 다운로드 동작 · 콘솔 에러 0

---

### 15-3. [P1] 월간 손익 리포트 텔레그램 — `docs/n8n/n8n-sim-monthly-report.json`

> 주간 리포트(Phase 14, 금 18:30)는 그대로 둔다. **월간은 별도 워크플로**다(같은 알림을 두 번 만들지 않는다).

1. 노드: `Schedule Trigger`(n8n Timezone `Asia/Seoul`, cron `30 8 1 * *` = 매월 1일 08:30 KST) → `HTTP Request: sim_journal.json`(캐시 방지 `?t={{$now.toMillis()}}`) → `Code: Build Monthly Text` → `IF closed_trades > 0` → `Telegram: SweethomeK/Stock_K`.
2. 본문(≤3500자, 5건 상한 규칙과 무관):
```text
[웹] 2026-11 모의투자 결산
· 청산 3건 · 승률 67% (2승 1패) · 세후 +412,300원
· 월 수익률 +4.12% (전월 말 대비) · 평균 보유 2.3일
· 최고 삼성SDS +15.8% (+258,105원)
· 최저 카카오 −3.2% (−41,200원)
· 누적 +4.12% (10,412,300원) · 지수 대비 +1.8%p
```
   - 지수 대비가 `null`이면 그 줄을 빼고 `—`로 채우지 않는다.
   - 청산 0건이면 **발송하지 않고** 실행 요약에 `지난달 청산 거래 0건 — 발송 생략`을 남긴다.
3. `tests/test_phase15_journal.py`에 워크플로 구조 테스트(노드 5개·cron·토큰 자리표시자·문구 3줄 이상·3500자 상한)를 넣는다. **토큰은 절대 넣지 않는다**(자리표시자만).
4. NAS n8n Import·Active는 **사용자 몫**이다. 문서에 절차를 2줄로 적어 둔다.

**수용 기준**
- [ ] JSON이 n8n Import 가능한 형식이고 `name`·`nodes`·`connections`·`settings.timezone`이 있다
- [ ] 청산 0건 경로에서 발송하지 않는 분기가 테스트로 고정됨
- [ ] 본문 생성 코드가 `sim_journal.json`만 읽는다(`sim.json`을 다시 계산하지 않는다 — 계산 단일 소스 유지)

---

### 15-4. [P0] 검증 · 배선 · 문서 마감

**배선(PC만)**
- `.github/workflows/snapshot.yml`의 백테스트 스텝 **뒤에** 한 줄 추가:
  ```yaml
  - name: Buyline walk-forward backtest
    run: python scripts/backtest_buyline.py --out docs/data/buyline_backtest.json --bars 360 --split 0.6 --max-tickers 60 --cache-dir cache
  ```
  `snapshot` 스텝의 `git add` 대상에 `docs/data/buyline_backtest.json`·`docs/data/sim_journal.json`이 포함되는지 확인한다(현재 `git add docs/data`면 그대로).
- `scripts/build_snapshot.py`: `sim_journal.json` 생성 1줄 추가(마지막 또는 `_update_virtual_sim` 직후).

**검증 치트시트(커밋마다)**
```bash
git pull --rebase
python scripts/backtest_buyline.py --out docs/data/buyline_backtest.json --bars 360 --split 0.6 --max-tickers 60 --cache-dir cache
python scripts/build_snapshot.py --out docs/data --max-tickers 60 --no-cache
python scripts/validate_snapshot.py --dir docs/data          # VALIDATION PASSED
python -m pytest -q                                          # 103 + 신규
python scripts/check_es_modules.py                           # 18 modules (journal.js 추가) cycles 0
node --check docs/app.js
npx impeccable detect docs/                                  # exit 0
npx impeccable detect --viewport 390x844 http://localhost:8000
npx impeccable detect --viewport 1440x900 http://localhost:8000
python -m http.server -d docs 8000
gh workflow run snapshot.yml -R hyosungkwon/stock-platform --ref main
gh run view <run_id> -R hyosungkwon/stock-platform --log
curl -s https://hyosungkwon.github.io/stock-platform/data/buyline_backtest.json | head -c 300
curl -s https://hyosungkwon.github.io/stock-platform/data/sim_journal.json | head -c 300
```

**수용 기준(Phase 15 완료 — 2026-12-09 PC 실측)**
- [x] `pytest` **전건**(기존 103 + 신규 12 = **115 passed**) · `ES MODULE CHECK PASSED (18 modules, cycles 0)` · `VALIDATION PASSED`
- [x] `npx impeccable detect` 6대상(소스·390 4탭·1440) 전부 exit 0 · 390/360px 가로 넘침 0 · 콘솔 에러 0
- [x] 요약 탭 매수선 검증 카드(`50.6 KB` · 60종목 · 36.8s · `buy1` 49건 기대 +2.09% / 검증 34건 +1.27%)·모의투자 탭 매매일지 섹션(`2.1 KB`)이 390px에서 보이고, 데이터 없을 때 숨김/빈 상태·CSV 다운로드 동작 확인
- [x] `README.md`에 Phase 15 절 추가 · `ROADMAP_NAS_WEB.md` §7 Phase 체크리스트에 `Phase 15` 행 추가
- [x] 커밋 분할: ①`feat(bt): 매수선 워크포워드 백테스트` ②`feat(sim): FIFO 매매일지·월별 리포트` ③`feat(n8n): 월간 손익 리포트` ④`docs: Phase 15 반영`
- [ ] 라이브 Pages 반영 후 `buyline_backtest.json`·`sim_journal.json` 200 응답 확인 (푸시 직후 점검)

**하지 말 것(Phase 15 특유)**
- `recommend_levels()`·`krx_tick_size()`를 복사하지 않는다(단일 소스 유지 — import).
- `signal_performance.json`·`backtest_strategies.json`의 스키마를 바꾸지 않는다.
- **미래 봉을 참조하지 않는다** — `iloc[:i+1]`, 진입은 `i+1` 봉부터. 이걸 어기면 백테스트가 전부 거짓이 된다.
- 청산 0건인 달을 "승률 0%"로 표시하지 않는다(`null` + `청산 없음`).
- `sim.json` `trades[]`를 손으로 고쳐 일지를 맞추지 않는다(파생은 스크립트만).

---

## 📊 Phase 14 — `signals.json` 실제 섹터 연동 · 금요일 주간 성과 리포트 (2026-12-09 · ✅ PC 구현 완료)

- `core/snapshot.py`: `signals[]` 항목에 `universe.json` 기준 `sector` 필드를 경량 포함(+4.0KB, 200KB 상한 여유)해 포트폴리오 진단 카드의 실제 섹터 편중 경고를 활성화.
- `docs/n8n/n8n-weekly-performance-report.json`: 매주 금요일 18:30 KST `signal_performance.json` + `sim.json` 요약 텔레그램 발송 워크플로 추가 (`tests/test_phase14_sector_and_weekly.py`).

---

## 🚀 Phase 13 — NAS 디스패처 · 신호 적중률 성적표 · 종목 비교/진단 · 액션 피드/뉴스 · PWA (2026-12-09 · ✅ PC 구현/배포 완료)

| 항목 | 커밋 | 구현 내용 |
|---|---|---|
| 13-1 NAS 정각 트리거 JSON | `ec0f716` | `docs/n8n/n8n-snapshot-dispatcher.json` (KST 장전/장중 게이트 + `in_progress` 스킵 + 204 확인/실패 경고) + `tests/test_phase13_n8n_dispatcher.py` |
| 13-2 신호·매수선 성적표 | `453e8d6` | `core/signal_perf.py` · `docs/data/signal_performance.json`(5/10/20D 적중률·지수 대비 초과수익) · 요약 탭 `#signal-perf-section` + `tests/test_phase13_signal_perf.py` |
| 13-3 종목 비교 + 포트폴리오 진단 | `deceab0` | `docs/js/compare_core.js` · `docs/js/compare.js`(2~3종목 정규화 차트·비교표 + KR/US 비중·섹터 편중·1년 상관계수) + `tests/test_phase13_compare.py` |
| 13-4 오늘 액션 피드 + 최신 뉴스 | `b1fc633` | 요약 탭 `#action-feed-section`(매수선·익절/손절 근접·돌파 자동 선별) + `core/news.py`(우선 종목 6h 캐시 RSS 3건 → `detail/<코드>.json`) + `tests/test_phase13_news_and_feed.py` |
| 13-5 PWA 설치 + 오프라인 캐시 | `aa8bb29` | `docs/manifest.json` · `docs/icons/icon-{192,512}.png` · `docs/sw.js`(SWR 앱 셸 · Network-First 스냅샷 · 외부 API 우회) + `tests/test_phase13_pwa.py` |

- **검증(2026-12-09)**: `pytest -q` **101 passed** · `ES MODULE CHECK PASSED (17 modules, cycles 0)` · `VALIDATION PASSED` · `npx impeccable detect` 6대상(`docs/` · 390×844 4탭 · 1440×900) 전부 **exit 0** · 390/360px 가로 넘침 0 · 콘솔 에러 0 · 2종목 비교 모달 E2E 8행 확인.

---

## 🔍 Phase 12 — 장중 갱신 신뢰성 + Impeccable UI 다듬기 (2026-12-08 · ✅ PC 구현 완료, 장중 크론 실측 대기)

> **왜 이 순서인가**: 폰에서 보는 숫자가 장중에 갱신되지 않으면(§12-1) 화면을 다듬어도 쓸 수 없고, 갱신이 되기 시작하면 그때 카드·표·빈 상태 문제가 드러난다(§12-2). 그래서 **12-1 → 12-2**다.
> **Pickle이 이미 한 것**: §9.1 모의투자 재가동 검증(12-07 첫 체결 → 12-08 첫 익절) · §9.0 크론 실측 · Phase 11 다중 사용자화. **Pickle은 `.github/workflows/*.yml`을 푸시할 수 없다(403)** — 12-1의 코드 변경분은 전부 PC 작업자 몫이다.

### 12-1. [P0] `snapshot.yml` 장중 크론이 실제로 하루 2~3회만 도는 문제 (2026-12-08 실측)

**실측(2026-12-08 22:30 KST · `gh run list --event schedule`)** — 선언은 하루 15회인데 실제는 2~3회다.

| 날짜(KST) | 선언된 실행 | 실제 `event=schedule` | 장중(09:00~15:30) |
|---|---|---|---|
| 12-04(목) | 15회 | 2건 — 22:45 · 23:40 | **0** |
| 12-05(금) | 15회 | **0건** | **0** |
| 12-06(토) | 0회 | 0건 | — |
| 12-07(월) | 15회 | 3건 — 12:47 · 16:49 · (12-08 04:03) | 1건(12:47) |
| 12-08(화) | 15회 | 2건 — 16:52 · 19:47 | **0** |

- 그 결과 **지금 라이브 `meta.json`의 `generated_at`은 `2026-12-08T19:47:41+09:00`(마감 15:30 이후)** 이다. 장중에 폰을 열면 전일 종가 기준 숫자를 보게 된다.
- 원인 후보: ① GitHub 무료 티어 스케줄은 부하 시 지연·누락(공식 문서 명시, 재시도 없음) ② cron 엔트리 3줄(하루 15회)이 서로 밀어낸다 ③ cron 요일 표기(UTC `0-4` = 일~목) ④ **NAS n8n 정각 `workflow_dispatch`도 실제로는 안 돌고 있다** — 최근 5일 `workflow_dispatch` 실행은 2건(12-05 23:09 · 12-06 01:40 KST)뿐이다.

**할 일(PC만 — Pickle은 워크플로 파일 403)**
1. **크론을 2줄로 줄이고, 장중 여부는 워크플로 안 게이트로 판단한다**(엔트리를 줄이면 GitHub가 덜 밀어낸다).
   ```yaml
   on:
     schedule:
       - cron: "7,37 22 * * 0-4"    # 07:07·07:37 KST 평일 아침(전일 미국장 반영)
       - cron: "7,37 0-6 * * 1-5"   # 09:07~15:37 KST 장중 30분 간격
     push:
       branches: [main]
       paths: ["watchlist.json", "sim_config.json"]
     workflow_dispatch:

   jobs:
     gate:
       runs-on: ubuntu-latest
       outputs:
         skip: ${{ steps.g.outputs.skip }}
       steps:
         - id: g
           run: |
             if [ "$GITHUB_EVENT_NAME" != "schedule" ]; then echo "skip=0" >> "$GITHUB_OUTPUT"; exit 0; fi
             hm=$(TZ=Asia/Seoul date +%H%M); h=$((10#${hm:0:2})); m=$((10#${hm:2:2})); t=$((h*60+m))
             if { [ $t -ge 445 ] && [ $t -le 475 ]; } || { [ $t -ge 540 ] && [ $t -le 930 ]; }; then
               echo "skip=0" >> "$GITHUB_OUTPUT"
             else
               echo "skip=1" >> "$GITHUB_OUTPUT"; echo "장외 $hm — 스냅샷 생략"
             fi
     snapshot:
       needs: gate
       if: needs.gate.outputs.skip == '0'
       # …기존 steps 그대로 (timeout-minutes: 15 유지)
   ```
   지연 실행이 장외 시각에 떠도 gate가 job을 통째로 건너뛰므로 커밋·AI 브리프(LLM 호출) 낭비가 없어진다.
2. **같은 커밋에서 §9.3의 마지막 한 줄을 끝낸다** — 백테스트 스텝 `--bars 90` → `--bars 180 --split 0.6`(검증 표본 108/72봉).
3. **정본 트리거는 NAS n8n으로 옮긴다**: n8n `Schedule Trigger(30분)` → IF(KST 09:00~15:30) → HTTP Request `POST https://api.github.com/repos/hyosungkwon/stock-platform/actions/workflows/snapshot.yml/dispatches` (`Authorization: Bearer <PAT>` · body `{"ref":"main"}`) → 204 확인. **NAS 세팅은 사용자 몫**이고 Pickle은 NAS에 접근하지 못한다. PC는 이 규격을 `ROADMAP_NAS_WEB.md` §7.4.2와 일치하게 문서에 남긴다.
4. **UI에 지연을 정직하게 표시**(작은 변경): `meta.generated_at`이 **장중 40분 초과**면 요약 탭 신선도 배지에 `장중 갱신 지연 N분`을, 마감 후면 `마감 후 갱신`을 띄운다(현재는 15:07/15:47 실행 전제).

**수용 기준** (2026-12-08 22:55 KST · PC 구현 완료 `a26d4e3` — 장중 크론 실측은 12-09~12-11 추적)
- [x] 워크플로 2줄 크론 + KST 장전/장중 `gate` job + `--bars 180 --split 0.6` 반영 완료 (`.github/workflows/snapshot.yml`)
- [x] UI 신선도 배지 정직화: 장중 40분 초과 시 `장중 갱신 지연 N분`, 마감 후 `마감 후 갱신` 표시 (`docs/js/utils.js`·`nav.js`·`market.js`)
- [ ] 워크플로 실행 요약에 `장외 HHMM — 스냅샷 생략`가 보이고 그 실행 소요 < 10초 (다음 장외 schedule 트리거에서 확인)
- [ ] 평일 장중 `meta.generated_at`이 40분 이내인 시간대가 하루 6회 이상(또는 같은 수의 NAS dispatch 실행 기록)
- [ ] 12-09~12-11 사흘 뒤 `gh run list --event schedule --limit 20`으로 위 표를 다시 채워 장중 실행 ≥ 6회/일 확인
- [ ] 3일 연속 안 되면 이 문서에 "무료 cron 미신뢰 → NAS dispatch 정본" 결론과 실제 실행 횟수를 **숫자로** 적는다(추정으로 넘어가지 않는다)

### 12-2. [P1] `npx impeccable detect`로 AI 티·접근성·모바일 문제 걷어내기

**무엇** — `impeccable`은 AI가 만든 UI의 상투 패턴(보라·파랑 그라디언트, 글자 그라디언트, 둥근 아이콘 타일, 카드 속 카드, 전부 가운데 정렬)과 품질·접근성 문제(대비 부족, 10px 본문, 좁은 패딩, 터치 타깃 44px 미만, 넘치는 글자)를 **결정적 62규칙**으로 잡는 CLI다. LLM 호출이 없어 사용량을 쓰지 않는다. Node **18.19+** 필요(`node --check`를 이미 쓰므로 충족).

**① baseline을 먼저 기록한다(코드 수정 전 — 이 숫자가 개선의 기준선이다)**
```bash
python -m http.server -d docs 8000          # 터미널 1 (유지)
npx impeccable detect docs/                                      # 소스(HTML+CSS+JS) 스캔
npx impeccable detect --viewport 390x844 http://localhost:8000   # 렌더된 모바일 화면
npx impeccable detect --viewport 1440x900 http://localhost:8000  # 렌더된 데스크톱
npx impeccable detect --json docs/ > baseline.json               # JSON 배열로 저장 — 규칙 id별 건수만 세면 된다
```
- 종료 코드: `0` 위반 없음 · `2` primary finding 있음 · `1` 스캔 실패(대상 못 열었음 — 이건 고쳐야 한다).
- **baseline 결과(규칙 id별 건수)를 이 문서에 붙인다.** 개선 후 같은 명령으로 다시 재서 줄어든 수치를 적는다.

**② 고칠 것(우선순위)** — 이미 있는 디자인 토큰(`docs/style.css` `:root` · 7단계 `--fs-*` · `--gap-*` · `--radius`)을 **그대로 쓰고 새 팔레트를 만들지 않는다**.
1. **넘침·가독성**: 390/360px에서 `scrollWidth == clientWidth`, 카드 안 숫자·종목명 잘림 0. 현재 눈에 띄는 후보: `--fs-10`/`--fs-11`(10~11px) 라벨의 최소 11px 상향, 표 셀 줄바꿈.
2. **로딩·빈 상태**: 관심·종목 상세·모의투자가 처음 열릴 때 스켈레톤 → 빈 상태 문구(`아직 거래 없음 — [모의 매수]로 시작`)까지 상태 3종(로딩/빈/오류)을 카드마다 맞춘다. `detail/<코드>.json` 지연 로딩 중 카드가 0으로 깜빡이지 않게 한다.
3. **터치·대비**: 하단 탭바·기간칩·토글 최소 44px, `--text-dim`(#64748b) on `--surface`(#111827) 같은 조합이 WCAG AA(4.5:1) 미달이면 `--text-muted`로 올린다.
4. **AI 티 제거**: `rgba(167,139,250,…)` 보라 그라디언트 카드(대략 `style.css:264`)와 글자 그라디언트가 잡히면 **브랜드 의도인지 판단해** 고치거나 예외로 남긴다. **증시 컨벤션 색(상승 빨강 `--up` / 하락 파랑 `--down`)은 의도된 선택이므로 예외로 등록**한다.
5. **모션**: `transition: all`·레이아웃 속성 전환·bounce 이징이 잡히면 `transform`/`opacity`로 바꾼다(모바일 스크롤 끊김 원인).

**③ 예외는 좁게 남긴다(디자인을 갈아엎지 않는다)**
```bash
npx impeccable ignores add-value overused-font Inter --reason "본문 시스템 폰트"
npx impeccable detect --report-unused-ignores docs/          # 더 이상 안 먹는 예외가 없는지 확인
```
- 규칙이 브랜드·도메인상 맞지 않으면 `--reason`에 이유를 적어 남긴다(이유 없는 전역 예외 금지). 새 디자인 시스템 문서(`DESIGN.md`)는 **이번에 만들지 않는다**.

**실측 baseline → 개선 후 (2026-12-08 PC 실측 · `npx impeccable detect`)**

| 대상 | Baseline (primary) | 규칙별 건수 (Baseline) | 개선 후 | Exit |
|---|---|---|---|---|
| `docs/` (소스) | **26** | `tiny-text`: 19, `undersized-ui-text`: 3, `low-contrast`: 2, `dark-glow`: 1, `side-tab`: 1 | **0** | `0` |
| `390x844` 요약(`#market`) | **13** | `undersized-ui-text`: 12, `low-contrast`: 1 | **0** | `0` |
| `1440x900` 요약(`#market`) | **6** | `undersized-ui-text`: 4, `line-length`: 1, `low-contrast`: 1 | **0** | `0` |
| `390x844` 관심(`#watch`) | **11** | `tiny-text`: 5, `dark-glow`: 4, `undersized-ui-text`: 1, `low-contrast`: 1 | **0** | `0` |
| `390x844` 종목(`#stocks`) | **7** | `undersized-ui-text`: 4, `low-contrast`: 3 | **0** | `0` |
| `390x844` 모의투자(`#sim`) | **5** | `tiny-text`: 2, `undersized-ui-text`: 1, `low-contrast`: 1, `nested-cards`: 1 | **0** | `0` |

- 주요 개선: `--text-dim` `#64748b` → `#8598b0`(WCAG AA ≥ 4.96:1) + placeholder 대비 확보, `--fs-10` 11px 하한 및 본문/힌트 12px 상향, `.ai-brief-card`/`.detail-ai-card` 보라 그라디언트 제거 및 `max-width: 72ch`, `.wl-gauge-marker`/`.range52-dot` zero-offset 글로우 제거, `.reasons-list li` `side-tab` 제거, `.pnl-split-item` 중첩 카드 평탄화, `transition: all`/레이아웃 속성 전환 제거, `#stock-detail.is-loading` 로딩 상태 + 빈 상태 문구 정리, `meta.files` 기반 optional fetch로 404 콘솔 에러 0 달성(예외 등록 0건).

**수용 기준** (2026-12-08 PC 완료)
- [x] `npx impeccable detect docs/` 재실행에서 primary finding **0** · exit code `0` (예외 0건)
- [x] `--viewport 390x844`·`1440x900` URL 스캔(요약·관심·종목·모의투자 전 탭) primary finding 0 · 390/360px 가로 넘침 0 · 콘솔 에러 0
- [x] 모의투자 탭: `localStorage` 내 모의투자 거래 0건일 때 빈 상태(`아직 거래 없음 — 위에서 종목·수량을 넣고 [현재가 매수]로 시작하세요.`) 확인, 종목 상세 지연 로딩 중 `#stock-detail.is-loading` 적용
- [x] 개선 전/후 스크린샷 3장(요약 · 관심 · 모의투자, 390px) 커밋 메시지에 경로 기록
- [x] `python -m pytest -q` **90 passed** · `python scripts/check_es_modules.py` PASS 유지

---

## 🙋 Phase 11 — 다중 사용자화(방식 A): 내 관심종목 · 내 모의투자 · 내 봇 · n8n JSON (2026-12-08 · ✅ Pickle 구현/배포)

> **PC Gemini는 다시 만들지 않는다.** 프론트엔드만 바뀌었고 파이썬·스냅샷·`watchlist.json` 스키마는 그대로다.

| 항목 | 구현 | 파일 |
|---|---|---|
| 내 관심종목 & 매수선(localStorage) | 관심 탭 `＋ 내 종목` 모달 · 200종목 검색 · 행별 1차/2차/보유 편집 · 최대 50 · 기본 시드는 `watchlist.json` 16종목 · `내 맞춤 목록 사용 중` 배지 + `기본 목록으로 초기화` | `docs/js/personal.js`, `docs/js/personal_core.js`, `docs/js/state.js`, `docs/index.html` |
| 내 모의투자(localStorage 계좌) | 모의투자 탭 `🏆 공식 자동` / `🙋 내 모의투자` 토글 · 시드 자유 설정(기본 1,000만) · 현재가 매수/매도 · 평가손익·수익률·보유·거래이력 · 공식 수익률과 차이(%p) 비교 · 수수료 0.015%·국내 거래세 0.20%·`usdkrw` 환산 | `docs/js/personal.js`, `docs/js/personal_core.js`, `docs/index.html`, `docs/style.css` |
| 내 텔레그램 봇 | `내 설정` 모달에서 토큰·Chat ID 저장(localStorage) · `테스트 알림 발송`(401/chat not found/403/429 원인별 한국어) | `docs/js/personal.js` |
| n8n JSON 내보내기 | 내 관심종목·매수선 + 토큰/Chat ID 주입 · 다운로드/클립보드 · 8노드(Schedule → 내 관심종목 → IF 국내 → 네이버 현재가 → 매수선 판정 → IF 알림 → 텔레그램) · 토큰 없으면 자리표시자 | `docs/js/personal_core.js`, `docs/n8n/n8n-personal-buyline-sample.json` |
| 백업/복원/초기화 | 관심종목 + 내 모의투자 + 봇 설정 JSON 내보내기·불러오기·전체 초기화 | `docs/js/personal.js` |
| 검증 | `tests/test_phase11_personal.py` 7건(node로 `personal_core.js` 실행 + index.html id 정합성 + 샘플 워크플로 구조) · 전체 **90 passed** · `ES MODULE CHECK PASSED (15 modules, cycles 0)` | `tests/` |

**주의(계약 불변)**
- 개인 데이터는 **브라우저 localStorage 전용**. `watchlist.json`·`sim.json`·`signals.json`에 개인 값이 추가되지 않는다(공개 저장소 L1 유지).
- 공식 모의투자(`sim.json`)와 서버 `watchlist.json` 커밋(PAT) 기능은 그대로다. 관리자 모달은 관심 탭 `고급: 서버`로 이름만 바꿨다.
- n8n 워크플로는 **국내 6자리 코드만** 판정한다(미국은 네이버 실시간 API 대상 아님). `meta.usCount`로 제외 수를 남긴다.

## 🌍 Phase 10 — 유니버스 확장(국내 101 + 미국 99 = 200종목) + 지연 로딩 분리 (2026-12-07 · ✅ Pickle 구현/배포)

> **적용 결과(실측 2026-12-07 01:32 KST)**: `universe.json`(200종목) · `signals.json` 175KB · `charts.json` 10KB 매니페스트 + `charts/<코드>.json` 200개 · `detail/<코드>.json` 200개 · `bt/<코드>.json` 200개 · `backtest_strategies.json` 59.2KB(지수 52종목) · `validate_snapshot.py` PASS · 테스트 83 passed.

### 10.1 유니버스 · 배치 수집
- `universe.json`이 **단일 기준(SSOT)**. `max_tickers`가 종목 수를 결정하고, `--max-tickers`(워크플로의 레거시 35)는 이 파일이 있으면 무시됩니다(로그: `유니버스 상한: universe.json(200종목) 우선 — 레거시 --max-tickers=35 무시`). 종목을 늘리려면 `universe.json`의 `tickers[]`에 `{symbol,name,sector}`를 추가하면 됩니다.
- `core/market.py: fetch_ohlcv_batch(tickers, period, chunk_size=40)` — 청크 배치 `yf.download` + 실패 시 단건 폴백 1회. **200종목 11.9초**.
- `build_all_snapshots` / `build_backtest_strategies` 모두 배치 수집으로 전환, `select_universe(..., universe_items=...)`로 universe.json 순서 사용.

### 10.2 데이터 분할(초기 로딩 절감)
| 파일 | 내용 | 크기(200종목) | 로딩 |
|---|---|---|---|
| `signals.json` | 목록 계약(점수·상태·가격·rsi·factors점수·daily압축·signals[0]) | 174.7KB | 첫 화면 |
| `detail/<코드>.json` | factors notes·근거 문장 전체·전체 스냅샷·relative_strength·entry_plan·weekly·macd·bb | 1.8KB/개 | 종목 열 때 |
| `charts.json` | 매니페스트(공유 dates + `{points,last}`) | 9.9KB | 첫 화면 |
| `charts/<코드>.json` | 1년 일봉 `{d,c}` | 3.9KB/개 | 종목 열 때 |
| `bt/<코드>.json` | 종목별 전략 백테스트 | 1.1KB/개 | 종목 열 때 |
| `backtest_strategies.json` | 우선순위 상위 52종목(추천선 일괄 적용 모달용) | 59.2KB | 첫 화면 |

- 프론트 지연 로딩: `docs/js/lazy.js` (`ensureTickerDetail`·`ensureChart`·`ensureBacktest`·`ensureChartsFor`). `renderStockDetail`은 async이며 로딩 후 state에 병합하므로 기존 렌더 함수는 그대로 동작합니다.
- **주의**: `signals.json`에서 `tf_agreement`·`macd`·`bb_*`·`weekly`·`entry_plan`·`relative_strength`·`factors.notes`·`daily.snapshot`(전체)·`signals`(2줄 이상)는 목록에 더 이상 없습니다. 새 소비자를 만들 때는 `detail/<코드>.json`을 함께 읽으세요. NAS n8n이 쓰는 키는 남겨 두었습니다(`docs/n8n/README.md` §4).

### 10.3 남은 PC 작업 (Pickle은 workflows 권한 403)
- `.github/workflows/snapshot.yml`의 백테스트 스텝을 `--bars 180 --split 0.6`으로 바꾸면 검증 표본이 2배가 됩니다(§9.3).
- ~~30분 주기 실행이 200종목으로도 1분 안팎인지 확인~~ → **실측 완료(2026-12-07 01:40 KST, workflow_dispatch run 47674416898, 전체 성공 3m37s)**:
  백테스트 스텝 15초 · 스냅샷 스텝 25초 · `signals.json` 185.6KB · `VALIDATION PASSED`. 나머지 시간(~2분 40초)은 Gemini AI 브리프 2개 스텝입니다(종목 수와 무관).
  저장소는 **public**이라 Actions 분은 무제한입니다.
- git 저장소 증가량: `docs/data`가 400여 개 작은 JSON으로 늘었습니다(2.8MB). 문제가 되면 `charts/`를 60종목만 발행하는 방식으로 줄일 수 있습니다.

## 🚀 Phase 9 — 실사용 안정화 · 모의투자 재가동 · 백테스트 고도화 (2026-12-07 신규)

> ### ✅ 2026-12-07 01:30 KST — Pickle이 직접 구현 완료한 범위 (PC Gemini는 다시 구현하지 말 것)
>
> | 항목 | 상태 | 구현 내용 |
> |---|---|---|
> | 9.3 백테스트 고도화 | **코드 완료** | `scripts/backtest_strategies.py`에 `--split`(0.6)·`train`/`test` 블록·`bench_pct`/`excess_pct`/`test_win_rate_pct`·`confidence` 고정 규칙(10↑ 보통·5~9 낮음·<5 표본 부족)·**60KB 상한** 추가. `docs/data/backtest_strategies.json` 재생성(35종목·39.9KB). 웹 백테스트 카드에 `🧪 검증 승률·지수 대비` 1줄 추가. 테스트 `tests/test_phase9_backtest.py` 7건 신규 |
> | 9.4 ES 모듈 점검 | **완료** | `scripts/check_es_modules.py` 신규(문법·순환 0·export 누락 0·index.html 자산 존재) + `tests/test_phase9_modules.py` 7건. 실행 결과 `ES MODULE CHECK PASSED (12 modules, cycles 0)` — `module=12`은 `app.js` 포함 수치다 |
> | 9.5 주문 안전장치 | **코드 완료 (n8n 재Import만 남음)** | 모달 사전 차단(`#ord-cap-warn`·`[가상 주문 접수]` 비활성)·거절 5종 코드→한국어 1줄 매핑(`ORDER_REJECT_REASONS`) 웹·`docs/n8n/n8n-sim-trade-alert.json`(`HTTP: Fetch sim_orders_log.json` + `Code: Diff Rejected Orders`) 모두 반영 완료. NAS n8n 재Import 후 동작 |
> | 9.6 알림·문서 | **완료** | `build_ai_brief.py`가 `ai_brief: skipped(already today)` / `generated` 한 줄 출력, README Phase 9 절·`docs/n8n/README.md` 계약(§Phase 8 변경분) 추가 |
> | 9.0 정기 실행 | **결론: 무료 cron 미신뢰** | 하루 15회 선언 → 실제 2~3회, 12-08 장중 0건. 대응은 **Phase 12-1**(워크플로 2줄 축소 + KST 게이트 + NAS dispatch 정본) |
> | 9.1 재가동 | **✅ 완료(12-08)** | 12-07 5종목 자동매수 → 12-08 삼성SDS +15.76% 익절 · 총자산 10,380,306원(+3.80%) · `sim_history` 3점 |
> | 9.2 DoD 3건 | **사용자 손 필요(3번은 완료)** | 텔레그램 `/매수`·웹 주문은 아직 안 넣어 `sim_orders.json` 0건 — 실제로 눌러야 검증된다 |
>
> **PC에서 남은 단 한 줄**: `.github/workflows/snapshot.yml`의 백테스트 스텝을
> `python scripts/backtest_strategies.py --bars 180 --split 0.6 ...` 로 바꾸면 검증 표본이 2배(108/72봉)가 됩니다(Pickle은 `workflows` 권한 403으로 수정 불가).

> **Phase 7·8 완료 후 상태(실측 2026-12-07 00:40 KST, `c0070a3`)**
>
> | 항목 | 실측값 | 근거 |
> |---|---|---|
> | 테스트 | **69 passed** (9개 파일) | `tests/` |
> | 프론트 | `docs/app.js` + `docs/js/*.js` **11개 ES 모듈**(constants·state·utils·nav·charts·ai·watchlist·orders·market·stocks·sim) | `docs/js/` |
> | `sim.json` | `2026-12-06T00:09:47+09:00` · **총자산 10,000,000원(+0.00%)** · 현금 10,000,000 · **보유 0종목 · 거래 0건** · `sim_version 2` · `queue{pending:0,filled_today:0,rejected_today:0}` | `docs/data/sim.json` |
> | `sim_history.json` | **points 1** (콜드 스타트 직후) | `docs/data/sim_history.json` |
> | `sim_config.json` | 저장소에 존재 · `max_order_krw 3,000,000` · `reset_token 2026-12-05T23:58:51+09:00` | 루트 |
> | `watchlist.json` | 16종목 · `updated_at 2026-12-05T23:58` · **`buy1`이 현재가보다 위인 종목 0건**(Phase 7의 14건 문제 해소) | 대조 계산 |
> | `backtest_strategies.json` | 35종목 · `2026-12-06T00:09:46+09:00` | `docs/data/` |
> | 정기 실행 | `event=schedule` 최근 실행 **12-04 22:45 · 23:40 KST 두 건뿐**(둘 다 장외 시각) · **12-05(금) 장중 09:07~14:37 실행 0건** | `gh run list --event schedule` |
> | 데이터 신선도 | `generated_at 2026-12-06T00:09`(금요일 마감 후 push 트리거) — 주말 공백은 설계상 정상, **월 07:37 첫 실행이 이번 주 첫 신선도 시험** | `docs/data/meta.json` |

### 9.0 [P0·확인만] 정기 실행이 실제로 도는지 — 장중 신선도 (✅ 2026-12-08 결론: **무료 cron 미신뢰** → 대응은 Phase 12-1)

**문제** — `snapshot.yml` cron은 선언상 KST 07:37 · 장중 09:07~14:37(30분) · 15:07/15:47인데, 최근 **`event=schedule` 실행은 12-04 22:45·23:40 KST 두 건**뿐이고 **금요일(12-05) 장중 실행은 0건**이었다. 그날 데이터는 23:58 KST `watchlist.json` push가 만든 것이다. 즉 **장중 자동 갱신이 실제로 안 돌고 있을 가능성**이 남아 있다.

**할 일(코드 변경 없음)**
1. 월요일 장 시작 후 확인:
   ```bash
   gh run list -R hyosungkwon/stock-platform --event schedule --limit 10
   curl -s https://hyosungkwon.github.io/stock-platform/data/meta.json | head -5   # generated_at 확인
   ```
2. 실행이 없으면 원인을 순서대로 좁힌다: ① 워크플로 `state=active` ② 저장소 60일 무활동 아님 ③ cron 요일 표기(현재 `0-4`=UTC 일~목) ④ 그래도 0건이면 **GitHub 무료 티어 스케줄 지연·누락**으로 판정.
3. 대응은 **PC/사용자 작업**이다: NAS n8n이 정각 `workflow_dispatch`(`§7.4.2` 규격, 204 확인)를 실제로 쏘고 있는지 사용자에게 확인을 요청한다. n8n이 꺼져 있으면 그게 금요일 공백의 원인이다.

**수용 기준**
- [ ] 월요일 07:37·09:07·09:37 중 최소 1건 `schedule` 실행, `meta.generated_at`이 당일로 갱신
- [ ] 장중 `generated_at`이 30분 이내로 유지(또는 NAS dispatch 실행 기록 존재)
- [ ] 둘 다 아니면 이 문서에 "무료 cron 미신뢰" 결론을 적고 사용자에게 NAS 트리거 점검을 요청한 기록을 남긴다

> ### ✅ 결론(2026-12-08 22:30 KST 실측) — **무료 cron은 미신뢰. 대응은 Phase 12-1로 넘겼다.**
> - 요일 표기·워크플로 `state`·60일 무활동은 **원인 아님**: 12-07(월)·12-08(화) 모두 `event=schedule` 실행이 있다(07:49Z·03:47Z·07:52Z·10:47Z).
> - 그러나 **횟수와 시각이 선언과 전혀 맞지 않는다** — 하루 15회 선언에 실제 2~3회, 12-05는 0건, 12-08 장중(09:00~15:30)은 0건. 12-08 16:52·19:47 KST처럼 마감 뒤에 몰려 돈다.
> - 즉 **"도는가"는 예(부분적으로), "장중 30분마다 도는가"는 아니오**다. 원인은 GitHub 무료 티어 스케줄의 지연·누락(cron 엔트리 3줄이 서로 밀어내는 것 포함)으로 판정했고, NAS dispatch도 실제로는 5일간 2건뿐이었다.
> - 대응: cron 2줄 축소 + KST 장중 게이트 워크플로 안으로(PC만 가능) · NAS n8n 30분 dispatch 정본화 · UI 신선도 40분 임계 표시 — **`Phase 12-1`**.
> - 9.1은 별개로 **되어 있었다** — 아래 참조.

### 9.1 [P0] 모의투자 재가동 검증 — 콜드 스타트 후 첫 체결 (**✅ 2026-12-08 완료**) 

> **실측 결과(12-08 19:47 스냅샷 · `docs/data/sim.json`)**
> - 12-07 01:31 자동매수 **5종목 체결**(삼성E&A 27주·JYP Ent. 37주·현대글로비스 8주·SBUX 12주·GILD 7주 · 전부 `ENTRY_SCORE` 종합 5~6점 · RR 1.2~5.1).
> - 12-08 16:52 **첫 익절**(삼성SDS 7주 · +15.76% · `EXIT_TAKE` · 순익 **258,105원** — 수수료 289·거래세 3,857 차감).
> - `sim_history` **3점**(12-06 10,000,000 → 12-07 10,227,938 → 12-08 **10,380,306원 · +3.80%**) · 항등식 검산: 실현 259,995 + 평가 120,311 = 380,306 = 총자산 − 원금 ✅
> - 즉 §9.1의 수용 기준 3건은 모두 충족됐고, **조건을 임의로 낮춘 적이 없다**(summary: 5점 이상·cold_start 경로만).
> - 남은 것: 9.2의 1·2(텔레그램·웹 주문 1건) — `sim_orders.json`이 아직 저장소에 생기지 않았다(= 실제 주문을 아직 안 넣었다는 뜻).

**왜** — Phase 8에서 `reset_token`으로 장부를 v2 콜드 스타트했다(0종목·1,000만원). 이후 **자동매수가 한 번도 체결되지 않았다**. 이게 안 되면 모의투자 탭 전체(자산 곡선·손익·게이지)가 빈 화면으로 남는다.

**할 일**
1. 월요일 장중 스냅샷 후 `sim.json`의 `positions`·`trades`가 생기는지 확인한다(`buy_score 5` · `cold_start_buy_score 1` 조건).
2. `sim_history.json` `points >= 2`(12-06·12-07)와 `실현 + 평가 = 합계` 검산을 확인한다.
3. 체결이 0건이면 **왜 0건인지**를 남긴다: 신호 점수 분포(`signals[].score`)가 threshold 미달인지, 현금/`max_positions` 제약인지, `cold_start_buy_score` 경로가 안 타는지. **조건을 임의로 낮추지 않는다**(사용자 결정 항목).

**수용 기준**
- [x] `positions` ≥ 1 또는 "0건인 이유"가 문서·커밋 메시지에 수치로 기록됨 — **5종목 · 7거래 · 1청산(12-08)**
- [x] `sim_history.points` ≥ 2 · 검증기 PASS — **3점**
- [ ] 매수 체결 시 `n8n-sim-trade-alert` 알림 1통(텔레그램) 확인 — **미확인**(엔진 체결은 확인, 텔레그램 수신은 사용자가 본인 폰에서 확인해야 한다)

### 9.2 [P0] Phase 7 DoD 잔여 3건 실사용 확인 (대부분 사용자 손이 필요)

| # | 항목 | 현재 | 필요한 사람 |
|---|---|---|---|
| 1 | 텔레그램 `/매수 005930 10` → `sim_orders.json` 적재 → 체결 | **미확인** (엔진·테스트는 완료) | **사용자**(n8n v9 Import·Active) |
| 2 | 웹 `[모의 매수]` → `sim_orders_log.json` `FILLED` 표시 | **미확인**(모달·409 재시도·폴링 구현됨) | 사용자(브라우저 PAT) |
| 3 | `[추천선 적용]` → `watchlist.json` `buy1` 갱신 | **완료** — 16종목 전부 `buy1 < 현재가`(2026-12-05 23:58 저장분) 확인 | — |

- 이 3건은 **PC Gemini가 코드로 더 할 일이 없다**. 사용자가 실제로 눌러야 검증되는 항목이므로, 실패 시의 증상(409·403·`INSUFFICIENT_CASH`·`ORDER_EXCEEDS_MAX`)을 로그·`sim_orders_log.json`에서 읽어 원인을 적는다.

### 9.3 [P1] 전략 백테스트 고도화 — 표본·검증 구간·벤치마크

**왜** — 지금은 최근 90거래일 고정 · 전략 2종 · 벤치마크 없음. 35종목 중 `trades < 3`인 종목이 많아 `confidence: "낮음"`이 붙고, "승률 75%"가 **표본 4건**인 경우가 있다(§7.3.2 예시 그대로). 사용자가 이 숫자로 매수선을 정하므로 표본·검증 구간이 곧 신뢰도다.

**할 일**
1. `scripts/backtest_strategies.py`에 옵션 2개 추가: `--bars 180`(성과 구간 확대) · `--split 0.6`(앞 60% 학습/뒤 40% 검증). 출력에 `train`/`test` 두 블록과 `test_win_rate_pct`를 넣는다(전체 승률만 보여 주면 과최적화를 못 본다).
2. **벤치마크**: 같은 구간 `KOSPI`(또는 종목 시장 지수) 수익률을 `bench_pct`로 함께 계산해 `excess_pct = avg_ret_pct - bench_pct`를 표시한다(상승장에서 아무거나 사도 이기는 문제 방지).
3. `confidence` 기준을 명시적으로 고정: `trades >= 10` 보통 · `5~9` 낮음 · `<5` 표본 부족(추천선 계산에는 쓰되 `recommended.confidence="낮음"`).
4. 미국 종목 포함 여부: `charts.json`이 종가만 있으므로 OHLCV 캐시(`cache/`)에서 가져온다 — 실패 종목은 `warnings`에 남기고 건너뛴다.
5. 파일 크기 상한 유지(`< 60KB`) — `train`/`test` 2블록이면 35종목 × 약 1.1KB ≈ 39KB, 여유 있음. 초과 시 상위 종목만 남기고 `truncated: true`.

**수용 기준** (2026-12-07 Pickle 구현 완료)
- [x] `--bars 180 --split 0.6` 실행 < 120초 · 결과 `< 60KB` · `validate_snapshot.py` PASS — 180봉 40.2KB·90봉 39.9KB, 소요 수 초
- [x] 모든 종목에 `bench_pct`·`excess_pct`·`test_win_rate_pct` 존재(없으면 `null`) — 35/35 `bench_pct` 채움
- [x] `confidence` 규칙이 테스트로 고정됨(`trades=4` → 표본 부족) — `tests/test_phase9_backtest.py`
- [x] 웹 백테스트 카드에 `검증 구간 승률`·`지수 대비` 1줄 추가(`.bt-test-line`)
- [x] **완료(PC)**: `snapshot.yml`의 `--bars 90` → `--bars 180 --split 0.6` 교체 (`a26d4e3`)

### 9.4 [P1] ES 모듈 분리 회귀 방지 — 자동 점검 추가

**왜** — Phase 8에서 4,900줄 IIFE를 11개 모듈로 쪼갰지만 **빌드 도구가 없어** 순환 참조·미정의 import가 런타임에야 드러난다(과거 `periodMonths is not defined` 사고와 같은 유형).

**할 일**
1. `scripts/check_es_modules.py` 신규: ① `docs/js/*.js` 11개 + `docs/app.js` 전부 `node --check` ② `import ... from './x.js'` 문을 파싱해 **참조 그래프 순환 0** ③ 각 모듈이 `export`한 이름과 다른 모듈이 `import`한 이름의 **불일치 0** ④ `index.html`이 참조하는 파일이 실제로 존재.
2. 이 스크립트를 검증 치트시트에 넣고, 커밋 전 필수로 만든다(`node --check docs/app.js` 단독으로는 모듈 그래프를 못 본다).
3. 390px 실측 1회: `#sim`·`#tab-watch`·`#stock-detail` 가로 넘침 0 · 콘솔 에러 0.

**수용 기준** (2026-12-07 Pickle 구현 완료)
- [x] `python scripts/check_es_modules.py` → `ES MODULE CHECK PASSED`(순환 0·미정의 0)
- [x] 일부러 `import { nope } from './utils.js'`를 넣으면 exit 1로 잡아낸다(자기 검증) — 실측 확인, 테스트 7건
- [ ] 390/360px 넘침 0 · 콘솔 0 — 푸시 후 라이브에서 재확인

### 9.5 [P1] 주문 안전장치 마감 — 상한·확인·로그

**현재** — `max_order_krw 3,000,000`이 `SIM_DEFAULTS`·`sim_config.json`·`core/orders.py`(427~438행)에 있고 `ORDER_EXCEEDS_MAX`로 거절 + 테스트 1건(`test_phase7_orders.py:467`)이 있다. 부족한 것은 **사용자 쪽 안내**다.

**할 일**
1. 웹 주문 모달: 예상 금액이 상한을 넘으면 `⚠️ 1회 주문 상한 3,000,000원 초과`를 미리 보여 주고 `[주문]`을 비활성화한다(눌러서 거절당하는 것보다 먼저 알려 준다). 상한 값은 `sim_config.json`에서 읽는다(하드코딩 금지).
2. 거절 사유 문구 통일: `INSUFFICIENT_CASH`·`QTY_EXCEEDS_POSITION`·`PRICE_OUT_OF_RANGE`·`ORDER_EXCEEDS_MAX`·`EXPIRED` 5종을 `sim_orders_log.json`에서 그대로 화면에 보여 준다(원문 유지 + 한국어 1줄).
3. (선택) 하루 주문 총액 상한은 **사용자 결정 없이 만들지 않는다**.

**수용 기준** (2026-12-07 Pickle: 웹 완료)
- [x] 3,000,000원 초과 주문이 UI에서 사전 차단되고, API로 우회해도 `ORDER_EXCEEDS_MAX`로 거절된다 — `#ord-cap-warn` + 버튼 비활성 + `submitSimOrder` 선검사
- [x] 거절 5종이 웹·텔레그램에서 같은 문구로 보인다 — 웹(`ORDER_REJECT_REASONS`) + `docs/n8n/n8n-sim-trade-alert.json`(`HTTP: Fetch sim_orders_log.json` + `Code: Diff Rejected Orders`) 반영 완료 (NAS n8n 재Import만 필요)

### 9.6 [P2] 알림·문서 정리

- `ai_brief.json`이 **하루 1회**만 갱신되는지 확인(스냅샷이 30분마다 돌아도 브리프는 1일 1회). 실행 요약에 `ai_brief: skipped(already today)`가 보이게.
- `README.md` Phase 9 절 추가 + 이 문서의 Phase 9 체크박스 갱신.
- `docs/n8n/README.md`에 "n8n은 큐에 넣기만 한다" 계약(§7.4.4)을 Phase 8 변경분(`sim_config.json` 저장·`reset_token`)까지 확장해 적는다.

---

## 🚀 Phase 7 — 주문 큐(텔레그램·웹) · 자산 곡선 · 전략 백테스트 · 안정화 (2026-12-05 · ✅ 완료)

> **사용자 요청 요지 (2026-12-05 11:19~11:44 KST, 원문)**
> - `챗봇기능 추가할수있는거 검토해서 넣어줘 한번에 나도 넣게`
> - `매수선은 너가해주는거아니었어?`
> - `챗봇에 대한 추후개발계획 및 관련하여 업무 및 시스템(나스인지 피씨인지 등등) 분배 대규모 업데이트 그에따른 웹페이지도 오늘은 주식위주`
> - `이거하고 너는 챗봇강화해줘` (= 웹·데이터는 PC Gemini, 챗봇은 Pickle·NAS가 맡는 분업)
>
> **이 라운드의 완료 정의(한 줄)**: 텔레그램에서 `/매수 005930 10` 이나 웹 버튼으로 넣은 주문이 **30분 안에(빠르면 1~2분)** `sim.json` 가상 장부에 수수료·세금까지 반영되어 체결되고, 폰에서 **자산 곡선·실현손익/평가손익·목표가/손절가 게이지**가 한 화면에 보이며, 종목마다 **눌림목 vs 돌파 백테스트 승률·MDD·손익비**와 **자동 계산된 1·2차 매수선**이 뜨고, `watchlist.json`·`signals.json`·`sim.json` 스키마는 **한 글자도 깨지지 않아** NAS n8n 3개 워크플로가 그대로 돈다.

### 7.0 지금 상태 실측 (기준 커밋 `552b4ee`)

| # | 항목 | 실측값 | 근거 |
|---|---|---|---|
| 1 | 테스트 | **46 passed** (25.6s) | `python -m pytest -q` |
| 2 | `sim.json` | `2026-12-04T23:41:01+09:00` · 총자산 **9,873,729원(-1.26%)** · 현금 1,868,761 · 주식 8,004,968 · 보유 5종목 · 거래 5건 · `equity_curve` **1점** | `docs/data/sim.json` |
| 3 | 모의투자 엔진 | `core/snapshot.py::_update_virtual_sim` (492~780행) · `SIM_VERSION=2` · 수수료 `buy 1.5bps`·`sell 1.5bps`·`tax_kr 20bps`(=`SIM_DEFAULTS`, 50~69행) | 코드 |
| 4 | 주문 입력 경로 | **없음.** 텔레그램은 조회 전용(`/help`·`/list`·`/sim`·`/market`), 웹은 `watchlist.json`만 쓸 수 있다 | `docs/app.js:10~12`, v5 챗봇 |
| 5 | 웹이 GitHub에 쓰는 코드 | `GH_PAT_KEY="stock_platform_gh_pat_v1"` · `GH_WL_API` · `GH_DISPATCH_API` · `saveWatchlistToGithub()`(3326행, 409 복구) · `dispatchSnapshotWorkflow()`(3398행) | `docs/app.js` |
| 6 | 자산 곡선 | `sim.equity_curve`(≤180점, 날짜당 1점) + Chart.js 라인 1개(`renderSimCharts` 1934행). **실현/평가 분리 없음, 일별 이력은 `sim.json` 안에만** | `docs/app.js:1934~2042` |
| 7 | 종목별 전략 백테스트 | **없음.** 있는 것은 `docs/backtest/latest.json`(포트폴리오 단위 `mf_v1` 1회 실행, `2026-12-04T14:02:40`)과 **브라우저 로컬** 백테스트(`runLocalBacktest` 2318행)뿐 | 파일 목록 |
| 8 | 추천 매수선 | **없음.** `watchlist.json`의 `buy1`/`buy2`는 사람이 넣은 값이고, **16종목 중 14종목의 `buy1`이 현재가보다 위**에 있다(예: SK하이닉스 현재 1,253,000 / buy1 1,337,000 = +6.7%). n8n v5의 `price <= buy1` 조건이 사실상 상시 참 → 알림이 무의미해진 상태 | 아래 §7.3.3 표 |
| 9 | `utils/llm.py` 기본 모델 | **이미 `gemini-3.6-flash`**(30행). 남은 구값은 문서 3곳뿐: `.env.example:14` · `ROADMAP_NAS_WEB.md:504` · `hub/README.md:14` | grep |
| 10 | `snapshot.yml` 정기 실행 | workflow id `439894573` `state=active` · cron 3줄(07:37 / 09:07~14:37 / 15:07·15:47 KST) · **`event=schedule` 실행이 처음 관측됨**: `2026-12-04T13:45:46Z`·`14:40:41Z`(= KST 22:45·23:40) 둘 다 `success`, 실행시간 36·51초. **선언 시각과 최대 수 시간 어긋남** | `gh run list` |
| 11 | `charts.json` | 종목당 `{d:[252], c:[252]}` **종가만** (OHLCV 없음) — 브라우저 백테스트는 종가 기준으로만 가능 | 파일 구조 |
| 12 | 검증기 | `scripts/validate_snapshot.py` — `docs/data/*.json` **파일당 200KB** 상한 · `FORBIDDEN_L2_KEYS`(cash·total_krw·value_krw·quantity…) · `WATCHLIST_FORBIDDEN_KEYS` · 필수 5파일 | 코드 |

**이번 라운드가 만드는 새 파일**

| 파일 | 성격 | 소비자 |
|---|---|---|
| `sim_orders.json` (저장소 **루트**) | 주문 큐(입력) — n8n·웹이 쓰고 Actions가 `processed` 마킹 | `core/orders.py`, 챗봇 v9, 웹 |
| `docs/data/sim_orders_log.json` | 주문 결과 로그(생성물, 최근 20건 + 처리 id) | 웹 |
| `docs/data/sim_history.json` | 일별 총자산·실현/평가손익(생성물, ≤250점) | 웹 |
| `docs/data/backtest_strategies.json` | 종목별 전략 2종 백테스트 + 추천 매수선(생성물) | 웹 |
| `core/orders.py` · `scripts/validate_orders.py` · `scripts/backtest_strategies.py` | 코드 | Actions·테스트 |
| `tests/test_phase7_orders.py` · `tests/test_phase7_backtest.py` | 테스트 | CI |

**절대 손대지 않는 것**: `.github/workflows/*.yml`은 **PC에서만** 푸시된다(Pickle 쪽 GitHub App 권한 403). 위 표의 생성물은 **손으로 편집 금지** — 반드시 `scripts/`가 만든다.

---

### 7.1 [P0] 단일 데이터 원천(SSOT) & 텔레그램 `/매수`·`/매도` 주문 큐

**목표**: 사람이 주문하는 곳은 **텔레그램과 웹 두 곳**, 장부를 고치는 곳은 **Actions 한 곳**. 주문은 큐에 쌓이고 스냅샷이 정산한다. 이 구조가 되면 챗봇·웹·알림이 모두 같은 `sim.json`을 본다.

#### 7.1.1 왜 `sim_orders.json` 이 **저장소 루트**인가 (경로 규칙)

이 저장소의 경로 규칙은 이미 정해져 있다:

| 위치 | 규칙 | 예 |
|---|---|---|
| 저장소 루트 | **사람·외부가 쓰는 입력**. 스키마가 단순하고, 스냅샷이 읽기만 하거나 마킹만 한다 | `watchlist.json` · `sim_config.json` |
| `docs/data/` | **스크립트만 만드는 생성물**. 검증기(200KB·L2) 통과 필수 | `signals.json` · `sim.json` |
| `docs/backtest/` | 검증 대상 외 산출물 | `latest.json` |

→ 주문 큐는 **입력**이므로 **루트 `sim_orders.json`** 이다. `docs/data/sim_orders.json` 으로 두면 ① 손으로 쓰는 파일이 검증기 통과 대상이 되고 ② Actions의 `git add docs/data` 와 n8n 커밋이 같은 폴더에서 충돌한다. **`data/sim_orders.json`(파이썬 패키지 `data/`)도 금지** — `data/` 는 레거시 Streamlit 모듈 폴더다.

#### 7.1.2 스키마 (그대로 구현)

```json
{
  "schema": 1,
  "updated_at": "2026-12-05T11:39:58+09:00",
  "orders": [
    {
      "id": "tg-1764902398123-a4f1",
      "ts": "2026-12-05T11:39:58+09:00",
      "action": "BUY",
      "code": "005930",
      "name": "삼성전자",
      "qty": 10,
      "price": 188000,
      "source": "telegram",
      "note": "",
      "processed": false
    }
  ]
}
```

| 필드 | 타입 | 필수 | 규칙 |
|---|---|---|---|
| `id` | string | O | `^[A-Za-z0-9_-]{8,40}$` · 전체에서 유일. 텔레그램은 `tg-<epoch_ms>-<rand4>`, 웹은 `web-<epoch_ms>-<rand4>` |
| `ts` | string | O | ISO8601. 미래 5분 초과 금지(`BAD_TS`). 표기는 `+09:00` 권장 |
| `action` | string | O | `"BUY"` \| `"SELL"` (그 외 `BAD_ACTION`) |
| `code` | string | O | 국내 6자리(`005930`) 또는 미국 티커(`NVDA`). 엔진이 `core.market.resolve_ticker()` 로 `005930.KS`/`NVDA` 정규화. 실패 시 `UNKNOWN_CODE` |
| `name` | string | X | 없으면 `get_stock_name(ticker)` 로 채운다 |
| `qty` | int | O | 정수 ≥ 0. **`0` 은 매도 전량**만 허용(BUY의 0은 `QTY_INVALID`) |
| `price` | number \| null | O | `null` = **시장가**(스냅샷 현재가로 즉시 체결) · 숫자 = **지정가** |
| `source` | string | O | `"telegram"` \| `"web"` (그 외 `BAD_SOURCE`) |
| `note` | string | X | 40자 이내 자유 메모(UI 표시용) |
| `processed` | bool | O | 초기 `false`. Actions가 정산 후 `true`로 바꾼다 |
| `processed_at` | string | X | 정산 시각(Actions가 기록) |
| `fill` | object | X | 체결 시 `{price, qty, amount_krw, fee_krw, tax_krw, net_pnl_krw}` |
| `reject` | object | X | 거절 시 `{reason_code, message}` |

- 파일 운영 규칙: `orders` 는 **최대 200건**. 넘치면 `processed==true` 인 것부터 오래된 순으로 자른다(미처리 주문은 절대 자르지 않는다).
- **최상위 키 이름·타입을 바꾸지 않는다.** 앱이 파싱 실패하면 파일 전체를 무시하고 이전 장부를 유지한다(안전 우선).

#### 7.1.3 `core/orders.py` — 정산 엔진 명세

```python
# core/orders.py (신규)
ORDER_SCHEMA = 1
MAX_ORDERS = 200
PRICE_GUARD_PCT = 15.0        # 지정가가 현재가 대비 ±15% 밖이면 거절
LIMIT_TTL_HOURS = 24          # 지정가 미체결은 24시간 뒤 만료

class OrderError(Exception):
    def __init__(self, code: str, message: str): ...

def normalize_order(raw: dict) -> dict: ...          # 검증 + ticker 정규화 (실패 시 OrderError)
def split_pending(orders: list[dict], processed_ids: set[str]) -> tuple[list, list, list]:
    """반환: (적용 후보, 이미 로그에 있어 재적용 금지인데 processed=false인 것, 만료 후보)"""
def apply_manual_orders(
    *,
    orders: list[dict],              # normalize 전 원본
    processed_ids: set[str],         # docs/data/sim_orders_log.json 의 처리 id
    sim_cash: float,
    positions: list[dict],
    trades: list[dict],
    price_map: dict[str, float],     # ticker -> 현재가(현지통화)
    usdkrw: float,
    cfg: dict,                       # _merge_sim_config 결과 (fee_policy 포함)
    generated_at: str,
) -> dict:
    """반환 {
        "sim_cash_krw": float, "positions": [...], "trades": [...],
        "orders": [...],                     # 마킹·fill·reject 반영본
        "applied": [...], "rejected": [...], # 로그용
        "ids_marked": [...],                 # processed=true 로 바뀐 id
    }"""
```

**체결 규칙 (순서대로)**

1. `processed is True` → 건너뛴다(로그에 남기지 않음).
2. `id in processed_ids` → **재적용 금지**. `processed`만 `true`로 정리하고 넘어간다(커밋 실패로 마킹이 유실됐을 때 자가 치유).
3. `resolve_ticker(code)` 실패 → `reject{UNKNOWN_CODE}`.
4. 가격 결정: `unit = price if price else current` (현지통화). `unit <= 0` → `NO_PRICE`.
5. 지정가 가드: `price` 가 있고 `|price/current - 1| > 0.15` → `reject{PRICE_OUT_OF_RANGE, "현재가 188,800원 대비 15% 밖(158,000원)"}`. (오타·자릿수 실수 방지)
6. **BUY**
   - 지정가인데 `current > price` → **미체결 대기**(마킹하지 않고 그대로 둔다). `ts` + `LIMIT_TTL_HOURS` 초과면 `reject{EXPIRED}`.
   - 체결가 `fill_price = min(price, current)` (지정가 이하에서만 산다).
   - `unit_krw = to_krw(fill_price, currency, usdkrw)` · `qty = raw.qty` (BUY의 0은 이미 거절)
   - `amount_krw = round(qty * unit_krw)` · `fee = int(amount_krw * buy_bps / 10000)`
   - `amount_krw + fee > sim_cash` → `reject{INSUFFICIENT_CASH, "필요 1,882,000원 / 가용 1,868,761원"}`
   - 보유 중이면 **평단 가중평균**으로 합산: `new_avg = (old_avg*old_shares + fill_price*qty) / (old_shares+qty)`, `entry_fee_krw += fee`, `entry_date` 는 **최초 진입일 유지**, `peak_price = max(old, fill_price)`.
   - 신규면 `positions.append({...})` — 키는 기존 자동매수와 **완전히 동일하게**(`ticker, code, name, market, currency, shares, avg_price, current_price, peak_price, entry_fee_krw, entry_date`).
   - `trades.insert(0, {...})`: `action="BUY"`, `reason_code="MANUAL_BUY"`, `reason="텔레그램 주문 · 지정가 188,000원"` / `"웹 주문 · 시장가"`, `signal=_trade_signal_snapshot(sig)`, `fee_krw=fee`, `tax_krw=0`, `net_pnl_krw=None`, `hold_days=None`, **`order_id=raw.id`**, **`order_source=raw.source`**.
   - `max_positions`·`buy_score`는 **무시한다**(사용자가 직접 누른 주문이 자동 규칙보다 우선). 대신 현금은 절대 초과하지 않는다.
7. **SELL**
   - 보유 없음 → `reject{NO_POSITION}`. `qty == 0` → 전량(`shares`). `qty > shares` → `reject{QTY_EXCEEDS_POSITION, "보유 20주 / 주문 30주"}`.
   - 지정가인데 `current < price` → 미체결 대기(TTL 동일). 체결가 `fill_price = max(price, current)`.
   - `proceeds_krw = to_krw(qty*fill_price)` · `sell_fee = int(proceeds_krw*sell_bps/1e4)` · `tax = int(proceeds_krw*tax_bps/1e4)` (국내 `tax_bps_kr=20`, 미국 `tax_bps_us=0`)
   - `basis_krw = to_krw(qty*avg_price)` · `entry_fee_part = int(entry_fee_krw * qty/shares)` · `net_pnl_krw = round(proceeds) - round(basis) - entry_fee_part - sell_fee - tax`
   - `sim_cash += proceeds - sell_fee - tax` · 잔여 `shares` 0이면 포지션 제거, 아니면 `shares -= qty`, `entry_fee_krw -= entry_fee_part`
   - `trades.insert(0, {...})`: `reason_code="MANUAL_SELL"`, `reason="텔레그램 주문 · 전량 매도"` 등, `net_pnl_krw`·`hold_days` 계산 포함, `order_id`·`order_source` 동일.
8. 반영한 주문은 `processed=true`, `processed_at=generated_at`, `fill={...}` / 거절은 `processed=true`, `reject={...}`.
9. `trades` 는 기존과 같이 60건으로 자르고, `orders` 는 200건 규칙으로 자른다.

**배선 순서 (중요)** — `_update_virtual_sim` 안에서 **① 기존 포지션 자동 매도 점검 → ② `apply_manual_orders` → ③ 신규 자동 매수** 순서로 넣는다.
- ①이 먼저인 이유: 손절·익절은 보호 장치라서 사용자가 주문한 날에도 먼저 작동해야 한다.
- ②가 ③보다 먼저인 이유: 사용자가 방금 산 종목을 같은 틱에서 자동매수가 중복 편입하지 못하게 하고, `held_tickers`·`max_positions` 계산에 반영하기 위해서다.
- 첫 실행(`prev_sim is None`/`reset_token` 변경)에서도 **주문은 적용한다**(콜드 스타트 직후 사용자가 넣은 주문이 사라지면 안 된다). 단 `reset_triggered` 틱의 자동매수는 지금처럼 건너뛴다.

#### 7.1.4 파이프라인 배선 (`core/snapshot.py` · `scripts/build_snapshot.py`)

- `build_all_snapshots(..., orders_path: str | Path = "sim_orders.json")` 파라미터 추가 → **반환값을 `tuple[dict, Optional[dict]]`** 로 바꾼다(`payloads, orders_doc`). 호출부는 `scripts/build_snapshot.py` 한 곳뿐이므로 안전(테스트는 `_update_virtual_sim` 을 직접 부른다).
- `scripts/build_snapshot.py`:
  - 인자 추가: `--orders sim_orders.json`(기본) · `--no-orders`(테스트·비상용)
  - `orders_doc` 이 있으면 **루트에 원자적 쓰기**(`_write_json_atomic` 재사용, `indent=2`)
  - `meta.json` 의 `files` 에 `"sim_history.json" · "backtest_strategies.json" · "sim_orders_log.json"` 추가는 **생성되는 경우에만**
- `docs/data/sim_orders_log.json` (생성물):
```json
{"schema":1,"generated_at":"2026-12-05T12:07:11+09:00",
 "processed_ids":["tg-1764902398123-a4f1"],
 "results":[{"id":"tg-1764902398123-a4f1","ts":"2026-12-05T11:39:58+09:00","action":"BUY","code":"005930","name":"삼성전자","qty":10,"status":"FILLED","fill_price":188000,"amount_krw":1880000,"fee_krw":282,"net_pnl_krw":null,"message":"체결"}, ...]}
```
  - `results` **최근 20건**(최신 먼저), `processed_ids` **최근 200개**. 이전 로그를 읽어 누적하고, 같은 `id` 면 갱신.
  - 이 파일은 **웹이 읽는 공개 사본**이다. 큐 원본(루트)은 Pages로 서빙되지 않으므로 웹은 이 로그로 "체결/거절/대기"를 표시한다.
- `sim.json` 은 **키 추가만**: `"queue": {"pending": 1, "filled_today": 2, "rejected_today": 1}`. 기존 키·타입·의미 변경 금지(§7.4.4).

#### 7.1.5 `.github/workflows/snapshot.yml` 변경 — **PC에서만** (Pickle은 403)

```yaml
      - name: Build public JSON snapshots
        run: python scripts/build_snapshot.py --out docs/data --max-tickers 35 --no-cache --orders sim_orders.json

      - name: Validate orders queue
        run: python scripts/validate_orders.py --path sim_orders.json
      # ↑ 주문 큐가 없거나 0건이면 exit 0 (경고만)
```

```yaml
      - name: Commit if changed
        run: |
          git config user.name  "github-actions[bot]"
          git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
          git add docs/data sim_orders.json
          if git diff --quiet --cached; then echo "no change"; exit 0; fi
          git commit -m "chore(snapshot): $(date -u +%FT%TZ)"
          for i in 1 2 3; do
            if git pull --rebase --autostash && git push; then echo "pushed"; exit 0; fi
            echo "push retry $i"; git rebase --abort || true; sleep $((i*5))
          done
          echo "::warning::push failed after retries (다음 실행에서 재시도)"
```

**`on.push.paths` 에 `sim_orders.json` 을 넣지 않는다** — 이유를 지켜야 한다:
- 넣으면 Actions가 `sim_orders.json`(`processed` 마킹)을 커밋할 때 **push 트리거가 다시 걸려 무한 2중 실행**이 된다(`paths`/`paths-ignore`는 동시에 못 쓰므로 `[skip ci]` 로는 Pages 배포까지 막힌다).
- 대신 **n8n이 주문을 쓴 직후 `workflow_dispatch`를 한 번 쏜다**(§7.4.2). 이러면 1~2분 안에 체결되고, 실패해도 30분 cron이 회수한다.
- `watchlist.json` 저장은 지금처럼 `push` 트리거가 그대로 처리한다(변경 없음).

> 큐 파일은 웹에서도 쓰므로 **동시 쓰기 경합**이 생길 수 있다. 그래서 ① 마킹 유실을 막는 `processed_ids` 로그(7.1.3-2) ② push 재시도 루프 ③ 미처리 주문은 자르지 않는 규칙을 함께 넣는다. 이 3중 방어가 없으면 "같은 주문이 두 번 체결"되어 장부가 망가진다.

#### 7.1.6 텔레그램 입력 규격 (챗봇 v9이 보내는 형식 — 계약)

| 명령 | 의미 | 예 |
|---|---|---|
| `/매수 <코드> <수량>` | 시장가 매수 | `/매수 005930 10` |
| `/매수 <코드> <수량> <가격>` | 지정가 매수 | `/매수 005930 10 188000` |
| `/매도 <코드> <수량>` | 시장가 매도 (0=전량) | `/매도 005930 0` |
| `/매도 <코드> <수량> <가격>` | 지정가 매도 | `/매도 005930 5 195000` |
| `/주문` 또는 `/orders` | 최근 주문 5건 상태 | — |

- 별칭 허용: `/buy`·`/sell`, 숫자에 `,`·`주`·`원`이 붙어도 파싱(정규식 `[0-9][0-9,]*`에서 콤마 제거).
- **응답 문구 규격**(그대로 쓰지 말고 이 정보를 포함할 것):
  - 접수: `🧾 주문 접수 · 매수 삼성전자 10주 · 시장가(현재 188,800원) · 다음 스냅샷에서 체결됩니다 (가상 장부, 실계좌 아님)`
  - 지정가 대기: `🧾 접수 · 삼성전자 10주 지정가 188,000원 · 현재가가 내려오면 24시간 안에 체결`
  - 거절: `⚠️ 거절 · 잔고 부족 (필요 1,882,000원 / 가용 1,868,761원)` / `보유 20주뿐입니다` / `현재가 대비 15% 밖입니다`
  - 체결 통보는 기존 `n8n-sim-trade-alert.json` 이 `sim.json` `trades[]` diff 로 이미 보낸다 → **v9은 접수·거절만** 보낸다(중복 금지).
- **보안**: 반드시 `chatId === "1031249832"`(Stock_K 1:1)만 받는다. 공개 저장소라 큐 파일은 누구나 읽지만 쓰기는 PAT가 필요하고, 봇은 **주인 외 주문을 거절**해야 한다. `/매수` 처리 후 저장소에는 **가상 장부만** 남는다(실제 계좌·수량 아님을 응답에 명시).

#### 7.1.7 웹에서 주문 넣기 (기존 PAT 재사용)

`docs/app.js` 상수 추가(10~12행 근처):

```js
const GH_ORDERS_PATH = "sim_orders.json";
const GH_ORDERS_API  = `https://api.github.com/repos/${GH_REPO}/contents/${GH_ORDERS_PATH}`;
const GH_ORDERS_LOG  = "data/sim_orders_log.json";
```

`async function submitSimOrder({ action, code, name, qty, price, note })` — `saveWatchlistToGithub()`(3326행) 패턴 그대로:

1. `getStoredPat()` 없으면 → 안내 + `[PAT 넣기]` 모달 재사용(`openGeminiKeyModal` 아님, `openWatchlistModal` 의 PAT 연결부 재사용).
2. `GET GH_ORDERS_API?ref=main` → `sha` + `JSON.parse(decodeB64Utf8(content))`. 404면 새 문서 `{schema:1, updated_at, orders:[]}` 로 시작(sha 없이 PUT).
3. `orders.push({id:`web-${Date.now()}-${rand4}`, ts: nowKstIso(), action, code, name, qty, price: price||null, source:"web", note, processed:false})` → 200건 규칙 적용.
4. `PUT` (message `feat(orders): web ${action} ${code} x${qty}`) → **409면 sha 재조회 후 1회 재시도**(그래도 409면 "잠시 뒤 다시").
5. 성공 → `⏳ 접수됨 · 약 1~2분 뒤 체결` + `dispatchSnapshotWorkflow()` 호출(403이면 "최대 30분 뒤 체결") → `startSnapshotSyncPolling()` 대신 `pollOrderResult(id)`(20초 간격 6회, `data/sim_orders_log.json` 에서 해당 id의 `FILLED/REJECTED` 확인).
6. 주문 버튼 위치: **모의투자 탭 → 보유 종목 행 우측 ⋯ 메뉴**와 **종목 상세의 `[모의 매수]`** 두 곳. 모달 안에 `수량`(숫자, 기본 = 1회 매수 예산/현재가 내림) · `가격`(비우면 시장가) · `예상 금액·수수료` 1줄 미리보기.
7. **실제 매수로 오해하지 않게** 모달 상단에 항상 `가상 모의투자 · 실제 계좌와 무관` 배너.

#### 7.1.8 테스트 (`tests/test_phase7_orders.py`) — 아래 케이스를 전부 만든다

| # | 테스트 | 기대 |
|---|---|---|
| 1 | `test_market_buy_fee_and_cash` | 시장가 10주 · 현재 188,800 → `amount 1,888,000`, `fee 283`, cash 정확, `reason_code=MANUAL_BUY` |
| 2 | `test_buy_merges_position_weighted_avg` | 보유 10주@180,000 + 10주@190,000 → `shares 20`, `avg 185,000`, `entry_fee_krw` 합산, `entry_date` 최초 유지 |
| 3 | `test_sell_partial_and_all` | 20주 중 5주 매도 → 잔여 15주, 세금 20bps·수수료 1.5bps 반영 `net_pnl_krw` 정확 / `qty=0` → 전량·포지션 제거 |
| 4 | `test_insufficient_cash_rejected` | 현금 100만·주문 2,000만 → `INSUFFICIENT_CASH`, 장부 불변 |
| 5 | `test_no_position_and_qty_exceeds` | `NO_POSITION` / `QTY_EXCEEDS_POSITION` |
| 6 | `test_price_out_of_range` | 현재가 +20% 지정가 → `PRICE_OUT_OF_RANGE` |
| 7 | `test_limit_waits_then_expires` | BUY 지정가가 현재가 아래 → 미체결·`processed=false` 유지, 24시간 뒤 `EXPIRED` |
| 8 | `test_limit_fills_at_favorable_price` | BUY 지정가 200,000 · 현재 188,800 → 체결가 **188,800**(불리한 가격으로 사지 않는다) |
| 9 | `test_processed_ids_guard_no_double_apply` | 같은 id를 두 번 넣어도 체결 1회, 두 번째는 `processed`만 정리 |
| 10 | `test_us_stock_krw_conversion` | NVDA 2주@467.65·usdkrw 1317.08 → `amount_krw` 반올림·미국 `tax 0` |
| 11 | `test_max_orders_trim_keeps_unprocessed` | 205건 → 200건, 미처리 우선 보존 |
| 12 | `test_bad_schema_ignored` | 최상위가 list/스키마 불일치 → 예외 없이 이전 장부 유지 |

`tests/test_phase7_backtest.py` 는 §7.3.6.

---

### 7.2 [P0] 모의투자·자산 곡선 고도화 (웹)

#### 7.2.1 `docs/data/sim_history.json` (생성물, ≤250점)

```json
{"schema":1,"generated_at":"2026-12-05T12:07:11+09:00",
 "initial_capital_krw":10000000,
 "points":[{"date":"2026-12-05","sim_total_krw":9873729,"return_pct":-1.26,
            "realized_pnl_krw":-31200,"unrealized_pnl_krw":-95071,
            "sim_cash_krw":1868761,"sim_stock_krw":8004968,
            "positions":5,"closed_trades":1}]}
```

- **하루 1점**(같은 `date` 면 덮어쓴다) · **최근 250거래일** 유지 · 오래된 점부터 자른다.
- **손익 분해는 상태 없이 항등식으로 계산한다**(== 중요한 설계 이유):
  - `unrealized_pnl_krw = Σ(eval_krw − basis_krw − entry_fee_krw)` (열린 포지션, 매수 수수료 포함)
  - `realized_pnl_krw = (sim_total_krw − initial_capital_krw) − unrealized_pnl_krw`
  - 검산: 매도가 없으면 `total=−Σentry_fee`·`unrealized=−Σentry_fee` → `realized=0` ✔. 매도 후에는 `realized = 세후 실현손익` ✔.
  - `stats.realized_pnl_krw`(최근 60거래 창)와 값이 다를 수 있다 — 그건 **의도된 차이**다(창 밖 거래가 빠진다). 화면에는 항등식 값을 쓰고, 툴팁에 `(최근 60건 기준 +X원)`을 병기한다.
- 이 파일은 `docs/data/` 안에 있으므로 **검증기 규칙을 따라야 한다**: ① `_check_recursive` 의 `FORBIDDEN_L2_KEYS`(`cash`·`total_krw`·`value_krw`·`quantity`…)를 **키 이름으로 쓰지 않는다**(`sim_cash_krw` 처럼 `sim_` 접두사 유지) ② 200KB 이하(250점 × ~110B ≈ 27KB) ③ NaN 금지(`sanitize_json` 통과).
- 검증기 확장: `_validate_sim_history(doc, errors)` — `schema==1`·`points` list·각 점의 `date`(YYYY-MM-DD)·`sim_total_krw` 숫자·`date` 중복 없음·`len(points)<=250`.

#### 7.2.2 자산 곡선 차트 (`renderSimCharts` 1934~2042행 교체)

- **데이터 소스 우선순위**: `sim_history.points`(≥2점) → 없으면 `sim.equity_curve` → 그것도 1점이면 **카드 숨김 + 한 줄 안내**(현재 동작 유지, Phase 6 규칙).
- 라인 2개: `가상 총자산`(좌축, 원) · `초기 자본`(점선). 토글: `[수익률 보기]` 누르면 우축 % 로 전환(같은 데이터, `(v/initial−1)*100`).
- 기간 칩 `1M · 3M · 6M · 전체`(기본 `3M`, 점이 모자라면 자동으로 `전체`). 390px에서 칩은 한 줄, 캔버스 높이 **200px**, 터치 툴팁은 `mode:"index"`.
- **손익 분리 표시**: 곡선 아래 KPI 3분할 카드 — `실현손익`(색: +빨강/–파랑) · `평가손익` · `합계`. 각 카드에는 `합계 = 실현 + 평가` 검산이 보이게.
- 나머지 도우미: `renderSimStats`(1811행)의 `stats` 스트립에 `MDD`·`승률`·`평균보유일`은 그대로 두고, `실현손익(항등식)`을 1칸 추가.
- **390px 목표**: 모의투자 `요약` 패널 ≤ 1,300px(현재 1,900px대). 측정 스니펫은 §7.5.

#### 7.2.3 목표가·손절가 대비 위치 게이지

- **모의 보유 행**(`renderSimTab` 2043행의 `sim-pos-row`)에 **얇은 게이지 1줄**(높이 6px) 추가:
  - 기준: `sl = avg_price*(1+stop_loss_pct/100)`, `tp = avg_price*(1+take_profit_pct/100)` (설정값 `sim.strategy` 에서 읽는다 — 하드코딩 금지)
  - `pos = clamp((cur − sl)/(tp − sl), 0, 1)` · 마커: 현재가(흰 점) · 라벨 없이 색만(빨강=위험·회색=중립·초록=익절 근접), `title` 속성에 `손절 87,500 · 현재 87,200 · 목표 100,625 (위치 0/100)`.
- **종목 상세**(`#stock-detail`): `holding` 이면 같은 게이지 + `목표가까지 +X% / 손절까지 −Y%` 2숫자. 비보유면 **`buy1·buy2` 대비 위치** 게이지(`(cur−buy2)/(buy1−buy2)`).
- **감시 카드(`.wl-card`)에는 게이지를 되살리지 않는다** — Phase 6 §6.2의 중복 금지 규칙(카드 88px·숫자 6개)을 지킨다. 게이지는 **상세·모의보유 행**에만.

#### 7.2.4 목표가·손절가 슬라이더 (예상 손익 시뮬레이터, 순수 클라이언트)

종목 상세 하단 `#detail-sim-card`(모의 보유 또는 `[모의 매수]` 누른 뒤 표시):

| 입력 | 기본값 | 범위 |
|---|---|---|
| 수량 | `floor(1,800,000 / 현재가)` (1 이상) | 1 ~ 보유수량(매도) / `floor(cash/현재가)`(매수) |
| 목표가 슬라이더 | `avg*(1+tp_pct/100)` | 현재가 ±30% |
| 손절가 슬라이더 | `avg*(1+sl_pct/100)` | 현재가 ±30%, 목표가 아래로 강제 |

표시(계산식 고정):
- `예상 수익 = qty*(target − avg)*(1 − sell_bps/1e4 − tax_bps/1e4)` (원화, 반올림)
- `예상 손실 = qty*(stop − avg)*(1 − sell_bps/1e4 − tax_bps/1e4)`
- `손익비 R:R = (target−avg)/|avg−stop|` (소수 2자리)
- `ATR 대비 이동 = |target−avg| / ATR` (ATR은 `signals[].daily.snapshot.atr`, 없으면 `−`)
- 슬라이더는 **로컬만** 바꾼다(저장·커밋 없음). `[이 값으로 주문]` 을 눌렀을 때만 §7.1.7 API를 탄다.

---

### 7.3 [P1] 종목별 전략 백테스트 & 추천 매수선

#### 7.3.1 두 전략 정의 (그대로 구현 — 해석 금지)

공통: 일봉 · `core.market.fetch_ohlcv(t, period="1y", cache_dir="cache", ttl_sec=3600)` · 수수료 정책 `sim_config`/`SIM_DEFAULTS.fee_policy` 그대로 · 1회 1포지션(자본 100%) · 손절·목표는 **당일 저가/고가 터치 기준** 체결.

**A. 눌림목 매수 (pullback)**
- 진입 조건(모두 참, 당일 종가 기준):
  1. `MA20 > MA60` (상승 추세)
  2. 최근 3봉 중 `low <= MA20*1.01` (20일선 근처까지 눌림)
  3. 당일 `close >= MA20` (지지 후 반등)
  4. `35 <= RSI14 <= 60`
- 청산(먼저 닿는 것): `low <= entry*0.93`(손절 −7%) · `high >= entry*1.15`(목표 +15%) · 종가가 2봉 연속 `MA20` 아래 · 보유 20거래일 초과.

**B. 추세 돌파 (breakout)**
- 진입 조건(모두 참):
  1. `close > max(high[−20:−1])` (20일 신고가 돌파)
  2. `volume > 1.2 * MA20(volume)`
  3. `MA5 > MA20 > MA60` (정배열)
  4. `RSI14 < 78` (과열 추격 금지)
- 청산: A와 동일 규칙.

**성과 지표**(전략별): `trades` · `win_rate_pct` · `avg_ret_pct` · `avg_win_pct` · `avg_loss_pct` · `payoff`(평균이익/평균손실) · `profit_factor` · `expectancy_pct`(거래당 기대수익) · `mdd_pct`(단일 포지션 자산곡선) · `best_pct` · `worst_pct` · `avg_hold_days`. `trades < 3` 이면 `confidence="낮음"`(표본 부족을 화면에 명시).

#### 7.3.2 `scripts/backtest_strategies.py`

```bash
python scripts/backtest_strategies.py --out docs/data/backtest_strategies.json \
  --bars 90 --warmup 120 --max-tickers 35 --cache-dir cache
```
- 대상: `select_universe(load_watchlist(), max_tickers=35)` (스냅샷과 같은 유니버스 → 종목 불일치 없음)
- `--bars 90`: **마지막 90거래일만 성과 구간**, 그 전 `--warmup 120`봉은 지표 예열용(성과 계산에서 제외)
- 실패 종목은 건너뛰고 `warnings` 에 남긴다(전체 실패 시에만 exit 1, 파일은 쓰지 않는다 — 직전 파일 보존)
- 실행 시간 목표 **60초 이내**(OHLCV 캐시 사용)

**출력 스키마**

```json
{"schema":1,"generated_at":"2026-12-05T12:07:11+09:00",
 "window":{"bars":90,"from":"2026-07-25","to":"2026-12-04"},
 "fees":{"buy_bps":1.5,"sell_bps":1.5,"tax_bps_kr":20,"tax_bps_us":0},
 "strategy_defs":{"pullback":{"label":"눌림목 매수","rules":"MA20>MA60 · 20일선 눌림 후 반등 · RSI 35~60"},
                  "breakout":{"label":"추세 돌파","rules":"20일 신고가 + 거래량 1.2배 + 정배열"}},
 "tickers":{"000660.KS":{"code":"000660","name":"SK하이닉스","currency":"KRW","price":1253000,
   "atr_pct":4.6,
   "pullback":{"trades":4,"win_rate_pct":75.0,"avg_ret_pct":2.1,"payoff":1.8,"expectancy_pct":1.1,
               "mdd_pct":-6.2,"profit_factor":3.1,"avg_hold_days":6.5,"confidence":"보통"},
   "breakout":{"trades":2,"win_rate_pct":50.0,"avg_ret_pct":0.4,"payoff":1.2,"expectancy_pct":0.0,
               "mdd_pct":-9.1,"profit_factor":1.1,"avg_hold_days":9.0,"confidence":"낮음"},
   "better":"pullback",
   "recommended":{"buy1":1228000,"buy2":1165000,"tp_pct":6.9,"sl_pct":-4.6,
                  "basis":"20일선(1,163,080)과 ATR 4.6% 기반 · 눌림목 승률 75%(4건)",
                  "confidence":"보통"}}},
 "warnings":[]}
```

- 크기 예산: 35종목 × ~700B ≈ **25KB** (200KB 상한 여유). 넘으면 `tickers` 를 `select_universe` 순서 상위만 남기고 `truncated:true` 를 남긴다.
- 검증기 확장: `_validate_backtest_strategies` — `schema==1`·`window`·`tickers` dict·각 전략의 숫자 타입·`recommended.buy1 > recommended.buy2`.

#### 7.3.3 추천 매수선 산출 규칙 — **사람이 넣지 않는다**

> 사용자 지적(2026-12-05 11:33) `매수선은 너가해주는거아니었어?` 가 이 항목이다. 지금 `watchlist.json` 의 `buy1` 은 사람이 예전에 넣은 값이라 **16종목 중 14종목이 현재가보다 위**에 있고, 그러면 n8n의 `price <= buy1` 조건이 항상 참이 되어 알림이 무의미해진다(실측):

| 종목 | 현재가 | buy1 | 현재가 대비 |
|---|---|---|---|
| SK하이닉스 | 1,253,000 | 1,337,000 | **+6.7%** |
| 삼성전자 | 188,800 | 198,000 | **+4.9%** |
| HD현대일렉트릭 | 528,000 | 575,000 | **+8.9%** |
| 효성중공업 | 2,167,000 | 2,350,000 | **+8.4%** |
| 셀트리온 | 218,000 | 215,000 | −1.4% (정상) |
| 카카오 | 30,450 | 30,400 | −0.2% (정상) |
| …(16종목 중 **14종목이 위**) | | | |

**산출식**(`backtest_strategies.py` 안 `recommend_levels()`):

1. `atr_pct` = `signals[].daily.snapshot.atr / price * 100` (없으면 4.0)
2. `buy1_raw = min(price*0.98, MA20)` · 만약 `MA20 > price` (역배열) → `price*0.98`
3. `buy2_raw = min(buy1*0.97, max(60일 최저가, price*0.93))`
4. 호가 단위 반올림(**내림**): KRX 2023 개정 — `<2,000:1` / `<5,000:5` / `<20,000:10` / `<50,000:50` / `<200,000:100` / `<500,000:500` / `≥500,000:1,000` 원. 미국은 소수 2자리.
5. **불변식 검사**(테스트로 강제): `buy1 < price` · `buy2 < buy1` · `buy1/price >= 0.90`(너무 멀면 1차선이 무의미) → 위반 시 `buy1 = price*0.99` 하한으로 보정
6. `tp_pct = clamp(atr_pct*1.5, 3.0, 15.0)` · `sl_pct = -clamp(atr_pct*1.0, 2.0, 7.0)`
7. `basis`: 위 계산 근거 1줄(예: `20일선 1,163,080 · ATR 4.6% · 눌림목 승률 75%(4건)`)
8. `better`: `expectancy_pct` 가 높은 전략. 둘 다 `trades<3` 이면 `"none"` + `confidence="낮음"`

**반영 경로(중요)**: 스냅샷은 **`watchlist.json` 을 쓰지 않는다**(§7.4.4 계약). 대신
- `signals.json` 의 `watchlist[]` 항목에 **키 추가만**: `suggested_buy1` · `suggested_buy2` · `suggested_tp_pct` · `suggested_sl_pct` · `suggest_basis`
- 웹 감시 카드/상세에 `추천 1차 1,228,000 (현재가 −2.0%)` 를 보여 주고, **`[추천선 적용]` 버튼 → 확인 모달(전/후 diff) → 기존 `saveWatchlistToGithub()` 경로로 PUT**.
- `[전체 적용]` 은 16종목 한 번에(모달에 표 1개, 체크박스로 제외 선택). **사용자가 누르지 않으면 절대 쓰지 않는다.**
- 적용 후에는 `push` 트리거로 스냅샷이 돌고 n8n 알림 기준이 바뀐다 → 모달에 `적용하면 n8n 매수선 알림 기준이 바뀝니다` 경고를 넣는다.

#### 7.3.4 종목 상세 UI — 백테스트 카드

`#stock-detail` 의 MF 카드(`renderMultiFactorCard` 1239행) 바로 아래 `#detail-backtest-card`:

```
📊 전략 백테스트 (최근 90거래일 · 2026-07-25~12-04)
눌림목  승률 75% · 기대 +1.1%/건 · MDD −6.2% · 4건   [추천]
돌파    승률 50% · 기대  0.0%/건 · MDD −9.1% · 2건
────────────────────────────────────────
🎯 추천 매수선  1차 1,228,000 (−2.0%) · 2차 1,165,000 (−7.0%)
   목표 +6.9% / 손절 −4.6%  ·  근거: 20일선 1,163,080 · ATR 4.6%
   [추천선 적용]  [모의 매수]
```
- 데이터 없으면 카드 자체를 숨긴다(빈 카드 금지 규칙 유지).
- 390px 기준 **카드 높이 ≤ 190px**, 표 대신 2줄 요약(숫자 6개 이하).
- `confidence="낮음"` 이면 회색 배지 `표본 부족(2건)` 를 붙이고 추천선 버튼은 비활성(눌러도 경고).

#### 7.3.5 백테스트와 브라우저 로컬 백테스트의 관계

- `runLocalBacktest`(2318행)는 **전략 설정을 즉시 실험하는 도구**로 그대로 둔다(사용자 입력 파라미터 기반).
- 새 백테스트는 **고정 2전략 비교**로, 저장소에서 계산해 모두가 같은 숫자를 본다. 두 결과를 같은 카드에 섞지 않는다(숫자가 다르면 사용자가 혼란).
- `docs/backtest/latest.json`(포트폴리오 단위 `mf_v1`)도 그대로 둔다.

#### 7.3.6 테스트 (`tests/test_phase7_backtest.py`)

| # | 테스트 | 기대 |
|---|---|---|
| 1 | `test_tick_size_rounding` | 1,999→1 · 2,100→5 · 12,345→10 · 45,678→50 · 123,456→100 · 456,789→500 · 1,234,567→1,000 (모두 내림) |
| 2 | `test_recommend_levels_invariants` | 30종목 임의 데이터에서 `buy1 < price`·`buy2 < buy1`·`buy1/price >= 0.90` 항상 성립 |
| 3 | `test_pullback_entry_rules` | 합성 OHLCV에서 진입일이 정의와 일치(최소 1케이스 손으로 검산) |
| 4 | `test_breakout_entry_rules` | 20일 신고가·거래량·정배열 조건 각각 하나씩 빼면 진입 안 함 |
| 5 | `test_exit_stop_target_priority` | 같은 봉에서 손절·목표가 동시 터치 → **손절 우선**(보수적) |
| 6 | `test_metrics_math` | `payoff`·`profit_factor`·`expectancy_pct`·`mdd_pct` 정의대로 |
| 7 | `test_insufficient_sample_confidence` | 2건 → `confidence="낮음"` |
| 8 | `test_backtest_file_under_size_cap` | 35종목 결과 < 60KB·`validate` 통과 |

---

### 7.4 [P1] 코드 안정화 · 실행 인프라

#### 7.4.1 모델 기본값 — **이미 되어 있음**(확인만)

- `utils/llm.py:30` `os.getenv("GEMINI_MODEL", "gemini-3.6-flash")` ✔ · `snapshot.yml` `|| 'gemini-3.6-flash'` ✔ · `docs/app.js:8` `GEMINI_LIVE_MODEL` ✔ · 테스트 `test_phase6_ai.py:109` 가 이를 고정 ✔
- 남은 구값 3곳만 정리(문서·템플릿, 코드 동작과 무관):
  - `.env.example:14` `# GEMINI_MODEL=gemini-2.5-flash` → `gemini-3.6-flash`
  - `ROADMAP_NAS_WEB.md:504` → `gemini-3.6-flash`
  - `hub/README.md:14` → `gemini-3.6-flash`
- **추가 안전장치(권장)**: `build_ai_brief.py`·`build_stock_ai_briefs.py` 가 404(`models/... not found`)를 받으면 `gemini-3.6-flash` 로 **1회 재시도**하고, 그래도 실패하면 지금처럼 규칙 기반 폴백. 로그에 `model_fallback: true` 를 남긴다.

#### 7.4.2 NAS n8n 정각 트리거 — `workflow_dispatch` API 규격 (실측 확인)

```
POST https://api.github.com/repos/hyosungkwon/stock-platform/actions/workflows/snapshot.yml/dispatches
Authorization: Bearer <PAT>
Accept: application/vnd.github+json
X-GitHub-Api-Version: 2022-11-28
Content-Type: application/json

{"ref":"main"}
```

| 응답 | 의미 | 대응 |
|---|---|---|
| **204** | 접수 성공(본문 없음) | 정상. 40~150초 뒤 커밋 생김 |
| 403 | PAT에 **Actions: write** 없음 | `Contents: RW` 만으로는 안 된다. 같은 PAT에 Actions RW 추가 |
| 404 | 워크플로 없음 / 토큰이 저장소 접근 불가 | `workflow id 439894573` · `state=active` 확인(2026-12-05 실측) |
| 422 | `ref` 오류 | `main` 고정 |

- 실측 근거: `2026-12-04T07:06:20Z` `workflow_dispatch` 실행 `success`(같은 엔드포인트) · 정기 실행 36·51초 · AI 브리프 포함 146초.
- `inputs` 는 `workflow_dispatch:` 에 입력이 정의돼 있지 않으므로 **생략**(빈 객체도 무해).
- `concurrency: group snapshot-pages, cancel-in-progress: false` → 정각 트리거가 cron과 겹쳐도 **취소되지 않고 큐잉**된다. 다만 4개 이상 쌓이면 지연되므로 n8n은 **직전 실행이 끝났는지** `GET /actions/workflows/snapshot.yml/runs?per_page=1` 로 확인하고 `status=in_progress` 면 건너뛴다.

**n8n HTTP Request 노드 설정(그대로)**

| 항목 | 값 |
|---|---|
| Method | `POST` |
| URL | `https://api.github.com/repos/hyosungkwon/stock-platform/actions/workflows/snapshot.yml/dispatches` |
| Authentication | `Generic Credential Type` → `Header Auth` |
| Header 이름/값 | `Authorization` / `Bearer {{$env.GITHUB_TOKEN}}` |
| Send Headers | `Accept: application/vnd.github+json`, `X-GitHub-Api-Version: 2022-11-28` |
| Send Body | ON · Body Content Type `JSON` · `{"ref":"main"}` |
| Options → Response | `Never Error` ON(204·403을 직접 판정) · Timeout `15000` |

**n8n Schedule(정각) — Asian/Seoul 타임존**
- 워크플로 Settings → Timezone `Asia/Seoul`
- `37 7 * * 1-5` (장전) · `7,37 9-15 * * 1-5` (장중 30분) · `47 15 * * 1-5` (마감 후)
- **왜 필요한가(실측)**: `snapshot.yml` 의 cron은 선언상 KST 07:37·09:07~14:37·15:07/15:47인데, 실제 `event=schedule` 실행은 `2026-12-04 22:45`·`23:40`(KST)에 잡혔다 — **무료 티어 스케줄 지연이 수 시간**. 장중 정각 신선도가 필요한 알림·모의투자 체결에는 못 쓴다 → NAS가 정각에 직접 깨운다.

#### 7.4.3 `sim_config.json`(선택) — 전략 설정을 저장소로 올리기

- 지금 `sim_config.json` 은 **저장소에 없다**(`load_sim_config` 가 없으면 기본값). 웹의 `전략·설정` 패널은 localStorage + 복사용 JSON만 만든다.
- Phase 7에서 **루트 `sim_config.json` 을 만들지 않는다**(사용자가 웹에서 저장하는 UX가 아직 없다). 대신 `docs/data/sim_history.json` 이 이미 적용된 `strategy` 를 싣고 있으므로 화면은 그것을 읽는다.
- 이 판단을 뒤집으려면 사용자 확인이 필요하다(§사용자 결정이 필요한 것).

#### 7.4.4 n8n 스키마 호환성 — **깨면 안 되는 것** (체크리스트)

| 파일 | 소비자 | 반드시 유지 | Phase 7에서 바뀌는 것 |
|---|---|---|---|
| `watchlist.json` | `n8n-stock-alert-v5`(raw), `n8n-rebound-alert`(raw), `core/snapshot.py`, `validate_snapshot.py` | `{updated_at, watchlist[]}` · `code`(6자리)·`name`·`buy1`·`buy2`·`tp_pct`·`sl_pct`·`surgePct`·`dropPct` + 선택 `holding`·`tpPrice`·`slPrice`. **`quantity`·`shares`·`avg_price`·`account*` 금지** | **없음**(쓰기는 여전히 웹 PAT 경로만) |
| `docs/data/signals.json` | 웹, `n8n-stock-alert-v5`, `n8n-stock-chatbot-v5~v9` | `schema:1` · `generated_at` · `market{usdkrw,KOSPI,KOSDAQ,SPY}` · `signals[]` 필수키 20개 · `watchlist[]` | **키 추가만**: `watchlist[].suggested_*` |
| `docs/data/sim.json` | 웹, `n8n-sim-trade-alert`, 챗봇 `/sim` | `schema:1`·`virtual:true`·`sim_version:2`·`initial_capital_krw`·`sim_total_krw`·`sim_cash_krw`·`sim_stock_krw`·`return_pct`·`positions[]`·`trades[]`·`equity_curve[]`·`trades[].reason_code`·`net_pnl_krw` | **키 추가만**: `queue{}` · `trades[].order_id/order_source` |
| `docs/data/score_model.json` | 웹, 챗봇 | `model`·`weights{6}`·`thresholds`·`caps` | 없음 |
| `docs/data/meta.json` | 웹, 검증기 | `schema`·`generated_at`·`counts` ( `git_sha` 금지 ) | `counts.sim_orders_pending` 추가(선택) |
| **신규** `sim_orders.json` | `core/orders.py`, 챗봇 v9, 웹 | §7.1.2 스키마 | 신규 |
| **신규** `docs/data/sim_orders_log.json` | 웹(optional) | §7.1.4 스키마 | 신규 |
| **신규** `docs/data/sim_history.json` | 웹(optional) | §7.2.1 스키마 | 신규 |
| **신규** `docs/data/backtest_strategies.json` | 웹(optional) | §7.3.2 스키마 | 신규 |

- 신규 3파일은 **없어도 기존 화면·n8n이 정상 동작**해야 한다(optional 로딩, `fetchOptionalJson` 3862행 사용).
- `sim.json` `trades[]` 에 `order_id` 를 넣으면 `n8n-sim-trade-alert` 의 중복 방지 키(`date|action|ticker|shares|price`)가 그대로 동작한다(키를 바꾸지 않는다).

---

### 7.5 커밋 분할 · 검증 · 완료 조건

| # | 커밋 메시지 | 파일 | 함께 통과해야 하는 것 |
|---|---|---|---|
| A | `feat(sim): 주문 큐 엔진 core/orders.py + 검증기 + 테스트` | `core/orders.py`·`scripts/validate_orders.py`·`tests/test_phase7_orders.py` | 신규 테스트 12건 통과 |
| B | `feat(sim): 스냅샷 파이프라인에 주문 반영 배선` | `core/snapshot.py`·`scripts/build_snapshot.py`·`.github/workflows/snapshot.yml`(**PC만**) | `pytest` 전부 · 로컬 `--orders` 실행으로 `sim_orders.json` 마킹 확인 |
| C | `feat(web): 웹 모의 매수·매도 주문(PAT) + 체결 대기 표시` | `docs/app.js`·`docs/index.html`·`docs/style.css` | 실제 주문 1건 → 체결 로그 확인 |
| D | `feat(sim): 일별 자산·실현/평가손익 sim_history.json` | `core/snapshot.py`·`scripts/build_snapshot.py`·`scripts/validate_snapshot.py` | 2일치(또는 리플레이) 후 `points>=2`·검증 PASS |
| E | `feat(web): 자산 곡선·게이지·손익 시뮬레이터` | `docs/app.js`·`docs/index.html`·`docs/style.css` | 390px `#sim` ≤ 1,300px · 가로 넘침 0 |
| F | `feat(bt): 종목별 눌림목 vs 돌파 백테스트` | `scripts/backtest_strategies.py`·`docs/data/backtest_strategies.json`·`scripts/validate_snapshot.py`·`tests/test_phase7_backtest.py` | 35종목 < 60초 · < 60KB · 불변식 테스트 |
| G | `feat(web): 종목 상세 백테스트 카드 + 추천 매수선 1클릭 반영` | `docs/app.js`·`docs/index.html`·`docs/style.css` | 상세 ≤ 1,900px · 적용 모달 diff 표시 |
| H | `docs: Phase 7 반영 README·지시서·n8n 계약 갱신` | `README.md`·`GEMINI_NEXT_TASKS.md`·`docs/n8n/README.md` | — |

**각 커밋 전 공통 검증**
```bash
git pull --rebase
python -m pytest -q                                            # 46 passed + 신규
python scripts/validate_orders.py --path sim_orders.json
python scripts/backtest_strategies.py --out docs/data/backtest_strategies.json --bars 90   # F 이후
python scripts/build_snapshot.py --out docs/data --max-tickers 35 --no-cache --orders sim_orders.json
python scripts/validate_snapshot.py --dir docs/data            # VALIDATION PASSED
node --check docs/app.js
python -m http.server -d docs 8000                             # 390 / 1440 눈 확인
```

**390px 측정 스니펫** (DevTools 콘솔, 결과를 커밋 메시지에 남긴다)
```js
(() => {
  const d = document.documentElement, q = s => document.querySelectorAll(s).length;
  const h = s => Math.round(document.querySelector(s)?.getBoundingClientRect().height || 0);
  console.table({
    뷰포트: innerWidth, 문서높이: d.scrollHeight,
    가로넘침: d.scrollWidth - d.clientWidth,
    모의투자탭: h('#tab-sim'), 요약패널: h('#sim-panel-summary'),
    자산곡선캔버스: h('#sim-equity-chart'), 보유행: h('.sim-pos-row'),
    상세: h('#stock-detail'), 백테스트카드: h('#detail-backtest-card'),
    주문버튼: q('[data-sim-order]'),
  });
})()
```

**Phase 7 완료 조건(DoD)** (2026-12-05 23:08 KST · 커밋 `1122514`~`2b0211a` 실측 반영)
- [ ] 텔레그램 `/매수 005930 10` → **30분 내**(dispatch 사용 시 2분 내) `sim.json` `positions`·`trades`·`sim_cash_krw` 변화 (엔진·배선 단위 테스트 13건 통과 — NAS n8n v9 적용 후 실주문 1회 확인 필요)
- [x] `/매도 005930 0` → 전량 청산 · `net_pnl_krw`·`tax_krw`(20bps) 정확 · 포지션 제거 (`test_sell_partial_and_all` 통과)
- [x] 거절 4종 검증: 잔고부족 · 보유초과 · 가격범위(±15%) · 미보유 (`test_phase7_orders.py` 통과)
- [x] 같은 주문 2회 반복 → **체결 1회**(`processed_ids` 가드, `test_processed_ids_guard_no_double_apply` 통과)
- [ ] 웹에서 `[모의 매수]` 1회 → 커밋 → 체결 → `pollOrderResult` 가 `FILLED` 표시 (모달·409 재시도·폴링 코드 구현 완료 — 사용자 PAT로 실주문 1회 확인 필요)
- [x] `sim_history.json` `points >= 2` (`2026-12-04`, `2026-12-05` 2점 생성 · 0.7KB) · `실현 + 평가 = 합계` 검산 일치(화면 3분할 툴팁)
- [x] 자산 곡선 기간 칩 4개(`1M/3M/6M/전체`)·수익률 토글 동작 · `points<2` 면 카드 숨김 · 390px `#sim` `1,194px`(≤ 1,300px)
- [x] 보유 행(`91px` ≤ 96px)·상세 게이지가 `sim.strategy` 설정값을 읽는다(`getSimStrategyExitBounds()`, 하드코딩 0건)
- [x] 슬라이더 예상손익 산식 = `qty × (target − avg) × (1 − sell_bps/1e4 − tax_bps/1e4)` 적용
- [x] `backtest_strategies.json` 35종목 생성(`15.8s < 60s`, `43.3KB < 60KB`) · `recommended.buy1 < price` 전 종목 · 16종목 중 위반 0건
- [ ] `[추천선 적용]` 1회 → `watchlist.json` PUT → `buy1`이 현재가 아래로 내려감 → n8n 알림 기준 변경 확인 (단건/일괄 diff 모달 구현 완료 — 사용자 PAT로 1클릭 실적용 필요)
- [x] `pytest` **68 passed**(기존 46 + 신규 22) · `node --check docs/app.js` · `VALIDATION PASSED` · L2 금지 키 0건
- [x] `watchlist.json`·`signals.json`·`sim.json` **기존 키 diff 0**(추가만)
- [x] `event=workflow_dispatch` 로 실행 1회 `success` · 콘솔에 `queue pending 0` (Commit H 푸시 직후 실행 확인)

---

## 🔀 역할 분담 (PC Gemini / NAS n8n / Pickle / 사용자)

| 일 | 담당 | 하지 말아야 할 것 |
|---|---|---|
| 웹(`docs/`)·파이썬(`core`·`scripts`·`utils`)·테스트·`docs/data` 생성 | **PC Gemini** | `docs/data/*.json` 손편집 |
| `.github/workflows/*.yml` 수정 | **PC Gemini만** | Pickle(403) |
| 문서(`GEMINI_NEXT_TASKS.md`·`README.md`)·GitHub Actions 실행 확인·`gh run` 검증·JSON 스키마 점검 | **Pickle** | 워크플로 파일 수정, 토큰 생성 |
| 텔레그램 봇 v9: `/매수`·`/매도` 파싱 → `sim_orders.json` 커밋 → dispatch → 응답 | **NAS n8n (Pickle 설계)** | 체결 통보 중복 발송(`n8n-sim-trade-alert` 담당) |
| 정각 `workflow_dispatch` 트리거(`37 7`·`7,37 9-15`·`47 15`) | **NAS n8n** | 4건 이상 큐 적재 |
| `PAT` 발급·입력, Pages/Secrets/Variables 설정 | **사용자** | — |
| n8n 워크플로 Import·Active 전환 | **사용자**(Pickle이 절차 안내) | — |
| 추천 매수선 실제 적용 여부 | **사용자 클릭** | 자동 PUT |

**인터페이스 계약(양쪽이 동시에 만드는 것)**: `sim_orders.json` 스키마(§7.1.2) · 명령 규격(§7.1.6) · dispatch 규격(§7.4.2). 이 3개가 문서와 다르면 알림·체결이 조용히 안 된다. **스키마를 바꾸면 이 문서를 먼저 고친다.**

---

## ✅ 완료된 것 — 다시 구현하지 말 것

| Phase | 커밋 | 내용 |
|---|---|---|
| 1 | `6ca739e` | GitHub Pages 정적 웹(`docs/`) + Actions L1 스냅샷 |
| 2 | `b7d1cb0` | n8n v5 실시간 알림 + Python 신호 SSOT(`utils/indicators.py`) |
| 3 | `2795b58` | NAS FastAPI 허브(`hub/`), SweetHome tx 준비도 |
| 4 | `10e152a` | Gemini 어댑터(`utils/llm.py`), `ai_brief.json`(일 1회) |
| 3.5 | `26e65ef` | watchlist 익절·손절 스키마(`holding`·`tpPrice`·`slPrice`) + L2 키 확장 |
| 5.1~5.7 | `e5b866e`…`dce00c0` | 마스터-디테일 · `sim.json` v2 · 3서브패널 · 체결 알림 · 설정 UI/로컬 백테스트 · `mf_v1` 다중 팩터 · 신선도/접기/RS |
| 6.A~6.G | `db37300`…`07f142e` | 4탭(요약/관심/종목/모의투자) · 카드 88px 규격 · 390px 넘침 제거 · **웹 관심종목 편집(PAT)** · 종목별 AI 사전 코멘트 · 온디맨드 실시간 AI 분석 · 모의투자 요약 다이어트 |
| 6.H | `166bf6b` | Phase 6 README·지시서 갱신 |
| 7.A | `1122514` | 주문 큐 엔진 `core/orders.py` + `scripts/validate_orders.py` + 단위 테스트 12건 |
| 7.B | `9042ca7` | 스냅샷 파이프라인 주문 반영 배선 (`core/snapshot.py`·`build_snapshot.py`·`snapshot.yml`) |
| 7.C | `8f8d810` | 웹 모의 매수·매도 주문(PAT·409 재시도·폴링) + 주말/장외 신선도 표시 개선 |
| 7.D | `21c4b8d` | 일별 자산·실현/평가손익 항등식 `docs/data/sim_history.json` + 검증기 |
| 7.E | `fafd7d9` | 자산 곡선 기간칩/수익률 토글 · 손익 3분할 · 목표/손절 게이지 · 예상 손익 시뮬레이터 |
| 7.F | `64d3aef` | 종목별 눌림목 vs 돌파 백테스트(`scripts/backtest_strategies.py`·35종목 `43.3KB`) + 추천 매수선 불변식 |
| 7.G | `2b0211a` | 종목 상세 백테스트 카드(`189px`) + 단건/일괄 추천 매수선 1클릭 적용 모달 |
| 8.A | `1ed36fa` | 프론트엔드 **ES 모듈 분리** — `docs/app.js` 단일 IIFE(~4,900줄) → `docs/js/*.js` 11개 순수 모듈(constants·state·utils·nav·charts·ai·watchlist·orders·market·stocks·sim), 빌드 도구 없음 · 순환 참조 0 |
| 8.B | `e160101` | **1회 주문 상한 가드** `max_order_krw`(기본 3,000,000원 · 0=무제한) — `SIM_DEFAULTS`·`core/orders.py` 거절 코드 `ORDER_EXCEEDS_MAX` + 테스트 |
| 8.C | `a395fc4` | 현재가 위에 있던 **14종목 `buy1`/`buy2`를 추천 매수선으로 갱신**(16/16 현재가 아래 확임) + `sim_config.json` `reset_token`으로 가상 장부 v2 콜드 스타트 |
| 8.D | `f92d55d` | **웹 → `sim_config.json` 저장**(전략·`max_order_krw`, 기존 `reset_token` 보존·409 재시도·스냅샷 트리거) + 웹 2단계 확인 **재설정 토큰 발급** |
| 8.E | `c0070a3` | README에 Phase 8(ES 모듈·`max_order_krw`·웹 `sim_config` 저장) 문서화 |
| 9.A~9.C | `4941127` · `3adf931` · `e51eda5` | 백테스트 검증구간·벤치마크·confidence 고정(9.3) · ES 모듈 정합성 자동 점검(9.4) · 주문 상한·거절 5종 웹 문구 + 콜드스타트·신선도·검증구간 카드(9.5 웹·9.6) |
| 10 | `83b3156` · `bb3c8ee` · `4d27ca3` · `0ed49bb` | **유니버스 200종목**(국내 101·미국 99) + 배치 시세 수집(200종목 11.9초) + `signals/charts/detail/bt` 파일 분할·지연 로딩 · Actions 실측 **3m37s** |
| 11 | `1818dac` · `10facfa` · `9953169` · `63f9afd` · `18c20b8` | **다중 사용자화(방식 A)** — 내 관심종목·내 모의투자·내 텔레그램 봇(localStorage 전용) · 맞춤 n8n JSON 내보내기 · 백업/복원 · 390px 검증 · 테스트 90 passed |

- Phase 8의 상세 구현 지시는 **git 이력**에 있다: `git show c0070a3:GEMINI_NEXT_TASKS.md`.
- **지금 실제로 있는 것(2026-12-08 22:30 KST 실측)**: 4탭 웹(15개 ES 모듈 — `app.js` + `docs/js/*`) · `signals.json`(200종목) · `charts/`·`detail/`·`bt/` 200개씩 · `backtest_strategies.json`(지수 52종목) · **`sim.json` v2 · 보유 5종목 · 거래 7건 · 총자산 10,380,306원(+3.80%)** · `sim_history.json` **3점** · `sim_config.json`(`max_order_krw` 3,000,000) · `watchlist.json` 16종목(**12-08 09:10 매수선 재세팅** — `buy1` 전부 현재가 아래) · 테스트 **90 passed**(11파일) · `meta.generated_at 2026-12-08T19:47:41+09:00`(마감 후 갱신 = 장중 공백, §12-1)

- Phase 6의 상세 구현 지시(측정값·CSS 규격·라인 번호)는 **git 이력**에 있다: `git show 552b4ee:GEMINI_NEXT_TASKS.md`. 현재 코드에 이미 반영돼 있으니 **다시 읽고 재구현하지 않는다**.
- **지금 실제로 있는 것**: 4탭 웹 · `docs/app.js`(3,960줄) · `style.css`(2,254줄) · `index.html`(640줄) · `signals.json`(35종목·133.6KB) · `charts.json`(138KB) · `sim.json`(5종목) · `stock_ai_briefs.json` · `score_model.json`(`mf_v1`) · `watchlist.json`(16종목) · `GEMINI_API_KEY` Secret·`GEMINI_MODEL` Variable 등록됨
- **해소된 이전 메모**: ① "정기 cron 미실행" → `event=schedule` 2회 `success` 관측(단 지연 큼, §7.4.2) ② "`gemini-2.5-flash` 404" → 기본값 `gemini-3.6-flash`

---

## 사용자 결정이 필요한 것 (Gemini·Pickle이 임의로 정하지 말 것)

| 항목 | 현재 | 결정할 사람 |
|---|---|---|
| **텔레그램에서 주문 허용 범위** | 설계는 시장가·지정가·전량매도 | 사용자 — 지정가까지 필요? 24시간 만료가 맞나? |
| 주문 1건 최대 금액(오타 방지) | **확정: `max_order_krw 3,000,000원`** (2026-12-05, `v8.B`) — 0으로 두면 무제한 | 변경하려면 웹 `전략·설정`에서 본인이 직접(또는 사용자 지시) |
| 하루 주문 총액 상한 | 없음 | 사용자 — 필요하면 만든다(§9.5에서 임의로 만들지 않음) |
| `sim_config.json` 저장소 편입 | 안 함(기본값 사용) | 사용자 |
| 추천 매수선 **자동 적용**(클릭 없이) | 금지(1클릭 확인) | 사용자 — 원하면 자동으로 바꾼다 |
| `watchlist.json` `buy1/buy2` 16종목 일괄 갱신 | **완료** — 12-08 09:10 `d5e7fc1` 매수선 재세팅(16/16 현재가 아래) | 완료 |
| 백테스트 기간 | **90거래일** — Phase 12-1에서 `--bars 180 --split 0.6`으로 바꾸는 것이 남았다 | PC 작업(12-08 지시) |
| 모의투자 초기화 시점 | **2026-12-05 23:58 `reset_token`으로 v2 콜드 스타트 완료** | 완료 |
| PAT 종류 | Contents: RW (+ Actions: RW 필요) | 사용자 |
| 챗봇 v9 적용·Active 전환 | **미적용** (텔레그램 `/매수`가 이에 달려 있음) | 사용자 |
| NAS n8n 정각 `workflow_dispatch` | **동작하지 않는다** — 최근 5일 `workflow_dispatch` 2건뿐(12-05·12-06) | 사용자(NAS n8n 30분 트리거 설정 · §12-1-3) |

---

## 하지 말 것

- **`.github/workflows/*.yml` 은 PC에서만 커밋.** (Pickle GitHub App 에 `workflows` 권한 없음 → 403)
- `docs/data/*.json`·`sim_history.json`·`backtest_strategies.json` 을 **손으로 편집하지 않는다**(전부 스크립트 생성물).
- `sim_orders.json` 을 `docs/data/`·`data/` 에 두지 않는다(§7.1.1).
- **자동 규칙이 `watchlist.json` 을 쓰지 않는다.** 쓰기 경로는 웹 PAT 하나뿐이다(§7.4.4).
- 주문 체결을 **n8n에서도 계산하지 않는다** — 체결은 Actions(`core/orders.py`) 한 곳. n8n은 큐에 넣기만.
- 체결 알림을 n8n 두 곳에서 동시에 켜지 않는다(`n8n-sim-trade-alert` 단일).
- `sim.json` 기존 키의 이름·타입·의미를 바꾸지 않는다(**키 추가만**).
- `docs/data/*.json` 새 키에 `cash`·`total_krw`·`value_krw`·`quantity`·`cost_krw`·`avg_price` 를 쓰지 않는다(`sim_` 접두사 규칙, 검증기 차단).
- `signals.json` 에 종목별 백테스트 결과를 넣지 않는다(133.6KB · 상한 200KB) → `backtest_strategies.json` 로 분리.
- 감시 카드(`.wl-card`)에 게이지·`wl-levels` 3열을 **되살리지 않는다**(Phase 6 §6.2 중복 금지).
- 빈 카드를 남기지 않는다(`points<2` 면 곡선 카드 숨김, 백테스트 데이터 없으면 카드 숨김).
- `git push --force` 금지. 공개 문서·JSON 에 전화번호·집주소·서버 주소·토큰·계좌를 남기지 않는다.
- PAT·Gemini 키를 코드·커밋·문서·채팅에 남기지 않는다(`localStorage` 키 이름만 허용).
- 주문 응답·로그에 **실제 계좌·실보유 수량**을 넣지 않는다(전부 가상 장부).

---

## 검증 치트시트

```bash
# 0) 최신화
git pull --rebase

# 1) 주문 큐·스냅샷 생성·검증
python scripts/validate_orders.py --path sim_orders.json
python scripts/build_snapshot.py --out docs/data --max-tickers 35 --no-cache --orders sim_orders.json
python scripts/backtest_strategies.py --out docs/data/backtest_strategies.json --bars 90
python scripts/validate_snapshot.py --dir docs/data            # VALIDATION PASSED

# 1-1) 전체 테스트
python -m pytest -q                                            # 90 passed (11파일)
python scripts/check_es_modules.py                             # ES MODULE CHECK PASSED

# 1-2) 웹 JS 문법
node --check docs/app.js

# 1-3) UI 다듬기 점검 (Phase 12-2) — exit 0 이면 primary finding 0
npx impeccable detect docs/
npx impeccable detect --viewport 390x844 http://localhost:8000
npx impeccable detect --viewport 1440x900 http://localhost:8000

# 2) 로컬 화면 (DevTools 390px / 1440px)
python -m http.server -d docs 8000

# 3) Actions
gh run list -R hyosungkwon/stock-platform --limit 5
gh run list -R hyosungkwon/stock-platform --event schedule --limit 20   # 장중 실행 횟수 세기(Phase 12-1)
gh workflow run snapshot.yml -R hyosungkwon/stock-platform --ref main
gh run view <run_id> -R hyosungkwon/stock-platform --log

# 4) 라이브
curl -s https://hyosungkwon.github.io/stock-platform/data/meta.json | head -20
curl -s https://hyosungkwon.github.io/stock-platform/data/sim_history.json | head -c 400
curl -s https://hyosungkwon.github.io/stock-platform/data/backtest_strategies.json | head -c 400
curl -s https://hyosungkwon.github.io/stock-platform/data/sim_orders_log.json | head -c 400

# 5) 주문 큐가 실제로 처리됐는지 (n8n·웹이 쓰는 원본)
curl -s "https://raw.githubusercontent.com/hyosungkwon/stock-platform/main/sim_orders.json?t=$(date +%s)" | head -40

# 6) L2 누출 0건
grep -o '"\(quantity\|value_krw\|cost_krw\|account\)"' docs/data/*.json | sort -u
#   ※ sim.json·sim_orders.json(가상)의 avg_price·qty·shares 는 정상 — 실제 보유 L2가 아니다.

# 7) 커밋
git add -A && git commit -m "feat(sim): …" && git push origin main
```

*기준 코드 `b4bf7f3` · 2026-12-08 22:40 KST · 실측: pytest **90 passed** / `sim` 보유 5종목·7거래·10,380,306원(+3.80%)·`sim_history` 3점 / `watchlist` buy1 현재가 위 0건 / schedule 12-07 3건·12-08 2건(장중 0건) · 다음: **Phase 12-1(크론→PC) → 12-2(Impeccable)** → 9.2(사용자 실주문 1건)*
