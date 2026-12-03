"""
OCR 기반 포트폴리오 파서
easyocr(한국어) + KRX 인덱스 매칭 + Ollama 구조화 파싱
"""
import re
import io
import difflib
import numpy as np

_reader = None  # 지연 초기화


def _get_reader():
    global _reader
    if _reader is None:
        import easyocr
        _reader = easyocr.Reader(["ko", "en"], gpu=False, verbose=False)
    return _reader


# ── 이미지 전처리 ─────────────────────────────────────────────────

def preprocess(image_bytes: bytes) -> np.ndarray:
    from PIL import Image, ImageEnhance
    img = Image.open(io.BytesIO(image_bytes)).convert("RGB")
    w, h = img.size
    if w < 800:
        img = img.resize((w * 2, h * 2), Image.LANCZOS)
    img = ImageEnhance.Contrast(img).enhance(1.4)
    return np.array(img)


# ── OCR 실행 ─────────────────────────────────────────────────────

def run_ocr(image_bytes: bytes) -> list[tuple]:
    """
    Returns: [(bbox, text, confidence), ...]
    bbox = [[x1,y1], [x2,y1], [x2,y2], [x1,y2]]
    """
    arr = preprocess(image_bytes)
    return _get_reader().readtext(arr)


def extract_raw_text(ocr_results: list[tuple]) -> str:
    sorted_r = sorted(ocr_results, key=lambda x: (x[0][0][1] + x[0][2][1]) / 2)
    return "\n".join(r[1] for r in sorted_r)


# ── 숫자·KRX 헬퍼 ────────────────────────────────────────────────

def _clean_number(s: str) -> float | None:
    s = re.sub(r"[,원주%\s]", "", s)
    try:
        return float(s)
    except ValueError:
        return None


def match_krx(name: str, krx_stocks: list[dict]) -> dict | None:
    """종목명 → KRX 인덱스 매칭. 정확→접두사→포함→유사 순."""
    nc = name.strip().replace(" ", "").lower()
    if len(nc) < 2:
        return None

    # 정확 일치
    for s in krx_stocks:
        if s["name"].replace(" ", "").lower() == nc:
            return s
    # 접두사
    for s in krx_stocks:
        sn = s["name"].replace(" ", "").lower()
        if sn.startswith(nc) and len(nc) >= 2:
            return s
    # 포함
    for s in krx_stocks:
        if nc in s["name"].replace(" ", "").lower() and len(nc) >= 3:
            return s
    # 유사도
    names = [s["name"].replace(" ", "").lower() for s in krx_stocks]
    close = difflib.get_close_matches(nc, names, n=1, cutoff=0.72)
    if close:
        return krx_stocks[names.index(close[0])]
    return None


# ── Ollama 파싱 ──────────────────────────────────────────────────

def _parse_with_ollama(raw_text: str, model: str) -> list[dict]:
    try:
        import json
        import ollama
        prompt = (
            "다음은 증권 앱 화면에서 OCR로 추출한 텍스트입니다.\n"
            "보유 주식 정보(종목명, 보유수량, 평균매수가)를 추출해주세요.\n\n"
            f"텍스트:\n{raw_text}\n\n"
            "JSON 배열 형식으로만 답하세요 (코드블록·설명 없이):\n"
            '[{"name":"종목명","quantity":수량,"avg_price":평균매수가}, ...]'
        )
        res  = ollama.generate(model=model, prompt=prompt)
        text = res.get("response", "")
        m = re.search(r"\[.*?\]", text, re.DOTALL)
        if m:
            items = json.loads(m.group())
            result = []
            for it in items:
                name  = str(it.get("name", "")).strip()
                qty   = float(it.get("quantity", 0) or 0)
                price = float(it.get("avg_price", 0) or 0)
                if name and qty > 0 and price > 0:
                    result.append({"name": name, "quantity": qty, "avg_price": price})
            return result
    except Exception:
        pass
    return []


# ── 규칙 기반 파싱 ────────────────────────────────────────────────

def _parse_rule_based(ocr_results: list[tuple]) -> list[dict]:
    if not ocr_results:
        return []

    # y좌표 기준 행 그룹핑 (25px 허용)
    items = sorted(
        [(((b[0][1] + b[2][1]) / 2), t.strip(), c) for b, t, c in ocr_results],
        key=lambda x: x[0],
    )
    rows: list[list[str]] = []
    cur: list[str] = []
    prev_y = -999
    for y, t, _ in items:
        if abs(y - prev_y) < 28:
            cur.append(t)
        else:
            if cur:
                rows.append(cur)
            cur = [t]
        prev_y = y
    if cur:
        rows.append(cur)

    kr_pat  = re.compile(r"[가-힣]{2,}")
    num_pat = re.compile(r"\d[\d,]*")

    parsed = []
    for idx, row in enumerate(rows):
        line = " ".join(row)
        kr_hits = kr_pat.findall(line)
        if not kr_hits:
            continue

        # 현재 행 + 인접 2행 숫자 수집
        all_nums: list[float] = []
        for j in range(max(0, idx - 1), min(len(rows), idx + 3)):
            for cell in rows[j]:
                for m in num_pat.findall(cell):
                    v = _clean_number(m)
                    if v and v > 0:
                        all_nums.append(v)

        all_nums = sorted(set(all_nums))
        if len(all_nums) < 2:
            continue

        qty_cands   = [n for n in all_nums if 0 < n <= 100_000]
        price_cands = [n for n in all_nums if n >= 500]
        if not qty_cands or not price_cands:
            continue

        qty   = min(qty_cands)
        price_gt = [p for p in price_cands if p > qty * 5]
        price = max(price_gt) if price_gt else max(price_cands)

        parsed.append({
            "name":      max(kr_hits, key=len),
            "quantity":  float(int(qty)),
            "avg_price": float(price),
        })

    # 중복 종목명 제거 (첫 번째 우선)
    seen: set[str] = set()
    result = []
    for p in parsed:
        if p["name"] not in seen:
            seen.add(p["name"])
            result.append(p)
    return result


# ── 공개 API ─────────────────────────────────────────────────────

def parse_portfolio(
    ocr_results: list[tuple],
    krx_stocks: list[dict],
    ai_model: str | None = None,
) -> list[dict]:
    """
    OCR 결과 → 포트폴리오 항목 + KRX 매칭.

    Returns:
        [{"name", "ticker", "market", "quantity", "avg_price", "match_status"}, ...]
    """
    raw_text = extract_raw_text(ocr_results)

    if ai_model:
        items = _parse_with_ollama(raw_text, ai_model)
    else:
        items = []

    if not items:
        items = _parse_rule_based(ocr_results)

    # KRX 매칭 보강
    enriched = []
    for it in items:
        m = match_krx(it["name"], krx_stocks)
        enriched.append({
            "name":         m["name"] if m else it["name"],
            "ticker":       m["ticker"] if m else "",
            "market":       m["market"] if m else "",
            "quantity":     it["quantity"],
            "avg_price":    it["avg_price"],
            "match_status": "✅ 매칭" if m else "⚠️ 확인 필요",
        })
    return enriched
