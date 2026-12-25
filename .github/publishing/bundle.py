"""Build a reproducible single-skill ZIP directly from tagged Git blobs."""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from io import BytesIO
from pathlib import Path
from shutil import which
from tempfile import TemporaryDirectory
from unicodedata import normalize
from zipfile import ZipFile, ZipInfo

MAX_SKILL_NAME = 64
FORBIDDEN = {'venv', 'node_modules', 'agents.md', '__pycache__', 'htmlcov'}
MIT_NOTICE_SKILLS = {'dddkit', 'domain-discovery'}


def validate(path: str, mode: str) -> None:
    parts = path.casefold().split('/')
    if (
        mode not in {'100644', '100755'}
        or '\\' in path
        or ':' in path
        or parts[0] == 'changelog.md'
        or any(not part or part.startswith('.') for part in parts)
        or FORBIDDEN.intersection(parts)
        or parts[-1].endswith(('.pyc', '.pyo'))
    ):
        raise ValueError(f'Invalid path or mode: {path} ({mode})')


def git(*args: str, stdin: bytes | None = None) -> bytes:
    executable = which('git')
    if not executable:
        raise FileNotFoundError('git')
    return subprocess.check_output([executable, *args], input=stdin)  # noqa: S603 - fixed Git commands, no shell


def read_blobs(entries: dict[str, str]) -> dict[str, bytes]:
    request = ''.join(f'{oid}\n' for oid in entries.values()).encode()
    stream = BytesIO(git('cat-file', '--batch', stdin=request))
    files = {}
    for path, oid in entries.items():
        actual, kind, size = stream.readline().split()
        if actual != oid.encode() or kind != b'blob':
            raise ValueError(f'Invalid Git object: {path}')
        files[path] = stream.read(int(size))
        if stream.read(1) != b'\n':
            raise ValueError(f'Incomplete Git object: {path}')
    return files


def register_path(relative: str, seen: dict[str, str]) -> None:
    # A trailing slash distinguishes a directory from a file at the same normalized path.
    parts = relative.split('/')
    for i in range(1, len(parts) + 1):
        prefix = '/'.join(parts[:i])
        key = normalize('NFC', prefix).casefold()
        entry = prefix + '/' if i < len(parts) else prefix
        if key in seen and (seen[key] != entry or i == len(parts)):
            raise ValueError(f'Ambiguous path: {relative}')
        seen[key] = entry


def snapshot(ref: str, name: str) -> dict[str, bytes]:
    if not all(part.isalnum() for part in name.split('-')) or name != name.lower() or len(name) > MAX_SKILL_NAME:
        raise ValueError('Invalid skill name')
    root = f'skills/{name}/'
    entries: dict[str, str] = {}
    seen: dict[str, str] = {}
    for record in git('ls-tree', '-rz', ref, '--', root).split(b'\0'):
        if not record:
            continue
        header, path = record.decode().split('\t', 1)
        mode, _, oid = header.split()
        relative = path.removeprefix(root)
        validate(relative, mode)
        if not path.startswith(root):
            raise ValueError(f'Ambiguous path: {path}')
        register_path(relative, seen)
        entries[f'{name}/{relative}'] = oid
    if f'{name}/SKILL.md' not in entries:
        raise ValueError('Missing SKILL.md')
    return read_blobs(entries)


def verify(archive: Path, files: dict[str, bytes]) -> None:
    with ZipFile(archive) as source:
        if sorted(source.namelist()) != sorted(files) or any(source.read(k) != v for k, v in files.items()):
            raise ValueError('ZIP contents do not match the Git snapshot')


def pack(archive: Path, files: dict[str, bytes]) -> None:
    with ZipFile(archive, 'w') as target:
        for path, data in sorted(files.items()):
            entry = ZipInfo(path)
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            target.writestr(entry, data)
    verify(archive, files)


def installation(root: Path, name: str) -> dict[str, bytes]:
    installed: dict[str, bytes] = {}
    if root.is_symlink():
        raise ValueError('The skill directory must not be a symlink')
    for path in root.rglob('*'):
        if path.is_symlink():
            raise ValueError(f'Unexpected symlink: {path}')
        if path.is_file():
            installed[f'{name}/{path.relative_to(root).as_posix()}'] = path.read_bytes()
    return installed


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('tag')
    parser.add_argument('output', type=Path)
    parser.add_argument('--installed', type=Path)
    args = parser.parse_args()
    match = re.fullmatch(r'skills/([^/]+)/v((?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2})', args.tag)
    if not match:
        parser.error('Expected a skill tag')
    name, version = match.groups()
    files = snapshot(f'refs/tags/{args.tag}', name)
    if args.installed and installation(args.installed, name) != files:
        raise ValueError('The CLI installation does not match the Git snapshot')
    args.output.mkdir(parents=True, exist_ok=True)
    pack(args.output / f'{name}-{version}.zip', files)


if __name__ == '__main__':
    if sys.argv[1:2] == ['--check']:
        parser = argparse.ArgumentParser()
        parser.add_argument('--check', required=True)
        parser.add_argument('skills', nargs='+')
        args = parser.parse_args()
        if not re.fullmatch('[a-f0-9]{40}', args.check):
            raise ValueError('Provide a commit SHA and at least one skill name')
        with TemporaryDirectory() as output:
            archive = Path(output) / 'candidate.zip'
            for skill in args.skills:
                files = snapshot(args.check, skill)
                if skill in MIT_NOTICE_SKILLS:
                    notice = f'{skill}/LICENSE.md'
                    if files.get(notice) != b'# ' + git('show', f'{args.check}:LICENSE'):
                        raise ValueError(f'{notice} must match the root LICENSE')
                pack(archive, files)
    else:
        main()
