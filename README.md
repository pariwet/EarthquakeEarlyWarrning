# Myanmar Earthquake Early Warning Design & Simulation Lab (v1)

Thai-language Streamlit classroom prototype for 36 students / 6 teams.

## Run locally
```bash
python -m venv .venv
source .venv/bin/activate   # Windows: .venv\\Scripts\\activate
pip install -r requirements.txt
streamlit run app.py
```

## Deploy to Streamlit Community Cloud
1. Upload these files to a private GitHub repository.
2. Create a Supabase project and run `supabase_schema.sql` in SQL Editor.
3. Deploy the repo at https://share.streamlit.io/
4. Add these values in Streamlit Cloud > App > Settings > Secrets:
```toml
SUPABASE_URL = "https://YOUR-PROJECT.supabase.co"
SUPABASE_SERVICE_ROLE_KEY = "YOUR-SERVICE-ROLE-KEY"
INSTRUCTOR_PIN = "choose-a-private-pin"

[TEAM_PINS]
T1 = "team1-pin"
T2 = "team2-pin"
T3 = "team3-pin"
T4 = "team4-pin"
T5 = "team5-pin"
T6 = "team6-pin"
```
5. Restart app; share the URL and each team PIN with students.

Never commit secrets or service-role keys. The service-role key stays server-side in Streamlit Secrets. This prototype has classroom-level team PINs, not full user authentication; use private repository and trusted class participants.

## Student workflow
Join team > Design Studio > adjust sensor count/trigger threshold/wave velocities/latencies/coverage > run Normal, Sensor outage, Communication outage, Noise/false trigger > save result > compare teams.

## Scientific assumptions
Reference event: USGS us7000pn9s, M7.7, 2025-03-28 06:20:52 UTC, 22.011 N, 95.936 E, depth 10 km.
The model is a simplified point-source homogeneous-medium teaching model. P/S arrivals are epicentral surface distance divided by constant velocities. Station coordinates are synthetic, not verified Myanmar network inventory. No waveform processing, layered velocity model, finite-fault rupture, real-time telemetry or operational alerting is implemented. Negative lead time means alert arrival is after modeled S-wave arrival. Do not use for public safety decisions.

## Next upgrades
Editable station placement, sourced station inventory, population-weighted target grid, reproducible Monte Carlo confidence intervals, waveform/noise datasets, stronger authentication and per-team row-level access.
