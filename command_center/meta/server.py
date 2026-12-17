"""The meta analysis' PostgreSQL server, the app's own: installed the first time the user updates the meta
data, started when the app needs it, stopped when the app quits.

install() downloads PostgreSQL's binaries for the platform (zonky's minimal builds of the official
sources, from Maven Central: BINARIES, their SHA-256 checked), unpacks them in user_data/meta/pg/pgsql/
and makes a cluster in user_data/meta/pg/data/: one user, "meta", whose password (random) is kept in
user_data/meta/pg/password; the database "meta". start() runs it on a free port of 127.0.0.1 only;
another instance of the app finds it running (postmaster.pid) and uses it, without stopping it.

pg_ctl's output goes to a file, never to a pipe: on Windows the server inherits the handles, and a
pipe would never close."""
from __future__ import annotations

import hashlib
import io
import platform
import secrets
import shutil
import socket
import subprocess
import sys
import tarfile
import threading
import time
import zipfile
from collections.abc import Callable
from pathlib import Path

from command_center import config
from command_center.meta import sources

VERSION = "18.7.0"
MAVEN = "https://repo1.maven.org/maven2/io/zonky/test/postgres/embedded-postgres-binaries-{0}/{1}/" \
        "embedded-postgres-binaries-{0}-{1}.jar"
# (sys.platform, machine) -> (zonky's platform, the jar's SHA-256, the archive in it)
BINARIES = {
    ("win32", "amd64"): ("windows-amd64", "789d0261833f6c1fc9ea9e0a882ba5ef5d49366144516a44ed6fd7461d08c3f8",
                         "postgres-windows-x86_64.txz"),
    ("darwin", "arm64"): ("darwin-arm64v8", "42b3812af4fd991ba3b06378590069b082a5912c77ee35b54b25800fcfc52af1",
                          "postgres-darwin-arm_64.txz"),
}
USER = DATABASE = "meta"
NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0         # CREATE_NO_WINDOW: no console flashing


class ServerError(RuntimeError):
    pass


def _platform() -> tuple[str, str, str]:
    key = (sys.platform, platform.machine().lower())
    if key not in BINARIES:
        raise ServerError(f"No PostgreSQL build for this computer ({key[0]}, {key[1]}).")
    return BINARIES[key]


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Server:
    def __init__(self, folder: Path | None = None):
        self.folder = Path(folder) if folder else config.USER_DATA_DIR / "meta" / "pg"
        self.home = self.folder / "pgsql"
        self.data = self.folder / "data"
        self.port: int | None = None
        self.started = False                    # by this app (which then stops it)
        self._lock = threading.Lock()           # the windows' thread and an update's may both start it

    # ---------------- installing ----------------
    @property
    def installed(self) -> bool:
        return (self.data / "PG_VERSION").exists() and (self.folder / "password").exists()

    def _exe(self, name: str) -> str:
        return str(self.home / "bin" / (name + (".exe" if sys.platform == "win32" else "")))

    def install(self, progress: Callable[[str], None] = lambda _m: None) -> None:
        """Download PostgreSQL and make the cluster and its database; nothing when installed."""
        if self.installed:
            return
        zonky, digest, archive = _platform()
        if not (self.home / "bin").exists():
            progress(f"Downloading PostgreSQL {VERSION}…")
            jar = sources.get(MAVEN.format(zonky, VERSION))
            if jar is None or hashlib.sha256(jar).hexdigest() != digest:
                raise ServerError("The PostgreSQL download isn't the one expected (its checksum differs).")
            progress("Unpacking PostgreSQL…")
            unpacked = self.folder / "pgsql.part"
            shutil.rmtree(unpacked, ignore_errors=True)
            with zipfile.ZipFile(io.BytesIO(jar)) as z:
                packed = z.read(archive)
            with tarfile.open(fileobj=io.BytesIO(packed), mode="r:xz") as t:
                t.extractall(unpacked, filter="data")
            shutil.rmtree(self.home, ignore_errors=True)
            unpacked.rename(self.home)
        progress("Creating the meta database…")
        shutil.rmtree(self.data, ignore_errors=True)
        password = self.folder / "password"
        password.write_text(secrets.token_urlsafe(24), encoding="ascii")
        self._run(self._exe("initdb"), "-D", str(self.data), "-U", USER, "--pwfile", str(password),
                  "-A", "scram-sha-256", "-E", "UTF8", "--locale=C")
        self.start()
        with self.connect("postgres") as c:
            c.autocommit = True
            c.execute(f"CREATE DATABASE {DATABASE}")

    def _run(self, *args: str) -> None:
        log = self.folder / "pg_ctl.log"
        with open(log, "ab") as out:
            done = subprocess.run(args, stdin=subprocess.DEVNULL, stdout=out, stderr=out, creationflags=NO_WINDOW)
        if done.returncode:
            tail = log.read_text(encoding="utf-8", errors="replace").strip().splitlines()[-3:]
            raise ServerError(f"PostgreSQL: {Path(args[0]).stem} failed: " + " / ".join(tail))

    # ---------------- running ----------------
    def _running_port(self) -> int | None:
        """The port of a server running on the cluster (postmaster.pid's 4th line), if it answers."""
        try:
            lines = (self.data / "postmaster.pid").read_text(encoding="ascii", errors="replace").splitlines()
            port = int(lines[3])
        except (OSError, ValueError, IndexError):
            return None
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=1):
                return port
        except OSError:
            return None

    def start(self) -> int:
        """Run the server (or find it running): its port."""
        with self._lock:
            if self.port:
                return self.port
            if not self.installed:
                raise ServerError("The meta database isn't created yet: Update creates it.")
            port = self._running_port()
            if port is None:
                port = _free_port()
                self._run(self._exe("pg_ctl"), "-D", str(self.data), "-l", str(self.folder / "server.log"),
                          "-o", f"-p {port} -c listen_addresses=127.0.0.1", "-w", "-t", "60", "start")
                self.started = True
            self.port = port
            return port

    def stop(self) -> None:
        """Stop the server if this app started it."""
        if self.started:
            try:
                self._run(self._exe("pg_ctl"), "-D", str(self.data), "-m", "fast", "-w", "stop")
            except (ServerError, OSError):
                pass
        self.port, self.started = None, False

    def connect(self, database: str = DATABASE):
        import psycopg
        port = self.start()
        password = (self.folder / "password").read_text(encoding="ascii").strip()
        for attempt in range(3):
            try:
                return psycopg.connect(host="127.0.0.1", port=port, user=USER, password=password, dbname=database,
                                       connect_timeout=10)
            except psycopg.OperationalError:
                if attempt == 2:
                    raise
                time.sleep(0.5)
