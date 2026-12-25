from __future__ import annotations

from pathlib import Path
from shutil import copytree, ignore_patterns

import pytest


@pytest.fixture(scope='session')
def order_payment_project(tmp_path_factory: pytest.TempPathFactory) -> Path:
    source = Path(__file__).resolve().parents[1] / 'skills' / 'dddkit' / 'assets' / 'order_payment'
    return copytree(
        source,
        tmp_path_factory.mktemp('skill') / 'order_payment',
        ignore=ignore_patterns('.*', '__pycache__', '*.pyc'),
    )
