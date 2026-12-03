from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from dataclasses import field
from datetime import date
from pathlib import Path

from ingestion.errors import EmptyDirectoryError
from ingestion.errors import FileHeaderError
from ingestion.spark_factory import _read_csv
from log import get_logger
from shared.filenames import parse_price_filename

logger = get_logger(__name__)

volume_dated_dir_template = '/Volumes/workspace/emi/landing/{date}'
EXPECTED_HEADERS = [
    "TradingDate",
    "TradingPeriod",
    "PointOfConnection",
    "DollarsPerMegawattHour",
]


@dataclass
class InsertReport:
    inserted: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)
    missing_final: list[str] = field(default_factory=list)
    missing_both: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class InsertResult:
    completed: bool = False
    incomplete: bool = False
    timeout: bool = False
    unexpected_error: bool = False

    def status(self) -> str:
        if self.incomplete:
            return 'incomplete'
        if self.timeout:
            return 'timeout'
        if self.unexpected_error or self.completed is None:
            return 'unexpected_error'
        return 'completed'


def volume_to_bronze(dt: date):
    volume_dated_dir = Path(volume_dated_dir_template.format(date=dt))

    # check if directory exists in Volume for given date
    validate_dir(volume_dated_dir)

    # if it does exist
        # if it's empty, fail the load for this run -> alternatively, if all InsertReport keys contain empty lists, then fail/report no files
        # if it's not empty, walk the directory and load the files
    insert_report = InsertReport()
    for file in volume_dated_dir.iterdir():

        df = _read_csv(file, **{'headers': True, 'inferSchema': False})

        validate_headers(df.columns)

        status = _insert(file)


def validate_dir(path: Path) -> None:
    confirm_dir_exists(path)
    check_dir_contents(path)


def confirm_dir_exists(path: Path) -> None:
    # if directory doesn't exist, fail the load for this run
    if not path.exists():
        logger.error("Directory %s does not exist", path)
        raise FileNotFoundError("Directory %s does not exist", path)


def check_dir_contents(path: Path) -> None:
    if not any(path.iterdir()):
        logger.error("Directory %s exists but is empty", path)
        raise EmptyDirectoryError("Directory %s exists but is empty", path)


def validate_headers(headers: list[str]) -> None:
    if headers == EXPECTED_HEADERS:
        return
    raise FileHeaderError(
        f"header={headers} expected={EXPECTED_HEADERS} {_header_differences(headers)}"
    )


def _header_differences(headers: list[str]) -> str:
    counts = Counter(headers)
    expected = set(EXPECTED_HEADERS)
    parts = []
    duplicates = [name for name, count in counts.items() if count > 1]
    missing = [name for name in EXPECTED_HEADERS if name not in counts]
    extra = [name for name in counts if name not in expected]
    if duplicates:
        parts.append(f"duplicate={duplicates}")
    if missing:
        parts.append(f"missing={missing}")
    if extra:
        parts.append(f"extra={extra}")
    if not parts:
        parts.append("order")
    return " ".join(parts)


def _insert(file: Path) -> InsertResult:
    if 'a':
        return InsertResult(incomplete=True)
    if 'b':
        return InsertResult(timeout=True)
    if 'c':
        return InsertResult(unexpected_error=True)

    return InsertResult(completed=True)