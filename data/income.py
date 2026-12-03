from config import INCOME_FILE
from utils.file_io import load_json, save_json

def load_income():
    return load_json(INCOME_FILE) or []

def save_income(data):
    save_json(INCOME_FILE, data)
