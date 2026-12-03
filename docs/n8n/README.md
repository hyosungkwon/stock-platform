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
| `Code: Evaluate Price Alerts` | 네이버 실시간 + `watchlist.json` | 당일 중복 방지(자정 리셋) | 1차 매수선(`price <= buy1`), 2차 매수선(`price <= buy2`), 급등(`>= surgePct`), 급락(`<= dropPct`) |
| `Code: Signals 10m Cache Gate` | Workflow Static Data | **10분 TTL 캐시** | `signals.json` 과호출 방지 (만료 시에만 HTTP 호출) |
| `HTTP: Fetch signals.json` | GitHub raw `docs/data/signals.json` | 10분 캐시 | Actions가 하루 3회 생성한 파이썬 지표 스냅샷 로드 |
| `Code: Evaluate Python Signals` | `signals.json` (감시 종목 필터) | 에지 트리거 + 당일 중복 방지 | RSI 과매도(`<30`, Stoch `<20` 시 강한), RSI 과매수(`>70`), 볼린저 하단 이탈(`price < bb_lower`), 52주 신고가 돌파(`breakout_52w`), 종합 점수 `>=5` / `<=-5` 신규 진입, KOSPI 약세장 경고(1일 1회) |
| `Code: Format Telegram Message` | Merge 결과 | - | `signals.json`의 `signals[]` 근거 문장을 그대로 인용해 메시지 조립 |
| `Telegram (@Stock_Kwonbot)` | Telegram Bot API | 알림 발생 시만 | `@Stock_Kwonbot` 으로 최종 발송 |

## NAS n8n 적용 절차 (`http://172.30.1.14:5678`)

1. Phase 1의 `docs/data/signals.json`이 GitHub에 정상 갱신되는 것을 확인합니다.
2. n8n 웹 UI → **Workflows → Import from File** → `docs/n8n/n8n-stock-alert-v5.json` 선택.
3. `Telegram (@Stock_Kwonbot)` 노드에서 기존 Telegram Bot Credential 선택 및 `chatId` 확인(또는 NAS n8n 환경변수 `TELEGRAM_CHAT_ID` 설정).
4. **Test workflow** 버튼으로 수동 테스트 1회 실행 → 텔레그램에 `✅ [v5 수동 테스트 정상]` 수신 확인.
5. 기존 v4 워크플로를 비활성화하고, v5를 **Active(Publish)** 로 전환합니다.
