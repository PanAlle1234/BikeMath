# BikeMath — Note di design

Documento di riferimento per l'evoluzione verso un'app. Sintetizza cosa è stato
costruito, cosa ci differenzia, e cosa va validato prima di un uso serio.

---

## 1. Cosa abbiamo costruito (stato attuale)

Pipeline completa attorno a un **digital twin fisico** del ciclista:

- **`user_profile.py`** — profilo utente: parametri obbligatori (peso, FC max) e
  opzionali (FTP, FC riposo, LTHR, CdA, Crr, pressione gomme, CP, W',
  `cp_decay_per_hour`). Zone di FC e potenza derivate.
- **`digital_twin.py`** — modello fisico (bilancio delle forze, NON rete neurale):
  - `power_from_motion` (inverse): da velocità+quota → potenza
  - `simulate` (forward, dinamica completa con inerzia): da potenza → velocità/tempo
  - `calibrate`: stima CdA/Crr dai watt reali (regressione lineare)
  - `predict_hr`: FC predetta dalla potenza (risposta di prim'ordine + deriva)
- **`cp_estimation.py`** — stima CP e W' (fit lineare `W = CP·t + W'`; curva MMP
  dallo storico; fallback CP≈FTP).
- **`physiology.py`** — affaticamento fenomenologico: CP_eff = CP · f_glicogeno ·
  f_idratazione · f_neuro · f_caldo. Placeholder (non attivi) per liquidi/carbo.
- **`pacing_optimizer.py`** — ottimizzatore offline del pacing su un GPX:
  - modello a velocità di equilibrio (liscio, veloce) per l'ottimizzazione
  - vincolo W'bal via metodo a penalità
  - CP effettiva affaticata e cumulativa lungo il percorso
  - capacità di W' accoppiata al calo di CP (il "tetto" del SOC scende)
  - regolarizzazione di morbidezza (`smoothness`) per evitare gradini bruschi
  - `validate_with_twin`: ricontrolla il pacing con la dinamica completa
- **`gpx_loader.py` / `gpx_builder.py`** — I/O GPX.
- **`download_strava.py` + `strava_*.py`** — download dati atleta da Strava.

Output chiave per l'utente: **SOC** (stato di carica di W' in %), con tetto
decrescente per la fatica.

---

## 2. Cosa è pratica comune (non ci differenzia)

- **Modello CP/W'** e visualizzazione "batteria" del W'bal: standard.
  Usato da Garmin (Stamina), Xert, GoldenCheetah, WKO, Selfloops, Vekta, ecc.
  Molti lo mostrano già in percentuale.
- **CP ≈ FTP** come approssimazione: prassi diffusa.
- **W'bal in tempo reale / post-attività**: già offerto da molte app.
- **Tetto di recupero che cala nel tempo**: Garmin "Stamina" fa qualcosa di
  simile (recupero verso un baseline decrescente). La nostra idea è allineata
  allo stato dell'arte consumer, non unica.

Fonti consultate: getcadence.app, the5krunner.com, selfloops.com, joinvekta.com,
apps.garmin.com (contenuti rielaborati per conformità licenze).

---

## 3. Cosa ci differenzia (potenziale valore)

1. **Ottimizzatore di pacing PRE-gara su GPX**: pianifica come spendere i watt
   su un percorso noto. Le app comuni mostrano il W'bal *durante/dopo*, non lo
   usano per pianificare. Questo è più vicino ai paper accademici di optimal
   pacing che ai prodotti di massa.
2. **CP che decade per più fattori fisiologici** (glicogeno, caldo,
   disidratazione, neuro) invece di CP fissa.
3. **Capacità di W' accoppiata alla CP** (tetto del SOC che scende): risolve il
   problema "dopo 5 ore una discesa mi riporta al 100%", che il W'bal classico
   ignora.
4. **Personalizzazione**: tutto deriva da un unico `UserProfile`, e il twin si
   calibra sui dati reali dell'atleta (CdA/Crr, e in futuro CP/W' e modello FC).

La combinazione di questi quattro punti è il vero elemento distintivo, più che
ogni singolo pezzo preso da solo.

---

## 4. Cosa va validato (limiti onesti)

> Stato attuale: modelli fisici corretti, ma parametri fisiologici EURISTICI e
> NON validati clinicamente. Demo solida, non strumento prescrittivo.

- **Coefficienti fisiologici** (`physiology.py`): tassi di calo per caldo,
  glicogeno, disidratazione, neuro sono ispirati a range di letteratura ma vanno
  tarati su dati misurati (test di laboratorio, gare con potenza+FC).
- **Accoppiamento capacità-CP** (cap = W'·CP_eff/CP): scelta ragionevole ma
  arbitraria; va confrontata con dati reali di sforzi lunghi.
- **`cp_decay_per_hour`**: valore di default plausibile, da personalizzare.
- **Modello FC** (`tau`, deriva): parametri tipici, non calibrati sull'atleta.
- **Validità del modello CP/W'**: affidabile nella finestra ~2–60 min; fuori da
  lì (sforzi molto lunghi) perde aderenza — proprio dove servono le estensioni
  di fatica che abbiamo aggiunto.
- **Ottimizzazione offline**: assume percorso e condizioni noti in anticipo; non
  è una strategia real-time.

---

## 5. Roadmap proposta

Breve termine:
- [ ] Calibrazione CP/W' automatica dallo storico Strava (curva MMP).
- [ ] Calibrazione del modello FC (`calibrate_hr`) sui dati reali.
- [ ] Esporre i parametri fisiologici e `smoothness` nella cella di setup.

Medio termine:
- [ ] Attivare l'intake (liquidi/carbo) in `physiology.py`: i liquidi riducono la
      disidratazione netta; i carbo rallentano la deplezione di glicogeno
      (limite di assorbimento ~60–90 g/h).
- [ ] Validare i coefficienti su un set di attività reali con potenza+FC.
- [ ] Riferimento "potenza costante feasibile" per un confronto corretto del
      risparmio anche con CP che decade.

Lungo termine (app):
- [ ] SOC in tempo reale durante la pedalata (metrica intuitiva per l'utente).
- [ ] Pacing target dinamico ricalcolato sul percorso residuo.
- [ ] Eventuale strato statistico (gradient boosting) per effetti residui, solo
      DOPO aver saturato il modello fisico — niente reti neurali premature.

---

## 6. Funzionalità real-time (in design)

### 6a. Potenza sostenibile per durata (IMPLEMENTATO)
`cp_estimation.sustainable_power(cp, wbal_now, durations)` e
`time_to_exhaustion(cp, wbal_now, target_power)`.

Dato il **SOC attuale**, dicono quanta potenza l'atleta puo' tenere per 1/5/10
min — come una batteria d'auto che mostra l'autonomia al carico richiesto.
Formula dal modello iperbolico sul serbatoio residuo:

    P(t) = CP + W'bal_now / t          (potenza per durata t)
    t_exh = W'bal_now / (P - CP)       (tempo all'esaurimento se P > CP)

Esempio (CP=215, W'=18kJ): a batteria piena ~515 W per 1', ~245 W per 10';
al 40% ~335 W per 1', ~227 W per 10'. E' la base del "tachimetro di sforzo"
real-time dell'app.

### 6b. Ottimizzatore real-time (DA FARE)
L'ottimizzatore attuale e' OFFLINE (conosce tutto il percorso in anticipo).
Per il real-time serve un approccio a **orizzonte mobile (receding horizon /
MPC)**:
- a ogni istante (o ogni X secondi) ri-ottimizzare SOLO sul percorso residuo
- partendo dal **SOC misurato realmente** (non da quello previsto)
- restituire la potenza target per il tratto immediatamente successivo
Vantaggio: si auto-corregge se l'atleta ha speso piu'/meno del previsto o se
cambiano le condizioni. Richiede che `optimize` sia veloce (ora ~0.3s, ok) e
una gestione dello stato W'bal/SOC aggiornato da sensori.

### 6c. Recupero dipendente dall'intensita' (RAFFINAMENTO)
La ricarica esponenziale gia' implementata cattura "piu' scarico = recupero
piu' veloce in valore assoluto" (rate = (tetto - W'bal)/tau).
Raffinamento dal modello di Skiba: la costante di tempo tau NON e' fissa ma
dipende da quanto si va sotto CP (DCP = CP - P): piu' rilasci, piu' tau e'
piccola e recuperi in fretta. Attualmente tau = 300 s costante. Estensione:
tau = f(DCP) secondo le formule di Skiba 2012.

