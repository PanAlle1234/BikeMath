"""
Profilo altimetrico dello Stelvio (salita da Prato allo Stelvio).

Ricostruito dalle specifiche geometriche note (fonti: biketips.com, q36-5.com,
pjammcycling.com, pirelli.com). Non un GPX raw ma un profilo realistico:
lunghezza 24.3 km, dislivello 1808 m, pendenza media 7.4%, con la tipica
progressione dello Stelvio (piu' dolce nei primi 8 km, poi si impenna).

Uso:
    from stelvio_profile import get_stelvio_profile
    distance_m, altitude_m = get_stelvio_profile()
"""

import numpy as np


def get_stelvio_profile(resolution_m=50):
    """
    Genera il profilo altimetrico dello Stelvio (lato Prato).

    Parametri:
        resolution_m: passo di campionamento in metri (default 50 m).

    Ritorna:
        distance_m:  array di distanza cumulata [m]
        altitude_m:  array di quota [m]

    Geometria ricostruita:
        - km 0-3:   pendenza ~4.5% (tratto iniziale piano/dolce)
        - km 3-8:   pendenza ~5.5% (primo tratto)
        - km 8-13:  pendenza ~7.5% (si impenna dopo il bivio di Solda)
        - km 13-18: pendenza ~8.5% (sezione dei tornanti centrali)
        - km 18-22: pendenza ~9.5% (ultimi tornanti, parte piu' dura)
        - km 22-24.3: pendenza ~8.0% (ultimi km verso il passo)

    Quota di partenza: ~950 m (Prato allo Stelvio)
    Quota di arrivo:   ~2758 m (Passo dello Stelvio)
    """
    # Definizione a tratti: (km_fine, pendenza %)
    segments = [
        (3.0, 4.5),
        (8.0, 5.5),
        (13.0, 7.5),
        (18.0, 8.5),
        (22.0, 9.5),
        (24.3, 8.0),
    ]

    start_alt = 950.0    # Prato allo Stelvio
    total_km = segments[-1][0]
    distance_m = np.arange(0, total_km * 1000 + resolution_m, resolution_m)
    altitude_m = np.full_like(distance_m, start_alt)

    for i in range(1, len(distance_m)):
        d_km = distance_m[i] / 1000.0
        # trova la pendenza del tratto corrente
        grade = segments[-1][1] / 100.0   # default ultimo
        for seg_end, seg_pct in segments:
            if d_km <= seg_end:
                grade = seg_pct / 100.0
                break
        altitude_m[i] = altitude_m[i - 1] + grade * resolution_m

    return distance_m, altitude_m


if __name__ == "__main__":
    d, h = get_stelvio_profile()
    print(f"Stelvio: {d[-1]/1000:.1f} km, dislivello {h[-1]-h[0]:.0f} m")
    print(f"Pendenza media: {(h[-1]-h[0])/(d[-1])*100:.1f}%")
    print(f"Quota partenza: {h[0]:.0f} m, arrivo: {h[-1]:.0f} m")
