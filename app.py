"""Run FM Solutions with a local PostgreSQL database and desktop browser window."""

import argparse
import getpass
import hmac
import json
import mimetypes
import os
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import ExitStack
from decimal import Decimal
from http import HTTPStatus
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit

WEB_ROOT = Path(__file__).resolve().parent / "web"
ADDRESS = "127.0.0.1"
DEFAULT_PORT = 8765
DEFAULT_WINDOW_SIZE = (1440, 940)
INITIAL_LOGIN_WINDOW_SIZE = (820, 620)
WINDOW_ACTIONS = {"minimize", "maximize", "restore", "close-window", "resize-login", "default-size"}
WEB_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".woff2": "font/woff2",
}


def installed_browser():
    names = ("msedge.exe", "chrome.exe") if sys.platform == "win32" else (
        "google-chrome", "chromium", "chromium-browser", "microsoft-edge"
    )
    for name in names:
        program = shutil.which(name)
        if program:
            return program
    if sys.platform == "win32":
        locations = ("PROGRAMFILES(X86)", "PROGRAMFILES", "LOCALAPPDATA")
        for relative in ("Microsoft/Edge/Application/msedge.exe", "Google/Chrome/Application/chrome.exe"):
            for location in locations:
                if location in os.environ:
                    candidate = Path(os.environ[location]) / relative
                    if candidate.is_file():
                        return str(candidate)
        if getattr(sys, "frozen", False):
            bundled = Path(sys.executable).resolve().parents[1] / "browser" / "chrome.exe"
            if bundled.is_file():
                return str(bundled)
    return None


def desktop_profile():
    if sys.platform == "win32":
        return Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local")) / "FM Solutions" / "Prototype"
    return Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / "fm-solutions" / "prototype"


def disable_print_headers(profile):
    preferences_path = profile / "Default" / "Preferences"
    preferences_path.parent.mkdir(parents=True, exist_ok=True)
    preferences = json.loads(preferences_path.read_text(encoding="utf-8")) if preferences_path.exists() else {}
    sticky = preferences.setdefault("printing", {}).setdefault("print_preview_sticky_settings", {})
    app_state = json.loads(sticky.get("appState") or '{"version":2}')
    app_state["isHeaderFooterEnabled"] = False
    sticky["appState"] = json.dumps(app_state, separators=(",", ":"))

    temporary_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=preferences_path.parent, delete=False
        ) as temporary:
            temporary_path = Path(temporary.name)
            json.dump(preferences, temporary, separators=(",", ":"))
        os.replace(temporary_path, preferences_path)
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)


def control_windows_browser(process_id, action, size=None):
    from ctypes import (
        POINTER,
        Structure,
        byref,
        sizeof,
        windll,
        wintypes,
    )
    from shop.windows_desktop import browser_windows, request_window_close

    user32 = windll.user32
    windows = browser_windows(process_id)
    user32.IsZoomed.argtypes = [wintypes.HWND]
    user32.IsIconic.argtypes = [wintypes.HWND]
    user32.ShowWindow.argtypes = [wintypes.HWND, wintypes.INT]
    user32.GetWindowRect.argtypes = [wintypes.HWND, POINTER(wintypes.RECT)]
    user32.GetClientRect.argtypes = [wintypes.HWND, POINTER(wintypes.RECT)]
    user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
    user32.MonitorFromWindow.restype = wintypes.HANDLE

    class MonitorInfo(Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD),
            ("rcMonitor", wintypes.RECT),
            ("rcWork", wintypes.RECT),
            ("dwFlags", wintypes.DWORD),
        ]

    user32.GetMonitorInfoW.argtypes = [wintypes.HANDLE, POINTER(MonitorInfo)]
    user32.SetWindowPos.argtypes = [
        wintypes.HWND, wintypes.HWND, wintypes.INT, wintypes.INT,
        wintypes.INT, wintypes.INT, wintypes.UINT,
    ]

    if not windows:
        return False
    if action == "close-window":
        return request_window_close(windows[0])
    if action in {"resize-login", "default-size"}:
        window = windows[0]
        scale_x = scale_y = 1
        if action == "resize-login":
            client = wintypes.RECT()
            if not user32.GetClientRect(window, byref(client)):
                return False
            viewport_width, viewport_height = size[2:]
            scale_x = (client.right - client.left) / viewport_width
            scale_y = (client.bottom - client.top) / viewport_height
            user32.ShowWindow(window, 9)
        if action == "default-size":
            width, height = DEFAULT_WINDOW_SIZE
        else:
            width, height, viewport_width, viewport_height = size
            outer = wintypes.RECT()
            client = wintypes.RECT()
            if not user32.GetWindowRect(window, byref(outer)) or not user32.GetClientRect(window, byref(client)):
                return False
            client_width = client.right - client.left
            client_height = client.bottom - client.top
            width = round(width * scale_x) + (outer.right - outer.left - client_width)
            height = round(height * scale_y) + (outer.bottom - outer.top - client_height)
            monitor = user32.MonitorFromWindow(window, 2)
            monitor_info = MonitorInfo()
            monitor_info.cbSize = sizeof(MonitorInfo)
            if not monitor or not user32.GetMonitorInfoW(monitor, byref(monitor_info)):
                return False
            work = monitor_info.rcWork
            x = work.left + (work.right - work.left - width) // 2
            y = work.top + (work.bottom - work.top - height) // 2
            flags = 0x0004 | 0x0010
        if action == "default-size":
            x = y = 0
            flags = 0x0002 | 0x0004 | 0x0010
        return bool(user32.SetWindowPos(window, None, x, y, width, height, flags))
    show_command = {"minimize": 6, "maximize": 3, "restore": 9}[action]
    user32.ShowWindow(windows[0], show_command)
    if action == "maximize":
        return bool(user32.IsZoomed(windows[0]))
    if action == "minimize":
        return bool(user32.IsIconic(windows[0]))
    return not user32.IsZoomed(windows[0]) and not user32.IsIconic(windows[0])


class PrototypeServer(ThreadingHTTPServer):
    browser_pid = None

    def __init__(self, port, desktop_window, license_client=None):
        super().__init__((ADDRESS, port), PrototypeHandler)
        # Join pending desktop requests before taking the closing snapshot.
        self.daemon_threads = not desktop_window
        self.workspace_opened = False
        self.host_header = f"{ADDRESS}:{self.server_port}"
        self.origin = f"http://{self.host_header}"
        self.window_token = secrets.token_urlsafe(24) if desktop_window and sys.platform == "win32" else ""
        self.desktop_loaded = threading.Event()
        self.license_client = license_client
        self.owner_setup = None

    def request(self, payload, token):
        from shop import api

        def business_request(op):
            if op == "claimOwner":
                claim = payload.pop("claim", "")
                if not self.owner_setup or not isinstance(claim, str) or not hmac.compare_digest(
                    claim, self.owner_setup
                ):
                    raise PermissionError("Open the desktop launcher to set the first owner password.")
            result, status, cookie = api.request(payload, token)
            if op in ("bootstrap", "claimOwner", "signIn") and status == 200 and result["value"].get("session"):
                self.workspace_opened = True
            if op == "claimOwner" and status == 200:
                self.owner_setup = None
            return result, status, cookie

        op = payload.get("op")
        client = self.license_client
        if op == "licenseStatus":
            status = client.status() if client else {"state": "enabled", "offline": False, "expires_at": None}
            return {"value": status}, HTTPStatus.OK, None
        if op == "activateLicense" and client:
            from shop.licensing import LicenseError

            portal_url = payload.get("portalUrl")
            if not isinstance(portal_url, str) or not 1 <= len(portal_url) <= 2048:
                return {"error": "Enter the developer portal address."}, HTTPStatus.BAD_REQUEST, None
            try:
                status = client.activate(payload.get("code"), portal_url=portal_url)
                return {"value": status}, HTTPStatus.OK, None
            except LicenseError as error:
                return {"error": str(error)}, HTTPStatus.CONFLICT, None
        if not client:
            return business_request(op)
        with client.access() as access:
            if access["state"] != "enabled":
                return {
                    "error": "FM Solutions access is locked.",
                    "license": access,
                }, HTTPStatus.LOCKED, ""
            result, status, cookie = business_request(op)
            if op in ("claimOwner", "signIn", "signOut", "bootstrap", "status") and status == 200:
                value = result["value"]
                session = value.get("session")
                client.set_username(session["username"] if session else value.get("username"))
            return result, status, cookie


class PrototypeHandler(BaseHTTPRequestHandler):
    """Serve only the embedded frontend and the optional native window controls."""

    # Idle browser preconnections must not hold the desktop open indefinitely.
    timeout = 10

    def log_message(self, _format, *args):
        pass

    def do_HEAD(self):
        self.serve_asset(head_only=True)

    def do_GET(self):
        self.serve_asset()

    def serve_asset(self, head_only=False):
        if self.headers.get("Host") != self.server.host_header:
            self.send_error(HTTPStatus.BAD_REQUEST)
            return

        path = unquote(urlsplit(self.path).path)
        if path == "/desktop.js":
            config = json.dumps({"ip": ADDRESS, "windowToken": self.server.window_token})
            self.respond(f"window.fmDesktop = {config};\n".encode(), "text/javascript", head_only)
            if not head_only:
                self.server.desktop_loaded.set()
            return

        try:
            target = (WEB_ROOT / (path.lstrip("/") or "index.html")).resolve()
            if not target.is_relative_to(WEB_ROOT) or not target.is_file():
                raise ValueError("Asset not found")
            body = target.read_bytes()
        except (OSError, ValueError):
            self.send_error(HTTPStatus.NOT_FOUND)
            return

        content_type = WEB_TYPES.get(target.suffix) or mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        self.respond(body, content_type, head_only)

    def respond(self, body, content_type, head_only):
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-cache")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; base-uri 'none'; object-src 'none'; frame-ancestors 'none'; "
            "img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'"
        )
        self.end_headers()
        if not head_only:
            self.wfile.write(body)

    def serve_api(self):
        import psycopg

        from shop import api
        from shop.db import dumps

        if (
            self.headers.get("Host") != self.server.host_header
            or self.headers.get("Origin") != self.server.origin
            or self.headers.get("Content-Type", "").split(";")[0] != "application/json"
            or self.headers.get("X-FM-Request") != "desktop"
        ):
            self.send_error(403)
            return
        cookie = None
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 128 * 1024 * 1024:
                raise ValueError("Invalid request size.")
            jar = SimpleCookie()
            jar.load(self.headers.get("Cookie", ""))
            session = jar.get(f"fm_session_{self.server.server_port}")
            payload = json.loads(self.rfile.read(size), parse_float=Decimal)
            if not isinstance(payload, dict):
                raise TypeError("Expected an API request object.")
            result, status, cookie = self.server.request(payload, session.value if session else "")
        except PermissionError as error:
            result, status = {"error": str(error)}, 403
        except api.Conflict as error:
            result, status = {"error": str(error)}, 409
        except (KeyError, ValueError, TypeError, IndexError, ArithmeticError) as error:
            result, status = {"error": str(error)}, 400
        except psycopg.IntegrityError:
            result, status = (
                {"error": "This record conflicts with an existing record. Check its number and references."},
                409,
            )
        except psycopg.Error:
            result, status = (
                {"error": "Database request failed. Check the PostgreSQL service and retry."},
                503,
            )
        body = dumps(result).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        if cookie is not None:
            suffix = "" if cookie else "; Max-Age=0"
            self.send_header(
                "Set-Cookie",
                f"fm_session_{self.server.server_port}={cookie}; HttpOnly; SameSite=Strict; Path=/api{suffix}",
            )
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        if self.path == "/api":
            self.serve_api()
            return
        server = self.server
        browser_pid = server.browser_pid
        if (
            self.path != "/window"
            or self.headers.get("Host") != server.host_header
            or self.headers.get("Origin") != server.origin
            or not server.window_token
            or not hmac.compare_digest(self.headers.get("X-FM-Desktop", ""), server.window_token)
            or not browser_pid
        ):
            self.send_error(HTTPStatus.FORBIDDEN)
            return

        try:
            length = int(self.headers.get("Content-Length", "0"))
            body = self.rfile.read(length) if 0 < length <= 512 else b""
            request = json.loads(body) if self.headers.get("Content-Type") == "application/json" else {
                "action": body.decode("ascii")
            }
            action = request.get("action") if isinstance(request, dict) else ""
        except (ValueError, UnicodeDecodeError, json.JSONDecodeError):
            request = {}
            action = ""
        if action not in WINDOW_ACTIONS:
            self.send_error(HTTPStatus.BAD_REQUEST)
            return

        size = None
        if action == "resize-login":
            dimensions = [request.get(key) for key in ("width", "height", "viewportWidth", "viewportHeight")]
            if any(type(value) is not int for value in dimensions):
                self.send_error(HTTPStatus.BAD_REQUEST)
                return
            width, height, viewport_width, viewport_height = dimensions
            if not (350 <= width <= 2000 and 250 <= height <= 1600
                    and 350 <= viewport_width <= 10000 and 250 <= viewport_height <= 10000):
                self.send_error(HTTPStatus.BAD_REQUEST)
                return
            size = dimensions

        if not control_windows_browser(browser_pid, action, size):
            self.send_error(HTTPStatus.CONFLICT, "Desktop window not available")
            return
        self.send_response(HTTPStatus.NO_CONTENT)
        self.end_headers()


def wait_for_windows_browser(server, launcher, profile):
    from shop.windows_desktop import browser_windows, desktop_close_event, profile_browser_pid, request_window_close

    startup_deadline = time.monotonic() + 30
    last_visible = None
    closing = False
    with desktop_close_event() as close_requested:
        while True:
            owner = profile_browser_pid(profile)
            if owner is None and launcher.poll() is None:
                owner = launcher.pid
            windows = browser_windows(owner) if owner else []
            server.browser_pid = owner
            now = time.monotonic()
            if windows and (server.desktop_loaded.is_set() or closing):
                last_visible = now
            if last_visible is None and now >= startup_deadline:
                raise RuntimeError("The browser window did not load FM Solutions. Close that window and retry.")
            if last_visible is not None and not windows and now - last_visible >= 1.5:
                return
            if closing and windows:
                for window in windows:
                    request_window_close(window)
                closing = False
            closing = close_requested(200) or closing


def main(parser_class=argparse.ArgumentParser):
    parser = parser_class(description="Open FM Solutions and its PostgreSQL books.")
    parser.add_argument(
        "--no-launch", action="store_true", help="Serve a browser preview without opening a window."
    )
    parser.add_argument(
        "--port", type=int, default=DEFAULT_PORT, help=f"Loopback port (default {DEFAULT_PORT})."
    )
    parser.add_argument("--profile", type=Path, help="Override the desktop browser profile directory.")
    frozen = getattr(sys, "frozen", False)
    if not frozen:
        parser.add_argument("--license-config", type=Path, help="Use the supplied license portal for this source run.")
        parser.add_argument("--allow-local-license-portal", action="store_true", help="Allow HTTP loopback for portal testing.")
    commands = parser.add_subparsers(dest="command")
    commands.add_parser("init-db", help="Initialize or upgrade the configured database")
    importer = commands.add_parser("import-fm-solutions", help="Import an FM-001 backup into empty books")
    importer.add_argument("backup", type=Path)
    importer.add_argument("--check", action="store_true", help="Validate and roll back the import")
    commands.add_parser("set-owner-password", help="Set the local shop owner's password")
    args = parser.parse_args()
    license_config = Path(__file__).resolve().with_name("fm-license.json") if frozen else args.license_config
    if license_config and args.command:
        parser.error("Use FM Solutions Setup to maintain an installed database.")
    try:
        import psycopg

        from shop.db import business, check_schema, config_dir, connect, initialize
        from shop.importer import import_file, set_owner
    except ImportError as error:
        env_python = Path(__file__).resolve().parent / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        if sys.prefix == sys.base_prefix and env_python.is_file():
            os.execv(env_python, [str(env_python), *sys.argv])
        parser.exit(1, f"Install requirements.txt in the project environment first. {error}\n")
    allow_loopback = not frozen and args.allow_local_license_portal
    if not frozen and not args.command and license_config is None:
        workstation_config = config_dir() / "fm-license.json"
        if workstation_config.exists():
            license_config = workstation_config
            # Installing this file opts the source launcher into local portal testing.
            allow_loopback = True

    license_client = None
    try:
        with connect() as conn:
            if args.command == "init-db":
                initialize(conn)
                print("Database schema ready.")
                return
            check_schema(conn, allow_rollback=not frozen)
            if args.command == "import-fm-solutions":
                result = import_file(conn, args.backup, args.check)
                print("Validated." if args.check else "Imported.", json.dumps(result))
                return
            if args.command == "set-owner-password":
                password = getpass.getpass("New owner password: ")
                if password != getpass.getpass("Confirm password: "):
                    raise ValueError("Passwords differ.")
                print("Owner login:", set_owner(conn, password))
                return
            shop = business(conn)
            owner_ready = conn.execute(
                "SELECT 1 FROM staff WHERE id=%s AND password_hash IS NOT NULL", (shop["owner_id"],)
            ).fetchone()
            if license_config:
                from uuid import UUID

                from shop.licensing import LicenseClient, read_license_config

                identity = conn.execute(
                    "SELECT current_setting('fm_solutions.installation', true) AS id"
                ).fetchone()["id"]
                if not identity:
                    raise ValueError("The shop database needs an FM Solutions installation ID.")
                identity = str(UUID(identity))
                def invalidate_sessions():
                    with connect() as session_conn:
                        session_conn.execute("DELETE FROM sessions")

                license_settings = read_license_config(license_config, allow_insecure_loopback=allow_loopback)
                portal_url = license_settings.get("portal_url")
                license_client = LicenseClient(
                    portal_url=portal_url,
                    public_key=license_settings["public_key"],
                    installation_id=identity,
                    state_path=config_dir() / "licenses" / f"{identity}.bin",
                    on_lock=invalidate_sessions,
                    allow_insecure_loopback=allow_loopback,
                    allow_portal_selection=portal_url is None,
                )
    except (ValueError, KeyError, TypeError, OSError, psycopg.Error) as error:
        parser.exit(1, f"Could not open FM Solutions books. {error}\n")

    browser = None if args.no_launch else installed_browser()
    if not browser and not args.no_launch:
        parser.exit(1, "Edge or Chrome could not be found. Run with --no-launch for a browser preview.\n")

    try:
        server = PrototypeServer(args.port, bool(browser), license_client)
    except OSError as error:
        parser.exit(1, f"Could not start FM Solutions on port {args.port}. {error}\n")

    with ExitStack() as cleanup, server:
        if license_client:
            cleanup.callback(license_client.stop)
            license_client.start(wait_for_check=True)
        url = server.origin + "/"
        print(f"FM Solutions is available at {url}", flush=True)
        server.owner_setup = secrets.token_urlsafe(32) if browser and not owner_ready else None
        if not browser:
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                pass
            return

        default_profile = config_dir() / "Browsers" / identity if frozen else desktop_profile()
        profile = (args.profile or default_profile).resolve()
        try:
            profile.mkdir(parents=True, exist_ok=True)
            disable_print_headers(profile)
            if sys.platform == "win32" and getattr(sys, "frozen", False):
                import ctypes

                ctypes.windll.kernel32.SetDllDirectoryW(None)
        except OSError as error:
            parser.exit(1, f"Could not prepare the FM Solutions browser profile. {error}\n")

        service = threading.Thread(target=server.serve_forever, daemon=True)
        service.start()
        launcher = None
        try:
            launcher = subprocess.Popen(
                [
                    browser,
                    "--app=" + url + ("#owner-setup=" + server.owner_setup if server.owner_setup else ""),
                    f"--user-data-dir={profile}",
                    "--no-first-run",
                    "--no-default-browser-check",
                    "--disable-background-mode",
                    f"--window-size={INITIAL_LOGIN_WINDOW_SIZE[0]},{INITIAL_LOGIN_WINDOW_SIZE[1]}",
                ]
            )
            if sys.platform == "win32":
                wait_for_windows_browser(server, launcher, profile)
            else:
                launcher.wait()
        except (OSError, RuntimeError) as error:
            parser.exit(1, f"Could not open the FM Solutions desktop window. {error}\n")
        except KeyboardInterrupt:
            if launcher and launcher.poll() is None:
                launcher.terminate()
        finally:
            server.shutdown()
            service.join()

    if server.workspace_opened:
        from shop.backups import backup_on_close

        backup_on_close()


if __name__ == "__main__":
    main()
