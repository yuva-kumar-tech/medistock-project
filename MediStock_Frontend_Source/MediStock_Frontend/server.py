import json
import math
import os
import re
import sqlite3
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from functools import wraps
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen

import click
from flask import Flask, jsonify, request, send_from_directory, session
from werkzeug.security import check_password_hash, generate_password_hash


FRONTEND_DIR = Path(__file__).resolve().parent
USERNAME_PATTERN = re.compile(r"^[A-Za-z0-9._-]{3,24}$")
MAX_RECORDS = 5000
MAX_ASSISTANT_QUESTION_LENGTH = 2000
MAX_ASSISTANT_RESPONSE_LENGTH = 12000


def _is_text(value, maximum, allow_empty=False):
    return (
        isinstance(value, str)
        and len(value) <= maximum
        and (allow_empty or bool(value.strip()))
    )


def _is_date(value):
    if not isinstance(value, str):
        return False
    try:
        return date.fromisoformat(value).isoformat() == value
    except ValueError:
        return False


def _is_number(value):
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
        and value >= 0
    )


def _valid_medicine(medicine):
    if not isinstance(medicine, dict):
        return False
    return (
        isinstance(medicine.get("id"), int)
        and not isinstance(medicine.get("id"), bool)
        and _is_text(medicine.get("name"), 120)
        and _is_text(medicine.get("category"), 80)
        and _is_text(medicine.get("batch"), 80, allow_empty=True)
        and _is_date(medicine.get("mfg"))
        and _is_date(medicine.get("expiry"))
        and _is_number(medicine.get("qty"))
        and _is_number(medicine.get("price"))
        and _is_text(medicine.get("manufacturer"), 160, allow_empty=True)
        and _is_number(medicine.get("threshold"))
        and _is_text(medicine.get("barcode", ""), 64, allow_empty=True)
    )


def _valid_report(report):
    if not isinstance(report, dict):
        return False
    created = report.get("created")
    return (
        _is_text(report.get("type"), 40)
        and _is_date(report.get("date"))
        and _is_number(report.get("revenue"))
        and _is_number(report.get("sold"))
        and _is_text(report.get("notes"), 4000, allow_empty=True)
        and _is_number(report.get("expiring"))
        and _is_number(report.get("low"))
        and _is_text(created, 64)
    )


def _valid_records(records, validator, unique_ids=False):
    if not isinstance(records, list) or len(records) > MAX_RECORDS:
        return False
    if not all(validator(record) for record in records):
        return False
    if unique_ids:
        ids = [record["id"] for record in records]
        return len(ids) == len(set(ids))
    return True


def _valid_user_data(data):
    return (
        isinstance(data, dict)
        and set(data) == {"medicines", "reports", "archived"}
        and _valid_records(data["medicines"], _valid_medicine, unique_ids=True)
        and _valid_records(data["reports"], _valid_report)
        and _valid_records(data["archived"], _valid_medicine, unique_ids=True)
    )


def _normalize_barcode(value):
    return re.sub(r"[\s-]", "", value)


def create_app(test_config=None):
    secret_key = os.environ.get("MEDISTOCK_SECRET_KEY")
    if test_config is None and not secret_key:
        raise RuntimeError("Set MEDISTOCK_SECRET_KEY before starting the Flask app.")

    app = Flask(__name__, static_folder=None)
    app.config.from_mapping(
        SECRET_KEY=secret_key,
        DATABASE=os.environ.get(
            "MEDISTOCK_DATABASE",
            str(FRONTEND_DIR / "instance" / "medistock.sqlite3"),
        ),
        MAX_CONTENT_LENGTH=2 * 1024 * 1024,
        PERMANENT_SESSION_LIFETIME=timedelta(hours=8),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.environ.get(
            "MEDISTOCK_COOKIE_SECURE", ""
        ).lower() in {"1", "true", "yes"},
        GEMINI_MODEL=os.environ.get("GEMINI_MODEL", "gemini-4-neon"),
        ASSISTANT_PER_HOUR=30,
    )
    if test_config:
        app.config.update(test_config)
    if not isinstance(app.config["SECRET_KEY"], str) or len(app.config["SECRET_KEY"]) < 32:
        raise RuntimeError(
            "Set MEDISTOCK_SECRET_KEY to a random value at least 32 characters long."
        )

    database_path = Path(app.config["DATABASE"])
    database_path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(database_path)) as database:
        database.execute("PRAGMA foreign_keys = ON")
        database.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY,
                username TEXT NOT NULL UNIQUE COLLATE NOCASE,
                password_hash TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        database.execute(
            """
            CREATE TABLE IF NOT EXISTS user_data (
                user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
                data_json TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        database.execute(
            """
            CREATE TABLE IF NOT EXISTS assistant_requests (
                id INTEGER PRIMARY KEY,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                created_at TEXT NOT NULL
            )
            """
        )
        database.execute(
            "CREATE INDEX IF NOT EXISTS assistant_requests_by_user "
            "ON assistant_requests(user_id, created_at)"
        )
        database.commit()

    def database_connection():
        connection = sqlite3.connect(app.config["DATABASE"])
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        return connection

    def login_required(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            if not isinstance(session.get("user_id"), int):
                return jsonify(error="Authentication required."), 401
            return view(*args, **kwargs)

        return wrapped

    def start_user_session(user):
        session.clear()
        session.permanent = True
        session["user_id"] = user["id"]
        session["username"] = user["username"]

    def reserve_assistant_request(user_id):
        now = datetime.now(timezone.utc)
        cutoff = (now - timedelta(hours=1)).isoformat()
        with closing(database_connection()) as database:
            database.execute("BEGIN IMMEDIATE")
            database.execute(
                "DELETE FROM assistant_requests WHERE created_at < ?", (cutoff,)
            )
            count = database.execute(
                "SELECT COUNT(*) FROM assistant_requests "
                "WHERE user_id = ? AND created_at >= ?",
                (user_id, cutoff),
            ).fetchone()[0]
            if count >= app.config["ASSISTANT_PER_HOUR"]:
                database.rollback()
                return False
            database.execute(
                "INSERT INTO assistant_requests (user_id, created_at) VALUES (?, ?)",
                (user_id, now.isoformat()),
            )
            database.commit()
        return True

    @app.get("/")
    def index():
        return send_from_directory(FRONTEND_DIR, "index.html")

    @app.get("/styles.css")
    def styles():
        return send_from_directory(FRONTEND_DIR, "styles.css")

    @app.get("/app.js")
    def scripts():
        return send_from_directory(FRONTEND_DIR, "app.js")

    @app.post("/api/auth/register")
    def register():
        credentials = request.get_json(silent=True)
        if not isinstance(credentials, dict):
            return jsonify(error="Send a JSON username and password."), 400
        username = credentials.get("username")
        password = credentials.get("password")
        if not isinstance(username, str) or not USERNAME_PATTERN.fullmatch(username):
            return jsonify(
                error="Username must be 3–24 letters, numbers, dots, underscores or hyphens."
            ), 400
        if not isinstance(password, str) or not 12 <= len(password) <= 128:
            return jsonify(error="Password must be between 12 and 128 characters."), 400

        try:
            with closing(database_connection()) as database:
                cursor = database.execute(
                    "INSERT INTO users (username, password_hash) VALUES (?, ?)",
                    (username, generate_password_hash(password)),
                )
                database.commit()
                user = {"id": cursor.lastrowid, "username": username}
        except sqlite3.IntegrityError:
            return jsonify(error="That username is already registered."), 409

        start_user_session(user)
        return jsonify(username=username), 201

    @app.post("/api/auth/login")
    def login():
        credentials = request.get_json(silent=True)
        if not isinstance(credentials, dict):
            return jsonify(error="Send a JSON username and password."), 400
        username = credentials.get("username")
        password = credentials.get("password")
        if (
            not isinstance(username, str)
            or not username.strip()
            or len(username) > 150
            or not isinstance(password, str)
            or not password
            or len(password) > 1024
        ):
            return jsonify(error="Enter a valid username and password."), 400

        with closing(database_connection()) as database:
            user = database.execute(
                "SELECT id, username, password_hash FROM users WHERE username = ?",
                (username.strip(),),
            ).fetchone()
        if user is None or not check_password_hash(user["password_hash"], password):
            return jsonify(
                error="Invalid username or password. New to this server? Create an account."
            ), 401

        start_user_session(user)
        return jsonify(username=user["username"])

    @app.get("/api/auth/session")
    def auth_session():
        if not isinstance(session.get("user_id"), int):
            return jsonify(error="Authentication required."), 401
        return jsonify(username=session["username"])

    @app.post("/api/auth/logout")
    def logout():
        session.clear()
        return jsonify(message="Logged out.")

    @app.get("/api/data")
    @login_required
    def get_user_data():
        with closing(database_connection()) as database:
            row = database.execute(
                "SELECT data_json, updated_at FROM user_data WHERE user_id = ?",
                (session["user_id"],),
            ).fetchone()
        if row is None:
            return jsonify(
                data={"medicines": [], "reports": [], "archived": []},
                exists=False,
                updated_at=None,
            )
        try:
            data = json.loads(row["data_json"])
        except json.JSONDecodeError:
            app.logger.exception("Stored MediStock data is invalid JSON.")
            return jsonify(error="Saved account data could not be read."), 500
        if not _valid_user_data(data):
            app.logger.error("Stored MediStock data failed schema validation.")
            return jsonify(error="Saved account data has an invalid format."), 500
        return jsonify(data=data, exists=True, updated_at=row["updated_at"])

    @app.put("/api/data")
    @login_required
    def put_user_data():
        data = request.get_json(silent=True)
        if not _valid_user_data(data):
            return jsonify(error="Inventory data is malformed or exceeds allowed limits."), 400
        expected_revision = request.headers.get("X-MediStock-Revision")
        if expected_revision is None:
            return jsonify(error="The account data revision is required."), 428
        updated_at = datetime.now(timezone.utc).isoformat()
        serialized = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
        with closing(database_connection()) as database:
            database.execute("BEGIN IMMEDIATE")
            row = database.execute(
                "SELECT updated_at FROM user_data WHERE user_id = ?",
                (session["user_id"],),
            ).fetchone()
            current_revision = row["updated_at"] if row else ""
            if expected_revision != current_revision:
                database.rollback()
                return jsonify(
                    error="Account data changed in another tab or device. Reload before saving more changes.",
                    updated_at=current_revision or None,
                ), 409
            database.execute(
                """
                INSERT INTO user_data (user_id, data_json, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(user_id) DO UPDATE SET
                    data_json = excluded.data_json,
                    updated_at = excluded.updated_at
                """,
                (session["user_id"], serialized, updated_at),
            )
            database.commit()
        return jsonify(updated_at=updated_at)

    @app.post("/api/barcodes/lookup")
    @login_required
    def lookup_barcode():
        payload = request.get_json(silent=True)
        barcode = payload.get("barcode") if isinstance(payload, dict) else None
        if not _is_text(barcode, 64):
            return jsonify(error="Enter a valid barcode."), 400
        normalized_barcode = _normalize_barcode(barcode)
        if not normalized_barcode or len(normalized_barcode) > 64:
            return jsonify(error="Enter a valid barcode."), 400

        with closing(database_connection()) as database:
            row = database.execute(
                "SELECT data_json FROM user_data WHERE user_id = ?",
                (session["user_id"],),
            ).fetchone()
        if row is None:
            return jsonify(barcode=barcode, medicines=[])
        try:
            data = json.loads(row["data_json"])
        except json.JSONDecodeError:
            app.logger.exception("Stored MediStock data is invalid JSON.")
            return jsonify(error="Saved account data could not be read."), 500
        if not _valid_user_data(data):
            app.logger.error("Stored MediStock data failed schema validation.")
            return jsonify(error="Saved account data has an invalid format."), 500
        matches = [
            medicine
            for medicine in data["medicines"]
            if medicine.get("barcode")
            and _normalize_barcode(medicine["barcode"]) == normalized_barcode
        ]
        return jsonify(barcode=barcode, medicines=matches)

    @app.post("/api/assistant")
    @login_required
    def assistant():
        payload = request.get_json(silent=True)
        question = payload.get("question") if isinstance(payload, dict) else None
        if not _is_text(question, MAX_ASSISTANT_QUESTION_LENGTH):
            return jsonify(
                error=f"Enter a question of up to {MAX_ASSISTANT_QUESTION_LENGTH} characters."
            ), 400

        api_key = os.environ.get("GEMINI_API_KEY")
        if not api_key:
            return jsonify(
                error="Gemini is not configured. Set GEMINI_API_KEY on the server and restart MediStock."
            ), 503
        if not reserve_assistant_request(session["user_id"]):
            return jsonify(
                error="Assistant limit reached. Please try again in an hour."
            ), 429

        model = app.config["GEMINI_MODEL"]
        if not re.fullmatch(r"[A-Za-z0-9._-]{1,100}", model):
            app.logger.error("GEMINI_MODEL contains invalid characters.")
            return jsonify(error="Assistant model configuration is invalid."), 500
        system_instruction = (
            "You are MediStock's general assistant. Answer general questions clearly. "
            "Do not diagnose, prescribe, recommend a dose, or direct personal treatment. "
            "For medicine questions, provide general educational context only, note uncertainty, "
            "and direct the user to a licensed pharmacist or clinician for personal advice. "
            "Do not invent product-specific facts. No user inventory or account data is provided."
        )
        request_body = {
            "system_instruction": {"parts": [{"text": system_instruction}]},
            "contents": [{"parts": [{"text": question.strip()}]}],
            "generationConfig": {"temperature": 0.3, "maxOutputTokens": 768},
        }
        url = (
            "https://generativelanguage.googleapis.com/v1beta/models/"
            f"{quote(model, safe='')}:generateContent"
        )
        outbound_request = Request(
            url,
            data=json.dumps(request_body).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "x-goog-api-key": api_key,
            },
            method="POST",
        )
        try:
            with urlopen(outbound_request, timeout=20) as response:
                provider_payload = json.loads(response.read(1024 * 1024))
        except HTTPError as error:
            app.logger.warning("Gemini request failed with HTTP status %s.", error.code)
            return jsonify(error="The assistant provider could not answer right now."), 502
        except (URLError, TimeoutError) as error:
            app.logger.warning("Gemini request could not be completed: %s", error)
            return jsonify(error="The assistant provider is unavailable. Try again shortly."), 502
        except (json.JSONDecodeError, UnicodeDecodeError):
            app.logger.error("Gemini returned a malformed response.")
            return jsonify(error="The assistant returned an unreadable response."), 502

        candidates = (
            provider_payload.get("candidates")
            if isinstance(provider_payload, dict)
            else None
        )
        if not isinstance(candidates, list) or not candidates or not isinstance(
            candidates[0], dict
        ):
            return jsonify(error="The assistant did not return a usable answer."), 502
        content = candidates[0].get("content")
        if not isinstance(content, dict):
            return jsonify(error="The assistant did not return a usable answer."), 502
        parts = content.get("parts", [])
        if not isinstance(parts, list):
            return jsonify(error="The assistant did not return a usable answer."), 502
        answer = "\n".join(
            part["text"]
            for part in parts
            if isinstance(part, dict)
            and not part.get("thought")
            and isinstance(part.get("text"), str)
        ).strip()
        if not answer or len(answer) > MAX_ASSISTANT_RESPONSE_LENGTH:
            return jsonify(error="The assistant did not return a usable answer."), 502
        return jsonify(answer=answer)

    @app.errorhandler(413)
    def request_too_large(_error):
        if request.path.startswith("/api/"):
            return jsonify(error="The request is too large."), 413
        return "Request is too large.", 413

    @app.after_request
    def prevent_api_response_caching(response):
        if request.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.cli.command("create-user")
    def create_user():
        """Create a pharmacist account with a password hash."""
        username = click.prompt("Username").strip()
        if not USERNAME_PATTERN.fullmatch(username):
            raise click.ClickException(
                "Username must be 3–24 letters, numbers, dots, underscores or hyphens."
            )
        password = click.prompt(
            "Password", hide_input=True, confirmation_prompt=True
        )
        if len(password) < 12:
            raise click.ClickException("Password must be at least 12 characters.")
        try:
            with closing(database_connection()) as database:
                database.execute(
                    "INSERT INTO users (username, password_hash) VALUES (?, ?)",
                    (username, generate_password_hash(password)),
                )
                database.commit()
        except sqlite3.IntegrityError as error:
            raise click.ClickException("That username already exists.") from error
        click.echo("Pharmacist account created.")

    return app


if __name__ == "__main__":
    create_app().run(host="127.0.0.1", port=5000, debug=False)
