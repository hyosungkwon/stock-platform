import json
import logging
import os
import requests
from datetime import datetime, timedelta
from config import TELEGRAM_TOKEN, TELEGRAM_CHAT_ID

logger = logging.getLogger(__name__)

ALERT_FILE = "alerts.json"
DEDUP_WINDOW_HOURS = 1  # 동일 종목/상태 중복 방지 시간 (시간 단위)


def send_telegram_alert(message):
    """텔레그램으로 알림 메시지 전송"""
    if not TELEGRAM_TOKEN or not TELEGRAM_CHAT_ID:
        return False

    url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage"
    payload = {
        "chat_id": TELEGRAM_CHAT_ID,
        "text": message,
        "parse_mode": "Markdown"
    }
    try:
        response = requests.post(url, json=payload, timeout=10)
        return response.status_code == 200
    except Exception as e:
        print(f"텔레그램 전송 에러: {e}")
        return False


def _load_alerts() -> list:
    if not os.path.exists(ALERT_FILE):
        return []
    with open(ALERT_FILE, 'r', encoding='utf-8') as f:
        try:
            return json.load(f)
        except Exception:
            return []


def save_alert(ticker, message, score, status):
    """매매 신호 알림 저장. 최근 1시간 내 동일 종목/상태는 중복 저장하지 않음."""
    alerts = _load_alerts()

    cutoff = datetime.now() - timedelta(hours=DEDUP_WINDOW_HOURS)
    for existing in alerts:
        if existing.get("ticker") != ticker or existing.get("status") != status:
            continue
        try:
            ts = datetime.strptime(existing["timestamp"], "%Y-%m-%d %H:%M:%S")
            if ts >= cutoff:
                return  # 중복 — 저장 건너뜀
        except (KeyError, ValueError):
            continue

    alerts.append({
        "ticker":    ticker,
        "message":   message,
        "score":     score,
        "status":    status,
        "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    })

    with open(ALERT_FILE, 'w', encoding='utf-8') as f:
        json.dump(alerts, f, indent=4, ensure_ascii=False)


def get_recent_alerts() -> list:
    """최근 알림 조회"""
    return _load_alerts()


# ─── 조건부 가격 알림 체크 ────────────────────────────────────────

def _get_current_price(ticker: str) -> float:
    """fast_info → info 순으로 현재가 조회."""
    import yfinance as yf
    try:
        fi = yf.Ticker(ticker).fast_info
        price = getattr(fi, "last_price", None)
        if price and float(price) > 0:
            return float(price)
    except Exception:
        pass
    try:
        info = yf.Ticker(ticker).info
        return float(info.get("currentPrice") or info.get("regularMarketPrice") or 0)
    except Exception:
        return 0.0


def check_price_alerts() -> list:
    """
    활성화된 가격 알림 규칙을 전부 체크.
    조건 충족 시 텔레그램 전송 + triggered 상태 저장.

    Returns: 이번 호출에서 새로 트리거된 알림 목록
    """
    from data.price_alerts import load_price_alerts, save_price_alerts

    alerts  = load_price_alerts()
    active  = [a for a in alerts if a.get("enabled") and not a.get("triggered")]
    if not active:
        return []

    # 중복 조회 방지 — 티커별로 한 번만 조회
    tickers = list({a["ticker"] for a in active})
    prices: dict[str, float] = {}
    for t in tickers:
        prices[t] = _get_current_price(t)

    TYPE_LABELS = {
        "target_price": "🎯 목표가 도달",
        "stop_loss":    "🛑 손절가 도달",
        "pct_up":       "📈 상승률 달성",
        "pct_down":     "📉 하락률 도달",
    }

    newly_triggered: list[dict] = []

    for alert in alerts:
        if not alert.get("enabled") or alert.get("triggered"):
            continue

        t       = alert["ticker"]
        current = prices.get(t, 0.0)
        if current <= 0:
            continue

        atype = alert["type"]
        val   = float(alert["value"])
        ref   = float(alert.get("ref_price") or 0)

        fired = False
        if   atype == "target_price" and current >= val:
            fired = True
        elif atype == "stop_loss"    and current <= val:
            fired = True
        elif atype == "pct_up"   and ref > 0 and current >= ref * (1 + val / 100):
            fired = True
        elif atype == "pct_down" and ref > 0 and current <= ref * (1 - val / 100):
            fired = True

        if fired:
            alert["triggered"]       = True
            alert["triggered_at"]    = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            alert["triggered_price"] = round(current, 4)
            newly_triggered.append({**alert})

            if alert.get("notify_telegram"):
                label = TYPE_LABELS.get(atype, atype)
                pct_str = ""
                if atype in ("pct_up", "pct_down"):
                    actual_pct = (current / ref - 1) * 100 if ref > 0 else 0
                    pct_str = f"\n실제 변동: {actual_pct:+.2f}%"
                msg = (
                    f"*{label}*\n"
                    f"종목: {alert['name']} `({t})`\n"
                    f"현재가: {current:,.4f}\n"
                    f"조건값: {val}{pct_str}"
                )
                try:
                    send_telegram_alert(msg)
                except Exception as e:
                    logger.warning(f"텔레그램 전송 실패: {e}")

    if newly_triggered:
        save_price_alerts(alerts)

    return newly_triggered
