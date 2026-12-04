# GEMINI_NEXT_TASKS.md — stock-platform 다음 작업 지시서

> **읽는 사람**: PC에서 Antigravity(`agy`) / Gemini CLI로 이 저장소를 구현하는 작업자.
> **먼저 읽을 것**: `README.md` → `ROADMAP_NAS_WEB.md`(특히 §2.4 공개 등급, §7 Phase별 체크리스트) → 이 문서.
> **작성 기준**: 2026-12-04 15:35 KST · 코드 `9f52ffd`(main) · 라이브 <https://hyosungkwon.github.io/stock-platform/> 를 **390px·1920px 두 뷰포트에서 직접 측정**한 결과 기준(§6.0).
> **작업 순서**: **Phase 6(§6.1~6.8)만** 한다. 한 커밋 = 한 항목, 매 커밋마다 `git pull --rebase` → 검증 → 커밋 → `git push origin main`. Phase 1~5는 **완료됨**(맨 아래 §완료된 것) — 다시 만들지 않는다.

---

## 🚀 Phase 6 — 웹 UI 전면 정돈 · 웹 종목관리 · 종목별 실시간 AI 분석 (2026-12-04 신규)

> **사용자 요청 요지**: "지금 페이지 구성이 너무 난잡하다. 전체를 분석해서 PC Gemini가 바로 구현할 수 있게 지시서로 정리해줘." → 이 문서는 그 요청의 결과물이다.
>
> **이 라운드의 완료 정의(한 줄)**: 폰 390px에서 ① 첫 화면(요약)이 **1.2화면 이내**로 끝나고, ② 관심종목이 **별도 탭**에서 카드 1장당 **숫자 6개 이하**로 정리되며, ③ **웹에서 종목을 추가·수정·삭제**해 `watchlist.json`이 실제로 커밋되고, ④ 종목마다 **사전 생성 AI 코멘트**와 **버튼 한 번의 실시간 AI 정밀 분석**이 뜨고, ⑤ `watchlist.json`·`signals.json`·`sim.json` 스키마가 **한 글자도 깨지지 않아** NAS n8n 3개 워크플로가 그대로 돈다.
>
> **이번 라운드 제약**
> - `.github/workflows/*.yml` 은 Pickle 쪽 GitHub App 권한으로 **푸시 불가(403)** → 워크플로 수정은 **PC에서만**. (기존 워크플로 **실행**은 `gh workflow run` 으로 가능)
> - `docs/data/*.json` **수동 편집 금지** — 반드시 `scripts/` 로 생성한다. 단 `docs/data/stock_ai_briefs.json` 은 §6.5의 새 스크립트가 만든다.
> - 실제 수량·평단·계좌(L2) 금지. `scripts/validate_snapshot.py` 의 `FORBIDDEN_L2_KEYS` / `WATCHLIST_FORBIDDEN_KEYS` 를 통과해야 한다.
> - 커밋은 §6.8의 **8개 단위(A~H)** 로 나눈다. 한 번에 다 밀지 않는다(되돌리기 쉬움).
> - **이번 라운드에서 `watchlist.json` 쓰기가 처음 허용된다** — 단 §6.4의 경로(GitHub Contents API + 사용자 본인 PAT)로만. 서버·Actions·Pickle이 대신 쓰지 않는다.

---

### 6.0 실측 진단 — "왜 난잡한가" (라이브 DOM 측정값)

측정 환경: 라이브 `https://hyosungkwon.github.io/stock-platform/` · 스냅샷 `2026-12-04T15:26:02+09:00` · 모바일은 **뷰포트 390×844**(iframe 390px 실측, `matchMedia('(max-width:767px)')` = true), 데스크톱은 1920×993.

| # | 증상 | 실측값 | 근거 위치 |
|---|---|---|---|
| 1 | 모바일 시장 탭이 너무 길다 | 문서 높이 **2,950px = 3.5화면**(콘텐츠 영역 708px) | 390px 실측 |
| 2 | **감시 종목이 페이지 절반** | 감시 섹션 **1,391px**(전체의 47%) · 카드 1장 **201px** × 6장 | `#watchlist-grid` |
| 3 | 카드 하나에 숫자가 폭발 | 카드 1장당 숫자 **24개**(1차·2차 매수선 + 볼린저 하단 + 익절/손절 + 게이지 라벨 `하단·1차·상단` = 같은 값을 6번 반복) | `docs/app.js:494~630` · `docs/style.css:407~605` |
| 4 | **모바일 종목 탭이 옆으로 넘친다(버그)** | 388px 뷰포트에서 문서 `scrollWidth` **890px**. `.stocks-sidebar` 폭 **876px** → **가격·등락·점수 열이 화면 밖**에 있고 하단에 가로 스크롤바가 생긴다 | `docs/style.css:697` (`.stocks-layout{grid-template-columns:1fr}`) + `:725`(`.chip-row` nowrap 11칩) → grid 열의 `min-width:auto` |
| 5 | 종목 상세가 3.5화면 | **2,966px**, 숫자 **108개**, 카드 5장(헤더 425 · 차트 582 · MF 453 · 지표 309 · 근거 615) | `docs/app.js:957~1078` |
| 6 | 점수가 두 개의 다른 척도로 동시에 보인다 | 헤더 "종합 점수 **+6**" vs MF 카드 "**78.0** / 100" — 같은 화면에서 단위·의미가 다름 | `docs/app.js:1007~1010` vs `:1103~1110` |
| 7 | 같은 정보 반복 | RSI가 **4곳**(목록행·지표 스냅샷·신호 근거·MF 노트) · USD/KRW **2곳**(섹션 헤더 pill + 지수 카드) · TOP10 10종목 중 **3종목**이 감시 카드와 중복 | `docs/index.html:76`(`#usdkrw-pill`) · `docs/app.js:1040~1050` |
| 8 | 데스크톱은 반대로 비어 있다 | 컨테이너 `max-width:1200px` → 1920에서 **좌우 360px씩(37%) 공백**인데 세로는 여전히 **2,763px(2.78화면)** | `docs/style.css:189` |
| 9 | 배지·폰트 파편화 | 배지 **48개**, 폰트 크기 **19단계**(10~26px) | 전 페이지 |
| 10 | 모의투자 요약의 빈 카드 | "누적 자산 추이"가 1점 구간(`equity_curve` 길이 1)이라 **빈 카드**가 자리만 차지(캔버스만 숨김) | `docs/app.js:1808~1830` |

**원인 요약**
- 시장 탭 하나에 **8개 섹션**(AI 브리핑·지수·신호분포·시장흐름·감시·히트맵·TOP10)이 세로로 쌓여 있다: `docs/index.html:47~170`.
- 감시 카드가 "기준선 3개 + 익절/손절 + 게이지 + 배지 + 점수"를 한 카드에 다 넣었다: `docs/app.js:540~630` (카드 템플릿 `:579~`) · `docs/style.css:589~605`(`.wl-levels`).
- 종목 상세가 "지표 스냅샷 8개 + 근거 10줄 + MF 6바"를 접기 없이 전부 펼쳐 놓았다: `docs/index.html:289~309`.
- 모바일 칩 행(11개)이 `nowrap` 인데 grid 열이 `minmax(0,1fr)` 이 아니라 가로로 밀린다: `docs/style.css:697·725`.

---

### 6.1 [P0] 정보 구조 재편 — 3탭 → 4탭 (요약 / 관심 / 종목 / 모의투자)

**목표**: "한 화면에 다 섞인" 시장 탭을 **`요약`(오늘 볼 것 5개) 과 `관심`(감시·신호)** 으로 쪼갠다. 하단 탭은 4개.

| 탭 id | 라벨·아이콘 | hash | 들어가는 것 | 390px 목표 높이 |
|---|---|---|---|---|
| `#tab-market` | 📋 **요약** | `#market` | ① AI 브리핑(2줄 접힘) ② 핵심 4지표 ③ 시장 흐름 3칩 ④ 신호 분포 1줄 ⑤ 매수 후보 3행 | **≤ 1,000px (1.2화면)** |
| `#tab-watch` **(신규)** | 🎯 **관심** | `#watch` | 감시 종목 목록 + 종목 추가 버튼 + 접힌 `섹터 히트맵`·`신호 TOP 10` | ≤ 1,400px(카드 4장 노출) |
| `#tab-stocks` | 📊 **종목** | `#stocks`, `#stocks/<ticker>` | 검색·필터(기본 4칩 + 더보기) + 35종목 목록 + 상세 | 목록 ≤ 1,200px(접기/더보기) |
| `#tab-sim` | 🎮 **모의투자** | `#sim` | 기존 3서브패널 유지(요약만 다이어트, §6.6) | ≤ 1,300px |

**중요**: 기존 hash `#market`·`#stocks/<ticker>`·`#sim` 은 **그대로 유지**한다(북마크·뒤로가기 호환). 새 hash `#watch` 만 추가.

#### (A) `docs/index.html` — 시장 섹션 이동/축약 (47~170행)

```html
<!-- ══ TAB 1: 요약 ══ -->
<section id="tab-market" class="tab-panel active" aria-labelledby="tab-btn-market">

  <!-- ① AI 브리핑: 기본 2줄 -->
  <section id="ai-brief-section" class="section hidden">
    <div class="card ai-brief-card">
      <div class="section-head compact">
        <h2>✨ 오늘의 시장</h2>
        <span class="badge badge-muted" id="ai-brief-meta">—</span>
      </div>
      <p id="ai-brief-text" class="ai-brief-text clamp-2"></p>
      <button type="button" id="ai-brief-more" class="btn-link">전문 보기 ▾</button>
    </div>
  </section>

  <!-- ② 핵심 4지표 (7개 → 4개 노출, 나머지는 시트) -->
  <section class="section">
    <div class="section-head compact">
      <h2>지금 시장</h2>
      <button type="button" class="btn-link" id="indices-open-sheet">지수 전체 7 ▾</button>
    </div>
    <div id="indices-grid" class="indices-grid"></div>
  </section>

  <!-- ③ 시장 흐름: 카드 3장 → 칩 3개 인라인 -->
  <section class="section" id="sec-regimes">
    <div id="regimes-chips" class="regime-chips"></div>
  </section>

  <!-- ④ 신호 분포: 1줄 바 + 3카운트 (6칩 삭제) -->
  <section class="section" id="breadth-section">
    <div class="card breadth-card compact">
      <div id="breadth-bar" class="breadth-bar" aria-label="매수·관망·매도 분포"></div>
      <div id="breadth-legend" class="breadth-legend"></div>
      <button type="button" class="btn-link" data-jump-filter="buy" id="breadth-jump">매수신호 2종목 보기 →</button>
    </div>
  </section>

  <!-- ⑤ 매수 후보 3행 -->
  <section class="section" id="sec-picks">
    <div class="section-head compact"><h2>지금 살 만한 후보</h2></div>
    <div id="top-candidates" class="candidate-list"></div>
  </section>
</section>

<!-- ══ TAB 2(신규): 관심 ══ -->
<section id="tab-watch" class="tab-panel" aria-labelledby="tab-btn-watch">
  <div class="section-head">
    <h2>🎯 관심 종목 <span class="badge badge-muted" id="wl-count-badge">0</span></h2>
    <button type="button" id="wl-manage-btn" class="btn-primary">＋ 종목 관리</button>
  </div>
  <div class="wl-controls-row">
    <div class="chip-row" id="wl-filter-chips">
      <button class="chip active" data-wl-filter="all">전체</button>
      <button class="chip" data-wl-filter="near">🎯 근접</button>
      <button class="chip" data-wl-filter="value">📉 저평가</button>
      <button class="chip" data-wl-filter="holding">💼 보유</button>
    </div>
    <select id="wl-sort" class="sort-select" aria-label="감시 종목 정렬">
      <option value="near_buy1">매수선 근접순</option>
      <option value="score">점수순</option>
      <option value="pct_desc">등락률순</option>
      <option value="rsi_asc">RSI 낮은순</option>
    </select>
  </div>
  <div id="watchlist-grid" class="watchlist-grid"></div>
  <div id="wl-more-wrap" class="wl-more-wrap hidden">
    <button type="button" id="wl-toggle-more" class="btn-secondary wl-more-btn">나머지 종목 펼치기</button>
  </div>

  <section class="section" id="sec-heatmap">
    <details class="fold"><summary>섹터 히트맵 <span class="badge badge-muted">11</span></summary>
      <div class="heatmap-controls">…(기존 마크업 그대로)…</div>
      <div id="sector-heatmap" class="heatmap-grid"></div>
    </details>
  </section>

  <section class="section" id="sec-top10">
    <details class="fold"><summary>신호 상위 TOP 10</summary>
      <div id="top-signals" class="candidate-list"></div>
    </details>
  </section>
</section>
```
- 하단 탭바(`.bottom-nav`)·상단 `desktop-nav`에 `관심` 버튼을 **2번째**로 추가(총 4개). 아이콘은 `🎯`.
- `#top-candidates`(요약, 3행) 와 `#top-signals`(관심, 10행)는 **같은 데이터·다른 개수**. `renderTopCandidates()` 에 `limit` 인자를 줘서 한 함수로 처리.
- `#home-readiness-section`(준비도)은 **비공개 확정**(§완료된 것)이므로 마크업을 지우고 코드도 함께 정리한다(`renderOptionalCards` 의 readiness 분기 삭제, `networth_public.json` 은 계속 받지 않는다).

#### (B) `docs/app.js` — 탭·렌더러 분해

| 지금 | 바꿀 것 |
|---|---|
| `state.activeTab` = `market`/`stocks`/`sim` | `market`/`watch`/`stocks`/`sim` **4개** (`docs/app.js:24~29`) |
| `renderMarketTab()` (`:632`) | `renderBriefTab()`(요약) + `renderWatchTab()`(관심) 로 분리. 공통 데이터 계산은 `computeMarketSummary()` 로 뺀다 |
| `renderWatchlistSection()` (`:494`) | 카드 밀도 규격(§6.2)으로 재작성 + `wlFilter` 에 `holding` 추가. 카드 템플릿은 `:579~630` |
| `switchTab()` (`:367`) | `tab === "watch"` 이면 `renderWatchTab()`. `syncHash()` (`:326`) 에 `#watch` 추가 |
| 키보드 단축키 (`:2651~2676`) | `1`=요약 `2`=관심 `3`=종목 `4`=모의투자 |
| `loadAllData()` (`:2716`) | `renderMarketTab` → `renderBriefTab(); renderWatchTab();` 로 교체 |
| `renderBreadthSummary()` (`:415`) | `#breadth-pills`(6칩) 가 사라지므로 **null-guard**. 요약 탭은 1줄 바 + 3카운트 + `매수신호 N종목 보기` 링크 하나만 |
| `bindEvents()` (`:2451`) | `#indices-more-btn` → `#indices-open-sheet`(바텀시트), `#ai-brief-more`(전문 보기 토글), `#wl-manage-btn`(§6.4), `#breadth-jump` 바인딩 추가 |
| `renderOptionalCards()` (`:2693`) | `networth` 분기 **삭제**(비공개 확정). `aiBrief.summary` 는 첫 2문장만 `clamp-2`, 전문은 토글 |

> **null-guard 규칙**: 마크업에서 뺀 id(`#breadth-pills`·`#indices-more-btn`·`#readiness-*`·`#sec-*`의 `fold-toggle-btn`)를 참조하는 코드를 남기면 `Cannot read properties of null` 로 **페이지 전체가 죽는다**. `docs/app.js` 전체에서 `getElementById("<삭제한 id>")` 를 grep 해 0건인지 확인한다.

**DoD**: 390px에서 `#tab-market` 높이 ≤ 1,000px, 하단 탭 4개가 390px에 들어가고(각 ≥ 88px), `#market`/`#watch`/`#stocks/AAPL`/`#sim` 네 hash 로 새로고침해도 각각 맞는 탭·상세가 뜬다.

---

### 6.2 [P0] 카드 밀도·타이포·반응형 규격 (난잡함의 본체)

**원칙 3줄**
1. **카드 하나에 "지금 판단에 필요한 것" 3~4개만.** 나머지는 `<details>`·드로어·"더 보기"로.
2. **같은 숫자를 두 번 쓰지 않는다** — 라벨이 붙은 값과 게이지 아래 라벨이 같은 숫자면 하나만.
3. **한 화면에 배지 1개.** 배지로 상태를 말하고, 숫자는 본문에 둔다.

#### (A) 규격표 (수치로 고정 — 측정해서 커밋 메시지에 남긴다)

| 요소 | 지금 | 목표 |
|---|---|---|
| 감시 카드 1장 높이 | 201px | **88px** (모바일) / 96px (데스크톱) |
| 감시 카드 1장 숫자 | 24개 | **6개** (현재가·등락률·1차선·거리%·점수·RSI) |
| 감시 카드 노출 수 | 6장(1,391px) | **4장** 기본 + "N개 더 보기" |
| 종목 상세 높이(390px) | 2,966px | **≤ 1,700px** |
| 종목 상세 숫자 | 108개 | **≤ 40개** |
| 종목 상세 헤더 카드 | 425px | **≤ 230px** |
| 지표 스냅샷 | 8개 2×4 그리드 | **RSI·MACD·거래량배수·ATR 4개**만, 나머지는 `<details>지표 전체</details>` |
| 신호 근거 | 10줄 전부 | MF 6요인 요약 3줄 + `<details>근거 전체</details>` |
| AI 브리핑 카드 | 362px(3문단) | **≤ 160px**(2줄 클램프 + "전문 보기") |
| 배지 | 48개 | 첫 화면(요약) **≤ 6개** |
| 폰트 단계 | 19단계(10~26px) | **7단계**: 10 / 11 / 12 / 13 / 15 / 18 / 24 |
| 컨테이너 | `max-width:1200px` | **1440px** (`@media(min-width:1440px)`) — 1920에서 좌우 공백 37% → 12% |
| 섹션 간격 | 24px | 16px (모바일 14px) |
| 카드 패딩 | 14px | 12px |

#### (B) `docs/style.css` — 토큰 추가 (`:root`, 1~30행 아래)

```css
:root {
  /* 폰트 7단계만 쓴다 */
  --fs-10: 10px; --fs-11: 11px; --fs-12: 12px; --fs-13: 13px;
  --fs-15: 15px; --fs-18: 18px; --fs-24: 24px;
  /* 간격 */
  --gap-1: 4px; --gap-2: 8px; --gap-3: 12px; --gap-4: 16px;
  --section-gap: 16px;
  --marker-size: 8px;      /* 상승/하락 삼각형 크기 통일 */
}
```
- 새로 쓰는 font-size 는 위 변수만. **기존 규칙을 한 번에 다 바꾸지 말고**, Phase 6에서 손대는 컴포넌트(감시 카드·상세 헤더·지표·브리핑)부터 변수로 치환한다. 최종 확인은 §6.8의 측정 스니펫으로 `fontSize` 종류 ≤ 7.

#### (C) 감시 카드 재설계 (`docs/app.js:560~620` 렌더링 교체)

```
┌───────────────────────────────────────────────┐
│ SK하이닉스  000660          [🟢 2차 도달]      │  ← 15px / 배지 1개
│ 1,258,000원  -5.91%         +2점 · RSI 59.9   │  ← 18px / 12px
│ 1차 1,337,000 (▼5.9%)   2차 1,305,000         │  ← 11px 라벨 + 13px 값
│ ▁▁▁▁▁▁▁▁▁▁▁●▁▁▁▁▁▁▁▁▁▁▁▁▁▁▁  ← 게이지(라벨 없음)│
└───────────────────────────────────────────────┘
```
- **삭제**: 3열 `wl-levels` 박스, 게이지 아래 `하단/1차/상단` 라벨, `익절·손절` 텍스트(상세로 이동), 별도 `RSI` 줄.
- **유지**: 상태 배지(1개), 점수 pill, 게이지(라벨 없는 트랙만 — 현재가 위치 + 1차선 tick).
- 카드 탭 → 종목 상세로 이동(기존 `data-open-ticker` 유지). 카드 안 `<details>기준선</details>` 는 **넣지 않는다**(상세로 보낸다).

#### (D) 종목 상세 재설계 (`docs/index.html:210~330`)

순서를 **"판단 → 차트 → 근거"** 로 바꾸고, 3개 카드를 접는다.

1. `detail-header-card` (≤230px): 종목명·가격·등락 / **갱신 시각 1줄**(현재 `#detail-freshness` 유지) / `종합 점수 +6  매수 검토` **한 덩어리**(일봉·주봉·타임프레임은 `<details>`로) / 태그는 **최대 2개**만.
2. **🆕 `#detail-ai-card`** — §6.5 AI 코멘트 + `🤖 실시간 AI 정밀 분석` 버튼. 차트 **위**에 둔다(사용자가 가장 먼저 보고 싶은 것).
3. `chart-card`: 유지. 단 범례를 `1Y` 옆 **"범례" 토글**로 접고 기본 숨김(모바일에서 범례 3줄 → 0줄). 서브차트(RIS/MACD/MDD) 유지.
4. MF 스코어보드: **78.0 / 100 을 헤더 점수와 합친다** — 헤더에는 `+6`(final_score)만 두고, MF 카드 첫 줄에 `종합 78.0/100 (mf_v1)` 를 두되 **"왜 두 개인지"** 를 한 줄로 표기: `점수(−10~+10) = 신호 판정 · 종합(0~100) = 6요인 품질`. 6요인 바는 유지(정보량이 높음).
5. 지표 스냅샷: 4개만 노출 + `<details>`.
6. 신호 근거: 상위 3줄 + `<details>`.
7. Monte Carlo `<details>`: 유지.

#### (E) 모바일 시장 탭 정리 효과 목표

| 섹션 | 지금 | 목표 |
|---|---|---|
| AI 브리핑 | 362 | 160 |
| 지수 | 271 | 150 (4개 2×2) |
| 신호 분포 | 237 | 96 |
| 시장 흐름 | 51(접힘) | 44(칩 3개) |
| 감시 종목 | **1,391** | **0 (관심 탭으로 이동)** |
| 히트맵·TOP10 | 135(접힘) | 0 (관심 탭) |
| **합계** | **2,950** | **≤ 1,000** |

---

### 6.3 [P0] 390px 가로 넘침 버그 — 종목 탭이 옆으로 밀린다

**증상(실측)**: 388px 뷰포트에서 `document.scrollWidth = 890px`. `.stocks-sidebar` 가 **876px** 로 늘어나 **목록 행의 가격·등락·점수 열이 화면 오른쪽 밖**에 있다. 하단에 가로 스크롤바가 생긴다.

**원인**
- `docs/style.css:697` `.stocks-layout { grid-template-columns: 1fr; }` → grid 트랙의 `min-width:auto` 때문에 자식의 **min-content 폭(876px)** 이 그대로 열 폭이 된다.
- `docs/style.css:725` `.chip-row { display:flex; overflow-x:auto; }` 인데 자식 `.chip` 이 `white-space:nowrap` → min-content = 칩 11개 합계(876px).

**수정(둘 다)**
```css
/* 1) grid 열이 콘텐츠 때문에 늘어나지 않게 */
.stocks-layout { grid-template-columns: minmax(0, 1fr); }
.stocks-sidebar { min-width: 0; }

/* 2) 칩 행은 자기 안에서 스크롤 (부모로 넘치지 않게) */
.chip-row { min-width: 0; scrollbar-width: none; }
.chip-row::-webkit-scrollbar { display: none; }
@media (max-width: 767px) {
  /* 칩은 한 줄 가로 스크롤 + 끝에 페이드 힌트 */
  .chip-row { flex-wrap: nowrap; overflow-x: auto; -webkit-overflow-scrolling: touch; }
}
```
**검증(필수)**: 390px·360px·320px 각각에서 `document.documentElement.scrollWidth === document.documentElement.clientWidth` 이고, 목록 행의 `.row-right`(가격·점수) `getBoundingClientRect().right ≤ innerWidth`.

> 참고: 2026-12-04 Phase 5 문서는 "390/360/320 가로 넘침 0"을 주장했지만 **측정해 보니 890px**이다. 이 항목이 끝나면 그 문장을 실제 수치로 갱신한다.

---

### 6.4 [P0] 웹에서 관심종목 추가·수정·삭제 (`watchlist.json` 직결)

**왜 웹인가**: 지금 종목 추가는 텔레그램/PC에서 파일을 고쳐야 한다. GitHub Pages는 정적이지만, **사용자 본인의 PAT로 GitHub Contents API를 브라우저에서 직접 호출**하면 된다(브라우저 → api.github.com CORS 허용 확인: `access-control-allow-origin: *`, `PUT` 허용, `Authorization` 허용 — 2026-12-04 실측).

#### (A) 저장 위치·키

| 항목 | localStorage 키 | 설명 |
|---|---|---|
| GitHub PAT | `stock_platform_gh_pat_v1` | **이 브라우저에만** 저장. 서버·로그·커밋에 절대 남기지 않는다 |
| Gemini API Key | `stock_platform_gemini_key_v1` | §6.5(b) |
| 현재 파일 sha | 저장하지 않음 | 매 저장 직전 GET으로 새로 받는다 |

#### (B) PAT 발급 안내(모달 안에 그대로 넣는다)

```
GitHub → Settings → Developer settings → Personal access tokens → Fine-grained tokens → Generate new token
 · Repository access: Only select repositories → hyosungkwon/stock-platform
 · Permissions
   - Contents: Read and write   (필수 — watchlist.json GET/PUT)
   - Actions:  Read and write   (선택 — "스냅샷 지금 실행" 버튼)
 · Expiration: 90 days 권장
```
- 이미 텔레그램 봇용으로 만든 토큰이 있으면 **재사용 가능**(권한이 위와 같을 때). 클래식 토큰도 `repo` 스코프면 동작하지만 **과권한**이므로 fine-grained 를 권장한다.
- **토큰을 채팅·커밋·이슈에 붙여넣지 않는다.** 이 모달 입력창에만 넣는다.

#### (C) API 계약 (그대로 구현)

```js
const REPO = "hyosungkwon/stock-platform";
const PATH = "watchlist.json";
const API  = `https://api.github.com/repos/${REPO}/contents/${PATH}`;

// 1) 읽기 (연결 확인 + sha)
const r = await fetch(`${API}?ref=main&t=${Date.now()}`, {
  headers: { Authorization: `Bearer ${pat}`, Accept: "application/vnd.github+json" },
});
// 200 → { content: base64, sha, encoding:"base64" }
// 401 → 토큰 오류 / 404 → 토큰에 repo 접근 권한 없음 / 403 → rate limit(X-RateLimit-Remaining 확인)
const json = JSON.parse(new TextDecoder().decode(Uint8Array.from(atob(r.content.replace(/\n/g,"")), c=>c.charCodeAt(0))));

// 2) 쓰기 (base64 UTF-8 — btoa(JSON.stringify(...)) 금지: 한글 깨짐)
function b64utf8(str){
  const bytes = new TextEncoder().encode(str);
  let bin = ""; bytes.forEach(b => bin += String.fromCharCode(b));
  return btoa(bin);
}
await fetch(API, {
  method: "PUT",
  headers: { Authorization: `Bearer ${pat}`, Accept: "application/vnd.github+json", "Content-Type": "application/json" },
  body: JSON.stringify({
    message: "feat(watchlist): 웹에서 종목 편집 (SK하이닉스 추가)",
    content: b64utf8(JSON.stringify(doc, null, 2) + "\n"),
    sha,                 // GET에서 받은 값. 필수(덮어쓰기 사고 방지)
    branch: "main",
  }),
});
// 200/201 → ok, 409 → 그 사이 다른 커밋 발생 → 다시 GET 후 재시도 안내
```

#### (D) 편집 UI (`#wl-manage-btn` → 모달)

**모달 1: 연결**
- 상태 표시: `🔗 연결됨 (hyosungkwon)` / `⚠ 연결 안 됨`
- 입력: `PAT (ghp_… / github_pat_…)` · `[연결 확인]` · `[연결 해제]`
- 안내문: "이 토큰은 이 브라우저(localStorage)에만 저장됩니다. 공용 PC에서는 쓰지 마세요."
- 연결 확인 = GET 1회. 성공 시 감시 종목 수 `16/35` 와 `updated_at` 표시.

**모달 2: 종목 편집 (목록 + 폼)**
- 목록: 코드 · 이름 · 1차/2차 · 보유 여부 · `[수정] [삭제]`
- 폼 필드(모두 `watchlist.json` 기존 키 그대로):

| 필드 | 키 | 타입 | 검증 |
|---|---|---|---|
| 종목코드 | `code` | string | 국내 `^\d{6}$`, 미국 `^[A-Z][A-Z.\-]{0,9}$` · **중복 금지** |
| 종목명 | `name` | string | 1~20자 |
| 1차 매수선 | `buy1` | number | > 0, `buy2 ≤ buy1` |
| 2차 매수선 | `buy2` | number | > 0 |
| 익절 | `tp_pct` | number | 0 < x ≤ 50 |
| 손절 | `sl_pct` | number | −50 ≤ x < 0 |
| 급등 알림 | `surgePct` | number | 기본 3 |
| 급락 알림 | `dropPct` | number | 기본 −2.5 |
| 보유 여부 | `holding` | boolean | true일 때만 매도 알림 |
| 목표(익절)가 | `tpPrice` | number \| 생략 | `holding=true`면 권장 |
| 손절가 | `slPrice` | number \| 생략 | `holding=true`면 권장 |

- 저장 전 **확인 단계**: 바뀐 줄만 보여준다(`+ SK하이닉스 000660 · 1차 1,337,000 / 2차 1,305,000`, `− 카카오 035720`).
- `updated_at` 을 현재 KST ISO로 갱신(`2026-12-04T15:40:00+09:00`)해서 함께 저장.
- **개수 상한(중요)**: `core/snapshot.py::select_universe()` 는 **`max_tickers=35` 에서 자른다**(감시 종목 우선, 그다음 `DEFAULT_UNIVERSE`). 따라서 감시 종목이 **35개를 넘으면** 초과분이 `signals[]` 에서 빠지고 `validate_snapshot.py` 가 `watchlist.json의 감시 종목 XXX가 signals[]에 누락` 으로 **스냅샷 실행을 실패**시킨다 → UI 에서 **30개 이상이면 노란 경고, 35개면 저장 차단**. 또한 `signals.json` 은 35종목에서 이미 129KB(상한 200KB)라, 감시 종목을 25개 이상으로 늘리면 파일 크기도 같이 본다.

#### (E) 저장 후 스냅샷 즉시 반영

- `watchlist.json` 은 `snapshot.yml` 의 `on.push.paths` 에 이미 들어 있다 → **PUT 성공 = 30~60초 뒤 자동 스냅샷 실행**. 화면에 `⏳ 스냅샷 반영 중… (약 1분)` 표시 후 60초 간격으로 `data/meta.json` 을 2회 조회해 `generated_at` 이 바뀌면 "반영 완료" 로 바꾼다(폴링 2회만).
- **`[스냅샷 지금 실행]` 버튼**(선택): `POST https://api.github.com/repos/{REPO}/actions/workflows/snapshot.yml/dispatches` `{ref:"main"}` — **Actions: Read and write 권한이 없으면 403** 이므로, 실패하면 "토큰에 Actions 권한이 없습니다. 자동 반영(1분)을 기다리세요" 로 안내하고 **오류로 취급하지 않는다**.

#### (F) PAT가 없을 때 fallback (필수)

- 모달 상단에 `PAT 없이도 텔레그램으로 요청할 수 있어요` 안내 + 아래 문장을 만들어 **`[텔레그램용 문장 복사]`** 버튼 제공:
```
관심종목 추가해줘 — 035720 카카오 / 1차 30,400 / 2차 29,800 / 익절 +2.5% / 손절 -2% / 보유 아님
```
```
관심종목 삭제해줘 — 042660 한화오션
```
- **주의**: 지금 NAS 챗봇(`docs/n8n/n8n-stock-chatbot-v5.json`)은 **조회 전용**이라 `/add`·`/del` 명령을 이해하지 못한다. 이 문장은 **피클(텔레그램 대화)에게 보내는 요청**으로 쓴다. n8n 챗봇에 `/add`·`/del` 을 추가하는 것은 **별도 작업**(이번 라운드 아님, §사용자 결정 참고).

#### (G) 보안·안전 규칙

- 토큰은 `Authorization` 헤더로만. URL 쿼리에 넣지 않는다(Referer·로그 노출).
- 화면에 토큰을 다시 보여주지 않는다(`ghp_••••1a2b` 마스킹).
- `[연결 해제]` = localStorage 삭제 + 상태 초기화.
- 저장 실패 시 **로컬 편집 내용을 잃지 않게** 모달을 닫지 않고 오류만 표시.
- 409 충돌 시: `다른 곳에서 watchlist.json이 바뀌었습니다. [새로 불러오기] [내 변경 유지하고 다시 저장]`.
- 이 기능은 **사용자 본인 PC/폰에서만** 쓰는 도구다. 공용 기기 경고 문구를 모달에 고정 표기.

---

### 6.5 [P0] 종목별 AI 분석 — (a) 사전 생성 + (b) 브라우저 실시간

#### (a) GitHub Actions 사전 생성 → `docs/data/stock_ai_briefs.json`

**목적**: 페이지를 열자마자 종목마다 2문장 코멘트가 떠 있게 한다(Gemini 호출 0회).

**새 스크립트 `scripts/build_stock_ai_briefs.py`**
- 입력: `watchlist.json` + `docs/data/signals.json`(종목별 `price`·`final_score`·`rsi`·`factors`·`risk_reward`·`flags`·`entry_plan`)
- 출력 스키마(고정):
```json
{
  "schema": 1,
  "generated_at": "2026-12-04T15:47:00+09:00",
  "provider": "gemini",
  "model": "gemini-3.6-flash",
  "briefs": {
    "000660": {
      "code": "000660",
      "ticker": "000660.KS",
      "name": "SK하이닉스",
      "summary": "2차 매수선 아래에서 거래량이 줄어든 조정입니다. 반도체 섹터 대비 상대강도는 여전히 +14%p로 높아, 1,305,000원 부근 분할 접근이 무리하지 않습니다.",
      "stance": "watch",
      "key_points": ["2차 매수선 -3.6% 이탈", "섹터 대비 +14.0%p", "RSI 59.9 중립"],
      "risk_note": "MA60이 -9.3% 하락 중이라 반등 지속성은 확인이 필요합니다.",
      "generated_at": "2026-12-04T15:47:02+09:00"
    }
  }
}
```
  - `stance` ∈ `buy` | `watch` | `reduce` (판단 단정 금지, 셋 중 하나)
  - **L2 금지 키를 쓰지 않는다**: `quantity`·`avg_price`·`value_krw`·`cost_krw`·`cash`·`total_krw` 금지(검증기가 막는다).
- **호출 절약(필수)**: 스냅샷은 평일 15회/일 돈다. 종목 16 × 15 = 240회를 매번 부르면 안 된다.
  - 캐시 키 = `sha256(code + kst_date + final_score + round(price, -2) + rsi1)` → 같으면 **기존 brief 재사용**.
  - `--max-calls 20` 기본(하루 최대 20회). 초과분은 룰 기반 폴백.
  - `llm.available()` 이 False거나 실패하면 **룰 기반 2문장 폴백**(예: "점수 +2(관망). 1차선까지 -5.9%, RSI 59.9. 2차선 1,305,000원이 지지 후보입니다.")로 채우고 `provider: "rule"`.
- **파일 크기**: 16종목 × 약 400자 ≈ 12KB (상한 200KB 여유).
- **워크플로 수정(PC에서만)**: `.github/workflows/snapshot.yml` 의 AI 브리핑 스텝 **다음**에 추가
```yaml
      - name: Build per-stock AI briefs (cached, graceful fallback)
        env:
          LLM_PROVIDER: gemini
          GEMINI_API_KEY: ${{ secrets.GEMINI_API_KEY }}
          GEMINI_MODEL: ${{ vars.GEMINI_MODEL || 'gemini-3.6-flash' }}
        run: python scripts/build_stock_ai_briefs.py --dir docs/data --max-calls 20
```
  - **이 스크립트는 어떤 경우에도 exit 0** (스냅샷 전체를 실패시키지 않는다).
  - 같은 스텝의 `GEMINI_MODEL` 기본값도 `gemini-3.6-flash` 로 상향(아래).
- **`utils/llm.py` 기본값 상향**: `GEMINI_MODEL` 기본값 `gemini-2.5-flash` → **`gemini-3.6-flash`** (`utils/llm.py:30`, 주석 `:6` 도 함께). 근거: 리포지토리 변수 `GEMINI_MODEL=gemini-3.6-flash` 로 실제 생성이 성공한 로그가 있다(run `47281219329`, `source=llm`). 사용자 보고로는 구 기본값 `gemini-2.5-flash` 가 404 였다 → **변수 없이도 동작**하도록 코드 기본값을 올린다. (`snapshot.yml` 의 `|| 'gemini-2.5-flash'` 도 같이)
- **검증기 확장**(`scripts/validate_snapshot.py`): `stock_ai_briefs.json` 이 있으면
  - `schema==1`, `briefs` 가 dict, 각 항목 `code`/`name`/`summary`(문자열, 400자 이하)/`stance`(enum) 존재
  - L2 금지 키 없음(기존 재귀 검사가 자동 적용), 파일 ≤ 200KB
  - **필수 파일 목록(`REQUIRED_FILES`)에는 넣지 않는다** (없어도 스냅샷은 정상).
- **웹 표시**: `docs/app.js` 에서 `fetchOptionalJson("data/stock_ai_briefs.json")` → `state.stockAiBriefs`.
  - 감시 카드: `summary` 첫 문장만 12px 1줄(말줄임) — 카드 높이 88px 유지.
  - 종목 상세 `#detail-ai-card`: `summary` + `stance` 배지(`buy`=🔴 매수 우위 / `watch`=⚪ 관망 / `reduce`=🔵 매도 우위) + `generated_at`.
  - 파일이 없거나(404) 해당 종목이 없으면 **카드를 숨기지 말고** "AI 코멘트 준비 중 — 실시간 분석을 눌러보세요" 로 대체.
- **테스트**(`tests/test_phase6_ai.py`):
  1. 폴백 모드(`LLM_PROVIDER=none`)에서 `watchlist.json` 의 모든 종목이 `briefs` 에 들어온다
  2. 캐시: 같은 입력으로 두 번 돌리면 두 번째는 `llm.generate` 호출 0회(monkeypatch 로 카운트)
  3. L2 키가 결과에 없다 / 검증기 통과

#### (b) 브라우저 온디맨드 실시간 AI 정밀 분석

**동작**: 종목 상세 `#detail-ai-card` 의 `🤖 실시간 AI 정밀 분석` 버튼 → 사용자가 저장한 Gemini 키로 브라우저에서 직접 Google API 호출 → 리포트 표시.

- **키 입력**: 키가 없으면 버튼 대신 `Gemini API 키를 넣으면 실시간 분석이 켜집니다 [키 입력]` → 모달(비밀번호 입력, `stock_platform_gemini_key_v1`, `[키 삭제]` 버튼).
  - 발급: <https://aistudio.google.com/apikey> (무료 티어 가능). **키는 브라우저에만 저장되고 우리 서버로 가지 않는다**는 문구를 모달에 넣는다.
- **호출(CORS 확인됨 — 2026-12-04 실측 `access-control-allow-origin: https://hyosungkwon.github.io`)**
```js
const MODEL = "gemini-3.6-flash";
const url = `https://generativelanguage.googleapis.com/v1beta/models/${MODEL}:generateContent`;
const res = await fetch(url, {
  method: "POST",
  headers: { "Content-Type": "application/json", "x-goog-api-key": key },   // ← URL에 key를 넣지 않는다
  body: JSON.stringify({
    systemInstruction: { parts: [{ text: "당신은 한국 주식 단기 트레이딩 분석가입니다. 제공된 수치만 근거로 쓰고, 없는 사실은 만들지 않습니다. 투자 권유가 아니라 점검 항목으로 서술합니다." }] },
    contents: [{ role: "user", parts: [{ text: prompt }] }],
    generationConfig: { temperature: 0.35, topP: 0.9, maxOutputTokens: 1024 },
  }),
  signal: AbortSignal.timeout(30000),
});
// 400/403 → 키 오류 · 404 → 모델명 오류 · 429 → 한도 초과(잠시 후) · 5xx → 재시도 안내
```
- **프롬프트(고정 템플릿 — 값을 채워 넣는다)**
```
아래는 '지금 이 순간'의 스냅샷이다. 4~6문장으로 한국어 분석을 써라.
형식:
1) 결론 한 줄 (매수 우위 / 관망 / 매도 우위 중 하나 + 이유 1개)
2) 근거 2~3개 (반드시 아래 수치를 인용: 점수, RSI, 거래량 배수, 지지/저항, 상대강도)
3) 리스크 1개 (이 판단이 틀릴 조건)
4) 오늘 할 일 1줄 (예: '1,305,000원 분할 대기' / '관찰만')
금지: 목표가 단정, 수익 보장 표현, 없는 뉴스·공시 언급

[종목] {name} ({code}, {market})
[가격] {price} ({pct1d}%) · 52주 위치 {pos52}%
[점수] final_score {score} · composite {composite}/100 · 판정 {status}
[MF] 추세 {trend} 거래량 {volume} 상대강도 {rs} 손익비 {rr} 모멘텀 {momentum} 리스크 {risk}
[지표] RSI {rsi} · MACD {macd}/{macd_signal} · 볼린저 {bb_lower}~{bb_upper} · 거래량배수 {vol_ratio}x · ATR {atr}%
[지지/저항] {support} / {resistance} · RR {rr_ratio}
[감시 기준선] 1차 {buy1} · 2차 {buy2} · 익절 {tp} · 손절 {sl}
[스냅샷 시각] {generated_at}
```
- **표시**: 결과를 4블록(결론/근거/리스크/오늘 할 일)으로 나눠 렌더. 문단 파싱이 실패하면 **원문을 그대로** `<pre-wrap>` 으로 보여준다(깨진 마크다운 렌더 금지).
- **캐시**: `sessionStorage["live_ai_${ticker}_${signals.generated_at}"]` — 같은 스냅샷 안에서는 재호출하지 않고 `[다시 분석]` 으로만 갱신. 탭 닫으면 사라진다.
- **상태 표시**: `분석 중… (최대 30초)`, 실패 시 사유별 한국어 문구 + `[다시 시도]`.
- **비용 고지**: 카드 하단 10px `Gemini 무료 티어 · 호출 1회당 약 1~3초`.
- **기존 사전 생성 브리핑과의 관계**: 카드 상단에 사전 생성(무료·항상 있음), 하단에 실시간(버튼·키 필요). 실시간 결과가 있으면 그 위에 `🔴 방금 분석` 배지로 우선 표시.

---

### 6.6 [P1] 기타 사용성 ("등등")

1. **스냅샷 신선도 명확화**
   - 탑바 갱신 버튼: `🕒 기준 15:26 · 다음 15:56` 형태로 **두 시각을 한 줄에**. 40분 초과면 `.stale`(앰버) + 문구 `· 오래됨, 새로고침 권장`.
   - `handler`: 지금처럼 탭하면 `loadAllData(true)` (유지), 로딩 중엔 `↻ 불러오는 중…`.
2. **검색·필터 정돈**
   - 종목 탭 칩 11개 → **기본 4개**(전체·감시·즐겨찾기·매수신호) + `[필터 더 ▾]` 시트(국내·미국·정배열·과매도·신고가·거래량급등·과매수). 선택된 필터가 기본 4개 밖이면 칩 행 끝에 활성 칩으로 **자동 추가 표시**.
   - 검색창은 `type=search` 유지, 입력 시 결과 수를 `35 → 2` 로 즉시 표기.
3. **즐겨찾기·보유 상단 고정**
   - 정렬 옵션에 `fav_first`(기본 ON) 추가: `⭐ 즐겨찾기 → 🎯 보유(holding) → 나머지` 순. 목록·감시 카드 양쪽에 적용.
4. **모의투자 요약 다이어트**
   - `#sim-strategy-card` 의 버튼 2개(`규칙 자세히`·`전략·설정에서 직접 바꿔 백테스트 →`)가 **같은 목적지** → `[규칙·설정]` 1개로 합친다.
   - `누적 자산 추이` 카드: `equity_curve.length < 2` 이면 **카드 자체를 숨기고** KPI 아래 1줄 안내(`추이는 내일부터`). 빈 캔버스 카드 금지.
   - 보유 종목 행: `평단 / 현재 / 수익률 / 보유일` 4개 + **진입 사유 1줄**(`trades` 에서 같은 ticker 최근 BUY 의 `reason`). 카드 높이 ≤ 96px.
   - 매매 사유: `reason_code` 배지를 **색으로 구분**(익절=빨강·손절=파랑·점수이탈=회색·편입=초록) + `사유 전문` 접기 유지.
5. **접근성·터치**
   - 칩·탭·행 최소 높이 **44px**, `aria-pressed`(칩) / `aria-selected`(탭).
   - 드로어/모달: `Esc` 닫기, 열릴 때 첫 입력 포커스, 닫히면 원래 버튼으로 포커스 복귀.
   - 색만으로 상태를 말하지 않는다(상승/하락에 ▲▼ 기호 유지 — 이미 `pctClass` 사용).
6. **성능 예산**
   - 첫 페인트 이후 필수 fetch 5개(`meta`·`market`·`signals`·`charts`·`sim`) 유지, 나머지(`ai_brief`·`stock_ai_briefs`·`sim_pickle`·`backtest`)는 optional. **지연 로딩으로 바꾸지 않는다**(현재 1.3s 로드, 바꿀 이유 없음).
   - `charts.json`(138KB)·`signals.json`(129KB)이 200KB 상한에 가깝다 → **새 필드를 추가하지 않는다**. 종목을 25개 이상 늘리면 `signals.json` 이 상한을 넘을 수 있으니 §6.4(D) 경고를 지킨다.

---

### 6.7 호환성 계약 — 깨면 안 되는 것 (n8n 3개 워크플로가 그대로 돈다)

facts as of `9f52ffd` — 이 표의 **키 이름·타입·의미**는 이번 라운드에서 바꾸지 않는다.

| 파일 | 소비자 | 반드시 유지 |
|---|---|---|
| `watchlist.json` | `docs/n8n/n8n-stock-alert-v5.json`(raw fetch), `core/snapshot.py`, `scripts/validate_snapshot.py` | 루트 `{updated_at, watchlist[]}` · 항목 키 `code`(문자열 6자리/티커)·`name`·`buy1`·`buy2`·`tp_pct`·`sl_pct`·`surgePct`·`dropPct`(숫자) + 선택 `holding`(bool)·`tpPrice`·`slPrice`(숫자). **`quantity`·`shares`·`avg_price`·`account*` 금지** |
| `docs/data/signals.json` | 웹, `n8n-stock-alert-v5`(raw), `n8n-stock-chatbot-v5`(raw) | `schema:1` · `generated_at` · `market.{usdkrw,KOSPI,KOSDAQ,SPY}` · `signals[]` 필수키(`ticker,code,name,market,currency,price,status,color,final_score,tf_agreement,rsi,macd,bb_upper,bb_lower,daily,weekly,signals`) · `watchlist[]`. **키 추가만 허용** |
| `docs/data/sim.json` | 웹, `n8n-sim-trade-alert.json`(raw) | `schema:1` · `virtual:true` · `sim_version:2` · `initial_capital_krw`·`sim_total_krw`·`sim_cash_krw`·`sim_stock_krw`·`return_pct` · `positions[]`·`trades[]`·`equity_curve[]` · `trades[].reason_code`(string)·`net_pnl_krw` |
| `docs/data/score_model.json` | 웹, `n8n-stock-chatbot-v5` | `model`·`weights{6}`·`thresholds`·`caps` |
| `docs/data/meta.json` | 웹, `validate_snapshot` | `schema`·`generated_at`·`counts` (git_sha 금지) |
| **신규** `docs/data/stock_ai_briefs.json` | 웹(optional) | 위 §6.5(a) 스키마. **없어도 나머지가 정상 동작** |

- 웹이 `watchlist.json` 을 쓰는 유일한 경로는 §6.4의 **브라우저 PUT** 이다. Actions·`core/snapshot.py`·n8n은 **읽기 전용**을 유지한다(`load_watchlist()` 는 계속 읽기만).
- `watchlist.json` PUT 직후 `snapshot.yml` 이 돌면 `scripts/validate_snapshot.py` 가 **`watchlist.json` 의 모든 code가 `signals[]` 에 있는지** 검사한다 → 새 종목은 반드시 다음 스냅샷에서 수집돼야 한다(§6.4-D의 35개 상한이 그 이유).
- n8n 알림은 `raw.githubusercontent.com/.../main/watchlist.json` 을 직접 읽는다 → 웹 저장 후 **2분 내** 감시 대상이 자동으로 바뀐다(별도 n8n 수정 불필요).

---

### 6.8 커밋 분할 · 검증 · 완료 조건

| # | 커밋 메시지 | 파일 | 함께 통과해야 하는 것 |
|---|---|---|---|
| A | `feat(web): 요약/관심 2탭 분리 + 시장 탭 다이어트` | `docs/index.html`·`docs/style.css`·`docs/app.js` | 390px `#tab-market` ≤ 1,000px · hash 4종 동작 |
| B | `feat(web): 카드 밀도 규격(감시 88px·지표 4개·접기) 적용` | `docs/style.css`·`docs/app.js`·`docs/index.html` | 감시 카드 88px·숫자 6개 · 상세 ≤ 1,700px |
| C | `fix(web): 390px 종목 탭 가로 넘침 제거(minmax(0,1fr)·chip-row)` | `docs/style.css` | 320/360/390 `scrollWidth==clientWidth` |
| D | `feat(web): 관심종목 웹 편집(PAT+Contents API) + 반영 대기` | `docs/app.js`·`docs/style.css`·`docs/index.html` | 실제 추가→커밋→스냅샷→`signals.json` 반영 확인 |
| E | `feat(ai): 종목별 AI 코멘트 사전 생성(stock_ai_briefs.json)` | `scripts/build_stock_ai_briefs.py`·`utils/llm.py`·`scripts/validate_snapshot.py`·`.github/workflows/snapshot.yml`·`tests/test_phase6_ai.py` | `pytest` · 검증 PASS · Actions 1회 success |
| F | `feat(web): 종목 상세 실시간 Gemini 분석(온디맨드)` | `docs/app.js`·`docs/style.css`·`docs/index.html` | 키 없음/있음 두 상태 · 30초 타임아웃 · 캐시 |
| G | `feat(web): 모의투자 요약 다이어트·보유 사유·고정 정렬` | `docs/app.js`·`docs/index.html`·`docs/style.css` | 보유 행 96px · 빈 추이 카드 제거 |
| H | `docs: Phase 6 반영 README·지시서 갱신` | `README.md`·`GEMINI_NEXT_TASKS.md` | — |

**각 커밋 전 공통 검증**
```bash
git pull --rebase
python -m pytest -q                                     # 기존 43 passed + 신규
python scripts/build_snapshot.py --out docs/data --max-tickers 35 --no-cache
python scripts/build_stock_ai_briefs.py --dir docs/data --max-calls 20   # (E 이후)
python scripts/validate_snapshot.py --dir docs/data      # VALIDATION PASSED
node --check docs/app.js                                 # 문법
python -m http.server -d docs 8000                       # 390px / 1440px 눈 확인
```

**390px 측정 스니펫** (DevTools 콘솔에 붙여넣고 결과를 커밋 메시지에 기록)
```js
(() => {
  const d = document.documentElement, q = s => document.querySelectorAll(s).length;
  console.table({
    뷰포트: innerWidth, 문서높이: d.scrollHeight, 화면수: +(d.scrollHeight / innerHeight).toFixed(2),
    가로넘침: d.scrollWidth - d.clientWidth,
    배지: q('.badge'), 폰트단계: [...new Set([...document.querySelectorAll('main *')].map(e => getComputedStyle(e).fontSize))].length,
    감시카드높이: Math.round((document.querySelector('.wl-card')?.getBoundingClientRect().height) || 0),
    상세높이: Math.round((document.querySelector('#stock-detail')?.getBoundingClientRect().height) || 0),
  });
})()
```

**Phase 6 완료 조건(DoD)** (2026-12-04 16:16 KST · 커밋 `db37300`~`07f142e` 실측 반영)
- [x] 390px 요약 탭 ≤ 1,000px (`#tab-market = 779px`) · 문서 전체 ≤ 2,200px (`1,168px`, 기존 2,950px)
- [x] 320/360/390px **가로 넘침 0** (`scrollWidth == clientWidth`, `#market`·`#watch`·`#stocks`·`#sim` 전 탭 확인), 목록 행 우측 끝 `365/335/295px` 화면 안
- [x] 감시 카드 1장 **≤ 96px** (`89px`, AI 1줄 포함) · 핵심 지표 **6개** · 감시 탭 카드 4장 + 더보기
- [x] 종목 상세 390px **≤ 1,700px** (`1,695px`, AI 카드 포함 · 헤더 `193px`) · 두 점수(신호 판정 / 다중 요인 종합) 차이를 화면 문구로 설명
- [x] 첫 화면 배지 ≤ 6개 (`노출 1개`) · 폰트 단계 **7단계** (`10/11/12/13/15/18/24px`)
- [ ] 웹에서 종목 **추가 → 커밋 → 스냅샷 → `signals.json watchlist[]` 반영**을 실제로 1회 수행 (코드·모의 PUT/409/diff 스모크 완료 — 사용자 본인 PAT로 실사용 1회 확인 필요)
- [ ] 웹에서 종목 **수정·삭제** 각 1회 실사용 확인 (409 충돌 복구·PAT 미설정 텔레그램 fallback 문장 복사는 스모크 테스트 완료)
- [ ] `watchlist.json` PUT 후 **n8n v5 실시간 알림 대상**이 바뀌는 것을 `raw.githubusercontent.com` 응답으로 확인 (사용자 실사용 PUT 이후 확인)
- [x] `stock_ai_briefs.json` 생성 · 감시 16종목 전부 `summary` 존재 (Actions run `47286530176` `success` → `fc72937`, `provider=gemini`, `model=gemini-3.6-flash`) · 검증기 통과
- [x] 실시간 AI 분석: 키 없음 안내 → 키 입력(`x-goog-api-key` 헤더) → 리포트 4블록 표시 → `[다시 분석]` → 세션 캐시 동작 (헤드리스 Chrome 스모크 통과 · 실제 Gemini 키로 1회 확인 권장)
- [x] `pytest` 전부 통과 (`46 passed`, 기존 43 + `test_phase6_ai.py` 3) · `VALIDATION PASSED` · L2 금지 키 0건 · `signals.json` 133.6KB (< 200KB)
- [x] `watchlist.json`·`signals.json`·`sim.json` 스키마 **diff 0**(키 이름·타입 변화 없음)

---

## ✅ 완료된 것 — 다시 구현하지 말 것

| Phase | 커밋 | 내용(현재 동작 확인됨) |
|---|---|---|
| 1 | `6ca739e` | GitHub Pages 정적 웹(`docs/`) + Actions L1 스냅샷(`.github/workflows/snapshot.yml`, 평일 30분 주기 **15회/일로 설정됨** — 정기 실행 실측은 아래 ⬜ 참고) |
| 2 | `b7d1cb0` | n8n v5 실시간 알림 + Python 신호 SSOT(`utils/indicators.py`) |
| 3 | `2795b58` | NAS FastAPI 허브(`hub/`), SweetHome tx 연동 준비도 계산 |
| 4 | `10e152a` | Gemini 어댑터(`utils/llm.py`), `docs/data/ai_brief.json`(일 1회) |
| 3.5 | `26e65ef` | watchlist 익절·손절 스키마(`holding`·`tpPrice`·`slPrice`) + 검증기 L2 키 확장 + 상단 앱 링크 |
| 5.1 | `e5b866e` | 모바일 종목 **마스터-디테일**(목록↔상세, 뒤로가기·스크롤 복원, 해시 `#stocks/<ticker>`) |
| 5.2 | `7478853` | `sim.json` **v2**(`engine`·`strategy`·`stats`·`reason_code`·수수료·거래세) |
| 5.3 | `68d47aa` | 모의투자 3서브패널(요약·보유거래·전략설정), 규칙 카드·사유 배지·통계 스트립 |
| 5.4 | `38d5c37` | `n8n-sim-trade-alert.json` 체결 텔레그램(신규 체결만, 7일 키 정리) |
| 5.5 | `bc5a7fe` | 전략 설정 UI + 브라우저 로컬 백테스트 + 설정 JSON/링크 복사 + 초기화 명령 복사 |
| 5.6 | `6f6aeb1` | 다중 팩터 `mf_v1`(6요인·가중치·캡) + `score_model.json` 웹/n8n 공용 |
| 5.7 | `dce00c0` | 신선도 표시·모바일 접기·섹터 RS·`push` 트리거·`backtest/latest.json` |
| 6.A | `db37300` | 요약/관심 2탭 분리(4탭) + 시장 탭 다이어트 (`#tab-market` 786px) |
| 6.B | `0dec37f` | 카드 밀도 규격(감시 83px·숫자 6개·상세 1,553px·7단계 폰트·1440px) |
| 6.C | `6f7f9aa` | 390/360/320px 종목 탭 가로 넘침 제거 (`minmax(0,1fr)`·`chip-row`) |
| 6.D | `02d3400` | 관심종목 웹 편집 모달(PAT + GitHub Contents API · 409 복구 · 35개 상한 · 텔레그램 fallback) |
| 6.E | `274c581` | 종목별 AI 코멘트 사전 생성(`build_stock_ai_briefs.py`·`gemini-3.6-flash`·`snapshot.yml`·`test_phase6_ai.py`) + Actions 실생성 `fc72937` |
| 6.F | `1f2994d` | 종목 상세 사전 코멘트 + 브라우저 온디맨드 실시간 Gemini 분석(4블록·세션 캐시·30초 타임아웃) |
| 6.G | `07f142e` | 모의투자 요약 다이어트·보유 진입사유·즐겨찾기/보유 고정 정렬·추가필터 시트·44px 터치 |

**지금 실제로 존재하는 산출물**
- 웹 3탭(시장·종목·모의투자) + AI 브리핑 카드 + 모바일 하단 탭바 — `docs/index.html`(430줄)·`docs/app.js`(2,781줄)·`docs/style.css`(1,679줄)
- `docs/data/`: `meta.json`·`market.json`·`signals.json`(35종목, 129KB)·`charts.json`(138KB)·`sim.json`·`ai_brief.json`·`score_model.json` — 2026-12-04 15:26 KST 생성분
- `watchlist.json` 16종목(SK하이닉스·삼성전자·HD현대일렉트릭·효성중공업·LS ELECTRIC·두산에너빌리티·한화에어로스페이스·현대로템·HD현대중공업·한화오션·셀트리온·NAVER·현대모비스·한미반도체·삼성SDI·카카오)
- n8n: `n8n-stock-alert-v5.json`(가격·신호·익절/손절) · `n8n-sim-trade-alert.json`(체결) · `n8n-stock-chatbot-v5.json`(**조회 전용**, `/add`·`/del` 없음) · `n8n-hub-daily-networth.json`
- **`GEMINI_API_KEY` Secret 등록됨 · `GEMINI_MODEL` 변수 = `gemini-3.6-flash`(실행 로그 확인, `ai_brief.json` `source: llm`)** → 이전 문서의 "키 미등록" 표기는 **해소됨**

### ⬜ 정기 cron 실행 확인 메모 (2026-12-04 16:14 KST 확인)

`snapshot.yml` 상태는 `active`(기본 브랜치 `main`)이나, 15:47 KST 회차 이후 `gh run list` 기준 `event=schedule` 실행은 아직 관측되지 않았다(수동 `workflow_dispatch` 실행 `47286530176` `success` 확인). GitHub Actions 무료 티어 스케줄 지연 또는 계정/저장소 Actions 설정을 다음 장중 회차(평일 07:37 / 09:07 KST)에 추가 확인한다. 단 `watchlist.json` 웹 저장은 `on.push.paths` 트리거로 동작하므로 cron과 무관하게 반영된다.

---

## 사용자 결정이 필요한 것 (Gemini·Pickle이 임의로 정하지 말 것)

| 항목 | 현재 | 결정할 사람 |
|---|---|---|
| **웹에서 `watchlist.json` 쓰기 허용** | 이번 라운드에서 **허용**(본인 PAT, 브라우저에서만) | 사용자 — PAT 발급·입력은 사용자가 직접 |
| PAT 종류·만료 | 미정(봇용 토큰 재사용 가능) | 사용자 |
| `holding`/`tpPrice`/`slPrice` 실제 값 | 없음 | 사용자 — 실제 보유 종목 기준 |
| 감시 종목 수 상한 | 16/35 | 사용자 — 늘리면 유니버스 조정 필요 |
| 피클 실시간 모의투자 공개 여부 | 비공개(웹엔 한 줄 안내) | 사용자 |
| 모의투자 기본 설정(1,000만·18%·5종목·−7%·+15%) | `core/snapshot.py` 기본값 | 사용자 |
| 점수 모델 전환(`mf_v1` 확정) | `final_score` + `final_score_legacy` 병기 | 사용자 — 비교표 확인 후 |
| n8n 챗봇에 `/add`·`/del` 명령 추가 | 없음(조회 전용) | 사용자 — 원하면 별도 Phase 7 |
| 브라우저 실시간 분석 모델 | `gemini-3.6-flash` | 사용자 — 느리면 `gemini-2.5-pro` 교체 가능 |

---

## 하지 말 것

- **`.github/workflows/*.yml` 푸시는 PC에서만.** Pickle 쪽 GitHub App 에 `workflows` 권한이 없어 403 이다. (`gh workflow run` 으로 **실행**은 가능)
- `watchlist.json` 에 실제 수량·평단·평가액·계좌 정보를 넣지 않는다(공개 저장소, L2).
- `watchlist.json` 을 **웹 말고 다른 곳에서 쓰지 않는다.** `core/snapshot.py`·Actions·n8n 은 읽기 전용 유지.
- **PAT·Gemini 키를 코드·커밋·문서·채팅·localStorage 키 이름 밖에 남기지 않는다.** `docs/` 안에 토큰 문자열을 절대 두지 않는다.
- `docs/data/*.json` 을 손으로 편집하지 않는다(신규 `stock_ai_briefs.json` 포함 — 반드시 스크립트로).
- `docs/data/*.json` 새 키에 `cash`·`total_krw`·`quantity`·`value_krw`·`cost_krw`·`avg_price` 를 쓰지 않는다(`sim_` 접두사 규칙 유지).
- `signals.json` 에 **새 필드를 더하지 않는다**(129KB, 상한 200KB). 필요한 정보는 `stock_ai_briefs.json` 쪽에.
- 점수 가중치를 `docs/app.js`·n8n JS·`core/factors.py` 에 각각 하드코딩하지 않는다 — `docs/data/score_model.json` 만 고친다.
- 모바일 개편에서 `scrollIntoView` 로 상세로 이동하는 방식을 되살리지 않는다(Phase 5에서 폐기).
- 감시 카드에 `wl-levels` 3열 박스와 게이지 라벨을 **동시에** 되살리지 않는다(§6.2 중복 금지).
- 빈 차트 카드를 남기지 않는다(`equity_curve < 2` 면 카드 숨김).
- 모의투자 체결 알림을 n8n과 Actions 양쪽에서 동시에 켜지 않는다.
- `git push --force` 금지. 공개 문서에 전화번호·집주소·서버 주소·토큰을 남기지 않는다.

---

## 검증 치트시트

```bash
# 0) 최신화
git pull --rebase

# 1) 스냅샷 생성·검증
pip install -r requirements-snapshot.txt
python scripts/build_snapshot.py --out docs/data --max-tickers 35 --no-cache
python scripts/build_stock_ai_briefs.py --dir docs/data --max-calls 20
python scripts/validate_snapshot.py --dir docs/data

# 1-1) 전체 테스트 (기존 43 passed 기준)
pip install fastapi uvicorn httpx pytest pandas numpy yfinance plotly quickjs
python -m pytest -q

# 1-2) 웹 JS 문법
node --check docs/app.js

# 2) 로컬 화면 (DevTools 기기 툴바 390px / 데스크톱 1440px)
python -m http.server -d docs 8000

# 3) Actions
gh run list -R hyosungkwon/stock-platform --limit 5
gh workflow run snapshot.yml -R hyosungkwon/stock-platform --ref main
gh run view <run_id> -R hyosungkwon/stock-platform --log

# 4) 라이브 확인
curl -s https://hyosungkwon.github.io/stock-platform/data/meta.json | head -20
curl -s -o /dev/null -w "%{http_code}\n" https://hyosungkwon.github.io/stock-platform/
curl -s https://hyosungkwon.github.io/stock-platform/data/stock_ai_briefs.json | head -30

# 5) 웹 저장이 실제로 반영됐는지 (n8n이 읽는 원본)
curl -s "https://raw.githubusercontent.com/hyosungkwon/stock-platform/main/watchlist.json?t=$(date +%s)" | head -20

# 6) L2 누출 0건
grep -o '"\\(quantity\\|value_krw\\|cost_krw\\|pnl_krw\\|avg_price\\)"' docs/data/*.json | sort -u
#   ※ sim.json(가상)의 avg_price 는 정상 — 실제 보유 L2가 아니다.

# 7) 커밋
git add -A && git commit -m "feat(web): …" && git push origin main
```

*기준 코드 `9f52ffd`(2026-12-04 15:26 KST 스냅샷) · 라이브 실측 15:30~15:35 KST(390px·1920px) · 다음 확인: Phase 6 커밋 A→H, 그 뒤 웹 종목 추가 1회 실사용 검증*
