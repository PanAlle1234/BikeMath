"""
Ottimizzatore di pacing: dato un percorso (distanza + quota), trova il profilo
di potenza che minimizza il tempo, rispettando la dinamica W'bal del modello
CP / W' (con eventuale affaticamento fisiologico della CP).

Idea:
  - il percorso e' diviso in N segmenti;
  - a ogni segmento si assegna una potenza costante;
  - il forward model del CyclistTwin calcola il tempo di percorrenza;
  - si minimizza il tempo totale con scipy (SLSQP) sotto il vincolo:
      * W'bal (serbatoio anaerobico) non scende mai sotto zero lungo il
        percorso: si svuota sopra CP, si ricarica sotto CP.

Principio atteso (validazione di correttezza): l'ottimo spinge di piu' dove
si va piano (salita) e rilascia dove si va forte (discesa/pianura).
"""

import numpy as np
from scipy.optimize import minimize

G = 9.81


class PacingOptimizer:
    def __init__(self, twin, distance_m, altitude_m, n_segments=20,
                 physio=None, intake=None, v_max_kmh=80.0, v_min_kmh=5.0,
                 a_max_ms2=2.0, a_min_ms2=-4.0, v_pedal_max_kmh=55.0):
        """
        twin            : CyclistTwin (fornisce il modello fisico).
        distance_m      : array distanza cumulata lungo il percorso [m].
        altitude_m      : array quota [m], stessa lunghezza di distance_m.
        n_segments      : numero di segmenti a potenza costante.
        physio          : PhysiologyModel opzionale.
        intake          : IntakeSchedule opzionale (liquidi e carbo ora per ora).
        v_max_kmh       : velocita' massima ammessa [km/h] (default 80).
        v_min_kmh       : velocita' minima ammessa [km/h] (default 5).
        a_max_ms2       : accelerazione massima [m/s^2] (default 2.0).
        a_min_ms2       : decelerazione massima [m/s^2] (default -4.0).
        v_pedal_max_kmh : velocita' oltre la quale non si puo' pedalare
                          efficacemente [km/h] (default 55). In discesa ripida
                          le gambe "girano a vuoto" e non puoi erogare potenza.
                          Nei segmenti dove la velocita' di equilibrio a 0 W
                          supera questa soglia, l'ottimizzatore fissa P = 0.
        """
        self.twin = twin
        self.physio = physio
        self.intake = intake
        self.v_max = v_max_kmh / 3.6   # m/s
        self.v_min = v_min_kmh / 3.6   # m/s
        self.a_max = a_max_ms2         # m/s^2
        self.a_min = a_min_ms2         # m/s^2 (negativo)
        self.v_pedal_max = v_pedal_max_kmh / 3.6  # m/s
        self.distance_m = np.asarray(distance_m, dtype=float)
        self.altitude_m = np.asarray(altitude_m, dtype=float)
        self.n_segments = int(n_segments)

        # confini dei segmenti, equispaziati in distanza
        self.edges = np.linspace(self.distance_m[0], self.distance_m[-1],
                                 self.n_segments + 1)
        # pendenza media e lunghezza di ciascun segmento
        self.seg_slope = np.zeros(self.n_segments)
        self.seg_len = np.zeros(self.n_segments)
        for i in range(self.n_segments):
            d0, d1 = self.edges[i], self.edges[i + 1]
            h0 = np.interp(d0, self.distance_m, self.altitude_m)
            h1 = np.interp(d1, self.distance_m, self.altitude_m)
            self.seg_len[i] = d1 - d0
            self.seg_slope[i] = (h1 - h0) / (d1 - d0) if d1 > d0 else 0.0

    # ------------------------------------------------------------------ #
    # Modello fisico: tempo per percorrere un segmento a potenza costante
    # ------------------------------------------------------------------ #
    def _equilibrium_speed(self, power_w, slope):
        """
        Velocita' di equilibrio [m/s] a potenza e pendenza costanti: risolve
            P*eff = (½·ρ·CdA·v² + Crr·m·g·cosθ + m·g·sinθ) · v
        Funzione liscia (differenziabile), adatta all'ottimizzazione.
        """
        p = self.twin.params
        cos_t = np.cos(np.arctan(slope))
        f_roll = p.crr * p.mass_kg * G * cos_t
        f_slope = p.mass_kg * G * slope
        p_eff = max(power_w, 1e-6) * p.drivetrain_eff
        f_resist = f_roll + f_slope

        # Per salite ripide (f_resist > 0 e dominante), l'aerodinamica conta poco:
        # approssimazione di primo ordine: v ~ P / (f_resist + ½ρCdA·v²)
        # Iterazione di Newton su g(v) = ½ρCdA·v³ + f_resist·v - P = 0
        # Start dalla stima senza aero: v0 = P / f_resist (se f_resist > 0)
        if f_resist > 0:
            v = p_eff / f_resist  # stima iniziale (ignora aerodinamica)
        else:
            # pianura o discesa: start piu' alto
            v = (2 * p_eff / (p.rho * p.cda)) ** (1.0 / 3)

        # 5 iterazioni di Newton bastano per convergere a < 0.01%
        half_rho_cda = 0.5 * p.rho * p.cda
        for _ in range(8):
            fv = half_rho_cda * v**3 + f_resist * v - p_eff
            dfv = 3 * half_rho_cda * v**2 + f_resist
            if dfv <= 0:
                break
            v = v - fv / dfv
            if v < 0.3:
                v = 0.5
                break
        return max(v, 0.5)

    def _segment_time(self, power_w, slope, seg_len):
        """Tempo [s] per coprire seg_len a velocita' di equilibrio, cappata."""
        v_eq = self._equilibrium_speed(power_w, slope)
        v_eq = min(max(v_eq, self.v_min), self.v_max)
        return seg_len / v_eq

    def _is_coasting_segment(self, slope):
        """True se in questo segmento non si puo' pedalare (velocita' a P=0
        supera v_pedal_max: discesa troppo ripida, le gambe girano a vuoto)."""
        v_coast = self._equilibrium_speed(0.0, slope)
        return v_coast >= self.v_pedal_max

    def _power_for_speed(self, v_target, slope):
        """Potenza [W] necessaria per mantenere v_target [m/s] a una pendenza."""
        p = self.twin.params
        cos_t = np.cos(np.arctan(slope))
        f_aero = 0.5 * p.rho * p.cda * v_target**2
        f_roll = p.crr * p.mass_kg * G * cos_t
        f_slope = p.mass_kg * G * slope
        p_wheel = (f_aero + f_roll + f_slope) * v_target
        return max(p_wheel / p.drivetrain_eff, 0.0)

    def total_time(self, powers):
        """Tempo totale [s] per percorrere tutti i segmenti con 'powers'.
        Include il transitorio di velocita' tra segmenti (limitato da a_max/a_min)."""
        t_tot = 0.0
        v_prev = self.v_min   # velocita' iniziale = v_min
        for i in range(self.n_segments):
            v_eq = self._equilibrium_speed(powers[i], self.seg_slope[i])
            v_eq = min(max(v_eq, self.v_min), self.v_max)
            # tempo per il transitorio di velocita' (accelerazione limitata)
            dv = v_eq - v_prev
            if dv > 0:
                t_trans = dv / self.a_max
            elif dv < 0:
                t_trans = abs(dv) / abs(self.a_min)
            else:
                t_trans = 0.0
            # tempo a regime (la parte restante del segmento dopo il transitorio)
            d_trans = 0.5 * (v_prev + v_eq) * t_trans   # distanza nel transitorio
            d_regime = max(self.seg_len[i] - d_trans, 0.0)
            t_regime = d_regime / max(v_eq, self.v_min)
            t_tot += t_trans + t_regime
            v_prev = v_eq
        return t_tot

    # ------------------------------------------------------------------ #
    # CP variabile nel tempo (fatica): deriva lineare + modello fisiologico
    # ------------------------------------------------------------------ #
    def _cp_effective(self, cp0, elapsed_s, energy_kj):
        """
        CP effettiva date il tempo trascorso e l'energia meccanica spesa.

        Combina due contributi:
          - deriva lineare semplice (cp_decay_per_hour del profilo);
          - modello fisiologico opzionale (glicogeno, idratazione, neuro, caldo)
            che fornisce un moltiplicatore <= 1.
        """
        # deriva lineare di base
        decay = getattr(self.twin.user, "cp_decay_per_hour", 0.0) or 0.0
        cp_t = cp0 - decay * (elapsed_s / 3600.0)

        # moltiplicatore fisiologico
        if self.physio is not None:
            cp_t = cp_t * self.physio.cp_multiplier(elapsed_s, energy_kj,
                                                    self.intake)

        return max(cp_t, 0.4 * cp0)

    # ------------------------------------------------------------------ #
    # Dinamica W'bal (Livello 2): serbatoio che si svuota sopra CP e si
    # ricarica sotto CP. Restituisce il livello di W' lungo il percorso.
    # ------------------------------------------------------------------ #
    def _wbal_trace(self, powers, w_prime, cp, tau_recovery=300.0,
                    couple_capacity_to_cp=True):
        """
        Traccia W'bal segmento per segmento (modello di Skiba semplificato).

        Sopra CP:  W'bal diminuisce di (P - CP_eff) * dt  (spesa anaerobica).
        Sotto CP:  W'bal si ricarica verso il TETTO di capacita' con costante
                   di tempo tau_recovery [s] (ricarica esponenziale).

        CP usata in ogni segmento e' quella affaticata (deriva + fisiologia).

        couple_capacity_to_cp: se True, la capacita' massima del serbatoio
            (il tetto di ricarica) scende insieme alla CP: cap = W' * CP_eff/CP.
            Cosi' dopo molte ore non ci si puo' piu' ricaricare al 100% reale,
            anche dopo una discesa: la perdita di CP riduce lo stato di carica.

        Ritorna (wbal_min, wbal_array, cap_array): minimo, profilo del serbatoio
        e profilo del tetto di capacita' (entrambi in joule).
        """
        wbal = w_prime
        trace = np.empty(self.n_segments)
        cap_trace = np.empty(self.n_segments)
        wbal_min = w_prime
        elapsed = 0.0
        energy_kj = 0.0
        for i in range(self.n_segments):
            t_seg = self._segment_time(powers[i], self.seg_slope[i],
                                       self.seg_len[i])
            # CP affaticata a meta' del segmento corrente
            cp_eff = self._cp_effective(cp, elapsed + 0.5 * t_seg,
                                        energy_kj + powers[i] * t_seg / 2000.0)

            # tetto di capacita': scende con la CP (fatica accumulata)
            if couple_capacity_to_cp:
                cap = w_prime * (cp_eff / cp)
            else:
                cap = w_prime
            # se la capacita' si e' ridotta sotto il livello attuale, il
            # serbatoio "perde" l'eccedenza (non puoi conservare piu' del tetto)
            wbal = min(wbal, cap)

            diff = powers[i] - cp_eff
            if diff > 0:
                # spesa anaerobica
                wbal = wbal - diff * t_seg
            else:
                # ricarica esponenziale verso il TETTO di capacita' (non W' pieno)
                wbal = cap - (cap - wbal) * np.exp(-t_seg / tau_recovery)
            trace[i] = wbal
            cap_trace[i] = cap
            wbal_min = min(wbal_min, wbal)
            elapsed += t_seg
            energy_kj += powers[i] * t_seg / 1000.0   # J -> kJ
        return wbal_min, trace, cap_trace

    # ------------------------------------------------------------------ #
    # Ottimizzazione
    # ------------------------------------------------------------------ #
    def optimize(self, p_max=None, p_min=0.0, w_prime=None,
                 tau_recovery=300.0, smoothness=0.05):
        """
        Trova il profilo di potenza che minimizza il tempo, rispettando la
        dinamica W'bal: il serbatoio anaerobico non deve mai scendere sotto
        zero lungo il percorso (si svuota sopra CP, si ricarica sotto CP).

        p_max        : potenza massima per segmento [W] (default 2*CP).
        w_prime      : budget anaerobico [J] (default user.w_prime o 20000).
        tau_recovery : costante di tempo di ricarica di W' sotto CP [s].
        smoothness   : peso della regolarizzazione di morbidezza [0..~1].
                       Penalizza i salti di potenza tra segmenti adiacenti
                       (Sigma (P[i+1]-P[i])^2): valori piu' alti = profilo piu'
                       dolce e fisiologicamente realistico (no gradini bruschi),
                       a costo di un tempo leggermente maggiore. 0 = disattivata.

        Ritorna dict con powers [W], time_s, time_const_s, wbal_trace, ...
        """
        user = self.twin.user
        cp = user.cp or (user.ftp or 250)
        w_prime = w_prime if w_prime is not None else (user.w_prime or 20000.0)
        p_max = p_max if p_max is not None else 3.0 * cp

        # Punto di partenza FEASIBILE: potenza prudente sotto CP, cosi' W'bal
        # parte pieno e non si svuota (evita di partire gia' fuori dal vincolo,
        # importante quando la CP deriva nel tempo).
        x0 = np.full(self.n_segments, 0.85 * float(cp))
        bounds = []
        for i in range(self.n_segments):
            if self._is_coasting_segment(self.seg_slope[i]):
                # discesa troppo ripida: non puoi pedalare (coast = P=0)
                bounds.append((0.0, 0.0))
                x0[i] = 0.0
            else:
                # cap superiore: potenza che produce v_pedal_max a questa
                # pendenza (oltre quella velocita' non riesci a pedalare)
                p_at_vpmax = self._power_for_speed(self.v_pedal_max,
                                                   self.seg_slope[i])
                seg_pmax = min(p_max, max(p_at_vpmax, 0.0))
                bounds.append((p_min, seg_pmax))
                x0[i] = min(x0[i], seg_pmax)

        # METODO A PENALITA': invece di un vincolo rigido (che SLSQP fatica a
        # rispettare quando la CP deriva, perche' min() non e' derivabile e la
        # regione feasibile e' stretta), minimizziamo il tempo PIU' una penalita'
        # che cresce quando W'bal scende sotto zero. La penalita' e' C1-liscia
        # (quadratica sulla violazione), quindi gestibile dall'ottimizzatore.
        penalty_k = 200.0 * self.total_time(x0)   # scala: forte ma non assurda

        # Regolarizzazione di morbidezza: penalizza i salti di potenza tra
        # segmenti adiacenti, normalizzati su CP. Cattura (in modo semplificato)
        # il costo fisiologico delle transizioni brusche (cinetica del VO2) e
        # rende il profilo piu' realistico. Scalata in unita' di tempo.
        smooth_k = smoothness * self.total_time(x0)

        def objective(x):
            t = self.total_time(x)
            wbal_min = self._wbal_trace(x, w_prime, cp, tau_recovery)[0]
            violation = max(0.0, -wbal_min) / w_prime   # frazione di W' sforata
            jerk = np.sum((np.diff(x) / cp) ** 2)        # spigolosita' del profilo
            return t + penalty_k * violation ** 2 + smooth_k * jerk

        res = minimize(objective, x0, method="SLSQP",
                       bounds=bounds,
                       options={"maxiter": 500, "ftol": 1e-4})

        powers_opt = res.x
        wbal_min, wbal_trace, cap_trace = self._wbal_trace(powers_opt, w_prime,
                                                           cp, tau_recovery)

        # --- RIPARAZIONE DI FEASIBILITA' ---
        # Su percorsi lunghi/affaticanti il metodo a penalita' puo' non trovare
        # una soluzione valida (W'bal va molto sotto zero).
        # La riparazione avviene in due passi:
        #
        # PASSO 1 - clip per-segmento alla CP effettiva:
        #   Se un segmento ha P > CP_eff, cap la potenza a CP_eff.
        #   Cosi' nessun segmento scarica il serbatoio piu' di quanto la CP
        #   permette a quella ora, eliminando il crollo di SOC alla fine
        #   causato dalla fatica che abbassa la CP sotto la potenza erogata.
        #
        # PASSO 2 - scalatura uniforme residua:
        #   Se dopo il clip il W'bal e' ancora negativo (segmenti troppo vicini
        #   a CP_eff), si scala tutto uniformemente verso CP*0.85 finche'
        #   W'bal >= 0.
        tol = -0.01 * w_prime

        if wbal_min < tol:
            # Passo 1: calcola CP_eff per ogni segmento e cappa la potenza.
            # IN DISCESA/PIANURA: clip a CP_eff (rilascio, ricarica SOC).
            # IN SALITA: non ridurre sotto la potenza necessaria per v_min
            #   (non ha senso andare a 25 W su una salita e clippare a 10 km/h;
            #    piuttosto mantieni la velocita' minima fisicamente coerente).
            elapsed = 0.0
            energy_kj = 0.0
            cp_eff_per_seg = np.empty(self.n_segments)
            for i in range(self.n_segments):
                t_seg = self._segment_time(powers_opt[i], self.seg_slope[i],
                                           self.seg_len[i])
                cp_eff_per_seg[i] = self._cp_effective(
                    cp, elapsed + 0.5 * t_seg,
                    energy_kj + powers_opt[i] * t_seg / 2000.0)
                elapsed += t_seg
                energy_kj += powers_opt[i] * t_seg / 1000.0

            for i in range(self.n_segments):
                if self.seg_slope[i] <= 0.02:
                    # discesa/pianura/falso piano (<2%): clip a CP_eff (rilascio)
                    powers_opt[i] = min(powers_opt[i], cp_eff_per_seg[i])
                else:
                    # salita vera (>2%): clip a CP_eff ma MAI sotto la potenza
                    # necessaria per v_min (evita potenze irrealistiche)
                    p_vmin = self._power_for_speed(self.v_min, self.seg_slope[i])
                    powers_opt[i] = min(powers_opt[i],
                                        max(cp_eff_per_seg[i], p_vmin))

            wbal_min, wbal_trace, cap_trace = self._wbal_trace(
                powers_opt, w_prime, cp, tau_recovery)

        if wbal_min < tol:
            # Passo 2: scalatura uniforme residua (raramente necessaria dopo il clip)
            lo, hi = 0.0, 1.0
            for _ in range(25):
                mid = 0.5 * (lo + hi)
                wmin_mid = self._wbal_trace(powers_opt * mid, w_prime, cp,
                                            tau_recovery)[0]
                if wmin_mid >= tol:
                    lo = mid
                else:
                    hi = mid
            powers_opt = powers_opt * lo
            wbal_min, wbal_trace, cap_trace = self._wbal_trace(
                powers_opt, w_prime, cp, tau_recovery)

        time_opt = self.total_time(powers_opt)
        time_const = self.total_time(np.full(self.n_segments, float(cp)))

        # feasibilita' finale (dopo eventuale riparazione)
        feasible = wbal_min >= tol
        # per il grafico, azzera residui numerici negativi trascurabili
        wbal_trace = np.clip(wbal_trace, 0.0, w_prime)

        # traccia di CP affaticata + tempo/energia cumulati lungo il percorso
        cp_trace = np.empty(self.n_segments)
        time_trace = np.empty(self.n_segments)    # tempo cumulato a fine segmento [s]
        energy_trace = np.empty(self.n_segments)  # energia cumulata [kJ]
        elapsed = 0.0
        energy_kj = 0.0
        for i in range(self.n_segments):
            t_seg = self._segment_time(powers_opt[i], self.seg_slope[i],
                                       self.seg_len[i])
            cp_trace[i] = self._cp_effective(
                cp, elapsed + 0.5 * t_seg,
                energy_kj + powers_opt[i] * t_seg / 2000.0)
            elapsed += t_seg
            energy_kj += powers_opt[i] * t_seg / 1000.0
            time_trace[i] = elapsed
            energy_trace[i] = energy_kj

        seg_centers = 0.5 * (self.edges[:-1] + self.edges[1:]) / 1000.0
        return {
            "powers": powers_opt,
            "time_s": time_opt,
            "time_const_s": time_const,
            "seg_dist_km": seg_centers,
            "seg_slope": self.seg_slope,
            "wbal_trace": wbal_trace,
            "wbal_soc": 100.0 * wbal_trace / w_prime,   # stato di carica [%]
            "wbal_cap_soc": 100.0 * cap_trace / w_prime,  # tetto di capacita' [%]
            "wbal_min": wbal_min,
            "cp_trace": cp_trace,
            "time_trace": time_trace,
            "energy_trace": energy_trace,
            "cp": cp,
            "w_prime": w_prime,
            "success": bool(res.success),
            "feasible": bool(feasible),
        }

    # ------------------------------------------------------------------ #
    # Validazione col modello dinamico completo del digital twin
    # ------------------------------------------------------------------ #
    def validate_with_twin(self, result, dt=1.0):
        """
        Verifica il profilo di potenza ottimizzato con la DINAMICA COMPLETA.

        L'ottimizzazione usa la velocita' di equilibrio (veloce e liscia, ma
        ignora l'inerzia). Qui ri-simuliamo lo stesso profilo di potenza
        secondo-per-secondo includendo il termine inerziale m*dv/dt (la stessa
        fisica di CyclistTwin.simulate), per ottenere il tempo "vero".

        result : dict restituito da optimize().
        dt     : passo temporale della simulazione [s].

        Ritorna dict con:
            time_dynamic_s : tempo con dinamica completa [s]
            time_equilibrium_s : tempo stimato dall'ottimizzatore (equilibrio)
            diff_s : differenza (dinamico - equilibrio)
            velocity_ms, distance_m, time_s : tracce della simulazione
        """
        p = self.twin.params
        powers = np.asarray(result["powers"], dtype=float)
        total_len = self.distance_m[-1]

        # pendenza puntuale lungo il percorso (per la simulazione fine)
        route_slope = np.gradient(self.altitude_m) / np.maximum(
            np.gradient(self.distance_m), 0.1)
        route_slope = np.clip(route_slope, -0.30, 0.30)

        def power_at(dist):
            """Potenza del segmento in cui cade 'dist'."""
            idx = np.searchsorted(self.edges, dist, side="right") - 1
            idx = min(max(idx, 0), self.n_segments - 1)
            return powers[idx]

        def slope_at(dist):
            return float(np.interp(dist, self.distance_m, route_slope))

        # integrazione dinamica completa (come twin.simulate, ma posizione-dipendente)
        v = 1.0
        dist = 0.0
        t = 0.0
        v_hist, d_hist, t_hist = [v], [dist], [t]
        max_steps = int(8 * 3600 / dt)   # guardia: max 8 ore
        steps = 0
        while dist < total_len and steps < max_steps:
            power = power_at(dist)
            slope = slope_at(dist)
            p_wheel = power * p.drivetrain_eff
            f_prop = p_wheel / max(v, 0.5)
            f_aero = 0.5 * p.rho * p.cda * v**2
            f_roll = p.crr * p.mass_kg * G * np.cos(np.arctan(slope))
            f_slope = p.mass_kg * G * slope
            accel = (f_prop - f_aero - f_roll - f_slope) / p.mass_kg
            accel = min(max(accel, self.a_min), self.a_max)  # cap accelerazione
            v = max(v + accel * dt, self.v_min)
            v = min(v, self.v_max)
            dist += v * dt
            t += dt
            steps += 1
            v_hist.append(v); d_hist.append(dist); t_hist.append(t)

        time_eq = result["time_s"]
        return {
            "time_dynamic_s": t,
            "time_equilibrium_s": time_eq,
            "diff_s": t - time_eq,
            "velocity_ms": np.array(v_hist),
            "distance_m": np.array(d_hist),
            "time_s": np.array(t_hist),
        }
