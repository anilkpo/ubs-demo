import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from http.cookies import SimpleCookie
from unittest.mock import patch

from backend.app import COOKIE_NAME, create_app


class FlaskBackendTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.env = patch.dict(
            os.environ,
            {
                "BOOTSTRAP_ADMIN_EMAIL": "admin@example.test",
                "BOOTSTRAP_ADMIN_PASSWORD": "LocalTestPassword123!",
            },
        )
        self.env.start()
        self.app = create_app(
            database=os.path.join(self.temp_dir.name, "test.db"),
            auth_secret="test-secret-that-is-long-enough-for-hmac",
            frontend_origin="http://localhost:3000",
        )
        self.app.config["TESTING"] = True
        self.client = self.app.test_client()

    def tearDown(self):
        self.env.stop()
        self.temp_dir.cleanup()

    def test_login_authenticates_and_allows_customer_requests(self):
        with self.assertLogs("backend.app", level="INFO") as logs:
            login = self.client.post(
                "/api/auth/login",
                json={"email": "admin@example.test", "password": "LocalTestPassword123!"},
                headers={"Origin": "http://localhost:3000"},
            )
        self.assertEqual(login.status_code, 200)
        self.assertIn("HttpOnly", login.headers["Set-Cookie"])
        self.assertEqual(login.headers["Access-Control-Allow-Credentials"], "true")
        self.assertTrue(any("POST /api/auth/login -> 200" in entry for entry in logs.output))

        customers = self.client.get("/api/customers")
        self.assertEqual(customers.status_code, 200)
        self.assertEqual(customers.get_json(), {"customers": []})

    def test_invalid_password_is_rejected(self):
        response = self.client.post(
            "/api/auth/login",
            json={"email": "admin@example.test", "password": "WrongPassword123!"},
        )
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.get_json()["error"], "Email or password is incorrect.")

    def test_logout_clears_session_and_rejects_later_requests(self):
        login = self.client.post(
            "/api/auth/login",
            json={"email": "admin@example.test", "password": "LocalTestPassword123!"},
        )
        cookies = SimpleCookie()
        cookies.load(login.headers["Set-Cookie"])
        old_token = cookies[COOKIE_NAME].value
        self.assertEqual(self.client.get("/api/auth/me").status_code, 200)

        response = self.client.post("/api/auth/logout")
        self.assertEqual(response.status_code, 200)
        self.assertIn("Max-Age=0", response.headers["Set-Cookie"])
        self.assertEqual(self.client.get("/api/auth/me").status_code, 401)

        self.client.set_cookie(COOKIE_NAME, old_token)
        self.assertEqual(self.client.get("/api/auth/me").status_code, 401)

    def test_customer_creation_validates_and_persists(self):
        self.client.post(
            "/api/auth/login",
            json={"email": "admin@example.test", "password": "LocalTestPassword123!"},
        )
        response = self.client.post(
            "/api/customers",
            json={"name": "Acme", "email": "billing@acme.test"},
        )
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.get_json()["customer"]["name"], "Acme")

        invalid = self.client.post(
            "/api/customers",
            json={"name": "", "email": "not-an-email"},
        )
        self.assertEqual(invalid.status_code, 400)

    def test_invoice_payment_and_pdf_workflows(self):
        self.client.post(
            "/api/auth/login",
            json={"email": "admin@example.test", "password": "LocalTestPassword123!"},
        )
        customer = self.client.post(
            "/api/customers",
            json={"name": "Acme", "email": "billing@acme.test"},
        ).get_json()["customer"]
        invoice_response = self.client.post(
            "/api/invoices",
            json={
                "customerId": customer["id"],
                "dueDate": (datetime.now(timezone.utc) + timedelta(days=14)).isoformat(),
                "items": [{"description": "Consulting", "quantity": 2, "unitPrice": 25}],
            },
        )
        self.assertEqual(invoice_response.status_code, 201)
        invoice = invoice_response.get_json()["invoice"]
        self.assertEqual(invoice["total"], "50.00")

        payment = self.client.post(
            f"/api/invoices/{invoice['id']}/payments",
            json={"amount": 50, "method": "Bank transfer"},
        )
        self.assertEqual(payment.status_code, 201)
        self.assertEqual(self.client.get("/api/invoices").get_json()["invoices"][0]["status"], "PAID")

        pdf = self.client.get(f"/api/invoices/{invoice['id']}/pdf")
        self.assertEqual(pdf.status_code, 200)
        self.assertEqual(pdf.mimetype, "application/pdf")

    def test_admin_settings_and_team_endpoints(self):
        self.client.post(
            "/api/auth/login",
            json={"email": "admin@example.test", "password": "LocalTestPassword123!"},
        )
        settings = self.client.patch(
            "/api/settings",
            json={"businessName": "UBS", "currency": "inr", "taxRate": 8.5},
        )
        self.assertEqual(settings.status_code, 200)
        self.assertEqual(settings.get_json()["settings"]["currency"], "INR")

        created = self.client.post(
            "/api/users",
            json={
                "name": "Billing Teammate",
                "email": "billing@example.test",
                "password": "AnotherPassword123!",
                "role": "BILLING_MANAGER",
            },
        )
        self.assertEqual(created.status_code, 201)
        self.assertEqual(created.get_json()["user"]["role"], "BILLING_MANAGER")
        self.assertEqual(self.client.get("/api/users").status_code, 200)

    def test_malformed_status_and_role_are_validation_errors(self):
        self.client.post(
            "/api/auth/login",
            json={"email": "admin@example.test", "password": "LocalTestPassword123!"},
        )
        status = self.client.patch("/api/invoices/missing", json={"status": []})
        self.assertEqual(status.status_code, 400)
        role = self.client.post(
            "/api/users",
            json={
                "name": "Invalid Teammate",
                "email": "invalid@example.test",
                "password": "AnotherPassword123!",
                "role": {},
            },
        )
        self.assertEqual(role.status_code, 400)


if __name__ == "__main__":
    unittest.main()
