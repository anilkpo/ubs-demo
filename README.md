# UBS Billing

A full-stack billing workspace with a Next.js frontend, Python Flask API, and local SQLite database. It includes secure sign-in, customer management, invoice and manual payment workflows, downloadable PDF invoices, team roles, and configurable billing defaults.

## Requirements

- Node.js 20+
- Python 3.11+

## Run locally

1. Copy `.env.example` to `.env`. Set a random `AUTH_SECRET` of at least 32 characters and a strong `BOOTSTRAP_ADMIN_PASSWORD` of at least 12 characters.
2. In one terminal, install and start the Flask API:

   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   python -m pip install -r requirements.txt
   python backend\app.py
   ```

   Flask listens on `http://localhost:5000`, creates missing tables, uses the existing SQLite database at `prisma/dev.db`, and logs each API request in the console.

3. In a second terminal, install and start the Next.js frontend:

   ```powershell
   npm install
   npm run dev
   ```

4. Open `http://localhost:3000`.

The initial administrator email is `BOOTSTRAP_ADMIN_EMAIL` (defaults to `admin@example.com`). Flask creates that account only if it does not already exist. Changing `BOOTSTRAP_ADMIN_PASSWORD` later does not reset an existing account's password. The frontend calls `NEXT_PUBLIC_API_URL` (defaults to `http://localhost:5000`); set `FRONTEND_ORIGIN` if the frontend uses a different origin. Back up `prisma/dev.db` to preserve local workspace data.

## Roles

- **Admin:** full access, including team administration and billing settings.
- **Billing manager:** manage customers, invoices, and payment records.
- **CSR:** customer support access and day-to-day customer/invoice workflows. CSR users cannot delete customers/invoices or administer the team/settings.

Invoices use the configured currency and tax rate at creation time. Tax and currency changes affect new invoices only. Payments are recorded manually; this app does not collect card details or call a payment gateway.

## Data model

The Prisma schema in `prisma/schema.prisma` defines users and roles, customers, invoices, line items, payments, and billing settings. Financial values are stored as fixed-two-decimal text to preserve cents in SQLite. Customer records referenced by invoices and invoices referenced by payments are protected from destructive deletion.
