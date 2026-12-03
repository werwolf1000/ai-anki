"""HeadHunter OAuth must keep codes and tokens on the server and scoped to a user."""
from __future__ import annotations

import base64
import hashlib
import threading
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from server.hh_oauth import CALLBACK_PATH, HeadHunterOAuth, valid_redirect_uri
from server.interview_training_store import InterviewTrainingStore
from server.interview_training import build_router


class FakeResponse:
    def __init__(self, payload: dict):
        self.payload = payload

    def raise_for_status(self):
        pass

    def json(self):
        return self.payload


class FakeSession:
    def __init__(self):
        self.calls = []

    def post(self, url, *, data, headers, timeout):
        self.calls.append((url, data, headers, timeout))
        number = len(self.calls)
        return FakeResponse({"access_token": f"access-{number}",
                             "refresh_token": f"refresh-{number}", "expires_in": 3600})


class HeadHunterOAuthTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(__file__).resolve().parent.parent
        self.store = InterviewTrainingStore(Path(self.temp.name) / "interview.db",
                                             root / "decks" / "tracks.json")
        self.session = FakeSession()
        self.auth = HeadHunterOAuth(self.store, self.session)
        self.redirect = "https://anki.example.com" + CALLBACK_PATH

    def tearDown(self):
        self.store.db.close()
        self.temp.cleanup()

    def configure(self):
        self.auth.save_config(client_id="client-id", client_secret="private-secret",
                              redirect_uri=self.redirect, user_agent="AI-Anki/2.0 (admin@example.com)")

    def test_oauth_flow_and_refresh_are_private_and_one_time(self):
        self.configure()
        self.assertNotIn("client_secret", self.auth.public_config())
        url = self.auth.start(1)
        parts = urlsplit(url)
        self.assertEqual(parts.netloc, "hh.ru")
        query = parse_qs(parts.query)
        self.assertEqual(query["code_challenge_method"], ["S256"])
        self.assertEqual(query["redirect_uri"], [self.redirect])
        state = query["state"][0]
        self.assertTrue(self.auth.finish(state=state, code="short-code"))
        self.assertFalse(self.auth.finish(state=state, code="short-code"))
        verifier = self.session.calls[0][1]["code_verifier"]
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        self.assertEqual(query["code_challenge"], [challenge])
        self.assertEqual(self.auth.token_for_user(1), "access-1")
        self.assertFalse(self.auth.status(2)["connected"])
        self.assertIsNone(self.store.hh_token(2))

        past = (datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat()
        self.store.save_hh_token(1, access_token="access-1", refresh_token="refresh-1", expires_at=past)
        self.assertEqual(self.auth.token_for_user(1), "access-2")
        self.assertEqual(self.session.calls[1][1]["grant_type"], "refresh_token")
        self.assertEqual(self.session.calls[1][1]["refresh_token"], "refresh-1")
        self.assertEqual(self.auth.token_for_user(1), "access-2")
        self.assertEqual(len(self.session.calls), 2)
        self.auth.disconnect(1)
        self.assertFalse(self.auth.status(1)["connected"])

    def test_denial_consumes_state_and_bad_redirect_is_rejected(self):
        self.assertFalse(valid_redirect_uri("https://evil.example.com/callback"))
        self.assertFalse(valid_redirect_uri("http://anki.example.com" + CALLBACK_PATH))
        self.assertTrue(valid_redirect_uri("http://localhost:8000" + CALLBACK_PATH))
        self.configure()
        state = parse_qs(urlsplit(self.auth.start(3)).query)["state"][0]
        self.assertFalse(self.auth.finish(state=state, error="access_denied"))
        self.assertFalse(self.auth.finish(state=state, code="later-code"))
        self.assertIsNone(self.store.hh_token(3))
        self.assertEqual(self.session.calls, [])

    def test_changing_app_credentials_disconnects_existing_users(self):
        self.configure()
        self.store.save_hh_token(1, access_token="a", refresh_token="r",
                                 expires_at=(datetime.now(timezone.utc) + timedelta(days=1)).isoformat())
        self.auth.save_config(client_id="new-client", client_secret="new-secret",
                              redirect_uri=self.redirect, user_agent="AI-Anki/2.0 (admin@example.com)")
        self.assertIsNone(self.store.hh_token(1))

    def test_api_allows_only_admin_to_configure_and_links_callback_to_owner(self):
        root = Path(__file__).resolve().parent.parent
        current = SimpleNamespace(user=SimpleNamespace(id=1, is_admin=True))
        services = SimpleNamespace(root=root, data_dir=Path(self.temp.name))
        app = FastAPI()
        with patch("server.interview_training.InterviewTrainingStore", return_value=self.store), \
             patch("server.interview_training.HeadHunterOAuth", return_value=self.auth):
            app.include_router(build_router(services, lambda: current))
        client = TestClient(app)
        base = "/api/interview-training/hh-auth"
        config_body = {
            "client_id": "client-id", "client_secret": "private-secret",
            "redirect_uri": self.redirect, "user_agent": "AI-Anki/2.0 (admin@example.com)"}
        result = client.put(base + "/config", json=config_body)
        self.assertEqual(result.status_code, 200)
        self.assertNotIn("private-secret", result.text)
        current.user.id, current.user.is_admin = 2, False
        self.assertEqual(client.get(base + "/config").status_code, 403)
        self.assertEqual(client.put(base + "/config", json=config_body).status_code, 403)
        url = client.post(base + "/start").json()["url"]
        state = parse_qs(urlsplit(url).query)["state"][0]
        callback = client.get(base + "/callback", params={"state": state, "code": "auth-code"})
        self.assertEqual(callback.status_code, 200)
        self.assertEqual(callback.url.path, base + "/result")
        self.assertNotIn("auth-code", callback.text)
        self.assertTrue(client.get(base + "/status").json()["connected"])
        current.user.id = 1
        self.assertFalse(client.get(base + "/status").json()["connected"])

        used = []
        finished = threading.Event()

        class FakeSource:
            def __init__(self, *, user_agent):
                used.append(user_agent)

            def fetch(self, *_args, **_kwargs):
                finished.set()
                return [], 0

        current.user.id = 2
        with patch("server.interview_training.HeadHunterPublicSource", FakeSource):
            self.assertEqual(client.post("/api/interview-training/market/track:python/refresh").status_code, 200)
            self.assertTrue(finished.wait(2))
            current.user.id = 1
            finished.clear()
            self.assertEqual(client.post("/api/interview-training/market/track:python/refresh").status_code, 200)
            self.assertTrue(finished.wait(2))
        self.assertEqual(used, [config_body["user_agent"], config_body["user_agent"]])


if __name__ == "__main__":
    unittest.main()
