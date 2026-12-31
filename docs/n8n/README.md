# 📡 NAS n8n 주식 알림 워크플로 (v5)

`n8n-stock-alert-v5.json`은 **실시간 가격 알림(v3 방식)** 과 **파이썬 기술적 신호(`docs/data/signals.json`)** 를 하나로 결합한 워크플로입니다.
n8n JS 안에서 RSI·볼린저를 재계산하던 v4의 중복 계산을 완전히 제거하고, `utils/indicators.py`가 만든 점수를 단일 기준(Single Source of Truth)으로 사용합니다.

## 노드별 역할 및 판정 조건

| 노드 | 소스 | 주기 / 캐시 | 판정 조건 및 역할 |
|---|---|---|---|
| `Schedule (2m Market Hours)` | cron `*/2 9-15 * * 1-5` | 평일 09:00~15:58, 2분 | 장중 정기 실행 (`Asia/Seoul`) |
| `Manual Test Trigger` | 수동 실행 | 즉시 | 중복 방지·캐시 무시 테스트 및 연결 확인 메시지 발송 |
| `HTTP: Fetch watchlist.json` | GitHub raw `watchlist.json` | 2분 (cache-buster) | 감시 종목·기준선 읽기 전용 로드 |
| `HTTP: Naver Realtime Batch` | 네이버 `polling.finance.naver.com` | 2분, **codes 일괄 1회** | 종목 수가 늘어나도 HTTP 1회로 실시간 시세 조회 |
| `Code: Evaluate Price Alerts` | 네이버 실시간 + `watchlist.json` | 당일 중복 방지(자정 리셋) | 1차 매수선(`price <= buy1`), 2차 매수선(`price <= buy2`), 급등(`>= surgePct`), 급락(`<= dropPct`), **익절(`holding && price >= tpPrice`), 손절(`holding && price <= slPrice`)** |
| `Code: Signals 10m Cache Gate` | Workflow Static Data | **10분 TTL 캐시** | `signals.json` 과호출 방지 (만료 시에만 HTTP 호출) |
| `HTTP: Fetch signals.json` | GitHub raw `docs/data/signals.json` | 10분 캐시 | GitHub Actions가 평일 장중 30분마다 갱신한 파이썬 지표 스냅샷 로드 |
| `Code: Evaluate Python Signals` | `signals.json` (감시 종목 필터) | 에지 트리거 + 당일 중복 방지 | RSI 과매도(`<30`, Stoch `<20` 시 강한), RSI 과매수(`>70`), 볼린저 하단 이탈(`price < bb_lower`), 52주 신고가 돌파(`breakout_52w`), 종합 점수 `>=5` / `<=-5` 신규 진입, KOSPI 약세장 경고(1일 1회) |
| `Code: Format Telegram Message` | Merge 결과 | - | `signals.json`의 `signals[]` 근거 문장을 그대로 인용해 메시지 조립 |
| `Telegram (@Stock_Kwonbot)` | Telegram Bot API | 알림 발생 시만 | `@Stock_Kwonbot` 으로 최종 발송 |

### watchlist.json 스키마 — 매도(익절·손절) 알림 (2026-12-04 추가)

기존 필드는 그대로 두고 **선택 필드만** 추가했습니다(하위 호환).

```json
{"code":"005930","name":"삼성전자","buy1":198000,"buy2":195000,
 "tp_pct":2.5,"sl_pct":-2.0,"surgePct":3.0,"dropPct":-2.5,
 "holding":true,"tpPrice":203000,"slPrice":192000}
```

| 필드 | 타입 | 의미 |
|---|---|---|
| `holding` | boolean | 실제로 보유 중인 감시 종목인지. **`true`일 때만** 익절·손절 알림을 보냅니다 |
| `tpPrice` | number(원) | 익절 기준 **절대 가격**. `price >= tpPrice` → `🟥 [익절]` |
| `slPrice` | number(원) | 손절 기준 **절대 가격**. `price <= slPrice` → `🟥 [손절]` |

- 중복 방지 키는 기존 패턴과 같습니다: `code_tp` · `code_sl`(KST 날짜가 바뀌면 리셋). 수동 테스트는 중복 방지를 무시하므로 1회 발송으로 확인할 수 있습니다.
- **수량·평단·평가액·계좌번호는 절대 넣지 않습니다** — 이 파일은 공개 저장소이고, `scripts/validate_snapshot.py`가 `quantity`·`avg_price`·`account` 등을 차단합니다. 실제 수량·평단은 NAS `hub/data`에만 둡니다.
- 웹(`docs/app.js`)은 `holding:true` 종목에 `보유` 배지를 붙이고, `tpPrice`/`slPrice`가 있으면 퍼센트 대신 금액으로 표시합니다.


## NAS n8n 적용 절차 (`http://172.30.1.14:5678`)
1. Phase 1의 `docs/data/signals.json`이 GitHub에 정상 갱신되는 것을 확인합니다.
2. n8n 웹 UI → **Workflows → Import from File** → `docs/n8n/n8n-stock-alert-v5.json` 선택.
3. `Telegram (@Stock_Kwonbot)` 노드에서 기존 Telegram Bot Credential 선택 및 `chatId` 확인(또는 NAS n8n 환경변수 `TELEGRAM_CHAT_ID` 설정).
4. **Test workflow** 버튼으로 수동 테스트 1회 실행 → 텔레그램에 `✅ [v5 수동 테스트 정상]` 수신 확인.
5. v5를 **Active(Publish)** 로 전환합니다(운영 중).

---

# 🤖 모의투자 체결 텔레그램 알림 (`n8n-sim-trade-alert.json`)

GitHub Actions가 평일 장중 30분 간격으로 갱신하는 `docs/data/sim.json`에서 **신규 가상 매수·매도 체결**만 감지해 `@Stock_Kwonbot`으로 발송합니다.

## 노드별 역할 및 중복 방지

| 노드 | 주기 / 소스 | 판정 조건 및 역할 |
|---|---|---|
| `Schedule (30m after snapshot)` | `Asia/Seoul` · `40 7` · `10,40 9-15` · `50 15` (월~금) | Actions 스냅샷 커밋(07·37·47분) 직후 3분 여유로 폴링 |
| `Manual Test Trigger` | 수동 실행 | 연결 확인용 1건 발송 (`✅ [모의투자 알림 연결됨]`) |
| `Build Run Context (Manual)` | `$execution.mode` | 수동/정기 구분 + 캐시버스터(`Date.now()`) 생성 |
| `HTTP: Fetch sim.json` | GitHub raw `docs/data/sim.json` | 최신 모의투자 스냅샷 로드 |
| `Code: Diff New Trades` | Workflow Static Data (`simSent`) | 중복 방지 키 `date\|action\|ticker\|shares\|price` 비교 · 7일 지난 키 자동 정리 |
| `IF: Has New Trade?` | `$json.message` 비어있지 않음 | 신규 체결이 0건이면 조용히 종료 |
| `Telegram (@Stock_Kwonbot)` | Telegram Bot API | 체결가·수량·사유·점수/RSI·수수료·세후손익·총자산 발송 |

## 적용 절차 및 주의사항
1. n8n 웹 UI → **Workflows → Import from File** → `docs/n8n/n8n-sim-trade-alert.json` 선택.
2. `Telegram (@Stock_Kwonbot)` 노드에서 기존 Telegram Credential 및 `chatId`(`$env.TELEGRAM_CHAT_ID`) 확인.
3. **Test workflow** 버튼으로 수동 테스트 1회 실행 → `✅ [모의투자 알림 연결됨]` 1건 수신 확인 (같은 상태에서 재실행 시 0건).
4. **Active(Publish)** 로 전환.
   - **첫 정기 실행**: 수동 테스트 없이 바로 Active해도 과거 체결을 폭탄 발송하지 않고 `simSent`에 조용히 기록만 한 뒤, 그다음 정산의 신규 체결부터 발송합니다.
   - **L2 보안**: 메시지에는 실제 계좌·보유 수량이 전혀 포함되지 않으며, 공개 `sim.json`의 가상 모의투자 수치만 전송합니다.

---

# 🧾 Phase 7 n8n 계약 — 수동 주문 큐(`sim_orders.json`) · 정각 `workflow_dispatch`

## 1. 주문 큐 계약 (텔레그램 봇 v9 → 루트 `sim_orders.json`)
- **경로**: 저장소 루트 `sim_orders.json` (GitHub Contents API `GET`/`PUT`, `branch: "main"`). `docs/data/`나 `data/`에는 쓰지 않습니다.
- **명령**: `/매수 <코드> <수량> [가격]` · `/매도 <코드> <수량(0=전량)> [가격]` · `/주문`
- **필수 스키마**: `{schema: 1, updated_at, orders: [{id, ts, action, code, name, qty, price, source: "telegram", note, processed: false}]}` (최대 200건, `processed==true` 오래된 순 절삭).
- **역할 분리**: n8n 챗봇은 주문 접수·거절 응답과 `sim_orders.json` 커밋 + `workflow_dispatch` 호출만 담당하며, 실제 체결 정산은 `core/orders.py`(GitHub Actions) 단일 원천이 수행합니다. 체결 알림은 기존 `n8n-sim-trade-alert.json`이 `sim.json` `trades[]` diff로 발송합니다(중복 금지).

## 2. 정각 스냅샷 트리거 (`n8n-snapshot-dispatcher.json` · Phase 12-1/13-1 정본)
- **파일**: [`docs/n8n/n8n-snapshot-dispatcher.json`](n8n-snapshot-dispatcher.json) (NAS n8n → **Workflows → Import from File** 후 Active 전환)
- **배경**: GitHub 무료 티어 `schedule` 크론은 실측 하루 2~3회로 지연·누락되므로, 장중 정각 신뢰성은 **NAS n8n의 `workflow_dispatch`가 정본**이고 `snapshot.yml`(크론 2줄 + KST 장중 게이트)이 보조 역할을 합니다.
- **엔드포인트**: `POST https://api.github.com/repos/hyosungkwon/stock-platform/actions/workflows/snapshot.yml/dispatches` (`{"ref":"main"}`)
- **필요 환경변수**: NAS n8n `GITHUB_TOKEN` (`Actions: Read and write` 권한) · `TELEGRAM_CHAT_ID`
- **노드 흐름 (`Asia/Seoul`)**: `Schedule (7,37 7 / 7,37 9-15 * * 1-5)` → `Code: KST Market Gate` (07:05~07:55 · 09:00~15:45) → `HTTP: Check Latest Run` (`GET .../runs?per_page=1`, `in_progress`/`queued`면 스킵) → `HTTP: Dispatch snapshot.yml` → `Code: Verify 204 & Format Alert` (정기 성공 204는 조용히 종료 · 수동 테스트 또는 403/404 실패 시만 `@Stock_Kwonbot` 알림).

## 3. 호환성 유지
- `watchlist.json` · `signals.json` · `sim.json` 기존 키와 타입은 변경되지 않았으며, 신규 필드(`watchlist[].suggested_*`, `sim.queue`, `trades[].order_id/order_source`)와 신규 선택 파일(`sim_history.json`, `sim_orders_log.json`, `backtest_strategies.json`)만 추가되었습니다.

## 4. Phase 8·9 추가 계약 — n8n은 **큐에 넣기만** 한다 (2026-12-07 갱신)

| 항목 | 파일 | n8n이 해도 되는 것 | 절대 하지 않는 것 |
|---|---|---|---|
| 전략 설정 | 루트 `sim_config.json` | 읽기(현재 상한·비중 표시용) | **쓰기 금지** — 웹 `[💾 GitHub sim_config.json 저장]`과 `reset_sim.py`만 씁니다 |
| 콜드 스타트 | `sim_config.json`의 `reset_token` | 읽기(초기화 시각 표시용) | 토큰 발급·수정 금지(웹 2단계 확인 전용) |
| 1회 주문 상한 | `sim.json` `strategy.max_order_krw` | 읽기 | 클라이언트에서 임의로 캡을 바꾸지 않음 — 초과 주문은 서버가 `ORDER_EXCEEDS_MAX`로 거절 |
| 주문 결과 | `docs/data/sim_orders_log.json` | 읽기(체결/거절 알림 발송) | 파일 쓰기 금지 — `core/orders.py` 산출물 |
| 백테스트 | `docs/data/backtest_strategies.json` | 읽기(`test_win_rate_pct`·`excess_pct`로 알림 문구 보강) | 재계산·덮어쓰기 금지 — `scripts/backtest_strategies.py`가 단일 생성자 |

### `signals.json` 필드 변경 (2026-12-07, 유니버스 200→221종목 대응) — n8n 확인 사항
목록 파일이 가벼워졌습니다. **n8n이 읽는 키는 그대로 남아 있습니다.**

| n8n 노드 | 읽는 키 | 상태 |
|---|---|---|
| `Code: Evaluate Python Signals` (알림 v5) | `s.daily.snapshot.{stoch_k, bb_lower, price, breakout_52w}`, `s.rsi`, `s.bb_lower`, `s.price`, `s.final_score`, `s.signals[0]` | ✅ 유지 (`signals` 문장은 **첫 1줄만** 남음, 전체는 `detail/<코드>.json`) |
| `Code: Format mf_v1 Response` (챗봇 v5) | `sig.factors.*.score`, `sig.composite`, `sig.risk_reward.rr`, `sig.flags` | ✅ 유지 (`factors`는 점수·가중치만, notes는 detail) |

- 목록에 더 이상 없는 키: `tf_agreement`, `macd`, `bb_upper`, `bb_lower`, `weekly`, `entry_plan`, `relative_strength`, `factors.*.notes`, `daily.snapshot`의 전체 필드.
  n8n에서 이 중 하나가 필요해지면 `https://raw.githubusercontent.com/hyosungkwon/stock-platform/main/docs/data/detail/<코드>.json`을 따로 받아야 합니다(종목당 1회).

### 주문 거절 문구 통일(§9.5) — 텔레그램 알림을 붙일 때 그대로 사용
`sim_orders_log.json`의 `results[]`에서 `status != "FILLED"` 인 항목을 골라 `reason_code`를 아래 문구로 매핑합니다(웹 `docs/js/orders.js`의 `ORDER_REJECT_REASONS`와 동일).

| `reason_code` | 문구 |
|---|---|
| `INSUFFICIENT_CASH` | 가용 현금이 부족합니다. |
| `QTY_EXCEEDS_POSITION` | 보유 수량보다 많이 매도할 수 없습니다. |
| `PRICE_OUT_OF_RANGE` | 지정가가 현재가 허용 범위를 벗어났습니다. |
| `ORDER_EXCEEDS_MAX` | 1회 수동 주문 상한을 넘었습니다. |
| `EXPIRED` | 지정가 주문이 24시간 안에 체결되지 않아 만료됐습니다. |

> ✅ `n8n-sim-trade-alert.json`에 `HTTP: Fetch sim_orders_log.json`(`onError: continueRegularOutput`, `neverError: true`) + `Code: Diff Rejected Orders` 노드가 반영되었습니다(Phase 9.5). NAS n8n에서 워크플로를 재Import하면 체결 알림과 함께 거절 5종 문구가 웹과 동일하게 텔레그램으로 발송됩니다.



# 🙋 방문자 개인화 워크플로 (`n8n-personal-buyline-sample.json`) — Phase 11

웹 **내 설정 → n8n 워크플로 JSON 내보내기**가 브라우저에서 즉석 생성하는 파일입니다.
`n8n-personal-buyline-sample.json`은 저장소 `watchlist.json` 17종목(2026-12-31 기준 · P2에서 22종목 예정)으로 만든 **예시**(토큰 자리표시자)이고,
방문자는 자기 관심종목·매수선·봇 토큰·Chat ID가 주입된 자기 JSON을 내려받습니다.

| 노드 | 역할 |
|---|---|
| `Schedule (10분 · 국내 장중)` | cron `*/10 9-15 * * 1-5` (KST 장중 10분) |
| `Manual Test Trigger` | 수동 1회 테스트 |
| `Code: 내 관심종목` | 내보낼 때 주입된 `{code,name,buy1,buy2}` 배열을 그대로 반환(외부 파일 의존 없음) |
| `IF: 국내 종목 있음` | 6자리 코드가 하나도 없으면(미국 전용) 여기서 멈춤 |
| `HTTP: 네이버 현재가` | `polling.finance.naver.com` 일괄 1회 조회 |
| `Code: 매수선 판정` | `price <= buy1`(1차) / `price <= buy2`(2차), Static Data 로 **당일 종목·단계별 1회**만 |
| `IF: 알림 있음` | 보낼 메시지가 있을 때만 |
| `HTTP: 텔레그램 전송` | `https://api.telegram.org/bot{TOKEN}/sendMessage` (토큰이 URL에 주입됨) |

- **미국 종목은 이 워크플로에서 판정하지 않습니다**(네이버 실시간 API가 KRX 코드 기준). `meta.usCount`에 제외 종목 수가 남습니다.
- 토큰을 입력하지 않고 내보내면 `YOUR_TELEGRAM_BOT_TOKEN` / `YOUR_CHAT_ID` 자리표시자로 생성됩니다.
- ⚠️ 토큰이 들어간 JSON은 **공유 금지**. 이 저장소에는 토큰이 들어간 파일을 커밋하지 않습니다(예시 파일은 자리표시자).

---

# 📊 금요일 주간 신호 · 모의투자 성과 리포트 (`n8n-weekly-performance-report.json`) — Phase 14

매주 금요일 **18:30 KST**(`30 18 * * 5`)에 `docs/data/signal_performance.json`과 `docs/data/sim.json`을 읽어 5·10·20거래일 신호 적중률·지수 대비 초과수익·최근 채점 표본·공식 모의투자 총자산/보유 현황을 `@Stock_Kwonbot`으로 자동 발송합니다.

- **적용**: NAS n8n → **Workflows → Import from File** → [`docs/n8n/n8n-weekly-performance-report.json`](n8n-weekly-performance-report.json) → Telegram Credential 연결 → **Test workflow** 1회 확인 후 **Active**.
- **L2 보안**: 공개 가상 모의투자(`sim.json`)와 신호 성적표(`signal_performance.json`)만 읽으며 실제 계좌 정보는 포함하지 않습니다.

---

# 🗓️ 월간 모의투자 손익 리포트 (`n8n-sim-monthly-report.json`) — Phase 15-3

매월 1일 **08:30 KST**(`30 8 1 * *`)에 `docs/data/sim_journal.json`만 읽어 직전 월 청산 건수·승률·세후 손익·월 수익률·최고/최저 종목·누적 자산(지수 대비 있으면 포함)을 `SweethomeK/Stock_K`로 발송하며, 청산 0건인 달은 발송을 생략합니다.

- **적용(사용자 몫)**: NAS n8n → **Workflows → Import from File** → [`docs/n8n/n8n-sim-monthly-report.json`](n8n-sim-monthly-report.json) → `Telegram: SweethomeK/Stock_K` 노드의 Credential·`TELEGRAM_CHAT_ID` 확인 후 **Active**.
- **단일 원천**: `sim.json`을 재계산하지 않고 파생 완료된 `sim_journal.json`만 읽습니다(토큰 자리표시자만 포함).

---

# 💬 Stock_K 챗봇 v9 (`n8n-stock-chatbot-v9.json`) — 현재 NAS 운영본 (Phase 19+)

NAS n8n에서 운영 중인 `Stock_K 챗봇 v9 (AI브리핑·모의매매·장중거래대금·그룹방권한분리)`의 **공개용 예시본**입니다.
(구 `n8n-stock-chatbot-v5.json` 웹훅 예제는 옛 버전이라 삭제했습니다.)

- 노드 13개: `15초마다 새 메시지 확인` → `마지막 메시지 번호 읽기` → `텔레그램 새 메시지 가져오기` → `종목명 추출` → `네이버 종목 검색` → `종목 코드 선택` → `실시간 현재가 조회` → `컨센서스·수급·밸류 조회` → `30일 일봉 조회` → `종합 AI 지표 분석` → `텔레그램 답장 보내기`.
- **비밀값은 비워 두었습니다**: 봇 토큰은 `봇 토큰 입력` 노드의 `YOUR_BOT_TOKEN` 자리표시자, 관리자 Chat ID 는 `YOUR_ADMIN_CHAT_ID` 자리표시자로 치환한 예시본입니다. 실제 운영본은 NAS n8n 에만 있습니다(`ADMIN_CHAT_ID` · `TELEGRAM_CHAT_ID` 는 개인 정보라 저장소에 넣지 않습니다).
- 점수·종합 점수·플래그는 `docs/data/signals.json`(SSOT `docs/data/score_model.json` · `core/factors.py`)을 그대로 읽습니다.
