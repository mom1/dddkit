from __future__ import annotations

from collections.abc import Iterator
from typing import cast

import pytest
from aioprometheus import (
    REGISTRY as AIOREGISTRY,  # pyright: ignore[reportPrivateImportUsage]
    Histogram as AIOHistogram,  # pyright: ignore[reportPrivateImportUsage]
)
from prometheus_client import REGISTRY, Histogram

from dddkit.stories import StatusTracker, StepExecutionInfo, StoryExecutionContext, inject_hooks
from dddkit.stories.aioprometheus import PrometheusMetricsHook as AIOPrometheusMetricsHook
from dddkit.stories.prometheus import PrometheusMetricsHook
from tests.stories.conftest import SampleStory, StoryWithError

STORY_METRIC = 'test_stories_executions_latency_ms'
STEP_METRIC = 'test_stories_step_executions_latency_ms'


@pytest.fixture(params=[pytest.param({}, id='name and prefix'), pytest.param({'node': 'pod1'}, id='with labels')])
def extra_labels(request: pytest.FixtureRequest) -> dict[str, str]:
    return cast(dict[str, str], request.param).copy()


def set_duration(_: StoryExecutionContext, step: StepExecutionInfo) -> None:
    step.meta['duration'] = (0.125, 0.25, 0.5)[step.step_index]


def observations(metric: str) -> list[tuple[dict[str, str], float]]:
    return [
        (sample.labels, sample.value)
        for family in REGISTRY.collect()
        if family.name == metric
        for sample in family.samples
        if sample.name == f'{metric}_count'
    ]


def assert_single_observation(metric: str, labels: dict[str, str], milliseconds: int) -> None:
    histogram = AIOREGISTRY.get(metric)
    assert isinstance(histogram, AIOHistogram)
    values = histogram.get(labels)
    assert values['count'] == 1
    assert values['sum'] == milliseconds


class TestPrometheusMetricsHook:
    @pytest.fixture
    def metrics(self, monkeypatch: pytest.MonkeyPatch) -> Iterator[dict[str, Histogram]]:
        metrics: dict[str, Histogram] = {}
        monkeypatch.setattr(PrometheusMetricsHook, '_metrics', metrics)
        yield metrics
        for collector in metrics.values():
            REGISTRY.unregister(collector)

    @pytest.fixture
    def prometheus_hook(self, metrics: dict[str, Histogram], extra_labels: dict[str, str]) -> PrometheusMetricsHook:
        return PrometheusMetricsHook(app_name='test', prefix='test_stories', labels=extra_labels.copy())

    def test_hook_initialization(
        self, prometheus_hook: PrometheusMetricsHook, metrics: dict[str, Histogram], extra_labels: dict[str, str]
    ) -> None:
        assert prometheus_hook._meta_key == 'test_stories_metrics'  # pyright: ignore[reportPrivateUsage]
        assert prometheus_hook._metric_name == STORY_METRIC  # pyright: ignore[reportPrivateUsage]
        assert set(metrics) == {STORY_METRIC, STEP_METRIC}
        story, steps = metrics[STORY_METRIC], metrics[STEP_METRIC]
        assert isinstance(story, Histogram)
        story_labels = ('service', 'story_name', 'status', *extra_labels)
        step_labels = ('service', 'story_name', 'step_name', 'status', *extra_labels)
        assert story._labelnames == story_labels  # pyright: ignore[reportPrivateUsage,reportUnknownMemberType]
        assert steps._labelnames == step_labels  # pyright: ignore[reportPrivateUsage,reportUnknownMemberType]

    def test_hook_initialization_with_same_name(
        self, prometheus_hook: PrometheusMetricsHook, metrics: dict[str, Histogram], extra_labels: dict[str, str]
    ) -> None:
        story, steps = metrics[STORY_METRIC], metrics[STEP_METRIC]

        second = PrometheusMetricsHook(app_name='test', prefix='test_stories', labels=extra_labels.copy())

        assert second is not prometheus_hook
        assert len(metrics) == 2
        assert metrics[STORY_METRIC] is story
        assert metrics[STEP_METRIC] is steps

    def test_hook(
        self, sample_story: SampleStory, prometheus_hook: PrometheusMetricsHook, extra_labels: dict[str, str]
    ) -> None:
        sample_story.register_hook('after', set_duration)
        sample_story.register_hook('after', prometheus_hook.after)
        sample_story(sample_story.State())

        labels = {'service': 'test', 'story_name': 'SampleStory', 'status': '', **extra_labels}
        counts = observations(STEP_METRIC)
        assert counts == [({**labels, 'step_name': name}, 1) for name in ('step_one', 'step_two', 'step_three')]
        assert observations(STORY_METRIC) == [(labels, 1)]
        assert REGISTRY.get_sample_value(f'{STORY_METRIC}_sum', labels) == 875
        for name, duration in [('step_one', 125), ('step_two', 250), ('step_three', 500)]:
            assert REGISTRY.get_sample_value(f'{STEP_METRIC}_sum', {**labels, 'step_name': name}) == duration

    def test_early_failure_records_failed_step_and_total_once(
        self, story_with_error: StoryWithError, prometheus_hook: PrometheusMetricsHook, extra_labels: dict[str, str]
    ) -> None:
        story_with_error.register_hook('after', set_duration)
        inject_hooks(StoryWithError, [StatusTracker(), prometheus_hook])

        with pytest.raises(ValueError, match='An error occurred'):
            story_with_error(story_with_error.State())

        labels = {'service': 'test', 'story_name': 'StoryWithError', 'status': '✗', **extra_labels}
        failed = {**labels, 'step_name': 'step_error'}
        assert REGISTRY.get_sample_value(f'{STEP_METRIC}_count', failed) == 1
        assert REGISTRY.get_sample_value(f'{STEP_METRIC}_sum', failed) == 250
        assert observations(STORY_METRIC) == [(labels, 1)]
        assert REGISTRY.get_sample_value(f'{STORY_METRIC}_sum', labels) == 375


class TestAIOPrometheusMetricsHook:
    @pytest.fixture
    def metrics(self, monkeypatch: pytest.MonkeyPatch) -> Iterator[dict[str, AIOHistogram]]:
        metrics: dict[str, AIOHistogram] = {}
        monkeypatch.setattr(AIOPrometheusMetricsHook, '_metrics', metrics)
        yield metrics
        for name in metrics:
            AIOREGISTRY.deregister(name)

    @pytest.fixture
    def prometheus_hook(
        self, metrics: dict[str, AIOHistogram], extra_labels: dict[str, str]
    ) -> AIOPrometheusMetricsHook:
        return AIOPrometheusMetricsHook(app_name='test', prefix='test_stories', labels=extra_labels.copy())

    def test_hook_initialization(
        self, prometheus_hook: AIOPrometheusMetricsHook, metrics: dict[str, AIOHistogram], extra_labels: dict[str, str]
    ) -> None:
        assert prometheus_hook._meta_key == 'test_stories_metrics'  # pyright: ignore[reportPrivateUsage]
        assert prometheus_hook._metric_name == STORY_METRIC  # pyright: ignore[reportPrivateUsage]
        assert set(metrics) == {STORY_METRIC, STEP_METRIC}
        story, steps = metrics[STORY_METRIC], metrics[STEP_METRIC]
        assert isinstance(story, AIOHistogram)
        expected = {'service': 'test', **extra_labels}
        assert story.const_labels == expected  # pyright: ignore[reportUnknownMemberType]
        assert steps.const_labels == expected  # pyright: ignore[reportUnknownMemberType]

    def test_hook_initialization_with_same_name(
        self, prometheus_hook: AIOPrometheusMetricsHook, metrics: dict[str, AIOHistogram], extra_labels: dict[str, str]
    ) -> None:
        story, steps = metrics[STORY_METRIC], metrics[STEP_METRIC]

        second = AIOPrometheusMetricsHook(app_name='test', prefix='test_stories', labels=extra_labels.copy())

        assert second is not prometheus_hook
        assert len(metrics) == 2
        assert metrics[STORY_METRIC] is story
        assert metrics[STEP_METRIC] is steps

    def test_records_each_step_and_total_once(
        self, sample_story: SampleStory, prometheus_hook: AIOPrometheusMetricsHook
    ) -> None:
        sample_story.register_hook('after', set_duration)
        sample_story.register_hook('after', prometheus_hook.after)

        sample_story(sample_story.State())

        labels = {'story_name': 'SampleStory', 'status': ''}
        assert_single_observation(STORY_METRIC, labels, 875)
        for name, duration in [('step_one', 125), ('step_two', 250), ('step_three', 500)]:
            step_labels = {**labels, 'step_name': name}
            assert_single_observation(STEP_METRIC, step_labels, duration)

    def test_early_failure_records_failed_step_and_total_once(
        self, story_with_error: StoryWithError, prometheus_hook: AIOPrometheusMetricsHook
    ) -> None:
        story_with_error.register_hook('after', set_duration)
        inject_hooks(StoryWithError, [StatusTracker(), prometheus_hook])

        with pytest.raises(ValueError, match='An error occurred'):
            story_with_error(story_with_error.State())

        labels = {'story_name': 'StoryWithError', 'status': '✗'}
        assert_single_observation(STEP_METRIC, {**labels, 'step_name': 'step_error'}, 250)
        assert_single_observation(STORY_METRIC, labels, 375)
