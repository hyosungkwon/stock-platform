# 🖥️ NAS 24시간 경량 허브 (`hub/`)

시놀로지 DS920+ (4GB RAM, Docker 20.10.3)에서 **LAN 전용**으로 실행하는 FastAPI 읽기·정산 허브입니다.
실제 보유·현금·보증금(L2)은 `/volume1/docker/hub/data/` 에만 보관하며 GitHub에 절대 올리지 않습니다.

## 1. 개인 데이터 폴더 준비 (NAS SSH)

```bash
mkdir -p /volume1/docker/hub/data
cat > /volume1/docker/hub/data/.env <<'EOF'
HUB_TOKEN=여기에_랜덤_32자_토큰
LLM_PROVIDER=gemini
GEMINI_API_KEY=여기에_GEMINI_키
GEMINI_MODEL=gemini-3.6-flash
EOF
```

`/volume1/docker/hub/data/holdings.json` 및 `assets.json` 예시:
```json
// holdings.json
{
  "005930.KS": { "quantity": 10, "avg_price": 190000 }
}
```
```json
// assets.json
{
  "cash": [{ "name": "입출금", "amount": 10000000 }],
  "savings": [{ "name": "적금", "amount": 20000000 }],
  "jeonse_deposit": { "value_krw": 100000000, "note": "월세 보증금(회수 가능)" }
}
```

## 2. Docker 20.10.3 (DSM 6.2.4) 이미지 빌드 · 로드

Docker 23 미만은 zstd 레이어를 풀지 못하므로, 베이스 이미지(`python:3.11-slim`)를 gzip으로 변환해 로드합니다.

```bash
# PC 또는 빌드 머신에서 이미지 빌드 후 gzip tar로 저장
docker build -f hub/Dockerfile -t stock-hub:latest .
docker save stock-hub:latest | gzip > stock-hub.tar.gz

# 또는 원격 레지스트리 이미지 사용 시 skopeo gzip 재압축:
# skopeo copy --dest-compress-format gzip docker://python:3.11-slim docker-archive:python311.tar:python:3.11-slim

# NAS에서 로드 및 실행 (LAN 전용, 메모리 256MB 상한)
gunzip -c stock-hub.tar.gz | docker load
docker run -d --name stock-hub --restart always \
  --memory=256m \
  -p 172.30.1.14:8000:8000 \
  --env-file /volume1/docker/hub/data/.env \
  -v /volume1/docker/hub/data:/data \
  stock-hub:latest
```

## 3. 동작 확인 및 n8n 연동

```bash
curl http://172.30.1.14:8000/health
curl -X POST -H "x-api-key: $HUB_TOKEN" http://172.30.1.14:8000/refresh
```

n8n에서는 `docs/n8n/n8n-hub-daily-networth.json`을 임포트하여 매일 **07:30 KST**에 `/refresh`를 호출하고 `telegram_text`를 `@Stock_Kwonbot`으로 발송합니다.

## 4. SweetHome 3년 실거래 캐시 (`tx_41463.json`)

`POST /refresh`는 SweetHome 공개 데이터에서 `tx_41463.json`(기흥구 3년, 약 789KB)을 읽어
`networth.json`의 `home.market`(3개월 중위·연도별 중위·최근 3건·52주 최저)을 만듭니다.

- 다운로드는 **하루 1회**(24시간 TTL). 컨테이너 안 `HUB_DATA_DIR=/data` 기준 `/data/cache/tx_41463.json` = NAS `/volume1/docker/hub/data/cache/tx_41463.json`
- 다운로드 실패 → 직전 캐시 사용(`market.cache = "stale_cache"`), 캐시도 없으면 `latest.json` 단일 거래로 폴백(`market = null`)
- 단지·면적 기준은 `hub/config/home.json`의 `complex_id` · `lawd_code` · `area_m2` · `area_tol_m2`(84.92㎡ ±0.5)
- 해제(취소)·직거래 행은 집계에서 제외합니다.
