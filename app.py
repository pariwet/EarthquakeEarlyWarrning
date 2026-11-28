import math, json, sqlite3, hashlib
from datetime import datetime, timezone
import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

try:
    from supabase import create_client
except Exception:
    create_client = None

st.set_page_config(page_title="Myanmar EEW Design & Simulation Lab", page_icon="🌏", layout="wide")
st.markdown("""<style>
.block-container{padding-top:1.2rem}
h1,h2,h3{color:#0B3954}
div[data-testid="stMetric"]{background:rgba(22,140,155,.09);padding:12px;border-radius:10px}
.stButton>button[kind="primary"]{background:#168C9B;border-color:#168C9B}
</style>""", unsafe_allow_html=True)

EVENT={"lat":22.011,"lon":95.936,"mag":7.7,"depth":10,"id":"USGS us7000pn9s","origin":"2025-03-28 06:20:52 UTC"}
CITIES={"Mandalay":(21.9588,96.0891),"Sagaing":(21.8787,95.9797),"Naypyidaw":(19.7633,96.0785),"Yangon":(16.8409,96.1735),"Meiktila":(20.8778,95.8584),"Monywa":(22.1086,95.1358)}
BASE=[(22.60,95.70),(22.30,96.40),(21.70,95.50),(21.50,96.30),(20.80,95.80),(23.00,96.10),(20.00,96.00),(19.60,95.50),(18.80,96.60),(17.20,96.20),(22.80,94.80),(23.50,95.80)]

def secret(k, default=None):
    try: return st.secrets.get(k, default)
    except Exception: return default

def db():
    url,key=secret("SUPABASE_URL"),secret("SUPABASE_SERVICE_ROLE_KEY")
    if url and key and create_client:
        try: return create_client(url,key)
        except Exception as e: st.warning(f"Supabase connection issue: {e}")
    return None

def local_conn():
    c=sqlite3.connect("eew_local.sqlite",check_same_thread=False)
    c.execute("CREATE TABLE IF NOT EXISTS runs (created text, team text, member text, scenario text, config text, metrics text)")
    c.commit(); return c

def save(team,member,scenario,cfg,met):
    payload={"created_at":datetime.now(timezone.utc).isoformat(),"team_code":team,"member_name":member,"scenario":scenario,"config":cfg,"metrics":met}
    s=db()
    if s:
        try: s.table("simulation_runs").insert(payload).execute(); return "Supabase"
        except Exception as e: st.error(f"บันทึก Supabase ไม่สำเร็จ: {e}"); return "failed"
    c=local_conn()
    c.execute("INSERT INTO runs VALUES(?,?,?,?,?,?)",(payload["created_at"],team,member,scenario,json.dumps(cfg),json.dumps(met)))
    c.commit(); return "SQLite ในเครื่อง"

def load():
    s=db()
    if s:
        try: return s.table("simulation_runs").select("*").order("created_at",desc=True).limit(500).execute().data or [],"Supabase"
        except Exception as e: st.warning(f"อ่าน Supabase ไม่สำเร็จ: {e}")
    c=local_conn()
    rows=c.execute("SELECT created,team,member,scenario,config,metrics FROM runs ORDER BY rowid DESC LIMIT 500").fetchall()
    return [{"created_at":r[0],"team_code":r[1],"member_name":r[2],"scenario":r[3],"config":json.loads(r[4]),"metrics":json.loads(r[5])} for r in rows],"SQLite ในเครื่อง"

def hav(a,b,c,d):
    R=6371.; p1,p2=math.radians(a),math.radians(c); dp=math.radians(c-a); dl=math.radians(d-b)
    x=math.sin(dp/2)**2+math.cos(p1)*math.cos(p2)*math.sin(dl/2)**2
    return 2*R*math.asin(math.sqrt(x))

def stations(n):
    pts=BASE[:min(n,len(BASE))]
    rng=np.random.default_rng(42)
    while len(pts)<n: pts.append((float(rng.uniform(17,24)),float(rng.uniform(94,97))))
    return [{"id":f"S{i+1:02d}","lat":a,"lon":b,"active":True} for i,(a,b) in enumerate(pts)]

def run_sim(c,scenario):
    rng=np.random.default_rng(c["seed"]); ss=stations(c["n"])
    if scenario=="Sensor outage":
        off=min(len(ss),max(1,round(len(ss)*c["outage"]/100)))
        for i in rng.choice(len(ss),off,replace=False): ss[int(i)]["active"]=False
    rows=[]
    for s in ss:
        dist=hav(EVENT["lat"],EVENT["lon"],s["lat"],s["lon"])
        rows.append({**s,"distance_km":dist,"p_pick_s":dist/c["vp"]+c["sensor_delay"] if s["active"] else np.nan})
    picks=sorted([r["p_pick_s"] for r in rows if np.isfinite(r["p_pick_s"])])
    detected=len(picks)>=c["threshold"]
    detect=picks[c["threshold"]-1] if detected else np.nan
    decision=detect+c["processing"]+c["decision"] if detected else np.nan
    if scenario=="Noise / false trigger":
        detected=True; detect=c["false_time"]; decision=detect+c["processing"]+c["decision"]
    targets=[]
    for city,(lat,lon) in CITIES.items():
        dist=hav(EVENT["lat"],EVENT["lon"],lat,lon); s_arr=dist/c["vs"]
        comm=c["comm"]+(c["outage_extra"] if scenario=="Communication outage" else 0)
        alert=decision+comm if detected else np.nan
        lead=s_arr-alert if detected else np.nan
        received=bool(detected and rng.random()<=c["coverage"]/100)
        targets.append({"พื้นที่เป้าหมาย":city,"ระยะ (km)":dist,"S-wave arrival (s)":s_arr,
                        "Alert arrival (s)":alert+comm*0 if received else np.nan,
                        "Lead time (s)":lead if received else np.nan,"ได้รับคำเตือน":"ได้รับ" if received else "ไม่ได้รับ",
                        "lat":lat,"lon":lon})
    df=pd.DataFrame(targets); got=df[df["ได้รับคำเตือน"]=="ได้รับ"]; pos=got[got["Lead time (s)"]>0]
    m={"detected":bool(detected),"active_stations":sum(x["active"] for x in ss),
       "detection_s":round(float(detect),2) if detected else None,"decision_s":round(float(decision),2) if detected else None,
       "coverage_pct":round(100*len(got)/len(df),1),"positive_lead_targets":len(pos),
       "mean_positive_lead_s":round(float(pos["Lead time (s)"].mean()),2) if len(pos) else None,
       "late_or_no_positive_lead":len(got)-len(pos),"target_count":len(df)}
    return ss,rows,df,m

def mapfig(ss,df=None):
    f=go.Figure()
    if df is not None:
        f.add_trace(go.Scattergeo(lon=df.lon,lat=df.lat,text=df["พื้นที่เป้าหมาย"],mode="markers+text",textposition="top center",marker=dict(size=9,color="#F29E4C"),name="พื้นที่เป้าหมาย"))
    on=[x for x in ss if x["active"]]; off=[x for x in ss if not x["active"]]
    if on: f.add_trace(go.Scattergeo(lon=[x["lon"] for x in on],lat=[x["lat"] for x in on],text=[x["id"] for x in on],mode="markers+text",textposition="bottom center",marker=dict(size=8,color="#168C9B",symbol="triangle-up"),name="สถานีทำงาน"))
    if off: f.add_trace(go.Scattergeo(lon=[x["lon"] for x in off],lat=[x["lat"] for x in off],text=[x["id"] for x in off],mode="markers",marker=dict(size=10,color="red",symbol="x"),name="สถานีขัดข้อง"))
    f.add_trace(go.Scattergeo(lon=[EVENT["lon"]],lat=[EVENT["lat"]],text=["Epicenter M7.7"],mode="markers+text",marker=dict(size=15,color="red",symbol="star"),name="Epicenter"))
    f.update_geos(scope="asia",projection_type="mercator",lataxis_range=[13,27],lonaxis_range=[90,103],showland=True,landcolor="#E9EEF2",showocean=True,oceancolor="#DCEEF5",showcountries=True,showcoastlines=True)
    f.update_layout(height=500,margin=dict(l=0,r=0,t=10,b=0),legend=dict(orientation="h"))
    return f

if "cfg" not in st.session_state:
    st.session_state.cfg={"n":12,"threshold":3,"vp":6.0,"vs":3.5,"sensor_delay":.5,"processing":2.0,"decision":1.0,"comm":3.0,"coverage":90,"outage":30,"outage_extra":15,"false_time":8.0,"seed":2025}
if "team" not in st.session_state: st.session_state.team="T1"
if "member" not in st.session_state: st.session_state.member=""
if "result" not in st.session_state: st.session_state.result=None

st.title("🌏 Myanmar Earthquake Early Warning Design & Simulation Lab")
st.caption("ระบบออกแบบและจำลองการเตือนภัยแผ่นดินไหว | 36 ผู้เรียน • 6 ทีม • ทีมละ 6 คน")
st.warning("เครื่องมือนี้เป็นแบบจำลองเพื่อการเรียนการสอน ไม่ใช่ระบบเตือนภัยจริง และห้ามใช้ตัดสินใจด้านความปลอดภัยในเหตุการณ์จริง")

with st.sidebar:
    page=st.radio("เมนู",["ภาพรวม / เข้าร่วมทีม","ออกแบบระบบ (Design Studio)","ห้องจำลอง (Simulation Lab)","ผลการทดลอง (Results)","อาจารย์ผู้สอน (Instructor)"])
    st.divider(); st.markdown("**กรณีศึกษา USGS**"); st.write("M7.7 • 28 มี.ค. 2025"); st.write("22.011°N, 95.936°E"); st.caption("Event: us7000pn9s")

if page=="ภาพรวม / เข้าร่วมทีม":
    st.subheader("ภารกิจ: ออกแบบระบบ EEW สำหรับเหตุการณ์เมียนมา")
    a,b,c=st.columns(3); a.metric("ผู้เรียน","36"); b.metric("ทีม","6"); c.metric("สมาชิก/ทีม","6")
    st.markdown("#### ข้อมูลเหตุการณ์อ้างอิง")
    a,b,c,d=st.columns(4); a.metric("Magnitude","M7.7"); b.metric("Depth","10 km"); c.metric("Latitude","22.011°N"); d.metric("Longitude","95.936°E")
    st.write("เวลาเกิดเหตุ: 2025-03-28 06:20:52 UTC | USGS reviewed origin")
    with st.form("join"):
        team=st.selectbox("เลือกทีม",[f"T{i}" for i in range(1,7)])
        member=st.text_input("ชื่อที่ใช้แสดง")
        pin=st.text_input("Team PIN (ถ้ามี)",type="password")
        ok=st.form_submit_button("เข้าร่วมทีม")
        if ok:
            pins=secret("TEAM_PINS",{})
            if not member.strip(): st.error("กรุณากรอกชื่อ")
            elif isinstance(pins,dict) and team in pins and str(pins[team])!=pin: st.error("PIN ไม่ถูกต้อง")
            else: st.session_state.team=team; st.session_state.member=member.strip(); st.success(f"เข้าร่วม {team} แล้ว")
    if st.session_state.member: st.success(f"{st.session_state.member} | {st.session_state.team}")
    st.markdown("#### ลำดับกิจกรรม")
    st.markdown("1. เข้าร่วมทีม → 2. ออกแบบสถานีและค่าระบบ → 3. Run Simulation → 4. ทดสอบระบบขัดข้อง → 5. บันทึกและเปรียบเทียบผล")

elif page=="ออกแบบระบบ (Design Studio)":
    st.subheader("System Design Studio")
    if not st.session_state.member: st.warning("เข้าร่วมทีมจากหน้าแรกก่อน")
    else:
        d=st.session_state.cfg
        st.write(f"ทีม **{st.session_state.team}** | สมาชิก **{st.session_state.member}**")
        x,y=st.columns(2)
        with x:
            st.markdown("#### Sensor network & detection")
            d["n"]=st.slider("จำนวนสถานีตรวจวัด",4,30,d["n"])
            d["threshold"]=st.slider("จำนวนสถานีขั้นต่ำเพื่อยืนยัน",2,6,d["threshold"])
            d["sensor_delay"]=st.slider("Sensor picking latency (s)",0.0,5.0,float(d["sensor_delay"]),.1)
            st.markdown("#### Decision process")
            d["processing"]=st.slider("Processing latency (s)",0.0,10.0,float(d["processing"]),.5)
            d["decision"]=st.slider("Decision latency (s)",0.0,10.0,float(d["decision"]),.5)
            d["seed"]=st.number_input("Random seed (reproducibility)",min_value=1,max_value=999999,value=int(d["seed"]))
        with y:
            st.markdown("#### Wave propagation assumptions")
            d["vp"]=st.slider("P-wave velocity (km/s)",4.0,8.0,float(d["vp"]),.1)
            d["vs"]=st.slider("S-wave velocity (km/s)",2.0,5.0,float(d["vs"]),.1)
            st.markdown("#### Warning dissemination")
            d["comm"]=st.slider("Communication latency (s)",0.0,20.0,float(d["comm"]),.5)
            d["coverage"]=st.slider("Communication coverage (%)",30,100,d["coverage"],5)
            st.markdown("#### Resilience")
            d["outage"]=st.slider("Sensor outage (%)",0,80,d["outage"],5)
            d["outage_extra"]=st.slider("Extra communication delay during outage (s)",0,60,d["outage_extra"])
            d["false_time"]=st.slider("False-trigger time (s)",1.0,30.0,float(d["false_time"]),.5)
        if d["vp"]<=d["vs"]: st.error("P-wave ต้องเร็วกว่า S-wave")
        st.session_state.cfg=d
        st.plotly_chart(mapfig(stations(d["n"])),use_container_width=True)
        st.caption("สถานีในแผนที่เป็นตำแหน่งสมมติสำหรับการสอน ไม่ใช่ inventory ของสถานีจริงในเมียนมา")
        st.download_button("ดาวน์โหลด configuration JSON",json.dumps(d,ensure_ascii=False,indent=2),file_name=f"{st.session_state.team}_design.json")

elif page=="ห้องจำลอง (Simulation Lab)":
    st.subheader("Simulation Lab")
    if not st.session_state.member: st.warning("เข้าร่วมทีมจากหน้าแรกก่อน")
    else:
        scenario=st.selectbox("สถานการณ์ทดสอบ",["Normal operation","Sensor outage","Communication outage","Noise / false trigger"])
        st.caption("คำนวณด้วยแบบจำลอง point-source และความเร็วคลื่นคงที่")
        if st.button("▶ Run Simulation",type="primary",use_container_width=True):
            d=st.session_state.cfg
            if d["vp"]<=d["vs"]: st.error("P-wave ต้องเร็วกว่า S-wave")
            else:
                ss,srows,df,m=run_sim(d,scenario)
                st.session_state.result={"scenario":scenario,"stations":ss,"srows":srows,"targets":df.to_dict("records"),"metrics":m}
        r=st.session_state.result
        if r:
            m=r["metrics"]; df=pd.DataFrame(r["targets"])
            st.markdown(f"### ผลการทดลอง: {r['scenario']}")
            a,b,c,d=st.columns(4)
            a.metric("ตรวจจับเหตุการณ์","สำเร็จ" if m["detected"] else "ไม่สำเร็จ")
            b.metric("Detection time",f'{m["detection_s"]} s' if m["detection_s"] is not None else "N/A")
            c.metric("Coverage",f'{m["coverage_pct"]}%')
            d.metric("พื้นที่มี Lead time บวก",f'{m["positive_lead_targets"]}/{m["target_count"]}')
            st.plotly_chart(mapfig(r["stations"],df),use_container_width=True)
            st.markdown("#### ผลรายพื้นที่")
            st.dataframe(df[["พื้นที่เป้าหมาย","ระยะ (km)","S-wave arrival (s)","Alert arrival (s)","Lead time (s)","ได้รับคำเตือน"]].round(2),use_container_width=True,hide_index=True)
            if m["mean_positive_lead_s"] is None: st.warning("ไม่มีพื้นที่ที่ได้รับคำเตือนก่อน S-wave arrival")
            else: st.metric("Mean positive warning lead time",f'{m["mean_positive_lead_s"]} วินาที')
            st.markdown("#### สถานีตรวจวัด")
            st.dataframe(pd.DataFrame(r["srows"])[["id","lat","lon","active","distance_km","p_pick_s"]].round(2),use_container_width=True,hide_index=True)
            if st.button("บันทึกผลการทดลอง"):
                mode=save(st.session_state.team,st.session_state.member,r["scenario"],st.session_state.cfg,m)
                if mode=="failed": st.error("บันทึกไม่สำเร็จ")
                else: st.success(f"บันทึกผลแล้ว: {mode}")
            st.download_button("ดาวน์โหลดผลรายพื้นที่ CSV",df.to_csv(index=False).encode("utf-8-sig"),file_name=f"{st.session_state.team}_simulation.csv")

elif page=="ผลการทดลอง (Results)":
    st.subheader("Team Results & Leaderboard")
    runs,source=load(); st.caption(f"Data source: {source}")
    if not runs: st.info("ยังไม่มีผลการทดลองที่บันทึก")
    else:
        rows=[]
        for r in runs:
            m=r.get("metrics",{})
            rows.append({"ทีม":r.get("team_code"),"ผู้ทดลอง":r.get("member_name"),"Scenario":r.get("scenario"),
                         "ตรวจจับ":m.get("detected"),"Coverage (%)":m.get("coverage_pct"),
                         "Mean positive lead (s)":m.get("mean_positive_lead_s"),"เวลาตัดสินใจ (s)":m.get("decision_s"),
                         "เวลา":str(r.get("created_at",""))[:19]})
        df=pd.DataFrame(rows); st.dataframe(df,use_container_width=True,hide_index=True)
        st.markdown("#### สรุปตามทีม")
        st.dataframe(df.groupby("ทีม").agg(จำนวนการทดลอง=("Scenario","count"),Coverage_เฉลี่ย=("Coverage (%)","mean"),Lead_time_เฉลี่ย=("Mean positive lead (s)","mean")).round(2),use_container_width=True)
        st.download_button("Export CSV",df.to_csv(index=False).encode("utf-8-sig"),file_name="all_team_results.csv")

else:
    st.subheader("Instructor Dashboard")
    pin=st.text_input("Instructor PIN",type="password")
    expected=secret("INSTRUCTOR_PIN","")
    if pin and expected and pin==str(expected):
        runs,source=load(); st.success(f"Instructor access | {source}")
        if runs:
            rows=[{"Team":r.get("team_code"),"Member":r.get("member_name"),"Scenario":r.get("scenario"),**r.get("metrics",{})} for r in runs]
            df=pd.DataFrame(rows); st.metric("Submissions",len(df)); st.dataframe(df,use_container_width=True)
            st.download_button("Export submissions CSV",df.to_csv(index=False).encode("utf-8-sig"),file_name="instructor_submissions.csv")
        else: st.info("ยังไม่มีการส่งผล")
    elif pin: st.error("PIN ไม่ถูกต้อง หรือยังไม่ได้ตั้งค่า INSTRUCTOR_PIN ใน Secrets")

st.divider()
st.markdown("""**ข้อจำกัดของแบบจำลอง:** (1) ใช้ point source ที่พิกัด USGS และความเร็ว P/S คงที่ในตัวกลางเนื้อเดียว (2) คำนวณระยะผิวโลกหารด้วยความเร็ว ไม่ได้จำลองชั้นดินหรือ finite-fault rupture (3) ตำแหน่งสถานีเป็นข้อมูลสมมติ (4) confidence threshold เป็นค่าประกอบการออกแบบ ยังไม่ใช่ classifier ที่ผ่านการฝึก (5) communication coverage สุ่มตามเปอร์เซ็นต์ (6) ผล scenario-based ไม่ใช่ POD/FAR เชิงสถิติจากชุดเหตุการณ์จริงจำนวนมาก""")
st.caption("Educational prototype only • Not for operational public warning • Event source: USGS us7000pn9s")
