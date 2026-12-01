"""Registration approval and administrator access control."""
import os
import sqlite3
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from server.auth import UserStore


class AdminRegistrationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = TemporaryDirectory(ignore_cleanup_errors=True)
        with patch.dict(os.environ, {"AI_ANKI_DATA_DIR": cls.data.name}):
            from server import main
        cls.main = main

    @classmethod
    def tearDownClass(cls):
        cls.data.cleanup()

    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = UserStore(Path(self.temp.name) / "users.db")
        self.addCleanup(self.store._db.close)
        replacement = patch.object(self.main, "users", self.store)
        replacement.start()
        self.addCleanup(replacement.stop)
        self.client = TestClient(self.main.app)

    def register(self, username):
        return self.client.post("/api/auth/register",
                                json={"username": username, "password": "secret123", "display_name": username})

    def auth(self, token):
        return {"Authorization": f"Bearer {token}"}

    def test_pending_approval_and_role_access(self):
        first = self.register("first")
        self.assertEqual(first.status_code, 200)
        admin_token = first.json()["token"]
        pending = self.register("student")
        self.assertEqual(pending.json(), {"pending": True, "detail": "Заявка отправлена администратору"})
        self.assertEqual(self.store.count(), 1)
        self.assertEqual(self.client.post("/api/auth/login", json={"username": "student", "password": "secret123"}).status_code, 401)
        self.assertEqual(self.client.get("/api/admin/requests").status_code, 401)
        requests = self.client.get("/api/admin/requests", headers=self.auth(admin_token)).json()["requests"]
        self.assertEqual(len(requests), 1)
        self.assertNotIn("password_hash", requests[0])
        self.assertEqual(self.register("STUDENT").status_code, 400)
        approved = self.client.post(f"/api/admin/requests/{requests[0]['id']}/approve",
                                    headers=self.auth(admin_token))
        self.assertEqual(approved.status_code, 200)
        self.assertFalse(approved.json()["user"]["is_admin"])
        self.assertEqual(self.client.post(f"/api/admin/requests/{requests[0]['id']}/approve",
                                          headers=self.auth(admin_token)).status_code, 409)
        login = self.client.post("/api/auth/login", json={"username": "student", "password": "secret123"})
        student_token = login.json()["token"]
        self.assertEqual(self.client.get("/api/admin/users", headers=self.auth(student_token)).status_code, 403)
        self.assertEqual(self.client.post("/api/admin/users/1/role", headers=self.auth(student_token),
                                          json={"is_admin": False}).status_code, 403)
        users = self.client.get("/api/admin/users", headers=self.auth(admin_token)).json()["users"]
        self.assertEqual(len(users), 2)
        self.assertTrue(all("password_hash" not in item for item in users))
        self.assertEqual(self.client.post("/api/admin/users/1/role", headers=self.auth(admin_token),
                                          json={"is_admin": False}).status_code, 409)
        self.assertEqual(self.client.post("/api/admin/users/2/role", headers=self.auth(admin_token),
                                          json={"is_admin": True}).status_code, 200)
        self.assertEqual(self.client.get("/api/admin/users", headers=self.auth(student_token)).status_code, 200)
        self.assertEqual(self.client.post("/api/admin/users/2/access", headers=self.auth(admin_token),
                                          json={"disabled": True}).status_code, 200)
        self.assertEqual(self.client.get("/api/admin/users", headers=self.auth(student_token)).status_code, 401)
        self.assertEqual(self.client.post("/api/auth/login", json={"username": "student", "password": "secret123"}).status_code, 401)
        self.assertEqual(self.client.post("/api/admin/users/2/access", headers=self.auth(admin_token),
                                          json={"disabled": False}).status_code, 200)
        self.assertEqual(self.client.post("/api/admin/users/1/access", headers=self.auth(admin_token),
                                          json={"disabled": True}).status_code, 409)

    def test_rejection_and_closed_registration(self):
        token = self.register("first").json()["token"]
        request = self.register("visitor")
        self.assertTrue(request.json()["pending"])
        request_id = self.store.pending_requests()[0]["id"]
        self.assertEqual(self.client.delete(f"/api/admin/requests/{request_id}", headers=self.auth(token)).status_code, 200)
        self.assertEqual(self.store.pending_requests(), [])
        self.assertEqual(self.register("visitor").status_code, 200)
        with patch.object(self.main, "REGISTRATION", "closed"):
            self.assertEqual(self.client.post("/api/auth/register", json={
                "username": "closeduser", "password": "secret123"}).status_code, 403)

    def test_existing_database_migrates_without_losing_accounts(self):
        path = Path(self.temp.name) / "old.db"
        db = sqlite3.connect(path)
        try:
            db.execute("CREATE TABLE users (id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT NOT NULL UNIQUE COLLATE NOCASE,"
                       " display_name TEXT NOT NULL DEFAULT '', password_hash TEXT NOT NULL, is_admin INTEGER NOT NULL DEFAULT 0,"
                       " created_at TEXT NOT NULL)")
            db.execute("INSERT INTO users VALUES (1, 'old', 'Old', 'legacy', 1, '2026-01-01')")
            db.commit()
        finally:
            db.close()
        store = UserStore(path)
        self.addCleanup(store._db.close)
        self.assertEqual(store.get(1).username, "old")
        self.assertFalse(store.get(1).disabled)
