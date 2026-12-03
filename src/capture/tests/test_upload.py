from datetime import date
from pathlib import Path

import pytest

from capture.manifest import FileRecord, Manifest
from capture.upload import upload_prices
from capture.volume import VolumeCheck
from shared.checksums import sha256_hex

DAY = date(2026, 11, 26)
FINAL = "daily/2026-11-26/20261126_FinalEnergyPrices.csv"
INTERIM = "daily/2026-11-26/20261126_FinalEnergyPrices_I.csv"
BODY = b"TradingDate,TradingPeriod\n2026-11-26,1\n"


def _record(
    relative: str,
    body: bytes,
    *,
    status: str,
    uploaded: bool = False,
    local_exists: bool = True,
    observations: list[dict[str, str]] | None = None,
    digest: str | None = None,
) -> FileRecord:
    checksum = digest if digest is not None else sha256_hex(body)
    if observations is None:
        observations = [
            {"at": "2026-11-26T09:30:00+13:00", "sha256": checksum, "outcome": "downloaded"}
        ]
    return FileRecord(
        relative_path=relative,
        sha256=checksum,
        size=len(body),
        url=f"https://example.test/{Path(relative).name}",
        status=status,
        trading_date=DAY.isoformat(),
        uploaded=uploaded,
        local_exists=local_exists,
        observations=observations,
    )


def _write(landing: Path, records: list[FileRecord], files: dict[str, bytes]) -> None:
    for relative, body in files.items():
        path = landing / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(body)
    manifest = Manifest(files={record.relative_path: record for record in records})
    manifest_path = landing / "daily" / DAY.isoformat() / "manifest.json"
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest.save(manifest_path)


def _allow_directory(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "capture.upload.confirm_or_make_volume_dir",
        lambda kind, date_string: (True, f"dbfs:/Volumes/workspace/emi/landing/{kind}/{date_string}"),
    )


def _upload(landing: Path, matcher, copier):
    return upload_prices(
        start=DAY,
        end=DAY,
        today=DAY,
        landing=landing,
        matcher=matcher,
        copier=copier,
    )


def _saved(landing: Path) -> Manifest:
    return Manifest.load(landing / "daily" / DAY.isoformat() / "manifest.json")


def test_missing_manifest_is_recorded_and_nothing_is_copied(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def confirm(kind: str, date_string: str) -> tuple[bool, str]:
        raise AssertionError("missing manifest should not touch the volume")

    monkeypatch.setattr("capture.upload.confirm_or_make_volume_dir", confirm)
    copied: list[str] = []
    report = _upload(tmp_path, lambda path, digest: VolumeCheck.MATCH, lambda local, remote: copied.append(remote) or "completed")
    assert len(report.missing_manifest) == 1
    assert report.missing_manifest[0].endswith("daily/2026-11-26/manifest.json")
    assert copied == []


def test_uploaded_file_is_skipped_without_reading_the_volume(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _allow_directory(monkeypatch)
    _write(tmp_path, [_record(FINAL, BODY, status="final", uploaded=True)], {FINAL: BODY})
    checked: list[str] = []
    copied: list[str] = []
    report = _upload(
        tmp_path,
        lambda path, digest: checked.append(path) or VolumeCheck.MATCH,
        lambda local, remote: copied.append(remote) or "completed",
    )
    assert report.skipped == [FINAL]
    assert report.uploaded == []
    assert checked == []
    assert copied == []


def test_file_without_observations_is_missing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _allow_directory(monkeypatch)
    record = _record(FINAL, BODY, status="final", observations=[])
    _write(tmp_path, [record], {FINAL: BODY})
    copied: list[str] = []
    report = _upload(tmp_path, lambda path, digest: VolumeCheck.NOT_FOUND, lambda local, remote: copied.append(remote) or "completed")
    assert report.missing_file == [FINAL]
    assert copied == []


def test_local_hash_mismatch_fails_before_the_volume_check(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _allow_directory(monkeypatch)
    _write(tmp_path, [_record(FINAL, BODY, status="final")], {FINAL: b"changed\n"})
    checked: list[str] = []
    report = _upload(tmp_path, lambda path, digest: checked.append(path) or VolumeCheck.NOT_FOUND, lambda local, remote: "completed")
    assert report.failed == [FINAL]
    assert checked == []
    assert _saved(tmp_path).files[FINAL].uploaded is False


def test_matching_volume_object_is_marked_uploaded_without_a_copy(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _allow_directory(monkeypatch)
    _write(tmp_path, [_record(FINAL, BODY, status="final")], {FINAL: BODY})
    copied: list[str] = []
    report = _upload(tmp_path, lambda path, digest: VolumeCheck.MATCH, lambda local, remote: copied.append(remote) or "completed")
    assert report.skipped == [FINAL]
    assert copied == []
    assert _saved(tmp_path).files[FINAL].uploaded is True


def test_missing_volume_object_is_copied_and_marked_uploaded(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _allow_directory(monkeypatch)
    _write(
        tmp_path,
        [_record(FINAL, BODY, status="final"), _record(INTERIM, b"interim\n", status="interim")],
        {FINAL: BODY, INTERIM: b"interim\n"},
    )
    checks = {"n": 0}

    def matcher(path: str, digest: str) -> VolumeCheck:
        checks["n"] += 1
        if checks["n"] % 2 == 1:
            return VolumeCheck.NOT_FOUND
        return VolumeCheck.MATCH

    copied: list[str] = []
    report = _upload(tmp_path, matcher, lambda local, remote: copied.append(remote) or "completed")
    assert report.uploaded == [FINAL, INTERIM]
    assert copied == [
        "dbfs:/Volumes/workspace/emi/landing/" + FINAL,
        "dbfs:/Volumes/workspace/emi/landing/" + INTERIM,
    ]
    saved = _saved(tmp_path)
    assert saved.files[FINAL].uploaded is True
    assert saved.files[INTERIM].uploaded is True


def test_different_volume_hash_is_copied(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _allow_directory(monkeypatch)
    _write(tmp_path, [_record(FINAL, BODY, status="final")], {FINAL: BODY})
    answers = iter([VolumeCheck.DIFFERENT, VolumeCheck.MATCH])
    copied: list[str] = []
    report = _upload(tmp_path, lambda path, digest: next(answers), lambda local, remote: copied.append(remote) or "completed")
    assert report.uploaded == [FINAL]
    assert copied == ["dbfs:/Volumes/workspace/emi/landing/" + FINAL]


def test_volume_check_error_does_not_copy(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _allow_directory(monkeypatch)
    _write(tmp_path, [_record(FINAL, BODY, status="final")], {FINAL: BODY})
    copied: list[str] = []
    report = _upload(tmp_path, lambda path, digest: VolumeCheck.ERROR, lambda local, remote: copied.append(remote) or "completed")
    assert report.failed == [FINAL]
    assert copied == []
    assert _saved(tmp_path).files[FINAL].uploaded is False


def test_failed_copy_leaves_uploaded_false(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _allow_directory(monkeypatch)
    _write(tmp_path, [_record(FINAL, BODY, status="final")], {FINAL: BODY})
    checks = {"n": 0}

    def matcher(path: str, digest: str) -> VolumeCheck:
        checks["n"] += 1
        return VolumeCheck.NOT_FOUND

    report = _upload(tmp_path, matcher, lambda local, remote: "timeout")
    assert report.failed == [FINAL]
    assert checks["n"] == 1
    assert _saved(tmp_path).files[FINAL].uploaded is False


def test_copy_whose_read_back_does_not_match_is_not_marked_uploaded(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _allow_directory(monkeypatch)
    _write(tmp_path, [_record(FINAL, BODY, status="final")], {FINAL: BODY})
    report = _upload(
        tmp_path,
        lambda path, digest: VolumeCheck.DIFFERENT,
        lambda local, remote: "completed",
    )
    assert report.failed == [FINAL]
    assert _saved(tmp_path).files[FINAL].uploaded is False


def test_directory_failure_fails_the_files_and_does_not_copy(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "capture.upload.confirm_or_make_volume_dir",
        lambda kind, date_string: (False, f"dbfs:/Volumes/workspace/emi/landing/{kind}/{date_string}"),
    )
    _write(tmp_path, [_record(FINAL, BODY, status="final")], {FINAL: BODY})
    copied: list[str] = []
    report = _upload(tmp_path, lambda path, digest: VolumeCheck.NOT_FOUND, lambda local, remote: copied.append(remote) or "completed")
    assert report.failed == [FINAL]
    assert copied == []
    assert _saved(tmp_path).files[FINAL].uploaded is False
