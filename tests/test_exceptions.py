from dddkit.exceptions import MissingDependencyError


def test_missing_dependency_error() -> None:
    message = str(MissingDependencyError('prometheus_client', 'prometheus-client', 'prometheus'))
    assert "Package 'prometheus_client'" in message
    assert "pip install 'dddkit[prometheus]'" in message
    assert 'pip install prometheus-client' in message
