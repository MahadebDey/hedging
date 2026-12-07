import streamlit as st
import time
import random
import os
import json
import pandas as pd
import yfinance as yf
from datetime import datetime, timedelta

st.set_page_config(page_title="Nifty Spread Pro (Dhan Cloud)", layout="wide")
st.title("⚡ Nifty Spread Executor (Dhan API + Live P&L + Permanent Record)")

# --- PERMANENT CLIENT ID ---
FIXED_CLIENT_ID = "1101101919"
HISTORY_FILE = "trade_history.csv"
CONFIG_FILE = "dhan_token_cache.json"

try:
    from dhanhq import dhanhq
    try:
        from dhanhq import DhanContext
        DHAN_V2 = True
    except ImportError:
        DHAN_V2 = False
    DHAN_OK = True
except Exception as e:
    DHAN_OK = False
    DHAN_V2 = False
    st.error(f"Dhan Library Error: {e}")

def create_dhan_client(client_id, access_token):
    if DHAN_V2:
        ctx = DhanContext(str(client_id).strip(), str(access_token).strip())
        return dhanhq(ctx)
    return dhanhq(str(client_id).strip(), str(access_token).strip())

# --- PERSISTENT 24H TOKEN STORAGE ---
def load_saved_token():
    if os.path.exists(CONFIG_FILE):
        try:
            with open(CONFIG_FILE, "r") as f:
                return json.load(f)
        except Exception:
            pass
    return {"access_token": "", "saved_at": 0}

def save_token_24h(access_token, saved_at=None):
    if saved_at is None:
        saved_at = time.time()
    with open(CONFIG_FILE, "w") as f:
        json.dump({"access_token": str(access_token).strip(), "saved_at": saved_at}, f)

# --- PERSISTENT TRADE HISTORY ---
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

# Session States
for key, val in [
    ('dhan', None),
    ('v_bal', 100000.0),
    ('positions', []),
    ('login_msg', ''),
    ('last_alert', None)
]:
    if key not in st.session_state:
        st.session_state[key] = val

# --- AUTO-RECONNECT WITHIN 24 HOURS ---
tok_data = load_saved_token()
saved_tok = tok_data.get("access_token", "")
saved_ts = float(tok_data.get("saved_at", 0))
elapsed_sec = time.time() - saved_ts
remaining_sec = max(0, (24 * 3600) - elapsed_sec)

if st.session_state.dhan is None and DHAN_OK and saved_tok and remaining_sec > 0:
    try:
        dc_auto = create_dhan_client(FIXED_CLIENT_ID, saved_tok)
        funds_auto = dc_auto.get_fund_limits()
        if funds_auto and funds_auto.get("status") == "success":
            avail_bal = funds_auto.get("data", {}).get("availabelBalance", 0.0)
            st.session_state.dhan = dc_auto
            hrs_left = int(remaining_sec // 3600)
            mins_left = int((remaining_sec % 3600) // 60)
            st.session_state.login_msg = f"✅ Auto-Connected! Margin: ₹{float(avail_bal):,.2f} (Valid: {hrs_left}h {mins_left}m)"
    except Exception:
        pass

# --- DHAN SCRIP MASTER LOADER ---
@st.cache_data(ttl=3600)
def load_dhan_nifty_options():
    url = "https://images.dhan.co/api-data/api-scrip-master.csv"
    try:
        use_cols = [
            "SEM_EXM_EXCH_ID", "SEM_SMST_SECURITY_ID",
            "SEM_INSTRUMENT_NAME", "SEM_TRADING_SYMBOL",
            "SEM_EXPIRY_DATE", "SEM_STRIKE_PRICE", "SEM_OPTION_TYPE"
        ]
        df = pd.read_csv(url, usecols=use_cols, low_memory=False)
        nifty_opt = df[
            (df["SEM_EXM_EXCH_ID"] == "NSE") &
            (df["SEM_INSTRUMENT_NAME"] == "OPTIDX") &
            (df["SEM_TRADING_SYMBOL"].str.startswith("NIFTY-", na=False))
        ].copy()
        nifty_opt["EXP_DDMMMYY"] = pd.to_datetime(nifty_opt["SEM_EXPIRY_DATE"]).dt.strftime("%d%b%y").str.upper()
        nifty_opt["STRIKE_INT"] = nifty_opt["SEM_STRIKE_PRICE"].astype(float).astype(int)
        return nifty_opt
    except Exception:
        return pd.DataFrame()

def get_dhan_security_id(df_scrip, exp_ddmmmyy, strike_int, opt_type):
    if df_scrip.empty:
        return None, ""
    sub = df_scrip[
        (df_scrip["EXP_DDMMMYY"] == exp_ddmmmyy) &
        (df_scrip["STRIKE_INT"] == int(strike_int)) &
        (df_scrip["SEM_OPTION_TYPE"] == opt_type)
    ]
    if not sub.empty:
        row = sub.iloc[0]
        return int(row["SEM_SMST_SECURITY_ID"]), str(row["SEM_TRADING_SYMBOL"])
    return None, ""

def get_dhan_option_ltp(dhan_client, sec_id):
    try:
        res = dhan_client.ltp_data(securities={"NSE_FNO": [int(sec_id)]})
        if res and res.get("status") == "success":
            data = res.get("data", {}).get("data", {}).get("NSE_FNO", {})
            item = data.get(str(sec_id)) or data.get(int(sec_id))
            if item and "last_price" in item:
                return float(item["last_price"])
    except Exception:
        pass
    return 0.0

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
    return 25845.0, 25845.0, 25845.0

# --- SIDEBAR ---
st.sidebar.header("1. Trading Mode")
mode = st.sidebar.radio(
    "Mode Chunein:",
    ["🟢 Virtual Trade (Bina Login)", "🟡 Virtual Trade (Dhan Live Price)", "🔴 Main Live Trade (Dhan Real Money)"]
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
st.sidebar.header("3. Dhan API Login (24h Auto-Save)")
st.sidebar.info(f"🆔 **Fixed Client ID:** `{FIXED_CLIENT_ID}`")

dhan_token = st.sidebar.text_input(
    "Dhan Access Token (24h Valid)",
    value=saved_tok if remaining_sec > 0 else "",
    type="password"
).strip()

if remaining_sec > 0 and saved_tok:
    hrs_l = int(remaining_sec // 3600)
    mins_l = int((remaining_sec % 3600) // 60)
    st.sidebar.caption(f"⏳ Saved Token Validity: **{hrs_l} hr {mins_l} min** bachi hai")
else:
    st.sidebar.caption("⚠️ Naya Access Token daal kar Connect karein (24 ghante tak save rahega).")

if st.sidebar.button("Connect & Save for 24 Hours", type="primary"):
    if not DHAN_OK:
        st.session_state.login_msg = "❌ dhanhq library load nahi hui."
    elif not dhan_token:
        st.session_state.login_msg = "⚠️ Dhan Access Token paste karein!"
    else:
        try:
            dhan_client = create_dhan_client(FIXED_CLIENT_ID, dhan_token)
            funds = dhan_client.get_fund_limits()
            if funds and funds.get("status") == "success":
                avail_bal = funds.get("data", {}).get("availabelBalance", 0.0)
                st.session_state.dhan = dhan_client
                save_token_24h(dhan_token, time.time())
                st.session_state.login_msg = f"✅ Dhan Connected & Saved (24h)! Margin: ₹{float(avail_bal):,.2f}"
                st.rerun()
            else:
                save_token_24h("", 0)
                err_detail = funds.get("remarks", funds) if isinstance(funds, dict) else str(funds)
                st.session_state.login_msg = f"❌ Dhan Reject: {err_detail}"
        except Exception as e:
            save_token_24h("", 0)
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

# --- FETCH LIVE SPOT & SCRIP MASTER ---
spot_p, ema3_v, ema9_v = fetch_yahoo_nifty_5m()
df_scrip = load_dhan_nifty_options()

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

if ema3_v > ema9_v and manual_pcr >= 1.0:
    st.success("🟢 **SIGNAL:** 3 EMA > 9 EMA + Bullish PCR ➡️ **Bull Put Spread (PE)**")
elif ema3_v < ema9_v and manual_pcr <= 0.90:
    st.error("🔴 **SIGNAL:** 3 EMA < 9 EMA + Bearish PCR ➡️ **Bear Call Spread (CE)**")
else:
    st.info("🟡 **SIGNAL:** Mixed / Neutral — Confirmation ka intezar karein.")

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
    opt_code = "PE"
    buy_k = c4.number_input("1️⃣ BUY Hedge Strike (Lower PE)", value=atm_strike - 300, step=50)
    sell_k = c5.number_input("2️⃣ SELL Main Strike (Higher PE)", value=atm_strike - 100, step=50)
else:
    opt_code = "CE"
    buy_k = c4.number_input("1️⃣ BUY Hedge Strike (Higher CE)", value=atm_strike + 300, step=50)
    sell_k = c5.number_input("2️⃣ SELL Main Strike (Lower CE)", value=atm_strike + 100, step=50)

b_sec_id, b_dhan_sym = get_dhan_security_id(df_scrip, expiry, buy_k, opt_code)
s_sec_id, s_dhan_sym = get_dhan_security_id(df_scrip, expiry, sell_k, opt_code)

buy_sym_disp = b_dhan_sym if b_dhan_sym else f"NIFTY{expiry}{opt_code}{buy_k}"
sell_sym_disp = s_dhan_sym if s_dhan_sym else f"NIFTY{expiry}{opt_code}{sell_k}"

if mode == "🟢 Virtual Trade (Bina Login)":
    cp1, cp2 = st.columns(2)
    b_entry_val = cp1.number_input("Buy Strike Option Price (₹)", min_value=1.0, value=65.0, step=1.0)
    s_entry_val = cp2.number_input("Sell Strike Option Price (₹)", min_value=1.0, value=120.0, step=1.0)

ct1, ct2 = st.columns(2)
target = ct1.number_input("Auto Target Profit (₹)", min_value=100, value=1500, step=100)
sl = ct2.number_input("Auto Stop-Loss (₹)", min_value=100, value=1000, step=100)

st.info(
    f"**Final Order:** 1️⃣ BUY `{buy_sym_disp}` (ID: `{b_sec_id}`) ➡️ "
    f"2️⃣ SELL `{sell_sym_disp}` (ID: `{s_sec_id}`) | Qty: `{qty}` | Target: `+₹{target}` | SL: `-₹{sl}`"
)

strike_diff_ok = abs(sell_k - spot_p) <= 1000 and abs(buy_k - spot_p) <= 1200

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
                    "b_sym": buy_sym_disp, "b_id": None, "b_in": b_entry_val, "b_curr": b_entry_val,
                    "s_sym": sell_sym_disp, "s_id": None, "s_in": s_entry_val, "s_curr": s_entry_val,
                    "qty": qty, "margin": margin, "target": target, "sl": sl, "status": "OPEN"
                })
                st.rerun()
        else:
            dhan_client = st.session_state.dhan
            if not dhan_client:
                st.error("Pehle sidebar se Dhan Access Token daal kar Connect karein!")
            elif not b_sec_id or not s_sec_id:
                st.error(f"Dhan Scrip Master mein `{expiry}` ke strikes nahi mile. Expiry date check karein.")
            else:
                b_ltp = get_dhan_option_ltp(dhan_client, b_sec_id)
                s_ltp = get_dhan_option_ltp(dhan_client, s_sec_id)
                if b_ltp == 0 or s_ltp == 0:
                    st.error("Dhan se Option LTP nahi mila (Check karein ki Dhan Data API active hai ya market khula hai).")
                elif mode == "🟡 Virtual Trade (Dhan Live Price)":
                    if st.session_state.v_bal < margin:
                        st.error("Virtual balance kam hai!")
                    else:
                        st.session_state.v_bal -= margin
                        st.session_state.positions.append({
                            "id": time.time(), "entry_time": entry_time, "trade_type": trade_type,
                            "mode": mode, "strategy": strategy,
                            "b_sym": buy_sym_disp, "b_id": b_sec_id, "b_in": b_ltp, "b_curr": b_ltp,
                            "s_sym": sell_sym_disp, "s_id": s_sec_id, "s_in": s_ltp, "s_curr": s_ltp,
                            "qty": qty, "margin": margin, "target": target, "sl": sl, "status": "OPEN"
                        })
                        st.rerun()
                else:
                    b_ord = dhan_client.place_order(
                        security_id=str(b_sec_id),
                        exchange_segment=dhan_client.NSE_FNO,
                        transaction_type=dhan_client.BUY,
                        quantity=int(qty),
                        order_type=dhan_client.MARKET,
                        product_type=dhan_client.MARGIN,
                        price=0
                    )
                    if b_ord and b_ord.get("status") == "success":
                        time.sleep(1)
                        s_ord = dhan_client.place_order(
                            security_id=str(s_sec_id),
                            exchange_segment=dhan_client.NSE_FNO,
                            transaction_type=dhan_client.SELL,
                            quantity=int(qty),
                            order_type=dhan_client.MARKET,
                            product_type=dhan_client.MARGIN,
                            price=0
                        )
                        if s_ord and s_ord.get("status") == "success":
                            st.session_state.positions.append({
                                "id": time.time(), "entry_time": entry_time, "trade_type": trade_type,
                                "mode": mode, "strategy": strategy,
                                "b_sym": buy_sym_disp, "b_id": b_sec_id, "b_in": b_ltp, "b_curr": b_ltp,
                                "s_sym": sell_sym_disp, "s_id": s_sec_id, "s_in": s_ltp, "s_curr": s_ltp,
                                "qty": qty, "margin": margin, "target": target, "sl": sl, "status": "OPEN"
                            })
                            st.rerun()
                        else:
                            st.error(f"❌ Sell Leg Fail hua (Dhan app check karein): {s_ord}")
                    else:
                        st.error(f"❌ Buy Hedge Order Reject hua: {b_ord}")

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
        dhan_client = st.session_state.dhan
        cb = get_dhan_option_ltp(dhan_client, p['b_id']) if dhan_client else p['b_in']
        cs = get_dhan_option_ltp(dhan_client, p['s_id']) if dhan_client else p['s_in']
        if cb == 0: cb = p['b_in']
        if cs == 0: cs = p['s_in']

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

        if p['mode'] == "🔴 Main Live Trade (Dhan Real Money)" and st.session_state.dhan:
            dc = st.session_state.dhan
            dc.place_order(str(p['s_id']), dc.NSE_FNO, dc.BUY, int(p['qty']), dc.MARKET, dc.MARGIN, 0)
            time.sleep(0.5)
            dc.place_order(str(p['b_id']), dc.NSE_FNO, dc.SELL, int(p['qty']), dc.MARKET, dc.MARGIN, 0)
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
