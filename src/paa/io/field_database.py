"""Start the repository's local PostgreSQL service when a field build needs it."""
from __future__ import annotations

import shutil
import socket
import subprocess
import sys
from pathlib import Path
from time import monotonic, sleep

DEFAULT_URL = "postgresql://postgres:postgres@127.0.0.1:55432/astro"


def _port_is_open() -> bool:
    try:
        with socket.create_connection(("127.0.0.1", 55432), timeout=1):
            return True
    except OSError:
        return False


def _probe(*command: str) -> bool:
    try:
        return subprocess.run(command, capture_output=True, timeout=5).returncode == 0
    except subprocess.TimeoutExpired:
        return False


def _wait_until(check, message: str, timeout: int) -> bool:
    deadline = monotonic() + timeout
    while not check():
        if monotonic() >= deadline:
            return False
        print(message, flush=True)
        sleep(5)
    return True


def field_database_url(configured: str | None, compose: Path) -> str:
    if configured not in (None, DEFAULT_URL, DEFAULT_URL.replace("127.0.0.1", "localhost")):
        return configured
    pg_isready = shutil.which("pg_isready")
    if _port_is_open() and (
        not pg_isready or _probe(pg_isready, "-h", "127.0.0.1", "-p", "55432", "-d", "astro", "-t", "2")
    ):
        print("[field guide] Use local PostgreSQL on port 55432.", flush=True)
        return DEFAULT_URL

    docker = shutil.which("docker")
    if not docker:
        raise RuntimeError("Local PostgreSQL is unavailable. Install Docker or supply --database-url.")

    def engine_ready():
        return _probe(docker, "info", "--format", "{{.ServerVersion}}")

    if not engine_ready():
        desktop = (Path("/Applications/Docker.app").is_dir()
                   or (Path.home() / "Applications/Docker.app").is_dir())
        if sys.platform != "darwin" or not desktop:
            raise RuntimeError("Local PostgreSQL is unavailable and the Docker engine is stopped.")
        print("[field guide] Start Docker Desktop.", flush=True)
        subprocess.run(["open", "-a", "Docker"], check=True, timeout=15)
        if not _wait_until(engine_ready, "[field guide] Waiting for Docker Desktop.", 90):
            raise RuntimeError("Docker Desktop did not become ready. Check Docker Desktop and retry.")

    has_container = _probe(docker, "container", "inspect", "paa-postgres")
    if has_container:
        print("[field guide] Start the existing paa-postgres container.", flush=True)
        command = [docker, "start", "paa-postgres"]
    else:
        if not compose.is_file():
            raise RuntimeError("The PostgreSQL Compose file is missing. Run from the checkout or supply --database-url.")
        print("[field guide] Create the local PostgreSQL service.", flush=True)
        command = [docker, "compose", "--project-name", "personal-astro-almanac",
                   "-f", str(compose), "up", "-d", "postgres"]
    subprocess.run(command, check=True, timeout=300)

    def postgres_ready():
        return _port_is_open() and _probe(
            docker, "exec", "paa-postgres", "pg_isready", "-h", "127.0.0.1", "-U", "postgres", "-d", "astro"
        )

    if not _wait_until(postgres_ready, "[field guide] Waiting for local PostgreSQL.", 60):
        raise RuntimeError("PostgreSQL did not become ready on port 55432. Check docker logs paa-postgres.")
    print("[field guide] Local PostgreSQL is ready.", flush=True)
    return DEFAULT_URL
