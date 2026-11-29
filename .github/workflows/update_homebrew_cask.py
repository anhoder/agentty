#!/usr/bin/env python
# License: GPLv3 Copyright: 2026, Kovid Goyal <kovid at kovidgoyal.net>

import argparse
import re
from pathlib import Path


def update_stable(text: str, version: str, tag: str, sha256: str) -> str:
    text = re.sub(r'(?m)^  version "[^"]*"$', f'  version "{version}"', text)
    text = re.sub(r'(?m)^  sha256 "[^"]*"$', f'  sha256 "{sha256}"', text)
    return re.sub(r'(releases/download/)v[^/]+(/kitty-)', rf'\g<1>{tag}\g<2>', text)


def update_nightly(text: str, sha256: str) -> str:
    return re.sub(
        r'(releases/download/nightly/kitty-nightly\.dmg)(?:\?sha256=[0-9a-f]+)?',
        rf'\g<1>?sha256={sha256}',
        text,
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument('--mode', choices=('stable', 'nightly'), required=True)
    parser.add_argument('--cask', required=True, type=Path)
    parser.add_argument('--sha256', required=True)
    parser.add_argument('--version')
    parser.add_argument('--tag')
    args = parser.parse_args()

    text = args.cask.read_text()
    if args.mode == 'stable':
        if not args.version or not args.tag:
            parser.error('--version and --tag are required in stable mode')
        new_text = update_stable(text, args.version, args.tag, args.sha256)
    else:
        new_text = update_nightly(text, args.sha256)

    if new_text != text:
        args.cask.write_text(new_text)
        print(f'Updated {args.cask}')
    else:
        print(f'{args.cask} is already up to date')


if __name__ == '__main__':
    main()
