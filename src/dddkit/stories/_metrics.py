from __future__ import annotations

from dddkit.stories.hooks import StepStatus
from dddkit.stories.story import StepExecutionInfo, StoryExecutionContext


def step_duration_ms(step: StepExecutionInfo) -> int:
    return int(step.meta.get('duration', 0) * 1000)


def story_duration_ms(context: StoryExecutionContext, step: StepExecutionInfo) -> int | None:
    if step.step_index != len(context.steps) - 1 and step.meta.get('status') != StepStatus.FAILED:
        return None
    # Round only after summing, so sub-millisecond steps still contribute.
    return int(sum(item.meta.get('duration', 0) for item in context.steps) * 1000)
