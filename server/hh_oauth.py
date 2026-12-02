"""User-scoped HeadHunter OAuth, with server-side code exchange and token storage."""
from __future__ import annotations

import base64
import hashlib
import os
import re
import secrets
import threading
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode, urlsplit

import requests

from server.interview_training_store import InterviewTrainingStore
from server.job_market import VacancySourceError


CALLBACK_PATH = "/api/interview-training/hh-auth/callback"
AUTHORIZE_URL = "https://hh.ru/oauth/authorize"
TOKEN_URL = "https://api.hh.ru/token"


def valid_redirect_uri(value: str) -> bool:
    try:
        parsed = urlsplit(value)
    except ValueError:
        return False
    return (parsed.path == CALLBACK_PATH and not parsed.username and not parsed.password
            and not parsed.query and not parsed.fragment and bool(parsed.hostname)
            and (parsed.scheme == "https" or
                 (parsed.scheme == "http" and parsed.hostname in ("localhost", "127.0.0.1"))))


class HeadHunterOAuth:
    def __init__(self, store: InterviewTrainingStore, session: requests.Session | None = None):
        self.store = store
        self.session = session or requests.Session()
        self.refresh_lock = threading.Lock()

    def config(self) -> dict:
        return self.store.hh_oauth_config()

    def public_config(self) -> dict:
        config = self.config()
        return {key: config[key] for key in ("client_id", "redirect_uri", "user_agent")} | {
            "secret_configured": bool(config["client_secret"])}

    def configured(self) -> bool:
        config = self.config()
        return all(config[key] for key in ("client_id", "client_secret", "redirect_uri", "user_agent"))

    def save_config(self, *, client_id: str, client_secret: str,
                    redirect_uri: str, user_agent: str) -> dict:
        client_id, client_secret = client_id.strip(), client_secret.strip()
        redirect_uri, user_agent = redirect_uri.strip(), user_agent.strip()
        if not client_id or len(client_id) > 200 or len(client_secret) > 500:
            raise ValueError("Укажите корректные Client ID и Client Secret приложения HeadHunter")
        if not valid_redirect_uri(redirect_uri):
            raise ValueError("Redirect URI должен быть HTTPS-адресом обработчика HeadHunter этого сервера")
        if (not re.search(r"\S+@\S+\.\S+", user_agent) or len(user_agent) > 300
                or "\r" in user_agent or "\n" in user_agent):
            raise ValueError("Укажите User-Agent с контактным адресом электронной почты")
        previous = self.config()
        if not (client_secret or previous["client_secret"]):
            raise ValueError("Укажите Client Secret приложения HeadHunter")
        if previous["client_id"] and client_id != previous["client_id"] and not client_secret:
            raise ValueError("При смене Client ID укажите новый Client Secret")
        self.store.save_hh_oauth_config(client_id=client_id, client_secret=client_secret,
                                        redirect_uri=redirect_uri, user_agent=user_agent)
        return self.public_config()

    def status(self, user_id: int) -> dict:
        token = self.store.hh_token(user_id)
        return {"configured": self.configured(), "connected": token is not None,
                "expires_at": token["expires_at"] if token else None,
                "legacy_token_configured": bool(os.environ.get("AI_ANKI_HH_TOKEN"))}

    def start(self, user_id: int) -> str:
        if not self.configured():
            raise ValueError("Администратор должен настроить приложение HeadHunter")
        config = self.config()
        verifier = secrets.token_urlsafe(48)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest()).rstrip(b"=").decode("ascii")
        expires_at = (datetime.now(timezone.utc) + timedelta(minutes=10)).isoformat()
        state = self.store.create_hh_oauth_state(user_id, verifier, config["redirect_uri"], expires_at)
        return AUTHORIZE_URL + "?" + urlencode({
            "response_type": "code", "client_id": config["client_id"],
            "redirect_uri": config["redirect_uri"], "state": state,
            "code_challenge": challenge, "code_challenge_method": "S256",
        })

    def _exchange(self, data: dict, user_agent: str) -> dict:
        try:
            response = self.session.post(TOKEN_URL, data=data,
                                         headers={"HH-User-Agent": user_agent,
                                                  "Accept": "application/json"}, timeout=15)
            response.raise_for_status()
            payload = response.json()
            access, refresh = payload["access_token"], payload["refresh_token"]
            lifetime = int(payload["expires_in"])
            if not isinstance(access, str) or not access or not isinstance(refresh, str) or not refresh or lifetime < 1:
                raise ValueError("Некорректный ответ HeadHunter")
            return {"access_token": access, "refresh_token": refresh,
                    "expires_at": (datetime.now(timezone.utc) + timedelta(seconds=lifetime)).isoformat()}
        except (requests.RequestException, KeyError, TypeError, ValueError) as exc:
            raise VacancySourceError("Не удалось подтвердить вход в HeadHunter. Повторите попытку.") from exc

    def finish(self, *, state: str, code: str = "", error: str = "") -> bool:
        if not re.fullmatch(r"[A-Za-z0-9_-]{20,200}", state):
            return False
        pending = self.store.consume_hh_oauth_state(state)
        if pending is None or error or not code or len(code) > 2000:
            return False
        config = self.config()
        if not self.configured() or pending["redirect_uri"] != config["redirect_uri"]:
            return False
        tokens = self._exchange({"grant_type": "authorization_code", "client_id": config["client_id"],
                                 "client_secret": config["client_secret"], "redirect_uri": pending["redirect_uri"],
                                 "code": code, "code_verifier": pending["verifier"]}, config["user_agent"])
        self.store.save_hh_token(pending["user_id"], **tokens)
        return True

    def token_for_user(self, user_id: int) -> str:
        with self.refresh_lock:
            token = self.store.hh_token(user_id)
            if token is None:
                return os.environ.get("AI_ANKI_HH_TOKEN", "")
            if datetime.fromisoformat(token["expires_at"]) > datetime.now(timezone.utc):
                return token["access_token"]
            config = self.config()
            if not self.configured():
                raise VacancySourceError("Подключение HeadHunter требует повторной настройки администратором")
            renewed = self._exchange({"grant_type": "refresh_token",
                                       "refresh_token": token["refresh_token"]}, config["user_agent"])
            self.store.save_hh_token(user_id, **renewed)
            return renewed["access_token"]

    def disconnect(self, user_id: int) -> None:
        self.store.delete_hh_token(user_id)
