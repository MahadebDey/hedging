import streamlit as st
import pyotp
import time
import random
import pandas as pd
import yfinance as yf

st.set_page_config(page_title="Nifty Spread Pro", layout="wide")
st.title("⚡ Nifty Spread Executor (No-Login Live + Shoonya API)")

try:
    from NorenRestApiPy.NorenApi import NorenApi
    API_OK = True
except Exception:
    API_OK = False

class ShoonyaApiPy(NorenApi if API_OK else object):
    def __init__(self):
        if API_OK:
            NorenApi.__init__(self, host='https://api.shoonya.com/NorenWClientTP/',
                              websocket='wss://api.shoonya.com/NorenWClientWSTP/')

for key, val in [('api', None), ('v_bal', 100000.0), ('positions', []), ('logs', []), ('login_msg', '')]:
    if key not in st.session_state:
        st.session_state[key] = val

# --- YAHOO FINANCE NIFTY 5-MIN DATA (NO LOGIN, NO IP BLOCK) ---
@st.cache_data(ttl=60)
def fetch_yahoo_nifty_5m():
    try:
        df = yf.download("^NSEI", period="5d", interval="5m", progress=False)
        if df is not None and not df.empty:
            closes = df['Close'].squeeze()
            spot = round(float(closes.iloc[-1]), 2)
            ema3 = round(float(closes.ewm(span=3, adjust=False).mean().iloc[-1]), 2)
            ema9 = round(float(closes.ewm(span=9, adjust=False).mean().iloc[-1]), 2)
            return spot, ema3, ema9
    except Exception:
        pass
    return 0.0, 0.0, 0.0

# --- SIDEBAR ---
st.sidebar.header("1. Trading Mode")
mode = st.sidebar.radio(
    "Mode Chunein:",
    ["🟢 Virtual Trade (Bina Login)", "🟡 Virtual Trade (Shoonya API)", "🔴 Live Trade (Shoonya Real Money)"]
)

st.sidebar.metric("Virtual Wallet", f"₹{st.session_state.v_bal:,.2f}")
if st.sidebar.button("Reset Wallet (₹1L)"):
    st.session_state.v_bal = 100000.0
    st.session_state.positions = []
    st.session_state.logs = []
    st.rerun()

st.sidebar.markdown("---")
st.sidebar.header("2. Market Metrics (Manual / Live)")
nifty_pe = st.sidebar.number_input("Nifty PE Ratio", min_value=10.0, max_value=40.0, value=21.5, step=0.1)
manual_pcr = st.sidebar.number_input("Current Nifty PCR", min_value=0.3, max_value=2.5, value=1.05, step=0.05)

st.sidebar.markdown("---")
st.sidebar.header("3. Shoonya Login (Optional)")
uid = st.sidebar.text_input("User ID (Bina _U ke)").strip()
pwd = st.sidebar.text_input("Password", type="password").strip()
totp_k = st.sidebar.text_input("TOTP Secret Key", type="password").strip()
vc = st.sidebar.text_input("Vendor Code (UserID_U)").strip()
akey = st.sidebar.text_input("API Key (Secret Code)", type="password").strip()

if st.sidebar.button("Login to Shoonya"):
    if API_OK and uid and pwd and totp_k and vc and akey:
        try:
            api = ShoonyaApiPy()
            current_otp = pyotp.TOTP(totp_k.replace(" ", "").upper()).now()
            res = api.login(userid=uid, password=pwd, twoFA=current_otp,
                            vendor_code=vc, api_secret=akey, imei='abc1234')
            if res and res.get('stat') == 'Ok':
                st.session_state.api = api
                st.session_state.login_msg = f"✅ Login Successful! Welcome {res.get('uname', uid)}"
            else:
                st.session_state.login_msg = f"❌ Shoonya Reject: {res}"
        except Exception as e:
            st.session_state.login_msg = f"❌ Error: {str(e)}"
    else:
        st.session_state.login_msg = "⚠️ Saare 5 boxes bharein!"

if st.session_state.login_msg:
    st.sidebar.info(st.session_state.login_msg)

# --- TOP DASHBOARD ---
col_exp, col_btn = st.columns([2, 1])
expiry = col_exp.text_input("Expiry Date (DDMMMYY)", value="16APR26").upper()
with col_btn:
    st.write("")
    st.write("")
    if st.button("🔄 Refresh Chart Data", use_container_width=True):
        st.cache_data.clear()
        st.rerun()

spot_p, ema3_v, ema9_v = fetch_yahoo_nifty_5m()

m1, m2, m3, m4 = st.columns(4)
m1.metric("Nifty Spot (Yahoo 5m)", f"{spot_p:,.2f}" if spot_p > 0 else "Offline")
m2.metric("3 vs 9 EMA (5m)", f"{ema3_v} / {ema9_v}", delta="3 > 9 (Bull)" if ema3_v > ema9_v else "3 < 9 (Bear)")
m3.metric("Nifty OI PCR", f"{manual_pcr}", delta="Bull (>1.05)" if manual_pcr > 1.05 else ("Bear (<0.85)" if manual_pcr < 0.85 else "Neutral"))
m4.metric("Nifty PE", f"{nifty_pe}")

if ema3_v > ema9_v and manual_pcr >= 1.0:
    st.success("🟢 **SIGNAL:** 3 EMA > 9 EMA + Bullish PCR ➡️ **Bull Put Spread (PE)**")
elif ema3_v < ema9_v and manual_pcr <= 0.90:
    st.error("🔴 **SIGNAL:** 3 EMA < 9 EMA + Bearish PCR ➡️ **Bear Call Spread (CE)**")
else:
    st.info("🟡 **SIGNAL:** Mixed / Neutral — Confirmation ka intezar karein.")

st.markdown("---")

# --- ORDER SETUP ---
st.subheader("🎯 Spread Order Setup (Lot Size: 65)")
c1, c2 = st.columns(2)
strategy = c1.selectbox("Strategy Chunein", ["Bull Put Spread (PE)", "Bear Call Spread (CE)"])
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

# Option Entry Price Inputs for No-Login Virtual Mode
if mode == "🟢 Virtual Trade (Bina Login)":
    cp1, cp2 = st.columns(2)
    b_entry_val = cp1.number_input("Buy Strike Option Price (₹)", min_value=1.0, value=85.0, step=1.0)
    s_entry_val = cp2.number_input("Sell Strike Option Price (₹)", min_value=1.0, value=145.0, step=1.0)

ct1, ct2 = st.columns(2)
target = ct1.number_input("Auto Target Profit (₹)", min_value=100, value=1500, step=100)
sl = ct2.number_input("Auto Stop-Loss (₹)", min_value=100, value=1000, step=100)

buy_sym = f"NIFTY{expiry}{opt}{buy_k}"
sell_sym = f"NIFTY{expiry}{opt}{sell_k}"
st.info(f"**Order:** 1️⃣ BUY `{buy_sym}` ➡️ 2️⃣ SELL `{sell_sym}` | Qty: `{qty}` | Target: `+₹{target}` | SL: `-₹{sl}`")

def get_shoonya_ltp(api, sym):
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
    if mode == "🟢 Virtual Trade (Bina Login)":
        if st.session_state.v_bal < margin:
            st.error("Virtual balance kam hai!")
        else:
            st.session_state.v_bal -= margin
            st.session_state.positions.append({
                "id": time.time(), "mode": mode, "strategy": strategy,
                "b_sym": buy_sym, "b_tok": None, "b_in": b_entry_val, "b_curr": b_entry_val,
                "s_sym": sell_sym, "s_tok": None, "s_in": s_entry_val, "s_curr": s_entry_val,
                "qty": qty, "margin": margin, "target": target, "sl": sl, "status": "OPEN"
            })
            st.success("🟢 Virtual Trade Executed!")
    else:
        api = st.session_state.api
        if not api:
            st.error("Pehle sidebar se Shoonya login karein!")
        else:
            b_ltp, b_tok = get_shoonya_ltp(api, buy_sym)
            s_ltp, s_tok = get_shoonya_ltp(api, sell_sym)
            if b_ltp == 0 or s_ltp == 0:
                st.error("Strike ka price nahi mila.")
            elif mode == "🟡 Virtual Trade (Shoonya API)":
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

# --- MONITOR ---
st.markdown("---")
auto_mon = st.toggle("🔄 Auto Target/SL Monitor (3s)", value=True)
open_pos = [p for p in st.session_state.positions if p['status'] == 'OPEN']

for p in open_pos:
    if p['mode'] == "🟢 Virtual Trade (Bina Login)":
        p['b_curr'] = max(1.0, round(p['b_curr'] + random.uniform(-2.5, 2.5), 2))
        p['s_curr'] = max(2.0, round(p['s_curr'] + random.uniform(-4.0, 3.8), 2))
        cb, cs = p['b_curr'], p['s_curr']
    else:
        api = st.session_state.api
        cb = float(api.get_quotes('NFO', p['b_tok']).get('lp', p['b_in'])) if api else p['b_in']
        cs = float(api.get_quotes('NFO', p['s_tok']).get('lp', p['s_in'])) if api else p['s_in']

    pnl = ((cb - p['b_in']) + (p['s_in'] - cs)) * p['qty']

    if pnl >= p['target'] or pnl <= -p['sl']:
        reason = "TARGET_HIT 🎯" if pnl >= p['target'] else "SL_HIT 🛑"
        if p['mode'] == "🔴 Live Trade (Shoonya Real Money)" and st.session_state.api:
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
