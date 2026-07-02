"""
Gestione dell'autenticazione OAuth2 con Strava.

Strava usa OAuth2: l'utente deve autorizzare l'app nel browser una volta.
Dopo l'autorizzazione viene rilasciato un access_token (valido ~6 ore) e un
refresh_token (a lunga durata) usato per rinnovare l'access_token.

I token vengono salvati su disco (strava_tokens.json) cosi' le esecuzioni
successive non richiedono di riaprire il browser.
"""

import json
import os
import time
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer

import requests

AUTH_URL = "https://www.strava.com/oauth/authorize"
TOKEN_URL = "https://www.strava.com/oauth/token"
TOKEN_FILE = "strava_tokens.json"

# Scope completi necessari per leggere tutti i dati dell'atleta.
SCOPES = "read,read_all,profile:read_all,activity:read_all"


class _CallbackHandler(BaseHTTPRequestHandler):
    """Handler HTTP che cattura il parametro 'code' restituito da Strava."""

    auth_code = None
    error = None

    def do_GET(self):  # noqa: N802 (nome imposto da BaseHTTPRequestHandler)
        query = urllib.parse.urlparse(self.path).query
        params = urllib.parse.parse_qs(query)

        if "code" in params:
            _CallbackHandler.auth_code = params["code"][0]
            message = "Autorizzazione completata. Puoi chiudere questa scheda."
        else:
            _CallbackHandler.error = params.get("error", ["errore sconosciuto"])[0]
            message = f"Autorizzazione fallita: {_CallbackHandler.error}"

        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(
            f"<html><body><h2>{message}</h2></body></html>".encode("utf-8")
        )

    def log_message(self, *args):
        # Silenzia i log del server HTTP.
        pass


class StravaAuth:
    def __init__(self, client_id, client_secret, port=8000, token_file=TOKEN_FILE):
        self.client_id = str(client_id)
        self.client_secret = str(client_secret)
        self.port = int(port)
        self.token_file = token_file
        self.redirect_uri = f"http://localhost:{self.port}/callback"
        self._tokens = self._load_tokens()

    # ----- persistenza token -------------------------------------------------
    def _load_tokens(self):
        if os.path.exists(self.token_file):
            with open(self.token_file, "r", encoding="utf-8") as f:
                return json.load(f)
        return None

    def _save_tokens(self, tokens):
        self._tokens = tokens
        with open(self.token_file, "w", encoding="utf-8") as f:
            json.dump(tokens, f, indent=2)

    # ----- flusso OAuth ------------------------------------------------------
    def _run_authorization_flow(self):
        """Apre il browser per l'autorizzazione e cattura il codice."""
        params = {
            "client_id": self.client_id,
            "redirect_uri": self.redirect_uri,
            "response_type": "code",
            "approval_prompt": "auto",
            "scope": SCOPES,
        }
        url = f"{AUTH_URL}?{urllib.parse.urlencode(params)}"

        print("Apro il browser per autorizzare l'accesso a Strava...")
        print(f"Se non si apre, vai manualmente a:\n{url}\n")
        webbrowser.open(url)

        # Avvia un server locale temporaneo che riceve il redirect.
        server = HTTPServer(("localhost", self.port), _CallbackHandler)
        _CallbackHandler.auth_code = None
        _CallbackHandler.error = None
        while _CallbackHandler.auth_code is None and _CallbackHandler.error is None:
            server.handle_request()
        server.server_close()

        if _CallbackHandler.error:
            raise RuntimeError(f"Autorizzazione negata: {_CallbackHandler.error}")

        return _CallbackHandler.auth_code

    def _exchange_code_for_tokens(self, code):
        resp = requests.post(
            TOKEN_URL,
            data={
                "client_id": self.client_id,
                "client_secret": self.client_secret,
                "code": code,
                "grant_type": "authorization_code",
            },
            timeout=30,
        )
        resp.raise_for_status()
        self._save_tokens(resp.json())

    def _refresh_tokens(self):
        resp = requests.post(
            TOKEN_URL,
            data={
                "client_id": self.client_id,
                "client_secret": self.client_secret,
                "refresh_token": self._tokens["refresh_token"],
                "grant_type": "refresh_token",
            },
            timeout=30,
        )
        resp.raise_for_status()
        self._save_tokens(resp.json())

    # ----- API pubblica ------------------------------------------------------
    def get_access_token(self):
        """Restituisce un access_token valido, gestendo refresh e primo login."""
        if not self._tokens:
            code = self._run_authorization_flow()
            self._exchange_code_for_tokens(code)
            return self._tokens["access_token"]

        # Rinnova se scaduto (con un margine di 60 secondi).
        if self._tokens.get("expires_at", 0) <= time.time() + 60:
            self._refresh_tokens()

        return self._tokens["access_token"]
