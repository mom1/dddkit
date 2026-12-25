from __future__ import annotations

from unittest.mock import Mock

import pytest
from pytest_mock import MockerFixture

from dddkit.stories import ExecutionTimeTracker, LoggingHook, StatusTracker, StepExecutionInfo, StoryExecutionContext
from dddkit.stories.hooks import StepStatus, inject_hooks
from tests.stories.conftest import HookSpy, SampleStory, StoryWithError


@pytest.fixture
def step_clock(mocker: MockerFixture) -> None:
    clock = mocker.patch('dddkit.stories.hooks.time')
    clock.perf_counter.side_effect = [10.0, 10.125, 11.0, 11.25, 12.0, 12.5]


def record_steps(
    story: SampleStory | StoryWithError, tracker: ExecutionTimeTracker | StatusTracker
) -> list[StepExecutionInfo]:
    recorded: list[StepExecutionInfo] = []

    def record(_: StoryExecutionContext, step: StepExecutionInfo) -> None:
        recorded.append(step)

    inject_hooks(type(story), [tracker])
    story.register_hook('after', record)
    return recorded


@pytest.fixture
def timed_steps(sample_story: SampleStory, step_clock: None) -> list[StepExecutionInfo]:
    return record_steps(sample_story, ExecutionTimeTracker())


def test_execution_time_is_measured_per_step(sample_story: SampleStory, timed_steps: list[StepExecutionInfo]) -> None:
    sample_story(sample_story.State())

    assert [step.meta['duration'] for step in timed_steps] == [0.125, 0.25, 0.5]


@pytest.fixture
def failure_durations(story_with_error: StoryWithError, step_clock: None) -> list[float]:
    recorded: list[float] = []

    def record(_: StoryExecutionContext, step: StepExecutionInfo) -> None:
        if step.error is not None:
            recorded.append(step.meta['duration'])

    inject_hooks(type(story_with_error), [ExecutionTimeTracker()])
    story_with_error.register_hook('error', record)
    story_with_error.register_hook('after', record)
    return recorded


def test_failed_step_keeps_the_duration_measured_at_failure(
    story_with_error: StoryWithError, failure_durations: list[float]
) -> None:
    with pytest.raises(ValueError, match='An error occurred'):
        story_with_error(story_with_error.State())

    at_failure, after_cleanup = failure_durations
    assert at_failure == after_cleanup == 0.25


def test_duration_uses_three_decimal_places(sample_story: SampleStory, timed_steps: list[StepExecutionInfo]) -> None:
    sample_story(sample_story.State())

    assert list(map(str, timed_steps)) == [
        '    I.step_one [0.125s]',
        '    I.step_two [0.250s]',
        '    I.step_three [0.500s]',
    ]


@pytest.fixture
def status_steps(sample_story: SampleStory) -> list[StepExecutionInfo]:
    return record_steps(sample_story, StatusTracker())


def test_when_story_executes_successfully_then_all_steps_marked_completed(
    sample_story: SampleStory, status_steps: list[StepExecutionInfo]
) -> None:
    sample_story(sample_story.State())

    assert [step.meta['status'] for step in status_steps] == [StepStatus.COMPLETED] * 3


def test_given_error_in_step_when_story_executes_then_failed_step_marked_failed(
    story_with_error: StoryWithError,
) -> None:
    steps = record_steps(story_with_error, StatusTracker())

    with pytest.raises(ValueError, match='An error occurred'):
        story_with_error(story_with_error.State())

    assert [(step.step_name, step.meta['status']) for step in steps] == [
        ('step_one', StepStatus.COMPLETED),
        ('step_error', StepStatus.FAILED),
    ]


def test_when_step_template_customized_then_shows_status_in_output(
    sample_story: SampleStory, status_steps: list[StepExecutionInfo]
) -> None:
    sample_story(sample_story.State())

    assert list(map(str, status_steps)) == ['    ✓I.step_one', '    ✓I.step_two', '    ✓I.step_three']


def test_when_story_executes_then_debug_log_contains_context(
    sample_story: SampleStory, caplog: pytest.LogCaptureFixture
) -> None:
    inject_hooks(type(sample_story), [LoggingHook()])

    with caplog.at_level('DEBUG'):
        sample_story(sample_story.State())

    assert any(r.levelname == 'DEBUG' and 'SampleStory:' in r.message for r in caplog.records)


def test_given_error_in_step_when_story_executes_then_error_log_contains_error(
    story_with_error: StoryWithError, caplog: pytest.LogCaptureFixture
) -> None:
    inject_hooks(type(story_with_error), [LoggingHook()])

    with caplog.at_level('ERROR'), pytest.raises(ValueError, match='An error occurred') as error:
        story_with_error(story_with_error.State())

    assert any(r.levelname == 'ERROR' and r.exc_info and r.exc_info[1] is error.value for r in caplog.records)


def test_when_inject_hooks_called_then_default_hooks_registered(
    sample_story: SampleStory,
) -> None:
    """inject_hooks registers ExecutionTimeTracker, StatusTracker, and LoggingHook."""
    assert not type(sample_story).__step_hooks__

    inject_hooks(type(sample_story))

    assert len(sample_story.__step_hooks__['before']) == 3
    assert len(sample_story.__step_hooks__['after']) == 3
    assert len(sample_story.__step_hooks__['error']) == 3

    state = sample_story.State()
    sample_story(state)

    assert state.steps == ['step_one', 'step_two', 'step_three']


def test_when_inject_hooks_with_custom_hooks_then_only_custom_hooks_registered(
    sample_story: SampleStory, hook_spy: HookSpy
) -> None:
    """inject_hooks with custom hooks list registers only provided hooks."""
    assert not type(sample_story).__step_hooks__

    inject_hooks(type(sample_story), hooks=[hook_spy])

    assert len(sample_story.__step_hooks__['before']) == 1
    assert len(sample_story.__step_hooks__['after']) == 1
    assert len(sample_story.__step_hooks__['error']) == 1

    state = sample_story.State()
    sample_story(state)

    assert hook_spy.before.call_count == 3
    assert hook_spy.after.call_count == 3
    hook_spy.error.assert_not_called()


def test_given_error_scenario_when_inject_hooks_then_error_hook_called(
    story_with_error: StoryWithError, hook_spy: HookSpy
) -> None:
    """inject_hooks with custom hook calls error handler on exception."""
    assert not type(story_with_error).__step_hooks__

    inject_hooks(type(story_with_error), hooks=[hook_spy])

    state = story_with_error.State(step_one=False)
    with pytest.raises(ValueError, match='An error occurred'):
        story_with_error(state)

    hook_spy.error.assert_called_once()
    assert state.step_one


def test_given_partial_hook_methods_when_inject_hooks_then_only_available_methods_registered(
    sample_story: SampleStory,
) -> None:
    """inject_hooks works with hooks that only implement some methods."""
    assert not type(sample_story).__step_hooks__

    partial_hook = Mock(spec_set=['before'])
    inject_hooks(type(sample_story), hooks=[partial_hook])

    assert len(sample_story.__step_hooks__['before']) == 1
    assert len(sample_story.__step_hooks__['after']) == 0
    assert len(sample_story.__step_hooks__['error']) == 0

    state = sample_story.State()
    sample_story(state)

    assert partial_hook.before.call_count == 3
    assert state.steps == ['step_one', 'step_two', 'step_three']
