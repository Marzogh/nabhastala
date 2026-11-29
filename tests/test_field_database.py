from pathlib import Path
from subprocess import CompletedProcess

from paa.io import field_database as database


def test_external_database_needs_no_local_setup(monkeypatch):
    def unexpected_probe():
        raise AssertionError("Do not probe the local service for a configured external database")

    monkeypatch.setattr(database, "_port_is_open", unexpected_probe)
    assert database.field_database_url("dbname=custom", Path("missing")) == "dbname=custom"


def test_existing_container_is_started_and_reused(monkeypatch):
    commands = []
    replies = iter((False, True))
    monkeypatch.setattr(database, "_port_is_open", lambda: next(replies))
    monkeypatch.setattr(database.shutil, "which", lambda name: name)

    def docker_run(command, **kwargs):
        commands.append(tuple(command))
        return CompletedProcess(command, 0)

    monkeypatch.setattr(database.subprocess, "run", docker_run)
    assert database.field_database_url(None, Path("missing")) == database.DEFAULT_URL
    assert ("docker", "start", "paa-postgres") in commands
    assert any(command[:4] == ("docker", "exec", "paa-postgres", "pg_isready") for command in commands)
    assert not any("compose" in command for command in commands)


def test_running_postgresql_does_not_need_docker(monkeypatch):
    monkeypatch.setattr(database, "_port_is_open", lambda: True)
    monkeypatch.setattr(database.shutil, "which", lambda name: None)
    assert database.field_database_url(None, Path("missing")) == database.DEFAULT_URL


def test_cold_mac_starts_docker_and_creates_the_shared_service(tmp_path, monkeypatch):
    compose = tmp_path / "docker-compose.yml"
    compose.touch()
    commands = []
    readings = iter((False, True))
    monkeypatch.setattr(database, "_port_is_open", lambda: next(readings))
    monkeypatch.setattr(database.shutil, "which", lambda name: name)
    monkeypatch.setattr(database.sys, "platform", "darwin")
    monkeypatch.setattr(Path, "is_dir", lambda _: True)

    def docker_run(command, **kwargs):
        command = tuple(command)
        commands.append(command)
        if command == ("docker", "info", "--format", "{{.ServerVersion}}"):
            success = ("open", "-a", "Docker") in commands
        else:
            success = command[1:3] != ("container", "inspect")
        return CompletedProcess(command, 0 if success else 1)

    monkeypatch.setattr(database.subprocess, "run", docker_run)
    assert database.field_database_url(None, compose) == database.DEFAULT_URL
    assert ("open", "-a", "Docker") in commands
    assert (
        "docker", "compose", "--project-name", "personal-astro-almanac",
        "-f", str(compose), "up", "-d", "postgres",
    ) in commands
