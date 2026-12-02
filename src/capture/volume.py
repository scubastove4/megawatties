from __future__ import annotations

import shutil
import subprocess

from dataclasses import dataclass
from enum import Enum

from log import get_logger
from shared.checksums import sha256_hex

logger = get_logger(__name__)

volume_landing = 'dbfs:/Volumes/workspace/emi/landing/'


@dataclass(frozen=True)
class CliResult:
    completed: subprocess.CompletedProcess | None = None
    absent: bool = False
    timeout: bool = False
    missing_binary: bool = False
    unexpected_error: bool = False

    def status(self) -> str:
        if self.missing_binary:
            return 'missing_binary'
        if self.timeout:
            return 'timeout'
        if self.absent:
            return 'absent'
        if self.unexpected_error or self.completed is None:
            return 'unexpected_error'
        return 'completed'


class VolumeCheck(Enum):
    MATCH = 'match'
    DIFFERENT = 'different'
    NOT_FOUND = 'not_found'
    ERROR = 'error'


def generate_volume_file_path(relative_path):
    return volume_landing + relative_path


def volume_match(volume_file_path: str, manifest_hash: str) -> VolumeCheck:
    # check if the object exists in the volume
    # if it does, hash the object and compare to the manifest

    result = _run('fs', 'cat', volume_file_path)
    status = result.status()

    if status not in ('completed', 'absent'):
        logger.error(f'Error checking if file is in volume: {status}.')
        return VolumeCheck.ERROR

    if status == 'absent':
        logger.info(f'File is not in volume at path: {volume_file_path}.')
        return VolumeCheck.NOT_FOUND

    logger.info(f'File is in volume at path: {volume_file_path}.')
    sha256 = sha256_hex(result.completed.stdout)
    logger.info(f'Hash of file in volume: {sha256}.')
    hash_matches = True if manifest_hash == sha256 else False
    logger.info(f'Hash matches manifest hash: {hash_matches}.')

    return VolumeCheck.MATCH if hash_matches else VolumeCheck.DIFFERENT


def copy_file_to_volume(local_file_path: str, volume_file_path: str) -> str:
    result = _run('fs', 'cp', local_file_path, volume_file_path)
    status = result.status()

    if status not in ('completed', 'absent'):
        logger.error(f'Error copying file to volume: {status}.')
        return status

    if status == 'absent':
        logger.error('`absent` status should not exist here, so something is wrong.')
        return status

    logger.info(f'File copied to volume at path: {volume_file_path}.')
    return status


def confirm_or_make_volume_dir(kind: str, date_string: str) -> tuple[bool, str]:
    dated_folder_volume_path = f'dbfs:/Volumes/workspace/emi/landing/{kind}/{date_string}'
    message = f'Directory at volume path {dated_folder_volume_path} exists.'

    logger.info(f'Checking if directory at volume path {dated_folder_volume_path} exists.')
    status = _confirm_dir(dated_folder_volume_path)

    if status not in ('completed', 'absent'):
        logger.error(f'Unable to confirm directory exists at {dated_folder_volume_path}')
        return False, dated_folder_volume_path

    if status == 'absent':
        logger.info(f'Directory does not exist at {dated_folder_volume_path}. Creating directory.')
        status = _make_dir(dated_folder_volume_path)

        if status != 'completed':
            logger.error(f'Unable to make directory at {dated_folder_volume_path}')
            return False, dated_folder_volume_path

        message = f'Created directory at volume path {dated_folder_volume_path}.'

    logger.info(message)
    return True, dated_folder_volume_path


def _confirm_dir(dated_folder_volume_path: str) -> str:
    result = _run('fs', 'ls', dated_folder_volume_path)
    status = result.status()

    if status not in ('completed', 'absent'):
        logger.error(f'Error checking the directory path: {status}.')
        return status

    if status == 'absent':
        logger.info(f'Directory is not in volume at path: {dated_folder_volume_path}.')
        return status

    logger.info(f'Directory is in volume at path: {dated_folder_volume_path}.')
    return status


def _make_dir(dated_folder_volume_path: str) -> str:
    result = _run('fs', 'mkdirs', dated_folder_volume_path)
    status = result.status()

    if status not in ('completed', 'absent'):
        logger.error(f'Error making directory at path: {status}.')
        return status

    if status == 'absent':
        logger.error('`absent` status should not exist here, so something is wrong.')
        return status

    logger.info(f'Directory made at path: {dated_folder_volume_path}.')
    return status


def _run(*args: str) -> CliResult:
    binary = shutil.which('databricks')
    if binary is None:
        logger.error('Databricks CLI is not on PATH. Install the Databricks CLI and add it to your PATH.')
        return CliResult(missing_binary=True)

    command = [binary, *args, '--profile', 'megawatties']
    try:
        completed = subprocess.run(command, capture_output=True, check=True, timeout=60)
    except subprocess.CalledProcessError as exc:
        absent = (b'does not exist' in (exc.stderr or b'')) or (b'no such directory' in (exc.stderr or b''))
        if not absent:
            logger.error(f'Command: `{" ".join(command)}` failed with exit code {exc.returncode}: {exc.stderr}')
            return CliResult(unexpected_error=True)
        return CliResult(absent=absent)
    except subprocess.TimeoutExpired as exc:
        logger.error(f'Command: `{" ".join(command)}` timed out after {exc.timeout} seconds.')
        return CliResult(timeout=True)
    return CliResult(completed=completed)
