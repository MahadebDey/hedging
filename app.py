import streamlit as st
import pyotp
import time
import hashlib

st.set_page_config(page_title="Nifty Spread Trader", layout="wide")
st.title("⚡ Nifty Spread Executor (Live + Virtual)")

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

# Sidebar
st.sidebar.header("1. Trading Mode")
mode = st.sidebar.radio("Mode:", ["🟡 Virtual (Paper Money)", "🔴 Live (Real Money)"])

if mode == "🟡 Virtual (Paper Money)":
    st.sidebar.metric("Virtual Wallet", f"₹{st.session_state.v_bal:,.2f}")
    if st.sidebar.button("Reset Wallet (₹1L)"):
        st.session_state.v_bal = 100000.0
        st.session_state.positions = []
        st.rerun()

st.sidebar.header("2. Shoonya Login")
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
                userid=uid,
                password=pwd,
                twoFA=current_otp,
                vendor_code=vc,
                api_secret=akey,
                imei='abc1234'
            )
            if res and res.get('stat') == 'Ok':
                st.session_state.api = api
                st.session_state.login_msg = f"✅ Login Successful! Welcome {res.get('uname', uid)}"
            else:
                st.session_state.login_msg = f"❌ Shoonya Reject: {res}"
        except Exception as e:
            st.session_state.login_msg = f"❌ Error: {str(e)}"

# Status display in BOTH Sidebar and Main Screen
if st.session_state.login_msg:
    if "✅" in st.session_state.login_msg:
        st.sidebar.success(st.session_state.login_msg)
        st.success(st.session_state.login_msg)
    else:
        st.sidebar.error(st.session_state.login_msg)
        st.error(st.session_state.login_msg)

# Main UI
c1, c2, c3 = st.columns(3)
strategy = c1.selectbox("Strategy", ["Bull Put Spread (PE)", "Bear Call Spread (CE)"])
expiry = c2.text_input("Expiry (DDMMMYY)", value="16APR26").upper()
lots = c3.number_input("Lots (1 Lot = 65)", min_value=1, value=1)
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
st.info(f"**Order:** 1️⃣ BUY `{buy_sym}` ➡️ 2️⃣ SELL `{sell_sym}` | Qty: `{qty}` | Target: `+₹{target}` | SL: `-₹{sl}`")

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
    api = st.session_state.api
    if not api:
        st.error("Pehle sidebar se login karein!")
    else:
        b_ltp, b_tok = get_ltp(api, buy_sym)
        s_ltp, s_tok = get_ltp(api, sell_sym)
        if b_ltp == 0 or s_ltp == 0:
            st.error("Strike ka price nahi mila. Expiry/Strike check karein.")
        elif mode == "🟡 Virtual (Paper Money)":
            margin = lots * 50000
            if st.session_state.v_bal < margin:
                st.error("Virtual balance kam hai!")
            else:
                st.session_state.v_bal -= margin
                st.session_state.positions.append({
                    "id": time.time(), "mode": mode, "strategy": strategy,
                    "b_sym": buy_sym, "b_tok": b_tok, "b_in": b_ltp,
                    "s_sym": sell_sym, "s_tok": s_tok, "s_in": s_ltp,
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
                        "b_sym": buy_sym, "b_tok": b_tok, "b_in": b_ltp,
                        "s_sym": sell_sym, "s_tok": s_tok, "s_in": s_ltp,
                        "qty": qty, "margin": lots * 50000, "target": target, "sl": sl, "status": "OPEN"
                    })
                    st.success("🔴 Live Spread Executed!")

# Monitor
st.markdown("---")
auto_mon = st.toggle("🔄 Auto Target/SL Monitor (3s)", value=True)
open_pos = [p for p in st.session_state.positions if p['status'] == 'OPEN']

for p in open_pos:
    api = st.session_state.api
    cb = float(api.get_quotes('NFO', p['b_tok']).get('lp', p['b_in'])) if api else p['b_in']
    cs = float(api.get_quotes('NFO', p['s_tok']).get('lp', p['s_in'])) if api else p['s_in']
    pnl = ((cb - p['b_in']) + (p['s_in'] - cs)) * p['qty']

    if pnl >= p['target'] or pnl <= -p['sl']:
        reason = "TARGET_HIT" if pnl >= p['target'] else "SL_HIT"
        if p['mode'] == "🔴 Live (Real Money)" and api:
            api.place_order('B', 'M', 'NFO', p['s_sym'], p['qty'], 0, 'MKT', 0, retention='DAY')
            time.sleep(0.5)
            api.place_order('S', 'M', 'NFO', p['b_sym'], p['qty'], 0, 'MKT', 0, retention='DAY')
        else:
            st.session_state.v_bal += (p['margin'] + pnl)
        p['status'] = 'CLOSED'
        st.session_state.logs.append({"Strategy": p['strategy'], "Reason": reason, "P&L": round(pnl, 2)})
        st.rerun()

    st.write(f"**{p['strategy']}** | BUY `{p['b_sym']}`: {cb} | SELL `{p['s_sym']}`: {cs} | **MTM P&L: ₹{pnl:,.2f}**")

if open_pos and auto_mon:
    time.sleep(3)
    st.rerun()

if st.session_state.logs:
    st.table(st.session_state.logs)
