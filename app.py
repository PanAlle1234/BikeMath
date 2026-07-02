"""
BikeMath — App Streamlit v0.2
Cruscotto ciclista con batteria SOC stile iPhone, Start/Stop, FC dinamiche.
"""

import streamlit as st
import numpy as np
import time

from user_profile import UserProfile
from digital_twin import CyclistTwin
from physiology import PhysioParams, PhysiologyModel
from cp_estimation import sustainable_power, make_cp_projection

# --- Page config ---
st.set_page_config(page_title="🚴 BikeMath", layout="centered",
                   initial_sidebar_state="collapsed")

# --- CSS per batteria e stile ---
st.markdown("""
<style>
.battery-container {
    display: flex; align-items: center; justify-content: center;
    margin: 20px 0;
}
.battery-body {
    width: 120px; height: 60px; border: 3px solid #f1faee;
    border-radius: 8px; position: relative; overflow: hidden;
}
.battery-tip {
    width: 8px; height: 30px; background: #f1faee;
    border-radius: 0 4px 4px 0; margin-left: 2px;
}
.battery-fill {
    height: 100%; transition: width 0.5s; position: absolute; left: 0; top: 0;
}
.battery-text {
    position: absolute; width: 100%; text-align: center;
    line-height: 60px; font-weight: bold; font-size: 20px; color: #1a1a2e;
    z-index: 10;
}
.metric-big { font-size: 2.5em; font-weight: bold; text-align: center; margin: 0; }
.metric-label { font-size: 0.9em; text-align: center; color: #aaa; }
.fc-card {
    background: #16213e; border-radius: 12px; padding: 15px;
    text-align: center; margin: 8px 0;
}
.fc-value { font-size: 2em; font-weight: bold; }
.fc-label { font-size: 0.85em; color: #aaa; }
</style>
""", unsafe_allow_html=True)


def battery_html(soc, cap_soc=100):
    """Genera HTML per la batteria stile iPhone."""
    soc = max(0, min(soc, 100))
    if soc > 50:
        color = "#2ecc71"
    elif soc > 20:
        color = "#f39c12"
    else:
        color = "#e74c3c"
    cap_width = min(cap_soc, 100)
    return f"""
    <div class="battery-container">
        <div class="battery-body">
            <div class="battery-text">{soc:.0f}%</div>
            <div class="battery-fill" style="width:{soc}%; background:{color};"></div>
            <div style="position:absolute;right:0;top:0;height:100%;
                 width:{100-cap_width}%;background:rgba(0,0,0,0.4);"></div>
        </div>
        <div class="battery-tip"></div>
    </div>
    """


# --- Sidebar: parametri ---
with st.sidebar:
    st.header("⚙️ Profilo")
    weight = st.number_input("Peso [kg]", 50, 150, 101)
    hr_max = st.number_input("FC max", 140, 220, 170)
    hr_rest = st.number_input("FC riposo", 30, 80, 48)
    ftp = st.number_input("FTP [W]", 100, 500, 225)
    cp = st.number_input("CP [W]", 100, 500, 215)
    w_prime = st.number_input("W' [J]", 5000, 40000, 18000, step=1000)
    st.header("🌡️ Condizioni")
    temp_c = st.slider("Temperatura °C", 10, 45, 25)

# --- Modello ---
user = UserProfile(weight_kg=weight, hr_max=hr_max, hr_rest=hr_rest,
                   ftp=ftp, cp=cp, w_prime=w_prime)
twin = CyclistTwin(user)
physio = PhysiologyModel(PhysioParams(temp_c=temp_c, body_mass_kg=weight))

# --- Session state per Start/Stop ---
if "riding" not in st.session_state:
    st.session_state.riding = False
    st.session_state.start_time = None
    st.session_state.elapsed_s = 0.0

# --- Bottoni Start / Stop ---
col_start, col_stop, col_reset = st.columns(3)
with col_start:
    if st.button("▶️ START", use_container_width=True, type="primary"):
        st.session_state.riding = True
        if st.session_state.start_time is None:
            st.session_state.start_time = time.time()
with col_stop:
    if st.button("⏸️ STOP", use_container_width=True):
        if st.session_state.riding:
            st.session_state.elapsed_s += (
                time.time() - st.session_state.start_time)
            st.session_state.start_time = time.time()
        st.session_state.riding = False
with col_reset:
    if st.button("🔄 RESET", use_container_width=True):
        st.session_state.riding = False
        st.session_state.start_time = None
        st.session_state.elapsed_s = 0.0

# Calcola tempo trascorso
if st.session_state.riding and st.session_state.start_time:
    elapsed_s = st.session_state.elapsed_s + (
        time.time() - st.session_state.start_time)
else:
    elapsed_s = st.session_state.elapsed_s

elapsed_min = elapsed_s / 60.0

# --- FC input ---
st.markdown("---")
hr_current = st.slider("💓 Frequenza cardiaca attuale [bpm]",
                       hr_rest, hr_max, 135)

# --- Calcoli ---
power_est = twin.power_for_hr(hr_current, elapsed_s=elapsed_s)
energy_kj = power_est * elapsed_s / 1000.0
factors = physio.factors(elapsed_s, energy_kj)
cp_eff = cp * factors["totale"]

# SOC semplificato
if power_est > cp_eff:
    wbal_spent = (power_est - cp_eff) * elapsed_s
    wbal_now = max(w_prime - wbal_spent, 0.0)
else:
    # sotto CP: ricarica parziale (esponenziale semplificata)
    wbal_now = w_prime * factors["totale"]

soc = 100.0 * wbal_now / w_prime
cap_soc = 100.0 * factors["totale"]

# Potenze sostenibili con proiezione CP
# Il limite e' il MINIMO tra:
#   - limite energetico (SOC): P = CP_eff + W'bal / t
#   - limite cardiaco: potenza massima a FC max (il cuore non va oltre)
durate = (60, 300, 600)
cp_proj = make_cp_projection(cp, cp_decay_per_hour=0, physio=physio,
                             energy_kj_now=energy_kj)

# potenza massima dal cuore: P corrispondente a FC max.
# Si applica solo per durate >= 3 min (sotto, la FC non raggiunge il regime
# e il limite e' solo il SOC/W'bal, non il cuore).
p_at_hrmax = twin.power_for_hr(hr_max, elapsed_s=0)
HR_CAP_MIN_DURATION = 180   # secondi: sotto questa durata il cap FC non si applica

# la funzione applica il cap cardiaco direttamente
pot = sustainable_power(cp, wbal_now, durate, elapsed_s=elapsed_s,
                        cp_func=cp_proj,
                        p_max_hr=p_at_hrmax)
# rimuovi il cap per durate brevi (il cuore non e' il limitante li')
for t in durate:
    if t < HR_CAP_MIN_DURATION:
        pot_no_cap = sustainable_power(cp, wbal_now, (t,), elapsed_s=elapsed_s,
                                       cp_func=cp_proj, p_max_hr=None)
        pot[t] = pot_no_cap[t]
hr_targets = {t: min(twin.hr_steady_state(pot[t], elapsed_s=elapsed_s), hr_max)
              for t in durate}

# --- Display ---
# Tempo
st.markdown(f"<p class='metric-label'>Tempo pedalato</p>"
            f"<p class='metric-big'>{int(elapsed_min)}:{int(elapsed_s%60):02d}</p>",
            unsafe_allow_html=True)

# Batteria SOC
st.markdown(battery_html(soc, cap_soc), unsafe_allow_html=True)
st.caption(f"Tetto capacità: {cap_soc:.0f}% | CP effettiva: {cp_eff:.0f} W")

# Potenza stimata
st.markdown(f"<p class='metric-label'>Potenza stimata da FC</p>"
            f"<p class='metric-big'>⚡ {power_est:.0f} W</p>",
            unsafe_allow_html=True)

# FC sostenibili per durata (cards)
st.markdown("### 🎯 FC massima sostenibile")
st.caption("Se la superi per quella durata, il SOC va a 0.")
cols = st.columns(3)
durate_label = ["1 min", "5 min", "10 min"]
colors = ["#e74c3c", "#f39c12", "#2ecc71"]
for col, t, lbl, clr in zip(cols, durate, durate_label, colors):
    with col:
        st.markdown(f"""
        <div class="fc-card">
            <div class="fc-label">{lbl}</div>
            <div class="fc-value" style="color:{clr}">{hr_targets[t]:.0f}</div>
            <div class="fc-label">bpm</div>
            <div class="fc-label" style="margin-top:5px">{pot[t]:.0f} W</div>
        </div>
        """, unsafe_allow_html=True)

# Fattori fisiologici (compatti)
with st.expander("🧬 Fattori fisiologici"):
    cols = st.columns(5)
    labels = ["Glico", "Idrat", "Neuro", "Caldo", "TOT"]
    keys = ["glicogeno", "idratazione", "neuro", "caldo", "totale"]
    for col, lbl, key in zip(cols, labels, keys):
        val = factors[key] * 100
        col.metric(lbl, f"{val:.0f}%")

# Auto-refresh se riding
if st.session_state.riding:
    time.sleep(2)
    st.rerun()
