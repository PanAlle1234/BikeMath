"""
Dataset di performance in salita di Tadej Pogačar, da stime pubbliche.

IMPORTANTE: questi NON sono dati telemetrici grezzi (Strava non espone gli
stream secondo-per-secondo di atleti terzi). Sono performance di salita
documentate e stime di potenza pubblicate da analisti. Servono per testare
il modello fisico del digital twin: dato il profilo della salita e il tempo,
il modello deve riprodurre una potenza coerente con quella stimata.

Fonti (stime di potenza/W·kg):
- Studio Molde University College / B. Berg (442 W medi su 40 min, 6.4-7.0 W/kg):
  bikeradar.com/news/tadej-pogacar-v02-max-study
  tour-magazin.de/en/training/pogacar-scientists-reveal-the-secret-of-success
- Plateau de Beille 2024 (6.98 W/kg, 39:50): sbnation.com, cyclinguptodate.com
- Geometrie salite: onlycycling.com, zwiftinsider.com

I tempi contrassegnati come "approx" sono stime: affinali se hai fonti precise.
Il peso usato per i W/kg pubblici e' ~66 kg (peso corporeo dichiarato).
"""

# Peso usato dagli analisti per i W/kg (corporeo) e peso bici stimato.
POGACAR_BODY_KG = 66.0
BIKE_KG = 7.0   # bici UCI ~6.8 kg + accessori

# Ogni salita: lunghezza [km], pendenza media [%], tempo [min],
# potenza stimata [W/kg] sul peso corporeo, quota media [m] (per densita' aria).
# 'time_approx' = True quando il tempo e' una stima.
CLIMBS = [
    {
        "name": "Plateau de Beille 2024",
        "length_km": 15.8,
        "gradient_pct": 7.9,
        "time_min": 39.83,          # 39:50, dato solido
        "est_wkg": 6.98,
        "alt_mean_m": 1300,
        "time_approx": False,
    },
    {
        "name": "Hautacam 2025",
        "length_km": 13.5,
        "gradient_pct": 7.8,
        "time_min": 34.5,           # approx
        "est_wkg": 6.9,
        "alt_mean_m": 1000,
        "time_approx": True,
    },
    {
        "name": "Isola 2000 (2024)",
        "length_km": 16.1,
        "gradient_pct": 7.1,
        "time_min": 41.0,           # approx
        "est_wkg": 6.5,
        "alt_mean_m": 1600,
        "time_approx": True,
    },
    {
        "name": "Col de la Couillole 2024",
        "length_km": 15.2,
        "gradient_pct": 7.1,
        "time_min": 40.0,           # approx
        "est_wkg": 6.4,
        "alt_mean_m": 1400,
        "time_approx": True,
    },
    {
        "name": "Peyragudes ITT 2025",
        "length_km": 8.0,
        "gradient_pct": 7.9,
        "time_min": 16.5,           # approx (TT in salita)
        "est_wkg": 7.0,
        "alt_mean_m": 1500,
        "time_approx": True,
    },
    {
        "name": "Mont Ventoux 2025",
        "length_km": 15.7,
        "gradient_pct": 8.8,
        "time_min": 37.0,           # approx
        "est_wkg": 6.4,
        "alt_mean_m": 1400,
        "time_approx": True,
    },
]


def air_density(altitude_m):
    """Densita' dell'aria [kg/m^3] in funzione della quota (atmosfera ISA)."""
    rho0 = 1.225
    return rho0 * (1 - 2.25577e-5 * altitude_m) ** 4.2559


def climb_speed_ms(climb):
    """Velocita' media di salita [m/s] = lunghezza / tempo."""
    return (climb["length_km"] * 1000.0) / (climb["time_min"] * 60.0)


def estimated_watts(climb, body_kg=POGACAR_BODY_KG):
    """Potenza stimata [W] dagli analisti (W/kg * peso corporeo)."""
    return climb["est_wkg"] * body_kg
