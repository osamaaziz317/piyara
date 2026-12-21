"""FastAPI browser dashboard and the two FM Solutions device endpoints."""

import hmac
import os
import re
import secrets
from datetime import UTC
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import urlsplit
from uuid import UUID

from fastapi import Depends, FastAPI, Form, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from psycopg import OperationalError
from psycopg.errors import UniqueViolation
from pydantic import BaseModel, Field, StringConstraints

from . import database, security

PORTAL_ROOT = Path(__file__).resolve().parents[1]
TOKEN_PATTERN = r"^[A-Za-z0-9_-]{43,128}$"
DeviceToken = Annotated[str, StringConstraints(pattern=TOKEN_PATTERN)]


class ExpiredLoginForm(Exception):
    pass


class Activation(BaseModel):
    installation_id: UUID
    code: Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{32}$")]
    device_token: DeviceToken


class Heartbeat(BaseModel):
    installation_id: UUID
    username: Annotated[str, StringConstraints(strip_whitespace=True, max_length=80)] | None = None
    app_state: Literal["login", "signed_in", "locked"]
    applied_version: Annotated[int, Field(strict=True, ge=1, le=2**63 - 1)] | None = None
    applied_enabled: Annotated[bool, Field(strict=True)] | None = None


def configured_origin():
    parsed = urlsplit(os.environ.get("PORTAL_PUBLIC_ORIGIN", ""))
    if (
        not parsed.hostname
        or parsed.username is not None
        or parsed.path not in ("", "/")
        or parsed.query
        or parsed.fragment
        or not (parsed.scheme == "https" or (
            parsed.scheme == "http" and parsed.hostname in ("127.0.0.1", "localhost", "::1")
        ))
    ):
        raise RuntimeError("Set PORTAL_PUBLIC_ORIGIN to the portal HTTPS origin, or loopback HTTP for local testing.")
    return f"{parsed.scheme}://{parsed.netloc.lower()}"


def display_licenses(licenses):
    states = {"login": "At login", "signed_in": "Signed in", "locked": "Locked"}
    rows = []
    for license in licenses:
        seen = license["last_seen"]
        has_device = license["has_device"]
        enabled = license["enabled"]
        state = states.get(license["app_state"], "Waiting for first check" if has_device else "Awaiting activation")
        pending = has_device and (
            license["applied_version"] != license["version"] or license["applied_enabled"] != enabled
        )
        rows.append({
            "id": str(license["id"]),
            "label": license["label"],
            "username": license["username"],
            "online": bool(license["online"]),
            "seen_iso": seen.isoformat() if seen else None,
            "seen_display": seen.astimezone(UTC).strftime("%d %b %Y, %H:%M UTC") if seen else None,
            "state_label": state,
            "enabled": enabled,
            "pending_label": ("Unlock pending" if enabled else "Lock pending") if pending else None,
            "has_device": has_device,
        })
    return rows


def create_app():
    dsn = database.database_url()
    origin = configured_origin()
    key = security.signing_key(os.environ.get("PORTAL_SIGNING_KEY", ""))
    secure = origin.startswith("https://")
    cookie_prefix = "__Host-" if secure else ""
    session_cookie = cookie_prefix + "fm_portal_session"
    csrf_cookie = cookie_prefix + "fm_portal_csrf"

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.mount("/static", StaticFiles(directory=PORTAL_ROOT / "static"), name="static")
    templates = Jinja2Templates(directory=PORTAL_ROOT / "templates")

    @app.middleware("http")
    async def browser_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        # Form POSTs need a same-origin Origin header for the CSRF check.
        response.headers["Referrer-Policy"] = "same-origin"
        response.headers["Content-Security-Policy"] = (
            "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; "
            "font-src 'self'; connect-src 'self'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'"
        )
        if not request.url.path.startswith("/static/"):
            response.headers["Cache-Control"] = "no-store"
        if secure:
            response.headers["Strict-Transport-Security"] = "max-age=31536000"
        return response

    @app.exception_handler(RequestValidationError)
    async def invalid_request(_request, _error):
        return JSONResponse({"detail": "Invalid request."}, status_code=422)

    @app.exception_handler(OperationalError)
    async def database_unavailable(_request, _error):
        return JSONResponse({"detail": "The developer portal database is temporarily unavailable."}, status_code=503)

    def set_cookie(response, name, value, max_age=12 * 60 * 60):
        response.set_cookie(name, value, max_age=max_age, secure=secure, httponly=True, samesite="strict")

    def page(request, template, context, status_code=200):
        cookie = request.cookies.get(csrf_cookie, "")
        csrf_token = cookie if re.fullmatch(TOKEN_PATTERN, cookie) else secrets.token_urlsafe(32)
        response = templates.TemplateResponse(
            request=request, name=template, context={"csrf_token": csrf_token, **context}, status_code=status_code
        )
        if cookie != csrf_token:
            set_cookie(response, csrf_cookie, csrf_token)
        return response

    @app.exception_handler(ExpiredLoginForm)
    async def expired_login(request, _error):
        return page(request, "login.html", {
            "error": "Your sign-in form expired. Enter your credentials again.",
        }, 403)

    def csrf_check(request: Request, csrf_token: Annotated[str, Form(max_length=128)]):
        cookie = request.cookies.get(csrf_cookie, "")
        posted_origin = request.headers.get("origin")
        if (
            not re.fullmatch(TOKEN_PATTERN, cookie)
            or not re.fullmatch(TOKEN_PATTERN, csrf_token)
            or not hmac.compare_digest(cookie, csrf_token)
            or (posted_origin is not None and posted_origin != origin)
        ):
            if request.url.path == "/login":
                raise ExpiredLoginForm()
            raise HTTPException(403, "The form expired. Reload the page and try again.")

    def signed_in_developer(request: Request):
        token = request.cookies.get(session_cookie, "")
        if re.fullmatch(TOKEN_PATTERN, token):
            with database.connect(dsn) as conn:
                username = database.session_developer(conn, token)
            if username:
                return username
        raise HTTPException(303, headers={"Location": "/login"})

    Developer = Annotated[str, Depends(signed_in_developer)]
    CheckForm = Annotated[None, Depends(csrf_check)]

    def dashboard(request, developer, **context):
        with database.connect(dsn) as conn:
            rows = display_licenses(database.license_rows(conn))
        return page(request, "dashboard.html", {"rows": rows, "developer_username": developer, **context})

    @app.get("/login")
    def login_page(request: Request):
        return page(request, "login.html", {"username": ""})

    @app.post("/login")
    def login(
        request: Request,
        username: Annotated[str, Form(max_length=80)],
        password: Annotated[str, Form(max_length=256)],
        form: CheckForm,
    ):
        username = username.strip().lower()
        token = None
        with database.connect(dsn) as conn:
            saved_hash = database.developer_hash(conn, username)
            if security.check_password(password, saved_hash):
                token = database.create_session(conn, username, saved_hash)
        if not token:
            return page(request, "login.html", {"username": username, "error": "Username or password is incorrect."}, 401)
        response = RedirectResponse("/", status_code=303)
        set_cookie(response, session_cookie, token)
        set_cookie(response, csrf_cookie, secrets.token_urlsafe(32))
        return response

    @app.post("/logout")
    def logout(request: Request, developer: Developer, form: CheckForm):
        with database.connect(dsn) as conn:
            database.delete_session(conn, request.cookies[session_cookie])
        response = RedirectResponse("/login", status_code=303)
        response.delete_cookie(session_cookie, secure=secure, httponly=True, samesite="strict")
        set_cookie(response, csrf_cookie, secrets.token_urlsafe(32))
        return response

    @app.get("/")
    def dashboard_page(request: Request, developer: Developer):
        return dashboard(request, developer)

    @app.post("/licenses")
    def add_license(request: Request, developer: Developer, form: CheckForm, label: Annotated[str, Form(max_length=100)]):
        label = label.strip()
        if not label:
            return dashboard(request, developer, error="Enter a client name.")
        with database.connect(dsn) as conn:
            code = database.create_license(conn, label, developer)
        return dashboard(request, developer, activation_code=code, code_label=label)

    @app.post("/licenses/{license_id}/delete")
    def delete_license(license_id: UUID, developer: Developer, form: CheckForm):
        with database.connect(dsn) as conn:
            database.delete_license(conn, license_id, developer)
        return RedirectResponse("/", status_code=303)

    @app.post("/licenses/{license_id}/access")
    def update_access(
        license_id: UUID, developer: Developer, form: CheckForm, enabled: Annotated[Literal["true", "false"], Form()]
    ):
        with database.connect(dsn) as conn:
            if not database.set_access(conn, license_id, enabled == "true", developer):
                raise HTTPException(404, "Client license not found.")
        return RedirectResponse("/", status_code=303)

    @app.post("/licenses/{license_id}/replace")
    def replace(request: Request, license_id: UUID, developer: Developer, form: CheckForm):
        with database.connect(dsn) as conn:
            result = database.replace_device(conn, license_id, developer)
        if result is None:
            raise HTTPException(404, "Client license not found.")
        code, label = result
        return dashboard(request, developer, activation_code=code, code_label=label)

    @app.post("/api/v1/activate")
    def activate(body: Activation):
        try:
            with database.connect(dsn) as conn:
                state = database.activate(conn, body.installation_id, body.code, body.device_token)
        except UniqueViolation:
            raise HTTPException(409, "An installation is already registered with these details.") from None
        if state is None:
            raise HTTPException(403, "This activation code is invalid, expired, or already in use.")
        return {"decision": security.issue_decision(key, body.installation_id, state["enabled"], state["version"])}

    @app.post("/api/v1/heartbeat")
    def heartbeat(body: Heartbeat, authorization: Annotated[str | None, Header()] = None):
        scheme, _, credential = (authorization or "").partition(" ")
        if scheme.lower() != "bearer" or not re.fullmatch(TOKEN_PATTERN, credential):
            raise HTTPException(401, "Device authorization required.", headers={"WWW-Authenticate": "Bearer"})
        with database.connect(dsn) as conn:
            state = database.heartbeat(
                conn, body.installation_id, credential, body.username or None,
                body.app_state, body.applied_version, body.applied_enabled,
            )
        if state is None:
            raise HTTPException(401, "Device authorization required.", headers={"WWW-Authenticate": "Bearer"})
        return {"decision": security.issue_decision(key, body.installation_id, state["enabled"], state["version"])}

    return app
