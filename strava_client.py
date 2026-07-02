"""
Client per la Strava API v3.

Gestisce:
- header di autenticazione con il bearer token
- paginazione automatica delle liste
- rate limit di Strava (HTTP 429): attesa e retry
"""

import time

import requests

API_BASE = "https://www.strava.com/api/v3"


class StravaClient:
    def __init__(self, auth):
        """auth: istanza di StravaAuth che fornisce get_access_token()."""
        self.auth = auth
        self.session = requests.Session()

    def _headers(self):
        return {"Authorization": f"Bearer {self.auth.get_access_token()}"}

    def _get(self, path, params=None):
        """GET con gestione del rate limit (429) e degli errori."""
        url = f"{API_BASE}{path}"
        while True:
            resp = self.session.get(
                url, headers=self._headers(), params=params, timeout=30
            )

            if resp.status_code == 429:
                # Rate limit superato: aspetta fino alla finestra dei 15 minuti.
                wait = self._rate_limit_wait(resp)
                print(f"Rate limit raggiunto. Attendo {wait} secondi...")
                time.sleep(wait)
                continue

            resp.raise_for_status()
            return resp.json()

    @staticmethod
    def _rate_limit_wait(resp):
        """Calcola i secondi da attendere fino alla prossima finestra di 15 min."""
        retry_after = resp.headers.get("Retry-After")
        if retry_after and retry_after.isdigit():
            return int(retry_after)
        # Strava resetta i limiti ogni quarto d'ora.
        now = time.time()
        seconds_into_window = now % (15 * 60)
        return int((15 * 60) - seconds_into_window) + 1

    def _get_paginated(self, path, params=None, per_page=200):
        """Itera su tutte le pagine di un endpoint che restituisce una lista."""
        params = dict(params or {})
        params["per_page"] = per_page
        page = 1
        results = []
        while True:
            params["page"] = page
            batch = self._get(path, params=params)
            if not batch:
                break
            results.extend(batch)
            if len(batch) < per_page:
                break
            page += 1
        return results

    # ----- endpoint specifici ------------------------------------------------
    def get_athlete(self):
        """Profilo dell'atleta autenticato."""
        return self._get("/athlete")

    def get_athlete_stats(self, athlete_id):
        """Statistiche aggregate (totali corsa/bici/nuoto)."""
        return self._get(f"/athletes/{athlete_id}/stats")

    def get_athlete_zones(self):
        """Zone di frequenza cardiaca e potenza."""
        return self._get("/athlete/zones")

    def list_activities(self):
        """Tutte le attivita' dell'atleta (riepilogo)."""
        return self._get_paginated("/athlete/activities")

    def get_activity(self, activity_id):
        """Dettaglio completo di una singola attivita'."""
        return self._get(
            f"/activities/{activity_id}", params={"include_all_efforts": "true"}
        )

    def get_activity_streams(self, activity_id):
        """Stream dettagliati (GPS, tempo, FC, potenza, ecc.) di un'attivita'."""
        keys = (
            "time,distance,latlng,altitude,velocity_smooth,heartrate,"
            "cadence,watts,temp,moving,grade_smooth"
        )
        return self._get(
            f"/activities/{activity_id}/streams",
            params={"keys": keys, "key_by_type": "true"},
        )

    def list_gear(self, gear_id):
        """Dettaglio attrezzatura (bici/scarpe)."""
        return self._get(f"/gear/{gear_id}")
