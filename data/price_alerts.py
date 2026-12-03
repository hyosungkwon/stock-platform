"""
price_alerts.py — 조건부 가격 알림 규칙 CRUD
"""
import uuid
from datetime import datetime
from utils.file_io import load_json, save_json

PRICE_ALERTS_FILE = "price_alerts.json"

ALERT_TYPE_LABELS = {
    "target_price": "🎯 목표가 도달 (현재가 ≥ 설정값)",
    "stop_loss":    "🛑 손절가 도달 (현재가 ≤ 설정값)",
    "pct_up":       "📈 상승률 달성 (매수가 대비 +% 이상)",
    "pct_down":     "📉 하락률 도달 (매수가 대비 -% 이하)",
}


def load_price_alerts() -> list:
    data = load_json(PRICE_ALERTS_FILE)
    return data if isinstance(data, list) else []


def save_price_alerts(alerts: list):
    save_json(PRICE_ALERTS_FILE, alerts)


def add_alert(ticker: str, name: str, alert_type: str,
              value: float, ref_price: float = 0.0,
              notify_telegram: bool = True) -> dict:
    alerts = load_price_alerts()
    rule = {
        "id":               str(uuid.uuid4())[:8],
        "ticker":           ticker.upper(),
        "name":             name,
        "type":             alert_type,
        "value":            round(value, 4),
        "ref_price":        round(ref_price, 4),
        "enabled":          True,
        "triggered":        False,
        "triggered_at":     None,
        "triggered_price":  None,
        "created_at":       datetime.now().strftime("%Y-%m-%d %H:%M"),
        "notify_telegram":  notify_telegram,
    }
    alerts.append(rule)
    save_price_alerts(alerts)
    return rule


def delete_alert(alert_id: str):
    save_price_alerts([a for a in load_price_alerts() if a["id"] != alert_id])


def toggle_alert(alert_id: str):
    alerts = load_price_alerts()
    for a in alerts:
        if a["id"] == alert_id:
            a["enabled"] = not a["enabled"]
            break
    save_price_alerts(alerts)


def reset_alert(alert_id: str):
    """트리거된 알림을 재활성화."""
    alerts = load_price_alerts()
    for a in alerts:
        if a["id"] == alert_id:
            a["triggered"]       = False
            a["triggered_at"]    = None
            a["triggered_price"] = None
            break
    save_price_alerts(alerts)
