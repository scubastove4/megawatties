# orchestration

Prefect polls on the laptop. A poll downloads the seven-day window, then copies landing files to the volume. It leaves the local files in place. It does not delete CSVs.

Install Prefect with the laptop extra: `pip install -e ".[orchestration]"`. Databricks does not install that extra. The bundle excludes this package.

## `__init__.py`

Marks `orchestration` as the package that schedules capture. It has no functions.

## `poll.py`

`run_poll` takes an aware `now`, converts it to Pacific/Auckland, and downloads the seven calendar days ending on that date. It then uploads that same window. Each half logs its own failure, and the other half still runs. When either half fails, the run log records `command=poll finished download_failed=... upload_failed=...` and the poll exits. A finished poll returns `PollResult`, which holds the download report and the upload report. The command and the Prefect flow do not use that return. The caller passes the clock. A naive datetime is rejected. The default fetcher is the capture HTTP fetcher. The default matcher and copier are the volume CLI. Tests pass their own fetcher, matcher, and copier, so a unit test does not call EMI or Databricks.

## `flow.py`

The Prefect flow `poll-prices`. It reads the Auckland clock, then calls `run_poll` for `data/landing`. `serve_poll` receives the cron and timezone from the serve command. This module imports Prefect, so it is loaded only when the extra is installed.

## `__main__.py`

`python -m orchestration poll` runs one poll now. It deletes per-run logs strictly older than seven days, then writes `logs/capture/YYYYMMDDTHHMMSS.log` for this run. A download or upload failure is already logged inside the poll, and this command lets that exit through. An unexpected failure raised by `run_poll` writes `poll failed` and the traceback into that file, then exits. `POLL_CRON` is `30 9,15,18 * * *` and `POLL_TIMEZONE` is `Pacific/Auckland`. Those are the 9:30, 15:30, and 18:30 polls. `python -m orchestration serve` passes them to `serve_poll`. Each scheduled run does the same log cleanup before the download. The flow records an unexpected failure from `run_poll` in the same way. `--landing` changes the folder for one poll. `--log-config` points at a different logging file for one poll.

## `tests/test_poll.py`

The cron is the three Auckland times. A poll at 09:30 on 20 November 2026 asks for 14 November through 20 November and does not ask for 13 November. Nothing is written when every response is empty. A download failure still uploads a file that is already on disk, logs `download failed` and `command=poll finished download_failed=True upload_failed=False`, then exits. A naive clock is rejected. An unexpected failure raised by `run_poll` writes `poll failed` and the traceback into that run's capture log, then exits.
