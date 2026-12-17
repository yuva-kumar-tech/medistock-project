# MediStock

MediStock is a responsive pharmacy inventory and reporting application built for pharmacists. It combines a vanilla HTML/CSS/JavaScript frontend with a Flask API and account-scoped SQLite storage.

## Features

- User registration, login, logout, and persistent browser sessions
- Add, edit, delete, search, filter, and archive medicine records
- Track quantity, unit price, manufacturing date, expiry date, category, batch, manufacturer, barcode, and low-stock threshold
- Dashboard stock totals, restock suggestions, expiry alerts, and stock-value calculations
- Daily, weekly, or monthly report generation
- CSV exports for inventory, restock lists, and reports
- JSON backup and restore for medicines, reports, and archives
- Camera or manual barcode lookup for medicines in the signed-in account
- Local inventory assistant commands plus optional Google Gemini answers for general questions
- Light and dark themes
- Responsive desktop and mobile layouts

## Technology stack

| Area | Technology |
| --- | --- |
| Frontend | HTML5, CSS, and vanilla JavaScript |
| Backend | Python and Flask |
| Database | SQLite |
| Production server | Gunicorn on Linux/EC2 |
| Optional AI provider | Google Gemini API |

The frontend is intentionally framework-free. `app.js` renders the pages, maintains browser-local state, and communicates with the Flask API. Flask serves both the frontend files and the JSON API, so the application should always be opened through the Flask server.

## Project structure

```text
MediStock_Frontend/
├── index.html          # Application page and login UI
├── styles.css          # Layout, components, themes, and responsive styles
├── app.js              # Frontend state, views, API calls, exports, assistant, and scanner
├── server.py           # Flask application, routes, authentication, validation, SQLite, and Gemini proxy
├── application.py      # WSGI entry point for Gunicorn
├── test_server.py      # Flask API and integration-style unit tests
├── requirements.txt    # Python dependencies
├── medistock.service   # Example Linux systemd service
└── instance/
    └── medistock.sqlite3
```

## Run locally on Windows

Open PowerShell in `MediStock_Frontend` and run:

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
$env:MEDISTOCK_SECRET_KEY = (python -c "import secrets; print(secrets.token_hex(32))")
python server.py
```

Open <http://127.0.0.1:5000>. Create an account from the sign-up screen.

- Usernames must contain 3–24 letters, numbers, dots, underscores, or hyphens.
- Passwords must contain 12–128 characters.
- Keep the same `MEDISTOCK_SECRET_KEY` across restarts to keep existing Flask login sessions valid.
- Do not commit `MEDISTOCK_SECRET_KEY`, `GEMINI_API_KEY`, or database backups to source control.
- Do not open `index.html` directly or use Live Server. Opening the application through a different address or port will not provide the backend API.

Optional environment variables:

| Variable | Required | Default | Purpose |
| --- | --- | --- | --- |
| `MEDISTOCK_SECRET_KEY` | Yes outside tests | None | Signs Flask sessions; use at least 32 random characters |
| `MEDISTOCK_DATABASE` | No | `instance/medistock.sqlite3` | SQLite database path |
| `MEDISTOCK_COOKIE_SECURE` | No | `false` | Set to `true` only when the application uses HTTPS |
| `GEMINI_API_KEY` | No | None | Enables general Gemini assistant questions |
| `GEMINI_MODEL` | No | `gemini-4-neon` | Gemini model name used by the server |

To enable the Gemini assistant in a PowerShell terminal:

```powershell
$env:GEMINI_API_KEY = "<your-server-side-Gemini-key>"
python server.py
```

## Database and data ownership

SQLite stores the following account data:

- `users`: username and password hash
- `user_data`: medicines, reports, and archived medicines as JSON
- `assistant_requests`: Gemini request timestamps used for per-account rate limiting

The default database is `instance/medistock.sqlite3`. Set `MEDISTOCK_DATABASE` to an absolute or relative SQLite path when a persistent deployment database is required.

The browser also keeps inventory, reports, and archives in `localStorage` as a cache and migration source. Server account data is the authoritative copy after sign-in. Browser data is not a substitute for database backups.

### Migration behavior

On the first sign-in or registration of a server account, the browser may import its existing legacy browser-local inventory. This import is performed only once for the browser account marker:

- The browser's `medistock_demo_medicines`, `medistock_demo_reports`, and `medistock_demo_archived` values are used if no server account data exists.
- After migration, data is account-scoped in SQLite.
- Legacy browser accounts are not server accounts; users should create a new server account.
- Browser-local data was not isolated by account, so migration is limited to one server account per browser.

Data saves include an `X-MediStock-Revision` value. If another tab or device changes account data after a page was loaded, a conflicting save is rejected with HTTP 409. Reload the account data before making further changes.

## API overview

All API responses use JSON. Protected endpoints require a signed-in session.

| Method | Endpoint | Purpose |
| --- | --- | --- |
| `POST` | `/api/auth/register` | Create an account and sign in |
| `POST` | `/api/auth/login` | Sign in |
| `GET` | `/api/auth/session` | Check the current session |
| `POST` | `/api/auth/logout` | End the current session |
| `GET` | `/api/data` | Load the signed-in user's data |
| `PUT` | `/api/data` | Save data with optimistic revision checking |
| `POST` | `/api/barcodes/lookup` | Find barcodes in the signed-in user's inventory |
| `POST` | `/api/assistant` | Send a general question to the configured Gemini provider |

The API rejects unauthenticated account access with HTTP 401. API responses are marked `Cache-Control: no-store`, and uploaded account data is validated for shape, limits, date values, numeric values, and unique medicine IDs.

## Barcode scanning

Choose **Scan medicine** on the dashboard or **Scan barcode** in the medicine form.

- Camera access requires HTTPS or `localhost`.
- Supported Chromium browsers can use `BarcodeDetector`.
- Camera frames remain in the browser.
- The server receives only the barcode text and searches the signed-in user's inventory.
- MediStock does not query an external drug catalog.
- If no medicine matches, the UI offers to open the add-medicine form with that barcode.
- Manual barcode entry is available if camera or browser barcode support is unavailable.

## Inventory assistant

The assistant handles local inventory questions and commands before contacting Gemini:

- Inventory summaries
- Low-stock medicine lists
- Expiry and expired-medicine lists
- Exact medicine details
- Opening the add or edit medicine form
- Stock changes such as `set stock Paracetamol to 12`
- Deleting a medicine

Stock changes and deletions require browser confirmation. General questions are sent only to Gemini through the Flask server. The request includes the question and system instructions; inventory records, account records, and API keys are not added to the Gemini request body.

Gemini requests are limited to 30 per account per hour. If no Gemini key is configured, general questions return a setup response and local inventory functions continue to work.

The assistant is not medical advice. It must not be used for diagnosis, prescriptions, personal dosage decisions, or personal treatment recommendations.

## Backups and exports

The Profile page provides:

- JSON backup download
- JSON backup restore
- Logout

The backup format contains the inventory, reports, and archived medicines. Restoring a backup replaces the current account data after confirmation and saves it to the server.

The application can also export:

- `medistock-inventory.csv`
- `medistock-restock-list.csv`
- `medistock-reports.csv`

CSV cells beginning with spreadsheet formula characters are prefixed with a quote to reduce formula-injection risk.

## Tests

Run the test suite from `MediStock_Frontend`:

```powershell
python -m unittest -v
```

The tests cover account registration and login, session cookies, account isolation, anonymous API access, data validation, revision conflicts, barcode lookup, Gemini proxy behavior, logout behavior, and frontend delivery.

## Administration command

For a server where command-line account creation is preferred:

```powershell
flask --app server create-user
```

Set `MEDISTOCK_SECRET_KEY` and `MEDISTOCK_DATABASE` before running the command. The command validates the username and password and stores a Werkzeug password hash.

## Deployment notes

`application.py` creates the Flask application and can be used as a WSGI entry point.

For Linux/Gunicorn:

```bash
gunicorn --workers 1 --bind 127.0.0.1:8000 application:app
```

The included `medistock.service` is an example systemd unit. Before deploying it:

1. Update `WorkingDirectory`, `EnvironmentFile`, `ExecStart`, and `ReadWritePaths` to match the server paths.
2. Store `MEDISTOCK_SECRET_KEY`, optional `GEMINI_API_KEY`, and database settings in `/etc/medistock/medistock.env`.
3. Place `MEDISTOCK_DATABASE` on persistent, backed-up storage.
4. Use an HTTPS reverse proxy in front of Gunicorn.
5. Set `MEDISTOCK_COOKIE_SECURE=true` behind HTTPS.
6. Do not expose the Flask development server or Gunicorn directly to the public internet.
7. Restrict access to the environment file and SQLite database.
8. Back up the SQLite database regularly.

Example environment file values:

```text
MEDISTOCK_SECRET_KEY=<long-random-secret>
MEDISTOCK_DATABASE=/mnt/medistock/medistock.sqlite3
MEDISTOCK_COOKIE_SECURE=true
GEMINI_API_KEY=<server-only-key>
GEMINI_MODEL=gemini-4-neon
```

Gunicorn should listen on localhost or a private network interface and remain behind the HTTPS reverse proxy.

## Troubleshooting

### Cannot reach the MediStock server

- Start the app with `python server.py`.
- Open <http://127.0.0.1:5000>.
- Confirm that port 5000 is not blocked or already in use.

### Missing secret key

Set `MEDISTOCK_SECRET_KEY` before starting Flask. It must be a string of at least 32 characters.

### Login session is lost after restart

Use the same `MEDISTOCK_SECRET_KEY` for every restart.

### Gemini setup response

Set `GEMINI_API_KEY` on the Flask server and restart it. The key must not be placed in `index.html` or `app.js`.

### Camera does not start

Use HTTPS or <http://localhost> and allow camera permission. If the browser does not support `BarcodeDetector`, enter the barcode manually.

### Save conflict

The account was changed by another tab or device. Reload before saving another edit, or restore/export a backup if the browser copy must be preserved.
