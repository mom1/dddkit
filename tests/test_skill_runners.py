from __future__ import annotations

from os import environ
from pathlib import Path
from subprocess import run
from sys import executable
from textwrap import dedent

REPO = Path(__file__).resolve().parents[1]

# Verify provenance in the same interpreter that collects and runs the tests.
RUN_NESTED_PYTEST = dedent("""
    from pathlib import Path
    from sys import argv

    from dddkit import __file__ as package_file
    from dddkit.stories.story import __file__ as story_file
    from pytest import main

    expected = Path(argv[1]).resolve()
    for loaded, relative in ((package_file, '__init__.py'), (story_file, 'stories/story.py')):
        if loaded is None or Path(loaded).resolve() != expected / relative:
            raise SystemExit(f'Expected checkout import {expected / relative}, got {loaded}')
    raise SystemExit(main(argv[2:]))
""")


def test_example_contracts_use_checkout_dddkit(order_payment_project: Path) -> None:
    env = {name: environ[name] for name in ('SYSTEMROOT', 'TMPDIR', 'TEMP', 'TMP') if name in environ}
    env.update(PYTHONPATH=str(REPO / 'src'), PYTHONDONTWRITEBYTECODE='1', PYTEST_DISABLE_PLUGIN_AUTOLOAD='1')
    result = run(  # noqa: S603 - Fixed pytest arguments and the current Python interpreter.
        args=[
            executable,
            '-B',
            '-s',
            '-c',
            RUN_NESTED_PYTEST,
            str(REPO / 'src' / 'dddkit'),
            '-p',
            'no:cacheprovider',
            '-p',
            'pytest_asyncio.plugin',
            '-p',
            'pytest_mock.plugin',
            '-q',
            'tests/domain/test_bookstore.py',
            'tests/domain/test_order.py',
            'tests/contracts/test_changes.py',
            'tests/application',
            'tests/integration/test_bookstore_demo.py',
            'tests/integration/test_bookstore_flow.py',
            'tests/integration/test_bookstore_store.py',
            'tests/integration/test_functional.py',
            'tests/integration/test_local_services.py',
            'tests/integration/test_outbox.py',
            'tests/integration/test_storage.py',
        ],
        cwd=order_payment_project,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
