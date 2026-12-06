import streamlit as st
import pyotp
import time
import random
import pandas as pd

st.set_page_config(page_title="Nifty Spread Pro (EMA + VWAP + PCR + Volume)", layout="wide")
st.title("⚡ Nifty Spread Executor (3/9 EMA + VWAP + PCR + Volume)")

try:
    from NorenRestApiPy.NorenApi import NorenApi
    API_OK = True
except Exception as e:
    API_OK = False
    st.error(f"Library Error: {e}")

class ShoonyaApiPy(NorenApi if API_OK else object):
    def __init__(self):
        if API_OK:
            NorenApi.__init__(self, host='https://api.shoonya.com/NorenWClientTP/',
                              websocket='wss://api.shoonya.com/NorenWClientWSTP/')

# Session States
for key, val in [('api', None), ('v_bal', 100000.0), ('positions', []), ('logs', []), ('login_msg', '')]:
    if key not in st.session_state:
        st.session_state[key] = val

# --- SIDEBAR: MODE, PE RATIO & LOGIN ---
st.sidebar.header("1. Trading Mode")
mode = st.sidebar.radio(
    "Mode Chunein:",
    ["🟠 Demo Simulator (Bina Login Test)", "🟡 Virtual (Shoonya Live Price)", "🔴 Live (Real Money)"]
)

st.sidebar.metric("Virtual Wallet", f"₹{st.session_state.v_bal:,.2f}")
if st.sidebar.button("Reset Wallet (₹1L)"):
    st.session_state.v_bal = 100000.0
    st.session_state.positions = []
    st.session_state.logs = []
    st.rerun()

st.sidebar.markdown("---")
st.sidebar.header("2. Market Valuation & Filters")
nifty_pe = st.sidebar.number_input("Current Nifty PE Ratio", min_value=10.0, max_value=40.0, value=21.5, step=0.1)
use_vol_filter = st.sidebar.checkbox("Require High Volume for Signal", value=True)

if nifty_pe < 19.5:
    st.sidebar.success(f"PE {nifty_pe}: Undervalued Zone")
elif nifty_pe <= 23.5:
    st.sidebar.info(f"PE {nifty_pe}: Fair Valuation Zone")
else:
    st.sidebar.warning(f"PE {nifty_pe}: Overvalued Zone")

st.sidebar.markdown("---")
st.sidebar.header("3. Shoonya Login")
uid = st.sidebar.text_input("User ID (Bina _U ke)").strip()
pwd = st.sidebar.text_input("Password", type="password").strip()
totp_k = st.sidebar.text_input("TOTP Secret Key", type="password").strip()
vc = st.sidebar.text_input("Vendor Code (UserID_U)").strip()
akey = st.sidebar.text_input("API Key (Secret Code)", type="password").strip()

if st.sidebar.button("Login", type="primary"):
    if not API_OK:
        st.session_state.login_msg = "❌ NorenRestApiPy library load nahi hui."
    elif not uid or not pwd or not totp_k or not vc or not akey:
        st.session_state.login_msg = "⚠️ Saare 5 boxes bharna zaroori hai!"
    else:
        try:
            api = ShoonyaApiPy()
            clean_totp_key = totp_k.replace(" ", "").upper()
            current_otp = pyotp.TOTP(clean_totp_key).now()
            res = api.login(
                userid=uid, password=pwd, twoFA=current_otp,
                vendor_code=vc, api_secret=akey, imei='abc1234'
            )
            if res and res.get('stat') == 'Ok':
                st.session_state.api = api
                st.session_state.login_msg = f"✅ Login Successful! Welcome {res.get('uname', uid)}"
            else:
                st.session_state.login_msg = f"❌ Shoonya Reject: {res}"
        except Exception as e:
            st.session_state.login_msg = f"❌ Server Error: {str(e)}"

if st.session_state.login_msg:
    if "✅" in st.session_state.login_msg:
        st.success(st.session_state.login_msg)
    else:
        st.warning(st.session_state.login_msg)

# --- TECHNICAL INDICATORS, PCR & VOLUME ENGINE ---
def fetch_market_signals(api, expiry_str):
    """5-Min 3/9 EMA, Nifty Futures VWAP, Volume Spike aur Live Option Chain PCR"""
    if not api or mode == "🟠 Demo Simulator (Bina Login Test)":
        return 24350.0, 24362.5, 24348.0, 24340.0, 1.12, 145000, 110000, "Simulated"

    try:
        # 1. Nifty Spot 5-Min Candles for 3 EMA & 9 EMA
        spot_q = api.get_quotes(exchange='NSE', token='26000')
        spot_ltp = float(spot_q.get('lp', 0.0))

        now_ts = int(time.time())
        start_ts = now_ts - (3 * 24 * 3600)
        tp = api.get_time_price_series(exchange='NSE', token='26000', starttime=start_ts, endtime=now_ts, interval=5)

        ema3, ema9 = spot_ltp, spot_ltp
        if tp and isinstance(tp, list) and len(tp) >= 10:
            closes = [float(x['intc']) for x in reversed(tp)]
            s = pd.Series(closes)
            ema3 = round(s.ewm(span=3, adjust=False).mean().iloc[-1], 2)
            ema9 = round(s.ewm(span=9, adjust=False).mean().iloc[-1], 2)

        # 2. Nifty Current Month Future for VWAP & 5-Min Volume
        vwap = spot_ltp
        curr_vol, avg_vol = 0, 0
        fut_search = api.searchscrip(exchange='NFO', searchtext='NIFTY FUT')
        if fut_search and fut_search.get('values'):
            fut_tok = fut_search['values'][0]['token']
            fut_q = api.get_quotes(exchange='NFO', token=fut_tok)
            vwap = float(fut_q.get('ap', spot_ltp))

            fut_tp = api.get_time_price_series(exchange='NFO', token=fut_tok, starttime=start_ts, endtime=now_ts, interval=5)
            if fut_tp and isinstance(fut_tp, list) and len(fut_tp) >= 11:
                vols = [int(float(x.get('intv', 0))) for x in reversed(fut_tp)]
                curr_vol = vols[-1]
                avg_vol = int(sum(vols[-11:-1]) / 10)  # Pichli 10 candles ka average volume

        # 3. Option Chain OI PCR Calculation
        pcr = 1.0
        atm_strike = round(spot_ltp / 50) * 50
        sample_sym = f"NIFTY{expiry_str}P{atm_strike}"
        opt_chain = api.get_option_chain(exchange='NFO', tradingsymbol=sample_sym, strikeprice=atm_strike, count=8)
        if opt_chain and opt_chain.get('values'):
            ce_oi, pe_oi = 0, 0
            for item in opt_chain['values']:
                oi_val = float(item.get('oi', 0))
                if item.get('optt') == 'CE':
                    ce_oi += oi_val
                elif item.get('optt') == 'PE':
                    pe_oi += oi_val
            if ce_oi > 0:
                pcr = round(pe_oi / ce_oi, 2)

        return spot_ltp, ema3, ema9, vwap, pcr, curr_vol, avg_vol, "Live"
    except Exception:
        return 0.0, 0.0, 0.0, 0.0, 1.0, 0, 0, "Error"

# --- TOP LIVE INDICATOR DASHBOARD ---
st.subheader("📡 Live Technical, Volume & Sentiment Scanner (5-Min)")
col_exp_top, col_scan_btn = st.columns([2, 1])
with col_exp_top:
    expiry = st.text_input("Expiry Date (DDMMMYY)", value="16APR26").upper()
with col_scan_btn:
    st.write("")
    st.write("")
    if st.button("🔄 Refresh Indicators, Volume & PCR", use_container_width=True):
        st.rerun()

spot_p, ema3_v, ema9_v, vwap_v, pcr_v, c_vol, a_vol, data_src = fetch_market_signals(st.session_state.api, expiry)

m1, m2, m3, m4, m5, m6 = st.columns(6)
m1.metric("Nifty Spot", f"{spot_p:,.2f}")
m2.metric("3 vs 9 EMA (5m)", f"{ema3_v} / {ema9_v}", delta="3 > 9 (Bull)" if ema3_v > ema9_v else "3 < 9 (Bear)")
m3.metric("Futures VWAP", f"{vwap_v:,.2f}", delta="Above VWAP" if spot_p >= vwap_v else "Below VWAP")
m4.metric("5m Vol vs Avg", f"{c_vol:,}", delta=f"Avg: {a_vol:,}" if c_vol >= a_vol else f"Low ({a_vol:,})")
m5.metric("Live OI PCR", f"{pcr_v}", delta="Bull (>1.05)" if pcr_v > 1.05 else ("Bear (<0.85)" if pcr_v < 0.85 else "Neutral"))
m6.metric("Nifty PE", f"{nifty_pe}", delta="Fair/Low" if nifty_pe <= 23.5 else "High PE")

# Volume Confirmation Check
vol_ok = (c_vol >= a_vol) if use_vol_filter else True

# Combined Signal Verdict
bull_cond = (ema3_v > ema9_v) and (spot_p >= vwap_v) and (pcr_v >= 1.0) and vol_ok
bear_cond = (ema3_v < ema9_v) and (spot_p < vwap_v) and (pcr_v <= 0.90) and vol_ok

if bull_cond:
    st.success(f"🟢 **STRONG BULLISH SIGNAL ({data_src}):** 3 EMA > 9 EMA + Above VWAP + PCR ({pcr_v}) + High Volume ✅ ➡️ **Bull Put Spread (PE)**")
elif bear_cond:
    st.error(f"🔴 **STRONG BEARISH SIGNAL ({data_src}):** 3 EMA < 9 EMA + Below VWAP + PCR ({pcr_v}) + High Volume ✅ ➡️ **Bear Call Spread (CE)**")
else:
    vol_note = " | Volume abhi 10-candle average se kam hai ⚠️" if (use_vol_filter and c_vol < a_vol) else ""
    st.info(f"🟡 **WAIT / NO CLEAR SIGNAL ({data_src}):** 3/9 EMA, VWAP, PCR ({pcr_v}) aur Volume abhi align nahi hain{vol_note}.")

st.markdown("---")

# --- STRATEGY EXECUTION PANEL ---
st.subheader("🎯 Spread Order Setup (Lot Size: 65)")
c1, c2 = st.columns(2)
default_idx = 1 if bear_cond else 0
strategy = c1.selectbox("Strategy Chunein", ["Bull Put Spread (PE)", "Bear Call Spread (CE)"], index=default_idx)
lots = c2.number_input("Number of Lots (1 Lot = 65)", min_value=1, max_value=50, value=1)
qty = lots * 65

c4, c5 = st.columns(2)
if strategy == "Bull Put Spread (PE)":
    opt = "P"
    buy_k = c4.number_input("1️⃣ BUY Hedge Strike (Lower)", value=24000, step=50)
    sell_k = c5.number_input("2️⃣ SELL Main Strike (Higher)", value=24200, step=50)
else:
    opt = "C"
    buy_k = c4.number_input("1️⃣ BUY Hedge Strike (Higher)", value=24700, step=50)
    sell_k = c5.number_input("2️⃣ SELL Main Strike (Lower)", value=24500, step=50)

ct1, ct2 = st.columns(2)
target = ct1.number_input("Auto Target Profit (₹)", min_value=100, value=1500, step=100)
sl = ct2.number_input("Auto Stop-Loss (₹)", min_value=100, value=1000, step=100)

buy_sym = f"NIFTY{expiry}{opt}{buy_k}"
sell_sym = f"NIFTY{expiry}{opt}{sell_k}"
st.info(f"**Order Preview:** 1️⃣ BUY `{buy_sym}` ➡️ 2️⃣ SELL `{sell_sym}` | Qty: `{qty}` | Target: `+₹{target}` | SL: `-₹{sl}`")

def get_ltp(api, sym):
    try:
        s = api.searchscrip(exchange='NFO', searchtext=sym)
        if s and s.get('values'):
            tok = s['values'][0]['token']
            q = api.get_quotes(exchange='NFO', token=tok)
            return float(q.get('lp', 0.0)), tok
    except Exception:
        pass
    return 0.0, None

if st.button("🚀 Execute Spread", type="primary", use_container_width=True):
    margin = lots * 50000
    if mode == "🟠 Demo Simulator (Bina Login Test)":
        if st.session_state.v_bal < margin:
            st.error("Virtual balance kam hai!")
        else:
            st.session_state.v_bal -= margin
            st.session_state.positions.append({
                "id": time.time(), "mode": mode, "strategy": strategy,
                "b_sym": buy_sym, "b_tok": "DEMO_B", "b_in": 85.0, "b_curr": 85.0,
                "s_sym": sell_sym, "s_tok": "DEMO_S", "s_in": 145.0, "s_curr": 145.0,
                "qty": qty, "margin": margin, "target": target, "sl": sl, "status": "OPEN"
            })
            st.success("🟠 Demo Spread Executed!")
    else:
        api = st.session_state.api
        if not api:
            st.error("Pehle sidebar se Shoonya login karein!")
        else:
            b_ltp, b_tok = get_ltp(api, buy_sym)
            s_ltp, s_tok = get_ltp(api, sell_sym)
            if b_ltp == 0 or s_ltp == 0:
                st.error("Strike ka price nahi mila. Expiry/Strike check karein.")
            elif mode == "🟡 Virtual (Shoonya Live Price)":
                if st.session_state.v_bal < margin:
                    st.error("Virtual balance kam hai!")
                else:
                    st.session_state.v_bal -= margin
                    st.session_state.positions.append({
                        "id": time.time(), "mode": mode, "strategy": strategy,
                        "b_sym": buy_sym, "b_tok": b_tok, "b_in": b_ltp, "b_curr": b_ltp,
                        "s_sym": sell_sym, "s_tok": s_tok, "s_in": s_ltp, "s_curr": s_ltp,
                        "qty": qty, "margin": margin, "target": target, "sl": sl, "status": "OPEN"
                    })
                    st.success("🟡 Virtual Trade Executed!")
            else:
                b_ord = api.place_order('B', 'M', 'NFO', buy_sym, qty, 0, 'MKT', 0, retention='DAY')
                if b_ord and b_ord.get('stat') == 'Ok':
                    time.sleep(1)
                    s_ord = api.place_order('S', 'M', 'NFO', sell_sym, qty, 0, 'MKT', 0, retention='DAY')
                    if s_ord and s_ord.get('stat') == 'Ok':
                        st.session_state.positions.append({
                            "id": time.time(), "mode": mode, "strategy": strategy,
                            "b_sym": buy_sym, "b_tok": b_tok, "b_in": b_ltp, "b_curr": b_ltp,
                            "s_sym": sell_sym, "s_tok": s_tok, "s_in": s_ltp, "s_curr": s_ltp,
                            "qty": qty, "margin": margin, "target": target, "sl": sl, "status": "OPEN"
                        })
                        st.success("🔴 Live Spread Executed!")

# --- MONITOR & AUTO EXIT ---
st.markdown("---")
auto_mon = st.toggle("🔄 Auto Target/SL Monitor (3s)", value=True)
open_pos = [p for p in st.session_state.positions if p['status'] == 'OPEN']

for p in open_pos:
    if p['mode'] == "🟠 Demo Simulator (Bina Login Test)":
        p['b_curr'] = max(5.0, round(p['b_curr'] + random.uniform(-3.0, 3.0), 2))
        p['s_curr'] = max(10.0, round(p['s_curr'] + random.uniform(-5.0, 4.5), 2))
        cb, cs = p['b_curr'], p['s_curr']
    else:
        api = st.session_state.api
        cb = float(api.get_quotes('NFO', p['b_tok']).get('lp', p['b_in'])) if api else p['b_in']
        cs = float(api.get_quotes('NFO', p['s_tok']).get('lp', p['s_in'])) if api else p['s_in']

    pnl = ((cb - p['b_in']) + (p['s_in'] - cs)) * p['qty']

    if pnl >= p['target'] or pnl <= -p['sl']:
        reason = "TARGET_HIT 🎯" if pnl >= p['target'] else "SL_HIT 🛑"
        if p['mode'] == "🔴 Live (Real Money)" and st.session_state.api:
            st.session_state.api.place_order('B', 'M', 'NFO', p['s_sym'], p['qty'], 0, 'MKT', 0, retention='DAY')
            time.sleep(0.5)
            st.session_state.api.place_order('S', 'M', 'NFO', p['b_sym'], p['qty'], 0, 'MKT', 0, retention='DAY')
        else:
            st.session_state.v_bal += (p['margin'] + pnl)
        p['status'] = 'CLOSED'
        st.session_state.logs.append({"Strategy": p['strategy'], "Mode": p['mode'], "Reason": reason, "P&L": round(pnl, 2)})
        st.rerun()

    st.write(f"**{p['strategy']}** | BUY `{p['b_sym']}`: ₹{cb} | SELL `{p['s_sym']}`: ₹{cs} | **MTM P&L: ₹{pnl:,.2f}**")

if open_pos and auto_mon:
    time.sleep(3)
    st.rerun()

if st.session_state.logs:
    st.subheader("📜 Closed Trades")
    st.table(st.session_state.logs)
