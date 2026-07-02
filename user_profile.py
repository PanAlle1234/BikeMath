"""
Profilo dell'utente con i parametri fisiologici e fisici usati nei calcoli.

I parametri obbligatori sono il peso e la frequenza cardiaca massima.
Tutti gli altri sono opzionali: se forniti abilitano calcoli aggiuntivi
(zone di potenza, zone di FC con riserva cardiaca, modello in salita, ecc.).

Esempio:
    from user_profile import UserProfile

    user = UserProfile(
        weight_kg=72,
        hr_max=190,
        ftp=250,            # opzionale
        hr_rest=48,         # opzionale
    )

    print(user.power_to_weight())   # W/kg alla FTP
    print(user.hr_zones())          # zone di frequenza cardiaca
    print(user.power_zones())       # zone di potenza (richiede ftp)
"""

from dataclasses import dataclass
from typing import Optional


@dataclass
class UserProfile:
    # --- Obbligatori ---
    weight_kg: float          # peso corporeo [kg]
    hr_max: int               # frequenza cardiaca massima [bpm]

    # --- Opzionali: fisiologia ---
    ftp: Optional[float] = None        # Functional Threshold Power [W]
    hr_rest: Optional[int] = None      # FC a riposo [bpm]
    lthr: Optional[int] = None         # FC alla soglia lattacida [bpm]
    age: Optional[int] = None          # eta' [anni]
    sex: Optional[str] = None          # "M" / "F"
    height_cm: Optional[float] = None  # altezza [cm]

    # --- Opzionali: bici e modello fisico ---
    bike_weight_kg: float = 8.0   # peso bici + accessori [kg]
    crr: float = 0.005            # coefficiente di rotolamento
    cda: float = 0.32             # CdA: coeff. aerodinamico x area frontale [m^2]
    tire_pressure_bar: Optional[float] = None  # pressione gomme [bar] (opzionale)

    # --- Opzionali: modello Critical Power (per il pacing optimizer) ---
    cp: Optional[float] = None         # Critical Power [W]
    w_prime: Optional[float] = None    # W': serbatoio anaerobico [J]
    cp_decay_per_hour: float = 0.0     # calo di CP per ora di sforzo [W/h]

    # ------------------------------------------------------------------ #
    # Validazione di base
    # ------------------------------------------------------------------ #
    def __post_init__(self):
        if self.weight_kg <= 0:
            raise ValueError("weight_kg deve essere positivo")
        if self.hr_max <= 0:
            raise ValueError("hr_max deve essere positivo")
        if self.sex is not None:
            self.sex = self.sex.upper()
            if self.sex not in ("M", "F"):
                raise ValueError("sex deve essere 'M' o 'F'")
        if self.tire_pressure_bar is not None and self.tire_pressure_bar <= 0:
            raise ValueError("tire_pressure_bar deve essere positivo")

    # ------------------------------------------------------------------ #
    # Valori derivati
    # ------------------------------------------------------------------ #
    @property
    def total_mass_kg(self) -> float:
        """Massa totale (ciclista + bici), usata nei calcoli di potenza."""
        return self.weight_kg + self.bike_weight_kg

    def power_to_weight(self) -> Optional[float]:
        """Rapporto potenza/peso alla FTP [W/kg]. Richiede ftp."""
        if self.ftp is None:
            return None
        return self.ftp / self.weight_kg

    def hr_zones(self):
        """
        Zone di frequenza cardiaca [bpm].

        Usa il metodo della riserva cardiaca (Karvonen) se e' nota hr_rest,
        altrimenti una semplice percentuale della FC max.
        Restituisce un dict {nome_zona: (min, max)}.
        """
        # Limiti superiori delle 5 zone, in frazione dell'intensita'.
        bounds = [0.60, 0.70, 0.80, 0.90, 1.00]
        names = [
            "Z1 Recupero",
            "Z2 Fondo",
            "Z3 Medio",
            "Z4 Soglia",
            "Z5 VO2max",
        ]

        def to_bpm(frac: float) -> int:
            if self.hr_rest is not None:
                # Karvonen: FC = riposo + frazione * (max - riposo)
                return round(self.hr_rest + frac * (self.hr_max - self.hr_rest))
            return round(frac * self.hr_max)

        zones = {}
        lower = to_bpm(0.50)
        for name, upper_frac in zip(names, bounds):
            upper = to_bpm(upper_frac)
            zones[name] = (lower, upper)
            lower = upper + 1
        return zones

    def power_zones(self):
        """
        Zone di potenza secondo il modello di Coggan, in % della FTP.
        Restituisce un dict {nome_zona: (min_W, max_W)}. Richiede ftp.
        """
        if self.ftp is None:
            return None

        # Limiti come frazione della FTP (None = nessun limite superiore).
        spec = [
            ("Z1 Recupero attivo", 0.00, 0.55),
            ("Z2 Resistenza", 0.56, 0.75),
            ("Z3 Tempo", 0.76, 0.90),
            ("Z4 Soglia", 0.91, 1.05),
            ("Z5 VO2max", 1.06, 1.20),
            ("Z6 Capacita' anaerobica", 1.21, 1.50),
            ("Z7 Neuromuscolare", 1.51, None),
        ]

        zones = {}
        for name, lo, hi in spec:
            lo_w = round(lo * self.ftp)
            hi_w = round(hi * self.ftp) if hi is not None else None
            zones[name] = (lo_w, hi_w)
        return zones

    def estimated_hr_max(self) -> Optional[int]:
        """Stima della FC max teorica dall'eta' (Tanaka). Solo informativa."""
        if self.age is None:
            return None
        return round(208 - 0.7 * self.age)

    def summary(self) -> str:
        """Riepilogo leggibile del profilo."""
        lines = [
            "=== Profilo utente ===",
            f"Peso:            {self.weight_kg} kg",
            f"FC max:          {self.hr_max} bpm",
            f"Peso bici:       {self.bike_weight_kg} kg",
            f"Massa totale:    {self.total_mass_kg} kg",
        ]
        if self.ftp is not None:
            lines.append(f"FTP:             {self.ftp} W ({self.power_to_weight():.2f} W/kg)")
        if self.hr_rest is not None:
            lines.append(f"FC riposo:       {self.hr_rest} bpm")
        if self.lthr is not None:
            lines.append(f"LTHR:            {self.lthr} bpm")
        if self.age is not None:
            lines.append(f"Eta':            {self.age} anni (FC max stimata {self.estimated_hr_max()} bpm)")
        if self.tire_pressure_bar is not None:
            lines.append(f"Pressione gomme: {self.tire_pressure_bar} bar")
        return "\n".join(lines)


# Profilo di esempio: modificalo con i tuoi dati.
DEFAULT_USER = UserProfile(
    weight_kg=72,
    hr_max=190,
    ftp=250,
    hr_rest=48,
    bike_weight_kg=8.0,
    tire_pressure_bar=6.5,
)


if __name__ == "__main__":
    user = DEFAULT_USER
    print(user.summary())
    print("\nZone di FC:")
    for name, (lo, hi) in user.hr_zones().items():
        print(f"  {name:16s} {lo:3d}-{hi:3d} bpm")
    if user.power_zones():
        print("\nZone di potenza:")
        for name, (lo, hi) in user.power_zones().items():
            hi_str = f"{hi} W" if hi is not None else "oltre"
            print(f"  {name:26s} {lo:4d}-{hi_str}")
