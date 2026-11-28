"""Installed annual build and loopback viewer."""

from __future__ import annotations

import fcntl
import json
import os
import shutil
import subprocess
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from importlib.util import find_spec
from pathlib import Path
from threading import Event, Thread
from typing import TextIO

from paa.paths import public_site_year_path
from paa.release import validate_release_tree

PRODUCT = "Nabhastala"


def data_directory(explicit: Path | None) -> Path:
    configured = os.environ.get("NABHASTALA_DATA_DIR")
    if explicit is not None or configured:
        return (explicit if explicit is not None else Path(configured)).expanduser().resolve()
    if sys.platform == "darwin":
        return Path.home() / "Library/Application Support" / PRODUCT
    return Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share")) / "nabhastala"


def _install_config(destination: Path) -> None:
    bundled = Path(sys.prefix) / "share/nabhastala/config"
    if not bundled.is_dir():
        bundled = Path(__file__).resolve().parents[2] / "config"
    filenames = ("almanac.yaml", "sites.yaml", "horizons_objects.yaml",
                 "meteor_showers.yaml", "target_catalog.yaml")
    destination.mkdir(parents=True, exist_ok=True)
    for name in filenames:
        target = destination / name
        if not target.exists():
            shutil.copyfile(bundled / name, target)


def _run(root: Path, log: TextIO, *command: str) -> None:
    with subprocess.Popen(
        [sys.executable, "-u", "-m", "paa.cli", *command],
        cwd=root, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
        errors="replace",
    ) as process:
        assert process.stdout is not None
        try:
            for line in process.stdout:
                print(line, end="", flush=True)
                log.write(line)
        except KeyboardInterrupt:
            process.terminate()
            raise
        if (status := process.wait()) != 0:
            message = f"{command[0]} failed (exit {status}). See {log.name}."
            print(message, file=sys.stderr, flush=True)
            log.write(message + "\n")
            raise SystemExit(status if status > 0 else 128 - status)


def build(args) -> int:
    from paa.config import load_sites

    root = data_directory(args.data_dir)
    stage = root / "output/review"
    logs = root / "output/logs"
    logs.mkdir(parents=True, exist_ok=True)
    log_path = logs / datetime.now(UTC).strftime(f"edition-{args.year}-%Y%m%dT%H%M%S%fZ.log")
    print(f"[edition] Workspace: {root}\n[edition] Log: {log_path}", flush=True)
    with (logs / "edition.lock").open("a") as lock, log_path.open("w", buffering=1) as log:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise SystemExit(f"An edition build is already using {root}.") from error
        try:
            if not shutil.which("weasyprint") and find_spec("weasyprint") is None:
                raise ValueError("Install WeasyPrint to build the field PDFs.")
            config = root / "config"
            _install_config(config)
            sites = load_sites(config / "sites.yaml")
            if not sites:
                raise ValueError("No sites configured.")
            year = str(args.year)
            retain = args.retain.expanduser().resolve() if args.retain is not None else stage
            if args.retain is not None and stage.exists() and retain != stage:
                raise ValueError("The review site already exists. Omit --retain to keep its editions.")
            archive = ("--retain", str(retain)) if args.retain is not None or stage.exists() else ()
            if archive:
                _run(root, log, "release-check", "--dest", str(retain))
            _run(root, log, "fetch", "--year", year, "--site", sites[0].id)
            _run(root, log, "annual-release", "--year", year, "--sites", "all",
                 *(("--force",) if args.force else ()))
            _run(root, log, "release", "--years", year, "--sites", "all",
                 "--dest", str(stage), *archive)
        except (OSError, ValueError) as error:
            log.write(f"Edition failed: {error}\n")
            raise SystemExit(f"Edition failed: {error}. See {log_path}.") from error
    print(f"[edition] Ready for review: {stage}", flush=True)
    return 0


class _ViewerHandler(SimpleHTTPRequestHandler):
    def list_directory(self, path):
        self.send_error(404, "Page unavailable")
        return None

    def log_request(self, code="-", size="-"):
        if str(code).startswith(("4", "5")):
            super().log_request(code, size)


@contextmanager
def serve(root: Path, path: str) -> Iterator[str]:
    handler = partial(_ViewerHandler, directory=str(root))
    with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}/{path}"
        finally:
            server.shutdown()
            thread.join()


def view(args) -> int:
    root = (args.root.expanduser().resolve() if args.root is not None
            else data_directory(args.data_dir) / "output/review")
    try:
        release = json.loads((root / "release.json").read_text(encoding="utf-8"))
        year = args.year if args.year is not None else max(release["years"])
        path = public_site_year_path(args.site, year)
    except (OSError, ValueError, KeyError) as error:
        raise SystemExit(f"No reviewed edition at {root}. Run nabhastala edition first.") from error
    if not (root / path).is_file():
        raise SystemExit(f"No reviewed {year} edition for {args.site} at {root}.")
    print(f"[view] Checking {root}", flush=True)
    if errors := validate_release_tree(root):
        raise SystemExit("Release validation failed:\n" + "\n".join(errors))
    try:
        with serve(root, path.as_posix()) as url:
            print(f"[view] Serving {url}", flush=True)
            if sys.platform == "darwin":
                from paa.mac_window import open_window

                print("[view] Close the Nabhastala window to stop serving.", flush=True)
                open_window(url)
            else:
                import webbrowser

                if not webbrowser.open(url, new=1):
                    print(f"[view] Open {url} in a browser", flush=True)
                print("[view] Press Ctrl+C to stop serving.", flush=True)
                Event().wait()
    except KeyboardInterrupt:
        pass
    print("[view] Server stopped", flush=True)
    return 0
