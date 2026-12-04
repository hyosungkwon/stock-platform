# GEMINI_NEXT_TASKS.md — stock-platform 다음 작업 지시서

> **읽는 사람**: PC에서 Antigravity(`agy`) / Gemini CLI로 이 저장소를 구현하는 작업자.
> **먼저 읽을 것**: `README.md` → `ROADMAP_NAS_WEB.md`(특히 §2.4 공개 등급, §7 Phase별 체크리스트) → 이 문서.
> **작성 기준**: 2026-12-04 12:40 KST · 코드 `0b57b02` 기준 전수 분석 · 라이브 <https://hyosungkwon.github.io/stock-platform/>
> **작업 순서**: **Phase 5(맨 아래 §5.0~5.8)를 먼저** 한다. 작업마다 `git pull --rebase` → 검증 → 커밋 → `git push origin main`. §1~4의 남은 항목은 Phase 5 뒤에.

---

## 🚀 Phase 5 — 대규모 UI/UX · 모의투자 · 텔레그램 · 다중 팩터 엔진 (2026-12-04 신규)

> **사용자가 직접 짚은 말(원문)**: “지금 ui가 너무 아래로 스크롤많이 하는구조 종목누르면 저렇게 되고 모의투자도 언제사고파는지 안나오는데.. 저거 사고 팔면 텔레그램으로오게하고 지금 시작을하거나 세팅하는것도없고” · “전문가들이 보통 분석할때 위에 있는정도로 분석해서 점수내는가? 아니라면 좀더 세밀하게 점수낼수있는 방향도 검토필요. 너가 사고팔때도 어느정도판단할거자나”
>
> **이 라운드의 완료 정의(한 줄)**: 폰 390px에서 **종목 탭이 화면 전환**으로 동작하고, 모의투자 첫 화면에 **매수·매도 규칙과 체결 사유**가 보이며, **설정·백테스트·초기화**가 되고, 체결이 **텔레그램**으로 오고, 점수가 **6요인 전문가형(mf_v1)** 으로 산출·설명되며, 웹·모의투자·n8n 챗봇이 **같은 가중치표(`docs/data/score_model.json`)** 를 읽는다.
>
> **이번 라운드 제약**
> - `.github/workflows/*` 는 Pickle 쪽 GitHub App 권한으로 **푸시 불가(403)** → 워크플로 수정이 필요한 항목은 **PC에서만** 한다(이 문서는 PC 작업자용이므로 그대로 진행 가능).
> - `docs/data/*.json` **수동 편집 금지** — 반드시 `scripts/` 로 생성한다.
> - 실제 수량·평단·계좌(L2) 금지. 아래 §5.2의 **금지 키 이름**을 반드시 지킨다.
> - 커밋은 §5.8의 **7개 단위(A~G)** 로 나눠서. 한 번에 다 밀지 않는다(되돌리기 쉬움).

### 5.0 수정 전 진단 — “왜 지금 이렇게 보이는가” (실측 근거)

| 증상 | 실제 원인 | 위치 |
|---|---|---|
| 종목을 누르면 상세·차트가 화면 밖 아래 | 모바일(<768px)에서 `.stocks-layout` 이 **1열 그리드**라 좌측 목록(`.stock-list`, 높이 **310px 고정 스크롤**) **아래에** 상세 패널이 이어 붙는다 | `docs/style.css:697`(1열) · `:866`(`max-height:310px`) · `:1182`(≥768px 2열) |
| 목록을 열기도 전에 상세가 이미 떠 있음 | `renderStockList()` 가 선택 종목이 없으면 **첫 종목을 자동 선택** → 상세 항상 렌더 | `docs/app.js:772~774` |
| 스크롤이 어중간하게 멈춤 | 선택 시 `scrollIntoView({block:"start"})` 인데 상단 `position:sticky` 탑바(약 68px)가 상세 헤더를 **가린 채** 시작 | `docs/app.js:807~809` · `docs/style.css:49~56` |
| 매수·매도 기준이 안 보임 | 규칙이 **코드 상수·조건문에만** 존재 — 초기 1,000만·최대 5종목·1종목 180만(`core/snapshot.py:42~44`), 매도는 점수 ≤ -5 / -7% / +15% (`:289~296`) | `core/snapshot.py` |
| 왜 샀는지 모름 | `trades[].reason` 이 `"신호 편입 (점수 6, 매수 검토)"` **한 줄뿐** — 그때의 RSI·상태·수수료·보유일이 없고 UI도 12px 회색 부제 | `core/snapshot.py:373` · `docs/app.js:1319~1330` |
| 설정·시작·초기화가 없음 | 엔진 설정 파일 자체가 없다(전부 하드코딩). 리셋은 `sim.json` 삭제 외 방법 없음 | — |
| 체결 알림이 없음 | n8n v5는 **실시간 가격(매수선·익절·손절) 알림**만 있고 `sim.json` 체결은 감시하지 않는다 | `docs/n8n/n8n-stock-alert-v5.json` |
| 점수가 거칠고 왜 그런지 모름 | RSI·MACD·볼린저·OBV·이평·거래량급등·52주돌파를 **합산·감산만** 함. 거래량 **동반 여부**, **정배열 눌림목 vs 역배열 낙폭**, **손익비(지지/저항)**, **지수 대비 상대강도**가 점수에 구조적으로 들어가지 않는다 | `utils/indicators.py:227~320`(가점·감점), `:487~500`(합산·임계값) |
| (덤) 수수료 미반영 | 가상 엔진은 수수료·세금 0 → 피클 모의투자(토스 0.015%+0.20%)와 숫자가 어긋난다 | `core/snapshot.py:330~350` |

---

### 5.1 [P0] 모바일 종목 탭 — 마스터-디테일(목록 ↔ 상세) 전환

**목표**: 폰에서 종목 탭을 열면 **목록 화면**이 뜨고, 종목을 누르면 **상세 화면으로 교체**되어 스크롤 0에서 바로 종목명·가격·차트가 보인다. `← 목록`(또는 안드로이드 뒤로가기)으로 목록에 돌아오면 **보던 스크롤 위치**가 복원된다. 데스크톱(≥768px)은 지금 2단 그대로.

#### (A) `docs/index.html` — 상세 패널 맨 앞에 모바일 전용 바 추가 (`#stock-detail` 의 첫 자식, 192행 앞)
```html
<div class="detail-mobile-bar" id="detail-mobile-bar">
  <button type="button" id="stock-back-btn" class="btn-back" aria-label="목록으로 돌아가기">← 목록</button>
  <span class="detail-mobile-name" id="detail-mobile-name">종목</span>
  <button type="button" id="m-prev-btn" class="icon-btn" aria-label="이전 종목">◀</button>
  <button type="button" id="m-next-btn" class="icon-btn" aria-label="다음 종목">▶</button>
</div>
```
- `#tab-stocks` 에 초기 클래스 `view-list` 를 준다: `<section id="tab-stocks" class="tab-panel view-list">`
- 기존 데스크톱용 `#prev-stock-btn` / `#next-stock-btn`(179~180행)은 그대로 둔다.

#### (B) `docs/style.css` — `@media (max-width: 767px)` 블록 신설(파일 끝, 기존 `@media (min-width: 768px)` 앞)
```css
@media (max-width: 767px) {
  /* 1) 화면 전환: 한 번에 하나만 */
  #tab-stocks.view-list  .stock-detail  { display: none; }
  #tab-stocks.view-detail .stocks-sidebar { display: none; }

  /* 2) 목록은 페이지 스크롤(내부 310px 스크롤 제거) */
  #tab-stocks .stock-list { max-height: none; overflow: visible; padding-right: 0; }

  /* 3) 검색·필터는 상단 고정 — 목록을 내려도 검색 가능 */
  #tab-stocks .stocks-sidebar .search-box {
    position: sticky; top: var(--topbar-h, 68px); z-index: 6;
    background: var(--bg); padding: 6px 0 8px;
  }
  /* 4) 상세 화면 상단 바(뒤로·종목명·이전/다음) */
  .detail-mobile-bar {
    position: sticky; top: 0; z-index: 20;
    display: flex; align-items: center; gap: 8px; height: 48px;
    margin: -4px 0 8px; padding: 0 2px;
    background: rgba(11,17,32,0.94); backdrop-filter: blur(10px);
    border-bottom: 1px solid var(--border);
  }
  .detail-mobile-bar .detail-mobile-name {
    flex: 1; min-width: 0; font-weight: 700; font-size: 14px;
    overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
  }
  .btn-back {
    min-height: 40px; padding: 0 12px; border-radius: 10px;
    border: 1px solid var(--border); background: var(--surface);
    color: var(--text); font-weight: 700; font-size: 13px; cursor: pointer;
  }
  .detail-mobile-bar .icon-btn { width: 40px; height: 40px; }

  /* 5) 목록 행 터치 영역 */
  #tab-stocks .stock-row { min-height: 56px; padding: 10px 8px; }
  #tab-stocks .stocks-sidebar .filter-bar { margin: 6px 0 10px; }
}
@media (min-width: 768px) { .detail-mobile-bar { display: none; } }
```
- 탑바 높이 변수: `app.js` `init()` 에서 1회 + `resize` 시
  `document.documentElement.style.setProperty('--topbar-h', document.querySelector('.topbar').offsetHeight + 'px')`

#### (C) `docs/app.js` — 상태·전환·해시·뒤로가기
1. `state` 에 추가: `stockView: "list"`, `listScrollTop: 0`
2. 신규 `setStockView(view)`
   ```js
   function setStockView(view) {
     state.stockView = view;
     const tab = document.getElementById("tab-stocks");
     tab.classList.toggle("view-list", view === "list");
     tab.classList.toggle("view-detail", view === "detail");
     const nameEl = document.getElementById("detail-mobile-name");
     if (nameEl) nameEl.textContent = findSignal(state.selectedTicker)?.name || "종목";
   }
   ```
3. `openTicker(ticker, opts = {})` 를 아래로 교체 — **상세 화면으로 전환 + 스크롤 맨 위**
   ```js
   function openTicker(ticker, opts = {}) {
     state.selectedTicker = ticker;
     switchTab("stocks", { scroll: false });
     renderStockList();
     renderStockDetail();
     setStockView("detail");
     window.scrollTo({ top: 0, behavior: "auto" });
     if (opts.push !== false) history.pushState(null, "", `#stocks/${encodeURIComponent(ticker)}`);
     else syncHash();
   }
   ```
4. 목록 행 클릭 핸들러(`renderStockList` 내부, 790~809행)를 교체 — **`scrollIntoView` 삭제**
   ```js
   el.addEventListener("click", () => {
     state.listScrollTop = window.scrollY;      // 목록 위치 기억
     openTicker(el.dataset.ticker);
   });
   ```
5. 뒤로가기 — `← 목록` 버튼 + 하드웨어/브라우저 뒤로가기 모두 목록으로
   ```js
   function backToStockList() {
     setStockView("list");
     renderStockList();
     syncHash();                                  // #stocks
     requestAnimationFrame(() => window.scrollTo({ top: state.listScrollTop || 0, behavior: "auto" }));
   }
   document.getElementById("stock-back-btn")?.addEventListener("click", backToStockList);
   window.addEventListener("popstate", () => {
     const raw = (location.hash || "").replace(/^#/, "");
     const [tab, param] = raw.split("/");
     if (tab === "stocks" && !param) backToStockList();
     else if (tab === "stocks" && param) openTicker(decodeURIComponent(param), { push: false });
   });
   ```
6. `applyHashFromLocation()`: `#stocks/<ticker>` 로 들어오면 `setStockView("detail")`, `#stocks` 면 `setStockView("list")`.
7. `switchTab("stocks")`: 모바일에서 마지막 화면 유지. 단 `state.selectedTicker` 가 없으면 `list`.
8. 상세 바 이전/다음(`#m-prev-btn`/`#m-next-btn`) → `stepSelectedStock(-1/+1)` 후 `window.scrollTo(0,0)`.
9. `renderStockDetail()` 끝에서 `#detail-mobile-name` 을 현재 종목명으로 갱신.

#### (D) 합격 기준 (그대로 측정해서 커밋 메시지에 수치를 남긴다)
- [ ] 390×844·360×740 에서 종목 탭 진입 → 첫 화면에 **검색 + 필터칩 + 목록 8행 이상**, 상세는 **DOM에 보이지 않음**
- [ ] 종목 터치 → **스크롤 0** 상태에서 `← 목록`·종목명·현재가·차트 상단이 **y ≤ 240px** (탑바 68 + 바 48 + 헤더 ≈ 200)
- [ ] `← 목록` 복귀 → 목록 스크롤 위치 **±20px** 이내, 필터·검색어 유지
- [ ] 안드로이드 하드웨어 뒤로가기 1회 → 목록(앱이 닫히지 않음)
- [ ] `#stocks/005930.KS` 직접 진입 → 상세 화면 바로 / `#stocks` → 목록 화면
- [ ] 1280px 데스크톱: 340px + 1fr 2단 **그대로**, `← 목록` 숨김, 목록 내부 스크롤 760px 유지
- [ ] 모의투자 → 종목 이동(`openTicker`) 후 뒤로가기 → **모의투자 탭**으로 복귀

---

### 5.2 [P0] 모의투자 규칙·사유를 데이터로 — `sim.json` v2 (+수수료 반영)

**목표**: “언제 사고파는지”를 **화면이 코드 없이도 설명**할 수 있게, 규칙·엔진·체결 사유·통계를 `sim.json` 에 싣는다. `docs/data/*.json` 은 손으로 고치지 않고 `core/snapshot.py` 가 만든다.

#### (A) 스키마 (`docs/data/sim.json` — `schema:1` 유지, `sim_version:2` 추가)
```json
{
  "schema": 1, "sim_version": 2, "virtual": true,
  "generated_at": "2026-12-04T12:12:00+09:00",
  "engine": {"id": "github_actions", "label": "GitHub Actions 자동 정산",
             "schedule": "평일 30분", "source": "core/snapshot.py::_update_virtual_sim"},
  "strategy": {
    "name": "신호 편입 기본 전략", "universe": "signals.json 35종목",
    "initial_capital_krw": 10000000, "max_positions": 5,
    "position_weight_pct": 18.0, "min_cash_krw": 400000, "min_rr": 0.0,
    "buy":  [{"code":"ENTRY_SCORE","label":"종합 점수 ≥ 5","value":5}],
    "sell": [{"code":"EXIT_SCORE","label":"종합 점수 ≤ -5","value":-5},
             {"code":"EXIT_STOP","label":"손절 -7%","value":-7.0},
             {"code":"EXIT_TAKE","label":"익절 +15%","value":15.0},
             {"code":"EXIT_TRAILING","label":"트레일링 스톱 미사용","value":0.0}],
    "fee_policy": {"buy_bps":1.5,"sell_bps":1.5,"tax_bps_kr":20,"tax_bps_us":0,
                   "note":"토스증권 KRX 정규장 기준(원 미만 절사)"}
  },
  "stats": {"closed_trades":0,"win_rate_pct":null,"avg_hold_days":null,
            "realized_pnl_krw":0,"best_pct":null,"worst_pct":null,"mdd_pct":0.0},
  "positions": [{"ticker":"055550.KS","peak_price":88500,"entry_fee_krw":262,"hold_days":0, "...":"기존 필드 유지"}],
  "trades": [{
    "date":"2026-12-04", "at":"2026-12-04T12:12:00+09:00", "action":"BUY",
    "reason_code":"ENTRY_SCORE", "reason":"종합 점수 6점 ≥ 5 (매수 검토)",
    "signal":{"final_score":6,"composite":78.2,"rsi":41.2,"status":"매수 검토"},
    "fee_krw":262, "tax_krw":0, "net_pnl_krw":null, "hold_days":null, "...":"기존 필드 유지"
  }]
}
```
- `reason_code` 허용값: `ENTRY_SCORE` · `ENTRY_COLDSTART` · `ENTRY_RR` · `EXIT_SCORE` · `EXIT_STOP` · `EXIT_TAKE` · `EXIT_TRAILING`
- ⚠️ **금지 키 이름**: 검증기(`scripts/validate_snapshot.py`)가 모든 공개 JSON에서 `cash` · `total_krw` · `quantity` · `value_krw` · `cost_krw` 를 차단한다. 반드시 `sim_cash_krw` · `sim_total_krw` · `shares` 처럼 **sim 접두사**를 쓴다.

#### (B) `core/snapshot.py`
1. 상수 3개(`VIRTUAL_INITIAL_CAPITAL`·`MAX_SIM_POSITIONS`·`PER_SIM_POSITION_BUDGET`) → 기본값 dict 로 승격(기존 이름은 별칭으로 남겨 테스트 호환)
   ```python
   SIM_DEFAULTS = {
       "initial_capital_krw": 10_000_000, "max_positions": 5, "position_weight_pct": 18.0,
       "min_cash_krw": 400_000, "buy_score": 5, "cold_start_buy_score": 1,
       "take_profit_pct": 15.0, "stop_loss_pct": -7.0, "trailing_stop_pct": 0.0,
       "min_rr": 0.0, "reset_token": "",
       "fee_policy": {"buy_bps": 1.5, "sell_bps": 1.5, "tax_bps_kr": 20, "tax_bps_us": 0},
   }
   ```
2. `load_sim_config(path="sim_config.json")` — 파일 없으면 `SIM_DEFAULTS`, 잘못된 값은 기본값+warn. `reset_token` 이 직전 `prev_sim["reset_token"]` 과 다르면 **콜드 스타트**(포지션·거래·커브 초기화).
3. `_update_virtual_sim(..., sim_config=None)`
   - 매수: `budget = min(initial_capital_krw * position_weight_pct/100, sim_cash_krw)` → `shares = int(budget // unit_krw)`, `spent = shares*unit_krw`, `fee = int(spent * buy_bps/10000)` → `sim_cash_krw -= spent + fee`, 포지션에 `entry_fee_krw`, `peak_price` 저장
   - 매도: `수수료 = int(proceeds*sell_bps/10000)`, `세금 = int(proceeds*tax_bps/10000)`(KR만), `net_pnl_krw = proceeds - avg_price*shares - entry_fee_krw - 수수료 - 세금`
   - 트레일링: 매 실행마다 `peak_price = max(peak_price, cur_p)` → `trailing_stop_pct > 0` 이고 `(cur_p/peak_price-1)*100 <= -trailing` 이면 `EXIT_TRAILING`
   - `min_rr > 0` 이면 `signals[].risk_reward.rr < min_rr` 종목은 신규 편입 제외(§5.6 `entry_plan`)
   - `hold_days = (today - entry_date).days`, 각 trade 에 `at`(generated_at)·`signal` 스냅샷·`fee_krw`·`tax_krw`·`net_pnl_krw`
   - `stats` 계산: 청산 건수·승률·평균 보유일·실현손익 합(세후)·최고/최저 수익률·`mdd_pct`(equity_curve 기준)
   - `trades[:60]`(기존 30) · `equity_curve[-180:]`(기존 90)
4. `scripts/build_snapshot.py`: `--sim-config`(기본 `sim_config.json`, 없으면 무시) → `build_all_snapshots(..., sim_config_path=...)`
5. `scripts/reset_sim.py` 신규: `--token now` → `sim_config.json` 의 `reset_token` 을 ISO 시각으로 갱신(+`--commit` 옵션 시 커밋). **다음 정산에서 콜드 스타트**되므로 웹이 404를 보는 구간이 없다.
6. `scripts/validate_snapshot.py`: `_validate_sim` — `sim_version ∈ {1,2}`, v2면 `engine`·`strategy`(buy/sell list, fee_policy)·`stats` 필수, `trades[].reason_code` 문자열 검사. v1(구 파일)도 계속 통과해야 한다.

#### (C) 테스트 `tests/test_phase5_sim.py`
- [ ] 수수료 절사: 1,750,000원 매수 → `fee_krw == 262` (262.5 → int)
- [ ] 매도 세후: 1,780,000원 매도·평단 1,750,000·매수수수료 262 → `tax_krw == 3560`, `fee_krw == 267`, `net_pnl_krw == 1780000-1750000-262-267-3560`
- [ ] `reason_code` 4종(스코어·손절·익절·트레일링) 각각 발생 케이스
- [ ] `sim_config` 오버라이드: `max_positions=3` → 4번째 후보 미편입, `position_weight_pct=25` → 250만 예산
- [ ] `reset_token` 변경 → 포지션 0·거래 0·`equity_curve` 1점
- [ ] `stats.win_rate_pct` 계산(2승 1패 → 66.7)
- [ ] 기존 `pytest` 31건 + 신규 전부 통과

---

### 5.3 [P0] 모의투자 화면 개편 — 첫 화면이 “규칙과 사유”

#### (A) `docs/index.html` — 모의투자 탭을 3개 서브패널로
```html
<div class="sim-subnav" id="sim-subnav" role="tablist" aria-label="모의투자 화면">
  <button class="seg-btn active" data-sim-sub="summary">요약</button>
  <button class="seg-btn" data-sim-sub="trades">보유·거래</button>
  <button class="seg-btn" data-sim-sub="strategy">전략·설정</button>
</div>
```
- `#sim-panel-summary`: **전략 카드(`#sim-strategy-card`) + KPI + 차트 2개**
- `#sim-panel-trades`: 모의 보유 종목 + 거래 내역 + 통계 스트립
- `#sim-panel-strategy`: 전략 상세 · 설정/백테스트(§5.5)
- 데스크톱에서는 서브내비 숨기고 3패널 모두 표시:
  `@media (min-width:768px){ .sim-subnav{display:none} .sim-panel{display:block !important} }`

#### (B) 전략 카드 (모바일 첫 화면 — 스크롤 없이 보여야 함)
```
🧭 이 모의투자는 이렇게 돌아갑니다        [🔄 GitHub Actions · 평일 30분]
매수  종합 점수 ≥ 5
매도  점수 ≤ -5 · 손절 -7% · 익절 +15%
자금  1,000만 원 · 최대 5종목 · 1종목 18% (180만)
비용  수수료 0.015% · 거래세 0.20%(국내)
[규칙 자세히] [전략·설정에서 직접 바꿔 백테스트 →]
```
- 구현: `renderSimStrategy()` — `sim.strategy` 를 그대로 칩으로 렌더. **구 스냅샷(전략 블록 없음)** 이면 `core/snapshot.py` 기본값과 같은 문구를 하드코딩해 보여주고 우측에 `구 스냅샷 · 다음 갱신 후 표시` 배지.
- 엔진 배지: `github_actions` → `🔄 GitHub Actions · 평일 30분`, `pickle_live` → `⚡ 피클 실시간 · 5분`, 없음 → `⚙ 엔진 미상`

#### (C) 거래 내역 — 사유를 “배지 + 근거 숫자 + 펼치기”로
```
[매수] 셀트리온        +1,780,000원
  종합 점수 편입 · 12-04 12:12 · 점수 6 · RSI 42.1
  수수료 267원
  ▸ 사유 전문: 종합 점수 6점 ≥ 5 (매수 검토) · 거래량 1.9배 동반 · 손익비 2.1
```
- `reason_code` → 배지 색: 편입(초록) · 점수이탈/손절(파랑) · 익절(빨강) · 트레일링(주황) · 콜드스타트(회색)
- `at` 을 `MM-DD HH:mm` 로, `signal.final_score`·`signal.rsi` 를 함께. 청산이면 `세후 손익`·`보유 N일`
- 20건 제한 → **60건 + 「20건 더 보기」**, 필터(전체/매수/매도) 유지
- 거래 0건일 때: `오늘(KST) 정산에서 체결 없음 · 다음 갱신 {meta.generated_at+30분}` 문구

#### (D) 통계 스트립: `승률` · `평균 보유일` · `세후 실현손익` · `최대낙폭(MDD)` · `엔진` — `sim.stats` 없으면 `—`
- **누적 자산 추이 차트 주의**: 콜드 스타트 직후에는 `equity_curve` 점이 1개뿐이라 선이 안 보인다(2026-12-04 현재 1점). 점이 2개 미만이면 차트 대신 `스냅샷 누적 1일 — 내일부터 추이가 그려집니다` 안내를 넣는다(빈 차트 방치 금지).

#### (E) 피클 실시간 엔진 표기 (혼동 제거)
- 웹의 `sim.json` 은 **GitHub Actions 엔진**이다. 피클이 5분마다 도는 모의투자(토스 수수료·익절 +2.5%·손절 -2.0%·장중 다회전)는 **별도 엔진**이며 상태가 공개 저장소에 없다.
- `docs/data/sim_pickle.json` 이 **있으면** 요약 패널 상단에 두 번째 카드: `⚡ 피클 실시간 모의투자(5분 · 토스 수수료) — 공개 스냅샷` + 동일 KPI/거래 목록(최근 10건).
- 파일이 **없으면** 카드 자리에 한 줄: `⚡ 피클 실시간 모의투자는 비공개로 운용 중입니다(웹 미게시 · 필요하면 공개로 전환).`
- `sim_pickle.json` 스키마는 `sim.json` v2와 동일하되 `engine.id="pickle_live"`. 게시 여부는 **사용자 결정**(아래 결정 표).

---

### 5.4 [P0] 모의투자 체결 → 텔레그램 (`@Stock_Kwonbot`)

**경로**: n8n(주 경로, 저장소 파일만 추가하면 됨) → 텔레그램. `.github/workflows` 수정 없이 동작한다.

#### (A) `docs/n8n/n8n-sim-trade-alert.json` 신규
| 노드 | 타입 / typeVersion | 역할 |
|---|---|---|
| `Schedule (30m after snapshot)` | `scheduleTrigger` 1.2 · cron `10,40 0-6 * * 1-5` | KST 09:10~15:40 — Actions 커밋(07/37분) 뒤 3분 여유 |
| `Manual Test Trigger` | `manualTrigger` 1 | 수동 확인 |
| `Build Run Context (Manual)` | `code` 2 | `return [{json:{isManual:true}}]` |
| `HTTP: Fetch sim.json` | `httpRequest` 4.2 | `=https://raw.githubusercontent.com/hyosungkwon/stock-platform/main/docs/data/sim.json?t={{Date.now()}}` (캐시버스터) |
| `Code: Diff New Trades` | `code` 2 | 아래 JS — 신규 체결만 메시지로 |
| `IF: Has New Trade?` | `if` 1 | 0건이면 종료(조용히) |
| `Telegram (@Stock_Kwonbot)` | `telegram` 1.2 | `chatId: ={{ $env.TELEGRAM_CHAT_ID || 'REPLACE_WITH_CHAT_ID' }}`, `text: ={{ $json.message }}`, `disable_web_page_preview: true` |

`Code: Diff New Trades` 핵심 로직(그대로 붙여도 동작):
```js
const ctx = $('Build Run Context (Manual)').first().json;
const isManual = !!ctx.isManual;
const raw = $input.first().json;
const sim = typeof raw === 'string' ? JSON.parse(raw) : raw;
const trades = Array.isArray(sim.trades) ? sim.trades : [];
const fmt = (n) => Number(n || 0).toLocaleString('ko-KR');
const keyOf = (t) => [t.date, t.action, t.ticker, t.shares, t.price].join('|');

const sd = $getWorkflowStaticData('global');
const sent = sd.simSent || (sd.simSent = {});
const firstRun = Object.keys(sent).length === 0;

const sorted = [...trades].reverse();               // 오래된 체결부터
const fresh = sorted.filter((t) => !sent[keyOf(t)]);
for (const t of sorted) sent[keyOf(t)] = t.at || t.date;   // 전부 기록

let targets = fresh;
if (firstRun && !isManual) targets = [];            // 첫 정기 실행: 과거 폭탄 방지(기록만)
if (isManual) targets = fresh.length ? [fresh[fresh.length - 1]] : sorted.slice(-1);

const CODE = {ENTRY_SCORE:'종합 점수 편입', ENTRY_COLDSTART:'최초 시드 편입', ENTRY_RR:'손익비 통과 편입',
              EXIT_SCORE:'매도 신호', EXIT_STOP:'손절', EXIT_TAKE:'익절', EXIT_TRAILING:'트레일링 스톱'};
const out = targets.map((t) => {
  const buy = t.action === 'BUY';
  const at = String(t.at || t.date).slice(5, 16).replace('T', ' ');
  const lines = [
    `${buy ? '🔵' : '🔴'} 모의투자 ${buy ? '매수' : '매도'} · ${t.name}(${t.ticker})`,
    `체결가 ${fmt(t.price)} · ${fmt(t.shares)}주 · ${fmt(t.amount_krw)}원`,
    `사유: ${CODE[t.reason_code] || ''} ${t.reason || ''}`.trim(),
    t.signal ? `근거: 점수 ${t.signal.final_score}${t.signal.composite ? ` (종합 ${t.signal.composite})` : ''} · RSI ${Number(t.signal.rsi || 0).toFixed(1)}` : '',
    buy ? `수수료 ${fmt(t.fee_krw)}원`
        : `수수료 ${fmt(t.fee_krw)}원 · 세금 ${fmt(t.tax_krw)}원 · 세후손익 ${t.net_pnl_krw > 0 ? '+' : ''}${fmt(t.net_pnl_krw)}원`,
    `현금 ${fmt(sim.sim_cash_krw)}원 · 총자산 ${fmt(sim.sim_total_krw)}원 (${sim.return_pct > 0 ? '+' : ''}${sim.return_pct}%)`,
    `${at} KST · 엔진 GitHub Actions`,
  ].filter(Boolean);
  return { json: { message: (isManual && firstRun ? '✅ [모의투자 알림 연결됨]\n' : '') + lines.join('\n') } };
});

const cutoff = new Date(Date.now() - 7 * 864e5).toISOString().slice(0, 10);  // 7일 지난 키 정리
for (const [k, v] of Object.entries(sent)) if (String(v).slice(0, 10) < cutoff) delete sent[k];
return out;
```

#### (B) `docs/n8n/README.md` 에 절 추가
- 표: 노드·주기·판정·중복 방지 키(`date|action|ticker|shares|price`)
- 절차: Import → `Telegram` 노드 chatId 확인 → **Manual test 1회(`✅ [모의투자 알림 연결됨]`)** → Active
- 첫 정기 실행은 **조용히 기록만** 한다는 설명(과거 5건 도배 방지)
- L2: 메시지에 **계좌·실제 보유 수량 금지**, 가상 모의투자 수치만

#### (C) (선택) Actions 직발송 경로 — **PC에서만**
워크플로 스텝 제안(레포에 커밋은 PC가): 빌드 **전에** `git show HEAD:docs/data/sim.json > /tmp/prev_sim.json`, 빌드·검증 후 `python scripts/notify_sim_trades.py --prev /tmp/prev_sim.json --cur docs/data/sim.json` 로 diff → `TELEGRAM_TOKEN`/`TELEGRAM_CHAT_ID` Secret 으로 발송. n8n이 이미 돌면 **중복**이므로 둘 중 하나만 켠다.

#### (D) 합격 기준
- [ ] Manual test 1회 → 텔레그램 1건 수신, 같은 조건 재실행 → **0건**
- [ ] 다음 정산(30분)에서 신규 체결만 수신(기존 5건 재발송 없음)
- [ ] 체결 0건인 정산 → **메시지 없음**(n8n 실행 로그만)
- [ ] 메시지에 `사유`·`수수료`·`세후손익`·`점수/RSI`·`시각` 포함

---

### 5.5 [P1] 전략 설정 · 시작/초기화 · 백테스트 (모의투자 “세팅” 요구)

#### (A) 설정 UI (`#sim-panel-strategy`)
| 항목 | 컨트롤 | 기본값 | 저장 키 |
|---|---|---|---|
| 초기 자금 | 1,000만/5,000만/1억/직접 | 10,000,000 | `initial_capital_krw` |
| 1회 투자 비중 | 10~35% 슬라이더 | 18 | `position_weight_pct` |
| 최대 보유 | 3/5/8 | 5 | `max_positions` |
| 매수 기준 점수 | -10~10 슬라이더 | 5 | `buy_score` |
| 익절 | 3~30% | 15 | `take_profit_pct` |
| 손절 | -2~-15% | -7 | `stop_loss_pct` |
| 트레일링 | 0(끔)/3/5/8% | 0 | `trailing_stop_pct` |
| 수수료·세금 반영 | 토글 | 켬 | `fee_policy` |
| 유니버스 | 전체/국내/미국/감시 | 전체 | `universe` |
- 저장: `localStorage['stock_platform_sim_settings_v1']` (즐겨찾기와 같은 방식)
- 버튼: `▶ 이 설정으로 백테스트` · `↺ 기본값 초기화` · `📋 설정 JSON 복사`(`sim_config.json` 형식) · `🔗 설정 링크 복사`

#### (B) 브라우저 백테스트(즉시)
- 데이터: `charts.json.tickers[*].c` (252거래일 종가). 환율은 `market.json.usdkrw` **고정** 가정(화면에 명시)
- 신호는 점수 대신 **근사 점수**임을 반드시 표기: `MA5/MA20 정배열 ±1`, `MA20 상회 ±1`, `MACD hist ±2`, `RSI<30 +2 / <45 +1 / >70 -2`, `20일 고점 99% 근접 +1` → 합을 **−10~+10으로 정규화**(`round(sum*10/7)`)
- 루프: 60일째부터 매일 → 청산(익절·손절·트레일링·점수 ≤ -`buy_score`) → 진입(점수 ≥ `buy_score`, `max_positions`·현금 한도)
- 결과: 총수익률·승률·거래수·MDD·평균보유·**매매 일지 표(날짜·종목·매수/매도·가격·사유)** · 동일가중 바이앤홀드 대비
- 성능: 35종목×252일 **< 300ms**, 결정적(같은 입력 → 같은 출력)

#### (C) 정확 백테스트(서버)
`scripts/backtest_multifactor.py` 신규: §5.6 `mf_v1` 요인을 2년 일봉에 그대로 재생, 설정 JSON(`--config`)을 받아 요약을 `docs/backtest/latest.json`(검증기 대상 아님) 으로 출력. 웹은 이 요약을 “최근 정확 백테스트”로 표시하고, 버튼은 **설정 JSON 복사 + 실행 명령**을 보여준다(브라우저에서 레포에 쓸 수 없으므로).

#### (D) 엔진 초기화
- 화면의 `모의투자 다시 시작` 은 **로컬 백테스트 상태만** 초기화(즉시).
- GitHub Actions 엔진은 `python scripts/reset_sim.py --token now --commit` → 다음 정산에서 콜드 스타트(§5.2-B). 버튼 옆에 이 명령을 복사할 수 있게 둔다.

#### (E) 용어 고정
- “시작” = **백테스트 실행**(로컬) / “초기화” = **설정 기본값**(로컬) 또는 **엔진 콜드 스타트**(레포). 화면에서 두 개를 섞어 쓰지 않는다.

---

### 5.6 [P0] 전문가급 다중 팩터 채점 엔진 `mf_v1` (사용자 추가 요청)

**왜**: 지금 점수는 “오늘의 지표 몇 개를 더하고 빼는” 구조라 ①거래량이 동반된 반등인지 ②정배열 눌림목인지 역배열 낙폭인지 ③손익비가 맞는지 ④시장 대비 강한지가 점수에 **구조적으로** 반영되지 않는다. 전문가가 보는 순서(추세 → 거래량/수급 → 상대강도 → 손익비 → 리스크)를 **0~100 종합점수 + 6개 요인 점수**로 만든다.

#### (A) 파일 구조
| 파일 | 역할 |
|---|---|
| `core/factors.py` 신규 | 6요인 계산 함수(순수 pandas, Streamlit 미사용) + `compose_mf_score()` |
| `utils/indicators.py` | `get_trading_signals()` 가 `core.factors` 를 호출해 `signals[]`/`factors`/`composite` 를 채우고, 기존 `final_score` 는 **호환 매핑**으로 유지 |
| `docs/data/score_model.json` 신규 | 가중치·임계값·캡 — **웹·n8n·챗봇이 같이 읽는 단일 기준(SSOT)** |
| `scripts/backtest_multifactor.py` 신규 | `mf_v1` 정확 재생 |
| `docs/n8n/n8n-stock-chatbot-v5.json` | 챗봇이 `score_model.json` 가중치를 읽어 실시간 계산 |

#### (B) 요인 정의 (0~100, 높을수록 매수 우위)
| 요인 | 키 | 가중치 | 산식 요지 | 데이터 |
|---|---|---|---|---|
| **추세 구조 · 눌림목** | `trend` | 0.25 | `MA5>MA20>MA60` 정배열(+), `MA60` 기울기 20일(+), MA60 대비 위치, 20일 고점 근접도. **정배열 + RSI 35~50 + MA60 위 = 눌림목(가점)**, **역배열 + MA60 하락 + 20일 −10% 이하 = 낙폭과대(감점·캡)** | 종가 2년 |
| **거래량 · 거래대금** | `volume` | 0.20 | `V/VMA20`, `(C×V)/(20일 평균 거래대금)`, 5/20일 비율. **돌파·MACD 크로스와 동반(≥1.5배) = 진짜(+15~25p)**, **반등인데 <0.8배 = 가짜 반등(−8p)** | Close·Volume |
| **시장·섹터 상대강도** | `rs` | 0.20 | 20·60일 수익률 − 지수 수익률(국내 KOSPI/KOSDAQ, 미국 SPY), 섹터 지수 대비(있을 때). `rel_20>0`(+), `rel_20>+5%p`(++) | 종가·지수·`market.sectors` |
| **손익비 · 지지/저항** | `rr` | 0.15 | 지지 = max(최근 20일 저점, MA20, BB하단 중 가격 아래 최근접), 저항 = min(52주 고가, 60일 고점, 전고점). `stop%=(C−지지)/C`, `target%=(저항−C)/C`, `RR=target/stop`. RR≥2(+), <1(−) | High·Low·Close |
| **모멘텀 · 수급** | `momentum` | 0.10 | OBV 기울기(20일), MACD hist 방향, 52주 신고가 | Close·Volume |
| **변동성 · 리스크** | `risk` | 0.10 | ATR/가격, BB 폭 → 안정(+), 과변동(−). 단 손절폭 ≥ ATR×1.5면 감점 완화 | High·Low·Close |

#### (C) 합성 · 임계값 · 캡
```
composite = Σ (weight_i × factor_i)                 # 0~100
조정: 타임프레임 일치 ±3 · 지수 과매수(RSI>75) −5 · 고변동성 −5
캡 : 낙폭과대(falling_knife) → composite = min(composite, 45)
     손익비 RR < 1.0 → composite = min(composite, 60)      # ‘떨어지는 칼날’ 매수 차단
final_score = clamp(round((composite - 50) / 5), -10, 10)   # 기존 계약 유지
상태: composite ≥ 90 적극매수 / ≥ 75 매수검토 / ≤ 25 매도검토 / ≤ 10 적극매도
```
- **호환**: `final_score` 스케일을 그대로 두므로 웹 배지·모의투자 임계값(±5)·n8n v5 판정이 **한 줄도 안 바뀌고** 동작한다.
- **전환 검증**: 1주일간 `signals.json` 에 `final_score`(mf) + `final_score_legacy`(기존) **병기** → 같은 종목·같은 날 두 점수와 이후 5일 수익률을 비교표로 낸다(사용자는 숫자 비교를 선호).

#### (D) `signals.json` 추가 필드(종목마다)
```json
"score_model": "mf_v1", "composite": 78.2, "final_score_legacy": 3,
"factors": {
  "trend":   {"score": 82, "weight": 0.25, "notes": ["5>20>60 정배열", "MA60 상승 +1.8%"]},
  "volume":  {"score": 74, "weight": 0.20, "notes": ["거래량 1.9배 동반"]},
  "rs":      {"score": 66, "weight": 0.20, "notes": ["코스피 대비 20일 +2.0%p"]},
  "rr":      {"score": 70, "weight": 0.15, "notes": ["RR 2.1"]},
  "momentum":{"score": 61, "weight": 0.10, "notes": ["OBV 상승"]},
  "risk":    {"score": 55, "weight": 0.10, "notes": ["ATR 4.0%"]}
},
"risk_reward": {"support":1318000,"resistance":1502000,"stop_pct":6.7,"target_pct":6.4,"rr":0.96},
"relative_strength": {"index":"KOSPI","ret_20":4.2,"index_ret_20":1.1,"rel_20":3.1,"rel_60":-0.4},
"entry_plan": {"buy_zone":[1340000,1360000],"stop":1280000,"target":1480000,"rr":1.8,"size_pct":18},
"flags": ["volume_confirmed","pullback_in_uptrend"]
```
- `flags` 허용값: `volume_confirmed` · `volume_divergence` · `fake_rebound` · `pullback_in_uptrend` · `falling_knife` · `overheated` · `near_52w_high`
- `scripts/validate_snapshot.py`: `score_model` 있으면 `factors` 6키·`risk_reward`·`entry_plan` 필수 검사(없는 구버전 파일은 통과)

#### (E) `docs/data/score_model.json` (웹·n8n 공용, 2KB 이하)
```json
{"model":"mf_v1","version":1,
 "weights":{"trend":0.25,"volume":0.20,"rs":0.20,"rr":0.15,"momentum":0.10,"risk":0.10},
 "thresholds":{"strong_buy":90,"buy":75,"sell":25,"strong_sell":10,"rr_min_entry":1.0},
 "caps":{"falling_knife":45,"low_rr":60},
 "adjust":{"tf_agree":3,"index_overbought":-5,"high_volatility":-5},
 "notes":"웹 상세·모의투자 편입·n8n 챗봇이 같은 가중치를 쓴다"}
```

#### (F) 웹 UI — “다중 팩터 스코어보드” (종목 상세, 기존 `#detail-metrics` 위)
- 6개 가로 막대(요인명·점수·가중치) + 종합 `78.2` 큰 숫자 + 상태 배지
- 아래 3줄: `손익비 2.1 (지지 131.8만 / 저항 150.2만)` · `코스피 대비 20일 +2.0%p` · `거래량 1.9배 동반`
- `flags` 를 경고 칩으로: `⚠ 낙폭과대(역배열)` · `⚠ 거래량 미동반` · `✅ 정배열 눌림목`
- 신호 판단 근거(`#detail-reasons`)는 요인별 notes 를 그대로 인용(문장 새로 짓지 않는다)

#### (G) 모의투자·텔레그램과 같은 기준 공유
- 모의투자 편입: `composite ≥ thresholds.buy` (= `final_score ≥ 5`) **AND** `entry_plan.rr ≥ 1.0`
- 청산: `composite ≤ thresholds.sell` 또는 기존 손절·익절·트레일링
- 체결 `reason` 에 상위 2요인을 붙인다: `종합 78.2(추세 82·거래량 74) · RR 1.8`
- 텔레그램 메시지 `근거:` 줄도 같은 문구 사용(§5.4-A)

#### (H) n8n 챗봇 v5
- `HTTP: Fetch score_model.json`(10분 캐시) → 실시간 계산 가능한 요인(`trend`·`volume`·`momentum`·`risk`·`rs`)을 JS 로 계산, `rr` 은 최근 60일 고저로 계산 → **같은 가중치**로 `composite`
- 응답에 `종합 78 / 100 (추세 82 · 거래량 74)` 처럼 **요인 분해**를 반드시 포함(지금처럼 “관망인데 매수 우위” 같은 이중 표기 금지)
- 스냅샷 기반 값과 실시간 값이 다르면 `(실시간)` 표기

#### (I) 테스트 · 합격 기준
- [ ] `tests/test_phase5_factors.py` — 6요인 각각 손계산 케이스 1건(정배열 눌림목 / 역배열 낙폭 / 거래량 동반 돌파 / 거래량 미동반 반등 / RR 2.0 / RR 0.8)
- [ ] `final_score = clamp(round((composite-50)/5), -10, 10)` 매핑 표 11개 값 일치
- [ ] 낙폭과대 종목이 RSI 25여도 `composite ≤ 45`(가짜 매수 신호 0건)
- [ ] `score_model.json` 변경 없이 코드 가중치가 하드코딩돼 있지 않음(리뷰 체크)
- [ ] 35종목 빌드 시간 **+20% 이내**, `signals.json` 200KB 미만 유지
- [ ] 웹 상세·모의투자 거래 사유·챗봇 응답의 요인 점수가 **같은 종목에서 ±2 이내**(스냅샷 vs 실시간 차이)

---

### 5.7 [P2] 마무리 고도화 — ✅ DONE (2026-12-04)
- [x] 점수 **신선도 표시**: 상세 헤더에 `🕒 지표 기준 MM-DD HH:mm KST · 다음 갱신 +30분` 표시 추가
- [x] 시장 탭 모바일 우선순위: `<768px`에서 주요 지수 4개 + 신호 분포 우선 노출, 나머지 지수/시장 흐름/섹터 히트맵/TOP 10 접기·펼치기 지원
- [x] 섹터별 상대강도용 종목↔섹터 매핑 확대(`core/market.py::TICKER_SECTOR_MAP` 35종목+) 및 `core/factors.py::score_relative_strength` 섹터 대비 수익률 반영
- [x] `.github/workflows/snapshot.yml` `push(watchlist.json, sim_config.json)` 트리거 + `concurrency` 큐잉 추가, `docs/backtest/latest.json` 첫 실행 완료

---

### 5.8 커밋 분할 · 검증 · 완료 조건

| # | 커밋 | 커밋 메시지 | 파일 |
|---|---|---|---|
| A | ✅ `e5b866e` | `feat(web): 모바일 종목 마스터-디테일 전환` | `docs/index.html` · `docs/style.css` · `docs/app.js` |
| B | ✅ `7478853` | `feat(sim): 전략·사유 메타데이터(sim v2)와 수수료 반영` | `core/snapshot.py` · `scripts/build_snapshot.py` · `scripts/reset_sim.py` · `scripts/validate_snapshot.py` · `tests/test_phase5_sim.py` |
| C | ✅ `68d47aa` | `feat(web): 모의투자 규칙·사유·통계 화면 개편` | `docs/index.html` · `docs/style.css` · `docs/app.js` |
| D | ✅ `bc5a7fe` | `feat(sim): 전략 설정·로컬 백테스트·초기화` | `docs/app.js` · `docs/style.css` · `docs/index.html` |
| E | ✅ `38d5c37` | `feat(n8n): 모의투자 체결 텔레그램 알림 워크플로` | `docs/n8n/n8n-sim-trade-alert.json` · `docs/n8n/README.md` |
| F | ✅ `6f6aeb1` | `feat(score): 전문가형 다중 팩터 엔진 mf_v1` | `core/factors.py` · `utils/indicators.py` · `core/snapshot.py` · `scripts/validate_snapshot.py` · `docs/data/score_model.json`(빌더 산출) · `scripts/backtest_multifactor.py` · `docs/n8n/n8n-stock-chatbot-v5.json` · `tests/test_phase5_factors.py` · `docs/` |
| G | ✅ (현재 커밋) | `docs: Phase 5 반영 README·지시서 갱신` | `README.md` · `GEMINI_NEXT_TASKS.md` |

**각 커밋 전 공통 검증**
```bash
git pull --rebase
python -m pytest -q                                   # 기존 31 + 신규 전부
python scripts/build_snapshot.py --out docs/data --max-tickers 35 --no-cache
python scripts/validate_snapshot.py --dir docs/data    # VALIDATION PASSED
python -m http.server -d docs 8000                     # 390px / 1280px 눈 확인
```

**Phase 5 완료 조건(DoD)**
- [x] §5.1 모바일 마스터-디테일 전환·뒤로가기·스크롤 복원 구현 완료 (`e5b866e`)
- [x] `sim.json` 에 `engine`·`strategy`·`stats`·`reason_code`·`fee_krw` 실데이터 생성 확인 (`6f6aeb1`)
- [x] 모의투자 탭 첫 화면에 매수·매도 규칙 4줄 + 엔진 배지 + 1점 추이 안내 구현 (`68d47aa`)
- [x] 거래 내역 펼치기(`사유 전문 보기`) + `점수·RSI·수수료·세후손익` 표시 (`68d47aa`)
- [x] 설정 변경 → 브라우저 로컬 백테스트(<300ms) + 매매 일지 표 + `↺` 기본값 복귀 (`bc5a7fe`)
- [x] `docs/n8n/n8n-sim-trade-alert.json` 런타임 검증(Manual 1건 / 재실행 0건 / 첫 정기 0건 / 신규만 1건) 통과 (`38d5c37`) — NAS n8n 임포트·Publish는 사용자 적용
- [x] `signals.json` 에 `composite`·`factors` 6키·`entry_plan` 존재, `final_score` −10~+10 정수 유지 (`6f6aeb1`)
- [x] `docs/data/score_model.json` 빌더 산출 및 웹·`n8n-stock-chatbot-v5.json` 공용 로드 (`6f6aeb1`)
- [x] `pytest` **43 passed, 0 skipped**, `VALIDATION PASSED`, L2 금지 키 0건 (`signals.json` 129.0KB < 200KB)

---

## 0. 완료된 것 — 다시 구현하지 말 것

| Phase | 커밋 | 내용 |
|---|---|---|
| Phase 1 | `6ca739e` | GitHub Pages 정적 웹앱(`docs/`) + Actions L1 스냅샷 파이프라인(`.github/workflows/snapshot.yml`) |
| Phase 2 | `b7d1cb0` | n8n v5 워크플로(`docs/n8n/n8n-stock-alert-v5.json`) + `scripts/check_tickers.py` 이관 |
| Phase 3 | `2795b58` | NAS FastAPI 허브(`hub/`), SweetHome 연동 총자산·준비도(`hub/calc/networth.py`), `DATA_DIR`·배치 평가 |
| Phase 4 | `10e152a` | Gemini LLM 어댑터(`utils/llm.py`), 지연 import, 요구사항 3분할, `docs/data/ai_brief.json` |
| **Phase 3.5** | **`26e65ef`** | **작업 2·3·4 구현 + 작업 1-4(검증기 L2 키 확장)** — 아래 §0-1 참고 |

**지금 실제로 존재하는 산출물**
- 웹 3탭(시장 · 종목 · 모의투자) + AI 브리핑 카드, 모바일 하단 탭바. `docs/index.html`, `docs/app.js`, `docs/style.css`
- **상단 앱 링크 바**: `🏠 SweetHome` · `🧩 앱 모음(포털)` — 새 탭(`target="_blank" rel="noopener"`), 600px 이하에서는 아이콘만(터치 44px). 푸터에도 같은 링크.
- `docs/data/`: `meta.json` · `market.json` · `signals.json`(35종목) · `charts.json` · `sim.json` · `ai_brief.json` — **2026-12-04 03:11 KST 생성분**(Actions 첫 실행)
- `hub/calc/networth.py`의 `fetch_sweethome_tx()` — SweetHome `tx_41463.json` 3년 실거래 시세
- `watchlist.json` 선택 필드 `holding` · `tpPrice` · `slPrice` + n8n v5 익절/손절 판정

### 0-1. 2026-12-04 03:11~03:15 KST 실행 결과 (Pickle)

| 항목 | 결과 | 증거 |
|---|---|---|
| `snapshot.yml` 첫 실행 | ✅ **success 40초** (workflow_dispatch) | run `47170944888`, 18:11:24Z~18:12:04Z |
| 빌드 | ✅ 종목 35개 · 감시 2 · 지수 7 · 모의보유 5, 실패 0 | 로그 `빌드 성공 — 종목 35개…`, `--no-cache` 기준 8.2초 |
| 검증 | ✅ `VALIDATION PASSED: docs/data (5개 핵심 스냅샷 정상, L2 누출 없음)` | 같은 run `Validate snapshots` 스텝 |
| 커밋 | ✅ `b9b899b chore(snapshot): 2026-12-03T18:11:57Z`, `docs/data` 5파일만(509+/509-) | `git push 26e65ef..b9b899b` |
| 라이브 반영 | ✅ `meta.json.generated_at = 2026-12-04T03:11:48+09:00`, Pages deploy success | run `47171053106` |
| L2 누출 | ✅ `quantity`·`value_krw`·`cost_krw`·`pnl_krw`·계좌번호 0건 | 스냅샷 diff grep |
| Gemini 브리핑 | ⬜ **키 미등록** — 로그 `GEMINI_API_KEY:` 빈 값, `ai_brief.json`은 `provider: rule / source: fallback` 유지 | `Build daily AI market brief` 로그 |
| 정기 스케줄 3회 | ⬜ 미확인 — 정기 cron은 **2026-12-04부터 평일 장중 30분마다**(`37 22 * * 0-4` · `7,37 0-5 * * 1-5` · `7,47 6 * * 1-5`) | 워크플로 `snapshot.yml` |

---

## 작업 1. `snapshot.yml` 검증 (P0) — 대부분 완료, Secret만 남음

**상태: ✅ 첫 실행·빌드·검증·커밋·L2 차단 확인 / ⬜ `GEMINI_API_KEY` 등록·정기 3회 확인**

- [x] 1. 첫 실행 결과 확인 — run `47170944888` success, 3개 스텝 모두 success
- [x] 2. 성공 판정 3개
  - Build: `[SNAPSHOT]` 35종목, 실패 0 → `빌드 성공 — 종목 35개, 감시 2개, 지수 7개, 모의보유 5개`
  - Validate: `VALIDATION PASSED`
  - Commit: `chore(snapshot): 2026-12-03T18:11:57Z` → `docs/data`만 변경
- [ ] 3. **Gemini 브리핑 켜기 (사용자 작업)** — GitHub 웹 `Settings → Secrets and variables → Actions → New repository secret`
  - `GEMINI_API_KEY` 등록, Variables에 `GEMINI_MODEL`(예: `gemini-2.5-flash`) — 워크플로는 `vars.GEMINI_MODEL`을 읽음
  - 키가 없어도 워크플로는 실패하지 않음(폴백 유지). 등록 후 **다음 날** 첫 실행에서 `provider: gemini`가 되는지 확인하면 됨(`build_ai_brief.py`는 날짜당 1회만 호출)
- [x] 4. **L2 누출 0건** — `scripts/validate_snapshot.py`에 `WATCHLIST_FORBIDDEN_KEYS` 추가
  - `watchlist.json`·`signals.json watchlist[]`에 대해 `quantity`·`shares`·`avg_price`·`buy_price`·`value_krw`·`cost_krw`·`pnl_krw`·`account*` 차단 + `holding`(bool)·`tpPrice`/`slPrice`(숫자) 타입 검사
  - ⚠️ **`sim.json`에는 적용하지 않음**: 가상 모의투자 `positions[]`가 `shares`·`avg_price`를 정당하게 쓰기 때문. `avg_price`를 전역 금지 키로 올리면 가상 모의투자 스냅샷이 매번 실패한다.
- [x] 5. **실행 시간 여유** — 전체 40~49초(빌드 8~18초), `timeout-minutes: 15` 대비 충분. `--max-tickers 35` 유지.
- [ ] 6. 정기 스케줄 3회 success 확인 — 2026-12-04 오전(07:30·09:05 KST) 미실행 확인 → **비피크 cron(`37 22` · `7,37 0-5` · `7,47 6` UTC = `07:37` · `09:07~14:37` · `15:07`·`15:47` KST) 분산 + `actions/checkout@v7` · `actions/setup-python@v7`(Node 24) 적용 완료**, 이후 정기 실행 확인 필요
  - **2026-12-04 변경: 스냅샷 주기를 `하루 3회` → `평일 장중 30분마다`로 확대.** 평일 장전 `07:37` · 장중 `09:07~14:37`(매시 :07·:37) · 마감 `15:07`·`15:47` KST = 평일 15회/일. UTC `:00`·`:30` 피크를 피해 `:07`/`:37`/`:47`로 분산. 주말은 실행하지 않는다(`* * 0-4`·`* * 1-5`). Actions 무료 한도: 공개 저장소라 실행 시간 과금 없음.

---

## 작업 2. `watchlist.json` 매도(익절·손절) 알림 — ✅ DONE

**상태: ✅ 스키마·n8n 판정·웹 배지·검증기·테스트 완료 / ⬜ n8n 화면 임포트·Publish(사용자)**

**스키마(하위 호환 — 기존 필드 그대로, 선택 필드만 추가)**
```json
{"code":"005930","name":"삼성전자","buy1":198000,"buy2":195000,
 "tp_pct":2.5,"sl_pct":-2.0,"surgePct":3.0,"dropPct":-2.5,
 "holding":true,"tpPrice":203000,"slPrice":192000}
```
| 필드 | 타입 | 의미 |
|---|---|---|
| `holding` | boolean | 실제 보유 중인 감시 종목. **`true`일 때만** 매도 알림 |
| `tpPrice` | number(원) | 절대 익절선. `price >= tpPrice` → `🟥 [익절]` |
| `slPrice` | number(원) | 절대 손절선. `price <= slPrice` → `🟥 [손절]` |

- [x] 1. 스키마 정의 — 수량·평단·평가액은 여전히 **금지**(공개 저장소, L2). `docs/n8n/README.md`에 표 추가
- [x] 2. `docs/n8n/n8n-stock-alert-v5.json`의 `Code: Evaluate Price Alerts`에 매도 판정 추가
  - `holding === true && tpPrice > 0 && price >= tpPrice` → `🟥 [익절]`, `holding === true && slPrice > 0 && price <= slPrice` → `🟥 [손절]`
  - 중복 방지 키 `code_tp` / `code_sl` (KST 날짜 변경 시 리셋, 기존 패턴 동일)
  - **`holding`이 없으면 매수선·급등·급락만 동작** (기존 watchlist.json 그대로 사용 가능)
- [x] 3. `core/snapshot.py` — `enrich_watchlist()`로 분리해 새 필드가 `signals.json watchlist[]`에 그대로 통과됨을 테스트로 고정. `docs/app.js`는 `holding:true`에 `보유` 배지 + `tpPrice`/`slPrice`가 있으면 금액으로 표시
- [x] 4. 테스트 — `tests/test_phase2.py`(JSON 규칙 + `quickjs`/`node` 런타임 실행: 익절 1회 → 같은 날 재실행 0건 → holding 없음 0건), `tests/test_snapshot_phase1.py`(스키마·pass-through·L2 차단·타입) — 전체 `31 passed`
- [x] 5. **n8n 반영(사용자)** — v5 적용 완료 확인 (2026-12-04)
- [ ] 6. 실제 보유 종목에 `holding`/`tpPrice`/`slPrice` 값을 넣는 것은 **사용자 결정** (임의로 보유 사실을 쓰지 않음)

---

## 작업 3. SweetHome `tx_41463.json` 연동 — ✅ DONE

**상태: ✅ 구현·테스트 완료 / ⬜ NAS 배포 후 실데이터 확인(사용자)**

**구현 (`hub/calc/networth.py`)**
- `fetch_sweethome_tx(lawd="41463", complex_id=1040, area=84.92, tol=0.5, …)`
  - URL `{sweethome_base_url}/tx_41463.json`, 행 규격 `[id, unit_type_id, 계약일, 가격(만원), 층, 전용면적, 거래유형, 해제여부]`
  - **해제(1) 제외 · 직거래(거래유형 1) 제외 · 전용면적 84.92㎡ ±0.5 밖 제외**
  - 캐시 `HUB_DATA_DIR/cache/tx_41463.json` (NAS `/volume1/docker/hub/data/cache`), **24시간 TTL**
  - 실패 시 직전 캐시(`origin: stale_cache`) → 캐시도 없으면 `None`(기존 `latest.json` 경로 유지)
- `home.market` 추가 필드: `median_3m_krw` · `median_prev3m_krw` · `chg_pct` · `median_3y_krw` · `median_by_year` · `min_52w_krw` · `max_52w_krw` · `recent3[]` · `anchor_date` · `source` · `cache` · `counts`
- `home.target_vs_median_pct` = 목표가 / 3개월 중위 − 1 (%)
- `home.source.latest_tx`·`latest_tx_krw`도 tx 최신 거래로 갱신(급매 여부는 `latest.json` 유지)
- 아침 브리핑(07:31 텔레그램)에 `• 시세: 3개월 중위 9억 7,000만 원 (전분기 +2.1%) · 목표가 대비 +0.0%` 한 줄 추가(1건 유지)
- `hub/main.py` `/refresh`가 tx를 함께 조회, `hub/config/home.json`에 `lawd_code`·`area_tol_m2` 추가
- **§5.2 계산식(LTV 40% · 최대 대출 3.88억 · 필요자본 6.16억)은 그대로** — tx는 필드 추가만

**실측값 (2026-12-04 03:05, 라이브 `tx_41463.json` 789KB)**

| 항목 | 값 |
|---|---|
| 유효 거래(1040, 84.92㎡±0.5) | 94건 (2024-01 ~ 2026-11) |
| 3개월 중위 | **9억 7,000만 원** (5건, 2026-08-22~11-20) |
| 전분기 중위 | 9억 5,000만 원 (9건) → `chg_pct` **+2.11%** |
| 연도별 중위 | 2024 **7억 7,950만** → 2025 **8억 500만** → 2026 **9억 3,000만** |
| 52주 최저/최고 | 8억 3,000만 / 10억 2,800만 |
| 최근 3건 | 2026-11-20 9억 7,000만(23층) · 2026-10-06 10억 2,800만(23층) · 2026-09-08 10억 2,700만(8층) |
| 목표가(9.7억) 대비 | **0.0%** (목표가 = 3개월 중위) |

- [x] `median_by_year`가 2024 7.79억 → 2025 8.0억 → 2026 9.3억 흐름으로 산출
- [x] `recent3`가 tx 최신 3건과 일치(해제·직거래 제외)
- [x] tx 실패 시 캐시 → `latest.json` 순 폴백(테스트 `test_tx_fetch_cache_fallback`)
- [ ] NAS RAM 70% 미만 유지 확인 — 컨테이너 메모리 상한 256MB 유지 권장(`tx` 789KB 파싱은 1회성, 상시 보관 없음)
- [x] 테스트 3건 + 연동 1건: `tests/test_phase3.py` (`pytest` 31 passed)
- [x] **웹 준비도 게이지(`networth_public.json`) 비공개 유지 확정** — 사용자 결정(③ 비공개 유지, 공개 페이지 게이지 숨김 유지)

---

## 작업 4. 상단 앱 이동 링크 — ✅ DONE

**상태: ✅ 완료 (포털이 라이브가 되어 두 링크 모두 활성)**

- [x] `docs/index.html` topbar `brand` 오른쪽 `.app-links` — `🏠 SweetHome` → <https://hyosungkwon.github.io/sweethome/>, `🧩 앱 모음(포털)` → <https://hyosungkwon.github.io/>
  - 포털 루트가 **HTTP 200**으로 라이브라 `aria-disabled`·`title="준비 중"`은 쓰지 않음(404 방지 조건 해소)
- [x] 모바일 하단 탭바는 **3개(시장·종목·모의투자) 그대로**
- [x] `docs/style.css` `.app-links` / `.app-link`(min 44×44, gap 8px) + `.footer-app-links`, **600px 이하에서 라벨 숨김**
- [x] 390px·360px 가로 넘침 0 (라이브 DOM 측정: 390/360/320 모두 `scrollWidth == clientWidth`, brand 171 + links 96 + padding 32 + gap 12 = 311px ≤ 320px)
- [x] 새 탭(`target="_blank" rel="noopener"`) 확인, `README.md` "관련 앱" 표 추가

---

## 사용자 결정이 필요한 것 (Gemini·Pickle이 임의로 정하지 말 것)

| 항목 | 현재 | 결정할 사람 |
|---|---|---|
| `GEMINI_API_KEY` Secret | **미등록 확정**(워크플로 로그 `GEMINI_API_KEY:` 빈 값) | 사용자 — GitHub 웹에서 등록 |
| `docs/data/networth_public.json` 게시 경로 | **③ 비공개 유지 확정** (준비도 게이지 숨김) | 결정 완료 (2026-12-04) |
| n8n 워크플로 반영 | **v5 적용 완료** | 완료 (2026-12-04) |
| `watchlist.json`의 `holding`/`tpPrice`/`slPrice` 실제 값 | 없음(15종목 매수선 중심) | 사용자 — 실제 보유 종목·평단 기준으로 입력 시 반영 |
| **피클 실시간 모의투자(5분·토스 수수료)를 웹에 공개할지** | 현재 **비공개**(상태는 워크스페이스 `state/portfolio.json`, 공개 저장소에 없음) → 웹에는 “비공개 운용 중” 한 줄만 | 사용자 — 공개로 정하면 `docs/data/sim_pickle.json` 게시(§5.3-E) |
| **모의투자 기본 설정**(초기 1,000만 · 1종목 18% · 최대 5 · 손절 -7% · 익절 +15% · 트레일링 0) | 지금 하드코딩된 값 그대로 `sim_config.json` 기본값 | 사용자 — 바꾸면 `sim_config.json` 에 반영 |
| **체결 알림 주기·대상** | 30분 · `@Stock_Kwonbot` · 신규 체결만 | 사용자 |
| **점수 모델 전환** | `mf_v1` 을 `final_score` 로 쓰되 1주일간 `final_score_legacy` 병기 비교 | 사용자 — 비교표 본 뒤 확정 |

---

## 하지 말 것

- **`.github/workflows/*.yml` 푸시는 PC에서만.** Pickle 쪽 GitHub App에는 `workflows` 권한이 없어 거부된다(403). 워크플로 수정은 PC 커밋으로.
  (`gh workflow run`으로 기존 워크플로를 **실행**하는 것은 가능 — 2026-12-04 확인)
- `watchlist.json`에 실제 수량·평단·평가액·계좌 정보를 넣지 않는다(공개 저장소, L2 금지).
- `docs/data/*.json`을 손으로 편집하지 않는다. 반드시 `scripts/`로 생성한다.
- `core/`·`scripts/`에서 `streamlit`을 import하지 않는다(NAS·Actions에서 깨진다).
- 웹 빌드가 `watchlist.json`을 **쓰지** 않는다(알림 자동화 소유).
- `git push --force` 금지. 공개 문서에 전화번호·집주소·서버 주소를 남기지 않는다.
- **`docs/data/*.json` 새 키에 `cash` · `total_krw` · `quantity` · `value_krw` · `cost_krw` 를 쓰지 않는다** — `scripts/validate_snapshot.py` 가 공개 JSON 전체에서 차단한다(`sim_cash_krw` · `sim_total_krw` · `shares` 처럼 `sim` 접두사 사용).
- 모의투자 규칙을 **화면 문구로만** 두지 않는다 — SSOT는 `sim.json.strategy` · `sim_config.json` 이고 화면은 그것을 읽어 표시만 한다.
- 점수 가중치를 `docs/app.js`·n8n JS·`core/factors.py` 에 **각각 하드코딩하지 않는다** — `docs/data/score_model.json` 만 고친다.
- 모의투자 체결 알림을 n8n과 Actions **양쪽에서 동시에** 켜지 않는다(중복 발송).
- 모바일 개편에서 `scrollIntoView` 로 상세로 이동하는 방식을 **되살리지 않는다**(sticky 탑바에 가린다).

---

## 검증 치트시트

```bash
# 0) 최신화
git pull --rebase

# 1) 로컬 스냅샷 생성·검증 (Streamlit 없이)
pip install -r requirements-snapshot.txt
python scripts/build_snapshot.py --out docs/data --max-tickers 35 --no-cache
python scripts/validate_snapshot.py --dir docs/data

# 1-1) 전체 테스트 (31 passed 기준)
pip install fastapi uvicorn httpx pytest pandas numpy yfinance streamlit plotly quickjs
python -m pytest -q

# 2) 로컬 화면 확인
python -m http.server -d docs 8000

# 3) Actions 상태
gh run list -R hyosungkwon/stock-platform --limit 5
gh workflow run snapshot.yml -R hyosungkwon/stock-platform --ref main   # 수동 실행(허용됨)
gh run view <run_id> -R hyosungkwon/stock-platform --log-failed

# 4) 라이브 확인
curl -s https://hyosungkwon.github.io/stock-platform/data/meta.json | head -20
curl -s -o /dev/null -w "%{http_code}\n" https://hyosungkwon.github.io/stock-platform/

# 5) L2 누출 0건
grep -o '"\(quantity\|value_krw\|cost_krw\|pnl_krw\|avg_price\)"' docs/data/*.json | sort -u
#   ※ sim.json(가상 모의투자)의 avg_price는 정상 — 실제 보유 L2가 아니다.

# 6) NAS 허브 tx 연동 단위 테스트
python -m pytest tests/test_phase3.py -q

# 7) 커밋
git add -A && git commit -m "feat(v1.x.x): ..." && git push origin main
```

*기준 코드 `0b57b02`(2026-12-04 12:40 KST Phase 5 작성) · 직전 스냅샷 `b9b899b` · 스냅샷 주기 `평일 장중 30분마다`(장전 07:37 · 마감 15:47 KST) · 다음 확인: Phase 5 커밋 A→G, 그 뒤 `GEMINI_API_KEY` 등록 후 첫 정기 실행 확인*
