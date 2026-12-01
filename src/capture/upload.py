from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from dataclasses import field
from datetime import date
from datetime import datetime
from pathlib import Path

from capture.manifest import _disk_matches
from capture.manifest import Manifest
from capture.volume import confirm_or_make_volume_dir
from capture.volume import copy_file_to_volume
from capture.volume import generate_volume_file_path
from capture.volume import volume_match
from capture.volume import VolumeCheck
from log import get_logger
from shared.filenames import _dates

logger = get_logger(__name__)

Matcher = Callable[[str, str], VolumeCheck]
Copier = Callable[[str, str], str]


@dataclass
class UploadReport:
    uploaded: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)
    missing_manifest: list[str] = field(default_factory=list)
    missing_file: list[str] = field(default_factory=list)


def upload_prices(
        *,
        start: date,
        end: date,
        today: date,
        now: datetime,
        landing: Path,
        kind: str = 'daily',
        matcher: Matcher = volume_match,
        copier: Copier = copy_file_to_volume
) -> UploadReport:
    logger.info('upload start=%s end=%s today=%s', start.isoformat(), end.isoformat(), today.isoformat())
    report = UploadReport()
    date_string = '{date:%Y-%m-%d}' if kind == 'daily' else '{date:%Y-%m}'
    manifest_path_template = str(landing / kind) + '/{date}/manifest.json'

    for dt in _dates(start, end):
        logger.info(f'Copying local file(s) to Volume for trading date: {dt:%Y-%m-%d}.')
        ds = date_string.format(date=dt)
        manifest_path = Path(manifest_path_template.format(date=ds))
        if not manifest_path.exists():
            report.missing_manifest.append(str(manifest_path))
            logger.warning(f'Manifest does not exist at this path: {manifest_path}')
            continue
        logger.info(f'Manifest found at {manifest_path}, loading Manifest.')
        manifest = Manifest.load(manifest_path)

        dir_made, dated_folder_volume_path = confirm_or_make_volume_dir(kind, ds)
        if not dir_made:
            manifest_files = list(manifest.files.keys())
            report.failed.extend(manifest_files)
            logger.error(
                f'Unable to confirm or create dated folder on the volume: {dated_folder_volume_path}. Failing copy for files: {", ".join(manifest_files)}')
            continue

        upload_file(manifest=manifest,
                    report=report,
                    landing_path=landing,
                    matcher=matcher,
                    copier=copier)

        manifest.save(manifest_path)

    logger.info(
        'Upload finished uploaded=%s skipped=%s failed=%s missing_manifest=%s missing_file=%s',
        len(report.uploaded),
        len(report.skipped),
        len(report.failed),
        len(report.missing_manifest),
        len(report.missing_file),
    )

    return report


def upload_file(*,
                manifest: Manifest,
                report: UploadReport,
                landing_path: Path,
                matcher: Matcher,
                copier: Copier) -> None:
    # loop through manifest files
    # return status of each filename
    # if file is uploaded, skip, filename to 'skipped' -> status['skipped'].append(filename)
    # validate the local file against the manifest hash
    # failed if they don't match
    # if file is not uploaded
    # if file is not downloaded, add filename to 'missing_file' -> status['missing_file'].append(filename)
    # if the local copy doesn't exist, add filename to 'missing_file' -> status['missing_file'].append(filename)
    # consider adding a check to see if the file is available locally despite the flag stating it's not
    # if the local copy exists/file is downloaded
    # check if the object exists in the volume
    # if it does, hash the object and compare to the manifest
    # if they match, change manifest status to uploaded, but add filename to 'skipped' -> status['skipped'].append(filename)
    # if they don't match, copy the file to the volume
    # hash it, compare the hash to the hash in the manifest
    # if the hashes match, change the manifest status to uploaded, and add filename to 'uploaded' -> status['uploaded'].append(filename)
    # if the hashes don't match, add filename to 'failed' -> status['failed'].append(filename)
    # return status

    for item in manifest.files.values():
        relative_path = item.relative_path

        logger.info(f'Copying a `{item.status}` file.')

        # if the file is already uploaded, skip the copy and add to the skipped list
        if item.uploaded:
            report.skipped.append(relative_path)
            logger.info(f'File already uploaded, skipping copy.')
            continue

        # if the manifest doesn't have any observations or the local file does not exist, add to the missing_file list
        if not item.observations or not item.local_exists:
            report.missing_file.append(
                relative_path)  # may want to add a check to see if local_exists status is accurate
            logger.info(f'File at {relative_path} does not exist, skipping copy.')
            continue

        manifest_hash = item.sha256
        local_file_path = landing_path / relative_path

        # validate the local file against the manifest hash
        # failed if they don't match
        if not validate_local_file(local_file_path, manifest_hash):
            report.failed.append(relative_path)
            logger.error(
                f'Hash of file on disk does not match hash in manifest, local file may have been corrupted. File path: {relative_path}')
            continue

        # if the local copy exists/file is downloaded
        # check if the object exists in the volume
        # if it does, hash the object and compare to the manifest
        # if they match, change manifest status to uploaded, but add filename to 'skipped' -> status['skipped'].append(filename)
        volume_file_path = generate_volume_file_path(relative_path)
        match_flag = volume_match(volume_file_path, manifest_hash)
        if match_flag is VolumeCheck.MATCH:
            report.skipped.append(relative_path)
            item.uploaded = True
            logger.info('File existed on volume but was marked as uploaded = False. Updated status to True.')
            logger.info('Skipping copy to the Volume.')
            continue
        elif match_flag is VolumeCheck.ERROR:
            report.failed.append(relative_path)
            logger.info(f'Volume check failed. Adding {relative_path} to failed list.')
            logger.info('Skipping copy to the Volume.')
            continue

        # if match_flag = VolumeCheck.NOT_FOUND or VolumeCheck.DIFFERENT, proceed with the copy
        # if it fails, add the path to the failed list
        if copy_file_to_volume(str(local_file_path), volume_file_path) != 'completed':
            report.failed.append(relative_path)
            logger.error(f'Copy of {relative_path} to the Volume failed.')
            continue

        # hash it, compare the hash to the hash in the manifest
        # if the hashes don't match, add filename to the failed list
        match_flag = volume_match(volume_file_path, manifest_hash)
        if match_flag is VolumeCheck.NOT_FOUND:
            report.failed.append(relative_path)
            logger.error(
                f'File {relative_path} was copied to the volume but has disappeared - This is odd. Panic.')
            continue

        if match_flag is not VolumeCheck.MATCH:
            report.failed.append(relative_path)
            logger.error(
                f'File {relative_path} copied to the Volume, but hash does not match hash in manifest - Incomplete copy.')
            continue

        # if the hashes match, change the manifest status to uploaded, and add filename to the uploaded list
        logger.info(f'Copy of {relative_path} to the Volume succeeded.')
        report.uploaded.append(relative_path)
        item.uploaded = True

    return


def validate_local_file(file_path: Path, manifest_hash: str) -> bool:
    return _disk_matches(file_path, manifest_hash)

# if __name__ == '__main__':
#     from shared.calendar import AUCKLAND
#     from log import prepare_run_log
#
#     s = date(2026, 11, 10)
#     e = date(2026, 11, 13)
#     t = date.today()
#     n = datetime.now(AUCKLAND)
#     l = Path('data/landing')
#     k = 'daily'
#
#     prepare_run_log(n)
#
#     upload_prices(start=s, end=e, today=t, now=n, landing=l, kind=k)
