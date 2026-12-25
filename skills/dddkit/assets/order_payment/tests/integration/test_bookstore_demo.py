from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from runpy import run_module

import pytest


def test_loading_bookstore_does_not_run_checkout(capsys: pytest.CaptureFixture[str]) -> None:
    _ = run_module('app.__main__')
    assert capsys.readouterr().out == ''


def test_bookstore_demo(capsys: pytest.CaptureFixture[str]) -> None:
    with ThreadPoolExecutor(max_workers=1) as executor:
        _ = executor.submit(run_module, 'app.__main__', run_name='__main__').result()
    assert capsys.readouterr().out.splitlines() == [
        'Accepted: 5 requested, processing',
        'Placed: 4 reserved',
        'Picked: 3 supplied, 37.50 USD held',
        'Repeat: 5 requested, 2 in the new cart',
    ]
