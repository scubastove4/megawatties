from datetime import datetime
from pathlib import Path
from urllib.error import URLError

import pytest

from capture.manifest import FileRecord, Manifest
from capture.volume import VolumeCheck
from orchestration.__main__ import POLL_CRON, POLL_TIMEZONE, main
from orchestration.poll import run_poll
from shared.calendar import AUCKLAND
from shared.checksums import sha256_hex


def test_polls_are_the_three_auckland_times() -> None:
    assert POLL_CRON == "30 9,15,18 * * *"
    assert POLL_TIMEZONE == "Pacific/Auckland"


def test_poll_asks_for_seven_calendar_days_ending_today(tmp_path: Path) -> None:
    seen: list[str] = []

    def fetcher(url: str) -> None:
        seen.append(url.rsplit("/", 1)[-1])
        return None

    now = datetime(2026, 11, 20, 9, 30, tzinfo=AUCKLAND)
    run_poll(now=now, landing=tmp_path, fetcher=fetcher)
    assert "20261114_FinalEnergyPrices.csv" in seen
    assert "20261120_FinalEnergyPrices_I.csv" in seen
    assert "20261120_FinalEnergyPrices.csv" in seen
    assert "20261113_FinalEnergyPrices.csv" not in seen
    assert list(tmp_path.rglob("*.csv")) == []


def test_poll_uploads_after_a_download_failure(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog) -> None:
    monkeypatch.setattr(
        "capture.upload.confirm_or_make_volume_dir",
        lambda kind, date_string: (True, f"dbfs:/Volumes/workspace/emi/landing/{kind}/{date_string}"),
    )
    relative = "daily/2026-11-20/20261120_FinalEnergyPrices.csv"
    body = b"TradingDate,TradingPeriod\n2026-11-20,1\n"
    digest = sha256_hex(body)
    destination = tmp_path / relative
    destination.parent.mkdir(parents=True)
    destination.write_bytes(body)
    manifest = Manifest(
        files={
            relative: FileRecord(
                relative_path=relative,
                sha256=digest,
                size=len(body),
                url="https://example.test/20261120_FinalEnergyPrices.csv",
                status="final",
                trading_date="2026-11-20",
                observations=[{"at": "2026-11-20T09:30:00+13:00", "sha256": digest, "outcome": "downloaded"}],
            )
        }
    )
    manifest.save(destination.parent / "manifest.json")
    copied: list[str] = []

    def fetcher(url: str) -> None:
        raise URLError("handshake timed out")

    def copier(local: str, remote: str) -> str:
        copied.append(remote)
        return "completed"

    checks = {"n": 0}

    def matcher(path: str, digest: str) -> VolumeCheck:
        checks["n"] += 1
        return VolumeCheck.NOT_FOUND if checks["n"] == 1 else VolumeCheck.MATCH

    now = datetime(2026, 11, 20, 9, 30, tzinfo=AUCKLAND)
    caplog.set_level("ERROR", logger="orchestration.poll")
    with pytest.raises(SystemExit) as exc:
        run_poll(now=now, landing=tmp_path, fetcher=fetcher, matcher=matcher, copier=copier)
    assert exc.value.code == 1
    assert "download failed" in caplog.text
    assert "command=poll finished download_failed=True upload_failed=False" in caplog.text
    assert copied == ["dbfs:/Volumes/workspace/emi/landing/" + relative]
    assert Manifest.load(destination.parent / "manifest.json").files[relative].uploaded is True


def test_poll_rejects_a_naive_clock() -> None:
    with pytest.raises(ValueError, match="timezone-aware"):
        run_poll(now=datetime(2026, 11, 20, 9, 30), landing=Path("data/landing"))


def test_poll_failure_is_written_to_the_run_log(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(
        "orchestration.__main__.datetime",
        type("Clock", (), {"now": staticmethod(lambda tz=None: datetime(2026, 11, 20, 9, 30, tzinfo=AUCKLAND))}),
    )

    def fail(**kwargs: object) -> None:
        raise URLError("handshake timed out")

    monkeypatch.setattr("orchestration.__main__.run_poll", fail)
    with pytest.raises(SystemExit) as exc:
        main(["poll"])
    assert exc.value.code == 1
    text = (tmp_path / "logs/capture/20261120T093000.log").read_text(encoding="utf-8")
    assert "ERROR orchestration.poll poll failed" in text
    assert "urlopen error handshake timed out" in text
