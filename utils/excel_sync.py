# utils/excel_sync.py — 포트폴리오 엑셀 양방향 동기화 모듈
import io
import json
import os
import shutil
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime

import openpyxl
import yfinance as yf

# ── 상수 ─────────────────────────────────────────────────────────────
PORTFOLIO_FILE = "portfolio.json"
EXCEL_FILE = "포트폴리오_입력양식.xlsx"
USD_TO_KRW = 1380  # 기준 환율 (추후 실시간 교체 가능)

US_SHEET = "🇺🇸 미국주식·ETF"
KR_SHEET = "🇰🇷 국내주식·ETF"

DATA_START_ROW = 5   # 데이터 시작 행 (1-indexed)
DATA_END_ROW = 24    # 데이터 종료 행 (1-indexed)

# 미국주식 시트 열 인덱스 (0-indexed, iter_rows values_only 기준)
US_COL_NO = 0
US_COL_TICKER = 1     # 티커
US_COL_NAME = 2       # 종목명
US_COL_QTY = 3        # 수량
US_COL_BUY_PRICE = 4  # 평단가($)
US_COL_CUR_PRICE = 5  # 현재가($)

# 국내주식 시트 열 인덱스 (0-indexed)
KR_COL_NO = 0
KR_COL_CODE = 1       # 종목코드
KR_COL_NAME = 2       # 종목명
KR_COL_QTY = 3        # 수량
KR_COL_BUY_PRICE = 4  # 평단가(원)
KR_COL_CUR_PRICE = 5  # 현재가(원)


# ── 공개 함수 ─────────────────────────────────────────────────────────

def import_from_excel(file_source=None) -> dict:
    """엑셀 파일을 읽어 portfolio.json 형식의 dict 반환.

    file_source: 파일 경로 문자열, bytes, 또는 file-like 객체.
                 None이면 기본 경로(EXCEL_FILE) 사용.

    Returns: {ticker: {"buy_price": float, "quantity": float}}
    """
    if file_source is None:
        file_source = EXCEL_FILE

    try:
        wb = openpyxl.load_workbook(file_source, data_only=True)
    except FileNotFoundError:
        raise FileNotFoundError(f"엑셀 파일을 찾을 수 없습니다: {file_source}")
    except Exception as e:
        raise RuntimeError(f"엑셀 파일 열기 실패: {e}")

    portfolio: dict = {}

    # ── 미국주식·ETF 시트 ────────────────────────────────────────────
    if US_SHEET in wb.sheetnames:
        ws = wb[US_SHEET]
        for row in ws.iter_rows(
            min_row=DATA_START_ROW, max_row=DATA_END_ROW, values_only=True
        ):
            ticker = row[US_COL_TICKER]
            quantity = row[US_COL_QTY]
            buy_price = row[US_COL_BUY_PRICE]

            if not ticker or not quantity or not buy_price:
                continue

            ticker = str(ticker).strip().upper()
            if not ticker:
                continue

            try:
                portfolio[ticker] = {
                    "buy_price": float(buy_price),
                    "quantity": float(quantity),
                }
            except (ValueError, TypeError):
                continue

    # ── 국내주식·ETF 시트 ────────────────────────────────────────────
    if KR_SHEET in wb.sheetnames:
        ws = wb[KR_SHEET]
        pending_detect: list[str] = []  # 접미사 자동 탐지 필요한 코드

        raw_kr: list[tuple] = []
        for row in ws.iter_rows(
            min_row=DATA_START_ROW, max_row=DATA_END_ROW, values_only=True
        ):
            code = row[KR_COL_CODE]
            quantity = row[KR_COL_QTY]
            buy_price = row[KR_COL_BUY_PRICE]

            if not code or not quantity or not buy_price:
                continue

            code = str(code).strip()
            if not code:
                continue

            try:
                qty = float(quantity)
                bp = float(buy_price)
            except (ValueError, TypeError):
                continue

            raw_kr.append((code, qty, bp))

            # 접미사 없는 순수 코드는 탐지 목록에 추가
            if "." not in code:
                pending_detect.append(code)

        # 접미사 없는 코드들을 병렬로 탐지
        detected: dict = {}
        if pending_detect:
            detected = _detect_kr_tickers_batch(pending_detect)

        for code, qty, bp in raw_kr:
            if "." in code:
                # 이미 접미사 포함 (예: 054090.KQ) — 그대로 사용
                ticker = code.upper()
            else:
                ticker = detected.get(code, f"{code}.KS")

            portfolio[ticker] = {"buy_price": bp, "quantity": qty}

    return portfolio


def save_to_portfolio_json(data: dict) -> str:
    """portfolio.json으로 저장, 기존 파일은 자동 백업.

    Returns: 백업 파일 경로 (기존 파일 없으면 빈 문자열)
    """
    backup_path = ""

    try:
        # 기존 파일 백업
        if os.path.exists(PORTFOLIO_FILE):
            ts = datetime.now().strftime("%Y%m%d_%H%M%S")
            backup_path = f"portfolio_backup_{ts}.json"
            shutil.copy2(PORTFOLIO_FILE, backup_path)

        with open(PORTFOLIO_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=4)

    except Exception as e:
        raise RuntimeError(f"portfolio.json 저장 실패: {e}")

    return backup_path


def export_to_excel(portfolio_data: dict) -> bytes:
    """portfolio.json 데이터를 엑셀로 내보내기. yfinance 현재가 자동 반영.

    portfolio_data: {ticker: {"buy_price": float, "quantity": float}}
    Returns: 엑셀 파일 bytes (st.download_button에 바로 전달 가능)
    """
    # 기존 템플릿 로드 (없으면 빈 워크북 생성)
    if os.path.exists(EXCEL_FILE):
        try:
            wb = openpyxl.load_workbook(EXCEL_FILE)  # 수식 보존을 위해 data_only=False
        except Exception:
            wb = _create_empty_workbook()
    else:
        wb = _create_empty_workbook()

    us_stocks = {t: v for t, v in portfolio_data.items() if not _is_kr_ticker(t)}
    kr_stocks = {t: v for t, v in portfolio_data.items() if _is_kr_ticker(t)}

    # yfinance 현재가 + 종목명 일괄 조회
    all_tickers = list(portfolio_data.keys())
    info_map = _fetch_info_batch(all_tickers)

    # ── 미국주식 시트 쓰기 ────────────────────────────────────────────
    if US_SHEET in wb.sheetnames:
        ws = wb[US_SHEET]
        # 입력 열(1~6) 초기화
        _clear_input_columns(ws, DATA_START_ROW, DATA_END_ROW, num_cols=6)

        for i, (ticker, holding) in enumerate(us_stocks.items(), start=1):
            row = DATA_START_ROW + i - 1
            if row > DATA_END_ROW:
                break
            info = info_map.get(ticker, {})
            ws.cell(row=row, column=1, value=i)
            ws.cell(row=row, column=2, value=ticker)
            ws.cell(row=row, column=3, value=info.get("name", ""))
            ws.cell(row=row, column=4, value=holding["quantity"])
            ws.cell(row=row, column=5, value=holding["buy_price"])
            cur_p = info.get("price", 0)
            ws.cell(row=row, column=6, value=round(cur_p, 4) if cur_p else "")

    # ── 국내주식 시트 쓰기 ────────────────────────────────────────────
    if KR_SHEET in wb.sheetnames:
        ws = wb[KR_SHEET]
        _clear_input_columns(ws, DATA_START_ROW, DATA_END_ROW, num_cols=6)

        for i, (ticker, holding) in enumerate(kr_stocks.items(), start=1):
            row = DATA_START_ROW + i - 1
            if row > DATA_END_ROW:
                break
            # 종목코드: 접미사 제거 (005930.KS → 005930)
            code = ticker.split(".")[0]
            info = info_map.get(ticker, {})
            ws.cell(row=row, column=1, value=i)
            ws.cell(row=row, column=2, value=code)
            ws.cell(row=row, column=3, value=info.get("name", ""))
            ws.cell(row=row, column=4, value=holding["quantity"])
            ws.cell(row=row, column=5, value=holding["buy_price"])
            cur_p = info.get("price", 0)
            ws.cell(row=row, column=6, value=round(cur_p, 0) if cur_p else "")

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf.getvalue()


def refresh_current_prices(portfolio_data: dict) -> dict:
    """yfinance로 전체 종목 현재가 일괄 갱신.

    Returns: {ticker: current_price_float}
    """
    if not portfolio_data:
        return {}

    tickers = list(portfolio_data.keys())
    info_map = _fetch_info_batch(tickers)
    return {t: info_map.get(t, {}).get("price", 0.0) for t in tickers}


# ── 내부 헬퍼 ─────────────────────────────────────────────────────────

def _is_kr_ticker(ticker: str) -> bool:
    """한국 주식 티커 여부 (예: 005930.KS, 054090.KQ)"""
    upper = ticker.upper()
    return upper.endswith(".KS") or upper.endswith(".KQ")


def _fetch_info_batch(tickers: list) -> dict:
    """yfinance로 종목명·현재가 병렬 조회.

    Returns: {ticker: {"name": str, "price": float}}
    """
    results: dict = {}

    def _one(ticker: str):
        try:
            info = yf.Ticker(ticker).info
            price = info.get("regularMarketPrice") or info.get("currentPrice") or 0.0
            name = info.get("shortName") or info.get("longName") or ticker
            return ticker, {"name": name, "price": float(price)}
        except Exception:
            return ticker, {"name": ticker, "price": 0.0}

    with ThreadPoolExecutor(max_workers=8) as executor:
        futures = {executor.submit(_one, t): t for t in tickers}
        for future in as_completed(futures):
            try:
                ticker, data = future.result()
                results[ticker] = data
            except Exception:
                pass

    return results


def _detect_kr_tickers_batch(codes: list) -> dict:
    """접미사 없는 한국 종목코드 목록에서 올바른 yfinance 티커 결정.

    .KS 먼저 시도, 유효하지 않으면 .KQ, 둘 다 실패 시 .KS 기본값.
    Returns: {code: "code.KS" or "code.KQ"}
    """
    detected: dict = {}

    def _check(code: str):
        for suffix in [".KS", ".KQ"]:
            try:
                ticker = f"{code}{suffix}"
                info = yf.Ticker(ticker).info
                price = info.get("regularMarketPrice") or info.get("currentPrice") or 0
                if float(price) > 0:
                    return code, ticker
            except Exception:
                continue
        return code, f"{code}.KS"  # 탐지 실패 시 .KS 기본값

    with ThreadPoolExecutor(max_workers=6) as executor:
        futures = {executor.submit(_check, c): c for c in codes}
        for future in as_completed(futures):
            try:
                code, ticker = future.result()
                detected[code] = ticker
            except Exception:
                pass

    return detected


def _clear_input_columns(ws, start_row: int, end_row: int, num_cols: int):
    """데이터 입력 열(1 ~ num_cols)을 None으로 초기화. 수식 열은 건드리지 않음."""
    for row in range(start_row, end_row + 1):
        for col in range(1, num_cols + 1):
            ws.cell(row=row, column=col).value = None


def _create_empty_workbook() -> openpyxl.Workbook:
    """템플릿 파일이 없을 때 최소 구조의 워크북 생성."""
    wb = openpyxl.Workbook()
    wb.active.title = US_SHEET
    us_ws = wb.active
    headers_us = ["No.", "티커(Ticker)", "종목명", "수량(주)", "평단가($)", "현재가($)",
                  "투자금(원)", "평가금액(원)", "손익(원)", "수익률(%)", "비중(%)", "메모"]
    for i, h in enumerate(headers_us, start=1):
        us_ws.cell(row=4, column=i, value=h)
    # 수식 삽입
    for row in range(DATA_START_ROW, DATA_END_ROW + 1):
        r = row
        us_ws.cell(row=r, column=7,
                   value=f"=IF(D{r}*E{r}=0,\"\",D{r}*E{r}*{USD_TO_KRW})")
        us_ws.cell(row=r, column=8,
                   value=f"=IF(D{r}*F{r}=0,\"\",D{r}*F{r}*{USD_TO_KRW})")
        us_ws.cell(row=r, column=9,
                   value=f"=IF(G{r}=\"\",\"\",H{r}-G{r})")
        us_ws.cell(row=r, column=10,
                   value=f"=IF(G{r}=\"\",\"\",(H{r}-G{r})/G{r})")
        us_ws.cell(row=r, column=11,
                   value=f"=IF(H{r}=\"\",\"\",H{r}/SUM(H{DATA_START_ROW}:H{DATA_END_ROW}))")

    kr_ws = wb.create_sheet(KR_SHEET)
    headers_kr = ["No.", "종목코드", "종목명", "수량(주)", "평단가(원)", "현재가(원)",
                  "투자금(원)", "평가금액(원)", "손익(원)", "수익률(%)", "메모"]
    for i, h in enumerate(headers_kr, start=1):
        kr_ws.cell(row=4, column=i, value=h)
    for row in range(DATA_START_ROW, DATA_END_ROW + 1):
        r = row
        kr_ws.cell(row=r, column=7, value=f"=IF(D{r}*E{r}=0,\"\",D{r}*E{r})")
        kr_ws.cell(row=r, column=8, value=f"=IF(D{r}*F{r}=0,\"\",D{r}*F{r})")
        kr_ws.cell(row=r, column=9, value=f"=IF(G{r}=\"\",\"\",H{r}-G{r})")
        kr_ws.cell(row=r, column=10,
                   value=f"=IF(G{r}=\"\",\"\",(H{r}-G{r})/G{r})")

    return wb
