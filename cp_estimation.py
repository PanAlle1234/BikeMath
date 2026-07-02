"""
Stima di Critical Power (CP) e W' dal modello a 2 parametri.

Relazione fondamentale (modello iperbolico, forma lineare in energia):

    W_tot(t) = CP * t + W'

dove W_tot(t) = P(t) * t e' l'energia totale erogata in uno sforzo massimale
di durata t. Una regressione lineare di W_tot vs t da':
    - pendenza   -> CP  [W]
    - intercetta -> W'  [J]

Due percorsi:
- da una lista di sforzi (durata, potenza media)  -> regressione diretta
- dallo storico Strava (stream di watt) -> curva Mean Maximal Power, poi regr.
- fallback: CP = FTP, W' = 20000 J
"""

import numpy as np

# Durate (s) tipiche per il fit del modello a 2 parametri.
# Si usa la finestra ~2-12 min dove il modello iperbolico e' piu' valido.
DEFAULT_FIT_DURATIONS = [120, 180, 300, 480, 600, 720]


def fit_cp_wprime(durations_s, powers_w):
    """
    Fit lineare W = CP*t + W' da sforzi massimali.

    durations_s : array di durate [s].
    powers_w    : array di potenza media [W] sostenuta per ciascuna durata.

    Ritorna dict con cp [W], w_prime [J], r2.
    """
    t = np.asarray(durations_s, dtype=float)
    p = np.asarray(powers_w, dtype=float)
    energy = p * t                      # W_tot = P * t

    # regressione lineare energy = CP*t + W'
    slope, intercept = np.polyfit(t, energy, 1)
    cp = float(slope)
    w_prime = float(intercept)

    # R^2
    pred = slope * t + intercept
    ss_res = np.sum((energy - pred) ** 2)
    ss_tot = np.sum((energy - energy.mean()) ** 2)
    r2 = 1 - ss_res / ss_tot if ss_tot > 0 else float("nan")

    return {"cp": cp, "w_prime": w_prime, "r2": r2}


def mean_maximal_power(watts, durations_s):
    """
    Mean Maximal Power: per ogni durata, la migliore potenza media su una
    finestra mobile di quella lunghezza (campionamento 1 Hz).

    watts        : array (o lista) di potenza [W] a 1 campione/secondo.
    durations_s  : durate [s] per cui calcolare la MMP.

    Ritorna dict {durata: potenza_max_media} (solo durate <= lunghezza serie).
    """
    w = np.asarray(watts, dtype=float)
    n = len(w)
    cumsum = np.concatenate([[0.0], np.cumsum(w)])
    mmp = {}
    for d in durations_s:
        d = int(d)
        if d <= 0 or d > n:
            continue
        # somma su ogni finestra di lunghezza d = cumsum[i+d] - cumsum[i]
        window_sums = cumsum[d:] - cumsum[:-d]
        mmp[d] = float(window_sums.max() / d)
    return mmp


def estimate_from_activities(activities, durations_s=None,
                             watts_key="watts"):
    """
    Stima CP/W' dallo storico: costruisce la curva MMP record su tutte le
    attivita' e fa il fit.

    activities  : lista di dict, ognuno con uno stream di watt (1 Hz).
    durations_s : durate da usare nel fit (default DEFAULT_FIT_DURATIONS).

    Ritorna dict con cp, w_prime, r2, e la curva 'mmp' usata.
    """
    durations_s = durations_s or DEFAULT_FIT_DURATIONS

    # MMP record = massimo su tutte le attivita' per ogni durata
    best = {}
    for act in activities:
        watts = act.get(watts_key)
        if watts is None:
            continue
        mmp = mean_maximal_power(watts, durations_s)
        for d, p in mmp.items():
            best[d] = max(best.get(d, 0.0), p)

    if len(best) < 2:
        raise ValueError("Servono almeno 2 durate con dati per stimare CP/W'.")

    ds = sorted(best.keys())
    ps = [best[d] for d in ds]
    res = fit_cp_wprime(ds, ps)
    res["mmp"] = best
    return res


def estimate_cp_wprime(user=None, activities=None, efforts=None,
                       durations_s=None):
    """
    Punto d'ingresso unico per stimare CP e W'.

    Priorita':
      1) efforts: lista di (durata_s, potenza_w) da test dedicati
      2) activities: storico con stream di watt -> curva MMP + fit
      3) fallback: CP = user.ftp, W' = 20000 J

    Ritorna dict con cp, w_prime, method, e (se disponibile) r2.
    """
    # 1) sforzi da test dedicati
    if efforts:
        ds = [e[0] for e in efforts]
        ps = [e[1] for e in efforts]
        res = fit_cp_wprime(ds, ps)
        res["method"] = "efforts"
        return res

    # 2) dallo storico
    if activities:
        try:
            res = estimate_from_activities(activities, durations_s)
            res["method"] = "activities_mmp"
            return res
        except ValueError:
            pass

    # 3) fallback
    ftp = getattr(user, "ftp", None) if user else None
    cp = float(ftp) if ftp else 250.0
    return {"cp": cp, "w_prime": 20000.0, "r2": float("nan"),
            "method": "fallback (CP=FTP, W'=20kJ)"}


def make_cp_projection(cp0, cp_decay_per_hour=0.0, physio=None,
                       energy_kj_now=0.0, projection_power=None):
    """
    Costruisce una funzione cp_eff(elapsed_abs_s) che proietta la CP affaticata
    a un tempo futuro, replicando la logica del pacing optimizer ma in modo
    indipendente (per uso real-time).

    cp0                : CP nominale [W].
    cp_decay_per_hour  : deriva lineare di CP [W/h].
    physio             : modello fisiologico opzionale (duck-typed: deve avere
                         cp_multiplier(elapsed_s, energy_kj)).
    energy_kj_now      : energia meccanica gia' spesa [kJ] al tempo attuale.
    projection_power   : potenza assunta per stimare l'energia futura [W]
                         (default = cp0). Serve perche' la deplezione di
                         glicogeno dipende dall'energia spesa.

    Ritorna una funzione f(elapsed_abs_s) -> CP_eff [W].
    """
    p_proj = projection_power if projection_power is not None else cp0

    def cp_eff(elapsed_abs_s, energy_kj_at=None):
        cp_t = cp0 - cp_decay_per_hour * (elapsed_abs_s / 3600.0)
        if physio is not None:
            if energy_kj_at is None:
                # stima l'energia futura: quella attuale + potenza proiettata
                energy_kj_at = energy_kj_now + p_proj * elapsed_abs_s / 1000.0
            cp_t = cp_t * physio.cp_multiplier(elapsed_abs_s, energy_kj_at)
        return max(cp_t, 0.4 * cp0)

    return cp_eff


def sustainable_power(cp, wbal_now, durations_s=(60, 300, 600),
                      elapsed_s=0.0, cp_func=None, p_max_hr=None):
    """
    Potenza massima sostenibile per varie durate, dato lo stato ATTUALE di W'bal.

    Modello iperbolico sul serbatoio residuo:  P(t) = CP + W'bal_now / t

    cp           : CP [W] usata se cp_func e' None (valore COSTANTE sulla
                   finestra; va bene per durate brevi).
    wbal_now     : W'bal residuo attuale [J] (>= 0).
    durations_s  : durate [s] per cui calcolare la potenza.
    elapsed_s    : tempo di sforzo gia' trascorso [s] (per proiettare la CP).
    cp_func      : funzione opzionale cp_func(elapsed_abs_s) -> CP_eff. Se data,
                   la CP NON e' costante: viene proiettata a META' finestra
                   (elapsed_s + t/2), cosi' le durate lunghe tengono conto del
                   calo di CP che avverra' durante lo sforzo stesso.
    p_max_hr     : potenza massima dal limite cardiaco [W] (opzionale).
                   Se fornita, la potenza sostenibile e' cappata a questo valore
                   (il cuore non puo' andare oltre FC max, quindi nemmeno i watt).
                   Calcolarla come: twin.power_for_hr(hr_max, elapsed_s).

    Ritorna dict {durata_s: potenza_W}.
    """
    wbal_now = max(float(wbal_now), 0.0)
    out = {}
    for t in durations_s:
        cp_t = cp_func(elapsed_s + t / 2.0) if cp_func is not None else cp
        p = cp_t + wbal_now / t
        if p_max_hr is not None:
            p = min(p, p_max_hr)
        out[int(t)] = p
    return out


def time_to_exhaustion(cp, wbal_now, target_power, elapsed_s=0.0, cp_func=None):
    """
    Tempo stimato prima di esaurire W'bal a una potenza costante > CP.

    Dal modello: t = W'bal_now / (P - CP).  Se P <= CP, sostenibile a lungo
    (ritorna None).

    Se cp_func e' data, la CP viene proiettata: poiche' t dipende da CP e CP
    da t, si itera qualche volta a punto fisso (la CP cala col tempo, quindi
    il margine P-CP cresce e t puo' accorciarsi).

    cp           : CP [W] costante se cp_func e' None.
    wbal_now     : W'bal residuo [J].
    target_power : potenza target [W].
    elapsed_s    : tempo gia' trascorso [s].
    cp_func      : funzione opzionale cp_func(elapsed_abs_s) -> CP_eff.

    Ritorna secondi fino all'esaurimento, o None se P <= CP.
    """
    wbal_now = max(float(wbal_now), 0.0)
    cp_use = cp
    t_est = None
    for _ in range(5):   # punto fisso: CP a meta' della finestra stimata
        if cp_func is not None:
            horizon = elapsed_s + (t_est / 2.0 if t_est else 0.0)
            cp_use = cp_func(horizon)
        if target_power <= cp_use:
            return None
        t_est = wbal_now / (target_power - cp_use)
    return t_est
