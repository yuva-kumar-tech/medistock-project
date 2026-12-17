import json
import os
import tempfile
import unittest

from pathlib import Path
from unittest.mock import Mock, patch

from server import create_app


# ---------------- MEDISTOCK API TESTS ----------------

class MediStockApiTests(unittest.TestCase):

    def setUp(self):

        self.temp_dir = tempfile.TemporaryDirectory()

        self.app = create_app(
            {
                "TESTING": True,
                "SECRET_KEY": "test-secret-key-for-medistock-123456789",
                "DATABASE": str(
                    Path(self.temp_dir.name) / "medistock.sqlite3"
                ),
                "ASSISTANT_PER_HOUR": 2,
            }
        )

        self.client = self.app.test_client()

    def tearDown(self):
        self.temp_dir.cleanup()

    # ---------------- USER REGISTRATION ----------------

    def register(self, username="pharmacist"):

        return self.client.post(
            "/api/auth/register",
            json={
                "username": username,
                "password": "a-correct-horse-battery"
            },
        )

    # ---------------- SAMPLE MEDICINE DATA ----------------

    def sample_data(self):

        return {
            "medicines": [
                {
                    "id": 101,
                    "name": "Paracetamol",
                    "category": "Analgesics",
                    "batch": "P-101",
                    "mfg": "2025-01-01",
                    "expiry": "2027-01-01",
                    "qty": 25,
                    "price": 5.5,
                    "manufacturer": "Example Pharma",
                    "threshold": 10,
                    "barcode": "8901234567890",
                }
            ],
            "reports": [],
            "archived": [],
        }

    # ---------------- TEST REGISTRATION AND LOGIN ----------------

    def test_registration_login_and_account_scoped_data(self):

        registration = self.register()

        self.assertEqual(registration.status_code, 201)

        self.assertIn(
            "HttpOnly",
            registration.headers["Set-Cookie"]
        )

        self.assertIn(
            "SameSite=Lax",
            registration.headers["Set-Cookie"]
        )

        initial = self.client.get("/api/data")

        self.assertEqual(initial.status_code, 200)

        self.assertFalse(initial.json["exists"])

        self.assertEqual(
            initial.json["data"]["medicines"],
            []
        )

        data = self.sample_data()

        saved = self.client.put(
            "/api/data",
            json=data,
            headers={"X-MediStock-Revision": ""}
        )

        self.assertEqual(saved.status_code, 200)

        changed = dict(data)

        changed["medicines"] = [
            dict(data["medicines"][0], qty=30)
        ]

        conflict = self.client.put(
            "/api/data",
            json=changed,
            headers={"X-MediStock-Revision": ""}
        )

        self.assertEqual(conflict.status_code, 409)

        lookup = self.client.post(
            "/api/barcodes/lookup",
            json={"barcode": "8901-2345-67890"}
        )

        self.assertEqual(
            lookup.json["medicines"],
            data["medicines"]
        )

        self.assertEqual(
            self.client.post("/api/auth/logout").status_code,
            200
        )

        second_user = self.register("another_user")

        self.assertEqual(second_user.status_code, 201)

        isolated = self.client.get("/api/data")

        self.assertFalse(isolated.json["exists"])

        self.assertEqual(
            isolated.json["data"]["medicines"],
            []
        )

    # ---------------- TEST LOGOUT ----------------

    def test_logout_uses_post_and_rejects_get(self):

        self.register()

        self.assertEqual(
            self.client.get("/api/auth/logout").status_code,
            405
        )

        self.assertEqual(
            self.client.get("/api/auth/session").status_code,
            200
        )

        self.assertEqual(
            self.client.post("/api/auth/logout").status_code,
            200
        )

        self.assertEqual(
            self.client.get("/api/auth/session").status_code,
            401
        )

    # ---------------- TEST PROTECTED ROUTES ----------------

    def test_protected_routes_reject_anonymous_requests(self):

        self.assertEqual(
            self.client.get("/api/data").status_code,
            401
        )

        self.assertEqual(
            self.client.post(
                "/api/barcodes/lookup",
                json={"barcode": "8901234567890"}
            ).status_code,
            401
        )

        self.assertEqual(
            self.client.post(
                "/api/assistant",
                json={"question": "Hello"}
            ).status_code,
            401
        )

    # ---------------- TEST DUPLICATE INVENTORY ----------------

    def test_invalid_or_duplicate_inventory_ids_are_rejected(self):

        self.register()

        data = self.sample_data()

        data["medicines"].append(
            dict(data["medicines"][0])
        )

        response = self.client.put(
            "/api/data",
            json=data,
            headers={"X-MediStock-Revision": ""}
        )

        self.assertEqual(response.status_code, 400)

        self.assertFalse(
            self.client.get("/api/data").json["exists"]
        )

    # ---------------- TEST WEAK PASSWORD ----------------

    def test_registration_rejects_weak_passwords(self):

        response = self.client.post(
            "/api/auth/register",
            json={
                "username": "pharmacist",
                "password": "shortpass"
            }
        )

        self.assertEqual(response.status_code, 400)

    # ---------------- TEST GEMINI API KEY ----------------

    def test_gemini_missing_key_is_reported(self):

        self.register()

        with patch.dict(os.environ, {}, clear=False):

            os.environ.pop("GEMINI_API_KEY", None)

            response = self.client.post(
                "/api/assistant",
                json={
                    "question": "What is a good study habit?"
                }
            )

        self.assertEqual(response.status_code, 503)

        self.assertIn(
            "GEMINI_API_KEY",
            response.json["error"]
        )

    # ---------------- TEST GEMINI API RESPONSE ----------------

    def test_gemini_proxy_sends_only_the_question(self):

        self.register()

        provider_response = Mock()

        provider_response.__enter__ = Mock(
            return_value=provider_response
        )

        provider_response.__exit__ = Mock(
            return_value=False
        )

        provider_response.read.return_value = json.dumps(
            {
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {
                                    "text": "Use short, focused sessions."
                                }
                            ]
                        }
                    }
                ]
            }
        ).encode()

        with patch.dict(
            os.environ,
            {"GEMINI_API_KEY": "test-server-key"}
        ):

            with patch(
                "server.urlopen",
                return_value=provider_response
            ) as mocked:

                response = self.client.post(
                    "/api/assistant",
                    json={
                        "question": "How can I study more effectively?"
                    }
                )

        self.assertEqual(response.status_code, 200)

        self.assertEqual(
            response.json["answer"],
            "Use short, focused sessions."
        )

        outbound_request = mocked.call_args.args[0]

        self.assertEqual(
            outbound_request.get_header("X-goog-api-key"),
            "test-server-key"
        )

        request_body = json.loads(
            outbound_request.data
        )

        self.assertEqual(
            request_body["contents"][0]["parts"][0]["text"],
            "How can I study more effectively?"
        )

        self.assertNotIn(
            "medicines",
            request_body
        )

    # ---------------- TEST FRONTEND ----------------

    def test_frontend_is_served_by_backend(self):

        index = self.client.get("/")

        script = self.client.get("/app.js")

        try:

            self.assertEqual(index.status_code, 200)

            self.assertEqual(script.status_code, 200)

            self.assertIn(
                b"/api/auth/login",
                script.data
            )

            self.assertIn(
                b'apiRequest("/api/auth/logout",{method:"POST"})',
                script.data
            )

        finally:

            index.close()

            script.close()


# ---------------- RUN TESTS ----------------

if __name__ == "__main__":

    unittest.main(verbosity=2)
