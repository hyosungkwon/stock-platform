"""
hub/calc/storage.py — SQLite(networth_history.db) 일별 순자산·준비도 이력 저장소.
n8n과 파일을 분리하여 NAS /volume1/docker/hub/data/networth_history.db 에 저장합니다.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS networth_daily (
    date TEXT PRIMARY KEY,
    as_of TEXT NOT NULL,
    total_krw INTEGER NOT NULL,
    liquid_krw INTEGER NOT NULL,
    stock_krw INTEGER NOT NULL,
    cash_krw INTEGER NOT NULL,
    savings_krw INTEGER NOT NULL,
    jeonse_deposit_krw INTEGER NOT NULL,
    target_price_krw INTEGER NOT NULL,
    required_krw INTEGER NOT NULL,
    have_krw INTEGER NOT NULL,
    gap_krw INTEGER NOT NULL,
    readiness_pct REAL NOT NULL,
    monthly_interest_krw INTEGER NOT NULL,
    usdkrw REAL NOT NULL
);
"""


def init_db(db_path: str | Path) -> Path:
    p = Path(db_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(p) as conn:
        conn.execute(SCHEMA_SQL)
        conn.commit()
    return p


def record_daily_networth(db_path: str | Path, doc: dict) -> None:
    """일별 1행 UPSERT (같은 날짜 재실행 시 최신 값으로 갱신)."""
    p = init_db(db_path)
    as_of = str(doc.get("as_of", ""))
    date_key = as_of[:10] if len(as_of) >= 10 else "unknown"
    assets = doc.get("assets", {})
    home = doc.get("home", {})

    row = (
        date_key,
        as_of,
        int(doc.get("total_krw", 0)),
        int(doc.get("liquid_krw", 0)),
        int(assets.get("stock", {}).get("value_krw", 0)),
        int(assets.get("cash", {}).get("value_krw", 0)),
        int(assets.get("savings", {}).get("value_krw", 0)),
        int(assets.get("jeonse_deposit", {}).get("value_krw", 0)),
        int(home.get("target_price_krw", 0)),
        int(home.get("required_krw", 0)),
        int(home.get("have_krw", 0)),
        int(home.get("gap_krw", 0)),
        float(home.get("readiness_pct", 0.0)),
        int(home.get("monthly_interest_krw", 0)),
        float(assets.get("stock", {}).get("usdkrw", 1400.0)),
    )

    with sqlite3.connect(p) as conn:
        conn.execute(
            """
            INSERT INTO networth_daily (
                date, as_of, total_krw, liquid_krw, stock_krw, cash_krw, savings_krw,
                jeonse_deposit_krw, target_price_krw, required_krw, have_krw, gap_krw,
                readiness_pct, monthly_interest_krw, usdkrw
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(date) DO UPDATE SET
                as_of=excluded.as_of,
                total_krw=excluded.total_krw,
                liquid_krw=excluded.liquid_krw,
                stock_krw=excluded.stock_krw,
                cash_krw=excluded.cash_krw,
                savings_krw=excluded.savings_krw,
                jeonse_deposit_krw=excluded.jeonse_deposit_krw,
                target_price_krw=excluded.target_price_krw,
                required_krw=excluded.required_krw,
                have_krw=excluded.have_krw,
                gap_krw=excluded.gap_krw,
                readiness_pct=excluded.readiness_pct,
                monthly_interest_krw=excluded.monthly_interest_krw,
                usdkrw=excluded.usdkrw
            """,
            row,
        )
        conn.commit()


def query_history(db_path: str | Path, days: int = 90) -> list[dict]:
    """최근 N일 순자산·준비도 이력을 날짜 오름차순으로 반환합니다."""
    p = Path(db_path)
    if not p.exists():
        return []
    with sqlite3.connect(p) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            """
            SELECT date, as_of, total_krw, liquid_krw, stock_krw, cash_krw, savings_krw,
                   target_price_krw, required_krw, have_krw, gap_krw, readiness_pct,
                   monthly_interest_krw, usdkrw
            FROM networth_daily
            ORDER BY date DESC
            LIMIT ?
            """,
            (max(1, int(days)),),
        ).fetchall()
    return [dict(r) for r in reversed(rows)]
