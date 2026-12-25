"""Install working-tree bundles locally without changing agent configuration."""

from logging import INFO, basicConfig, info
from os import stat_result
from os.path import lexists, samestat
from pathlib import Path
from shutil import copytree
from tempfile import TemporaryDirectory, mkdtemp

NAMES = ('dddkit', 'domain-discovery')
SOURCE = Path(__file__).resolve().parent
EXAMPLE = SOURCE / 'dddkit/assets/order_payment'


def exclude(folder: str, names: list[str]) -> set[str]:
    directory = Path(folder)
    skipped: set[str] = set()
    for name in names:
        path = directory / name
        if path.is_symlink():
            raise ValueError(f'Unexpected symlink: {path}')
        if directory == EXAMPLE and name in {'.venv', '.ruff_cache'} and path.is_dir():
            skipped.add(name)
        elif name.startswith('.') or name.lower() in {'agents.md', 'changelog.md', '__pycache__', 'venv'}:
            raise ValueError(f'Unexpected bundle entry: {path}')
        elif not path.is_dir() and not (
            path.is_file() and (path.suffix in {'.md', '.py', '.feature'} or name in {'pyproject.toml', 'uv.lock'})
        ):
            raise ValueError(f'Unexpected bundle file: {path}')
    return skipped


def preflight(current: Path, agents: Path) -> list[Path]:
    if current.is_symlink() or (current.exists() and {p.name for p in current.iterdir()} != set(NAMES)):
        raise FileExistsError(current)
    missing_links: list[Path] = []
    for name in NAMES:
        link = agents / name
        if link.is_symlink():
            if link.readlink() != current / name:
                raise FileExistsError(link)
        elif link.exists() or current.exists():
            raise FileExistsError(f'Expected a managed link at {link}')
        else:
            missing_links.append(link)
        source = SOURCE / name
        if source.is_symlink() or not (source / 'SKILL.md').is_file():
            raise ValueError(f'Invalid source: {source}')
    return missing_links


def publish(candidate: Path, current: Path, original: stat_result | None) -> None:
    previous = None
    try:
        if original is not None:
            if not samestat(current.lstat(), original):
                raise FileExistsError(current)
            # The rename can take effect before Python raises KeyboardInterrupt.
            previous = Path(mkdtemp(prefix='previous-', dir=current.parent)) / 'skills'
            current.rename(previous)
            info('Previous installation: %s', previous)
        elif lexists(current):
            raise FileExistsError(current)
        candidate.rename(current)
    except (OSError, KeyboardInterrupt):
        if previous is not None and previous.is_dir() and not lexists(current):
            previous.rename(current)
        raise


def install() -> None:
    root = Path.home() / '.local/share/dddkit'
    current = root / 'skills'
    agents = Path.home() / '.agents/skills'
    original = current.lstat() if current.exists() else None
    missing_links = preflight(current, agents)
    root.mkdir(parents=True, exist_ok=True)
    agents.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=root) as staging:
        candidate = Path(staging) / 'skills'
        for name in NAMES:
            copytree(str(SOURCE / name), candidate / name, ignore=exclude)
        # If linking fails, preflight can reuse any dangling managed links on retry.
        for link in missing_links:
            link.symlink_to(current / link.name, target_is_directory=True)
        publish(candidate, current, original)
    info('Installed %s in %s', ', '.join(NAMES), current)


if __name__ == '__main__':
    basicConfig(level=INFO, format='%(message)s')
    install()
