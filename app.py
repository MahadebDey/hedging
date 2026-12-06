import streamlit as st
import pyotp
import time
import requests
import pandas as pd

st.set_page_config(page_title="Nifty Spread Pro (No-Login NSE + Shoonya)", layout="wide")
st.title("⚡ Nifty Spread Executor (Bina Login NSE Live + Shoonya API)")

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

# Session States
for key, val in [('api', None), ('v_bal', 100000.0), ('positions', []), ('logs', []), ('login_msg', '')]:
    if key not in st.session_state:
        st.session_state[key] = val

# --- NSE PUBLIC OPTION CHAIN & SPOT FETCHER (NO LOGIN REQUIRED) ---
@st.cache_data(ttl=15)
def fetch_nse_public_data(expiry_ddmmmyy):
    """Bina broker login ke NSE India website se Nifty Spot, PCR aur Option LTP nikalta hai"""
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
        "Accept-Language": "en-US,en;q=0.9",
        "Accept-Encoding": "gzip, deflate, br"
    }
    try:
        session = requests.Session()
        session.get("https://www.nseindia.com", headers=headers, timeout=5)
        url = "https://www.nseindia.com/api/option-chain-indices?symbol=NIFTY"
        resp = session.get(url, headers=headers, timeout=8)
        if resp.status_code != 200:
            return None

        data = resp.json()
        records = data.get("records", {})
        spot = float(records.get("underlyingValue", 0.0))
        all_data = records.get("data", [])

        # Convert DDMMMYY (e.g. 16APR26) to NSE format (e.g. 16-Apr-2026)
        target_exp = None
        if len(expiry_ddmmmyy) == 7:
            dd = expiry_ddmmmyy[:2]
            mmm = expiry_ddmmmyy[2:5].capitalize()
            yyyy = "20" + expiry_ddmmmyy[5:]
            target_exp = f"{dd}-{mmm}-{yyyy}"

        ce_oi_total, pe_oi_total = 0, 0
        option_prices = {}  # key: (strike, 'CE'/'PE') -> ltp

        for row in all_data:
            exp_dt = row.get("expiryDate")
            if target_exp and exp_dt != target_exp:
                continue
            strike = int(row.get("strikePrice", 0))
            if "CE" in row:
                ce_oi_total += int(row["CE"].get("openInterest", 0))
                option_prices[(strike, "C")] = float(row["CE"].get("lastPrice", 0.0))
            if "PE" in row:
                pe_oi_total += int(row["PE"].get("openInterest", 0))
                option_prices[(strike, "P")] = float(row["PE"].get("lastPrice", 0.0))

        pcr = round(pe_oi_total / ce_oi_total, 2) if ce_oi_total > 0 else 1.0
        return {"spot": spot, "pcr": pcr, "prices": option_prices}
    except Exception:
        return None

# --- SIDEBAR: MODE, PE RATIO & OPTIONAL SHOONYA LOGIN ---
st.sidebar.header("1. Trading Mode")
mode = st.sidebar.radio(
    "Mode Chunein:",
    ["🟢 Virtual Trade (Bina Login - NSE Live)", "🟡 Virtual Trade (Shoonya API)", "🔴 Live Trade (Shoonya Real Money)"]
)

st.sidebar.metric("Virtual Wallet Balance", f"₹{st.session_state.v_bal:,.2f}")
if st.sidebar.button("Reset Virtual Wallet (₹1L)"):
    st.session_state.v_bal = 100000.0
    st.session_state.positions = []
    st.session_state.logs = []
    st.rerun()

st.sidebar.markdown("---")
st.sidebar.header("2. Market Filters")
nifty_pe = st.sidebar.number_input("Nifty PE Ratio", min_value=10.0, max_value=40.0, value=21.5, step=0.1)
use_vol_filter = st.sidebar.checkbox("Require High Volume (Shoonya Mode)", value=True)

st.sidebar.markdown("---")
st.sidebar.header("3. Shoonya Login (Sirf Live/Shoonya Mode ke liye)")
uid = st.sidebar.text_input("User ID (Bina _U ke)").strip()
pwd = st.sidebar.text_input("Password", type="password").strip()
totp_k = st.sidebar.text_input("TOTP Secret Key", type="password").strip()
vc = st.sidebar.text_input("Vendor Code (UserID_U)").strip()
akey = st.sidebar.text_input("API Key (Secret Code)", type="password").strip()

if st.sidebar.button("Login to Shoonya"):
    if not API_OK:
        st.session_state.login_msg = "❌ NorenRestApiPy library load nahi hui."
    elif not uid or not pwd or not totp_k or not vc or not akey:
        st.session_state.login_msg = "⚠️ Saare 5 boxes bharein!"
    else:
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

if st.session_state.login_msg:
    st.sidebar.info(st.session_state.login_msg)

# --- TOP DASHBOARD: EXPIRY & LIVE DATA ---
col_exp, col_btn = st.columns([2, 1])
with col_exp:
    expiry = st.text_input("Expiry Date (DDMMMYY)", value="16APR26").upper()
with col_btn:
    st.write("")
    st.write("")
    if st.button("🔄 Refresh Live Data & PCR", use_container_width=True):
        st.cache_data.clear()
        st.rerun()

nse_data = fetch_nse_public_data(expiry)
spot_p = nse_data["spot"] if nse_data else 0.0
pcr_v = nse_data["pcr"] if nse_data else 1.0
nse_prices = nse_data["prices"] if nse_data else {}

# Shoonya 5-min EMA/VWAP/Volume if logged in
ema3_v, ema9_v, vwap_v, c_vol, a_vol = spot_p, spot_p, spot_p, 0, 0
if st.session_state.api:
    try:
        api = st.session_state.api
        now_ts = int(time.time())
        start_ts = now_ts - (3 * 24 * 3600)
        tp = api.get_time_price_series(exchange='NSE', token='26000', starttime=start_ts, endtime=now_ts, interval=5)
        if tp and isinstance(tp, list) and len(tp) >= 10:
            closes = [float(x['intc']) for x in reversed(tp)]
            s = pd.Series(closes)
            ema3_v = round(s.ewm(span=3, adjust=False).mean().iloc[-1], 2)
            ema9_v = round(s.ewm(span=9, adjust=False).mean().iloc[-1], 2)
        fut_s = api.searchscrip(exchange='NFO', searchtext='NIFTY FUT')
        if fut_s and fut_s.get('values'):
            ftok = fut_s['values'][0]['token']
            vwap_v = float(api.get_quotes(exchange='NFO', token=ftok).get('ap', spot_p))
            ftp = api.get_time_price_series(exchange='NFO', token=ftok, starttime=start_ts, endtime=now_ts, interval=5)
            if ftp and len(ftp) >= 11:
                vols = [int(float(x.get('intv', 0))) for x in reversed(ftp)]
                c_vol, a_vol = vols[-1], int(sum(vols[-11:-1]) / 10)
    except Exception:
        pass

m1, m2, m3, m4, m5 = st.columns(5)
m1.metric("Nifty Spot (NSE)", f"{spot_p:,.2f}" if spot_p > 0 else "Fetching...")
m2.metric("3 vs 9 EMA (5m)", f"{ema3_v} / {ema9_v}")
m3.metric("Futures VWAP", f"{vwap_v:,.2f}")
m4.metric("NSE Live OI PCR", f"{pcr_v}", delta="Bull (>1.05)" if pcr_v > 1.05 else ("Bear (<0.85)" if pcr_v < 0.85 else "Neutral"))
m5.metric("Nifty PE Ratio", f"{nifty_pe}")

if nse_data:
    st.success(f"🟢 **NSE Public Feed Active:** Bina login ke Nifty Spot (`{spot_p}`) aur `{expiry}` Option Chain prices load ho gaye hain!")
else:
    st.warning("⚠️ NSE server se abhi data nahi mil paya (Cloud IP limit ke karan). Niche manual fallback price bhi kaam karega.")

st.markdown("---")

# --- STRATEGY ORDER SETUP ---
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

# Show live NSE strike prices if available
live_b_nse = nse_prices.get((buy_k, opt), 0.0)
live_s_nse = nse_prices.get((sell_k, opt), 0.0)

ct1, ct2 = st.columns(2)
target = ct1.number_input("Auto Target Profit (₹)", min_value=100, value=1500, step=100)
sl = ct2.number_input("Auto Stop-Loss (₹)", min_value=100, value=1000, step=100)

buy_sym = f"NIFTY{expiry}{opt}{buy_k}"
sell_sym = f"NIFTY{expiry}{opt}{sell_k}"
st.info(f"**Preview:** 1️⃣ BUY `{buy_sym}` (NSE LTP: ₹{live_b_nse}) ➡️ 2️⃣ SELL `{sell_sym}` (NSE LTP: ₹{live_s_nse}) | Qty: `{qty}`")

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
    if mode == "🟢 Virtual Trade (Bina Login - NSE Live)":
        b_price = live_b_nse if live_b_nse > 0 else 80.0
        s_price = live_s_nse if live_s_nse > 0 else 140.0
        if st.session_state.v_bal < margin:
            st.error("Virtual balance kam hai!")
        else:
            st.session_state.v_bal -= margin
            st.session_state.positions.append({
                "id": time.time(), "mode": mode, "strategy": strategy,
                "b_sym": buy_sym, "b_k": buy_k, "opt": opt, "b_tok": None, "b_in": b_price,
                "s_sym": sell_sym, "s_k": sell_k, "s_tok": None, "s_in": s_price,
                "qty": qty, "margin": margin, "target": target, "sl": sl, "status": "OPEN"
            })
            st.success(f"🟢 Virtual Spread Executed (NSE Feed)! Buy @ ₹{b_price} | Sell @ ₹{s_price}")
    else:
        api = st.session_state.api
        if not api:
            st.error("Is mode ke liye pehle sidebar se Shoonya login karein (ya upar 'Bina Login - NSE Live' mode chunein)!")
        else:
            b_ltp, b_tok = get_shoonya_ltp(api, buy_sym)
            s_ltp, s_tok = get_shoonya_ltp(api, sell_sym)
            if b_ltp == 0 or s_ltp == 0:
                st.error("Shoonya se strike ka price nahi mila.")
            elif mode == "🟡 Virtual Trade (Shoonya API)":
                if st.session_state.v_bal < margin:
                    st.error("Virtual balance kam hai!")
                else:
                    st.session_state.v_bal -= margin
                    st.session_state.positions.append({
                        "id": time.time(), "mode": mode, "strategy": strategy,
                        "b_sym": buy_sym, "b_k": buy_k, "opt": opt, "b_tok": b_tok, "b_in": b_ltp,
                        "s_sym": sell_sym, "s_k": sell_k, "s_tok": s_tok, "s_in": s_ltp,
                        "qty": qty, "margin": margin, "target": target, "sl": sl, "status": "OPEN"
                    })
                    st.success("🟡 Virtual Trade Executed (Shoonya Live)!")
            else:
                b_ord = api.place_order('B', 'M', 'NFO', buy_sym, qty, 0, 'MKT', 0, retention='DAY')
                if b_ord and b_ord.get('stat') == 'Ok':
                    time.sleep(1)
                    s_ord = api.place_order('S', 'M', 'NFO', sell_sym, qty, 0, 'MKT', 0, retention='DAY')
                    if s_ord and s_ord.get('stat') == 'Ok':
                        st.session_state.positions.append({
                            "id": time.time(), "mode": mode, "strategy": strategy,
                            "b_sym": buy_sym, "b_k": buy_k, "opt": opt, "b_tok": b_tok, "b_in": b_ltp,
                            "s_sym": sell_sym, "s_k": sell_k, "s_tok": s_tok, "s_in": s_ltp,
                            "qty": qty, "margin": margin, "target": target, "sl": sl, "status": "OPEN"
                        })
                        st.success("🔴 Live Real Money Spread Executed!")

# --- MONITOR & AUTO EXIT ---
st.markdown("---")
auto_mon = st.toggle("🔄 Auto Target/SL Monitor (5s)", value=True)
open_pos = [p for p in st.session_state.positions if p['status'] == 'OPEN']

for p in open_pos:
    if p['mode'] == "🟢 Virtual Trade (Bina Login - NSE Live)":
        cb = nse_prices.get((p['b_k'], p['opt']), p['b_in'])
        cs = nse_prices.get((p['s_k'], p['opt']), p['s_in'])
        if cb == 0: cb = p['b_in']
        if cs == 0: cs = p['s_in']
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
    time.sleep(5)
    st.rerun()

if st.session_state.logs:
    st.subheader("📜 Closed Trades")
    st.table(st.session_state.logs)
