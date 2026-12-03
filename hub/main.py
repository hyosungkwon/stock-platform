"""
hub/main.py — 시놀로지 NAS 24시간 경량 허브 API (FastAPI, LAN 전용, x-api-key 인증).

엔드포인트 (§4.3):
  - GET  /health           : 컨테이너 생존 확인 (인증 없음)
  - GET  /signals?codes=.. : 최신 신호 (캐시된 signals.json 필터)
  - GET  /networth         : 개인 총자산 · 내집마련 준비도 (L2, NAS 전용)
  - GET  /networth/public  : 금액 제외 마스킹 준비도 (L2')
  - GET  /networth/history : SQLite 최근 N일 추이
  - POST /refresh          : 시세·SweetHome 재조회 → networth.json + SQLite 갱신 + 텔레그램 문구 반환
"""

from __future__ import annotations

import hmac
import json
import logging
import os
import sys
import time
from pathlib import Path
from typing import Optional

import requests
from fastapi import Depends, FastAPI, Header, HTTPException, Query

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from core.market import fetch_batch_prices  # noqa: E402
from hub.calc.networth import (  # noqa: E402
    build_public_networth,
    calculate_networth,
    fetch_sweethome_source,
    fetch_sweethome_tx,
    format_daily_briefing,
    load_home_config,
    load_json_file,
)
from hub.calc.storage import query_history, record_daily_networth  # noqa: E402

logger = logging.getLogger("hub")
logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")

HUB_DATA_DIR = Path(os.getenv("HUB_DATA_DIR", str(ROOT_DIR / "hub" / "data")))
HUB_CONFIG_PATH = Path(os.getenv("HUB_HOME_CONFIG", str(ROOT_DIR / "hub" / "config" / "home.json")))
HUB_TOKEN = os.getenv("HUB_TOKEN", "")
SIGNALS_CACHE_TTL = int(os.getenv("SIGNALS_CACHE_TTL", "600"))

_signals_cache: dict = {"doc": None, "ts": 0.0}

app = FastAPI(
    title="Stock Platform NAS Hub",
    version="1.0.0",
    description="LAN-only read-only asset & signal hub for Synology DS920+",
)


def verify_api_key(x_api_key: Optional[str] = Header(default=None, alias="x-api-key")) -> None:
    expected = os.getenv("HUB_TOKEN", HUB_TOKEN)
    if not expected:
        raise HTTPException(status_code=503, detail="HUB_TOKEN이 서버 환경변수에 설정되지 않았습니다.")
    if not x_api_key or not hmac.compare_digest(x_api_key, expected):
        raise HTTPException(status_code=401, detail="유효하지 않은 x-api-key 입니다.")


def _data_dir() -> Path:
    return Path(os.getenv("HUB_DATA_DIR", str(HUB_DATA_DIR)))


def _config_path() -> Path:
    return Path(os.getenv("HUB_HOME_CONFIG", str(HUB_CONFIG_PATH)))


def _get_cached_signals(force: bool = False) -> dict:
    now = time.time()
    if not force and _signals_cache["doc"] and (now - _signals_cache["ts"]) < SIGNALS_CACHE_TTL:
        return _signals_cache["doc"]

    cfg = load_home_config(_config_path())
    url = cfg.get("signals_url", "")
    local_fallback = ROOT_DIR / "docs" / "data" / "signals.json"

    if url:
        try:
            r = requests.get(f"{url}?t={int(now)}", timeout=10)
            if r.ok:
                doc = r.json()
                _signals_cache["doc"] = doc
                _signals_cache["ts"] = now
                return doc
        except Exception as e:
            logger.warning("원격 signals.json 로드 실패: %s", e)

    doc = load_json_file(local_fallback, default={"schema": 1, "signals": [], "watchlist": []})
    _signals_cache["doc"] = doc
    _signals_cache["ts"] = now
    return doc


def _refresh_networth_state(fetch_remote: bool = True) -> dict:
    data_dir = _data_dir()
    data_dir.mkdir(parents=True, exist_ok=True)
    cfg = load_home_config(_config_path())

    # holdings.json 우선, 없으면 portfolio.json 폴백
    holdings = load_json_file(data_dir / "holdings.json")
    if holdings is None:
        holdings = load_json_file(data_dir / "portfolio.json", default={})
    assets = load_json_file(data_dir / "assets.json", default={"cash": [], "savings": [], "jeonse_deposit": 0})

    sig_doc = _get_cached_signals(force=fetch_remote)
    usdkrw = float(sig_doc.get("market", {}).get("usdkrw") or 1400.0)

    # 보유 종목 가격 조회 (1회 배치)
    price_map: dict[str, float] = {}
    for s in sig_doc.get("signals", []):
        if s.get("ticker") and s.get("price"):
            price_map[s["ticker"]] = float(s["price"])

    missing_tickers = [t for t in (holdings or {}).keys() if t not in price_map]
    if missing_tickers and fetch_remote:
        price_map.update(fetch_batch_prices(missing_tickers))

    sh_source = fetch_sweethome_source(cfg) if fetch_remote else None
    sh_tx = None
    if fetch_remote:
        sh_tx = fetch_sweethome_tx(
            lawd=str(cfg.get("lawd_code", "41463")),
            complex_id=int(cfg.get("complex_id", 1040)),
            area=float(cfg.get("area_m2", 84.92)),
            tol=float(cfg.get("area_tol_m2", 0.5)),
            base_url=str(cfg.get("sweethome_base_url", "")) or None,
        )
        if sh_tx is None:
            logger.warning("3년 실거래(tx) 시세 없음 — latest.json 단일 거래로 폴백")

    doc = calculate_networth(
        holdings=holdings or {},
        assets_data=assets or {},
        home_cfg=cfg,
        price_map=price_map,
        usdkrw=usdkrw,
        sweethome_source=sh_source,
        sweethome_tx=sh_tx,
    )

    # L2 파일 및 SQLite 기록 (NAS 내부 전용)
    networth_path = data_dir / "networth.json"
    networth_path.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    db_path = data_dir / "networth_history.db"
    record_daily_networth(db_path, doc)

    history = query_history(db_path, days=90)
    public_doc = build_public_networth(doc, history_rows=history)
    (data_dir / "networth_public.json").write_text(
        json.dumps(public_doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    briefing = format_daily_briefing(doc, lease_reminder_date=str(cfg.get("lease_reminder_date", "2026-12-26")))
    return {"networth": doc, "public": public_doc, "telegram_text": briefing}


@app.get("/health")
def health() -> dict:
    return {"status": "ok", "service": "stock-platform-hub", "data_dir": str(_data_dir())}


@app.get("/signals", dependencies=[Depends(verify_api_key)])
def get_signals(codes: Optional[str] = Query(default=None, description="쉼표 구분 종목 코드 (예: 005930,267260)")) -> dict:
    doc = _get_cached_signals(force=False)
    items = doc.get("signals", [])
    if codes:
        wanted = {c.strip().upper().replace(".KS", "").replace(".KQ", "") for c in codes.split(",") if c.strip()}
        items = [s for s in items if str(s.get("code", "")).upper() in wanted or str(s.get("ticker", "")).upper() in wanted]
    return {
        "schema": doc.get("schema", 1),
        "generated_at": doc.get("generated_at"),
        "market": doc.get("market", {}),
        "count": len(items),
        "signals": items,
    }


@app.get("/networth", dependencies=[Depends(verify_api_key)])
def get_networth() -> dict:
    networth_path = _data_dir() / "networth.json"
    doc = load_json_file(networth_path)
    if doc is None:
        result = _refresh_networth_state(fetch_remote=False)
        return result["networth"]
    return doc


@app.get("/networth/public", dependencies=[Depends(verify_api_key)])
def get_networth_public() -> dict:
    pub_path = _data_dir() / "networth_public.json"
    pub = load_json_file(pub_path)
    if pub is None:
        result = _refresh_networth_state(fetch_remote=False)
        return result["public"]
    return pub


@app.get("/networth/history", dependencies=[Depends(verify_api_key)])
def get_networth_history(days: int = Query(default=90, ge=1, le=365)) -> dict:
    db_path = _data_dir() / "networth_history.db"
    rows = query_history(db_path, days=days)
    return {"days": days, "count": len(rows), "rows": rows}


@app.post("/refresh", dependencies=[Depends(verify_api_key)])
def refresh_all(fetch_remote: bool = Query(default=True)) -> dict:
    result = _refresh_networth_state(fetch_remote=fetch_remote)
    return {
        "ok": True,
        "as_of": result["networth"]["as_of"],
        "readiness_pct": result["networth"]["home"]["readiness_pct"],
        "telegram_text": result["telegram_text"],
        "public": result["public"],
    }
