from datetime import datetime
from config import CANDIDATE_POOL_FILE, DEFAULT_CANDIDATES
from utils.file_io import load_json, save_json

def load_candidate_pool():
    data = load_json(CANDIDATE_POOL_FILE)
    pool = data.get("pool", []) if data and isinstance(data, dict) else []
    
    # JSON 파일의 풀과 코드상의 기본 후보군을 합침
    combined_pool = list(set(pool + DEFAULT_CANDIDATES))
    return {"last_updated": datetime.now().strftime('%Y-%m-%d'), "pool": combined_pool}

def save_candidate_pool(pool_data):
    save_json(CANDIDATE_POOL_FILE, pool_data)
