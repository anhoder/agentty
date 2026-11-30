#!/usr/bin/env python
# License: GPLv3 Copyright: 2019, Kovid Goyal <kovid at kovidgoyal.net>

import json
import os
import subprocess
import time
from contextlib import suppress
from typing import NamedTuple
from urllib.request import Request, urlopen

from .config import atomic_save
from .constants import Version, cache_dir, clear_handled_signals, kitty_exe, version
from .fast_data_types import add_timer, get_boss, monitor_pid
from .utils import log_error, open_url

FORK_RELEASES_URL = 'https://github.com/anhoder/agentty/releases'
CHANGELOG_URL = FORK_RELEASES_URL
RELEASED_VERSION_URL = 'https://api.github.com/repos/anhoder/agentty/releases/latest'
CHECK_INTERVAL = 24 * 60 * 60.0


class Notification(NamedTuple):
    version: Version
    time_of_last_notification: float
    notification_count: int


def notification_activated() -> None:
    open_url(CHANGELOG_URL)


def version_notification_log() -> str:
    override = getattr(version_notification_log, 'override', None)
    if isinstance(override, str):
        return override
    return os.path.join(cache_dir(), 'new-version-notifications-1.txt')


def format_version(v: Version) -> str:
    parts = [v.major, v.minor, v.patch]
    if v.fork:
        parts.append(v.fork)
    return '.'.join(map(str, parts))


def notify_new_version(release_version: Version) -> None:
    get_boss().notification_manager.send_new_version_notification(format_version(release_version))


def release_version_from_tag(tag: str) -> str:
    """Return the version encoded in a fork release tag.

    Fork tags look like v0.51.0-agentty.1; the fork counter becomes the fourth
    version component so that every fork release can trigger an update.
    """
    if tag.startswith('v'):
        tag = tag[1:]
    base, sep, suffix = tag.partition('-')
    parts = base.split('.')
    if len(parts) != 3 or not all(p.isdigit() for p in parts):
        return '0.0.0'
    if sep:
        fork = suffix.rpartition('.')[2]
        if fork.isdigit():
            return f'{base}.{fork}'
    return base


def get_released_version() -> str:
    try:
        req = Request(RELEASED_VERSION_URL, headers={'User-Agent': 'agentty-update-check', 'Accept': 'application/vnd.github+json'})
        with urlopen(req, timeout=10) as f:
            release = json.load(f)
        return release_version_from_tag(str(release.get('tag_name') or ''))
    except Exception:
        return '0.0.0'


def parse_line(line: str) -> Notification:
    parts = line.split(',')
    version, timestamp, count = parts
    parts = version.split('.')
    v = Version(*map(int, parts))
    return Notification(v, float(timestamp), int(count))


def read_cache() -> dict[Version, Notification]:
    notified_versions = {}
    with suppress(FileNotFoundError):
        with open(version_notification_log()) as f:
            for line in f:
                try:
                    n = parse_line(line)
                except Exception:
                    continue
                notified_versions[n.version] = n
    return notified_versions


def already_notified(version: Version) -> bool:
    notified_versions = read_cache()
    return version in notified_versions


def save_notification(version: Version) -> None:
    notified_versions = read_cache()
    if version in notified_versions:
        v = notified_versions[version]
        notified_versions[version] = v._replace(time_of_last_notification=time.time(), notification_count=v.notification_count + 1)
    else:
        notified_versions[version] = Notification(version, time.time(), 1)
    lines = []
    for version in sorted(notified_versions):
        n = notified_versions[version]
        lines.append('{},{},{}'.format(format_version(n.version), n.time_of_last_notification, n.notification_count))
    atomic_save('\n'.join(lines).encode('utf-8'), version_notification_log())


def process_current_release(raw: str) -> None:
    release_version = Version(*tuple(map(int, raw.split('.'))))
    if release_version > version and not already_notified(release_version):
        save_notification(release_version)
        notify_new_version(release_version)


def run_worker() -> None:
    import random
    import time

    time.sleep(random.randint(1000, 4000) / 1000)
    with suppress(BrokenPipeError):  # happens if parent process is killed before us
        print(get_released_version())


def update_check() -> bool:
    try:
        p = subprocess.Popen(
            [kitty_exe(), '+runpy', 'from kitty.update_check import run_worker; run_worker()'], stdout=subprocess.PIPE, preexec_fn=clear_handled_signals
        )
    except Exception as e:
        log_error(f'Failed to run kitty for update check, with error: {e}')
        return False
    monitor_pid(p.pid)
    get_boss().set_update_check_process(p)
    return True


def update_check_callback(timer_id: int | None) -> None:
    update_check()


def run_update_check(interval: float = CHECK_INTERVAL) -> None:
    if update_check():
        add_timer(update_check_callback, interval)
