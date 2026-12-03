import yfinance as yf
from config import PORTFOLIO_FILE
from utils.file_io import load_json, save_json
from utils.stock import get_cached_exchange_rate

def load_portfolio():
    return load_json(PORTFOLIO_FILE)

def save_portfolio(port):
    save_json(PORTFOLIO_FILE, port)

def get_total_stock_value():
    portfolio = load_portfolio()
    total_val = 0.0
    if not portfolio:
        return 0.0
    
    usd_rate = get_cached_exchange_rate()

    for t, info in portfolio.items():
        try:
            tk = yf.Ticker(t)
            inf = tk.info
            cur_p = inf.get('currentPrice') or inf.get('regularMarketPrice') or 0
            is_kr = t.endswith('.KS') or t.endswith('.KQ')
            rate = 1.0 if is_kr else usd_rate
            total_val += cur_p * info['quantity'] * rate
        except Exception:
            continue
    return total_val
