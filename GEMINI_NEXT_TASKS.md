# GEMINI_NEXT_TASKS.md — stock-platform 다음 작업 지시서

> **읽는 사람**: PC에서 Antigravity(`agy`) / Gemini CLI로 이 저장소를 구현하는 작업자.
> **먼저 읽을 것**: `README.md` → `ROADMAP_NAS_WEB.md`(특히 §2.4 공개 등급, §7 Phase별 체크리스트) → 이 문서.
> **작성 기준**: 2026-12-04 02:50 KST · `main` = `10e152a` · 라이브 <https://hyosungkwon.github.io/stock-platform/> (Pages `built`, HTTPS 적용)
> **작업 순서**: 아래 작업 1 → 2 → 3 → 4 순서. 작업마다 `git pull --rebase` → 검증 → 커밋 → `git push origin main`.

---

## 0. 완료된 것 — 다시 구현하지 말 것

| Phase | 커밋 | 내용 |
|---|---|---|
| Phase 1 | `6ca739e` | GitHub Pages 정적 웹앱(`docs/`) + Actions L1 스냅샷 파이프라인(`.github/workflows/snapshot.yml`) |
| Phase 2 | `b7d1cb0` | n8n v5 워크플로(`docs/n8n/n8n-stock-alert-v5.json`) + `scripts/check_tickers.py` 이관 |
| Phase 3 | `2795b58` | NAS FastAPI 허브(`hub/`), SweetHome 연동 총자산·준비도(`hub/calc/networth.py`), `DATA_DIR`·배치 평가 |
| Phase 4 | `10e152a` | Gemini LLM 어댑터(`utils/llm.py`), 지연 import, 요구사항 3분할, `docs/data/ai_brief.json` |

**지금 실제로 존재하는 산출물**
- 웹 3탭(시장 · 종목 · 모의투자) + AI 브리핑 카드, 모바일 하단 탭바. `docs/index.html`, `docs/app.js`, `docs/style.css`
- `docs/data/`: `meta.json` · `market.json` · `signals.json`(35종목, 48KB) · `charts.json`(155KB) · `sim.json` · `ai_brief.json` — 2026-12-04 01:52 KST 생성분
- 로컬 검증 통과: `python scripts/validate_snapshot.py --dir docs/data` → `VALIDATION PASSED: docs/data (5개 핵심 스냅샷 정상, L2 누출 없음)`
- `.gitignore` 예외(`!docs/data/*.json`, `!docs/n8n/*.json`, `!hub/config/*.json`) 적용됨

### 저장소 밖에서 확인한 사실 3개 (2026-12-04 02:30 기준, 작업 1의 배경)

1. **`Snapshot for Pages` 워크플로는 등록·active지만 실행 기록이 0건이다.** 첫 스케줄은 2026-12-04 07:30 KST. 즉 "Actions에서 도는지"는 아직 검증된 적이 없다.
2. **`docs/data/ai_brief.json`이 `"provider": "rule", "source": "fallback"`** 이다. Gemini 호출이 실패했거나 `GEMINI_API_KEY`가 저장소 Secret에 없다는 뜻이다(로컬 생성분일 가능성도 있음).
3. **`docs/data/networth_public.json`이 없다**(라이브 404). 그래서 시장 탭의 `🏠 내집마련 준비도` 카드가 `hidden` 상태다.

> Pickle 쪽 GitHub 연결에는 Secrets 읽기 권한이 없어(`gh secret list` → 403) 키 등록 여부는 **PC에서 직접 확인**해야 한다.

---

## 작업 1. `snapshot.yml`이 GitHub Actions에서 깨끗하게 도는지 검증 (P0)

**왜** — 웹페이지의 모든 숫자가 이 워크플로에서 나온다. 아직 한 번도 돈 적이 없으므로 첫 실행에서 깨질 수 있고, 깨지면 라이브는 01:52 스냅샷에 멈춘다.

**할 일**
1. 첫 실행 결과 확인
   ```bash
   gh run list -R hyosungkwon/stock-platform --workflow=snapshot.yml --limit 5
   gh run view <run_id> -R hyosungkwon/stock-platform --log-failed
   ```
2. 성공 판정 기준 3개
   - `Build public JSON snapshots` → `[SNAPSHOT]` 로그에 35종목 처리, 실패 종목이 있어도 exit 0
   - `Validate snapshots` → `VALIDATION PASSED`
   - `Commit if changed` → 커밋 메시지 `chore(snapshot): <UTC>` 로 `docs/data`만 변경
3. **Gemini 브리핑 켜기** — 실패 원인이 키라면 GitHub 웹에서
   `Settings → Secrets and variables → Actions → New repository secret` 에 `GEMINI_API_KEY` 등록.
   모델명은 *Variables* 탭에 `GEMINI_MODEL`(예: `gemini-2.5-flash`)로 두면 워크플로가 `vars.GEMINI_MODEL`로 읽는다. 키가 없어도 워크플로는 실패하면 안 된다(폴백 유지).
4. **L2 누출 0건 확인** — 스냅샷 커밋 diff에 `quantity` · `value_krw` · `cost_krw` · `pnl_krw` · 계좌번호가 없어야 한다. `scripts/validate_snapshot.py`의 L2 금지 키 검사가 이미 있으니, 검사 목록에 `avg_price` · `account` 를 추가한다.
5. **실행 시간 여유 확인** — `timeout-minutes: 15` 안에 3스텝이 끝나는지 로그의 step 소요 시간을 본다. 35종목 + charts + AI 브리핑이 12분을 넘으면 `--max-tickers`를 25로 낮추고, 그 사실을 `README.md`에 적는다.

**수용 기준**
- [ ] 07:30 · 09:05 · 15:45 KST 3회가 모두 success (또는 실패 사유가 로그에 명시되고 데이터는 직전 값 유지)
- [ ] `docs/data/ai_brief.json`의 `provider`가 `gemini`이거나, `fallback`이면 그 사유가 워크플로 로그에 남는다
- [ ] 스냅샷 커밋 diff에 L2 키 0건
- [ ] 첫 실행 후 라이브 `meta.json.generated_at`이 당일로 갱신됨

---

## 작업 2. `watchlist.json` 스키마를 n8n 알림과 통일 — 매도(익절·손절) 알림 추가 (P0)

**왜** — 지금 `watchlist.json`에는 `tp_pct`/`sl_pct`가 있는데 **n8n v5는 `buy1`·`buy2`·`surgePct`·`dropPct`만 읽는다**. 그래서 "사면 언제 팔지" 알림이 없다. 실보유 종목의 익절·손절 시점을 놓친다.

**현재 스키마(실측, `watchlist.json` 2026-12-04 01:05 갱신분)**
```json
{"updated_at":"...","watchlist":[{"code":"267260","name":"HD현대일렉트릭",
 "buy1":493000,"buy2":481000,"tp_pct":2.5,"sl_pct":-2.0,"surgePct":3.0,"dropPct":-2.5}]}
```

**할 일**
1. 스키마에 **선택 필드**를 추가한다(기존 필드는 그대로 유지 = 하위 호환).
   ```json
   {"code":"005930","name":"삼성전자","buy1":198000,"buy2":195000,
    "tp_pct":2.5,"sl_pct":-2.0,"surgePct":3.0,"dropPct":-2.5,
    "holding":true,"tpPrice":203000,"slPrice":192000}
   ```
   - `holding`은 **불리언(감시 대상 보유 여부)만**. `tpPrice`/`slPrice`는 절대 가격.
   - **실제 수량·평단·평가액은 절대 넣지 않는다** — 이 파일은 공개 저장소다(`ROADMAP_NAS_WEB.md` §2.4 L2). 수량·평단은 NAS `hub/data`에만 둔다.
2. `docs/n8n/n8n-stock-alert-v5.json`의 `Code: Evaluate Price Alerts` 노드에 매도 판정을 추가한다.
   - 조건: `w.holding === true && w.tpPrice && price >= Number(w.tpPrice)` → `🟥 [익절]`, `w.slPrice && price <= Number(w.slPrice)` → `🟥 [손절]`
   - 중복 방지 키는 기존 패턴 그대로 `code_tp` / `code_sl` (날짜 바뀌면 리셋)
   - `docs/n8n/README.md`의 "어떤 노드가 어떤 조건을 보는지" 표에 2행 추가
3. `scripts/build_snapshot.py`가 `signals.json`의 `watchlist[]`에 새 필드를 **그대로 통과**시키는지 확인한다(웹은 `holding`만 읽어 "보유 중" 배지를 붙이면 된다. 배지까지 하면 `docs/app.js` 종목 카드에 `보유` 라벨).
4. `tests/test_snapshot_phase1.py`에 스키마 통과 테스트 1건 추가(`holding`/`tpPrice` 없어도 통과, 있어도 통과).

**수용 기준**
- [ ] 기존 `watchlist.json`(선택 필드 없음)으로 웹 빌드·n8n v5가 **그대로** 동작한다
- [ ] `holding:true`+`tpPrice`를 넣으면 n8n 수동 테스트에서 익절 문구가 1회 발송되고, 같은 날 재실행 시 중복 발송 0건
- [ ] `signals.json`에 수량·평단 계열 키가 0건 (`validate_snapshot.py` 통과)
- [ ] n8n 워크플로 JSON은 **저장소에만** 커밋하고, 실제 n8n 반영은 사용자가 임포트한다(아래 §하지 말 것)

---

## 작업 3. SweetHome `tx_41463.json` 연동 — Phase 3 준비도 계산을 3년 실거래 기준으로 (P1)

**왜** — `hub/calc/networth.py`는 지금 `latest.json`·`bargains.json`만 읽는다. `tx_41463.json`(기흥구 3년 전체, 라이브 789KB, HTTP 200 확인)은 **아무 코드도 쓰지 않는다**. 그래서 준비도의 `home.source`가 "최신 1건"에만 의존하고, 목표가 9.7억이 시세 대비 어디인지 알 수 없다.

**할 일**
1. `hub/calc/networth.py`에 `fetch_sweethome_tx(lawd="41463", complex_id=1040, area=84.92, tol=0.5)` 추가
   - `https://raw.githubusercontent.com/hyosungkwon/sweethome/main/frontend/public/data/tx_41463.json`
   - 응답 형태: `{ "<complex_id>": [[id, 동?, 계약일, 가격(만원), 층, 전용면적, ?, 해제여부], …] }` — **해제 1(7번째 인덱스)은 제외**, `직거래`도 기본 제외
   - 계산: `median_3m`(최근 3개월 중위), `median_prev3m`, `chg_pct`, `median_by_year`(3년), `recent3`(계약일·가격·층), `min_52w`
   - 789KB 다운로드이므로 **07:20 1회 + 하루 파일 캐시**(`/volume1/docker/hub/data/cache/tx_41463.json`), 실패 시 직전 캐시 사용, 캐시도 없으면 기존 `latest.json` 경로로 폴백
2. `networth.json`의 `home`에 필드를 추가한다(추가만, 기존 키 유지).
   ```json
   "market": {"median_3m_krw":945000000,"median_prev3m_krw":960000000,"chg_pct":-1.6,
              "median_by_year":{"2024":779000000,"2025":800000000,"2026":930000000},
              "min_52w_krw":930000000,"recent3":[{"date":"2026-11-20","krw":970000000,"floor":23}]},
   "target_vs_median_pct": 2.6
   ```
3. 계산 규칙은 `ROADMAP_NAS_WEB.md` §5.2의 LTV 40% · 대출 3억 8,800만 · 필요자본 6억 1,600만을 **그대로** 유지한다(이 문서에서 새로 만들지 말 것). `hub/config/home.json`의 `target_price_krw` 9.7억도 유지.
4. `tests/test_phase3.py`에 tx 파싱 단위 테스트 3건: ①해제 행 제외 ②중위 계산 ③응답 실패 시 캐시 폴백.
5. **웹 준비도 게이지**(`docs/data/networth_public.json`)는 이 작업에서 자동으로 켜지 않는다. 게시 경로가 정해지지 않았으므로 **비워 둔다**(§사용자 결정 필요).

**수용 기준**
- [ ] `networth.json.home.market.median_by_year`가 2024 7.79억 → 2025 8.0억 → 2026 9.3억대 흐름으로 나온다
- [ ] 1040 최근 실거래 `recent3`가 `tx_41463.json`의 최신 3건과 일치(해제·직거래 제외)
- [ ] tx 다운로드 실패 시 허브가 죽지 않고 직전 `latest.json` 값으로 응답한다
- [ ] NAS RAM 사용률 70% 미만 유지(허브 80~150MB)

---

## 작업 4. 상단에 앱 이동 링크(포털 · SweetHome) 추가 (P1)

**왜** — 만든 페이지가 5개인데 서로 오갈 길이 없다. 사용자는 "한 페이지에서 골라 들어가기"를 원한다.

**할 일**
1. `docs/index.html` 상단 `topbar`의 `brand` 오른쪽에 외부 링크 묶음을 넣는다. 모바일에서는 아이콘만.
   - `🏠 SweetHome` → `https://hyosungkwon.github.io/sweethome/`
   - `🧩 앱 모음(포털)` → `https://hyosungkwon.github.io/`
2. **포털 루트는 아직 404다.** 저장소 `hyosungkwon.github.io`가 만들어지기 전까지는 링크를 `title="준비 중"` + `aria-disabled` 로 두고, 새 탭 이동은 막는다(404로 보내면 사용자는 고장으로 읽는다). 저장소가 생기면 `href`만 켜면 된다.
3. 모바일 하단 탭바는 **3개(시장·종목·모의투자) 그대로** 둔다. 4번째 탭을 넣으면 게임 탭처럼 오해된다. 앱 이동은 상단 아이콘 + footer 링크로만.
4. `docs/style.css`에 `.app-links`(44px 터치 영역, `gap:8px`) 추가. 390×844에서 가로 넘침 0 확인.
5. `README.md`에 "관련 앱" 3줄 추가(SweetHome · mind-arena · land-rpg — 포털은 준비 중).

**수용 기준**
- [ ] 390×844 · 360px에서 상단 링크가 겹치지 않고 가로 스크롤이 생기지 않는다
- [ ] 새 탭(`target="_blank" rel="noopener"`)으로 열린다
- [ ] 포털 링크는 저장소 생성 전까지 404로 이동하지 않는다

---

## 사용자 결정이 필요한 것 (Gemini가 임의로 정하지 말 것)

| 항목 | 현재 | 결정할 사람 |
|---|---|---|
| `docs/data/networth_public.json` 게시 경로 | 없음(준비도 게이지 숨김) | 사용자 — ①NAS에서 `git push` ②n8n이 GitHub API로 커밋(토큰 필요) 중 선택 |
| n8n 워크플로 반영 | 저장소에 JSON만 있음 | 사용자 — n8n 화면에서 임포트·Publish |
| `GEMINI_API_KEY` Secret | 미확인 | 사용자 — GitHub 웹에서 등록 |

---

## 하지 말 것

- **`.github/workflows/*.yml` 푸시는 PC에서만.** Pickle 쪽 GitHub App에는 `workflows` 권한이 없어 거부된다(403). 워크플로 수정은 PC 커밋으로.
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

# 2) 로컬 화면 확인
python -m http.server -d docs 8000

# 3) Actions 상태
gh run list -R hyosungkwon/stock-platform --limit 5
gh run view <run_id> -R hyosungkwon/stock-platform --log-failed

# 4) 라이브 확인
curl -s https://hyosungkwon.github.io/stock-platform/data/meta.json | head -20
curl -s -o /dev/null -w "%{http_code}\n" https://hyosungkwon.github.io/stock-platform/

# 5) L2 누출 0건
grep -o '"\(quantity\|value_krw\|cost_krw\|pnl_krw\|avg_price\)"' docs/data/*.json | sort -u

# 6) 커밋
git add -A && git commit -m "feat(v1.x.x): ..." && git push origin main
```

*기준 커밋 `10e152a` · 다음 갱신: 작업 1~4 완료 후*
