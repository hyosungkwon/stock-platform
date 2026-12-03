import json
import os
import streamlit as st
import urllib3
import shutil
import certifi

def load_json(file_path):
    if os.path.exists(file_path):
        try:
            with open(file_path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {}
    return {}

def save_json(file_path, data):
    try:
        parent = os.path.dirname(file_path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        with open(file_path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=4)
    except Exception as e:
        st.error(f"데이터 저장 오류: {e}")

def setup_environment():
    try:
        urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
        original_cert = certifi.where()
        safe_cert_path = os.path.join(os.environ.get('PUBLIC', r'C:\Users\Public'), 'cacert.pem')
        if not os.path.exists(safe_cert_path):
            shutil.copy(original_cert, safe_cert_path)
        os.environ['SSL_CERT_FILE'] = safe_cert_path
        os.environ['REQUESTS_CA_BUNDLE'] = safe_cert_path
    except Exception:
        pass
