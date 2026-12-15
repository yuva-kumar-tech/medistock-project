# MediStock

Responsive pharmacy inventory app with a Flask API, per-account SQLite storage, barcode scanning, and an optional Gemini assistant.

## Run locally on Windows

Open PowerShell in this folder and run:

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
$env:MEDISTOCK_SECRET_KEY = (python -c "import secrets; print(secrets.token_hex(32))")
# Optional: add a Gemini API key to enable general assistant answers.
$env:GEMINI_API_KEY = "<your-server-side-Gemini-key>"
python server.py
```

Open `http://127.0.0.1:5000` and create an account. Passwords must be at least 12 characters. Keep the same `MEDISTOCK_SECRET_KEY` when restarting if you want existing login sessions to remain valid. Never put either key in frontend code or commit it to source control.

The app must be served by Flask; opening `index.html` directly or using Live Server does not connect to the backend. Create an account on the sign-up screen. The first server account on a browser can import its existing medicines, reports, and archives from that browser’s local storage. Legacy browser accounts are not server accounts, so create a server account with a new password. Browser-local data was not scoped to separate users; migration is therefore limited to the first account on that browser. Afterward, backend data is account-scoped.

## Barcode scanning

Choose **Scan medicine** on the dashboard or **Scan barcode** on the medicine form. On supported browsers, allow camera access and scan a package barcode. Camera access requires HTTPS or `localhost`; manual barcode entry is available as a fallback. MediStock looks up the code only in the signed-in user’s inventory. For a new code, choose **Add medicine with this barcode**, enter the medicine details, and save. This does not query an external drug catalog and does not identify items that have not been entered into the account.

## Assistant

The local assistant continues to answer inventory and expiry questions and requires confirmation for stock changes/deletions. Other questions are sent to Google Gemini by the Flask server when `GEMINI_API_KEY` is configured. The key stays on the server; inventory and account records are not included in the Gemini request. General assistant questions are sent to Google, so do not enter sensitive personal information. The assistant is not medical advice and must not be used for diagnosis, prescriptions, or personal dosage decisions. Requests are limited to 30 per account per hour.

Without a Gemini key, local inventory assistant functions still work; general questions return a setup message. `GEMINI_MODEL` optionally selects a Gemini model; the default is `gemini-4-neon`.

## Data and tests

The backend stores password hashes and each account’s medicines, reports, and archive in `instance/medistock.sqlite3` by default. Local browser storage is retained as a cache and migration source. Configure `MEDISTOCK_DATABASE` to place the SQLite file on a persistent disk for deployment. Back up this database and keep it on durable storage.

Run backend tests:

```powershell
python -m unittest -v
```

## EC2 deployment notes

The included `medistock.service` runs Gunicorn bound to localhost with one worker. Install dependencies, configure the environment file, and use an HTTPS reverse proxy; do not expose Gunicorn or Flask’s development server publicly. Set `MEDISTOCK_COOKIE_SECURE=true` behind HTTPS. Set `MEDISTOCK_DATABASE` to a persistent mounted volume, and set `GEMINI_API_KEY` in the protected server environment file if the hosted assistant should be enabled. The service file’s paths and its `ReadWritePaths` must match your EC2 layout.
