# Strava Downloader

Script Python per scaricare tutti i dati di un ciclista da Strava: profilo,
statistiche, zone, elenco completo delle attività, dettaglio di ogni attività,
gli stream (GPS, frequenza cardiaca, potenza, cadenza, ecc.) e l'attrezzatura.

## Prerequisiti

1. Crea un'applicazione Strava su https://www.strava.com/settings/api
   - **Authorization Callback Domain**: `localhost`
   - Annota **Client ID** e **Client Secret**.
2. Python 3.8+.

## Installazione

```bash
pip install -r requirements.txt
```

Copia `.env.example` in `.env` e inserisci le tue credenziali:

```
STRAVA_CLIENT_ID=12345
STRAVA_CLIENT_SECRET=xxxxxxxxxxxxxxxxxxxxxxxxxxxx
OAUTH_PORT=8000
OUTPUT_DIR=strava_data
```

## Uso

```bash
python download_strava.py
```

Al primo avvio si apre il browser per autorizzare l'accesso. Dopo
l'autorizzazione i token vengono salvati in `strava_tokens.json` e rinnovati
automaticamente alle esecuzioni successive (niente più login manuale).

## Output

Tutti i dati vengono salvati in `OUTPUT_DIR` (default `strava_data/`):

| File | Contenuto |
|------|-----------|
| `athlete.json` | Profilo dell'atleta |
| `athlete_stats.json` | Statistiche aggregate (totali) |
| `athlete_zones.json` | Zone FC/potenza (richiede account premium) |
| `activities_index.json` | Elenco riepilogativo di tutte le attività |
| `activities/<id>.json` | Dettaglio completo di ogni attività |
| `streams/<id>.json` | Stream GPS/sensori di ogni attività |
| `gear/<id>.json` | Dettaglio attrezzatura |

## Note sui limiti (rate limit)

Strava limita le chiamate API (per default 200 ogni 15 minuti e 2000 al
giorno). Lo script rileva l'errore 429 e attende automaticamente la finestra
successiva, quindi per atleti con molte attività il download può richiedere
tempo: lascialo semplicemente lavorare.

## Sicurezza

`.env`, `strava_tokens.json` e la cartella dei dati sono esclusi da Git tramite
`.gitignore`. Non condividere questi file: contengono credenziali e token di
accesso al tuo account.
