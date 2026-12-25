from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from types import SimpleNamespace as BaseState
from unittest.mock import Mock

import pytest

from dddkit.stories import I, Story
from dddkit.stories.story import Callback, HooksName


@dataclass(frozen=True, slots=True)
class SampleStory(Story):
    I.step_one
    I.step_two
    I.step_three

    @dataclass
    class State:
        steps: list[str] = field(default_factory=list)

    def step_one(self, state: State) -> None:
        state.steps.append('step_one')

    def step_two(self, state: State) -> None:
        state.steps.append('step_two')

    def step_three(self, state: State) -> None:
        state.steps.append('step_three')


@dataclass(frozen=True, slots=True)
class StoryWithError(Story):
    I.step_one
    I.step_error
    I.step_after_error

    class State(BaseState):
        step_one: bool
        continued: bool = False

    def step_one(self, state: State) -> None:
        state.step_one = True

    def step_error(self, state: State) -> None:
        raise ValueError('An error occurred')

    def step_after_error(self, state: State) -> None:
        state.continued = True


@dataclass(frozen=True, slots=True)
class AsyncStory(Story):
    I.step_one
    I.step_two

    class State(BaseState):
        step_one: bool
        step_two: bool

    async def step_one(self, state: State) -> None:
        state.step_one = True

    def step_two(self, state: State) -> None:
        state.step_two = True


@pytest.fixture
def sample_story(monkeypatch: pytest.MonkeyPatch) -> SampleStory:
    monkeypatch.setattr(SampleStory, '__step_hooks__', defaultdict[HooksName, list[Callback]](list))
    return SampleStory()


@pytest.fixture
def story_with_error(monkeypatch: pytest.MonkeyPatch) -> StoryWithError:
    monkeypatch.setattr(StoryWithError, '__step_hooks__', defaultdict[HooksName, list[Callback]](list))
    return StoryWithError()


@pytest.fixture
def async_story(monkeypatch: pytest.MonkeyPatch) -> AsyncStory:
    monkeypatch.setattr(AsyncStory, '__step_hooks__', defaultdict[HooksName, list[Callback]](list))
    return AsyncStory()


@dataclass
class HookSpy:
    before: Mock = field(default_factory=Mock)
    after: Mock = field(default_factory=Mock)
    error: Mock = field(default_factory=Mock)


@pytest.fixture
def hook_spy() -> HookSpy:
    return HookSpy()


def register_mock_hooks(story: Story) -> HookSpy:
    hooks = HookSpy()
    story.register_hook('before', hooks.before)
    story.register_hook('after', hooks.after)
    story.register_hook('error', hooks.error)
    return hooks
