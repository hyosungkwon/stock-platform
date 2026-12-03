"""Phase 3 단위 테스트: DATA_DIR, 배치 평가, 순자산·내집마련 계산, SQLite, FastAPI 허브."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from hub.calc.networth import (  # noqa: E402
    build_public_networth,
    calculate_networth,
    fetch_sweethome_tx,
    format_daily_briefing,
    load_home_config,
    parse_tx_rows,
    summarize_tx,
)
from hub.calc.storage import query_history, record_daily_networth  # noqa: E402
from hub.main import app  # noqa: E402
from scripts.validate_snapshot import FORBIDDEN_L2_KEYS, validate_directory  # noqa: E402


def test_hub_imports_without_streamlit():
    """NAS Docker 환경(streamlit 미설치)에서도 hub.main이 정상 import되어야 합니다."""
    code = "import sys; sys.modules['streamlit'] = None; import hub.main; print('HUB_OK')"
    res = subprocess.run([sys.executable, "-c", code], cwd=str(ROOT), capture_output=True, text=True)
    assert res.returncode == 0, res.stderr
    assert "HUB_OK" in res.stdout


def test_config_data_dir_env_override(tmp_path: Path):
    """config.py가 DATA_DIR 환경변수 기준으로 파일 경로를 조합하는지 확인."""
    env = dict(os.environ)
    env["DATA_DIR"] = str(tmp_path)
    code = "import config; print(config.PORTFOLIO_FILE); print(config.ASSETS_FILE)"
    res = subprocess.run([sys.executable, "-c", code], cwd=str(ROOT), env=env, capture_output=True, text=True)
    assert res.returncode == 0, res.stderr
    lines = [ln.strip() for ln in res.stdout.strip().splitlines()]
    assert lines[0] == str(tmp_path / "portfolio.json")
    assert lines[1] == str(tmp_path / "assets.json")


def test_networth_formula_matches_briefing_numbers():
    """§5.2 브리핑 수치(최대 대출 3.88억 / 자기자본 5.82억 / 필요자본 6.16억) 정확히 일치 검증."""
    home_cfg = load_home_config(ROOT / "hub" / "config" / "home.json")
    holdings = {
        "005930.KS": {"quantity": 100, "avg_price": 190000},
        "NVDA": {"quantity": 10, "avg_price": 100.0},
    }
    assets = {
        "cash": [{"name": "입출금", "amount": 50_000_000}],
        "savings": [{"name": "정기예금", "amount": 150_000_000}],
        "jeonse_deposit": {"value_krw": 100_000_000, "note": "월세 보증금(회수 가능)"},
    }
    price_map = {"005930.KS": 195000.0, "NVDA": 120.0}
    doc = calculate_networth(
        holdings=holdings,
        assets_data=assets,
        home_cfg=home_cfg,
        price_map=price_map,
        usdkrw=1400.0,
        as_of="2026-12-26T07:30:00+09:00",
    )

    home = doc["home"]
    assert home["target_price_krw"] == 970_000_000
    assert home["max_loan_krw"] == 388_000_000
    assert home["down_payment_krw"] == 582_000_000
    assert home["acquisition_cost_krw"] == 34_000_000
    assert home["required_krw"] == 616_000_000
    assert home["have_krw"] == 200_000_000
    assert home["gap_krw"] == 416_000_000
    assert home["readiness_pct"] == round(200_000_000 / 616_000_000 * 100, 1)
    # 월 이자: 3.88억 * 5.1% / 12 = 1,649,000원
    assert home["monthly_interest_krw"] == 1_649_000
    # 보증금은 liquid_krw에서 제외되고 total_krw에만 포함
    assert doc["total_krw"] - doc["liquid_krw"] == 100_000_000

    # 12-26 월세 연장 판단 문구 병합 확인
    msg = format_daily_briefing(doc, lease_reminder_date="2026-12-26")
    assert "총자산" in msg
    assert "준비도" in msg
    assert "부족" in msg
    assert "월 이자" in msg
    assert "월세 연장" in msg


def test_public_networth_has_zero_l2_keys_and_sqlite_history(tmp_path: Path):
    """networth_public.json에 L2 금액 키가 단 하나도 없고 SQLite 일별 이력이 정상 저장되는지 검증."""
    home_cfg = load_home_config(ROOT / "hub" / "config" / "home.json")
    db_path = tmp_path / "networth_history.db"

    for day, cash in [("2026-12-01", 100_000_000), ("2026-12-02", 120_000_000), ("2026-12-02", 125_000_000)]:
        doc = calculate_networth(
            holdings={},
            assets_data={"cash": cash, "savings": 0},
            home_cfg=home_cfg,
            price_map={},
            usdkrw=1400.0,
            as_of=f"{day}T07:30:00+09:00",
        )
        record_daily_networth(db_path, doc)

    hist = query_history(db_path, days=90)
    assert len(hist) == 2  # 같은 날짜는 UPSERT
    assert hist[-1]["have_krw"] == 125_000_000

    pub = build_public_networth(doc, history_rows=hist)
    assert pub["show_amounts"] is False
    assert isinstance(pub["readiness_pct"], float)
    assert len(pub["history_pct"]) == 2

    # 모든 키 재귀 검사 — L2 금지 키 0개
    def _walk(obj):
        if isinstance(obj, dict):
            for k, v in obj.items():
                assert k not in FORBIDDEN_L2_KEYS, f"L2 key leaked: {k}"
                _walk(v)
        elif isinstance(obj, list):
            for it in obj:
                _walk(it)

    _walk(pub)


def test_fastapi_hub_endpoints_auth_and_refresh(tmp_path: Path, monkeypatch):
    """FastAPI 허브 /health, /signals, /networth, /refresh 및 x-api-key 인증 검증."""
    monkeypatch.setenv("HUB_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("HUB_TOKEN", "test-secret-token")

    (tmp_path / "holdings.json").write_text(
        json.dumps({"005930.KS": {"quantity": 10, "avg_price": 190000}}),
        encoding="utf-8",
    )
    (tmp_path / "assets.json").write_text(
        json.dumps({"cash": 50_000_000, "savings": 100_000_000, "jeonse_deposit": 100_000_000}),
        encoding="utf-8",
    )

    client = TestClient(app)

    # /health는 인증 없이 200
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"

    # 인증 누락 시 401
    assert client.get("/networth").status_code == 401
    assert client.get("/networth", headers={"x-api-key": "wrong"}).status_code == 401

    # /refresh (오프라인 모드)
    headers = {"x-api-key": "test-secret-token"}
    r_ref = client.post("/refresh?fetch_remote=false", headers=headers)
    assert r_ref.status_code == 200
    body = r_ref.json()
    assert body["ok"] is True
    assert "총자산" in body["telegram_text"]
    assert body["public"]["show_amounts"] is False

    # /networth & /networth/history 조회
    r_nw = client.get("/networth", headers=headers)
    assert r_nw.status_code == 200
    assert r_nw.json()["home"]["required_krw"] == 616_000_000

    r_hist = client.get("/networth/history?days=30", headers=headers)
    assert r_hist.status_code == 200
    assert r_hist.json()["count"] == 1


def test_n8n_hub_daily_workflow_json():
    wf = json.loads((ROOT / "docs" / "n8n" / "n8n-hub-daily-networth.json").read_text(encoding="utf-8"))
    names = {n["name"] for n in wf["nodes"]}
    assert "Schedule (07:30 KST Daily)" in names
    assert "HTTP: POST NAS Hub /refresh" in names
    assert "Telegram (@Stock_Kwonbot)" in names


# ── 작업 3: SweetHome tx_41463.json(3년 실거래) 연동 ──────────────────────

TX_ROWS = [
    # [id, unit_type_id, 계약일, 가격(만원), 층, 전용면적, 거래유형, 해제여부]
    [1, 2401, "2026-11-20", 97000, 23, 84.92, 2, 0],   # 정상 (최신)
    [2, 2401, "2026-10-06", 102800, 23, 84.92, 2, 0],  # 정상
    [3, 2401, "2026-09-08", 102700, 8, 84.92, 2, 0],   # 정상
    [4, 2401, "2026-08-22", 95000, 25, 84.92, 2, 0],   # 정상 (3개월 경계)
    [5, 2401, "2026-07-01", 99000, 12, 84.92, 2, 1],   # 해제 → 제외
    [6, 2401, "2026-06-13", 88000, 7, 84.92, 1, 0],    # 직거래 → 제외
    [7, 2401, "2026-05-24", 84000, 17, 84.92, 2, 0],   # 정상 (전분기)
    [8, 2401, "2026-06-20", 85000, 6, 84.92, 2, 0],    # 정상 (전분기)
    [9, 2401, "2026-07-15", 95000, 9, 84.92, 2, 0],    # 정상 (전분기)
    [10, 2401, "2026-01-15", 90000, 3, 110.50, 2, 0],  # 면적(110.5㎡) 밖 → 제외
    [11, 2401, "2025-11-30", 76000, 11, 84.92, 2, 0],  # 2025
    [12, 2401, "2025-06-14", 75000, 4, 84.92, 2, 0],   # 2025
    [13, 2401, "2024-09-01", 72000, 15, 84.92, 2, 0],  # 2024 (52주 밖)
    [14, 2401, "2024-02-11", 70000, 2, 84.92, 2, 0],   # 2024 (52주 밖)
]


def test_tx_parser_excludes_canceled_and_direct_deals():
    """① 해제·직거래·면적 밖 행은 제외되고 최신순으로 정렬되어야 합니다."""
    deals = parse_tx_rows(TX_ROWS)
    ids = [d["id"] for d in deals]
    assert 5 not in ids  # 해제
    assert 6 not in ids  # 직거래
    assert 10 not in ids  # 전용면적 불일치
    assert len(deals) == 11
    assert deals[0]["date"] == "2026-11-20"
    assert deals[0]["krw"] == 970_000_000
    assert deals[-1]["date"] == "2024-02-11"


def test_tx_summary_medians_and_yearly_trend():
    """② 3개월 중위·전분기 대비·연도별 중위·최근 3건·52주 최저 계산."""
    summary = summarize_tx(parse_tx_rows(TX_ROWS))
    assert summary is not None
    assert summary["anchor_date"] == "2026-11-20"
    # 최근 3개월: 97,000 / 102,800 / 102,700 / 95,000만 원 → 중위 (97,000+102,700)/2 = 99,850만 원
    assert summary["median_3m_krw"] == 998_500_000
    # 전분기(91~180일): 84,000 / 85,000 / 95,000 → 85,000만 원
    assert summary["median_prev3m_krw"] == 850_000_000
    assert summary["chg_pct"] == round((998_500_000 / 850_000_000 - 1) * 100, 2)
    # 연도별 중위: 2026 7건 → 95,000만 / 2025 2건 → 75,500만 / 2024 2건 → 71,000만
    assert summary["median_by_year"] == {
        "2024": 710_000_000,
        "2025": 755_000_000,
        "2026": 950_000_000,
    }
    assert summary["recent3"][0] == {"date": "2026-11-20", "krw": 970_000_000, "floor": 23}
    assert len(summary["recent3"]) == 3
    # 52주 최저: 2025-11-30(7,600만) 이후 최저 → 7,500만 원(2025-06-14은 52주 밖)
    assert summary["min_52w_krw"] == 760_000_000
    assert summary["max_52w_krw"] == 1_028_000_000


class _FailingSession:
    def get(self, *args, **kwargs):  # noqa: D401 - requests.get 대체
        raise RuntimeError("network down")


class _OkSession:
    def __init__(self, payload):
        self.payload = payload
        self.calls = 0

    def get(self, *args, **kwargs):
        self.calls += 1

        class _Resp:
            ok = True
            status_code = 200

            def __init__(self, payload):
                self._payload = payload

            def json(self):
                return self._payload

        return _Resp(self.payload)


def test_tx_fetch_cache_fallback(tmp_path: Path):
    """③ 다운로드 실패 시 캐시 폴백, 캐시도 없으면 None(→ latest.json 폴백)."""
    cache_dir = tmp_path / "cache"
    assert fetch_sweethome_tx(cache_dir=cache_dir, session=_FailingSession()) is None

    cache_dir.mkdir(parents=True)
    (cache_dir / "tx_41463.json").write_text(
        json.dumps({"1040": TX_ROWS}, ensure_ascii=False), encoding="utf-8"
    )
    old = datetime.now(timezone.utc) - timedelta(days=3)
    os.utime(cache_dir / "tx_41463.json", (old.timestamp(), old.timestamp()))

    stale = fetch_sweethome_tx(cache_dir=cache_dir, session=_FailingSession())
    assert stale is not None
    assert stale["origin"] == "stale_cache"
    assert stale["median_3m_krw"] == 998_500_000

    # 1일 이내 캐시는 네트워크 없이 그대로 사용
    fresh_session = _OkSession({"1040": TX_ROWS})
    os.utime(cache_dir / "tx_41463.json", None)
    fresh = fetch_sweethome_tx(cache_dir=cache_dir, session=fresh_session)
    assert fresh["origin"] == "fresh_cache"
    assert fresh_session.calls == 0

    # 네트워크 성공 시 캐시 갱신 + origin=network
    net_session = _OkSession({"1040": TX_ROWS})
    net = fetch_sweethome_tx(cache_dir=tmp_path / "cache2", session=net_session, force=True)
    assert net["origin"] == "network"
    assert net_session.calls == 1
    assert (tmp_path / "cache2" / "tx_41463.json").exists()


def test_networth_includes_tx_market_block(tmp_path: Path):
    """tx 요약이 home.market·target_vs_median_pct로 연결되고 브리핑에 시세 줄이 붙는지 확인."""
    home_cfg = load_home_config(ROOT / "hub" / "config" / "home.json")
    tx = fetch_sweethome_tx(cache_dir=tmp_path / "cache", session=_OkSession({"1040": TX_ROWS}))
    doc = calculate_networth(
        holdings={},
        assets_data={"cash": [{"amount": 50_000_000}], "savings": 0},
        home_cfg=home_cfg,
        price_map={},
        usdkrw=1400.0,
        sweethome_source={"latest_tx": None, "latest_tx_krw": 970_000_000, "bargain": False},
        sweethome_tx=tx,
        as_of="2026-12-04T07:30:00+09:00",
    )
    home = doc["home"]
    assert home["market"]["median_3m_krw"] == 998_500_000
    assert home["market"]["median_by_year"]["2026"] == 950_000_000
    assert home["target_vs_median_pct"] == round((970_000_000 / 998_500_000 - 1) * 100, 1)
    assert home["source"]["latest_tx"] == "2026-11-20"
    assert home["source"]["latest_tx_krw"] == 970_000_000
    # §5.2 공식 수치는 tx 연동 후에도 그대로
    assert home["required_krw"] == 616_000_000
    assert home["max_loan_krw"] == 388_000_000
    assert "시세: 3개월 중위" in format_daily_briefing(doc)

    # tx가 없으면 market은 None이고 브리핑에 시세 줄이 없다
    doc_none = calculate_networth(
        holdings={}, assets_data={}, home_cfg=home_cfg, price_map={}, usdkrw=1400.0
    )
    assert doc_none["home"]["market"] is None
    assert "시세:" not in format_daily_briefing(doc_none)
