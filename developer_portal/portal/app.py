"""FastAPI browser dashboard and FM Solutions device endpoints."""

import hmac
import os
import re
import secrets
from datetime import date, timedelta, timezone
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import urlsplit
from uuid import UUID

from fastapi import Depends, FastAPI, Form, Header, HTTPException, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, Field, StringConstraints

from . import backup, config, guard, recovery, security, store
from .storage import STATE_FILENAME, DeveloperPassword, LocalFile, StorageError

PORTAL_ROOT = Path(__file__).resolve().parents[1]
TOKEN_PATTERN = r"^[A-Za-z0-9_-]{43,128}$"
DeviceToken = Annotated[str, StringConstraints(pattern=TOKEN_PATTERN)]


class ExpiredLoginForm(Exception):
    def __init__(self, reason):
        self.reason = reason


class PortalChallenge(BaseModel):
    challenge: Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{43}$")]


class Activation(BaseModel):
    installation_id: UUID
    code: Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{32}$")]
    device_token: DeviceToken


class Heartbeat(BaseModel):
    installation_id: UUID
    username: Annotated[str, StringConstraints(strip_whitespace=True, max_length=80)] | None = None
    app_state: Literal["login", "signed_in", "locked"]
    desktop_open: Annotated[bool, Field(strict=True)] | None = None
    applied_version: Annotated[int, Field(strict=True, ge=1, le=2**63 - 1)] | None = None
    applied_enabled: Annotated[bool, Field(strict=True)] | None = None


def configured_origin(public_origin: str | None = None):
    parsed = urlsplit(config.PUBLIC_ORIGIN if public_origin is None else public_origin)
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
        raise RuntimeError("Use the portal's HTTPS origin or loopback HTTP for local testing.")
    return f"{parsed.scheme}://{parsed.netloc.lower()}"


def payment_schedule(billing, today):
    if not billing:
        return None
    due = store.payment_due(billing)
    days = (due - today).days
    if days < 0:
        status = "Overdue"
    elif days == 0:
        status = "Due today"
    elif days <= 7:
        status = "Due soon"
    else:
        status = "Upcoming"
    return {
        "start": billing["activated_on"],
        "due": due,
        "days": abs(days),
        "status": status,
        "last_paid": billing["payments"][-1] if billing["payments"] else None,
    }


def pending_access(row):
    if row["installation_id"] is not None and (
        row["applied_version"] != row["version"] or row["applied_enabled"] != row["enabled"]
    ):
        return "Unlock pending" if row["enabled"] else "Lock pending"


def display_licenses(licenses):
    states = {"login": "At login", "signed_in": "Signed in", "locked": "Locked"}
    today = store.billing_today()
    rows = []
    for license in licenses:
        seen = license["last_seen"]
        has_device = license["has_device"]
        enabled = license["enabled"]
        desktop_open = license.get("desktop_open")
        online = license["online"]
        state = None
        if not has_device:
            software = None
        elif desktop_open is False:
            software = "Closed"
        elif online:
            software = "Running" if desktop_open is True else "Connected"
            state = states.get(license["app_state"])
        elif seen:
            software, state = "No signal", "Offline or closed"
        else:
            software = "Waiting for first check"
        words = license["label"].split()
        initials = words[0][0] + words[-1][0] if len(words) > 1 else license["label"][:2]
        rows.append({
            "initials": initials.upper()[:2],
            "color": int(security.digest(license["label"])[:8], 16) % 6,
            "id": str(license["id"]),
            "label": license["label"],
            "username": license["username"],
            "online": online,
            "software": software,
            "seen_iso": seen.isoformat() if seen else None,
            "seen_display": seen.astimezone(timezone(timedelta(hours=5))).strftime("%d %b %Y, %I:%M %p") if seen else None,
            "version": license["version"],
            "state_label": state,
            "enabled": enabled,
            "pending_label": pending_access(license),
            "has_device": has_device,
            "schedule": payment_schedule(license.get("billing"), today),
        })
    return rows


def create_app(*, public_origin: str | None = None, state_path: str | Path | None = None,
               initial_login: Path | None = None, recovery_directory: Path | None = None):
    if public_origin is None:
        public_origin = os.getenv("PORTAL_PUBLIC_ORIGIN")
    origin = configured_origin(public_origin)
    signing_key = os.getenv("PORTAL_SIGNING_KEY", config.SIGNING_KEY)
    if not signing_key:
        raise RuntimeError("Set PORTAL_SIGNING_KEY or start a new local portal with python -m portal.")
    key = security.signing_key(signing_key)
    public_key = security.encode(key.public_key().public_bytes_raw())
    admin_username, password_hash = store.developer_credentials()

    path = state_path or os.getenv("PORTAL_STATE_FILE") or PORTAL_ROOT / "data" / STATE_FILENAME
    local_file = LocalFile(path)
    passwords = DeveloperPassword(local_file.path, initial_login, password_hash)

    limits = guard.AttemptLimit(local_file.path)

    def account_id(data):
        return guard.account(admin_username, data)

    if local_file.path.is_relative_to((PORTAL_ROOT / "static").resolve()):
        raise RuntimeError("The portal state file must be outside the public static folder.")

    secure = origin.startswith("https://")
    cookie_prefix = "__Host-" if secure else ""
    session_cookie = cookie_prefix + "fm_portal_session"
    csrf_cookie = cookie_prefix + "fm_portal_csrf"
    notice_prefix = cookie_prefix + "fm_portal_notice_"

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.mount("/static", StaticFiles(directory=PORTAL_ROOT / "static"), name="static")
    templates = Jinja2Templates(directory=PORTAL_ROOT / "templates")

    @app.middleware("http")
    async def browser_headers(request: Request, call_next):
        # Keep local forms and cookies on the configured browser origin.
        configured = urlsplit(origin)
        loopback = {"localhost", "127.0.0.1", "::1"}
        if (
            request.method in {"GET", "HEAD"}
            and request.url.path in {"/", "/login"}
            and configured.scheme == request.url.scheme == "http"
            and configured.hostname in loopback
            and request.url.hostname in loopback
            and (configured.port or 80) == (request.url.port or 80)
            and request.url.netloc.lower() != configured.netloc.lower()
        ):
            target = origin + request.url.path
            if request.url.query:
                target += "?" + request.url.query
            return RedirectResponse(target, status_code=307, headers={"Cache-Control": "no-store"})
        if request.method == "POST" and request.url.path.rstrip("/") == "/backups/restore" and (
            not re.fullmatch(r"[0-9]{1,10}", request.headers.get("content-length", ""))
            or int(request.headers["content-length"]) > backup.MAX_BYTES + 16 * 1024
        ):
            # Reject oversized multipart bodies before the upload parser spools them.
            response = JSONResponse({"detail": "Choose a backup file of 5 MB or less."}, status_code=413)
        else:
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

    @app.exception_handler(StorageError)
    async def file_unavailable(_request, _error):
        return JSONResponse({"detail": "Cannot access the portal data file. Please try again."}, status_code=503)

    @app.exception_handler(backup.BackupError)
    async def invalid_backup(_request, error):
        return JSONResponse({"detail": str(error)}, status_code=400)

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
    async def expired_login(request, error):
        return page(request, "login.html", {
            "two_step": "factor" in passwords.read(),
            "error": "Your sign-in form expired. " + error.reason,
            "login_url": origin + "/login",
        }, 403)

    def csrf_check(request: Request, csrf_token: Annotated[str, Form(max_length=128)]):
        cookie = request.cookies.get(csrf_cookie, "")
        posted_origin = request.headers.get("origin")
        reason = None
        if posted_origin is not None and posted_origin != origin:
            reason = "The browser address does not match the configured portal address. Open the sign-in link below."
        elif not re.fullmatch(TOKEN_PATTERN, cookie):
            reason = "The browser did not send the portal cookie. Allow cookies for this site and open the sign-in link below."
        elif not re.fullmatch(TOKEN_PATTERN, csrf_token) or not hmac.compare_digest(cookie, csrf_token):
            reason = "This form no longer matches the browser cookie. Open the sign-in link below and enter your credentials again."
        if reason:
            if request.url.path == "/login":
                raise ExpiredLoginForm(reason)
            raise HTTPException(403, "The form expired. Reload the page and try again.")

    def signed_in_developer(request, state):
        token = request.cookies.get(session_cookie, "")
        if re.fullmatch(TOKEN_PATTERN, token):
            username = state.session_developer(token, account_id(passwords.read()))
            if username == admin_username:
                return username
        raise HTTPException(303, headers={"Location": "/login"})

    CheckForm = Annotated[None, Depends(csrf_check)]

    @app.post("/backups/download")
    def download_backup(request: Request, form: CheckForm):
        def snapshot(state):
            signed_in_developer(request, state)
            return backup.ClientBackup.capture(state, origin, public_key)

        data = local_file.run(snapshot)
        filename = data.created_at.strftime("FM-clients-%Y-%m-%d-%H%M%S-UTC.json")
        return Response(data.export(key), media_type="application/json", headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
        })

    @app.post("/backups/signing-key")
    def download_signing_key(request: Request, form: CheckForm):
        local_file.run(lambda state: signed_in_developer(request, state))
        data = recovery.published_backup(recovery_directory, public_key)
        if data is None:
            raise HTTPException(404, "No verified signing key backup is available.")
        return Response(data, media_type="application/octet-stream", headers={
            "Content-Disposition": f'attachment; filename="{recovery.FILENAME}"',
        })

    @app.post("/backups/restore")
    def restore_backup(request: Request, form: CheckForm, file: UploadFile):
        local_file.run(lambda state: signed_in_developer(request, state))
        data = backup.ClientBackup.load(file.file.read(backup.MAX_BYTES + 1))

        def restore(state):
            signed_in_developer(request, state)
            return data.restore_into(state)

        added, skipped = local_file.run(restore)
        return {
            "added": added, "skipped": skipped,
            "different_portal": data.portal_url != origin or data.public_key != public_key,
        }

    @app.get("/backups/desktop-config")
    def desktop_config(request: Request):
        local_file.run(lambda state: signed_in_developer(request, state))
        return JSONResponse({"portal_url": origin, "public_key": public_key}, headers={
            "Content-Disposition": 'attachment; filename="fm-license.json"',
        })

    def activation_redirect(request, state, code):
        # The short-lived cookie carries the code across workers. The state file
        # holds only hashes and allows this session to collect the notice once.
        notice_id = state.save_activation_notice(request.cookies[session_cookie], code)
        response = RedirectResponse(f"/?notice={notice_id}", status_code=303)
        set_cookie(response, notice_prefix + notice_id, code, max_age=120)
        return response

    @app.get("/login")
    def login_page(request: Request):
        return page(request, "login.html", {"username": "", "two_step": "factor" in passwords.read()})

    @app.post("/login")
    def login(
        request: Request,
        username: Annotated[str, Form(max_length=80)],
        password: Annotated[str, Form(max_length=256)],
        form: CheckForm,
        code: Annotated[str, Form(max_length=32)] = "",
    ):
        username = username.strip().lower()
        wait, data = local_file.run(lambda _: (limits.reserve("login"), passwords.read()))
        context = {"username": username, "two_step": "factor" in data}
        if wait:
            context["error"] = f"Too many attempts. Try again in {wait} seconds."
            response = page(request, "login.html", context, 429)
            response.headers["Retry-After"] = str(wait)
            return response
        saved_hash = data["password_hash"] if username == admin_username else None

        def start_session(state):
            current = passwords.read()
            if account_id(data) != account_id(current):
                return None
            if "factor" in current:
                if not guard.verify(current["factor"], code):
                    return None
                passwords.save(current)
            limits.clear("login")
            return state.create_session(username, account_id(current))

        # Keep expensive password checks outside the file lock used by desktop heartbeats.
        token = local_file.run(start_session) if security.check_password(password, saved_hash) else None
        if not token:
            context["error"] = ("Check your username and password, then enter a fresh code." if context["two_step"]
                                else "Username or password is incorrect.")
            return page(request, "login.html", context, 401)
        if initial_login is not None:
            # The owner already has a copy. Retain just the password hash on the volume.
            initial_login.unlink(missing_ok=True)
        response = RedirectResponse("/", status_code=303)
        set_cookie(response, session_cookie, token)
        set_cookie(response, csrf_cookie, secrets.token_urlsafe(32))
        return response

    def authorize_settings(request, password):
        def reserve(state):
            signed_in_developer(request, state)
            wait = limits.reserve("settings")
            if wait:
                raise HTTPException(429, f"Too many attempts. Try again in {wait} seconds.",
                                    headers={"Retry-After": str(wait)})
            return passwords.read()["password_hash"]

        verifier = local_file.run(reserve)
        if password is not None and not security.check_password(password, verifier):
            raise HTTPException(400, "Your current password is incorrect.")

    def settings_changed():
        response = JSONResponse({"changed": True})
        response.delete_cookie(session_cookie, secure=secure, httponly=True, samesite="strict")
        set_cookie(response, csrf_cookie, secrets.token_urlsafe(32))
        return response

    def verify_code(data, code):
        if not guard.verify(data["factor"], code):
            raise HTTPException(400, "Enter a fresh authenticator code or an unused recovery code.")

    @app.post("/account/password")
    def change_password(
        request: Request, form: CheckForm,
        current_password: Annotated[str, Form(max_length=256)],
        new_password: Annotated[str, Form(max_length=256)],
        confirm_password: Annotated[str, Form(max_length=256)],
        code: Annotated[str, Form(max_length=32)] = "",
    ):
        if len(new_password) < 12 or not new_password.strip():
            raise HTTPException(400, "Use 12 to 256 characters for the new password.")
        if new_password != confirm_password:
            raise HTTPException(400, "The new passwords do not match.")
        if current_password == new_password:
            raise HTTPException(400, "Choose a different password.")
        authorize_settings(request, current_password)
        updated = security.password_hash(new_password)

        def save(state):
            signed_in_developer(request, state)
            data = passwords.read()
            if "factor" in data:
                verify_code(data, code)
            data.pop("pending", None)
            data["password_hash"] = updated
            limits.clear("settings")
            passwords.save(data)

        local_file.run(save)
        return settings_changed()

    @app.post("/account/two-step")
    def two_step(request: Request, form: CheckForm,
                 action: Annotated[Literal["begin", "enable", "disable"], Form()],
                 current_password: Annotated[str, Form(max_length=256)] = "",
                 code: Annotated[str, Form(max_length=32)] = ""):
        # Confirmation is bound to the session that just supplied the password.
        authorize_settings(request, None if action == "enable" else current_password)

        def update(state):
            signed_in_developer(request, state)
            data = passwords.read()
            token = request.cookies[session_cookie]
            if (action == "disable") != ("factor" in data):
                raise HTTPException(409, "Settings changed. Reload the page.")
            result = None
            if action == "begin":
                result = guard.begin(data, token, admin_username)
            elif action == "enable":
                if not guard.enable(data, token, code):
                    raise HTTPException(400, "Check the six digits. If 10 minutes have passed, restart setup.")
            else:
                verify_code(data, code)
                del data["factor"]
                data["generation"] = secrets.token_hex(16)
            limits.clear("settings")
            passwords.save(data)
            return result

        return local_file.run(update) or settings_changed()

    @app.post("/logout")
    def logout(request: Request, form: CheckForm):
        def sign_out(state):
            signed_in_developer(request, state)
            state.delete_session(request.cookies[session_cookie])

        local_file.run(sign_out)
        response = RedirectResponse("/login", status_code=303)
        response.delete_cookie(session_cookie, secure=secure, httponly=True, samesite="strict")
        set_cookie(response, csrf_cookie, secrets.token_urlsafe(32))
        return response

    @app.get("/")
    def dashboard_page(request: Request, notice: str | None = None):
        def render(state):
            notice_cookie = None
            context = {"developer_username": signed_in_developer(request, state)}
            factor = passwords.read().get("factor")
            context["two_step"] = factor is not None
            context["codes_left"] = len(factor["recovery"]) if factor else 0
            context["key_backup_ready"] = recovery.published_backup(recovery_directory, public_key) is not None
            context["rows"] = display_licenses(state.license_rows())
            context["today"] = store.billing_today()
            if notice == "empty-label":
                context["error"] = "Enter a client name."
            elif notice == "schedule-changed":
                context["error"] = "This schedule has already changed. Check the current due date."
            elif notice == "invalid-start":
                context["error"] = "Enter an activation date on or before today."
            elif notice and re.fullmatch(r"[A-Za-z0-9_-]{22}", notice):
                notice_cookie = notice_prefix + notice
                code = request.cookies.get(notice_cookie, "")
                if re.fullmatch(r"[A-Za-z0-9_-]{32}", code):
                    label = state.take_activation_notice(request.cookies[session_cookie], notice, code)
                    if label:
                        context.update(activation_code=code, code_label=label, portal_url=origin)
                if "activation_code" not in context:
                    context["message"] = (
                        "The one-time code is no longer visible. If the client is awaiting activation, "
                        "use Replace activation code in the Access column to issue a new one."
                    )
            return page(request, "dashboard.html", context), notice_cookie

        response, notice_cookie = local_file.run(render)
        if notice_cookie:
            response.delete_cookie(notice_cookie, secure=secure, httponly=True, samesite="strict")
        return response

    @app.post("/licenses")
    def add_license(request: Request, form: CheckForm, label: Annotated[str, Form(max_length=100)]):
        label = label.strip()

        def create(state):
            developer = signed_in_developer(request, state)
            if not label:
                return RedirectResponse("/?notice=empty-label", status_code=303)
            code = state.create_license(label, developer)
            return activation_redirect(request, state, code)

        return local_file.run(create)

    @app.post("/licenses/{license_id}/delete")
    def delete_license(request: Request, license_id: UUID, form: CheckForm):
        local_file.run(lambda state: state.delete_license(license_id, signed_in_developer(request, state)))
        return RedirectResponse("/", status_code=303)

    @app.post("/licenses/{license_id}/billing")
    def update_billing(
        request: Request, license_id: UUID, form: CheckForm,
        action: Annotated[Literal["start", "pay", "undo"], Form()],
        expected_due: Annotated[date | None, Form()] = None,
        activated_on: Annotated[date | None, Form()] = None,
    ):
        def update(state):
            signed_in_developer(request, state)
            row = state.active(license_id)
            if row is None:
                raise HTTPException(404, "Client license not found.")
            billing = row.get("billing")
            today = store.billing_today()
            stale = RedirectResponse("/?notice=schedule-changed", status_code=303)
            if action == "start":
                # Earlier portal versions did not store the first activation.
                if billing or row["installation_id"] is None:
                    return stale
                if not activated_on or activated_on > today:
                    return RedirectResponse("/?notice=invalid-start", status_code=303)
                row["billing"] = store.Billing(activated_on=activated_on, payments=[])
            else:
                # Check under the same file lock as the write, including double submits.
                if not billing or expected_due != store.payment_due(billing):
                    return stale
                payments = billing["payments"]
                if action == "pay":
                    if len(payments) >= store.MAX_PAYMENT_MONTHS:
                        raise HTTPException(409, "Payment history is full.")
                    payments.append(today)
                elif payments:
                    payments.pop()
                else:
                    return stale
            return RedirectResponse(f"/#license-{license_id}", status_code=303)

        return local_file.run(update)

    @app.post("/licenses/{license_id}/access")
    def update_access(
        request: Request, license_id: UUID, form: CheckForm, enabled: Annotated[Literal["true", "false"], Form()],
        expected_version: Annotated[int | None, Form(ge=1)] = None,
    ):
        def change_access(state):
            developer = signed_in_developer(request, state)
            row = state.active(license_id)
            if row and expected_version is not None and row["version"] != expected_version:
                raise HTTPException(409, "This license changed. Check its current access and try again.")
            if not state.set_access(license_id, enabled == "true", developer):
                raise HTTPException(404, "Client license not found.")
            return {"enabled": row["enabled"], "pending": pending_access(row), "version": row["version"]}

        result = local_file.run(change_access)
        if request.headers.get("accept") == "application/json":
            return result
        return RedirectResponse(f"/#license-{license_id}", status_code=303)

    @app.post("/licenses/{license_id}/replace")
    def replace(request: Request, license_id: UUID, form: CheckForm):
        def replace_code(state):
            developer = signed_in_developer(request, state)
            code = state.replace_device(license_id, developer)
            if code is None:
                raise HTTPException(404, "Client license not found.")
            return activation_redirect(request, state, code)

        return local_file.run(replace_code)

    @app.post("/api/v1/identity")
    def portal_identity(body: PortalChallenge):
        # Allow a desktop to check a new address before disclosing its activation code.
        message = b"FM Solutions portal v1\0" + origin.encode() + b"\0" + body.challenge.encode("ascii")
        return {"proof": security.encode(key.sign(message))}

    @app.post("/api/v1/activate")
    def activate(body: Activation):
        try:
            state = local_file.run(lambda data: data.activate(body.installation_id, body.code, body.device_token))
        except store.InstallationConflict:
            raise HTTPException(409, "An installation is already registered with these details.") from None
        if state is None:
            raise HTTPException(403, "This activation code is invalid, expired, or already in use.")
        return {"decision": security.issue_decision(key, body.installation_id, state["enabled"], state["version"])}

    @app.post("/api/v1/heartbeat")
    def heartbeat(body: Heartbeat, authorization: Annotated[str | None, Header()] = None):
        scheme, _, credential = (authorization or "").partition(" ")
        if scheme.lower() != "bearer" or not re.fullmatch(TOKEN_PATTERN, credential):
            raise HTTPException(401, "Device authorization required.", headers={"WWW-Authenticate": "Bearer"})
        state = local_file.run(lambda data: data.heartbeat(
            body.installation_id, credential, body.username or None,
            body.app_state, body.applied_version, body.applied_enabled, body.desktop_open,
        ))
        if state is None:
            raise HTTPException(401, "Device authorization required.", headers={"WWW-Authenticate": "Bearer"})
        return {"decision": security.issue_decision(key, body.installation_id, state["enabled"], state["version"])}

    return app
