"""
Digital twin del ciclista basato su un modello fisico (non su reti neurali).

Il cuore e' il bilancio delle forze durante la pedalata:

    P / v = ½·ρ·CdA·v²  +  Crr·m·g·cos(θ)  +  m·g·sin(θ)  +  m·(dv/dt)
            \_________/    \_____________/     \_________/     \_______/
              aria          rotolamento          gravita'       inerzia

Da qui derivano due direzioni:

  - inverse:  da (velocita', quota) -> potenza richiesta ai pedali
  - forward:  da (potenza, profilo altimetrico) -> velocita' e tempo

La classe usa un UserProfile per massa, CdA, Crr, ecc. Se sono disponibili
i watt reali (es. da Strava), il metodo `calibra` stima CdA e Crr fittando
i dati, cosi' il twin diventa specifico per l'atleta.
"""

from dataclasses import dataclass

import numpy as np

G = 9.81          # accelerazione di gravita' [m/s^2]
RHO = 1.225       # densita' dell'aria a livello del mare [kg/m^3]
DRIVE_EFF = 0.97  # efficienza della trasmissione (catena/pignoni)


@dataclass
class TwinParams:
    """Parametri fisici del twin (separati cosi' la calibrazione li aggiorna)."""
    mass_kg: float
    cda: float
    crr: float
    rho: float = RHO
    drivetrain_eff: float = DRIVE_EFF


class CyclistTwin:
    def __init__(self, user, rho=RHO, drivetrain_eff=DRIVE_EFF):
        """user: istanza di UserProfile (fornisce massa, cda, crr)."""
        self.user = user
        self.params = TwinParams(
            mass_kg=user.total_mass_kg,
            cda=user.cda,
            crr=user.crr,
            rho=rho,
            drivetrain_eff=drivetrain_eff,
        )

    # ------------------------------------------------------------------ #
    # Utility
    # ------------------------------------------------------------------ #
    @staticmethod
    def _slope_from_altitude(distance_m, altitude_m):
        """
        Pendenza (sin theta ~ tan theta per piccoli angoli) calcolata come
        derivata della quota rispetto alla distanza percorsa.
        """
        distance_m = np.asarray(distance_m, dtype=float)
        altitude_m = np.asarray(altitude_m, dtype=float)
        d_alt = np.gradient(altitude_m)
        d_dist = np.gradient(distance_m)
        with np.errstate(divide="ignore", invalid="ignore"):
            slope = np.where(d_dist > 0.1, d_alt / d_dist, 0.0)
        return np.clip(slope, -0.30, 0.30)   # limita a +/- 30%

    # ------------------------------------------------------------------ #
    # INVERSE: da velocita'/quota -> potenza ai pedali
    # ------------------------------------------------------------------ #
    def power_from_motion(self, velocity_ms, altitude_m=None, distance_m=None,
                          dt=1.0):
        """
        Stima la potenza ai pedali [W] a partire dalla velocita' (m/s) e,
        opzionalmente, dal profilo altimetrico.

        velocity_ms : array di velocita' [m/s], campionata a passo dt secondi.
        altitude_m  : array di quota [m] (per il termine di salita). Opzionale.
        distance_m  : array di distanza cumulata [m]; se manca viene integrata
                      da velocity_ms.
        dt          : passo temporale [s].

        Ritorna un array di potenza [W] (>= 0).
        """
        v = np.asarray(velocity_ms, dtype=float)
        p = self.params

        if distance_m is None:
            distance_m = np.cumsum(v * dt)

        if altitude_m is not None:
            slope = self._slope_from_altitude(distance_m, altitude_m)
        else:
            slope = np.zeros_like(v)

        # accelerazione
        accel = np.gradient(v, dt)

        # forze [N]
        f_aero = 0.5 * p.rho * p.cda * v**2
        f_roll = p.crr * p.mass_kg * G * np.cos(np.arctan(slope))
        f_slope = p.mass_kg * G * slope
        f_inertia = p.mass_kg * accel

        f_tot = f_aero + f_roll + f_slope + f_inertia

        # potenza alla ruota -> ai pedali tenendo conto della trasmissione
        p_wheel = f_tot * v
        p_pedals = p_wheel / p.drivetrain_eff

        # in discesa/frenata la potenza "negativa" non si pedala: azzera.
        return np.clip(p_pedals, 0, None)

    # ------------------------------------------------------------------ #
    # FORWARD: da potenza/profilo -> velocita' e tempo
    # ------------------------------------------------------------------ #
    def simulate(self, power_w, slope, dt=1.0, v0=1.0):
        """
        Integra il moto nel tempo data una potenza ai pedali e una pendenza.

        power_w : array di potenza [W] ai pedali, un valore per passo dt.
        slope   : array di pendenza (sin theta), stessa lunghezza di power_w,
                  oppure uno scalare (pendenza costante).
        dt      : passo temporale [s].
        v0      : velocita' iniziale [m/s] (>0 per evitare divisione per zero).

        Ritorna (velocity_ms, distance_m, time_s).
        """
        power_w = np.asarray(power_w, dtype=float)
        n = len(power_w)
        if np.isscalar(slope):
            slope = np.full(n, float(slope))
        else:
            slope = np.asarray(slope, dtype=float)

        p = self.params
        v = np.empty(n)
        v[0] = max(v0, 0.5)
        dist = np.zeros(n)

        for k in range(1, n):
            vk = v[k - 1]
            # potenza disponibile alla ruota
            p_wheel = power_w[k - 1] * p.drivetrain_eff
            f_propulsiva = p_wheel / max(vk, 0.5)

            f_aero = 0.5 * p.rho * p.cda * vk**2
            f_roll = p.crr * p.mass_kg * G * np.cos(np.arctan(slope[k - 1]))
            f_slope = p.mass_kg * G * slope[k - 1]

            f_netta = f_propulsiva - f_aero - f_roll - f_slope
            accel = f_netta / p.mass_kg

            vk_new = vk + accel * dt
            v[k] = max(vk_new, 0.5)   # non andare sotto ~1.8 km/h
            dist[k] = dist[k - 1] + v[k] * dt

        time_s = np.arange(n) * dt
        return v, dist, time_s

    # ------------------------------------------------------------------ #
    # CALIBRAZIONE: stima CdA e Crr dai watt reali (regressione lineare)
    # ------------------------------------------------------------------ #
    def calibrate(self, velocity_ms, power_w, altitude_m=None, distance_m=None,
                  dt=1.0):
        """
        Calibra CdA e Crr fittando i watt reali con una regressione lineare.

        Il modello e' lineare nei due parametri (CdA, Crr):
            P = CdA · (½·ρ·v³)  +  Crr · (m·g·cosθ·v)  +  noti(salita, inerzia)

        dove i termini di salita e inerzia sono noti e vengono sottratti.
        Risolve ai minimi quadrati e aggiorna self.params.

        Ritorna un dict con i valori stimati e l'R^2 del fit.
        """
        v = np.asarray(velocity_ms, dtype=float)
        P_real = np.asarray(power_w, dtype=float)
        p = self.params

        if distance_m is None:
            distance_m = np.cumsum(v * dt)
        slope = (self._slope_from_altitude(distance_m, altitude_m)
                 if altitude_m is not None else np.zeros_like(v))

        accel = np.gradient(v, dt)

        # potenza alla ruota (i watt ai pedali * efficienza)
        P_wheel = P_real * p.drivetrain_eff

        # termini noti (salita + inerzia) come potenza
        P_slope = p.mass_kg * G * slope * v
        P_inertia = p.mass_kg * accel * v
        P_resto = P_wheel - P_slope - P_inertia   # = aero + rotolamento

        # regressori: colonna aero e colonna rotolamento (in termini di potenza)
        col_aero = 0.5 * p.rho * v**3                       # moltiplica CdA
        col_roll = p.crr * 0   # placeholder, vedi sotto
        col_roll = p.mass_kg * G * np.cos(np.arctan(slope)) * v  # moltiplica Crr

        # usa solo i campioni in movimento e in spinta
        mask = (v > 2.0) & (P_real > 20)
        A = np.column_stack([col_aero[mask], col_roll[mask]])
        b = P_resto[mask]

        # minimi quadrati con vincolo di positivita' tramite clip finale
        coef, *_ = np.linalg.lstsq(A, b, rcond=None)
        cda_fit, crr_fit = coef
        cda_fit = float(np.clip(cda_fit, 0.15, 0.60))
        crr_fit = float(np.clip(crr_fit, 0.002, 0.015))

        # R^2
        pred = A @ coef
        ss_res = np.sum((b - pred) ** 2)
        ss_tot = np.sum((b - b.mean()) ** 2)
        r2 = 1 - ss_res / ss_tot if ss_tot > 0 else float("nan")

        self.params.cda = cda_fit
        self.params.crr = crr_fit
        return {"cda": cda_fit, "crr": crr_fit, "r2": r2, "n_samples": int(mask.sum())}

    # ------------------------------------------------------------------ #
    # FC PREDETTA: modello dinamico di prim'ordine dalla potenza
    # ------------------------------------------------------------------ #
    def predict_hr(self, power_w, dt=1.0, tau=30.0, hr_drift_per_hour=5.0,
                   hr_rest=None, hr_max=None, p_at_hrmax=None):
        """
        Predice la frequenza cardiaca [bpm] a partire dalla potenza.

        Modello: la FC insegue una FC "di equilibrio" HR_ss(P), proporzionale
        alla potenza, con una dinamica di prim'ordine (costante di tempo tau)
        che riproduce il ritardo della risposta cardiaca. In piu' si aggiunge
        una deriva cardiaca lenta (cardiac drift) proporzionale al tempo.

            HR_ss(P) = hr_rest + (hr_max - hr_rest) * (P / p_at_hrmax)
            dHR/dt   = (HR_ss - HR) / tau   + deriva

        power_w           : array di potenza [W].
        dt                : passo temporale [s].
        tau               : costante di tempo della risposta cardiaca [s]
                            (~20-40 s: piu' alto = FC piu' "lenta").
        hr_drift_per_hour : deriva cardiaca [bpm/ora] a sforzo costante.
        hr_rest, hr_max   : se None usa quelli di user (fallback 50 / 190).
        p_at_hrmax        : potenza [W] a cui si raggiunge la FC max. Se None
                            stima da FTP (~FTP/0.91) o usa 400 W.

        Ritorna un array di FC [bpm].
        """
        power_w = np.asarray(power_w, dtype=float)
        n = len(power_w)

        hr_rest = hr_rest if hr_rest is not None else (
            getattr(self.user, "hr_rest", None) or 50)
        hr_max = hr_max if hr_max is not None else (
            getattr(self.user, "hr_max", None) or 190)

        if p_at_hrmax is None:
            ftp = getattr(self.user, "ftp", None)
            p_at_hrmax = (ftp / 0.91) if ftp else 400.0

        # FC di equilibrio in funzione della potenza
        frac = np.clip(power_w / p_at_hrmax, 0, 1.0)
        hr_ss = hr_rest + (hr_max - hr_rest) * frac

        # integrazione di prim'ordine + deriva cardiaca
        drift_per_s = hr_drift_per_hour / 3600.0
        hr = np.empty(n)
        hr[0] = hr_rest + (hr_ss[0] - hr_rest) * 0.5   # parti a meta' strada
        for k in range(1, n):
            dhr = (hr_ss[k] - hr[k - 1]) / tau + drift_per_s
            hr[k] = hr[k - 1] + dhr * dt

        return np.clip(hr, hr_rest, hr_max)

    # ------------------------------------------------------------------ #
    # FC <-> potenza in regime stazionario (per il monitoraggio senza misuratore)
    # ------------------------------------------------------------------ #
    def _hr_params(self, hr_rest, hr_max, p_at_hrmax):
        hr_rest = hr_rest if hr_rest is not None else (
            getattr(self.user, "hr_rest", None) or 50)
        hr_max = hr_max if hr_max is not None else (
            getattr(self.user, "hr_max", None) or 190)
        if p_at_hrmax is None:
            ftp = getattr(self.user, "ftp", None)
            p_at_hrmax = (ftp / 0.91) if ftp else 400.0
        return hr_rest, hr_max, p_at_hrmax

    def hr_steady_state(self, power_w, elapsed_s=0.0, hr_drift_per_hour=5.0,
                        hr_rest=None, hr_max=None, p_at_hrmax=None):
        """
        FC attesa [bpm] mantenendo una potenza costante 'power_w' a regime.

        Utile senza misuratore: dice a che FC corrisponde una certa potenza
        sostenuta. Con elapsed_s > 0 aggiunge la deriva cardiaca accumulata
        (a parita' di potenza, dopo ore la FC e' piu' alta).
        """
        hr_rest, hr_max, p_at_hrmax = self._hr_params(hr_rest, hr_max, p_at_hrmax)
        frac = np.clip(power_w / p_at_hrmax, 0.0, 1.0)
        hr = hr_rest + (hr_max - hr_rest) * frac
        hr = hr + hr_drift_per_hour * (elapsed_s / 3600.0)   # deriva cardiaca
        return float(np.clip(hr, hr_rest, hr_max))

    def power_for_hr(self, hr_bpm, elapsed_s=0.0, hr_drift_per_hour=5.0,
                     hr_rest=None, hr_max=None, p_at_hrmax=None):
        """
        Potenza [W] corrispondente a una certa FC a regime (inverso di
        hr_steady_state). Permette di stimare la potenza dalla sola FC.

        Tiene conto della deriva: a fine sforzo la stessa FC corrisponde a una
        potenza piu' bassa (sei piu' affaticato).
        """
        hr_rest, hr_max, p_at_hrmax = self._hr_params(hr_rest, hr_max, p_at_hrmax)
        hr_corr = hr_bpm - hr_drift_per_hour * (elapsed_s / 3600.0)
        frac = (hr_corr - hr_rest) / (hr_max - hr_rest)
        frac = np.clip(frac, 0.0, 1.0)
        return float(frac * p_at_hrmax)
