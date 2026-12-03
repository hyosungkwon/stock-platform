# check_tickers.py
# 이 파일을 프로젝트 루트(ai_trader_daemon.py 와 같은 폴더)에 넣고 실행하세요.

import sys
import os

# ── 1. 필요한 패키지 자동 설치 ──────────────────────────────────
def install_if_missing(pkg):
    import importlib
    try:
        importlib.import_module(pkg)
    except ImportError:
        print(f"  [{pkg}] 설치 중...")
        os.system(f"{sys.executable} -m pip install {pkg} -q")

for pkg in ["yfinance", "pandas", "numpy"]:
    install_if_missing(pkg)

import yfinance as yf
import pandas as pd
import numpy as np
import math
from typing import Optional

# ── 2. utils/indicators.py 가 있으면 그걸 사용, 없으면 내장 로직 사용 ──
try:
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from utils.indicators import get_trading_signals
    print("  [OK] utils/indicators.py 로드 성공\n")
    USE_BUILTIN = False
except ImportError:
    print("  [경고] utils/indicators.py 를 찾지 못해 내장 분석 로직을 사용합니다.\n")
    USE_BUILTIN = True

# ── 3. 내장 분석 로직 (utils 없을 때 대비) ───────────────────────
if USE_BUILTIN:
    def _sf(val, d=0.0):
        try:
            r = float(val)
            return r if math.isfinite(r) else d
        except: return d

    def _sl(s, d=0.0):
        if s is None or (hasattr(s,'empty') and s.empty): return d
        return _sf(s.iloc[-1], d)

    def _sa(s, i, d=0.0):
        try: return _sf(s.iloc[i], d)
        except: return d

    def calc_rsi(p, n=14):
        dlt=p.diff(); g=dlt.where(dlt>0,0).rolling(n).mean()
        ls=(-dlt.where(dlt<0,0)).rolling(n).mean()
        return (100-100/(1+(g/ls.replace(0,np.nan)))).fillna(50.)

    def calc_macd(p, slow=26, fast=12, sm=9):
        m=p.ewm(span=fast,adjust=False).mean()-p.ewm(span=slow,adjust=False).mean()
        s=m.ewm(span=sm,adjust=False).mean(); return m,s,m-s

    def calc_bb(p, w=20, ns=2):
        s=p.rolling(w).mean(); std=p.rolling(w).std()
        return s+std*ns, s, s-std*ns

    def calc_obv(p, v):
        return (np.sign(p.diff())*v).fillna(0).cumsum()

    def calc_stoch(p, n=14):
        lo=p.rolling(n).min(); hi=p.rolling(n).max()
        k=(100*(p-lo)/(hi-lo).replace(0,np.nan)).fillna(50.)
        return _sf(k.iloc[-1],50.), _sf(k.rolling(3).mean().iloc[-1],50.)

    def bull_align(p):
        m5,m20,m60=_sf(p.rolling(5).mean().iloc[-1]),_sf(p.rolling(20).mean().iloc[-1]),_sf(p.rolling(60).mean().iloc[-1])
        return m5>m20>m60 if all([m5,m20,m60]) else False

    def market_filter(spy):
        if spy is None or len(spy)<60:
            return {"trend":"unknown","score_adj":0,"description":"시장 데이터 없음","spy_rsi":None}
        rsi=_sf(calc_rsi(spy).iloc[-1],50.); lb=min(5,len(spy)-1)
        prev=_sf(spy.iloc[-lb-1],_sf(spy.iloc[-1])); curr=_sf(spy.iloc[-1])
        chg=((curr-prev)/prev*100) if prev else 0.
        if rsi<40 and chg<-2:   t,a,d="bearish",-3,f"하락장 (SPY RSI {rsi:.0f}, 주간 {chg:.1f}%)"
        elif rsi<45 or chg<-1:  t,a,d="bearish",-2,f"약세 (SPY RSI {rsi:.0f}, 주간 {chg:.1f}%)"
        elif rsi>60 and chg>0:  t,a,d="bullish", 0,f"강세 (SPY RSI {rsi:.0f}, 주간 {chg:.1f}%)"
        else:                   t,a,d="neutral",-1,f"중립 (SPY RSI {rsi:.0f}, 주간 {chg:.1f}%)"
        return {"trend":t,"score_adj":a,"description":d,"spy_rsi":round(rsi,1)}

    def analyze_tf(prices, volumes, label):
        if len(prices)<60:
            return {"label":label,"score":0,"signals":[],"snapshot":{},"valid":False}
        rsi=_sl(calc_rsi(prices),50.); macd,ms,mh=calc_macd(prices)
        u,sma,l=calc_bb(prices); stk,_=calc_stoch(prices)
        cp=_sl(prices); pp=_sa(prices,-2,cp)
        cm=_sl(macd); pm=_sa(macd,-2); cs=_sl(ms); ps=_sa(ms,-2)
        ch=_sl(mh); ph=_sa(mh,-2); cu=_sl(u); cl=_sl(l); csma=_sl(sma)
        bw=_sf((cu-cl)/csma) if csma else 0.
        ov=om=None
        if volumes is not None:
            obv=calc_obv(prices,volumes); ov=_sl(obv); om=_sf(obv.rolling(20).mean().iloc[-1])
        ba=bull_align(prices); sigs=[]; sc=0
        if rsi<30:
            if stk<20: sigs.append(f"RSI 강한 과매도({rsi:.1f})+스토캐스틱 확인"); sc+=3
            else:      sigs.append(f"RSI 과매도({rsi:.1f})"); sc+=2
        elif rsi>70:
            if stk>80: sigs.append(f"RSI 강한 과매수({rsi:.1f})+스토캐스틱 확인"); sc-=3
            else:      sigs.append(f"RSI 과매수({rsi:.1f})"); sc-=2
        mg=(pm<ps and cm>cs); md=(pm>ps and cm<cs)
        if mg:
            if ch>0 and ph<0: sigs.append("MACD 골든크로스 + 히스토그램 전환"); sc+=3
            else:             sigs.append("MACD 골든크로스"); sc+=2
        elif md:
            if ch<0 and ph>0: sigs.append("MACD 데드크로스 + 히스토그램 전환"); sc-=3
            else:             sigs.append("MACD 데드크로스"); sc-=2
        if cp<cl:
            sigs.append(f"볼린저 하단이탈({'수렴중' if bw<0.05 else '과매도반등'})"); sc+=(1 if bw<0.05 else 2)
        elif cp>cu:
            sigs.append(f"볼린저 상단이탈({'수렴중' if bw<0.05 else '과매수'})"); sc-=(1 if bw<0.05 else 2)
        if ov is not None and om is not None:
            if ov>om and not mg:    sigs.append("OBV 상승 (독립 세력 유입)"); sc+=2
            elif ov>om and mg:      sigs.append("OBV 상승 (MACD동시-가중제한)"); sc+=1
            elif ov<=om and not md: sigs.append("OBV 하락 (세력 이탈)"); sc-=1
        if ba: sigs.append("이동평균 정배열 (5>20>60)"); sc+=2
        else:
            m5=_sf(prices.rolling(5).mean().iloc[-1]); m20=_sf(prices.rolling(20).mean().iloc[-1])
            if m5 and m20 and m5<m20: sigs.append("단기 이평 역배열 (하락세)"); sc-=1
        snap={"rsi":rsi,"stoch_k":stk,"macd":cm,"macd_hist":ch,
              "bb_upper":cu,"bb_lower":cl,"bb_width":bw,"price":cp,"bullish_align":ba}
        return {"label":label,"score":sc,"signals":sigs,"snapshot":snap,"valid":True}

    def get_trading_signals(prices, volumes=None, spy_prices=None):
        if len(prices)<60:
            return {"status":"데이터부족","final_score":0,"signals":[],
                    "daily":{},"weekly":{"valid":False},"market_filter":{}}
        daily=analyze_tf(prices,volumes,"일봉")
        weekly={"valid":False,"score":0,"signals":[]}
        if len(prices)>=120:
            try:
                pw=prices.resample('W').last().dropna()
                vw=volumes.resample('W').sum().dropna() if volumes is not None else None
                if len(pw)>=30: weekly=analyze_tf(pw,vw,"주봉")
            except: pass
        mkt=market_filter(spy_prices)
        ds=daily["score"]; ws=weekly["score"] if weekly["valid"] else 0
        if weekly["valid"]:
            if ds>0 and ws>0:   tfa,tfb="일치(매수)",2
            elif ds<0 and ws<0: tfa,tfb="일치(매도)",-2
            elif ds*ws<0:       tfa,tfb="불일치(신호상충)",-2
            else:               tfa,tfb="중립",0
        else: tfa,tfb="주봉 데이터 부족",0
        fs=int(round(_sf((ds+ws*0.7)+tfb+mkt["score_adj"])))
        if fs>=7:    st="적극 매수"
        elif fs>=3:  st="매수 검토"
        elif fs<=-7: st="적극 매도"
        elif fs<=-3: st="매도 검토"
        else:        st="관망 (중립)"
        return {"status":st,"final_score":fs,"signals":daily["signals"],
                "daily":daily,"weekly":weekly,"market_filter":mkt,"tf_agreement":tfa}


# ── 4. 분석 실행 ─────────────────────────────────────────────────
print("=" * 56)
print("  SPY (시장 전체) 로드 중...")
try:
    spy_df = yf.download("SPY", period="2y", progress=False)
    spy_prices = spy_df['Close']['SPY'] if isinstance(spy_df.columns, pd.MultiIndex) else spy_df['Close']
    print(f"  SPY 로드 완료 ({len(spy_prices)}일치 데이터)")
except Exception as e:
    print(f"  SPY 로드 실패 ({e}) — 시장 필터 없이 분석합니다.")
    spy_prices = None

for ticker in ["VKTX", "PLTR"]:
    print()
    print("=" * 56)
    print(f"  {ticker} 분석 중...")

    try:
        df = yf.download(ticker, period="2y", progress=False)
        if df.empty:
            print(f"  [오류] {ticker} 데이터를 가져오지 못했습니다.")
            continue

        prices  = df['Close'][ticker] if isinstance(df.columns, pd.MultiIndex) else df['Close']
        volumes = df['Volume'][ticker] if isinstance(df.columns, pd.MultiIndex) else df['Volume']
        sig     = get_trading_signals(prices, volumes=volumes, spy_prices=spy_prices)
        snap    = sig['daily'].get('snapshot', {})
        mkt     = sig.get('market_filter', {})

        # ── 결과 출력 ──
        score      = sig['final_score']
        status     = sig['status']
        gap        = score - 7  # 매수 기준(7점)까지 거리
        gap_str    = f"+{gap}" if gap >= 0 else str(gap)

        print()
        print(f"  ┌─ 종합 판정 ──────────────────────────────┐")
        print(f"  │  상태   : {status}")
        print(f"  │  점수   : {score}점  (매수기준 7점, 현재 {gap_str}점)")
        print(f"  │  TF합의 : {sig.get('tf_agreement','N/A')}")
        print(f"  │  시장   : {mkt.get('description','N/A')}")
        print(f"  └──────────────────────────────────────────┘")

        print(f"\n  ── 일봉 신호 ──")
        if sig.get('signals'):
            for s in sig['signals']:
                print(f"    • {s}")
        else:
            print("    (감지된 신호 없음)")

        print(f"\n  ── 주봉 신호 ──")
        w = sig.get('weekly', {})
        if w.get('valid') and w.get('signals'):
            for s in w['signals']:
                print(f"    • {s}")
        else:
            print("    (신호 없음 또는 데이터 부족)")

        print(f"\n  ── 주요 지표 수치 ──")
        rsi = snap.get('rsi', 0)
        stk = snap.get('stoch_k', 0)
        mhist = snap.get('macd_hist', 0)
        p, u, l = snap.get('price',0), snap.get('bb_upper',0), snap.get('bb_lower',0)
        bb_pos = '하단 이탈 ⬇' if p < l else ('상단 이탈 ⬆' if p > u else '밴드 내 ↔')
        print(f"    현재가      : ${p:,.2f}")
        print(f"    RSI         : {rsi:.1f}  {'(과매도 🟢)' if rsi<30 else '(과매수 🔴)' if rsi>70 else '(중립)'}")
        print(f"    Stoch %K    : {stk:.1f}  {'(과매도 🟢)' if stk<20 else '(과매수 🔴)' if stk>80 else '(중립)'}")
        print(f"    MACD hist   : {mhist:.4f}  {'(양전환 🟢)' if mhist>0 else '(음전환 🔴)'}")
        print(f"    볼린저밴드  : {bb_pos}")
        print(f"    이동평균    : {'정배열 ✅ (상승추세)' if snap.get('bullish_align') else '역배열 ❌ (하락추세)'}")

        # ── 결론 ──
        print(f"\n  ── 스킵 원인 분석 ──")
        if score >= 7:
            print(f"    ✅ 점수 충족 — 후보군(즐겨찾기)에 없어서 스캔 제외된 것으로 추정")
        else:
            reasons = []
            if not snap.get('bullish_align'): reasons.append("이동평균 역배열 (하락추세)")
            if rsi > 60:                      reasons.append(f"RSI {rsi:.0f} (과열 구간)")
            if mhist < 0:                     reasons.append("MACD 음전환 (하락 모멘텀)")
            if mkt.get('score_adj', 0) < 0:   reasons.append(f"시장 약세 패널티 ({mkt.get('score_adj')}점)")
            if not reasons:                   reasons.append("복합 지표 조건 미충족")
            print(f"    ❌ 기술지표 미달 (현재 {score}점, 기준 7점까지 {7-score}점 부족)")
            for r in reasons:
                print(f"       - {r}")

    except Exception as e:
        print(f"  [오류] {ticker} 분석 실패: {e}")

print()
print("=" * 56)
print("  분석 완료.")
print("=" * 56)
