import streamlit as st
import pyotp
import time
import random
import os
import json
import hashlib
import requests
import pandas as pd
import yfinance as yf
from datetime import datetime, timedelta

st.set_page_config(page_title="Nifty Spread Pro", layout="wide")
st.title("⚡ Nifty Spread Executor (Live P&L + Permanent Trade Record)")

HISTORY_FILE = "trade_history.csv"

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

def direct_shoonya_login(uid, pwd, totp_secret, vc, api_key):
    """Shoonya QuickAuth Direct REST Login (Bypasses old NorenRestApiPy blank response bug)"""
    url = "https://api.shoonya.com/NorenWClientTP/QuickAuth"
    pwd_hash = hashlib.sha256(pwd.encode('utf-8')).hexdigest()
    app_key_raw = f"{uid}|{api_key}"
    app_key_hash = hashlib.sha256(app_key_raw.encode('utf-8')).hexdigest()
    otp = pyotp.TOTP(totp_secret.replace(" ", "").upper()).now()

    payload_dict = {
        "apkversion": "1.0.0",
        "uid": uid,
        "pwd": pwd_hash,
        "factor2": otp,
        "vc": vc,
        "appkey": app_key_hash,
        "imei": "abc1234",
        "source": "API"
    }
    payload = f"jData={json.dumps(payload_dict)}"
    headers = {
        "Content-Type": "application/x-www-form-urlencoded",
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"
    }
    resp = requests.post(url, data=payload, headers=headers, timeout=10)
    if not resp.text.strip():
        return {"stat": "Not_Ok", "emsg": f"Empty response (HTTP {resp.status_code})"}
    try:
        res_json = resp.json()
    except Exception:
        return {"stat": "Not_Ok", "emsg": f"Raw Server Reply ({resp.status_code}): {resp.text[:150]}"}

    if res_json.get("stat") == "Ok" and API_OK:
        api = ShoonyaApiPy()
        api.set_session(userid=uid, password=pwd, usertoken=res_json["susertoken"])
        return {"stat": "Ok", "api": api, "uname": res_json.get("uname", uid)}
    return res_json

# --- PERSISTENT HISTORY HELPERS ---
def load_history():
    if os.path.exists(HISTORY_FILE):
        try:
            return pd.read_csv(HISTORY_FILE).to_dict(orient="records")
        except Exception:
            return []
    return []

def save_trade_record(record):
    df_new = pd.DataFrame([record])
    if os.path.exists(HISTORY_FILE):
        df_old = pd.read_csv(HISTORY_FILE)
        df_all = pd.concat([df_new, df_old], ignore_index=True)
    else:
        df_all = df_new
    df_all.to_csv(HISTORY_FILE, index=False)

for key, val in [
    ('api', None),
    ('v_bal', 100000.0),
    ('positions', []),
    ('login_msg', ''),
    ('last_alert', None)
]:
    if key not in st.session_state:
        st.session_state[key] = val

def get_upcoming_expiry(target_weekday=3):
    today = datetime.now()
    days_ahead = (target_weekday - today.weekday()) % 7
    if days_ahead == 0 and today.hour >= 15 and today.minute >= 30:
        days_ahead = 7
    next_exp = today + timedelta(days=days_ahead)
    return next_exp.strftime("%d%b%y").upper()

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
    return 25750.0, 25750.0, 25750.0

# --- SIDEBAR ---
st.sidebar.header("1. Trading Mode")
mode = st.sidebar.radio(
    "Mode Chunein:",
    ["🟢 Virtual Trade (Bina Login)", "🟡 Virtual Trade (Shoonya API)", "🔴 Main Live Trade (Real Money)"]
)

st.sidebar.metric("Virtual Wallet", f"₹{st.session_state.v_bal:,.2f}")
if st.sidebar.button("Reset Virtual Wallet (₹1L)"):
    st.session_state.v_bal = 100000.0
    st.session_state.positions = []
    st.session_state.last_alert = None
    st.rerun()

st.sidebar.markdown("---")
st.sidebar.header("2. Market Metrics")
nifty_pe = st.sidebar.number_input("Nifty PE Ratio", min_value=10.0, max_value=40.0, value=21.5, step=0.1)
manual_pcr = st.sidebar.number_input("Current Nifty PCR", min_value=0.3, max_value=2.5, value=1.05, step=0.05)

st.sidebar.markdown("---")
st.sidebar.header("3. Shoonya Login")
uid = st.sidebar.text_input("User ID (Bina _U ke)").strip()
pwd = st.sidebar.text_input("Password", type="password").strip()
totp_k = st.sidebar.text_input("TOTP Secret Key (Poora 32-char code)", type="password").strip()
vc = st.sidebar.text_input("Vendor Code (UserID_U)").strip()
akey = st.sidebar.text_input("API Key (Secret Code)", type="password").strip()

if st.sidebar.button("Login to Shoonya", type="primary"):
    if not uid or not pwd or not totp_k or not vc or not akey:
        st.session_state.login_msg = "⚠️ Saare 5 boxes bharein!"
    else:
        try:
            res = direct_shoonya_login(uid, pwd, totp_k, vc, akey)
            if res.get("stat") == "Ok":
                st.session_state.api = res["api"]
                st.session_state.login_msg = f"✅ Login Successful! Welcome {res.get('uname', uid)}"
            else:
                st.session_state.login_msg = f"❌ Login Failed: {res.get('emsg', res)}"
        except Exception as e:
            st.session_state.login_msg = f"❌ Error: {str(e)}"

if st.session_state.login_msg:
    if "✅" in st.session_state.login_msg:
        st.sidebar.success(st.session_state.login_msg)
    else:
        st.sidebar.error(st.session_state.login_msg)

# --- LAST CLOSED TRADE ALERT BANNER ---
if st.session_state.last_alert:
    alert_type, alert_text = st.session_state.last_alert
    if alert_type == "PROFIT":
        st.success(alert_text)
    else:
        st.error(alert_text)

# --- FETCH LIVE SPOT ---
spot_p, ema3_v, ema9_v = fetch_yahoo_nifty_5m()
if st.session_state.api:
    try:
        q = st.session_state.api.get_quotes(exchange='NSE', token='26000')
        if q and float(q.get('lp', 0)) > 0:
            spot_p = float(q.get('lp'))
    except Exception:
        pass

# --- TOP DASHBOARD ---
default_exp_str = get_upcoming_expiry(3)
col_exp, col_btn = st.columns([2, 1])
expiry = col_exp.text_input("Current Expiry Date (DDMMMYY)", value=default_exp_str).upper().strip()
with col_btn:
    st.write("")
    st.write("")
    if st.button("🔄 Refresh Live Spot & Chart", use_container_width=True):
        st.cache_data.clear()
        st.rerun()

m1, m2, m3, m4 = st.columns(4)
m1.metric("Nifty Spot (Live)", f"{spot_p:,.2f}")
m2.metric("3 vs 9 EMA (5m)", f"{ema3_v} / {ema9_v}", delta="3 > 9 (Bull)" if ema3_v > ema9_v else "3 < 9 (Bear)")
m3.metric("Nifty OI PCR", f"{manual_pcr}", delta="Bull (>1.05)" if manual_pcr > 1.05 else ("Bear (<0.85)" if manual_pcr < 0.85 else "Neutral"))
m4.metric("Nifty PE", f"{nifty_pe}")

st.markdown("---")

# --- ORDER SETUP ---
atm_strike = int(round(spot_p / 50.0) * 50)
st.subheader(f"🎯 Spread Order Setup (Live ATM: {atm_strike} | Lot Size: 65)")

c1, c2 = st.columns(2)
strategy = c1.selectbox("Strategy Chunein", ["Bull Put Spread (PE)", "Bear Call Spread (CE)"])
lots = c2.number_input("Number of Lots (1 Lot = 65)", min_value=1, max_value=50, value=1)
qty = lots * 65

c4, c5 = st.columns(2)
if strategy == "Bull Put Spread (PE)":
    opt = "P"
    buy_k = c4.number_input("1️⃣ BUY Hedge Strike (Lower PE)", value=atm_strike - 300, step=50)
    sell_k = c5.number_input("2️⃣ SELL Main Strike (Higher PE)", value=atm_strike - 100, step=50)
else:
    opt = "C"
    buy_k = c4.number_input("1️⃣ BUY Hedge Strike (Higher CE)", value=atm_strike + 300, step=50)
    sell_k = c5.number_input("2️⃣ SELL Main Strike (Lower CE)", value=atm_strike + 100, step=50)

if mode == "🟢 Virtual Trade (Bina Login)":
    cp1, cp2 = st.columns(2)
    b_entry_val = cp1.number_input("Buy Strike Option Price (₹)", min_value=1.0, value=65.0, step=1.0)
    s_entry_val = cp2.number_input("Sell Strike Option Price (₹)", min_value=1.0, value=120.0, step=1.0)

ct1, ct2 = st.columns(2)
target = ct1.number_input("Auto Target Profit (₹)", min_value=100, value=1500, step=100)
sl = ct2.number_input("Auto Stop-Loss (₹)", min_value=100, value=1000, step=100)

buy_sym = f"NIFTY{expiry}{opt}{buy_k}"
sell_sym = f"NIFTY{expiry}{opt}{sell_k}"
st.info(f"**Final Order:** 1️⃣ BUY `{buy_sym}` ➡️ 2️⃣ SELL `{sell_sym}` | Qty: `{qty}` | Target: `+₹{target}` | SL: `-₹{sl}`")

strike_diff_ok = abs(sell_k - spot_p) <= 1000 and abs(buy_k - spot_p) <= 1200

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
    if not strike_diff_ok:
        st.error("❌ Galat strike range ke karan order roka gaya hai.")
    else:
        margin = lots * 50000
        entry_time = datetime.now().strftime("%d-%b %H:%M:%S")
        trade_type = "Virtual" if "Virtual" in mode else "Main Live"

        if mode == "🟢 Virtual Trade (Bina Login)":
            if st.session_state.v_bal < margin:
                st.error("Virtual balance kam hai!")
            else:
                st.session_state.v_bal -= margin
                st.session_state.positions.append({
                    "id": time.time(), "entry_time": entry_time, "trade_type": trade_type,
                    "mode": mode, "strategy": strategy,
                    "b_sym": buy_sym, "b_tok": None, "b_in": b_entry_val, "b_curr": b_entry_val,
                    "s_sym": sell_sym, "s_tok": None, "s_in": s_entry_val, "s_curr": s_entry_val,
                    "qty": qty, "margin": margin, "target": target, "sl": sl, "status": "OPEN"
                })
                st.rerun()
        else:
            api = st.session_state.api
            if not api:
                st.error("Pehle sidebar se Shoonya login karein!")
            else:
                b_ltp, b_tok = get_shoonya_ltp(api, buy_sym)
                s_ltp, s_tok = get_shoonya_ltp(api, sell_sym)
                if b_ltp == 0 or s_ltp == 0:
                    st.error(f"Strike ka price nahi mila (`{buy_sym}` / `{sell_sym}`).")
                elif mode == "🟡 Virtual Trade (Shoonya API)":
                    st.session_state.v_bal -= margin
                    st.session_state.positions.append({
                        "id": time.time(), "entry_time": entry_time, "trade_type": trade_type,
                        "mode": mode, "strategy": strategy,
                        "b_sym": buy_sym, "b_tok": b_tok, "b_in": b_ltp, "b_curr": b_ltp,
                        "s_sym": sell_sym, "s_tok": s_tok, "s_in": s_ltp, "s_curr": s_ltp,
                        "qty": qty, "margin": margin, "target": target, "sl": sl, "status": "OPEN"
                    })
                    st.rerun()
                else:
                    b_ord = api.place_order('B', 'M', 'NFO', buy_sym, qty, 0, 'MKT', 0, retention='DAY')
                    if b_ord and b_ord.get('stat') == 'Ok':
                        time.sleep(1)
                        s_ord = api.place_order('S', 'M', 'NFO', sell_sym, qty, 0, 'MKT', 0, retention='DAY')
                        if s_ord and s_ord.get('stat') == 'Ok':
                            st.session_state.positions.append({
                                "id": time.time(), "entry_time": entry_time, "trade_type": trade_type,
                                "mode": mode, "strategy": strategy,
                                "b_sym": buy_sym, "b_tok": b_tok, "b_in": b_ltp, "b_curr": b_ltp,
                                "s_sym": sell_sym, "s_tok": s_tok, "s_in": s_ltp, "s_curr": s_ltp,
                                "qty": qty, "margin": margin, "target": target, "sl": sl, "status": "OPEN"
                            })
                            st.rerun()

# --- LIVE RUNNING POSITIONS ---
st.markdown("---")
st.subheader("📊 Live Running Positions")
auto_mon = st.toggle("🔄 Auto Target/SL Monitor (3s)", value=True)
open_pos = [p for p in st.session_state.positions if p['status'] == 'OPEN']

if not open_pos:
    st.caption("Abhi koi active trade nahi chal raha hai.")

for p in open_pos:
    if p['mode'] == "🟢 Virtual Trade (Bina Login)":
        p['b_curr'] = max(1.0, round(p['b_curr'] + random.uniform(-2.5, 2.5), 2))
        p['s_curr'] = max(2.0, round(p['s_curr'] + random.uniform(-4.0, 3.8), 2))
        cb, cs = p['b_curr'], p['s_curr']
    else:
        api = st.session_state.api
        cb = float(api.get_quotes('NFO', p['b_tok']).get('lp', p['b_in'])) if api else p['b_in']
        cs = float(api.get_quotes('NFO', p['s_tok']).get('lp', p['s_in'])) if api else p['s_in']

    pnl = round(((cb - p['b_in']) + (p['s_in'] - cs)) * p['qty'], 2)

    if pnl >= 0:
        pnl_color, bg_color, pnl_str = "#00C853", "rgba(0, 200, 83, 0.12)", f"+₹{pnl:,.2f}"
    else:
        pnl_color, bg_color, pnl_str = "#FF1744", "rgba(255, 23, 68, 0.12)", f"-₹{abs(pnl):,.2f}"

    st.markdown(
        f"""
        <div style="border: 2px solid {pnl_color}; background-color: {bg_color}; padding: 14px; border-radius: 10px; margin-bottom: 10px;">
            <div style="display: flex; justify-content: space-between; align-items: center;">
                <div>
                    <strong style="font-size: 16px;">[{p['trade_type']}] {p['strategy']}</strong><br>
                    <span style="font-size: 14px;">BUY <code>{p['b_sym']}</code> @ ₹{p['b_in']} (Now: ₹{cb}) | SELL <code>{p['s_sym']}</code> @ ₹{p['s_in']} (Now: ₹{cs})</span><br>
                    <span style="font-size: 13px; color: gray;">Target: +₹{p['target']} | SL: -₹{p['sl']} | Entry: {p['entry_time']}</span>
                </div>
                <div style="font-size: 26px; font-weight: bold; color: {pnl_color};">
                    {pnl_str}
                </div>
            </div>
        </div>
        """,
        unsafe_allow_html=True
    )

    manual_exit = st.button(f"🛑 Manual Exit ({p['s_sym']})", key=f"exit_{p['id']}")
    hit_target = pnl >= p['target']
    hit_sl = pnl <= -p['sl']

    if hit_target or hit_sl or manual_exit:
        reason = "TARGET HIT 🎯" if hit_target else ("STOP LOSS HIT 🛑" if hit_sl else "MANUAL EXIT ✋")

        if p['mode'] == "🔴 Main Live Trade (Real Money)" and st.session_state.api:
            st.session_state.api.place_order('B', 'M', 'NFO', p['s_sym'], p['qty'], 0, 'MKT', 0, retention='DAY')
            time.sleep(0.5)
            st.session_state.api.place_order('S', 'M', 'NFO', p['b_sym'], p['qty'], 0, 'MKT', 0, retention='DAY')
        else:
            st.session_state.v_bal += (p['margin'] + pnl)

        p['status'] = 'CLOSED'
        exit_time = datetime.now().strftime("%d-%b %H:%M:%S")
        outcome = "PROFIT" if pnl >= 0 else "LOSS"
        formatted_pnl = f"+₹{pnl:,.2f}" if pnl >= 0 else f"-₹{abs(pnl):,.2f}"

        record = {
            "Entry Time": p['entry_time'],
            "Exit Time": exit_time,
            "Type": p['trade_type'],
            "Strategy": p['strategy'],
            "Strikes": f"B:{p['b_sym']} / S:{p['s_sym']}",
            "Exit Reason": reason,
            "Result": outcome,
            "Net P&L (₹)": pnl,
            "Display P&L": formatted_pnl
        }
        save_trade_record(record)
        st.session_state.last_alert = (
            outcome,
            f"🔔 [{p['trade_type']}] {p['strategy']} CLOSED — Reason: {reason} | Final P&L: {formatted_pnl}"
        )
        st.rerun()

if open_pos and auto_mon:
    time.sleep(3)
    st.rerun()

# --- PERMANENT RECORD ---
st.markdown("---")
st.subheader("📜 Complete Trade Record (Virtual + Main Live History)")

history_list = load_history()
if history_list:
    df_hist = pd.DataFrame(history_list)
    virt_pnl = df_hist[df_hist["Type"] == "Virtual"]["Net P&L (₹)"].sum()
    main_pnl = df_hist[df_hist["Type"] == "Main Live"]["Net P&L (₹)"].sum()

    s1, s2, s3 = st.columns(3)
    s1.metric(
        "🟡 Virtual Trade Total P&L",
        f"+₹{virt_pnl:,.2f}" if virt_pnl >= 0 else f"-₹{abs(virt_pnl):,.2f}",
        delta="Overall Profit" if virt_pnl >= 0 else "Overall Loss",
        delta_color="normal"
    )
    s2.metric(
        "🔴 Main Live Trade Total P&L",
        f"+₹{main_pnl:,.2f}" if main_pnl >= 0 else f"-₹{abs(main_pnl):,.2f}",
        delta="Overall Profit" if main_pnl >= 0 else "Overall Loss",
        delta_color="normal"
    )
    s3.metric("Total Closed Trades", len(df_hist))

    def color_pnl_cell(val):
        if isinstance(val, str):
            if val.startswith("+") or val == "PROFIT":
                return "color: #00C853; font-weight: bold;"
            elif val.startswith("-") or val == "LOSS":
                return "color: #FF1744; font-weight: bold;"
        return ""

    display_cols = ["Entry Time", "Exit Time", "Type", "Strategy", "Strikes", "Exit Reason", "Result", "Display P&L"]
    styled_df = df_hist[display_cols].style.map(color_pnl_cell, subset=["Result", "Display P&L"])
    st.dataframe(styled_df, use_container_width=True, hide_index=True)

    if st.button("🗑️ Clear Trade History"):
        if os.path.exists(HISTORY_FILE):
            os.remove(HISTORY_FILE)
        st.session_state.last_alert = None
        st.rerun()
else:
    st.info("Abhi tak koi closed trade record nahi hai. Trade close hote hi yahan Green/Red record save ho jayega.")
