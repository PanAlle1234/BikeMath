"""
Scarica TUTTI i dati di un ciclista da Strava e li salva in file JSON.

Uso:
    1. Crea un'app su https://www.strava.com/settings/api
    2. Copia .env.example in .env e inserisci CLIENT_ID e CLIENT_SECRET
    3. pip install -r requirements.txt
    4. python download_strava.py

Struttura dell'output (cartella OUTPUT_DIR):
    athlete.json                  profilo atleta
    athlete_stats.json            statistiche aggregate
    athlete_zones.json            zone FC/potenza
    activities_index.json         elenco riepilogativo di tutte le attivita'
    activities/<id>.json          dettaglio completo per attivita'
    streams/<id>.json             stream GPS/sensori per attivita'
    gpx/<id>.gpx                  traccia GPX ricostruita dagli stream
    gear/<id>.json                attrezzatura
"""

import json
import os

from dotenv import load_dotenv

from strava_auth import StravaAuth
from strava_client import StravaClient
from gpx_builder import build_gpx


def save_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def save_text(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def main():
    load_dotenv()

    client_id = os.getenv("STRAVA_CLIENT_ID")
    client_secret = os.getenv("STRAVA_CLIENT_SECRET")
    port = os.getenv("OAUTH_PORT", "8000")
    output_dir = os.getenv("OUTPUT_DIR", "strava_data")

    if not client_id or not client_secret:
        raise SystemExit(
            "Mancano STRAVA_CLIENT_ID / STRAVA_CLIENT_SECRET. "
            "Crea un file .env partendo da .env.example."
        )

    auth = StravaAuth(client_id, client_secret, port=port)
    client = StravaClient(auth)

    # 1) Profilo atleta
    print("Scarico il profilo dell'atleta...")
    athlete = client.get_athlete()
    save_json(os.path.join(output_dir, "athlete.json"), athlete)
    athlete_id = athlete["id"]
    print(f"  Atleta: {athlete.get('firstname', '')} {athlete.get('lastname', '')}")

    # 2) Statistiche e zone
    print("Scarico statistiche e zone...")
    save_json(
        os.path.join(output_dir, "athlete_stats.json"),
        client.get_athlete_stats(athlete_id),
    )
    try:
        save_json(
            os.path.join(output_dir, "athlete_zones.json"),
            client.get_athlete_zones(),
        )
    except Exception as exc:  # le zone richiedono account premium
        print(f"  Zone non disponibili: {exc}")

    # 3) Elenco di tutte le attivita'
    print("Scarico l'elenco di tutte le attivita' (puo' richiedere tempo)...")
    activities = client.list_activities()
    save_json(os.path.join(output_dir, "activities_index.json"), activities)
    print(f"  Trovate {len(activities)} attivita'.")

    # 4) Dettaglio + stream per ogni attivita'
    gear_ids = set()
    for i, summary in enumerate(activities, start=1):
        act_id = summary["id"]
        print(f"  [{i}/{len(activities)}] Attivita' {act_id}...")

        detail = client.get_activity(act_id)
        save_json(os.path.join(output_dir, "activities", f"{act_id}.json"), detail)

        if detail.get("gear_id"):
            gear_ids.add(detail["gear_id"])

        try:
            streams = client.get_activity_streams(act_id)
            save_json(os.path.join(output_dir, "streams", f"{act_id}.json"), streams)

            # Ricostruisci il GPX dagli stream (latlng + altitude + time + FC/cad)
            gpx = build_gpx(
                streams,
                start_date=detail.get("start_date"),
                name=detail.get("name", f"Attività {act_id}"),
            )
            if gpx:
                save_text(os.path.join(output_dir, "gpx", f"{act_id}.gpx"), gpx)
            else:
                print(f"    Nessun GPS per {act_id}: GPX non generato.")
        except Exception as exc:
            print(f"    Stream non disponibili per {act_id}: {exc}")

    # 5) Attrezzatura
    if gear_ids:
        print(f"Scarico {len(gear_ids)} attrezzature...")
        for gid in gear_ids:
            try:
                save_json(
                    os.path.join(output_dir, "gear", f"{gid}.json"),
                    client.list_gear(gid),
                )
            except Exception as exc:
                print(f"  Gear {gid} non disponibile: {exc}")

    print(f"\nFatto. Tutti i dati sono in: {os.path.abspath(output_dir)}")


if __name__ == "__main__":
    main()
