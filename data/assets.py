from datetime import datetime
from config import ASSETS_FILE, ASSET_HISTORY_FILE, ASSET_GOAL_FILE
from utils.file_io import load_json, save_json

def load_assets():
    data = load_json(ASSETS_FILE)
    if not data:
        return {"savings": [], "cash": []}
    return data

def save_assets(data):
    save_json(ASSETS_FILE, data)

def load_asset_history():
    return load_json(ASSET_HISTORY_FILE) or []

def save_asset_history(history):
    save_json(ASSET_HISTORY_FILE, history)

def load_asset_goal():
    data = load_json(ASSET_GOAL_FILE)
    if not data:
        return {"total_goal": 0, "target_ratios": {"stock": 40, "savings": 40, "cash": 20}}
    return data

def save_asset_goal(data):
    save_json(ASSET_GOAL_FILE, data)

def record_asset_snapshot(stock_val, savings_list, cash_list, timestamp=None):
    history = load_asset_history()
    if timestamp is None:
        timestamp = datetime.now().strftime('%Y-%m-%d %H:%M')
    
    savings_sum = sum(item.get('amount', 0) for item in savings_list)
    cash_sum = sum(item.get('amount', 0) for item in cash_list)
    total = stock_val + savings_sum + cash_sum
    
    entry = {
        "timestamp": timestamp,
        "total": total,
        "stock": stock_val,
        "savings": savings_sum,
        "cash": cash_sum,
        "savings_detail": savings_list,
        "cash_detail": cash_list
    }
    history.append(entry)
    history = sorted(history, key=lambda x: x['timestamp'])
    save_asset_history(history[-365:])
