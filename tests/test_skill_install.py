from __future__ import annotations

from pathlib import Path
from runpy import run_path
from shutil import copyfile
from typing import TYPE_CHECKING, cast

import pytest

if TYPE_CHECKING:
    from collections.abc import Callable

SCRIPT = Path(__file__).resolve().parents[1] / 'skills' / 'install.py'
BUNDLES = ('dddkit', 'domain-discovery')


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    directory = tmp_path / 'home'
    directory.mkdir()
    monkeypatch.setenv('HOME', str(directory))
    return directory


@pytest.fixture
def install(tmp_path: Path, home: Path) -> Callable[[], None]:
    source = tmp_path / 'checkout' / 'skills'
    for name in BUNDLES:
        bundle = source / name
        bundle.mkdir(parents=True)
        (bundle / 'SKILL.md').write_text(f'# {name}\n', encoding='utf-8')
    script = copyfile(SCRIPT, source / 'install.py')
    return cast('Callable[[], None]', run_path(str(script))['install'])


def test_first_install_can_retry_after_link_creation_fails(
    install: Callable[[], None], home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    current = home / '.local/share/dddkit/skills'
    agents = home / '.agents/skills'
    symlink_to = Path.symlink_to

    def fail_second_link(link: Path, target: Path, *, target_is_directory: bool) -> None:
        if link == agents / 'domain-discovery':
            raise PermissionError('cannot create second agent link')
        symlink_to(link, target, target_is_directory=target_is_directory)

    with monkeypatch.context() as failure:
        failure.setattr(Path, 'symlink_to', fail_second_link)
        with pytest.raises(PermissionError, match='cannot create second agent link'):
            install()
    published_after_failure = current.exists()

    install()

    assert not published_after_failure
    assert not list(current.parent.glob('previous-*'))
    for name in BUNDLES:
        link = agents / name
        assert link.readlink() == current / name
        assert (link / 'SKILL.md').read_text(encoding='utf-8') == f'# {name}\n'


def test_first_install_does_not_replace_a_concurrent_directory(
    install: Callable[[], None], home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    current = home / '.local/share/dddkit/skills'
    symlink_to = Path.symlink_to

    def create_directory_during_install(link: Path, target: Path, *, target_is_directory: bool) -> None:
        symlink_to(link, target, target_is_directory=target_is_directory)
        if link.name == 'domain-discovery':
            current.mkdir()
            (current / 'manual.md').write_text('local', encoding='utf-8')

    monkeypatch.setattr(Path, 'symlink_to', create_directory_during_install)
    with pytest.raises(FileExistsError):
        install()

    assert (current / 'manual.md').read_text(encoding='utf-8') == 'local'
    assert not list(current.parent.glob('previous-*'))


def test_install_refuses_foreign_agent_link(install: Callable[[], None], home: Path) -> None:
    agents = home / '.agents/skills'
    agents.mkdir(parents=True)
    foreign = home / 'manual-skill'
    foreign.mkdir()
    (foreign / 'SKILL.md').write_text('# Manual skill\n', encoding='utf-8')
    conflict = agents / 'domain-discovery'
    conflict.symlink_to(foreign, target_is_directory=True)

    with pytest.raises(FileExistsError, match='domain-discovery'):
        install()

    assert set(agents.iterdir()) == {conflict}
    assert conflict.readlink() == foreign
    assert (conflict / 'SKILL.md').read_text(encoding='utf-8') == '# Manual skill\n'
    assert not (home / '.local/share/dddkit/skills').exists()


def test_existing_snapshot_with_missing_link_is_not_replaced(install: Callable[[], None], home: Path) -> None:
    install()
    current = home / '.local/share/dddkit/skills'
    customized = current / 'dddkit/SKILL.md'
    customized.write_text('# Local edits\n', encoding='utf-8')
    missing = home / '.agents/skills/domain-discovery'
    missing.unlink()

    with pytest.raises(FileExistsError, match='Expected a managed link'):
        install()

    assert customized.read_text(encoding='utf-8') == '# Local edits\n'
    assert not missing.is_symlink()
    assert not list(current.parent.glob('previous-*'))


def test_refresh_preserves_previous_snapshot(install: Callable[[], None], home: Path) -> None:
    install()
    current = home / '.local/share/dddkit/skills'
    (current / 'dddkit/SKILL.md').write_text('# Local edits\n', encoding='utf-8')

    install()

    (previous,) = current.parent.glob('previous-*/skills')
    assert (previous / 'dddkit/SKILL.md').read_text(encoding='utf-8') == '# Local edits\n'
    assert (home / '.agents/skills/dddkit/SKILL.md').read_text(encoding='utf-8') == '# dddkit\n'


@pytest.mark.parametrize(
    ('during_backup', 'after_rename', 'published'),
    [
        pytest.param(True, False, False, id='before-backup'),
        pytest.param(True, True, False, id='after-backup-rename'),
        pytest.param(False, False, False, id='before-publish'),
        pytest.param(False, True, True, id='after-publish-rename'),
    ],
)
def test_interrupted_refresh_keeps_a_working_snapshot(
    *,
    install: Callable[[], None],
    home: Path,
    monkeypatch: pytest.MonkeyPatch,
    during_backup: bool,
    after_rename: bool,
    published: bool,
) -> None:
    install()
    current = home / '.local/share/dddkit/skills'
    agents = home / '.agents/skills'
    (current / 'dddkit/SKILL.md').write_text('# Local edits\n', encoding='utf-8')
    original = current.stat().st_ino
    rename = Path.rename
    pending = True

    def interrupt_rename(source: Path, target: Path) -> Path:
        nonlocal pending
        if pending and (source if during_backup else target) == current:
            pending = False
            if after_rename:
                rename(source, target)
            raise KeyboardInterrupt('interrupted refresh')
        return rename(source, target)

    monkeypatch.setattr(Path, 'rename', interrupt_rename)
    with pytest.raises(KeyboardInterrupt, match='interrupted refresh'):
        install()

    assert (agents / 'domain-discovery/SKILL.md').read_text(encoding='utf-8') == '# domain-discovery\n'
    dddkit = agents / 'dddkit/SKILL.md'
    backups = list(current.parent.glob('previous-*/skills'))
    if published:
        (previous,) = backups
        assert previous.stat().st_ino == original
        assert (previous / 'dddkit/SKILL.md').read_text(encoding='utf-8') == '# Local edits\n'
        assert dddkit.read_text(encoding='utf-8') == '# dddkit\n'
    else:
        assert not backups
        assert current.stat().st_ino == original
        assert dddkit.read_text(encoding='utf-8') == '# Local edits\n'


def test_failed_publish_does_not_replace_a_directory_that_appeared_at_current(
    install: Callable[[], None], home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    install()
    current = home / '.local/share/dddkit/skills'
    (current / 'dddkit/SKILL.md').write_text('# Local edits\n', encoding='utf-8')
    rename = Path.rename

    def fail_publish(source: Path, target: Path) -> Path:
        if target == current and not current.exists():
            current.mkdir()
            raise PermissionError('publish failed')
        return rename(source, target)

    monkeypatch.setattr(Path, 'rename', fail_publish)
    with pytest.raises(PermissionError, match='publish failed'):
        install()

    assert not list(current.iterdir())
    (previous,) = current.parent.glob('previous-*/skills')
    assert (previous / 'dddkit/SKILL.md').read_text(encoding='utf-8') == '# Local edits\n'
