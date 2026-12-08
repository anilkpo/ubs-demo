import base64
import hashlib
import hmac
import json
import logging
import math
import os
import re
import sqlite3
import sys
import time
import uuid
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from functools import wraps
from io import BytesIO
from pathlib import Path

import bcrypt
from flask import Flask, current_app, g, jsonify, make_response, request, send_file
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas


ROOT = Path(__file__).resolve().parents[1]
COOKIE_NAME = "billing_session"
ROLES = {"ADMIN", "BILLING_MANAGER", "CSR"}
INVOICE_STATUSES = {"DRAFT", "SENT", "VOID"}
EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def load_project_env():
    env_file = ROOT / ".env"
    if not env_file.exists():
        return
    for line in env_file.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, value = stripped.split("=", 1)
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
            value = value[1:-1]
        os.environ.setdefault(key, value)


def database_path():
    configured = os.environ.get("DATABASE_PATH")
    if configured:
        path = Path(configured)
        return path if path.is_absolute() else ROOT / path

    url = os.environ.get("DATABASE_URL", "file:./dev.db")
    if not url.startswith("file:"):
        raise RuntimeError("The Flask backend currently requires a SQLite DATABASE_URL.")
    relative_path = url[5:].split("?", 1)[0]
    return (ROOT / "prisma" / relative_path).resolve()


def utc_now():
    return datetime.now(timezone.utc)


def iso_now():
    return utc_now().isoformat(timespec="milliseconds").replace("+00:00", "Z")


def parse_datetime(value):
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def json_datetime(value):
    if not value:
        return value
    parsed = parse_datetime(value)
    if not parsed:
        return value
    return parsed.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def row_dict(row, date_fields=(), boolean_fields=()):
    result = dict(row)
    for field in date_fields:
        if field in result:
            result[field] = json_datetime(result[field])
    for field in boolean_fields:
        if field in result:
            result[field] = bool(result[field])
    return result


def new_id():
    return f"c{uuid.uuid4().hex}"


def rounded_money(value):
    return Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def create_schema(connection):
    connection.executescript(
        """
        CREATE TABLE IF NOT EXISTS "RevokedSession" (
            "tokenHash" TEXT NOT NULL PRIMARY KEY,
            "expiresAt" DATETIME NOT NULL,
            "createdAt" DATETIME NOT NULL
        );
        CREATE TABLE IF NOT EXISTS "User" (
            "id" TEXT NOT NULL PRIMARY KEY,
            "name" TEXT NOT NULL,
            "email" TEXT NOT NULL UNIQUE,
            "passwordHash" TEXT NOT NULL,
            "role" TEXT NOT NULL DEFAULT 'CSR',
            "active" BOOLEAN NOT NULL DEFAULT true,
            "createdAt" DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
            "updatedAt" DATETIME NOT NULL
        );
        CREATE TABLE IF NOT EXISTS "Customer" (
            "id" TEXT NOT NULL PRIMARY KEY,
            "name" TEXT NOT NULL,
            "email" TEXT NOT NULL,
            "phone" TEXT,
            "company" TEXT,
            "address" TEXT,
            "notes" TEXT,
            "archived" BOOLEAN NOT NULL DEFAULT false,
            "createdAt" DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
            "updatedAt" DATETIME NOT NULL
        );
        CREATE INDEX IF NOT EXISTS "Customer_name_idx" ON "Customer"("name");
        CREATE INDEX IF NOT EXISTS "Customer_email_idx" ON "Customer"("email");
        CREATE TABLE IF NOT EXISTS "Invoice" (
            "id" TEXT NOT NULL PRIMARY KEY,
            "number" TEXT NOT NULL UNIQUE,
            "customerId" TEXT NOT NULL,
            "status" TEXT NOT NULL DEFAULT 'DRAFT',
            "issueDate" DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
            "dueDate" DATETIME NOT NULL,
            "currency" TEXT NOT NULL DEFAULT 'USD',
            "subtotal" TEXT NOT NULL,
            "taxRate" TEXT NOT NULL DEFAULT '0.00',
            "taxAmount" TEXT NOT NULL,
            "total" TEXT NOT NULL,
            "notes" TEXT,
            "createdAt" DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
            "updatedAt" DATETIME NOT NULL,
            CONSTRAINT "Invoice_customerId_fkey" FOREIGN KEY ("customerId") REFERENCES "Customer" ("id") ON DELETE RESTRICT ON UPDATE CASCADE
        );
        CREATE INDEX IF NOT EXISTS "Invoice_customerId_idx" ON "Invoice"("customerId");
        CREATE INDEX IF NOT EXISTS "Invoice_status_dueDate_idx" ON "Invoice"("status", "dueDate");
        CREATE TABLE IF NOT EXISTS "InvoiceItem" (
            "id" TEXT NOT NULL PRIMARY KEY,
            "invoiceId" TEXT NOT NULL,
            "description" TEXT NOT NULL,
            "quantity" TEXT NOT NULL,
            "unitPrice" TEXT NOT NULL,
            "amount" TEXT NOT NULL,
            CONSTRAINT "InvoiceItem_invoiceId_fkey" FOREIGN KEY ("invoiceId") REFERENCES "Invoice" ("id") ON DELETE CASCADE ON UPDATE CASCADE
        );
        CREATE TABLE IF NOT EXISTS "Payment" (
            "id" TEXT NOT NULL PRIMARY KEY,
            "invoiceId" TEXT NOT NULL,
            "userId" TEXT NOT NULL,
            "amount" TEXT NOT NULL,
            "method" TEXT NOT NULL,
            "reference" TEXT,
            "paidAt" DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
            "createdAt" DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
            CONSTRAINT "Payment_invoiceId_fkey" FOREIGN KEY ("invoiceId") REFERENCES "Invoice" ("id") ON DELETE RESTRICT ON UPDATE CASCADE,
            CONSTRAINT "Payment_userId_fkey" FOREIGN KEY ("userId") REFERENCES "User" ("id") ON DELETE RESTRICT ON UPDATE CASCADE
        );
        CREATE INDEX IF NOT EXISTS "Payment_invoiceId_idx" ON "Payment"("invoiceId");
        CREATE TABLE IF NOT EXISTS "BillingSettings" (
            "id" INTEGER NOT NULL PRIMARY KEY DEFAULT 1,
            "businessName" TEXT NOT NULL DEFAULT 'UBS Billing',
            "currency" TEXT NOT NULL DEFAULT 'USD',
            "taxRate" TEXT NOT NULL DEFAULT '0.00',
            "updatedAt" DATETIME NOT NULL
        );
        """
    )
    connection.execute(
        'INSERT OR IGNORE INTO "BillingSettings" ("id", "businessName", "currency", "taxRate", "updatedAt") VALUES (1, ?, ?, ?, ?)',
        ("UBS Billing", "USD", "0.00", iso_now()),
    )


def connect_database(path):
    if str(path) != ":memory:":
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(str(path), timeout=10)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA busy_timeout = 10000")
    return connection


def bootstrap_admin(connection):
    email = os.environ.get("BOOTSTRAP_ADMIN_EMAIL", "admin@example.com").strip().lower()
    existing = connection.execute('SELECT "id" FROM "User" WHERE "email" = ?', (email,)).fetchone()
    if existing:
        return
    password = os.environ.get("BOOTSTRAP_ADMIN_PASSWORD")
    user_count = connection.execute('SELECT COUNT(*) FROM "User"').fetchone()[0]
    if not password:
        if user_count == 0:
            raise RuntimeError("Set BOOTSTRAP_ADMIN_PASSWORD (at least 12 characters) to create the first administrator.")
        return
    if len(password) < 12:
        raise RuntimeError("BOOTSTRAP_ADMIN_PASSWORD must contain at least 12 characters.")
    now = iso_now()
    connection.execute(
        'INSERT INTO "User" ("id", "name", "email", "passwordHash", "role", "active", "createdAt", "updatedAt") VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
        (
            new_id(),
            "System Admin",
            email,
            bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt(rounds=12)).decode("ascii"),
            "ADMIN",
            True,
            now,
            now,
        ),
    )


def encode_segment(value):
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")


def decode_segment(value):
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


def encode_session(user, secret):
    issued_at = int(time.time())
    header = encode_segment(json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode())
    payload = encode_segment(
        json.dumps(
            {
                "id": user["id"],
                "name": user["name"],
                "email": user["email"],
                "role": user["role"],
                "iat": issued_at,
                "exp": issued_at + 8 * 60 * 60,
            },
            separators=(",", ":"),
        ).encode()
    )
    signed = f"{header}.{payload}".encode("ascii")
    signature = hmac.new(secret.encode("utf-8"), signed, hashlib.sha256).digest()
    return f"{header}.{payload}.{encode_segment(signature)}"


def decode_session(token, secret):
    try:
        header_part, payload_part, signature_part = token.split(".")
        header = json.loads(decode_segment(header_part))
        payload = json.loads(decode_segment(payload_part))
        if header.get("alg") != "HS256":
            return None
        signed = f"{header_part}.{payload_part}".encode("ascii")
        expected = hmac.new(secret.encode("utf-8"), signed, hashlib.sha256).digest()
        if not hmac.compare_digest(expected, decode_segment(signature_part)):
            return None
        if not isinstance(payload.get("exp"), int) or payload["exp"] <= int(time.time()):
            return None
        if not all(isinstance(payload.get(key), str) for key in ("id", "name", "email", "role")):
            return None
        if payload["role"] not in ROLES:
            return None
        return payload
    except (ValueError, TypeError, KeyError, json.JSONDecodeError):
        return None


def public_user(row, include_created=False):
    fields = ("id", "name", "email", "role", "active")
    result = {field: row[field] for field in fields}
    result["active"] = bool(result["active"])
    if include_created:
        result["createdAt"] = json_datetime(row["createdAt"])
    return result


def get_db():
    if "db" not in g:
        g.db = connect_database(current_app.config["DATABASE_PATH"])
    return g.db


def current_user():
    token = request.cookies.get(COOKIE_NAME)
    if not token:
        return None
    payload = decode_session(token, g.auth_secret)
    if not payload:
        return None
    db = get_db()
    token_hash = hashlib.sha256(token.encode("ascii")).hexdigest()
    revoked = db.execute(
        'SELECT 1 FROM "RevokedSession" WHERE "tokenHash" = ? AND "expiresAt" > ?',
        (token_hash, iso_now()),
    ).fetchone()
    if revoked:
        return None
    row = db.execute(
        'SELECT "id", "name", "email", "role", "active" FROM "User" WHERE "id" = ?',
        (payload["id"],),
    ).fetchone()
    if not row or not row["active"] or row["role"] not in ROLES:
        return None
    return public_user(row)


def require_login(handler):
    @wraps(handler)
    def wrapped(*args, **kwargs):
        user = current_user()
        if not user:
            return jsonify(error="Authentication required."), 401
        g.user = user
        return handler(*args, **kwargs)
    return wrapped


def require_admin(handler):
    @wraps(handler)
    @require_login
    def wrapped(*args, **kwargs):
        if g.user["role"] != "ADMIN":
            return jsonify(error="You do not have permission to perform this action."), 403
        return handler(*args, **kwargs)
    return wrapped


def json_body():
    value = request.get_json(silent=True)
    return value if isinstance(value, dict) else None


def normalize_required_string(data, key, minimum=1, maximum=None):
    value = data.get(key)
    if not isinstance(value, str):
        return None
    value = value.strip()
    if len(value) < minimum or (maximum is not None and len(value) > maximum):
        return None
    return value


def normalize_optional_string(data, key, maximum):
    value = data.get(key)
    if value is None:
        return None, True
    if not isinstance(value, str):
        return None, False
    value = value.strip()
    if len(value) > maximum:
        return None, False
    return value, True


def valid_email(value):
    return isinstance(value, str) and len(value) <= 254 and EMAIL_PATTERN.fullmatch(value) is not None


def customer_values(data):
    name = normalize_required_string(data, "name", 1, 120)
    email = normalize_required_string(data, "email", 1, 254)
    if not name or not valid_email(email):
        return None
    values = {"name": name, "email": email}
    for key, limit in (("phone", 40), ("company", 120), ("address", 500), ("notes", 2000)):
        value, valid = normalize_optional_string(data, key, limit)
        if not valid:
            return None
        values[key] = value
    return values


def invoice_result(connection, row):
    invoice = row_dict(row, date_fields=("issueDate", "dueDate", "createdAt", "updatedAt"))
    customer = connection.execute('SELECT * FROM "Customer" WHERE "id" = ?', (row["customerId"],)).fetchone()
    invoice["customer"] = row_dict(customer, date_fields=("createdAt", "updatedAt"))
    invoice["items"] = [
        row_dict(item)
        for item in connection.execute(
            'SELECT * FROM "InvoiceItem" WHERE "invoiceId" = ? ORDER BY rowid',
            (row["id"],),
        ).fetchall()
    ]
    invoice["payments"] = [
        row_dict(payment, date_fields=("paidAt", "createdAt"))
        for payment in connection.execute(
            'SELECT * FROM "Payment" WHERE "invoiceId" = ? ORDER BY "paidAt", "createdAt"',
            (row["id"],),
        ).fetchall()
    ]
    return invoice


def make_invoice_status(total, paid, due_date):
    if paid >= total:
        return "PAID"
    if paid > 0:
        return "PARTIALLY_PAID"
    due = parse_datetime(due_date)
    if due and due < utc_now():
        return "OVERDUE"
    return "SENT"


def currency_amount(value, currency):
    symbols = {"USD": "$", "CAD": "CA$", "AUD": "A$", "EUR": "€", "GBP": "£", "INR": "₹", "JPY": "¥"}
    symbol = symbols.get(currency, f"{currency} ")
    return f"{symbol}{value:,.2f}"


def pdf_text(value):
    return str(value).encode("latin-1", "replace").decode("latin-1")


def create_invoice_pdf(invoice):
    output = BytesIO()
    pdf = canvas.Canvas(output, pagesize=letter)
    _, height = letter
    navy = (0.08, 0.16, 0.27)
    muted = (0.39, 0.45, 0.52)

    def draw(text, x, y, size=11, bold=False, color=navy):
        pdf.setFillColorRGB(*color)
        pdf.setFont("Helvetica-Bold" if bold else "Helvetica", size)
        pdf.drawString(x, y, pdf_text(text))

    def date_label(value):
        parsed = parse_datetime(value)
        return parsed.strftime("%b %d, %Y") if parsed else str(value)

    draw("UBS", 48, height - 57, 13, True)
    draw("INVOICE", 420, height - 63, 24, True)
    draw(invoice["number"], 420, height - 84, 11, color=muted)
    draw("BILL TO", 48, height - 130, 9, True, muted)
    customer = invoice["customer"]
    draw(customer["name"], 48, height - 150, 13, True)
    draw(customer["email"], 48, height - 167, 10, color=muted)
    if customer.get("company"):
        draw(customer["company"], 48, height - 184, 10, color=muted)
    if customer.get("address"):
        draw(customer["address"][:80], 48, height - 201, 10, color=muted)
    draw(f"Issued {date_label(invoice['issueDate'])}", 420, height - 130, 10)
    draw(f"Due {date_label(invoice['dueDate'])}", 420, height - 148, 10)

    def table_header(top):
        pdf.setStrokeColorRGB(0.86, 0.89, 0.92)
        pdf.line(48, top, 564, top)
        draw("DESCRIPTION", 48, top - 19, 9, True, muted)
        draw("QTY", 338, top - 19, 9, True, muted)
        draw("PRICE", 405, top - 19, 9, True, muted)
        draw("AMOUNT", 492, top - 19, 9, True, muted)

    table_header(height - 227)
    y = height - 272
    for item in invoice["items"]:
        if y < 210:
            pdf.showPage()
            y = height - 57
            table_header(height - 32)
            y -= 57
        draw(item["description"][:48], 48, y, 10)
        draw(str(Decimal(item["quantity"]).normalize()), 338, y, 10)
        draw(currency_amount(float(item["unitPrice"]), invoice["currency"]), 405, y, 10)
        draw(currency_amount(float(item["amount"]), invoice["currency"]), 492, y, 10)
        y -= 25

    paid = sum(Decimal(payment["amount"]) for payment in invoice["payments"])
    y -= 15
    pdf.setStrokeColorRGB(0.86, 0.89, 0.92)
    pdf.line(350, y, 564, y)
    y -= 22
    draw("Subtotal", 370, y, 10, color=muted)
    draw(currency_amount(float(invoice["subtotal"]), invoice["currency"]), 492, y, 10)
    y -= 19
    draw(f"Tax ({Decimal(invoice['taxRate']).normalize()}%)", 370, y, 10, color=muted)
    draw(currency_amount(float(invoice["taxAmount"]), invoice["currency"]), 492, y, 10)
    y -= 24
    draw("TOTAL", 370, y, 11, True)
    draw(currency_amount(float(invoice["total"]), invoice["currency"]), 492, y, 11, True)
    if paid > 0:
        y -= 20
        draw("Paid", 370, y, 10, color=muted)
        draw(currency_amount(float(paid), invoice["currency"]), 492, y, 10)
        y -= 20
        draw("Balance due", 370, y, 11, True)
        balance = max(Decimal("0"), Decimal(invoice["total"]) - paid)
        draw(currency_amount(float(balance), invoice["currency"]), 492, y, 11, True)
    if invoice.get("notes"):
        draw(f"Note: {invoice['notes'][:120]}", 48, 82, 9, color=muted)
    draw("Thank you for your business.", 48, 52, 10)
    pdf.save()
    output.seek(0)
    return output


def create_app(database=None, auth_secret=None, frontend_origin=None):
    load_project_env()
    path = database if database is not None else database_path()
    secret = auth_secret if auth_secret is not None else os.environ.get("AUTH_SECRET", "")
    if len(secret) < 32:
        raise RuntimeError("AUTH_SECRET must contain at least 32 characters.")

    app = Flask(__name__)
    app.config["DATABASE_PATH"] = path
    app.config["AUTH_SECRET"] = secret
    app.config["FRONTEND_ORIGIN"] = frontend_origin or os.environ.get("FRONTEND_ORIGIN", "http://localhost:3000")
    app.config["COOKIE_SECURE"] = os.environ.get("COOKIE_SECURE", "").lower() == "true"

    connection = connect_database(path)
    try:
        create_schema(connection)
        bootstrap_admin(connection)
        connection.commit()
    finally:
        connection.close()

    logging.basicConfig(
        level=logging.INFO,
        stream=sys.stdout,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    @app.before_request
    def start_request_timer():
        g.request_started_at = time.perf_counter()
        g.auth_secret = app.config["AUTH_SECRET"]

    @app.after_request
    def add_cors_and_log(response):
        origin = request.headers.get("Origin")
        if origin == app.config["FRONTEND_ORIGIN"]:
            response.headers["Access-Control-Allow-Origin"] = origin
            response.headers["Access-Control-Allow-Credentials"] = "true"
            response.headers["Access-Control-Allow-Headers"] = "Content-Type"
            response.headers["Access-Control-Allow-Methods"] = "GET, POST, PATCH, DELETE, OPTIONS"
            response.headers.add("Vary", "Origin")
        elapsed_ms = (time.perf_counter() - g.get("request_started_at", time.perf_counter())) * 1000
        app.logger.info("%s %s -> %s (%.1f ms)", request.method, request.path, response.status_code, elapsed_ms)
        return response

    @app.teardown_appcontext
    def close_database(error=None):
        connection = g.pop("db", None)
        if connection is not None:
            if error is None:
                connection.commit()
            else:
                connection.rollback()
            connection.close()

    @app.route("/api/<path:_path>", methods=["OPTIONS"])
    def options(_path):
        return make_response("", 204)

    @app.get("/api/auth/me")
    def auth_me():
        user = current_user()
        if not user:
            return jsonify(user=None), 401
        row = get_db().execute(
            'SELECT "id", "name", "email", "role", "active" FROM "User" WHERE "id" = ?',
            (user["id"],),
        ).fetchone()
        return jsonify(user=public_user(row))

    @app.post("/api/auth/login")
    def auth_login():
        data = json_body()
        email = data.get("email") if data else None
        password = data.get("password") if data else None
        if not valid_email(email) or not isinstance(password, str) or not password:
            return jsonify(error="Enter a valid email and password."), 400
        row = get_db().execute(
            'SELECT * FROM "User" WHERE "email" = ?',
            (email.lower(),),
        ).fetchone()
        password_matches = False
        if row and row["active"] and row["role"] in ROLES:
            try:
                password_matches = bcrypt.checkpw(password.encode("utf-8"), row["passwordHash"].encode("ascii"))
            except (ValueError, TypeError):
                password_matches = False
        if not password_matches:
            return jsonify(error="Email or password is incorrect."), 401
        response = jsonify(user=public_user(row))
        response.set_cookie(
            COOKIE_NAME,
            encode_session(public_user(row), app.config["AUTH_SECRET"]),
            httponly=True,
            secure=app.config["COOKIE_SECURE"],
            samesite="Lax",
            path="/",
            max_age=8 * 60 * 60,
        )
        return response

    @app.post("/api/auth/logout")
    def auth_logout():
        token = request.cookies.get(COOKIE_NAME)
        payload = decode_session(token, app.config["AUTH_SECRET"]) if token else None
        if token and payload:
            db = get_db()
            db.execute('DELETE FROM "RevokedSession" WHERE "expiresAt" <= ?', (iso_now(),))
            db.execute(
                'INSERT OR IGNORE INTO "RevokedSession" ("tokenHash", "expiresAt", "createdAt") VALUES (?, ?, ?)',
                (
                    hashlib.sha256(token.encode("ascii")).hexdigest(),
                    datetime.fromtimestamp(payload["exp"], timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
                    iso_now(),
                ),
            )
        response = jsonify(ok=True)
        response.set_cookie(
            COOKIE_NAME,
            "",
            httponly=True,
            secure=app.config["COOKIE_SECURE"],
            samesite="Lax",
            path="/",
            max_age=0,
        )
        return response

    @app.get("/api/customers")
    @require_login
    def customers_list():
        rows = get_db().execute(
            'SELECT * FROM "Customer" WHERE "archived" = 0 ORDER BY "createdAt" DESC'
        ).fetchall()
        customers = [row_dict(row, date_fields=("createdAt", "updatedAt"), boolean_fields=("archived",)) for row in rows]
        return jsonify(customers=customers)

    @app.post("/api/customers")
    @require_login
    def customers_create():
        data = json_body()
        values = customer_values(data) if data else None
        if not values:
            return jsonify(error="Check the customer details and try again."), 400
        now = iso_now()
        customer_id = new_id()
        db = get_db()
        db.execute(
            'INSERT INTO "Customer" ("id", "name", "email", "phone", "company", "address", "notes", "createdAt", "updatedAt") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)',
            (customer_id, values["name"], values["email"], values["phone"], values["company"], values["address"], values["notes"], now, now),
        )
        row = db.execute('SELECT * FROM "Customer" WHERE "id" = ?', (customer_id,)).fetchone()
        return jsonify(customer=row_dict(row, date_fields=("createdAt", "updatedAt"), boolean_fields=("archived",))), 201

    @app.patch("/api/customers/<customer_id>")
    @require_login
    def customers_update(customer_id):
        data = json_body()
        values = customer_values(data) if data else None
        if not values:
            return jsonify(error="Check the customer details and try again."), 400
        db = get_db()
        if not db.execute('SELECT 1 FROM "Customer" WHERE "id" = ?', (customer_id,)).fetchone():
            return jsonify(error="Customer not found."), 404
        values["updatedAt"] = iso_now()
        db.execute(
            'UPDATE "Customer" SET "name" = ?, "email" = ?, "phone" = ?, "company" = ?, "address" = ?, "notes" = ?, "updatedAt" = ? WHERE "id" = ?',
            (values["name"], values["email"], values["phone"], values["company"], values["address"], values["notes"], values["updatedAt"], customer_id),
        )
        row = db.execute('SELECT * FROM "Customer" WHERE "id" = ?', (customer_id,)).fetchone()
        return jsonify(customer=row_dict(row, date_fields=("createdAt", "updatedAt"), boolean_fields=("archived",)))

    @app.delete("/api/customers/<customer_id>")
    @require_login
    def customers_delete(customer_id):
        user = g.user
        if user["role"] == "CSR":
            return jsonify(error="You do not have permission to perform this action."), 403
        db = get_db()
        if not db.execute('SELECT 1 FROM "Customer" WHERE "id" = ?', (customer_id,)).fetchone():
            return jsonify(error="Customer not found."), 404
        linked = db.execute('SELECT COUNT(*) FROM "Invoice" WHERE "customerId" = ?', (customer_id,)).fetchone()[0]
        if linked:
            db.execute(
                'UPDATE "Customer" SET "archived" = 1, "updatedAt" = ? WHERE "id" = ?',
                (iso_now(), customer_id),
            )
            return jsonify(ok=True, archived=True)
        db.execute('DELETE FROM "Customer" WHERE "id" = ?', (customer_id,))
        return jsonify(ok=True)

    @app.get("/api/invoices")
    @require_login
    def invoices_list():
        db = get_db()
        rows = db.execute('SELECT * FROM "Invoice" ORDER BY "createdAt" DESC').fetchall()
        return jsonify(invoices=[invoice_result(db, row) for row in rows])

    @app.post("/api/invoices")
    @require_login
    def invoices_create():
        data = json_body()
        due_date = parse_datetime(data.get("dueDate")) if data else None
        items = data.get("items") if data else None
        customer_id = data.get("customerId") if data else None
        notes = data.get("notes") if data else None
        valid = (
            isinstance(customer_id, str)
            and bool(customer_id)
            and due_date is not None
            and (notes is None or isinstance(notes, str) and len(notes) <= 2000)
            and isinstance(items, list)
            and 1 <= len(items) <= 100
        )
        normalized_items = []
        if valid:
            for item in items:
                if not isinstance(item, dict):
                    valid = False
                    break
                description = normalize_required_string(item, "description", 1, 200)
                quantity = item.get("quantity")
                unit_price = item.get("unitPrice")
                if (
                    not description
                    or isinstance(quantity, bool)
                    or not isinstance(quantity, (int, float))
                    or isinstance(unit_price, bool)
                    or not isinstance(unit_price, (int, float))
                    or not math.isfinite(quantity)
                    or not math.isfinite(unit_price)
                    or quantity <= 0
                    or quantity > 100000
                    or unit_price < 0
                    or unit_price > 100000000
                ):
                    valid = False
                    break
                normalized_items.append((description, Decimal(str(quantity)), Decimal(str(unit_price))))
        if not valid:
            return jsonify(error="Add a customer, due date, and at least one valid line item."), 400

        db = get_db()
        customer = db.execute('SELECT "id" FROM "Customer" WHERE "id" = ?', (customer_id,)).fetchone()
        if not customer:
            return jsonify(error="That customer could not be found."), 404
        settings = db.execute('SELECT * FROM "BillingSettings" WHERE "id" = 1').fetchone()
        if not settings:
            now = iso_now()
            db.execute(
                'INSERT INTO "BillingSettings" ("id", "businessName", "currency", "taxRate", "updatedAt") VALUES (1, ?, ?, ?, ?)',
                ("UBS Billing", "USD", "0.00", now),
            )
            settings = db.execute('SELECT * FROM "BillingSettings" WHERE "id" = 1').fetchone()

        subtotal = sum((quantity * price for _, quantity, price in normalized_items), Decimal("0"))
        subtotal = rounded_money(subtotal)
        tax_rate = Decimal(settings["taxRate"])
        tax_amount = rounded_money(subtotal * tax_rate / Decimal("100"))
        total = subtotal + tax_amount
        invoice_id = new_id()
        invoice_number = f"INV-{utc_now().year}-{uuid.uuid4().hex[:8].upper()}"
        now = iso_now()
        db.execute(
            'INSERT INTO "Invoice" ("id", "number", "customerId", "status", "issueDate", "dueDate", "currency", "subtotal", "taxRate", "taxAmount", "total", "notes", "createdAt", "updatedAt") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)',
            (
                invoice_id,
                invoice_number,
                customer_id,
                "SENT",
                now,
                due_date.isoformat(timespec="milliseconds").replace("+00:00", "Z"),
                settings["currency"],
                f"{subtotal:.2f}",
                f"{tax_rate:.2f}",
                f"{tax_amount:.2f}",
                f"{total:.2f}",
                notes,
                now,
                now,
            ),
        )
        for description, quantity, unit_price in normalized_items:
            item_amount = rounded_money(quantity * unit_price)
            db.execute(
                'INSERT INTO "InvoiceItem" ("id", "invoiceId", "description", "quantity", "unitPrice", "amount") VALUES (?, ?, ?, ?, ?, ?)',
                (new_id(), invoice_id, description, f"{quantity:.2f}", f"{unit_price:.2f}", f"{item_amount:.2f}"),
            )
        row = db.execute('SELECT * FROM "Invoice" WHERE "id" = ?', (invoice_id,)).fetchone()
        return jsonify(invoice=invoice_result(db, row)), 201

    @app.patch("/api/invoices/<invoice_id>")
    @require_login
    def invoices_update(invoice_id):
        if g.user["role"] == "CSR":
            return jsonify(error="You do not have permission to perform this action."), 403
        data = json_body()
        status = data.get("status") if data else None
        if not isinstance(status, str) or status not in INVOICE_STATUSES:
            return jsonify(error="Choose a valid invoice status."), 400
        db = get_db()
        if not db.execute('SELECT 1 FROM "Invoice" WHERE "id" = ?', (invoice_id,)).fetchone():
            return jsonify(error="Invoice not found."), 404
        db.execute(
            'UPDATE "Invoice" SET "status" = ?, "updatedAt" = ? WHERE "id" = ?',
            (status, iso_now(), invoice_id),
        )
        row = db.execute('SELECT * FROM "Invoice" WHERE "id" = ?', (invoice_id,)).fetchone()
        return jsonify(invoice=row_dict(row, date_fields=("issueDate", "dueDate", "createdAt", "updatedAt")))

    @app.delete("/api/invoices/<invoice_id>")
    @require_login
    def invoices_delete(invoice_id):
        if g.user["role"] == "CSR":
            return jsonify(error="You do not have permission to perform this action."), 403
        db = get_db()
        row = db.execute(
            'SELECT "status" FROM "Invoice" WHERE "id" = ?',
            (invoice_id,),
        ).fetchone()
        if not row:
            return jsonify(error="Invoice not found."), 404
        payments = db.execute('SELECT COUNT(*) FROM "Payment" WHERE "invoiceId" = ?', (invoice_id,)).fetchone()[0]
        if row["status"] != "DRAFT" or payments:
            return jsonify(error="Only unpaid draft invoices can be deleted."), 409
        db.execute('DELETE FROM "Invoice" WHERE "id" = ?', (invoice_id,))
        return jsonify(ok=True)

    @app.post("/api/invoices/<invoice_id>/payments")
    @require_login
    def payments_create(invoice_id):
        data = json_body()
        amount_value = data.get("amount") if data else None
        method = normalize_required_string(data or {}, "method", 1, 40)
        reference, valid_reference = normalize_optional_string(data or {}, "reference", 120)
        paid_at_value = data.get("paidAt") if data else None
        paid_at = parse_datetime(paid_at_value) if paid_at_value is not None else utc_now()
        if (
            isinstance(amount_value, bool)
            or not isinstance(amount_value, (int, float))
            or not math.isfinite(amount_value)
            or amount_value <= 0
            or amount_value > 100000000
            or not method
            or not valid_reference
            or paid_at is None
        ):
            return jsonify(error="Enter a valid payment amount and method."), 400
        amount = rounded_money(amount_value)
        db = get_db()
        db.execute("BEGIN IMMEDIATE")
        try:
            invoice = db.execute('SELECT * FROM "Invoice" WHERE "id" = ?', (invoice_id,)).fetchone()
            if not invoice:
                db.rollback()
                return jsonify(error="Invoice not found."), 404
            if invoice["status"] == "VOID":
                db.rollback()
                return jsonify(error="Payments cannot be added to a void invoice."), 409
            payment_rows = db.execute(
                'SELECT "amount" FROM "Payment" WHERE "invoiceId" = ?',
                (invoice_id,),
            ).fetchall()
            paid_so_far = sum((Decimal(row["amount"]) for row in payment_rows), Decimal("0"))
            total = Decimal(invoice["total"])
            if paid_so_far + amount > total + Decimal("0.001"):
                db.rollback()
                return jsonify(error="Payment exceeds the invoice balance."), 400
            now = iso_now()
            payment_id = new_id()
            paid_at_iso = paid_at.isoformat(timespec="milliseconds").replace("+00:00", "Z")
            db.execute(
                'INSERT INTO "Payment" ("id", "invoiceId", "userId", "amount", "method", "reference", "paidAt", "createdAt") VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
                (payment_id, invoice_id, g.user["id"], f"{amount:.2f}", method, reference, paid_at_iso, now),
            )
            updated_status = make_invoice_status(total, paid_so_far + amount, invoice["dueDate"])
            db.execute(
                'UPDATE "Invoice" SET "status" = ?, "updatedAt" = ? WHERE "id" = ?',
                (updated_status, now, invoice_id),
            )
            db.commit()
        except Exception:
            db.rollback()
            raise
        payment = db.execute('SELECT * FROM "Payment" WHERE "id" = ?', (payment_id,)).fetchone()
        return jsonify(payment=row_dict(payment, date_fields=("paidAt", "createdAt"))), 201

    @app.get("/api/invoices/<invoice_id>/pdf")
    @require_login
    def invoices_pdf(invoice_id):
        db = get_db()
        row = db.execute('SELECT * FROM "Invoice" WHERE "id" = ?', (invoice_id,)).fetchone()
        if not row:
            return jsonify(error="Invoice not found."), 404
        pdf = create_invoice_pdf(invoice_result(db, row))
        return send_file(
            pdf,
            mimetype="application/pdf",
            as_attachment=True,
            download_name=f"{row['number']}.pdf",
            max_age=0,
        )

    @app.get("/api/settings")
    @require_login
    def settings_get():
        row = get_db().execute('SELECT * FROM "BillingSettings" WHERE "id" = 1').fetchone()
        return jsonify(settings=row_dict(row, date_fields=("updatedAt",)))

    @app.patch("/api/settings")
    @require_admin
    def settings_update():
        data = json_body()
        name = normalize_required_string(data or {}, "businessName", 1, 120)
        currency = data.get("currency") if data else None
        tax_rate = data.get("taxRate") if data else None
        if (
            not name
            or not isinstance(currency, str)
            or len(currency) != 3
            or isinstance(tax_rate, bool)
            or not isinstance(tax_rate, (int, float))
            or not math.isfinite(tax_rate)
            or not 0 <= tax_rate <= 100
        ):
            return jsonify(error="Enter a business name, 3-letter currency code, and tax rate from 0 to 100."), 400
        db = get_db()
        normalized_currency = currency.upper()
        normalized_tax_rate = f"{Decimal(str(tax_rate)):.2f}"
        now = iso_now()
        db.execute(
            'INSERT INTO "BillingSettings" ("id", "businessName", "currency", "taxRate", "updatedAt") VALUES (1, ?, ?, ?, ?) ON CONFLICT("id") DO UPDATE SET "businessName" = excluded."businessName", "currency" = excluded."currency", "taxRate" = excluded."taxRate", "updatedAt" = excluded."updatedAt"',
            (name, normalized_currency, normalized_tax_rate, now),
        )
        row = db.execute('SELECT * FROM "BillingSettings" WHERE "id" = 1').fetchone()
        return jsonify(settings=row_dict(row, date_fields=("updatedAt",)))

    @app.get("/api/users")
    @require_admin
    def users_list():
        rows = get_db().execute('SELECT * FROM "User" ORDER BY "createdAt" DESC').fetchall()
        return jsonify(users=[public_user(row, include_created=True) for row in rows])

    @app.post("/api/users")
    @require_admin
    def users_create():
        data = json_body()
        name = normalize_required_string(data or {}, "name", 1, 120)
        email = normalize_required_string(data or {}, "email", 1, 254)
        password = data.get("password") if data else None
        role = data.get("role") if data else None
        if (
            not name
            or not valid_email(email)
            or not isinstance(password, str)
            or not 12 <= len(password) <= 200
            or not isinstance(role, str)
            or role not in ROLES
        ):
            return jsonify(error="Use a valid email and a password of at least 12 characters."), 400
        normalized_email = email.lower()
        now = iso_now()
        user_id = new_id()
        password_hash = bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt(rounds=12)).decode("ascii")
        try:
            db = get_db()
            db.execute(
                'INSERT INTO "User" ("id", "name", "email", "passwordHash", "role", "active", "createdAt", "updatedAt") VALUES (?, ?, ?, ?, ?, 1, ?, ?)',
                (user_id, name, normalized_email, password_hash, role, now, now),
            )
        except sqlite3.IntegrityError:
            return jsonify(error="A team member with that email already exists."), 409
        row = get_db().execute(
            'SELECT "id", "name", "email", "role", "active" FROM "User" WHERE "id" = ?',
            (user_id,),
        ).fetchone()
        return jsonify(user=public_user(row)), 201

    @app.patch("/api/users/<user_id>")
    @require_admin
    def users_update(user_id):
        data = json_body()
        if not data:
            return jsonify(error="Provide a valid name, role, or active status."), 400
        values = {}
        if "role" in data:
            if not isinstance(data["role"], str) or data["role"] not in ROLES:
                return jsonify(error="Provide a valid name, role, or active status."), 400
            values["role"] = data["role"]
        if "active" in data:
            if not isinstance(data["active"], bool):
                return jsonify(error="Provide a valid name, role, or active status."), 400
            values["active"] = int(data["active"])
        if "name" in data:
            name = normalize_required_string(data, "name", 1, 120)
            if not name:
                return jsonify(error="Provide a valid name, role, or active status."), 400
            values["name"] = name
        if not values:
            return jsonify(error="Provide a valid name, role, or active status."), 400
        if user_id == g.user["id"] and values.get("active") == 0:
            return jsonify(error="You cannot deactivate your own account."), 409
        db = get_db()
        current = db.execute('SELECT "role", "active" FROM "User" WHERE "id" = ?', (user_id,)).fetchone()
        if not current:
            return jsonify(error="Team member not found."), 404
        removes_admin = current["role"] == "ADMIN" and (
            values.get("role") not in (None, "ADMIN") or values.get("active") == 0
        )
        if removes_admin and current["active"]:
            active_admins = db.execute(
                'SELECT COUNT(*) FROM "User" WHERE "role" = "ADMIN" AND "active" = 1'
            ).fetchone()[0]
            if active_admins <= 1:
                return jsonify(error="The workspace must keep at least one active administrator."), 409
        assignments = [f'"{key}" = ?' for key in values]
        params = list(values.values())
        assignments.append('"updatedAt" = ?')
        params.extend((iso_now(), user_id))
        db.execute(f'UPDATE "User" SET {", ".join(assignments)} WHERE "id" = ?', params)
        row = db.execute(
            'SELECT "id", "name", "email", "role", "active" FROM "User" WHERE "id" = ?',
            (user_id,),
        ).fetchone()
        return jsonify(user=public_user(row))

    @app.delete("/api/users/<user_id>")
    @require_admin
    def users_delete(user_id):
        if user_id == g.user["id"]:
            return jsonify(error="You cannot delete your own account."), 409
        db = get_db()
        current = db.execute('SELECT "role", "active" FROM "User" WHERE "id" = ?', (user_id,)).fetchone()
        if not current:
            return jsonify(error="Team member not found."), 404
        if current["role"] == "ADMIN" and current["active"]:
            active_admins = db.execute(
                'SELECT COUNT(*) FROM "User" WHERE "role" = "ADMIN" AND "active" = 1'
            ).fetchone()[0]
            if active_admins <= 1:
                return jsonify(error="The workspace must keep at least one active administrator."), 409
        payments = db.execute('SELECT COUNT(*) FROM "Payment" WHERE "userId" = ?', (user_id,)).fetchone()[0]
        if payments:
            db.execute('UPDATE "User" SET "active" = 0, "updatedAt" = ? WHERE "id" = ?', (iso_now(), user_id))
            return jsonify(ok=True, archived=True)
        db.execute('DELETE FROM "User" WHERE "id" = ?', (user_id,))
        return jsonify(ok=True)

    return app


load_project_env()
app = create_app()


if __name__ == "__main__":
    app.run(
        host=os.environ.get("FLASK_HOST", "localhost"),
        port=int(os.environ.get("FLASK_PORT", "5000")),
        debug=os.environ.get("FLASK_DEBUG", "false").lower() == "true",
    )
