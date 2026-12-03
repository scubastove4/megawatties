"""One price poll. The clock is passed in. This module does not import Prefect."""

from dataclasses import dataclass
from datetime import date
from datetime import datetime
from pathlib import Path

from capture.download import DownloadReport
from capture.download import download_prices
from capture.download import Fetcher
from capture.download import urllib_fetcher
from capture.upload import Copier
from capture.upload import Matcher
from capture.upload import UploadReport
from capture.upload import upload_prices
from capture.volume import copy_file_to_volume
from capture.volume import volume_match
from log import get_logger
from log import record_failure
from shared.calendar import AUCKLAND
from shared.calendar import trading_period_window

logger = get_logger(__name__)


@dataclass
class PollResult:
    download: DownloadReport
    upload: UploadReport


def run_poll(
        *,
        now: datetime,
        landing: Path,
        fetcher: Fetcher = urllib_fetcher,
        matcher: Matcher = volume_match,
        copier: Copier = copy_file_to_volume,
) -> PollResult:
    if now.tzinfo is None:
        raise ValueError('`now` must be timezone-aware')
    moment = now.astimezone(AUCKLAND)
    today = moment.date()
    start, end = trading_period_window(today)
    logger.info('poll start=%s end=%s today=%s', start.isoformat(), end.isoformat(), today.isoformat())

    download_failed = False
    upload_failed = False

    try:
        download = _download(landing, moment, start, end, today, fetcher)
    except SystemExit:
        download_failed = True

    logger.info('*'*20 + '-'*20 + '*'*20)
    logger.info('*'*20 + '-'*20 + '*'*20)
    logger.info('*'*20 + '-'*20 + '*'*20)

    try:
        upload = _upload(landing, start, end, today, matcher, copier)
    except SystemExit:
        upload_failed = True

    if download_failed or upload_failed:
        logger.error(
            'command=poll finished download_failed=%s upload_failed=%s',
            download_failed,
            upload_failed,
        )
        raise SystemExit(1)

    return PollResult(download=download, upload=upload)


def _download(landing: Path,
              now: datetime,
              start: date,
              end: date,
              today: date,
              fetcher: Fetcher) -> DownloadReport:
    with record_failure(logger, 'download failed'):
        return download_prices(
            landing=landing,
            now=now,
            start=start,
            end=end,
            today=today,
            fetcher=fetcher
        )


def _upload(landing: Path,
            start: date,
            end: date,
            today: date,
            matcher: Matcher,
            copier: Copier) -> UploadReport:
    with record_failure(logger, 'upload failed'):
        return upload_prices(
            landing=landing,
            today=today,
            start=start,
            end=end,
            matcher=matcher,
            copier=copier
        )
