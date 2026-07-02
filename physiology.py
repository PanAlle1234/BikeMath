"""
Modello fenomenologico di affaticamento del ciclista.

ATTENZIONE: questo e' un modello SEMPLIFICATO e NON validato clinicamente.
Usa formule fenomenologiche con coefficienti ispirati a range di letteratura,
pensate per simulazioni "what-if", non per prescrizioni mediche o sportive.

Idea: diversi fattori riducono la Critical Power effettiva durante lo sforzo.
Ognuno produce un moltiplicatore <= 1; la CP effettiva e':

    CP_eff(t) = CP0 * f_glicogeno * f_idratazione * f_neuro * f_caldo

I fattori dipendono dal tempo trascorso, dall'energia meccanica spesa e dai
parametri ambientali/fisiologici.

L'intake (liquidi e carboidrati) e' ora ATTIVO:
- liquidi bevuti [l/h]  -> riducono la disidratazione netta (sudore - bevuto)
- carbo ingeriti [g/h]  -> aumentano la riserva di glicogeno effettiva
  (limite di assorbimento intestinale ~90 g/h = ~1500 kJ/h extra)
"""

from dataclasses import dataclass


@dataclass
class PhysioParams:
    """Parametri del modello di affaticamento (tutti opzionali, con default)."""

    # --- Glicogeno ---
    glycogen_kj: float = 1500.0       # riserva energetica [kJ]
    glycogen_max_penalty: float = 0.25  # calo max di CP a glicogeno esaurito

    # --- Idratazione / sudore ---
    sweat_rate_lph: float = 1.0       # litri di sudore per ora
    body_mass_kg: float = 70.0        # massa corporea [kg]
    dehydration_penalty_per_pct: float = 0.02  # CP persa per % di peso perso
    dehydration_threshold_pct: float = 2.0     # soglia prima che inizi penalita'

    # --- Fatica neuromuscolare ---
    neuro_decay_per_hour: float = 0.03   # frazione di CP persa per ora

    # --- Caldo ---
    temp_c: float = 20.0
    temp_neutral_c: float = 20.0
    heat_penalty_per_deg: float = 0.01
    heat_sweat_boost_per_deg: float = 0.04

    # --- Intake (default 0 = nessuna integrazione) ---
    # Questi sono i valori DEFAULT se non si passa un vettore ora per ora.
    fluid_intake_lph: float = 0.0    # liquidi bevuti [l/h]
    carb_intake_gph: float = 0.0     # carboidrati ingeriti [g/h]


class PhysiologyModel:
    """
    Calcola i fattori di affaticamento dato il tempo trascorso e l'energia
    meccanica cumulata.

    Supporta intake variabile ora per ora tramite `IntakeSchedule`, passato
    a `cp_multiplier` / `factors`.
    """

    def __init__(self, params: PhysioParams):
        self.p = params

    # ---- intake lookup ----------------------------------------------- #
    def _intake(self, elapsed_s, schedule=None):
        """
        Restituisce (fluid_lph, carb_gph) per il momento elapsed_s, tenendo
        conto dell'intake schedule se fornito (altrimenti usa i default).
        """
        if schedule is not None:
            return schedule.at(elapsed_s)
        return self.p.fluid_intake_lph, self.p.carb_intake_gph

    # ---- singoli fattori --------------------------------------------- #
    def _effective_sweat_rate(self):
        """Tasso di sudore lordo [l/h], aumentato dal caldo."""
        p = self.p
        extra = max(p.temp_c - p.temp_neutral_c, 0.0) * p.heat_sweat_boost_per_deg
        return p.sweat_rate_lph * (1.0 + extra)

    def f_hydration(self, elapsed_s, schedule=None):
        """
        Disidratazione: perdita NETTA di fluidi nel tempo.

        Netto = sudore_cumulato - liquidi_bevuti_cumulati.
        I liquidi bevuti vengono integrati ora per ora usando lo schedule.
        """
        p = self.p
        hours = elapsed_s / 3600.0
        sweat_rate = self._effective_sweat_rate()

        if schedule is not None:
            # integra ora per ora
            net = 0.0
            for h in range(int(hours)):
                fluid, _ = schedule.at(h * 3600 + 1800)
                net += max(sweat_rate - fluid, 0.0)
            # frazione di ora rimanente
            frac_h = hours - int(hours)
            if frac_h > 0:
                fluid, _ = schedule.at(int(hours) * 3600 + 1800)
                net += max(sweat_rate - fluid, 0.0) * frac_h
            liters_lost = net
        else:
            intake = p.fluid_intake_lph
            liters_lost = max(sweat_rate - intake, 0.0) * hours

        pct_lost = 100.0 * liters_lost / p.body_mass_kg
        over = max(pct_lost - p.dehydration_threshold_pct, 0.0)
        return max(1.0 - p.dehydration_penalty_per_pct * over, 0.5)

    def f_glycogen(self, energy_kj, elapsed_s=0.0, schedule=None):
        """
        Deplezione glicogeno: CP cala quando l'energia spesa supera la riserva.

        I carboidrati ingeriti aumentano la riserva effettiva ora per ora,
        limitati all'assorbimento massimo di ~90 g/h (~1500 kJ/h extra).
        """
        p = self.p
        hours = elapsed_s / 3600.0
        # carbo_kj accumulati: 1 g carbo ~4 kcal = 16.7 kJ
        if schedule is not None:
            extra_kj = 0.0
            for h in range(int(hours)):
                _, carb = schedule.at(h * 3600 + 1800)
                extra_kj += min(carb, 90.0) * 16.7
            frac_h = hours - int(hours)
            if frac_h > 0:
                _, carb = schedule.at(int(hours) * 3600 + 1800)
                extra_kj += min(carb, 90.0) * 16.7 * frac_h
        else:
            extra_kj = min(p.carb_intake_gph, 90.0) * 16.7 * hours

        effective_reserve = p.glycogen_kj + extra_kj
        if energy_kj <= effective_reserve:
            return 1.0
        excess = energy_kj - effective_reserve
        frac = min(excess / p.glycogen_kj, 1.0)
        return 1.0 - p.glycogen_max_penalty * frac

    def f_neuro(self, elapsed_s):
        """Fatica neuromuscolare: calo lento e lineare col tempo."""
        p = self.p
        return max(1.0 - p.neuro_decay_per_hour * (elapsed_s / 3600.0), 0.5)

    def f_heat(self):
        """Caldo: penalita' costante sopra la temperatura neutra."""
        p = self.p
        over = max(p.temp_c - p.temp_neutral_c, 0.0)
        return max(1.0 - p.heat_penalty_per_deg * over, 0.6)

    # ---- combinato --------------------------------------------------- #
    def cp_multiplier(self, elapsed_s, energy_kj, schedule=None):
        """
        Moltiplicatore complessivo di CP (prodotto dei fattori).

        schedule : IntakeSchedule opzionale (vettori liquidi/carbo ora per ora).
        """
        return (self.f_glycogen(energy_kj, elapsed_s, schedule)
                * self.f_hydration(elapsed_s, schedule)
                * self.f_neuro(elapsed_s)
                * self.f_heat())

    def factors(self, elapsed_s, energy_kj, schedule=None):
        """Restituisce i singoli fattori (utile per i grafici)."""
        return {
            "glicogeno": self.f_glycogen(energy_kj, elapsed_s, schedule),
            "idratazione": self.f_hydration(elapsed_s, schedule),
            "neuro": self.f_neuro(elapsed_s),
            "caldo": self.f_heat(),
            "totale": self.cp_multiplier(elapsed_s, energy_kj, schedule),
        }


class IntakeSchedule:
    """
    Vettore di intake (liquidi e carboidrati) ora per ora.

    Permette di specificare un piano di alimentazione/idratazione diverso
    per ciascuna ora della gara: l'ottimizzatore e il modello fisiologico
    useranno automaticamente il valore corretto per il momento considerato.

    Uso:
        schedule = IntakeSchedule(
            fluid_per_hour=[0.5, 0.6, 0.7, 0.7, 0.8],   # l/h per ora 1,2,...
            carb_per_hour =[40,  50,  60,  60,  60],     # g/h per ora 1,2,...
        )

    Se elapsed_s supera la durata del vettore, si usa l'ultimo valore
    (comportamento "tieni il ritmo fino alla fine").

    Il valore nell'ora N si applica al periodo [N*3600, (N+1)*3600).
    Ora 0 = prima ora (0-1h), ora 1 = seconda ora (1-2h), ecc.
    """

    def __init__(self, fluid_per_hour=None, carb_per_hour=None):
        """
        fluid_per_hour : lista/array di litri bevuti per ora [l/h].
        carb_per_hour  : lista/array di carboidrati ingeriti per ora [g/h].
        Entrambi possono avere lunghezze diverse; il piu' corto si estende
        con l'ultimo valore.
        """
        self.fluid = list(fluid_per_hour or [0.0])
        self.carb = list(carb_per_hour or [0.0])

    def at(self, elapsed_s):
        """
        Ritorna (fluid_lph, carb_gph) per il momento elapsed_s.
        """
        idx = int(elapsed_s // 3600)
        fluid = self.fluid[min(idx, len(self.fluid) - 1)]
        carb = self.carb[min(idx, len(self.carb) - 1)]
        return float(fluid), float(carb)

    def summary(self):
        """Stampa un riepilogo ora per ora."""
        n = max(len(self.fluid), len(self.carb))
        print(f"{'Ora':>4} | {'Fluid (l/h)':>12} | {'Carbo (g/h)':>12}")
        print("-" * 36)
        for i in range(n):
            f = self.fluid[min(i, len(self.fluid) - 1)]
            c = self.carb[min(i, len(self.carb) - 1)]
            print(f"{i+1:4d} | {f:12.2f} | {c:12.1f}")


if __name__ == "__main__":
    # esempio con intake
    params = PhysioParams(temp_c=30, body_mass_kg=70, glycogen_kj=1500)
    model = PhysiologyModel(params)
    sched = IntakeSchedule(fluid_per_hour=[0.0, 0.5, 0.6], carb_per_hour=[0, 40, 60])
    for ore in [0, 1, 2, 3]:
        t = ore * 3600
        kj = 250 * t / 1000
        f = model.factors(t, kj, sched)
        print(f"t={ore}h kJ={kj:4.0f}  " +
              "  ".join(f"{k}={v:.3f}" for k, v in f.items()))
