"""Provision the Windows desktop, local books and optional Main Server."""

import argparse
import ctypes
import json
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import time
import uuid
from ctypes import wintypes
from datetime import datetime, timezone
from pathlib import Path
from tempfile import NamedTemporaryFile

import psycopg
from psycopg import sql
from psycopg.conninfo import make_conninfo

from . import LAN_PORT
from .db import WORKSPACE_ID, check_schema, initialize, migrations, open_database
from .installer_data import dump, file_digest, postgres_console, restore, validate_new_client, validate_seed
from .windows_desktop import close_desktop

SERVICE = "FMSolutionsPostgreSQL18"
LAN_SERVICE = "FMSolutionsLAN"
ROLES = ("standalone", "server", "client")
DATABASE = "fm_solutions"
APP_ROLE = "fm_solutions_shop"
ADMIN_ROLE = "fm_solutions_setup"
ROOT_DACL = "D:P(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)(A;;FRFX;;;AU)"


def installation_dir():
    path = ctypes.create_unicode_buffer(260)
    if ctypes.windll.shell32.SHGetFolderPathW(None, 0x23, None, 0, path):
        raise OSError("Windows ProgramData could not be located.")
    return Path(path.value) / "FM Solutions"


def describe_security(descriptor):
    description = ctypes.c_wchar_p()
    if not ctypes.windll.advapi32.ConvertSecurityDescriptorToStringSecurityDescriptorW(
            descriptor, 1, 5, ctypes.byref(description), None):
        raise ctypes.WinError()
    try:
        return description.value
    finally:
        ctypes.windll.kernel32.LocalFree(description)


def secure_root(path):
    class SecurityAttributes(ctypes.Structure):
        _fields_ = [("length", wintypes.DWORD), ("descriptor", ctypes.c_void_p), ("inherit", wintypes.BOOL)]

    api = ctypes.windll.advapi32
    kernel = ctypes.windll.kernel32
    descriptor = ctypes.c_void_p()
    if not api.ConvertStringSecurityDescriptorToSecurityDescriptorW(
            "O:BAG:BA" + ROOT_DACL, 1, ctypes.byref(descriptor), None):
        raise ctypes.WinError()
    try:
        expected_dacl = describe_security(descriptor).partition("D:")[2]
        attrs = SecurityAttributes(ctypes.sizeof(SecurityAttributes), descriptor, False)
        if not kernel.CreateDirectoryW(str(path), ctypes.byref(attrs)) and kernel.GetLastError() != 183:
            raise ctypes.WinError()
    finally:
        kernel.LocalFree(descriptor)

    if path.stat(follow_symlinks=False).st_file_attributes & 0x400:
        raise ValueError("The FM Solutions data directory is a Windows reparse point.")
    size = wintypes.DWORD()
    api.GetFileSecurityW(str(path), 5, None, 0, ctypes.byref(size))
    if not size.value:
        raise ctypes.WinError()
    current = ctypes.create_string_buffer(size.value)
    if not api.GetFileSecurityW(str(path), 5, current, size, ctypes.byref(size)):
        raise ctypes.WinError()
    owner, _, dacl = describe_security(current).partition("D:")
    if (owner not in ("O:BA", "O:SY") or not dacl.startswith("P")
            or set(re.findall(r"\([^()]+\)", dacl)) != set(re.findall(r"\([^()]+\)", expected_dacl))):
        raise ValueError("The FM Solutions data directory permissions could not be verified.")


def interactive_user_sid():
    kernel = ctypes.windll.kernel32
    wts = ctypes.windll.wtsapi32
    api = ctypes.windll.advapi32
    session = wintypes.DWORD()
    if not kernel.ProcessIdToSessionId(os.getpid(), ctypes.byref(session)):
        raise ctypes.WinError()

    def session_text(field):
        out = ctypes.c_wchar_p()
        size = wintypes.DWORD()
        if not wts.WTSQuerySessionInformationW(None, session, field, ctypes.byref(out), ctypes.byref(size)):
            raise ctypes.WinError()
        try:
            return out.value or ""
        finally:
            wts.WTSFreeMemory(out)

    user = session_text(5)
    if not user:
        raise ValueError("Start Setup from the shop user's Windows desktop.")
    domain = session_text(7)
    account = domain + "\\" + user if domain else user
    sid_size, domain_size, use = wintypes.DWORD(), wintypes.DWORD(), wintypes.DWORD()
    api.LookupAccountNameW(None, account, None, ctypes.byref(sid_size), None, ctypes.byref(domain_size), ctypes.byref(use))
    if not sid_size.value:
        raise ctypes.WinError()
    sid = ctypes.create_string_buffer(sid_size.value)
    domain_buffer = ctypes.create_unicode_buffer(domain_size.value)
    if not api.LookupAccountNameW(None, account, sid, ctypes.byref(sid_size), domain_buffer,
                                  ctypes.byref(domain_size), ctypes.byref(use)):
        raise ctypes.WinError()
    result = ctypes.c_wchar_p()
    if not api.ConvertSidToStringSidW(sid, ctypes.byref(result)):
        raise ctypes.WinError()
    try:
        return result.value
    finally:
        kernel.LocalFree(result)


def write_file(path, content):
    with NamedTemporaryFile(dir=path.parent, delete=False, mode="w", encoding="utf-8") as out:
        temporary = Path(out.name)
        try:
            out.write(content)
            out.flush()
            os.fsync(out.fileno())
        except BaseException:
            out.close()
            temporary.unlink(missing_ok=True)
            raise
    try:
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def system_exe(name):
    path = ctypes.create_unicode_buffer(260)
    if not ctypes.windll.kernel32.GetSystemDirectoryW(path, len(path)):
        raise ctypes.WinError()
    return Path(path.value) / name


def command(program, *parts, allowed=(0,), **options):
    result = subprocess.run([str(program), *map(str, parts)], check=False, timeout=150, **options)
    if result.stdout:
        sys.stdout.buffer.write(result.stdout)
        sys.stdout.flush()
    if result.returncode not in allowed:
        code = result.returncode & 0xFFFFFFFF
        detail = f"{result.returncode} (0x{code:08X})" if code >= 0x80000000 else str(result.returncode)
        raise RuntimeError(f"{Path(program).name} returned error {detail}.")


def inbound_rule(name, program, protocol, port, enable):
    netsh = system_exe("netsh.exe")
    rule = (f"name=FM Solutions {name}", f"program={program}")
    command(netsh, "advfirewall", "firewall", "delete", "rule", *rule, allowed=(0, 1))
    if enable:
        command(netsh, "advfirewall", "firewall", "add", "rule", *rule,
                "dir=in", "action=allow", f"protocol={protocol}", f"localport={port}",
                "profile=private", "remoteip=localsubnet", "enable=yes")


def service_status(name=SERVICE):
    api = ctypes.WinDLL("advapi32", use_last_error=True)
    api.OpenSCManagerW.restype = wintypes.HANDLE
    api.OpenServiceW.restype = wintypes.HANDLE
    api.OpenServiceW.argtypes = (wintypes.HANDLE, wintypes.LPCWSTR, wintypes.DWORD)
    api.QueryServiceStatus.argtypes = (wintypes.HANDLE, ctypes.c_void_p)
    api.CloseServiceHandle.argtypes = (wintypes.HANDLE,)
    manager = api.OpenSCManagerW(None, None, 1)
    if not manager:
        raise ctypes.WinError(ctypes.get_last_error())
    service = api.OpenServiceW(manager, name, 4)
    try:
        if not service:
            raise ctypes.WinError(ctypes.get_last_error())
        status = (wintypes.DWORD * 7)()
        if not api.QueryServiceStatus(service, ctypes.byref(status)):
            raise ctypes.WinError(ctypes.get_last_error())
        return status[1]
    finally:
        if service:
            api.CloseServiceHandle(service)
        api.CloseServiceHandle(manager)


class Installation:
    def __init__(self, app_path):
        self.app_path = app_path
        self.root = installation_dir()
        secure_root(self.root)
        self.bin = app_path / "postgres" / "bin"
        self.data = self.root / "PostgreSQL"
        self.state_file = self.root / "installation.json"
        self.state = json.loads(self.state_file.read_text(encoding="utf-8")) if self.state_file.is_file() else None
        self.sc = system_exe("sc.exe")
        self.icacls = system_exe("icacls.exe")
        self.image = subprocess.list2cmdline(
            [str(self.bin / "pg_ctl.exe"), "runservice", "-N", SERVICE, "-D", str(self.data), "-w"]
        )
        self.service_host = self.bin / "FM Solutions PostgreSQL Service.exe"
        self.service_host_image = subprocess.list2cmdline([str(self.service_host)])
        self.lan_host = app_path / "lan" / "FM Solutions LAN Service.exe"
        self.lan_image = subprocess.list2cmdline([str(self.lan_host)])
        self.lan_dir = self.root / "lan"
        self.role_file = self.root / "role.txt"

    def save_state(self):
        write_file(self.state_file, json.dumps(self.state))

    def registered_service_image(self, name=SERVICE):
        import winreg

        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, rf"SYSTEM\CurrentControlSet\Services\{name}") as key:
                image = winreg.QueryValueEx(key, "ImagePath")[0]
                account = winreg.QueryValueEx(key, "ObjectName")[0]
        except FileNotFoundError:
            return None
        expected = (self.lan_image,) if name == LAN_SERVICE else (self.image, self.service_host_image)
        if (not self.state or image.casefold() not in {value.casefold() for value in expected}
                or account.casefold() != "nt authority\\localservice"):
            raise ValueError("Windows has a conflicting FM Solutions service. Check the existing installation.")
        return image

    def stop(self, name=SERVICE):
        if self.registered_service_image(name):
            command(self.sc, "stop", name, allowed=(0, 1062))
            for _ in range(90):
                if service_status(name) == 1:
                    return
                time.sleep(1)
            raise TimeoutError(f"The {name} service did not stop.")

    def prepare(self):
        close_desktop(self.app_path / "app" / "FM Solutions.exe")
        if not self.state:
            return
        self.stop(LAN_SERVICE)
        self.stop()
        app = self.app_path / "app"
        if self.state["ready"] and app.is_dir():
            recovery = self.root / "recovery"
            recovery.mkdir(exist_ok=True)
            timestamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-%f")
            previous = recovery / timestamp
            shutil.copytree(app, previous)
            self.state["previous_app"] = str(previous)
            self.save_state()

    def connection(self, user, dbname):
        return make_conninfo(host="127.0.0.1", port=self.state["port"], dbname=dbname, user=user,
                             password=self.state["admin_password" if user == ADMIN_ROLE else "password"],
                             sslmode="disable", connect_timeout=5)

    def init_cluster(self):
        if (self.data / "PG_VERSION").is_file():
            if (self.data / "PG_VERSION").read_text().strip() != "18":
                raise ValueError("The existing database needs a PostgreSQL major-version migration.")
            return
        if self.state["ready"] or self.state.get("client_id") or self.data.exists():
            raise ValueError("The existing database files could not be identified.")
        staging = self.root / "postgres-initializing"
        if staging.exists():
            if staging.stat(follow_symlinks=False).st_file_attributes & 0x400:
                raise ValueError("The staging directory is a Windows reparse point.")
            shutil.rmtree(staging)
        staging.mkdir()
        # initdb uses a restricted token that cannot use the Administrators ACE.
        identity = subprocess.check_output([str(system_exe("whoami.exe")), "/user", "/fo", "csv", "/nh"], timeout=15)
        sid = re.search(rb"S-1-(?:\d+-)+\d+", identity)
        if not sid:
            raise ValueError("Windows could not identify the account running database setup.")
        operator = "*" + sid.group().decode("ascii")
        password = self.root / "init-password"
        write_file(password, self.state["admin_password"] + "\n")
        try:
            command(self.icacls, staging, "/grant:r", f"{operator}:(OI)(CI)M", "/Q")
            command(self.icacls, password, "/grant:r", f"{operator}:R", "/Q")
            # Use a fixed Windows locale and command shell for bootstrap. The
            # database itself uses PostgreSQL's Unicode-aware C.UTF-8 locale.
            env = os.environ.copy()
            env["COMSPEC"] = str(system_exe("cmd.exe"))
            # initdb re-executes under a restricted token. Give that child a
            # console too when Setup runs the maintenance tool without one.
            command(self.bin / "initdb.exe", "-D", staging, "--encoding=UTF8", "--locale=C",
                    "--locale-provider=builtin", "--builtin-locale=C.UTF-8", "--auth=scram-sha-256",
                    "-U", ADMIN_ROLE, "--pwfile", password, cwd=self.bin, env=env,
                    **postgres_console())
        finally:
            password.unlink(missing_ok=True)
        command(self.icacls, staging, "/setowner", "*S-1-5-32-544", "/T", "/Q")
        command(self.icacls, staging, "/reset", "/T", "/Q")
        with (staging / "postgresql.conf").open("a", encoding="ascii") as config:
            config.write(f"\nlisten_addresses = '127.0.0.1'\nport = {self.state['port']}\n"
                         f"fm_solutions.installation = '{self.state['id']}'\n")
        staging.rename(self.data)

    def start(self):
        registered = self.registered_service_image()
        image = self.service_host_image if self.service_host.is_file() else self.image
        if not registered:
            command(self.sc, "create", SERVICE, "binPath=", image, "start=", "auto",
                    "obj=", r"NT AUTHORITY\LocalService", "DisplayName=", "FM Solutions PostgreSQL 18")
        elif image == self.service_host_image and registered.casefold() != image.casefold():
            self.stop()
            command(self.sc, "config", SERVICE, "binPath=", image)
        command(self.sc, "sidtype", SERVICE, "unrestricted")
        command(self.icacls, self.data, "/grant:r", f"NT SERVICE\\{SERVICE}:(OI)(CI)M")
        command(self.sc, "start", SERVICE, allowed=(0, 1056))
        dsn = self.connection(ADMIN_ROLE, "postgres")
        for _ in range(50):
            try:
                conn = open_database(dsn)
            except psycopg.OperationalError:
                if service_status() == 1:
                    break
                time.sleep(1)
                continue
            with conn:
                settings = conn.execute("""
                    SELECT current_setting('fm_solutions.installation', true) AS identity,
                           current_setting('data_directory') AS location
                """).fetchone()
                if settings["identity"] != self.state["id"] or Path(settings["location"]).resolve() != self.data.resolve():
                    raise ValueError("The running PostgreSQL instance does not match this installation.")
            return dsn
        log = self.data / "fm-service.log"
        if log.is_file():
            raise TimeoutError(f"The local PostgreSQL service could not start. See {log}.")
        raise TimeoutError("The local PostgreSQL service is unavailable. Check the Setup log.")

    def client_database(self):
        if "client_id" not in self.state:
            return APP_ROLE, DATABASE
        suffix = uuid.UUID(self.state["client_id"]).hex
        return f"fm_shop_{suffix}", f"fm_client_{suffix}"

    def begin_fresh_client(self):
        role, database = self.client_database()
        recovery = self.root / "recovery" / f"client-{uuid.uuid4().hex}"
        recovery.mkdir(parents=True)
        dump(self.bin, self.connection(role, database), recovery / "previous-business.dump")
        # Keep the cluster identity for service verification. Each new business
        # has its own database, credentials and license binding.
        self.state.update(client_id=str(uuid.uuid4()), password=secrets.token_urlsafe(36),
                          previous_sid=self.state["shop_sid"], shop_sid=interactive_user_sid(), ready=False)
        self.save_state()

    def create_database(self, admin_dsn):
        role, database = self.client_database()
        with open_database(admin_dsn) as conn:
            conn.autocommit = True
            if not conn.execute("SELECT 1 FROM pg_roles WHERE rolname=%s", (role,)).fetchone():
                verifier = conn.pgconn.encrypt_password(self.state["password"].encode(), role.encode(), b"scram-sha-256")
                conn.execute(sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(
                    sql.Identifier(role), sql.Literal(verifier.decode())))
            owner = conn.execute("SELECT pg_get_userbyid(datdba) AS owner FROM pg_database WHERE datname=%s",
                                 (database,)).fetchone()
            if owner is None:
                conn.execute(sql.SQL("CREATE DATABASE {} OWNER {} TEMPLATE template0").format(
                    sql.Identifier(database), sql.Identifier(role)))
            elif owner["owner"] != role:
                raise ValueError("The existing database has an unexpected owner.")
            if "client_id" in self.state:
                conn.execute(sql.SQL("ALTER DATABASE {} SET fm_solutions.installation = {}").format(
                    sql.Identifier(database), sql.Literal(self.state["client_id"])))

    def seed(self, dsn, directory):
        seed = directory / "shop-starting-data.dump"
        manifest = json.loads((seed.parent / "seed-manifest.json").read_text(encoding="utf-8"))
        if file_digest(seed) != manifest["sha256"]:
            raise ValueError("The packaged snapshot checksum does not match.")
        with open_database(dsn) as conn:
            tables = conn.execute("SELECT tablename FROM pg_tables WHERE schemaname='public'").fetchall()
        if not tables:
            restore(self.bin, dsn, seed)
        with open_database(dsn) as conn:
            validate_seed(conn, manifest["baseline"])
            validate_new_client(conn)

    def upgrade(self, dsn):
        with open_database(dsn) as conn:
            shops = conn.execute("SELECT id FROM business").fetchall()
            if shops != [{"id": WORKSPACE_ID}]:
                raise ValueError("The database does not contain the installed FM Solutions shop.")
            installed = [row["version"] for row in conn.execute("SELECT version FROM fm_solutions_migration ORDER BY version")]
            expected = [path.stem for path in migrations()]
            if installed != expected[:len(installed)]:
                raise ValueError("The database schema belongs to a newer or incompatible application.")
            if installed == expected:
                return
            previous = self.state.get("previous_app")
            if not previous or not Path(previous).is_dir():
                raise ValueError("The previous app version is needed for upgrade recovery. Repair it first.")
            dump(self.bin, dsn, Path(previous) / "pre-upgrade.dump")
            initialize(conn)
            check_schema(conn)

    def provision(self, seed, *, fresh_client=False):
        if not self.state:
            if self.data.exists() or self.registered_service_image() or (self.root / "connection").exists():
                raise ValueError("Existing database files require recovery before initialization.")
            self.state = {"id": str(uuid.uuid4()), "port": free_port(), "password": secrets.token_urlsafe(36),
                          "admin_password": secrets.token_urlsafe(36), "shop_sid": interactive_user_sid(), "ready": False}
            self.save_state()
        self.init_cluster()
        admin = self.start()
        if fresh_client and self.state["ready"]:
            self.begin_fresh_client()
        dsn = self.connection(*self.client_database())
        if self.state["ready"]:
            self.upgrade(dsn)
        else:
            self.create_database(admin)
            self.seed(dsn, seed)
        config = self.root / "connection"
        config.mkdir(exist_ok=True)
        previous_sid = self.state.get("previous_sid")
        if previous_sid and previous_sid != self.state["shop_sid"]:
            command(self.icacls, config, "/remove:g", f"*{previous_sid}", "/Q")
        write_file(config / "database.dsn", dsn + "\n")
        command(self.icacls, config, "/grant:r", f"*{self.state['shop_sid']}:(OI)(CI)RX")
        if not self.state["ready"]:
            self.state["ready"] = True
            self.state.pop("previous_sid", None)
            self.save_state()

    def configure_firewall(self, enable):
        worker = self.lan_host.with_name("FM Solutions LAN.exe")
        for protocol in ("TCP", "UDP"):
            inbound_rule(f"LAN {protocol}", worker, protocol, LAN_PORT, enable)

    def configure_mdns(self, role=None):
        # A Client Computer has no service. Reconcile both application rules
        # independently of the service registry, including on role changes.
        for owner, program in (
            ("server", self.lan_host.with_name("FM Solutions LAN.exe")),
            ("client", self.app_path / "app" / "FM Solutions.exe"),
        ):
            try:
                inbound_rule(f"mDNS {owner}", program, "UDP", 5353, role == owner)
            except (OSError, RuntimeError, subprocess.SubprocessError) as error:
                # Existing UDP discovery and direct IP connections still work.
                print(f"FM Solutions warning: Could not update the {owner} mDNS firewall rule. {error}",
                      file=sys.stderr)

    def remove_lan_service(self):
        if self.registered_service_image(LAN_SERVICE):
            self.stop(LAN_SERVICE)
            self.configure_firewall(False)
            for folder in (self.root / "connection", self.lan_dir):
                if folder.exists():
                    command(self.icacls, folder, "/remove:g", f"NT SERVICE\\{LAN_SERVICE}", "/Q")
            command(self.sc, "delete", LAN_SERVICE)

    def remove_database_service(self):
        if self.registered_service_image():
            self.stop()
            command(self.sc, "delete", SERVICE)

    def prepare_lan_directory(self, server):
        # A new business can also be selected when switching to standalone.
        # Keep its pairing credentials and backups separate from the old ones.
        identity = self.state.get("client_id", self.state["id"])
        shared = (self.lan_dir / "local", self.lan_dir / "backups")
        for folder in (self.lan_dir, *shared):
            if folder.exists() and getattr(folder.stat(follow_symlinks=False), "st_file_attributes", 0) & 0x400:
                raise ValueError("The FM Solutions LAN folder is a Windows reparse point.")
        if self.lan_dir.exists() and self.state.get("lan_id") != identity:
            archive = self.root / "recovery" / f"lan-{uuid.uuid4().hex}"
            archive.parent.mkdir(exist_ok=True)
            # Remove inherited service and shop access before keeping the archive.
            for folder in (self.lan_dir, *shared):
                if folder.exists():
                    command(self.icacls, folder, "/reset", "/Q")
            self.lan_dir.rename(archive)
            self.state.pop("lan_id", None)
            self.save_state()
        if not server:
            return
        self.lan_dir.mkdir(exist_ok=True)
        for folder in shared:
            folder.mkdir(exist_ok=True)
            command(self.icacls, folder, "/grant:r", f"*{self.state['shop_sid']}:(OI)(CI)RX", "/Q")
        self.state["lan_id"] = identity
        self.save_state()

    def start_lan_service(self):
        if not self.registered_service_image(LAN_SERVICE):
            command(self.sc, "create", LAN_SERVICE, "binPath=", self.lan_image, "start=", "auto",
                    "obj=", r"NT AUTHORITY\LocalService", "depend=", SERVICE,
                    "DisplayName=", "FM Solutions Main Server")
        command(self.sc, "sidtype", LAN_SERVICE, "unrestricted")
        command(self.sc, "failure", LAN_SERVICE, "reset=", "86400",
                "actions=", "restart/5000/restart/30000/restart/60000")
        command(self.icacls, self.root / "connection", "/grant:r", f"NT SERVICE\\{LAN_SERVICE}:(OI)(CI)RX")
        command(self.icacls, self.lan_dir, "/grant:r", f"NT SERVICE\\{LAN_SERVICE}:(OI)(CI)M")
        self.configure_firewall(True)
        command(self.sc, "start", LAN_SERVICE, allowed=(0, 1056))
        for _ in range(55):
            status = service_status(LAN_SERVICE)
            if status == 4:  # SERVICE_RUNNING after the worker signals READY.
                return
            if status == 1:
                break
            time.sleep(1)
        raise TimeoutError("FM Solutions Main Server could not start. Check its network port and retry Setup.")

    def install(self, role, seed, fresh_client):
        if role is None:
            role = self.role_file.read_text(encoding="utf-8").strip() if self.role_file.exists() else "standalone"
        if role not in ROLES:
            raise ValueError("Invalid FM Solutions installation type.")
        if role != "client" and seed is None:
            raise ValueError("A database snapshot is required to install local books.")
        if role == "client" and fresh_client:
            raise ValueError("Set up a new business on the Main Server.")
        if role != "server":
            self.remove_lan_service()
        if role == "client":
            # Retain any existing local data for a later switch back to local books.
            self.remove_database_service()
        else:
            self.provision(seed, fresh_client=fresh_client)
            self.prepare_lan_directory(role == "server")
        if role != "standalone" or self.role_file.exists():
            self.configure_mdns(role)
        write_file(self.role_file, role + "\n")
        command(self.icacls, self.role_file, "/grant:r", "*S-1-5-11:R", "/Q")
        if role == "server":
            self.start_lan_service()

    def uninstall(self):
        close_desktop(self.app_path / "app" / "FM Solutions.exe")
        self.configure_mdns()
        self.remove_lan_service()
        self.remove_database_service()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("install", "prepare", "close-desktop", "uninstall"))
    parser.add_argument("--app", type=Path, required=True)
    parser.add_argument("--seed", type=Path)
    parser.add_argument("--role", choices=ROLES)
    parser.add_argument("--fresh-client", action="store_true")
    args = parser.parse_args()
    if getattr(sys, "frozen", False):
        ctypes.windll.kernel32.SetDllDirectoryW(None)
    for name in tuple(os.environ):
        if name.upper().startswith("PG"):
            os.environ.pop(name)
    try:
        if args.action == "close-desktop":
            close_desktop(args.app.resolve() / "app" / "FM Solutions.exe")
            return 0
        installation = Installation(args.app.resolve())
        if args.action == "install":
            installation.install(args.role, args.seed, args.fresh_client)
        elif args.action == "prepare":
            installation.prepare()
        else:
            installation.uninstall()
    except (OSError, ValueError, RuntimeError, psycopg.Error, subprocess.SubprocessError) as error:
        print(f"FM Solutions setup: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
