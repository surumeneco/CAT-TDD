#!/usr/bin/env python3
"""Shared deterministic helpers for CAT runtime scripts."""
from __future__ import annotations

import fnmatch
import glob
import hashlib
import json
import os
import subprocess
from catlib import decimal_integer
from pathlib import Path, PureWindowsPath


class Blocked(Exception):
    pass


def require(ok, msg):
    if not ok:
        raise Blocked(msg)


def json_bytes(obj):
    return (decimal_integer.dumps(obj, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode("utf-8")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def read_json(path):
    try:
        return decimal_integer.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError) as exc:
        raise Blocked(f"{path}: invalid JSON: {exc}") from exc


def scope_patterns(root, patterns, known=()):
    """Work path declarations: existing literal first, otherwise fnmatch.

    Use the baseline names as well when checking writes, so deletion of a
    literal containing brackets cannot turn its permission into a glob.
    """
    root = Path(root)
    effective = []
    for raw in patterns:
        require(isinstance(raw, str) and raw, 'invalid Work scope path')
        path = Path(raw)
        require(not path.is_absolute() and not PureWindowsPath(raw).drive
                and '..' not in path.parts and '..' not in PureWindowsPath(raw).parts
                and '.git' not in path.parts,
                'Work scope path outside repository: '+raw)
        effective.append(glob.escape(raw) if raw in known or (root/path).is_file() else raw)
    return effective


def git_file_names(root, *args):
    run = subprocess.run(['git', '-C', str(root), 'ls-files', *args, '-z'],
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)
    require(run.returncode == 0, 'cannot enumerate repository files')
    return {os.fsdecode(raw) for raw in run.stdout.split(b'\0') if raw}


def scope_file_sets(root, patterns, known=()):
    """Resolve each Work selector against the actual repository inventory.

    Keep the existing Guard fnmatchcase semantics (including path separators)
    rather than using pathlib.glob's different wildcard rules for inspectors.
    Include ignored matching files; an absent selector stays empty.
    """
    root = Path(root).resolve()
    effective = scope_patterns(root, patterns, known)
    names = None
    result = {}
    for raw, pattern in zip(patterns, effective):
        exact = root / raw
        if exact.is_file():
            candidates = [exact]
        else:
            if names is None:
                if (root/'.git').exists():
                    names = git_file_names(root, '-co', '--exclude-standard')
                    names.update(git_file_names(root, '--others', '--ignored', '--exclude-standard'))
                else:
                    names = set()
                    def scan_error(exc):
                        raise exc
                    for directory, dirs, files in os.walk(root, onerror=scan_error, followlinks=False):
                        if '.git' in dirs:
                            dirs.remove('.git')
                        names.update((Path(directory)/name).relative_to(root).as_posix()
                                     for name in files if name != '.git')
            candidates = [root/name for name in names if fnmatch.fnmatchcase(name, pattern)]
        files = set()
        for path in candidates:
            require(path.resolve().is_relative_to(root), 'scoped production file outside repository: '+str(path))
            if path.is_file():
                files.add(path)
        result[raw] = files
    return result
