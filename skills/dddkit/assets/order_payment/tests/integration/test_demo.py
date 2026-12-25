from __future__ import annotations

from runpy import run_module

import pytest


def test_loading_the_module_does_not_run_the_demo(capsys: pytest.CaptureFixture[str]) -> None:
    _ = run_module('alternatives.draft')
    assert capsys.readouterr().out == ''


def test_demo_reports_confirmation_and_rejection(capsys: pytest.CaptureFixture[str]) -> None:
    _ = run_module('alternatives.draft', run_name='__main__')
    assert capsys.readouterr().out.splitlines() == [
        'Confirmed order-1: 125.50 USD',
        'Rejected: Cannot confirm an empty order: order-2',
    ]
