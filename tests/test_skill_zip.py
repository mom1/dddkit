from __future__ import annotations

from pathlib import Path
from runpy import run_path
from unittest.mock import patch
from zipfile import ZipFile

import pytest

SCRIPT = Path(__file__).parents[1] / '.github/publishing/bundle.py'


@pytest.mark.parametrize(
    'bad',
    [
        '../file',
        'assets/AGENTS.md',
        'CHANGELOG.md',
        '.venv/bin/python',
        '__pycache__/x.pyc',
        '.env.local',
        'assets/.env.local',
        'assets/.private/notes.txt',
    ],
)
def test_invalid_entry_rejects_bundle(bad: str) -> None:
    assert SCRIPT.is_file()
    with pytest.raises(ValueError, match='Invalid path or mode'):
        run_path(str(SCRIPT))['validate'](bad, '100644')


def test_link_rejects_bundle() -> None:
    with pytest.raises(ValueError, match='Invalid path or mode'):
        run_path(str(SCRIPT))['validate']('references/link', '120000')


@pytest.mark.parametrize('paths', [('Foo', 'foo/bar'), ('foo/bar', 'Foo'), ('Foo/a', 'foo/b')])
def test_ambiguous_directory_rejects_bundle(paths: tuple[str, str]) -> None:
    tree = b''.join(f'100644 blob abcd\tskills/a/{path}\0'.encode() for path in ('SKILL.md', *paths))
    with patch('subprocess.check_output', return_value=tree), pytest.raises(ValueError, match='Ambiguous path'):
        run_path(str(SCRIPT))['snapshot']('HEAD', 'a')


def test_zip_is_reproducible_and_missing_file_is_rejected(tmp_path: Path) -> None:
    bundle = run_path(str(SCRIPT))
    files = {'a/SKILL.md': b'manifest', 'a/assets/file': b'\x00\xff'}
    archive = tmp_path / 'a.zip'
    bundle['pack'](archive, files)
    original = archive.read_bytes()
    bundle['pack'](archive, dict(reversed(files.items())))
    assert archive.read_bytes() == original
    with ZipFile(archive, 'w') as incomplete:
        incomplete.writestr('a/SKILL.md', b'manifest')
    with pytest.raises(ValueError, match='ZIP'):
        bundle['verify'](archive, files)
