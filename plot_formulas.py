# %% [markdown]
# # Plot di formule - stile notebook
#
# Questo e' un normale file .py ma diviso in **celle** con i marcatori `# %%`.
# In Kiro / VS Code puoi eseguire ogni cella separatamente:
#
# - Clicca "Run Cell" sopra ogni `# %%`, oppure
# - Premi `Shift+Enter` con il cursore dentro la cella.
#
# Si apre una finestra interattiva (Python Interactive) dove vengono mostrati
# i grafici, esattamente come in Jupyter.
#
# Requisiti: `pip install numpy matplotlib`

# %%
# --- Setup: importazioni condivise da tutte le celle ---
import numpy as np
import matplotlib.pyplot as plt

# Stile gradevole per i grafici
plt.rcParams["figure.figsize"] = (9, 5)
plt.rcParams["axes.grid"] = True

# %% [markdown]
# ## 1. Plot di una funzione semplice
# Modifica `f(x)` con la formula che vuoi visualizzare.

# %%
x = np.linspace(-10, 10, 500)


def f(x):
    return np.sin(x) * np.exp(-0.1 * x**2)


plt.plot(x, f(x), label="f(x) = sin(x) · e^(-0.1x²)")
plt.title("Funzione personalizzata")
plt.xlabel("x")
plt.ylabel("f(x)")
plt.legend()
plt.show()

# %% [markdown]
# ## 2. Piu' curve sullo stesso grafico
# Confronta diverse formule cambiando i parametri.

# %%
x = np.linspace(0, 4 * np.pi, 500)

for freq in [1, 2, 3]:
    plt.plot(x, np.sin(freq * x), label=f"sin({freq}x)")

plt.title("Confronto di sinusoidi")
plt.xlabel("x")
plt.ylabel("y")
plt.legend()
plt.show()

# %% [markdown]
# ## 3. Esempio ciclistico: potenza necessaria in funzione della velocita'
#
# Modello fisico della potenza richiesta per pedalare in pianura:
#
# P = (F_resistenza + F_aria) · v
#
# dove:
# - resistenza al rotolamento: F_rr = Crr · m · g
# - resistenza aerodinamica:   F_aero = ½ · ρ · CdA · v²

# %%
# Parametri (modificabili)
m = 78.0        # massa totale ciclista + bici [kg]
g = 9.81        # accelerazione di gravita' [m/s²]
Crr = 0.005     # coefficiente di rotolamento
rho = 1.225     # densita' dell'aria [kg/m³]
CdA = 0.32      # coefficiente aerodinamico · area frontale [m²]

# Velocita' da 10 a 50 km/h convertita in m/s
v_kmh = np.linspace(10, 50, 200)
v = v_kmh / 3.6

F_rr = Crr * m * g
F_aero = 0.5 * rho * CdA * v**2
P = (F_rr + F_aero) * v   # potenza in watt

plt.plot(v_kmh, P, color="crimson")
plt.title("Potenza richiesta in pianura")
plt.xlabel("Velocita' [km/h]")
plt.ylabel("Potenza [W]")
plt.show()

# %% [markdown]
# ## 4. Grafico di una formula a due variabili (mappa di calore)
# Utile per visualizzare come la potenza varia con velocita' e pendenza.

# %%
v_kmh = np.linspace(10, 45, 200)
slope_pct = np.linspace(0, 12, 200)   # pendenza in %
V, S = np.meshgrid(v_kmh / 3.6, slope_pct / 100.0)

F_rr = Crr * m * g
F_aero = 0.5 * rho * CdA * V**2
F_slope = m * g * S                    # componente di salita
P_map = (F_rr + F_aero + F_slope) * V

plt.contourf(v_kmh, slope_pct, P_map, levels=30, cmap="viridis")
plt.colorbar(label="Potenza [W]")
plt.title("Potenza vs velocita' e pendenza")
plt.xlabel("Velocita' [km/h]")
plt.ylabel("Pendenza [%]")
plt.show()

# %% [markdown]
# ## 5. Cella libera per le tue formule
# Scrivi qui la tua formula ed eseguila.

# %%
x = np.linspace(-5, 5, 400)
y = x**3 - 3 * x        # <-- cambia questa formula

plt.plot(x, y)
plt.axhline(0, color="black", linewidth=0.8)
plt.axvline(0, color="black", linewidth=0.8)
plt.title("La mia formula")
plt.show()
