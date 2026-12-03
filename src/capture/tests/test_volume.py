import subprocess

import pytest

from capture.volume import CliResult, confirm_or_make_volume_dir, copy_file_to_volume, volume_match, VolumeCheck
from shared.checksums import sha256_hex


def _cli(monkeypatch: pytest.MonkeyPatch, run) -> None:
    monkeypatch.setattr("capture.volume.shutil.which", lambda name: "/usr/bin/databricks")

    def subprocess_run(command, **kwargs):
        return run(command)

    monkeypatch.setattr("capture.volume.subprocess.run", subprocess_run)


def _completed(stdout: bytes = b"") -> subprocess.CompletedProcess:
    return subprocess.CompletedProcess(args=["databricks"], returncode=0, stdout=stdout, stderr=b"")


def test_cli_result_status_names_each_outcome() -> None:
    assert CliResult(completed=_completed()).status() == "completed"
    assert CliResult(absent=True).status() == "absent"
    assert CliResult(timeout=True).status() == "timeout"
    assert CliResult(missing_binary=True).status() == "missing_binary"
    assert CliResult(unexpected_error=True).status() == "unexpected_error"
    assert CliResult().status() == "unexpected_error"


def test_volume_match_returns_match_when_the_hash_agrees(monkeypatch: pytest.MonkeyPatch) -> None:
    body = b"price\n"
    _cli(monkeypatch, lambda command: _completed(body))
    assert volume_match("dbfs:/Volumes/workspace/emi/landing/file.csv", sha256_hex(body)) is VolumeCheck.MATCH


def test_volume_match_returns_different_when_the_hash_disagrees(monkeypatch: pytest.MonkeyPatch) -> None:
    _cli(monkeypatch, lambda command: _completed(b"other\n"))
    assert volume_match("dbfs:/Volumes/workspace/emi/landing/file.csv", sha256_hex(b"price\n")) is VolumeCheck.DIFFERENT


def test_volume_match_treats_a_missing_file_as_not_found(monkeypatch: pytest.MonkeyPatch) -> None:
    def run(command) -> subprocess.CompletedProcess:
        raise subprocess.CalledProcessError(1, command, stderr=b"Error: file does not exist: /Volumes/file.csv\n")

    _cli(monkeypatch, run)
    assert volume_match("dbfs:/Volumes/workspace/emi/landing/file.csv", "abc") is VolumeCheck.NOT_FOUND


def test_confirm_directory_treats_no_such_directory_as_absent_and_creates_it(monkeypatch: pytest.MonkeyPatch) -> None:
    made: list[str] = []

    def run(command) -> subprocess.CompletedProcess:
        if command[2] == "ls":
            raise subprocess.CalledProcessError(1, command, stderr=b"Error: no such directory: /Volumes/workspace/emi/landing/daily/2026-11-27\n")
        made.append(command[3])
        return _completed()

    _cli(monkeypatch, run)
    created, path = confirm_or_make_volume_dir("daily", "2026-11-27")
    assert created is True
    assert path == "dbfs:/Volumes/workspace/emi/landing/daily/2026-11-27"
    assert made == [path]


def test_confirm_directory_does_not_create_a_folder_when_the_cli_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    def run(command) -> subprocess.CompletedProcess:
        raise subprocess.CalledProcessError(1, command, stderr=b"Error: permission denied\n")

    _cli(monkeypatch, run)
    created, path = confirm_or_make_volume_dir("daily", "2026-11-27")
    assert created is False
    assert path == "dbfs:/Volumes/workspace/emi/landing/daily/2026-11-27"


def test_volume_match_returns_error_when_the_cli_is_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("capture.volume.shutil.which", lambda name: None)
    assert volume_match("dbfs:/Volumes/workspace/emi/landing/file.csv", "abc") is VolumeCheck.ERROR


def test_volume_match_returns_error_on_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    def run(command) -> subprocess.CompletedProcess:
        raise subprocess.TimeoutExpired(command, timeout=60)

    _cli(monkeypatch, run)
    assert volume_match("dbfs:/Volumes/workspace/emi/landing/file.csv", "abc") is VolumeCheck.ERROR


def test_copy_returns_completed_only_when_the_command_succeeds(monkeypatch: pytest.MonkeyPatch) -> None:
    _cli(monkeypatch, lambda command: _completed())
    assert copy_file_to_volume("/tmp/local.csv", "dbfs:/Volumes/workspace/emi/landing/file.csv") == "completed"

    def fail(command) -> subprocess.CompletedProcess:
        raise subprocess.CalledProcessError(1, command, stderr=b"Error: permission denied\n")

    _cli(monkeypatch, fail)
    assert copy_file_to_volume("/tmp/local.csv", "dbfs:/Volumes/workspace/emi/landing/file.csv") == "unexpected_error"
