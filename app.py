"""
BikeMath — App Streamlit per test real-time del modello ciclista.

Uso:
    streamlit run app.py

Mostra il cruscotto SOC / potenza sostenibile / FC target in tempo reale,
simulando lo stato dell'atleta lungo una pedalata. Per ora la FC viene
inserita manualmente (slider); in futuro collegheremo la fascia Bluetooth.
"""

import streamlit as st
import numpy as np

from user_profile import UserProfile
from digital_twin import CyclistTwin
from physiology import PhysioParams, PhysiologyModel, IntakeSchedule
from cp_estimation import sustainable_power, make_cp_projection

# --- Configurazione pagina ---
st.set_page_config(page_title="BikeMath", layout="wide")
st.title("🚴 BikeMath — Cruscotto Ciclista")

# --- Sidebar: parametri utente ---
st.sidebar.header("⚙️ Profilo Atleta")
weight = st.sidebar.number_input("Peso [kg]", 50, 150, 101)
hr_max = st.sidebar.number_input("FC max [bpm]", 140, 220, 170)
hr_rest = st.sidebar.number_input("FC riposo [bpm]", 30, 80, 48)
ftp = st.sidebar.number_input("FTP [W]", 100, 500, 225)
cp = st.sidebar.number_input("CP [W]", 100, 500, 215)
w_prime = st.sidebar.number_input("W' [J]", 5000, 40000, 18000, step=1000)

st.sidebar.header("🌡️ Condizioni")
temp_c = st.sidebar.slider("Temperatura [°C]", 10, 45, 25)

# --- Costruzione modello ---
user = UserProfile(weight_kg=weight, hr_max=hr_max, hr_rest=hr_rest,
                   ftp=ftp, cp=cp, w_prime=w_prime)
twin = CyclistTwin(user)
physio = PhysiologyModel(PhysioParams(temp_c=temp_c, body_mass_kg=weight))

# --- Stato attuale della pedalata ---
st.header("📊 Stato attuale")
col1, col2 = st.columns(2)
with col1:
    elapsed_min = st.slider("Tempo pedalato [min]", 0, 600, 60, step=5)
    elapsed_s = elapsed_min * 60.0
with col2:
    hr_current = st.slider("FC attuale [bpm]", hr_rest, hr_max, 140)

# --- Calcoli ---
# Potenza stimata dalla FC
power_est = twin.power_for_hr(hr_current, elapsed_s=elapsed_s)

# Energia spesa (stima)
energy_kj = power_est * elapsed_s / 1000.0

# Fattori fisiologici
factors = physio.factors(elapsed_s, energy_kj)

# CP effettiva
cp_eff = cp * factors["totale"]

# SOC: simula W'bal assumendo potenza media = power_est per tutto il tempo
# (semplificazione per il cruscotto; in produzione si traccerebbe il vero storico)
if power_est > cp_eff:
    wbal_spent = (power_est - cp_eff) * elapsed_s
    wbal_now = max(w_prime - wbal_spent, 0.0)
else:
    wbal_now = w_prime  # sotto CP: pieno (semplificazione)

soc = 100.0 * wbal_now / w_prime
cap_soc = 100.0 * factors["totale"]  # tetto di capacita' in %

# Potenze sostenibili
durate = (60, 300, 600)
cp_proj = make_cp_projection(cp, cp_decay_per_hour=0, physio=physio,
                             energy_kj_now=energy_kj)
pot = sustainable_power(cp, wbal_now, durate, elapsed_s=elapsed_s,
                        cp_func=cp_proj)

# FC corrispondenti
hr_targets = {t: twin.hr_steady_state(pot[t], elapsed_s=elapsed_s)
              for t in durate}

# --- Visualizzazione ---
st.subheader("🔋 Stato di Carica (SOC)")
col_soc, col_cap = st.columns(2)
col_soc.metric("SOC", f"{soc:.0f}%")
col_cap.metric("Tetto capacità", f"{cap_soc:.0f}%")
st.progress(min(soc / 100.0, 1.0))

st.subheader("⚡ Potenza e FC")
col_p, col_hr, col_cp = st.columns(3)
col_p.metric("Potenza stimata (da FC)", f"{power_est:.0f} W")
col_hr.metric("FC attuale", f"{hr_current} bpm")
col_cp.metric("CP effettiva", f"{cp_eff:.0f} W")

st.subheader("📈 Potenza sostenibile per durata")
st.markdown("*Se spingi questa potenza per la durata indicata, il SOC va a 0.*")
table_data = []
for t in durate:
    table_data.append({
        "Durata": f"{t//60} min",
        "Potenza max [W]": f"{pot[t]:.0f}",
        "FC limite [bpm]": f"{hr_targets[t]:.0f}",
    })
st.table(table_data)

st.subheader("🧬 Fattori fisiologici")
cols = st.columns(5)
labels = ["Glicogeno", "Idratazione", "Neuro", "Caldo", "TOTALE"]
keys = ["glicogeno", "idratazione", "neuro", "caldo", "totale"]
for col, lbl, key in zip(cols, labels, keys):
    col.metric(lbl, f"{factors[key]*100:.0f}%")

st.sidebar.markdown("---")
st.sidebar.caption("BikeMath v0.1 — modello fenomenologico, non validato.")
