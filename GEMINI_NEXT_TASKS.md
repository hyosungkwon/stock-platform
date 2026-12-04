# GEMINI_NEXT_TASKS.md — stock-platform 다음 작업 지시서

> **읽는 사람**: PC에서 Antigravity(`agy`) / Gemini CLI로 이 저장소를 구현하는 작업자.
> **먼저 읽을 것**: `README.md` → `ROADMAP_NAS_WEB.md`(특히 §2.4 공개 등급, §7 Phase별 체크리스트) → 이 문서.
> **작성 기준**: 2026-12-04 03:20 KST · 구현 `26e65ef` → 스냅샷 `b9b899b` → 이 문서 커밋(그다음) · 라이브 <https://hyosungkwon.github.io/stock-platform/>
> **작업 순서**: 아래 1~4 중 남은 항목만. 작업마다 `git pull --rebase` → 검증 → 커밋 → `git push origin main`.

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

---

## 하지 말 것

- **`.github/workflows/*.yml` 푸시는 PC에서만.** Pickle 쪽 GitHub App에는 `workflows` 권한이 없어 거부된다(403). 워크플로 수정은 PC 커밋으로.
  (`gh workflow run`으로 기존 워크플로를 **실행**하는 것은 가능 — 2026-12-04 확인)
- `watchlist.json`에 실제 수량·평단·평가액·계좌 정보를 넣지 않는다(공개 저장소, L2 금지).
- `docs/data/*.json`을 손으로 편집하지 않는다. 반드시 `scripts/`로 생성한다.
- `core/`·`scripts/`에서 `streamlit`을 import하지 않는다(NAS·Actions에서 깨진다).
- 웹 빌드가 `watchlist.json`을 **쓰지** 않는다(알림 자동화 소유).
- `git push --force` 금지. 공개 문서에 전화번호·집주소·서버 주소를 남기지 않는다.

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

*기준 스냅샷 커밋 `b9b899b` · 구현 커밋 `26e65ef` · 스냅샷 주기 `평일 장중 30분마다`(장전 07:37 · 마감 15:47 KST) · 다음 확인: `GEMINI_API_KEY` 등록 후 첫 정기 실행 확인*
