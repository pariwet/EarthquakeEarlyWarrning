"""
EWS Lab: จำลองระบบเตือนภัยแผ่นดินไหวล่วงหน้า (เมียนมา -> กรุงเทพฯ)
รัน:  streamlit run app.py
"""
import json
import math
import os
import threading
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import altair as alt
import pandas as pd
import pydeck as pdk
import streamlit as st

st.set_page_config(page_title="EWS Lab · เตือนแผ่นดินไหว", page_icon="🌏", layout="wide")

# ----------------------------------------------------------------------------
# ค่าคงที่ / ไฟล์เก็บข้อมูลร่วมกัน (ทุกกลุ่มใช้ไฟล์เดียวกัน)
# ----------------------------------------------------------------------------
DATA_DIR = os.path.dirname(os.path.abspath(__file__))
SCENARIO_FILE = os.path.join(DATA_DIR, "scenario.json")
RESULTS_FILE = os.path.join(DATA_DIR, "results.json")
TZ = ZoneInfo("Asia/Bangkok")
_LOCK = threading.Lock()

DEFAULT_SCENARIO = {
    "event_name": "แผ่นดินไหวใหญ่ภาคกลางเมียนมา (สถานการณ์จำลอง)",
    "magnitude": 7.7,
    "epi_lat": 22.013,
    "epi_lon": 95.922,
    "depth_km": 10.0,
    "vp": 6.0,              # km/s
    "vs": 3.5,              # km/s
    "target_name": "กรุงเทพมหานคร",
    "target_lat": 13.7563,
    "target_lon": 100.5018,
    "telemetry_delay": 1.0,  # วินาที ส่งข้อมูลจากสถานีเข้าศูนย์
    "sms_latency": 30.0,     # วินาที จากกดส่ง -> ถึงมือประชาชน
    "cb_latency": 8.0,
    "min_proc_delay": 1.0,   # เวลาประมวลผลขั้นต่ำ (วินาที)
    "max_stations": 8,
    "locked": False,
}

# ตำแหน่งสถานีที่เลือกได้ (พิกัดโดยประมาณ ใช้เพื่อการเรียนการสอนเท่านั้น)
CANDIDATES = [
    ("มัณฑะเลย์ (เมียนมา)", 21.975, 96.083),
    ("เมกติลา (เมียนมา)", 20.877, 95.859),
    ("มองยวา (เมียนมา)", 22.109, 95.135),
    ("เนปยีดอ (เมียนมา)", 19.763, 96.078),
    ("ตองอู (เมียนมา)", 18.943, 96.435),
    ("เชียงตุง (เมียนมา)", 21.292, 99.596),
    ("ท่าขี้เหล็ก (เมียนมา)", 20.447, 99.880),
    ("เมียวดี (เมียนมา)", 16.690, 98.510),
    ("มะละแหม่ง (เมียนมา)", 16.491, 97.628),
    ("ย่างกุ้ง (เมียนมา)", 16.841, 96.173),
    ("ทวาย (เมียนมา)", 14.080, 98.200),
    ("เชียงราย", 19.910, 99.830),
    ("เชียงใหม่", 18.788, 98.985),
    ("แม่ฮ่องสอน", 19.301, 97.968),
    ("น่าน", 18.783, 100.779),
    ("ลำปาง", 18.288, 99.490),
    ("แม่สอด (ตาก)", 16.714, 98.574),
    ("กำแพงเพชร", 16.482, 99.523),
    ("พิษณุโลก", 16.821, 100.266),
    ("นครสวรรค์", 15.700, 100.137),
    ("สังขละบุรี (กาญจนบุรี)", 15.143, 98.474),
    ("กาญจนบุรี", 14.020, 99.532),
    ("ประจวบคีรีขันธ์", 11.812, 99.797),
    ("ระนอง", 9.965, 98.638),
]
CAND_DF = pd.DataFrame(CANDIDATES, columns=["name", "lat", "lon"])

# น้ำหนักคะแนน (รวม 100) ปรับได้ที่นี่
W_LEAD, W_CONFIRM, W_CHANNEL, W_EFF = 70, 14, 6, 10
CHANNEL_REACH = {"SMS": 3, "Cell Broadcast": 5, "SMS + Cell Broadcast": 6}


# ----------------------------------------------------------------------------
# ฟังก์ชันเก็บข้อมูล
# ----------------------------------------------------------------------------
def _load(path, default):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def _save(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def load_scenario():
    sc = dict(DEFAULT_SCENARIO)
    sc.update(_load(SCENARIO_FILE, {}))
    return sc


def load_results():
    return _load(RESULTS_FILE, [])


def add_result(rec):
    with _LOCK:
        rows = load_results()
        rows.append(rec)
        _save(RESULTS_FILE, rows)


def admin_password():
    try:
        pw = st.secrets.get("ADMIN_PASSWORD")
    except Exception:
        pw = None
    return pw or os.environ.get("ADMIN_PASSWORD") or "admin"


# ----------------------------------------------------------------------------
# ฟิสิกส์ + การจำลอง
# ----------------------------------------------------------------------------
def haversine_km(lat1, lon1, lat2, lon2):
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi = p2 - p1
    dl = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def hypo_km(lat, lon, sc):
    d = haversine_km(sc["epi_lat"], sc["epi_lon"], lat, lon)
    return math.sqrt(d * d + sc["depth_km"] ** 2)


def fmt_t(sec):
    if sec is None:
        return "-"
    sec = float(sec)
    sign = "-" if sec < 0 else ""
    sec = abs(sec)
    m, s = divmod(sec, 60)
    return f"{sign}{int(m)} นาที {s:04.1f} วินาที" if m >= 1 else f"{sign}{s:.1f} วินาที"


def benchmark_lead(sc):
    """เวลาเตือนล่วงหน้าที่ดีที่สุดในเชิงทฤษฎี: สถานีที่ใกล้ที่สุด ไม่มีความหน่วงใดๆ"""
    best_p = min(hypo_km(r.lat, r.lon, sc) / sc["vp"] for r in CAND_DF.itertuples())
    s_target = hypo_km(sc["target_lat"], sc["target_lon"], sc) / sc["vs"]
    return max(s_target - best_p, 1.0)


def simulate(stations: pd.DataFrame, params: dict, sc: dict):
    df = stations.copy()
    df["dist_km"] = [hypo_km(a, b, sc) for a, b in zip(df.lat, df.lon)]
    df["t_p"] = df.dist_km / sc["vp"]
    df["t_s"] = df.dist_km / sc["vs"]
    base = df.t_p if params["wave"] == "P" else df.t_s
    df["t_trigger"] = base + sc["telemetry_delay"]
    df = df.sort_values("t_trigger").reset_index(drop=True)

    d_t = hypo_km(sc["target_lat"], sc["target_lon"], sc)
    p_target, s_target = d_t / sc["vp"], d_t / sc["vs"]

    k = params["min_confirm"]
    res = {"p_target": p_target, "s_target": s_target, "stations": df,
           "alert": False, "k": k}
    if len(df) < k or len(df) == 0:
        return res

    lat_map = {"SMS": sc["sms_latency"], "Cell Broadcast": sc["cb_latency"]}
    latency = (min(lat_map.values()) if params["channel"] == "SMS + Cell Broadcast"
               else lat_map[params["channel"]])
    t_confirm = float(df.t_trigger.iloc[k - 1])
    t_send = t_confirm + params["proc_delay"]
    t_recv = t_send + latency
    lead = s_target - t_recv

    df["triggered_at_send"] = df.t_trigger <= t_send
    n_send = int(df.triggered_at_send.sum())

    # คะแนน
    ref = benchmark_lead(sc)
    sc_lead = W_LEAD * max(0.0, min(lead / ref, 1.0))
    sc_conf = W_CONFIRM * min(k, 3) / 3
    sc_chan = CHANNEL_REACH[params["channel"]]
    n = len(df)
    mx = max(sc["max_stations"], 2)
    sc_eff = W_EFF * max(0.0, 1 - (n - 1) / (mx - 1))
    total = sc_lead + sc_conf + sc_chan + sc_eff

    res.update(alert=True, latency=latency, t_confirm=t_confirm, t_send=t_send,
               t_recv=t_recv, lead=lead, n_send=n_send, ref=ref,
               sc_lead=sc_lead, sc_conf=sc_conf, sc_chan=sc_chan, sc_eff=sc_eff,
               total=total, stations=df)
    return res


def alert_text(group, res, params, sc, origin):
    if not res["alert"]:
        return "ไม่มีการส่งข้อความเตือน: จำนวนสถานีไม่พอตามเงื่อนไขการยืนยัน"
    df = res["stations"]
    first = df[df.triggered_at_send]
    names = ", ".join(first.name.head(4))
    if len(first) > 4:
        names += f" และอีก {len(first) - 4} สถานี"
    t_send = (origin + timedelta(seconds=res["t_send"])).strftime("%H:%M:%S")
    lead = res["lead"]
    if lead > 0:
        body = (f"คาดว่าแรงสั่นไหวรุนแรงจะถึง{sc['target_name']}ในอีกประมาณ "
                f"{lead:.0f} วินาที ให้หยุดทำกิจกรรม ถอยห่างกระจกและของตกหล่น "
                f"หมอบ ป้องกันศีรษะ และกำบังใต้โต๊ะที่แข็งแรง")
    else:
        body = (f"แรงสั่นไหวถึง{sc['target_name']}แล้วก่อนข้อความนี้ถึงมือประชาชน "
                f"({abs(lead):.0f} วินาทีที่แล้ว)")
    return (f"🚨 แจ้งเตือนแผ่นดินไหว M{sc['magnitude']} จาก{sc['event_name']}\n"
            f"เวลาส่ง {t_send} น. (ช่องทาง: {params['channel']})\n"
            f"ตรวจพบคลื่น {params['wave']} จาก {len(first)} สถานี: {names}\n"
            f"{body}")


# ----------------------------------------------------------------------------
# แผนที่ + Timeline
# ----------------------------------------------------------------------------
def make_map(res, sc, t):
    st_df = res["stations"].copy()
    st_df["status"] = [("ตรวจจับแล้ว" if (res["alert"] and ts <= t) or (not res["alert"] and ts <= t)
                        else "ยังไม่ตรวจจับ") for ts in st_df.t_trigger]
    st_df["color"] = st_df.status.map({"ตรวจจับแล้ว": [46, 160, 90, 230],
                                        "ยังไม่ตรวจจับ": [120, 130, 150, 200]})
    st_df["tip"] = st_df.name + " · trigger " + st_df.t_trigger.round(1).astype(str) + " วินาที"

    def surf_r(v):
        return math.sqrt(max((v * t) ** 2 - sc["depth_km"] ** 2, 0)) * 1000

    rings = pd.DataFrame([
        {"lat": sc["epi_lat"], "lon": sc["epi_lon"], "r": surf_r(sc["vp"]), "color": [28, 124, 140], "tip": "ปลายคลื่น P"},
        {"lat": sc["epi_lat"], "lon": sc["epi_lon"], "r": surf_r(sc["vs"]), "color": [201, 66, 66], "tip": "ปลายคลื่น S"},
    ])
    pts = pd.DataFrame([
        {"lat": sc["epi_lat"], "lon": sc["epi_lon"], "color": [201, 66, 66, 255], "tip": "ศูนย์กลางแผ่นดินไหว"},
        {"lat": sc["target_lat"], "lon": sc["target_lon"], "color": [20, 38, 58, 255], "tip": sc["target_name"]},
    ])
    layers = [
        pdk.Layer("ScatterplotLayer", rings, get_position=["lon", "lat"], get_radius="r",
                  stroked=True, filled=False, get_line_color="color", line_width_min_pixels=3, pickable=True),
        pdk.Layer("ScatterplotLayer", st_df, get_position=["lon", "lat"], get_fill_color="color",
                  get_radius=14000, radius_min_pixels=6, pickable=True),
        pdk.Layer("ScatterplotLayer", pts, get_position=["lon", "lat"], get_fill_color="color",
                  get_radius=25000, radius_min_pixels=9, pickable=True),
    ]
    view = pdk.ViewState(latitude=(sc["epi_lat"] + sc["target_lat"]) / 2,
                         longitude=(sc["epi_lon"] + sc["target_lon"]) / 2, zoom=4.6)
    return pdk.Deck(layers=layers, initial_view_state=view, tooltip={"text": "{tip}"})


def make_timeline(res):
    ev = [("P ถึงกรุงเทพฯ", res["p_target"], "#1C7C8C"),
          ("S ถึงกรุงเทพฯ", res["s_target"], "#C94242")]
    if res["alert"]:
        ev += [("ยืนยันครบ", res["t_confirm"], "#5B6C8F"),
               ("กดส่งเตือน", res["t_send"], "#E8912D"),
               ("ข้อความถึงมือคน", res["t_recv"], "#3E8E5A")]
    d = pd.DataFrame(ev, columns=["event", "t", "color"])
    base = alt.Chart(d).encode(
        x=alt.X("t:Q", title="วินาทีหลังเกิดแผ่นดินไหว"),
        color=alt.Color("color:N", scale=None))
    pts = base.mark_point(size=220, filled=True).encode(y=alt.value(60))
    txt = base.mark_text(angle=300, align="left", dx=6, dy=-6, fontSize=13).encode(
        y=alt.value(48), text="event:N")
    return (pts + txt).properties(height=130)


# ----------------------------------------------------------------------------
# หน้าที่ 1: กลุ่มตั้งค่าและจำลอง
# ----------------------------------------------------------------------------
def page_group(sc):
    st.title("🌏 ตั้งค่าระบบเตือนภัยของกลุ่มคุณ")
    st.caption(f"สถานการณ์: {sc['event_name']} · M{sc['magnitude']} · "
               f"พิกัด {sc['epi_lat']:.2f}°N {sc['epi_lon']:.2f}°E ลึก {sc['depth_km']:.0f} กม. · "
               f"Vp {sc['vp']} / Vs {sc['vs']} กม./วินาที · ปลายทาง: {sc['target_name']}")

    if "origin" not in st.session_state:
        st.session_state.origin = datetime.now(TZ)

    left, right = st.columns([1, 1.25], gap="large")
    with left:
        group = st.text_input("ชื่อกลุ่ม", placeholder="เช่น กลุ่ม 3 - ทีมสายฟ้า")
        picked = st.multiselect("เลือกสถานีตรวจวัด (ตำแหน่งสมมติ)", CAND_DF.name.tolist(),
                                default=["มัณฑะเลย์ (เมียนมา)", "เชียงใหม่", "แม่สอด (ตาก)"])
        with st.expander("เพิ่มสถานีตำแหน่งอื่นเอง (ละติจูด/ลองจิจูด)"):
            custom = st.data_editor(
                pd.DataFrame({"name": pd.Series(dtype=str), "lat": pd.Series(dtype=float),
                              "lon": pd.Series(dtype=float)}),
                num_rows="dynamic", use_container_width=True, key="custom")
        st_df = CAND_DF[CAND_DF.name.isin(picked)][["name", "lat", "lon"]]
        c = custom.dropna(subset=["lat", "lon"]).copy() if len(custom) else custom
        if len(c):
            c["name"] = c["name"].fillna("สถานีเพิ่มเอง").replace("", "สถานีเพิ่มเอง")
            c = c[(c.lat.between(-90, 90)) & (c.lon.between(-180, 180))]
            st_df = pd.concat([st_df, c[["name", "lat", "lon"]]], ignore_index=True)
        st_df = st_df.reset_index(drop=True)
        n = len(st_df)
        over = n > sc["max_stations"]
        st.markdown(f"**จำนวนสถานีที่เลือก: {n} / {sc['max_stations']}**")
        if over:
            st.error(f"เกินงบประมาณ: ติดตั้งได้สูงสุด {sc['max_stations']} สถานี")

        wave = st.radio("สถานีเริ่มส่งสัญญาณเมื่อตรวจจับคลื่น", ["P", "S"], horizontal=True,
                        help="P มาถึงเร็วกว่า แต่แรงสั่นไหวเบากว่า จึงเสี่ยงเตือนผิดมากกว่า S")
        k = st.slider("ต้องมีกี่สถานีตรวจจับก่อนจึงยืนยันและส่งเตือน", 1, max(n, 1), min(2, max(n, 1)),
                      help="ยืนยันหลายสถานีลดการเตือนผิด แต่เสียเวลารอ")
        proc = st.slider("เวลาประมวลผลและอนุมัติก่อนกดส่ง (วินาที)", float(sc["min_proc_delay"]), 120.0,
                         float(max(sc["min_proc_delay"], 5.0)), 0.5)
        channel = st.radio("ช่องทางส่งข้อความถึงประชาชน", list(CHANNEL_REACH), horizontal=True)
        st.caption(f"ความหน่วงที่ตั้งไว้: SMS {sc['sms_latency']:.0f} วินาที · "
                   f"Cell Broadcast {sc['cb_latency']:.0f} วินาที · ส่งข้อมูลสถานี {sc['telemetry_delay']:.0f} วินาที")
        if st.button("ตั้งเวลาเกิดเหตุเป็นตอนนี้"):
            st.session_state.origin = datetime.now(TZ)

    params = {"wave": wave, "min_confirm": k, "proc_delay": proc, "channel": channel}
    if n == 0:
        right.info("เลือกสถานีอย่างน้อย 1 แห่งเพื่อเริ่มจำลอง")
        return
    res = simulate(st_df, params, sc)
    origin = st.session_state.origin

    with right:
        st.subheader("ผลการจำลอง")
        st.caption(f"เวลาเกิดเหตุ: {origin.strftime('%d/%m/%Y %H:%M:%S')} น.")
        if not res["alert"]:
            st.error("สถานีไม่พอตามเงื่อนไขยืนยัน จึงไม่มีการส่งเตือนไปกรุงเทพฯ")
        else:
            m = st.columns(3)
            m[0].metric("สถานีที่ตรวจจับก่อนส่ง", f"{res['n_send']} / {n}")
            m[1].metric("กดส่งเตือนที่", fmt_t(res["t_send"]))
            m[2].metric("ข้อความถึงมือคนที่", fmt_t(res["t_recv"]))
            m = st.columns(3)
            m[0].metric("S ถึงกรุงเทพฯที่", fmt_t(res["s_target"]))
            lead = res["lead"]
            m[1].metric("เตือนล่วงหน้า", fmt_t(lead), delta="ทัน" if lead > 0 else "ไม่ทัน",
                        delta_color="normal" if lead > 0 else "inverse")
            m[2].metric("คะแนนรวม", f"{res['total']:.1f} / 100")
        st.text_area("ข้อความเตือนที่ประชาชนจะได้รับ", alert_text(group or "กลุ่ม", res, params, sc, origin),
                     height=170, disabled=True)

    tab1, tab2, tab3 = st.tabs(["🗺️ แผนที่คลื่น", "⏱️ เส้นเวลา", "📋 สถานีและคะแนน"])
    with tab1:
        tmax = int(res["s_target"] + 30)
        t = st.slider("ดูตำแหน่งคลื่น ณ เวลา (วินาทีหลังเกิดเหตุ)", 0, tmax, min(60, tmax))
        st.pydeck_chart(make_map(res, sc, t), use_container_width=True)
        st.caption("วงสีเขียวน้ำเงิน = คลื่น P · วงสีแดง = คลื่น S · จุดเขียว = สถานีที่ตรวจจับแล้ว ณ เวลานั้น")
    with tab2:
        st.altair_chart(make_timeline(res), use_container_width=True)
    with tab3:
        show = res["stations"].rename(columns={
            "name": "สถานี", "dist_km": "ระยะ (กม.)", "t_p": "P ถึง (วินาที)", "t_s": "S ถึง (วินาที)",
            "t_trigger": "สถานีส่งสัญญาณ (วินาที)"})
        cols = ["สถานี", "ระยะ (กม.)", "P ถึง (วินาที)", "S ถึง (วินาที)", "สถานีส่งสัญญาณ (วินาที)"]
        if res["alert"]:
            show["ตรวจจับก่อนส่งเตือน"] = res["stations"].triggered_at_send.map({True: "✅", False: "—"})
            cols.append("ตรวจจับก่อนส่งเตือน")
        st.dataframe(show[cols].round(1), use_container_width=True, hide_index=True)
        if res["alert"]:
            st.markdown("**การคิดคะแนน**")
            sb = pd.DataFrame({
                "หมวด": [f"เวลาเตือนล่วงหน้า (เทียบค่าสูงสุดทางทฤษฎี {res['ref']:.0f} วินาที)",
                         "ยืนยันหลายสถานี (ลดเตือนผิด)", "การเข้าถึงของช่องทาง", "ประหยัดสถานี"],
                "ได้": [res["sc_lead"], res["sc_conf"], res["sc_chan"], res["sc_eff"]],
                "เต็ม": [W_LEAD, W_CONFIRM, W_CHANNEL, W_EFF]}).round(1)
            st.dataframe(sb, use_container_width=True, hide_index=True)

    st.divider()
    locked = sc.get("locked", False)
    if locked:
        st.warning("ผู้สอนปิดรับผลแล้ว")
    attempts = sum(1 for r in load_results() if r["group"] == (group or "").strip())
    if st.button("📤 ส่งผลเข้า Dashboard", type="primary",
                 disabled=(not group.strip()) or over or (not res["alert"]) or locked):
        add_result({
            "group": group.strip(), "ts": datetime.now(TZ).isoformat(timespec="seconds"),
            "n_stations": n, "stations": ", ".join(res["stations"].name),
            "wave": wave, "min_confirm": k, "proc_delay": proc, "channel": channel,
            "t_send": round(res["t_send"], 2), "t_recv": round(res["t_recv"], 2),
            "lead": round(res["lead"], 2), "n_send": res["n_send"],
            "sc_lead": round(res["sc_lead"], 2), "sc_conf": round(res["sc_conf"], 2),
            "sc_chan": round(res["sc_chan"], 2), "sc_eff": round(res["sc_eff"], 2),
            "total": round(res["total"], 2)})
        st.success(f"ส่งผลของ {group.strip()} แล้ว (ครั้งที่ {attempts + 1}) ดูอันดับที่หน้า Dashboard")
    if not group.strip():
        st.caption("ใส่ชื่อกลุ่มก่อนจึงจะส่งผลได้")


# ----------------------------------------------------------------------------
# หน้าที่ 2: Dashboard
# ----------------------------------------------------------------------------
def dash_body(sc):
    rows = load_results()
    if not rows:
        st.info("ยังไม่มีกลุ่มส่งผล")
        return
    df = pd.DataFrame(rows)
    attempts = df.groupby("group").size().rename("ครั้งที่ส่ง")
    best = df.sort_values("total", ascending=False).groupby("group").head(1).set_index("group")
    best = best.join(attempts).reset_index()

    fastest = best.sort_values("lead", ascending=False).iloc[0]
    top = best.sort_values("total", ascending=False).iloc[0]
    c = st.columns(4)
    c[0].metric("จำนวนกลุ่ม", len(best))
    c[1].metric("🏆 คะแนนรวมสูงสุด", top.group, f"{top.total:.1f}")
    c[2].metric("⚡ เตือนไวที่สุด", fastest.group, f"ล่วงหน้า {fastest.lead:.0f} วินาที")
    c[3].metric("ค่าเฉลี่ยเตือนล่วงหน้า", f"{best.lead.mean():.0f} วินาที")

    t1, t2 = st.tabs(["ตามคะแนนรวม", "ตามความเร็ว (เตือนล่วงหน้ามากสุด)"])
    medals = ["🥇", "🥈", "🥉"]

    def board(d, key):
        d = d.sort_values(key, ascending=False).reset_index(drop=True)
        d.insert(0, "อันดับ", [medals[i] if i < 3 else str(i + 1) for i in range(len(d))])
        out = d[["อันดับ", "group", "total", "lead", "t_recv", "n_stations", "wave", "min_confirm",
                 "channel", "ครั้งที่ส่ง"]].rename(columns={
            "group": "กลุ่ม", "total": "คะแนนรวม", "lead": "เตือนล่วงหน้า (วินาที)",
            "t_recv": "ข้อความถึงมือที่ (วินาที)", "n_stations": "สถานี", "wave": "คลื่น",
            "min_confirm": "ยืนยันกี่สถานี", "channel": "ช่องทาง"})
        st.dataframe(out, use_container_width=True, hide_index=True)

    with t1:
        board(best, "total")
    with t2:
        board(best, "lead")

    a, b = st.columns(2)
    with a:
        st.markdown("**เตือนล่วงหน้าที่กรุงเทพฯ (วินาที)**")
        ch = alt.Chart(best).mark_bar().encode(
            x=alt.X("lead:Q", title="วินาทีที่เตือนก่อนคลื่น S ถึง"),
            y=alt.Y("group:N", sort="-x", title=None),
            color=alt.condition(alt.datum.lead > 0, alt.value("#1C7C8C"), alt.value("#C94242")))
        st.altair_chart(ch, use_container_width=True)
    with b:
        st.markdown("**องค์ประกอบคะแนน**")
        long = best.melt(id_vars="group", value_vars=["sc_lead", "sc_conf", "sc_chan", "sc_eff"],
                         var_name="หมวด", value_name="คะแนน")
        long["หมวด"] = long["หมวด"].map({"sc_lead": "เวลาเตือนล่วงหน้า", "sc_conf": "ยืนยันหลายสถานี",
                                          "sc_chan": "ช่องทาง", "sc_eff": "ประหยัดสถานี"})
        ch2 = alt.Chart(long).mark_bar().encode(
            x=alt.X("sum(คะแนน):Q", title="คะแนน"), y=alt.Y("group:N", sort="-x", title=None),
            color=alt.Color("หมวด:N", scale=alt.Scale(
                range=["#1C7C8C", "#5B6C8F", "#E8912D", "#3E8E5A"])))
        st.altair_chart(ch2, use_container_width=True)

    st.markdown("**สถานีที่แต่ละกลุ่มเลือก (ผลที่ดีที่สุด)**")
    st.dataframe(best[["group", "stations"]].rename(columns={"group": "กลุ่ม", "stations": "สถานี"}),
                 use_container_width=True, hide_index=True)
    st.download_button("ดาวน์โหลดผลทั้งหมด (CSV)", df.to_csv(index=False).encode("utf-8-sig"),
                       "ews_results.csv", "text/csv")


def page_dashboard(sc):
    st.title("📊 Dashboard คะแนนและอันดับ")
    st.caption(f"{sc['event_name']} · M{sc['magnitude']} · เตือนไปยัง{sc['target_name']} · "
               f"ค่าอ้างอิงเตือนล่วงหน้าสูงสุดทางทฤษฎี {benchmark_lead(sc):.0f} วินาที")
    auto = st.toggle("รีเฟรชอัตโนมัติทุก 5 วินาที", value=True)
    if auto and hasattr(st, "fragment"):
        st.fragment(run_every=5)(lambda: dash_body(sc))()
    else:
        dash_body(sc)


# ----------------------------------------------------------------------------
# หน้าที่ 3: ผู้สอน
# ----------------------------------------------------------------------------
def page_admin(sc):
    st.title("🛠️ ผู้สอน: กำหนดสถานการณ์")
    if st.text_input("รหัสผ่านผู้สอน", type="password") != admin_password():
        st.info("ใส่รหัสผ่านเพื่อแก้ไขสถานการณ์ (ค่าเริ่มต้น: admin หรือกำหนดด้วย ADMIN_PASSWORD)")
        return
    with st.form("scenario"):
        c1, c2 = st.columns(2)
        sc["event_name"] = c1.text_input("ชื่อเหตุการณ์", sc["event_name"])
        sc["magnitude"] = c2.number_input("ขนาด (M)", 3.0, 9.5, float(sc["magnitude"]), 0.1)
        sc["epi_lat"] = c1.number_input("ละติจูดศูนย์กลาง", -90.0, 90.0, float(sc["epi_lat"]), 0.01, format="%.3f")
        sc["epi_lon"] = c2.number_input("ลองจิจูดศูนย์กลาง", -180.0, 180.0, float(sc["epi_lon"]), 0.01, format="%.3f")
        sc["depth_km"] = c1.number_input("ความลึก (กม.)", 1.0, 700.0, float(sc["depth_km"]), 1.0)
        sc["vp"] = c1.number_input("ความเร็วคลื่น P (กม./วินาที)", 1.0, 14.0, float(sc["vp"]), 0.1)
        sc["vs"] = c2.number_input("ความเร็วคลื่น S (กม./วินาที)", 0.5, 8.0, float(sc["vs"]), 0.1)
        sc["target_name"] = c1.text_input("ชื่อพื้นที่แจ้งเตือน", sc["target_name"])
        sc["target_lat"] = c1.number_input("ละติจูดพื้นที่แจ้งเตือน", -90.0, 90.0, float(sc["target_lat"]), 0.01, format="%.4f")
        sc["target_lon"] = c2.number_input("ลองจิจูดพื้นที่แจ้งเตือน", -180.0, 180.0, float(sc["target_lon"]), 0.01, format="%.4f")
        sc["telemetry_delay"] = c1.number_input("ความหน่วงส่งข้อมูลสถานี (วินาที)", 0.0, 60.0, float(sc["telemetry_delay"]), 0.5)
        sc["min_proc_delay"] = c2.number_input("เวลาประมวลผลขั้นต่ำ (วินาที)", 0.0, 60.0, float(sc["min_proc_delay"]), 0.5)
        sc["sms_latency"] = c1.number_input("ความหน่วง SMS (วินาที)", 0.0, 300.0, float(sc["sms_latency"]), 1.0)
        sc["cb_latency"] = c2.number_input("ความหน่วง Cell Broadcast (วินาที)", 0.0, 300.0, float(sc["cb_latency"]), 1.0)
        sc["max_stations"] = int(st.number_input("จำนวนสถานีสูงสุดต่อกลุ่ม (งบประมาณ)", 1, 30, int(sc["max_stations"]), 1))
        sc["locked"] = st.checkbox("ปิดรับผลจากกลุ่ม", value=bool(sc["locked"]))
        if st.form_submit_button("บันทึกสถานการณ์", type="primary"):
            _save(SCENARIO_FILE, sc)
            st.success("บันทึกแล้ว (กลุ่มที่เปิดอยู่ต้องรีเฟรชหน้า)")
    st.caption(f"เตือนล่วงหน้าสูงสุดทางทฤษฎี: {benchmark_lead(sc):.0f} วินาที")
    st.divider()
    st.subheader("จัดการผลคะแนน")
    n = len(load_results())
    st.write(f"ผลที่ส่งแล้ว {n} รายการ")
    if st.button("ล้างผลทั้งหมด", disabled=n == 0):
        _save(RESULTS_FILE, [])
        st.success("ล้างผลแล้ว")


# ----------------------------------------------------------------------------
def main():
    sc = load_scenario()
    page = st.sidebar.radio("เมนู", ["ตั้งค่าและจำลอง (กลุ่ม)", "Dashboard คะแนน", "ผู้สอน"])
    st.sidebar.caption("พิกัดสถานีและค่าความหน่วงเป็นค่าสมมติเพื่อการเรียนรู้ ไม่ใช่ข้อมูลระบบจริง")
    {"ตั้งค่าและจำลอง (กลุ่ม)": page_group, "Dashboard คะแนน": page_dashboard,
     "ผู้สอน": page_admin}[page](sc)


main()
