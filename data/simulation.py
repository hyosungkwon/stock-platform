import numpy as np
from config import SIMULATION_FILE, SIM_HISTORY_FILE
from utils.file_io import load_json, save_json

def load_simulation():
    data = load_json(SIMULATION_FILE)
    if not data:
        return {"cash": 10000000, "holdings": {}}
    return data

def save_simulation(sim):
    save_json(SIMULATION_FILE, sim)

def load_sim_history():
    return load_json(SIM_HISTORY_FILE) or []

def save_sim_history(history):
    save_json(SIM_HISTORY_FILE, history)

# --- 예측 모델 알고리즘들 ---

def simulate_gbm(s0, mu, sigma, t, n, n_sims):
    """기하 브라운 운동 (Stochastic)"""
    dt = t / n
    prices = np.zeros((n + 1, n_sims))
    prices[0] = s0
    for i in range(1, n + 1):
        z = np.random.standard_normal(n_sims)
        prices[i] = prices[i - 1] * np.exp((mu - 0.5 * sigma**2) * dt + sigma * np.sqrt(dt) * z)
    return prices

def simulate_linear_regression(prices_series, t_days):
    """선형 회귀 추세 예측 (Deterministic Trend)"""
    y = prices_series.values
    x = np.arange(len(y))
    coeffs = np.polyfit(x, y, 1) # 1차식 (직선)
    slope, intercept = coeffs
    
    # 미래 예측 (단일 경로)
    future_x = np.arange(len(y), len(y) + t_days + 1)
    future_y = slope * future_x + intercept
    
    # 시각화 호환성을 위해 2D 배열로 변환 (1개의 시뮬레이션 결과처럼 취급)
    return future_y.reshape(-1, 1)

def simulate_monte_carlo_historical(prices_series, t_days, n_sims):
    """과거 수익률 기반 몬테카를로 (Empirical)"""
    returns = prices_series.pct_change().dropna()
    s0 = prices_series.iloc[-1]
    
    paths = np.zeros((t_days + 1, n_sims))
    paths[0] = s0
    
    for i in range(1, t_days + 1):
        # 과거 수익률에서 무작위 샘플링 (중복 허용)
        sampled_returns = np.random.choice(returns, size=n_sims)
        paths[i] = paths[i-1] * (1 + sampled_returns)
    return paths
