from config import FAVORITES_FILE
from utils.file_io import load_json, save_json

def load_favorites():
    return load_json(FAVORITES_FILE)

def save_favorites(favs):
    save_json(FAVORITES_FILE, favs)
