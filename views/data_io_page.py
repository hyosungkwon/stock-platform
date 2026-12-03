"""
data_io_page.py — CSV 내보내기 / 불러오기

지원 대상: 포트폴리오 · 가격 알림 · 즐겨찾기
내보낸 CSV와 완전히 동일한 양식으로 다시 불러올 수 있습니다.
"""
import io
import uuid
import streamlit as st
import pandas as pd
from datetime import datetime

from data.portfolio import load_portfolio, save_portfolio
from data.price_alerts import load_price_alerts, save_price_alerts, ALERT_TYPE_LABELS
from data.favorites import load_favorites, save_favorites


# ─── 포트폴리오 변환 ─────────────────────────────────────────────

_PORT_COLS = ["ticker", "buy_price", "quantity"]


def _portfolio_to_csv(portfolio: dict) -> str:
    rows = [
        {"ticker": t, "buy_price": v["buy_price"], "quantity": v["quantity"]}
        for t, v in portfolio.items()
    ]
    return pd.DataFrame(rows, columns=_PORT_COLS).to_csv(index=False)


def _csv_to_portfolio(content: str) -> tuple[dict, list[str]]:
    errors: list[str] = []
    result: dict = {}
    try:
        df = pd.read_csv(io.StringIO(content))
    except Exception as e:
        return {}, [f"파일 파싱 실패: {e}"]

    missing = [c for c in _PORT_COLS if c not in df.columns]
    if missing:
        return {}, [f"필수 열 누락: {', '.join(missing)}"]

    for i, row in df.iterrows():
        ticker = str(row["ticker"]).strip().upper()
        if not ticker:
            errors.append(f"행 {i + 2}: ticker가 비어 있습니다.")
            continue
        try:
            buy_price = float(row["buy_price"])
            quantity  = float(row["quantity"])
            if buy_price <= 0 or quantity <= 0:
                raise ValueError
        except (ValueError, TypeError):
            errors.append(f"행 {i + 2} ({ticker}): buy_price/quantity는 0보다 커야 합니다.")
            continue
        result[ticker] = {"buy_price": round(buy_price, 4), "quantity": round(quantity, 4)}

    return result, errors


# ─── 가격 알림 변환 ──────────────────────────────────────────────

_ALERT_COLS = ["ticker", "name", "type", "value", "ref_price", "notify_telegram"]
_VALID_TYPES = set(ALERT_TYPE_LABELS.keys())


def _alerts_to_csv(alerts: list) -> str:
    rows = [
        {
            "ticker":          a["ticker"],
            "name":            a["name"],
            "type":            a["type"],
            "value":           a["value"],
            "ref_price":       a.get("ref_price", 0.0),
            "notify_telegram": a.get("notify_telegram", False),
        }
        for a in alerts
    ]
    return pd.DataFrame(rows, columns=_ALERT_COLS).to_csv(index=False)


def _csv_to_alerts(content: str) -> tuple[list, list[str]]:
    errors: list[str] = []
    result: list = []
    try:
        df = pd.read_csv(io.StringIO(content))
    except Exception as e:
        return [], [f"파일 파싱 실패: {e}"]

    missing = [c for c in _ALERT_COLS if c not in df.columns]
    if missing:
        return [], [f"필수 열 누락: {', '.join(missing)}"]

    for i, row in df.iterrows():
        ticker = str(row["ticker"]).strip().upper()
        atype  = str(row["type"]).strip()
        if not ticker:
            errors.append(f"행 {i + 2}: ticker가 비어 있습니다.")
            continue
        if atype not in _VALID_TYPES:
            errors.append(
                f"행 {i + 2} ({ticker}): type '{atype}'이 유효하지 않습니다. "
                f"허용값: {', '.join(_VALID_TYPES)}"
            )
            continue
        try:
            value     = float(row["value"])
            ref_price = float(row.get("ref_price") or 0)
            if value <= 0:
                raise ValueError
        except (ValueError, TypeError):
            errors.append(f"행 {i + 2} ({ticker}): value는 0보다 커야 합니다.")
            continue

        notify = str(row.get("notify_telegram", "False")).strip().lower() in ("true", "1", "yes")
        result.append({
            "id":              str(uuid.uuid4())[:8],
            "ticker":          ticker,
            "name":            str(row.get("name", ticker)).strip(),
            "type":            atype,
            "value":           round(value, 4),
            "ref_price":       round(ref_price, 4),
            "enabled":         True,
            "triggered":       False,
            "triggered_at":    None,
            "triggered_price": None,
            "created_at":      datetime.now().strftime("%Y-%m-%d %H:%M"),
            "notify_telegram": notify,
        })

    return result, errors


# ─── 즐겨찾기 변환 ───────────────────────────────────────────────

_FAV_COLS = ["ticker", "name"]


def _favorites_to_csv(favs: dict) -> str:
    rows = [{"ticker": t, "name": n} for t, n in favs.items()]
    return pd.DataFrame(rows, columns=_FAV_COLS).to_csv(index=False)


def _csv_to_favorites(content: str) -> tuple[dict, list[str]]:
    errors: list[str] = []
    result: dict = {}
    try:
        df = pd.read_csv(io.StringIO(content))
    except Exception as e:
        return {}, [f"파일 파싱 실패: {e}"]
    if "ticker" not in df.columns:
        return {}, ["필수 열 누락: ticker"]

    for i, row in df.iterrows():
        t = str(row["ticker"]).strip().upper()
        if not t:
            errors.append(f"행 {i + 2}: ticker가 비어 있습니다.")
            continue
        n = str(row.get("name", t)).strip() or t
        result[t] = n

    return result, errors


# ─── 공통 UI ─────────────────────────────────────────────────────

def _merge_radio(key: str) -> str:
    return st.radio(
        "불러오기 방식",
        ["병합 — 기존 데이터 유지, 중복 시 덮어쓰기", "교체 — 기존 데이터 전체 삭제 후 가져오기"],
        key=key,
        horizontal=True,
    )


def _show_errors(errors: list[str]):
    for e in errors:
        st.error(e)


# ─── 페이지 ──────────────────────────────────────────────────────

def _ocr_import_tab():
    """📸 스크린샷 임포트 탭 — OCR + 수동 수정 + 포트폴리오 반영."""
    from utils.ocr_parser import run_ocr, parse_portfolio, extract_raw_text, match_krx
    from utils.krx_tickers import get_krx_index, search_krx
    from data.portfolio import load_portfolio, save_portfolio
    from config import AI_MODEL

    st.markdown("##### 📸 증권 앱 스크린샷으로 포트폴리오 가져오기")
    st.caption(
        "모아보기 앱(뱅크샐러드·토스·도미노 등) 또는 개별 증권사 앱의 **보유 종목 화면**을 캡처해 업로드하세요. "
        "OCR로 종목·수량·평단가를 자동 인식하고, 오인식된 항목은 직접 수정할 수 있습니다."
    )

    with st.expander("💡 잘 찍는 방법", expanded=False):
        st.markdown(
            "- 화면이 선명하게 보이도록 밝기를 높인 후 캡처하세요.\n"
            "- **종목명 / 보유수량 / 평균단가(평단가/평균매입가)** 가 모두 보이는 화면이어야 합니다.\n"
            "- 여러 종목이 한 화면에 보이도록 스크롤 없이 캡처하거나, 종목별로 여러 장 올려도 됩니다.\n"
            "- JPG / PNG / WEBP 모두 지원됩니다."
        )

    uploaded = st.file_uploader(
        "스크린샷 업로드 (여러 장 가능)",
        type=["jpg", "jpeg", "png", "webp"],
        accept_multiple_files=True,
        key="ocr_upload",
    )

    if not uploaded:
        st.info("📂 스크린샷을 업로드하면 OCR 분석 버튼이 활성화됩니다.")
        return

    # 미리보기
    prev_cols = st.columns(min(len(uploaded), 4))
    for col, f in zip(prev_cols, uploaded):
        col.image(f, caption=f.name, use_container_width=True)

    # OCR 실행
    col_run, col_model = st.columns([2, 2])
    use_ai = col_model.toggle("🤖 AI 파싱 사용 (Ollama)", value=True,
                              help="Ollama가 실행 중일 때 OCR 텍스트 해석을 AI가 도와줍니다.")
    run_btn = col_run.button("🔍 OCR 분석 실행", type="primary",
                              use_container_width=True, key="ocr_run")

    if run_btn:
        krx_stocks = get_krx_index()
        all_items: list[dict] = []

        progress = st.progress(0, text="OCR 처리 중...")
        for i, f in enumerate(uploaded):
            progress.progress((i + 1) / len(uploaded), text=f"분석 중: {f.name}")
            try:
                raw = run_ocr(f.read())
                model = AI_MODEL if use_ai else None
                items = parse_portfolio(raw, krx_stocks, ai_model=model)
                all_items.extend(items)
            except Exception as e:
                st.warning(f"{f.name} 처리 실패: {e}")
        progress.empty()

        # 중복 제거 (ticker 기준, 먼저 나온 것 우선)
        seen: set[str] = set()
        deduped = []
        for it in all_items:
            key = it["ticker"] or it["name"]
            if key not in seen:
                seen.add(key)
                deduped.append(it)

        if deduped:
            st.session_state["ocr_result"] = deduped
            st.success(f"✅ {len(deduped)}개 항목 인식 완료!")
        else:
            st.error("인식된 항목이 없습니다. 이미지 품질을 확인하거나 다른 화면을 캡처해 주세요.")

    # ── 결과 편집 테이블 ──────────────────────────────────────────
    ocr_data: list[dict] = st.session_state.get("ocr_result", [])
    if not ocr_data:
        return

    st.divider()
    st.markdown("#### ✏️ 인식 결과 확인 및 수정")
    st.caption(
        "**티커 열**을 직접 수정해 잘못 매칭된 종목을 고칠 수 있습니다. "
        "아래 **티커 검색 도우미**에서 종목명으로 찾아 티커를 복사하세요. "
        "**포함** 체크를 해제하면 해당 종목을 건너뜁니다."
    )

    import pandas as pd

    df = pd.DataFrame([
        {
            "포함":    True,
            "상태":    it["match_status"],
            "종목명":  it["name"],
            "티커":    it["ticker"],
            "시장":    it["market"],
            "수량":    it["quantity"],
            "평단가":  it["avg_price"],
        }
        for it in ocr_data
    ])

    edited = st.data_editor(
        df,
        use_container_width=True,
        hide_index=True,
        column_config={
            "포함":   st.column_config.CheckboxColumn("포함",  width="small"),
            "상태":   st.column_config.TextColumn("상태",      width="medium",  disabled=True),
            "종목명": st.column_config.TextColumn("종목명",    width="medium",  disabled=True),
            "티커":   st.column_config.TextColumn("티커",      width="medium",
                       help="직접 수정 가능. 예) 005930.KS / AAPL"),
            "시장":   st.column_config.TextColumn("시장",      width="small",   disabled=True),
            "수량":   st.column_config.NumberColumn("수량",    width="small",   min_value=0, step=1),
            "평단가": st.column_config.NumberColumn("평단가(원)", width="medium", min_value=0, step=100),
        },
        num_rows="fixed",
        key="ocr_editor",
    )

    # ── 티커 검색 도우미 ─────────────────────────────────────────
    with st.expander("🔍 티커 검색 도우미 — 종목명으로 티커 찾기"):
        krx_q = st.text_input("종목명 또는 코드 입력", key="ocr_krx_q",
                               placeholder="예) 삼성전자, 카카오, 005930")
        if krx_q:
            krx_stocks = get_krx_index()
            hits = search_krx(krx_q, max_results=8)
            if hits:
                result_df = pd.DataFrame([
                    {"종목명": h["name"], "티커": h["ticker"], "시장": h["market"]}
                    for h in hits
                ])
                st.dataframe(result_df, use_container_width=True, hide_index=True)
                st.caption("위 티커를 복사해 표의 티커 열에 붙여넣으세요.")
            else:
                st.caption("검색 결과 없음")

    # ── 포트폴리오 반영 ───────────────────────────────────────────
    st.divider()

    selected = edited[edited["포함"] == True]
    invalid  = selected[selected["티커"].str.strip() == ""]

    if len(invalid) > 0:
        st.warning(
            f"⚠️ 티커가 비어 있는 항목 {len(invalid)}개가 있습니다. "
            "티커를 입력하거나 '포함' 체크를 해제한 후 진행하세요."
        )

    mode = st.radio(
        "가져오기 방식",
        ["병합 — 기존 데이터 유지, 중복 시 덮어쓰기", "교체 — 기존 포트폴리오 전체 삭제 후 가져오기"],
        horizontal=True, key="ocr_import_mode",
    )

    ready = len(selected) > 0 and len(invalid) == 0
    if st.button(
        f"✅ {len(selected)}개 종목 포트폴리오에 추가",
        type="primary", use_container_width=True,
        key="ocr_confirm", disabled=not ready,
    ):
        portfolio = {} if "교체" in mode else load_portfolio()
        added = 0
        for _, row in selected.iterrows():
            ticker = str(row["티커"]).strip().upper()
            if not ticker:
                continue
            portfolio[ticker] = {
                "buy_price": float(row["평단가"]),
                "quantity":  float(row["수량"]),
            }
            added += 1
        save_portfolio(portfolio)
        st.success(f"🎉 {added}개 종목을 포트폴리오에 반영했습니다!")
        st.session_state.pop("ocr_result", None)
        st.rerun()

    if st.button("🗑️ 인식 결과 초기화", use_container_width=True, key="ocr_reset"):
        st.session_state.pop("ocr_result", None)
        st.rerun()


def data_io_page():
    st.title("📂 데이터 관리")
    st.caption("포트폴리오 · 가격 알림 · 즐겨찾기를 CSV로 백업하거나, 스크린샷으로 한 번에 가져옵니다.")

    tab_ocr, tab_port, tab_alert, tab_fav = st.tabs(
        ["📸 스크린샷 임포트", "💼 포트폴리오 CSV", "🔔 가격 알림 CSV", "⭐ 즐겨찾기 CSV"]
    )

    # ── OCR 임포트 ────────────────────────────────────────────────
    with tab_ocr:
        _ocr_import_tab()

    # ── 포트폴리오 ────────────────────────────────────────────────
    with tab_port:
        st.markdown("##### 📤 내보내기")
        portfolio = load_portfolio()

        if portfolio:
            csv_str = _portfolio_to_csv(portfolio)
            fname   = f"portfolio_{datetime.now().strftime('%Y%m%d')}.csv"
            st.download_button(
                f"⬇️ {fname} 다운로드",
                data=csv_str.encode("utf-8-sig"),
                file_name=fname,
                mime="text/csv",
                use_container_width=True,
            )
            with st.expander(f"미리보기 ({len(portfolio)}개 종목)", expanded=False):
                st.dataframe(
                    pd.read_csv(io.StringIO(csv_str)),
                    use_container_width=True, hide_index=True,
                )
        else:
            st.info("포트폴리오가 비어 있습니다.")

        st.divider()
        st.markdown("##### 📥 불러오기")
        st.caption("필수 열: `ticker`, `buy_price`, `quantity` — 헤더 행 포함 필수")

        uploaded = st.file_uploader("CSV 파일 선택", type=["csv"], key="port_upload")
        if uploaded:
            content  = uploaded.read().decode("utf-8-sig")
            preview, errors = _csv_to_portfolio(content)
            _show_errors(errors)

            if preview:
                st.markdown(f"**미리보기** — {len(preview)}개 종목 파싱됨")
                st.dataframe(
                    pd.DataFrame(
                        [{"ticker": t, "buy_price": v["buy_price"], "quantity": v["quantity"]}
                         for t, v in preview.items()]
                    ),
                    use_container_width=True, hide_index=True,
                )
                mode = _merge_radio("port_mode")
                if st.button("✅ 포트폴리오 가져오기 실행", type="primary", use_container_width=True, key="port_import"):
                    if "교체" in mode:
                        save_portfolio(preview)
                    else:
                        merged = load_portfolio()
                        merged.update(preview)
                        save_portfolio(merged)
                    st.success(f"{len(preview)}개 종목을 포트폴리오에 반영했습니다.")
                    st.rerun()

    # ── 가격 알림 ─────────────────────────────────────────────────
    with tab_alert:
        st.markdown("##### 📤 내보내기")
        alerts      = load_price_alerts()
        exportable  = [a for a in alerts if not a.get("triggered")]

        if exportable:
            csv_str = _alerts_to_csv(exportable)
            fname   = f"price_alerts_{datetime.now().strftime('%Y%m%d')}.csv"
            st.download_button(
                f"⬇️ {fname} 다운로드",
                data=csv_str.encode("utf-8-sig"),
                file_name=fname,
                mime="text/csv",
                use_container_width=True,
            )
            st.caption("※ 이미 발동된 알림은 내보내기에서 제외됩니다.")
            with st.expander(f"미리보기 ({len(exportable)}개 알림)", expanded=False):
                st.dataframe(pd.read_csv(io.StringIO(csv_str)), use_container_width=True, hide_index=True)
        else:
            st.info("내보낼 활성 알림이 없습니다.")

        st.divider()
        st.markdown("##### 📥 불러오기")
        type_desc = " / ".join(f"`{k}`" for k in _VALID_TYPES)
        st.caption(f"필수 열: `ticker, name, type, value, ref_price, notify_telegram`  |  type 허용값: {type_desc}")

        uploaded_a = st.file_uploader("CSV 파일 선택", type=["csv"], key="alert_upload")
        if uploaded_a:
            content  = uploaded_a.read().decode("utf-8-sig")
            preview, errors = _csv_to_alerts(content)
            _show_errors(errors)

            if preview:
                st.markdown(f"**미리보기** — {len(preview)}개 알림 파싱됨")
                disp_cols = ["ticker", "name", "type", "value", "ref_price", "notify_telegram"]
                st.dataframe(
                    pd.DataFrame([{k: a[k] for k in disp_cols} for a in preview]),
                    use_container_width=True, hide_index=True,
                )
                mode = _merge_radio("alert_mode")
                if st.button("✅ 알림 가져오기 실행", type="primary", use_container_width=True, key="alert_import"):
                    if "교체" in mode:
                        save_price_alerts(preview)
                    else:
                        existing = load_price_alerts()
                        existing.extend(preview)
                        save_price_alerts(existing)
                    st.success(f"{len(preview)}개 알림 규칙을 가져왔습니다.")
                    st.rerun()

    # ── 즐겨찾기 ─────────────────────────────────────────────────
    with tab_fav:
        st.markdown("##### 📤 내보내기")
        favs = load_favorites()

        if favs:
            csv_str = _favorites_to_csv(favs)
            fname   = f"favorites_{datetime.now().strftime('%Y%m%d')}.csv"
            st.download_button(
                f"⬇️ {fname} 다운로드",
                data=csv_str.encode("utf-8-sig"),
                file_name=fname,
                mime="text/csv",
                use_container_width=True,
            )
            with st.expander(f"미리보기 ({len(favs)}개 종목)", expanded=False):
                st.dataframe(pd.read_csv(io.StringIO(csv_str)), use_container_width=True, hide_index=True)
        else:
            st.info("즐겨찾기가 비어 있습니다.")

        st.divider()
        st.markdown("##### 📥 불러오기")
        st.caption("필수 열: `ticker` — `name` 열은 생략 가능 (없으면 ticker로 대체)")

        uploaded_f = st.file_uploader("CSV 파일 선택", type=["csv"], key="fav_upload")
        if uploaded_f:
            content  = uploaded_f.read().decode("utf-8-sig")
            preview, errors = _csv_to_favorites(content)
            _show_errors(errors)

            if preview:
                st.markdown(f"**미리보기** — {len(preview)}개 종목 파싱됨")
                st.dataframe(
                    pd.DataFrame([{"ticker": t, "name": n} for t, n in preview.items()]),
                    use_container_width=True, hide_index=True,
                )
                mode = _merge_radio("fav_mode")
                if st.button("✅ 즐겨찾기 가져오기 실행", type="primary", use_container_width=True, key="fav_import"):
                    current = load_favorites() if "병합" in mode else {}
                    current.update(preview)
                    save_favorites(current)
                    st.success(f"{len(preview)}개 종목을 즐겨찾기에 반영했습니다.")
                    st.rerun()
