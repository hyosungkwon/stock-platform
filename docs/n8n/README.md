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
| `HTTP: Fetch signals.json` | GitHub raw `docs/data/signals.json` | 10분 캐시 | Actions가 하루 3회 생성한 파이썬 지표 스냅샷 로드 |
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
5. 기존 v4 워크플로를 비활성화하고, v5를 **Active(Publish)** 로 전환합니다.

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

