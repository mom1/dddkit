# DDDKit

<div align="center">
    <picture>
      <img src="https://raw.githubusercontent.com/mom1/dddkit/main/static/kid_ddd.png"
        alt="DDDKit" style="width: 50%; height: auto;" />
    </picture>
</div>

[![PyPI](https://img.shields.io/pypi/v/dddkit.svg)](https://pypi.org/project/dddkit/)
[![Python Version](https://img.shields.io/pypi/pyversions/dddkit.svg)](https://pypi.org/project/dddkit/)
![PyPI - Downloads](https://img.shields.io/pypi/dm/dddkit.svg?label=pip%20installs&logo=python)

[![Gitmoji](https://img.shields.io/badge/gitmoji-%20😜%20😍-FFDD67.svg)](https://gitmoji.dev)
[![Ruff](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/ruff/main/assets/badge/v2.json)](https://docs.astral.sh/ruff/)
[![UV](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/uv/main/assets/badge/v0.json)](https://docs.astral.sh/uv/)

![GitHub issues](https://img.shields.io/github/issues/mom1/dddkit.svg)
![GitHub stars](https://img.shields.io/github/stars/mom1/dddkit.svg)
![GitHub Release Date](https://img.shields.io/github/release-date/mom1/dddkit.svg)
![GitHub commits since latest release](https://img.shields.io/github/commits-since/mom1/dddkit/latest.svg)
![GitHub last commit](https://img.shields.io/github/last-commit/mom1/dddkit.svg)
[![GitHub license](https://img.shields.io/github/license/mom1/dddkit)](https://github.com/mom1/dddkit/blob/master/LICENSE)

Kit for using DDD (Domain-Driven Design) tactical patterns in Python.

## Table of Contents

- [Overview](#overview)
- [Features](#features)
- [Installation](#installation)
  - [Prerequisites](#prerequisites)
  - [Installing dddkit](#installing-dddkit)
  - [For Development](#for-development)
- [Agent Skill](#agent-skill)
- [Usage](#usage)
  - [Basic Usage](#basic-usage)
    - [Using dataclasses implementation](#using-dataclasses-implementation)
    - [Using pydantic implementation](#using-pydantic-implementation)
  - [Aggregate Events](#aggregate-events)
  - [Event Handling](#event-handling)
  - [Stories](#stories)
    - [Basic Story Usage](#basic-story-usage)
    - [Stories with Async Operations](#stories-with-async-operations)
    - [Typed Story runners](#typed-story-runners)
    - [Stories with Hooks](#stories-with-hooks)
- [Prometheus Integration](#prometheus-integration)
  - [Available Hook Classes](#available-hook-classes)
  - [Installation](#installation-1)
  - [Standard Prometheus Hook](#standard-prometheus-hook)
  - [AIOPrometheus Hook](#aioprometheus-hook)
  - [Common Metrics Exposed](#common-metrics-exposed)
  - [Key Differences](#key-differences)
  - [Grafana Dashboards](#grafana-dashboards)
- [Project Structure](#project-structure)
- [Contributing](#contributing)
  - [Development Commands](#development-commands)
- [License](#license)
- [Development Status](#development-status)

## Overview

`dddkit` is a Python library designed to facilitate the implementation of Domain-Driven Design tactical patterns. It
provides base classes and utilities for common DDD concepts such as Aggregates, Entities, Value Objects, Domain Events,
and Repositories.

The library offers both `dataclasses` and `pydantic` implementations of DDD patterns to accommodate different project
needs and preferences.

## Features

- **Aggregate**: Base class for DDD aggregates with event handling capabilities
- **Entity**: Base class for entities with identity
- **ValueObject**: Base class for value objects without identity
- **Domain Events**: Support for domain event creation and handling
- **Event Brokers**: Synchronous and asynchronous event brokers for event processing
- **Repositories**: Base repository pattern implementation
- **Changes Handler**: Mechanism to handle aggregate changes and events
- **Stories**: A pattern for defining and executing sequential business operations with hooks and execution tracking

## Installation

### Prerequisites

This project uses [uv](https://docs.astral.sh/uv/) for Python and dependency management. Install it first:

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
```

Or with [brew](https://brew.sh/) on macOS:

```bash
brew install uv
```

### Installing dddkit

Install with uv from PyPI:

```bash
uv pip install dddkit
```

Or with pip:

```bash
pip install dddkit
```

### For Development

To set up the development environment:

```bash
# Clone the repository
git clone https://github.com/mom1/dddkit.git

# Navigate to the project directory
cd dddkit

# Install dependencies
make install
```

## Agent Skill

Use the [DDDKit agent skill](skills/README.md) with Claude Code, Codex, or Hermes to design and implement
tactical DDD models and business processes. The same portable skill covers aggregate boundaries, invariants,
repositories, domain events, and Stories, with executable dataclasses and Pydantic examples.

Install the skill separately from the Python library. Once the skill is on `main`, use
`npx skills@1.11.0 add mom1/dddkit -s dddkit --project` for the current source, which can be ahead of a release.
See [installation and updates](skills/README.md#choose-a-version) for a pinned tag or a ZIP without Node.js,
and [release guidance](skills/README.md#release-and-recovery) for maintainers.

## Usage

### Basic Usage

The library provides two implementations of DDD patterns:

1. **dataclasses**: Using Python's built-in `dataclasses`
2. **pydantic**: Using the `pydantic` library (optional dependency)

#### Using dataclasses implementation

```python
from __future__ import annotations

from dataclasses import dataclass, field
from typing import NewType

from dddkit.dataclasses import Aggregate, AggregateEvent, Repository, ValueObject

ProductId = NewType('ProductId', int)
BasketId = NewType('BasketId', int)


@dataclass(frozen=True, kw_only=True)
class BasketItem(ValueObject):
    product_id: ProductId
    quantity: int

    def __post_init__(self) -> None:
        if self.quantity < 1:
            raise ValueError('Quantity must be positive')


@dataclass(kw_only=True)
class Basket(Aggregate):
    basket_id: BasketId
    items: dict[ProductId, BasketItem] = field(default_factory=dict)

    @dataclass(frozen=True, kw_only=True)
    class Created(AggregateEvent):
        basket_id: BasketId

    @dataclass(frozen=True, kw_only=True)
    class ItemAdded(AggregateEvent):
        item: BasketItem

    @dataclass(frozen=True, kw_only=True)
    class QuantityChanged(AggregateEvent):
        item: BasketItem

    @dataclass(frozen=True, kw_only=True)
    class CheckoutBasket(AggregateEvent):
        basket_id: BasketId

    @classmethod
    def new(cls, basket_id: BasketId) -> Basket:
        basket = cls(basket_id=basket_id)
        basket.add_event(cls.Created(basket_id=basket_id))
        return basket

    def add_item(self, item: BasketItem) -> None:
        if item.product_id in self.items:
            raise ValueError('Item already in the basket')
        self.items[item.product_id] = item
        self.add_event(self.ItemAdded(item=item))

    def change_quantity(self, product_id: ProductId, quantity: int) -> None:
        if self.items[product_id].quantity == quantity:
            return
        item = BasketItem(product_id=product_id, quantity=quantity)
        self.items[product_id] = item
        self.add_event(self.QuantityChanged(item=item))

    def checkout(self) -> None:
        self.add_event(self.CheckoutBasket(basket_id=self.basket_id))


class BasketRepository(Repository[Basket, BasketId]):
    """Repository for baskets."""


basket = Basket.new(BasketId(1))
product_id = ProductId(42)
basket.add_item(BasketItem(product_id=product_id, quantity=1))
basket.change_quantity(product_id, 2)
basket.checkout()
```

#### Using pydantic implementation

First install the optional pydantic dependency:

```bash
uv pip install dddkit[pydantic]
```

```python
from __future__ import annotations

from typing import NewType

from pydantic import Field

from dddkit.pydantic import Aggregate, AggregateEvent, Repository, ValueObject

ProductId = NewType('ProductId', int)
BasketId = NewType('BasketId', int)


class BasketItem(ValueObject):
    product_id: ProductId
    quantity: int = Field(gt=0)


class Basket(Aggregate):
    basket_id: BasketId
    items: dict[ProductId, BasketItem] = Field(default_factory=dict)

    class Created(AggregateEvent):
        basket_id: BasketId

    class ItemAdded(AggregateEvent):
        item: BasketItem

    class QuantityChanged(AggregateEvent):
        item: BasketItem

    class CheckoutBasket(AggregateEvent):
        basket_id: BasketId

    @classmethod
    def new(cls, basket_id: BasketId) -> Basket:
        basket = cls(basket_id=basket_id)
        basket.add_event(cls.Created(basket_id=basket_id))
        return basket

    def add_item(self, item: BasketItem) -> None:
        if item.product_id in self.items:
            raise ValueError('Item already in the basket')
        self.items[item.product_id] = item
        self.add_event(self.ItemAdded(item=item))

    def change_quantity(self, product_id: ProductId, quantity: int) -> None:
        if self.items[product_id].quantity == quantity:
            return
        item = BasketItem(product_id=product_id, quantity=quantity)
        self.items[product_id] = item
        self.add_event(self.QuantityChanged(item=item))

    def checkout(self) -> None:
        self.add_event(self.CheckoutBasket(basket_id=self.basket_id))


class BasketRepository(Repository[Basket, BasketId]):
    """Repository for baskets."""


basket = Basket.new(BasketId(1))
product_id = ProductId(42)
basket.add_item(BasketItem(product_id=product_id, quantity=1))
basket.change_quantity(product_id, 2)
basket.checkout()
```

### Aggregate Events

Both examples record `Created`, `ItemAdded`, and `QuantityChanged` for actual state changes. Setting the same
quantity again records nothing. Item events carry immutable `BasketItem` snapshots, so later changes do not
rewrite earlier events.

`checkout()` records `CheckoutBasket` without changing the basket's fields. A changes handler can turn this request
into a domain event, and an outbound adapter can translate it into an integration event. Neither means checkout
has completed. Handle the request even when there are no basket fields to save.

### Event Handling

```python
from dddkit.dataclasses import EventBroker

handle_event = EventBroker()


# sync

@handle_event.instance(ProductCreated)
def _(event: ProductCreated):
  # Handle the event
  print(f"Product {event.name} created with ID {event.product_id}")


product_event = ProductCreated(product_id=ProductId("123"), name="Test Product")


def context():
  handle_event(product_event)


# Or async

@handle_event.instance(ProductCreated)
async def _(event: ProductCreated):
  # Handle the event
  print(f"Product {event.name} created with ID {event.product_id}")


async def context():
  await handle_event(product_event)
```

`await broker.async_publish(event)` awaits handler results, including those from instances with an async `__call__`.
`broker.publish(event)` raises `TypeError` if a handler returns an awaitable. Earlier effects are not rolled back.

> **Note**: Async event handlers are executed sequentially by default.
> To enable parallel execution, create EventBroker with `parallel=True`:

```python
# Sequential (default, backward compatible)
broker = EventBroker()
await handle_event(product_event)

# Parallel
broker = EventBroker(parallel=True)
await handle_event(product_event)
```

### Stories

Stories provide a pattern for defining sequential business operations with optional hooks for execution tracking,
logging, and timing.

> **Note**: The stories implementation in DDDKit was inspired by and uses parts of the work
> from [proofit404/stories](https://github.com/proofit404/stories).

#### Basic Story Usage

Import `I` directly from `dddkit.stories`. Each Story gets its own step recorder. Write `I.add_item` without
parentheses: the declaration records a name, not a call. Type checkers can flag `I.add_item()` but cannot verify
that the Story defines a method with the recorded name.

```python
from dataclasses import dataclass
from dddkit.stories import I, Story
from types import SimpleNamespace


@dataclass(frozen=True, slots=True)
class ShoppingCartStory(Story):
  # Define the steps in the story
  I.add_item
  I.apply_discount
  I.calculate_total

  class State(SimpleNamespace):
    items: list = []
    discount: float = 0.0
    total: float = 0.0

  def add_item(self, state: State):
    state.items.append({"name": "Product A", "price": 10.0})

  def apply_discount(self, state: State):
    if len(state.items) > 1:
      state.discount = 0.1  # 10% discount

  def calculate_total(self, state: State):
    subtotal = sum(item["price"] for item in state.items)
    state.total = subtotal * (1 - state.discount)


# Execute the story
story = ShoppingCartStory()
state = story.State()
story(state)

print(f"Items: {state.items}")
print(f"Discount: {state.discount}")
print(f"Total: {state.total}")
```

#### Stories with Async Operations

Stories support both synchronous and asynchronous operations:

```python
import asyncio
from dataclasses import dataclass
from dddkit.stories import I, Story
from types import SimpleNamespace


@dataclass(frozen=True, slots=True)
class AsyncProcessingStory(Story):
  I.fetch_data
  I.process_data
  I.save_result

  class State(SimpleNamespace):
    raw_data: str = ""
    processed_data: str = ""
    saved: bool = False

  async def fetch_data(self, state: State):
    # Simulate async data fetching
    await asyncio.sleep(0.1)
    state.raw_data = "some raw data"

  def process_data(self, state: State):
    state.processed_data = state.raw_data.upper()

  async def save_result(self, state: State):
    # Simulate async saving
    await asyncio.sleep(0.05)
    state.saved = True


# Execute the async story
async def run_async_story():
  story = AsyncProcessingStory()
  state = story.State()
  await story(state)
  return state

# asyncio.run(run_async_story())
```

#### Typed Story runners

Inject a runner when the caller needs the result of a process without managing its intermediate state.
Each call constructs a fresh `Story.State`, executes the story with its usual steps and hooks, then reads
`state.result` on success. Direct `story(state)` calls are unchanged.

```python
from dataclasses import dataclass, field

from dddkit.stories import Call, I, Input, Output, Result, Story


class QuoteOrder(Story):
    I.check_quantity
    I.calculate_total

    @dataclass(kw_only=True, slots=True)
    class State(Output[int]):
        quantity: Input[int]
        unit_price_cents: Input[int]
        total_cents: Result[int] = field(init=False)

    def check_quantity(self, state: State) -> None:
        if state.quantity < 1:
            raise ValueError('Quantity must be positive')

    def calculate_total(self, state: State) -> None:
        state.total_cents = state.quantity * state.unit_price_cents


quote: Call[QuoteOrder] = Call(QuoteOrder())
assert quote(quantity=2, unit_price_cents=450) == 900
```

- `Call(story)` rejects async methods, steps with an async `__call__` and async `Story.__call__` overrides before execution.
  If a synchronous step or Story wrapper returns an awaitable, `Call` raises `TypeError` instead of returning
  a result. Earlier steps may already have run.
- `await AwaitCall(story)(...)` runs synchronous and asynchronous steps in the caller's running loop.
- `AsyncCall(story)` uses `asyncio.run` from synchronous code. Do not reuse loop-bound clients across calls.

Async execution awaits each step's result before running the next step, even through a synchronous decorator.
Both blocking runners reject calls inside a running loop. Errors and cancellation propagate to the caller.

The `State` constructor defines the arguments. `Input[T]` marks an input for introspection; it does not change
the constructor. `Output[T]` requires exactly one `Result[T]` field and reserves `result` for reading it.
If `T` is an `Annotated` alias such as Pydantic's `PositiveInt`, use the same alias or matching metadata in both.
Annotations must resolve at class definition time. This checks declarations, not the values assigned at runtime.
With Pydantic v2, use `class State(BaseModel, Output[int])` and `_total: Result[int] = PrivateAttr()` for a
step-produced value. Pydantic is not required by the runners.

Alternatively, omit `Output` and provide a typed `result` field or a `@property` named `result`. This works for
computed results and annotations that cannot resolve during class definition. An explicit `None` is a valid result;
an unset field raises `AttributeError`. Runners do not supply a default or return the entire state implicitly.

#### Stories with Hooks

Stories support hooks for execution tracking, logging, and performance monitoring:

```python
from dataclasses import dataclass
from dddkit.stories import I, Story, inject_hooks, ExecutionTimeTracker, StatusTracker, LoggingHook
from types import SimpleNamespace


@dataclass(frozen=True, slots=True)
class HookedStory(Story):
  I.step_one
  I.step_two
  I.step_three

  class State(SimpleNamespace):
    step_one_completed: bool = False
    step_two_completed: bool = False
    step_three_completed: bool = False

  def step_one(self, state: State):
    state.step_one_completed = True

  def step_two(self, state: State):
    state.step_two_completed = True

  def step_three(self, state: State):
    state.step_three_completed = True


# Inject default hooks (StatusTracker, ExecutionTimeTracker, LoggingHook)
story_class = HookedStory
inject_hooks(story_class)

# Execute the story with hooks
story = story_class()
state = story.State()
story(state)
```

```shell
# At the DEBUG log level, you will see the process of executing story steps.
HookedStory:
    ⟳I.step_one
    I.step_two
    I.step_three
HookedStory:
    ✓I.step_one [0.000s]
    ⟳I.step_two
    I.step_three
HookedStory:
    ✓I.step_one [0.000s]
    ✓I.step_two [0.001s]
    ⟳I.step_three
# If an error occurs during the execution of a story, it will look like this
HookedStory:
    ✓I.step_one [0.000s]
    ✓I.step_two [0.001s]
    ✗I.step_three
Traceback (most recent call last):
  File "/your_file.py", line 115, in your_function
  ...
exceptions.YourException
```

Stories provide three types of hooks:

- `before`: Runs before each step
- `after`: Runs after each step (even if exceptions occur)
- `error`: Runs when an exception occurs in a step

You can also create custom hooks:

```python
from dddkit.stories import StoryExecutionContext, StepExecutionInfo, inject_hooks


class CustomHook:
  def before(self, context: StoryExecutionContext, step_info: StepExecutionInfo):
    print(f"Starting step: {step_info.step_name}")

  def after(self, context: StoryExecutionContext, step_info: StepExecutionInfo):
    print(f"Completed step: {step_info.step_name}")

  def error(self, context: StoryExecutionContext, step_info: StepExecutionInfo):
    print(f"Error in step: {step_info.step_name}, Error: {step_info.error}")


# Inject custom hooks
inject_hooks(HookedStory, hooks=[CustomHook()])
```

## Prometheus Integration

DDDKit provides comprehensive Prometheus integration through specialized metrics hooks that collect and expose metrics
for story execution, providing observability and performance monitoring for your DDDKit story operations.

### Available Hook Classes

DDDKit offers two Prometheus metrics hooks depending on your application's needs:

1. **`dddkit.stories.prometheus.hook.PrometheusMetricsHook`**: Uses the standard `prometheus_client` library
2. **`dddkit.stories.aioprometheus.hook.PrometheusMetricsHook`**: Uses the `aioprometheus` library for asynchronous
   environments

### Installation

For the standard Prometheus hook, install the optional prometheus dependency:

```bash
uv pip install dddkit[prometheus]
```

Or with pip:

```bash
pip install dddkit[prometheus]
```

For the async-friendly hook, install the aioprometheus dependency:

```bash
uv pip install dddkit[aioprometheus]
```

Or with pip:

```bash
pip install dddkit[aioprometheus]
```

### Standard Prometheus Hook

The `PrometheusMetricsHook` from the `dddkit.stories.prometheus` module uses the standard `prometheus_client` library.

#### Usage

```python
from dataclasses import dataclass
from dddkit.stories import ExecutionTimeTracker, I, StatusTracker, Story, inject_hooks
from dddkit.stories.prometheus import PrometheusMetricsHook
from types import SimpleNamespace


@dataclass(frozen=True, slots=True)
class MonitoredStory(Story):
  I.step_one
  I.step_two
  I.step_three

  class State(SimpleNamespace):
    step_one_completed: bool = False
    step_two_completed: bool = False
    step_three_completed: bool = False

  def step_one(self, state: State):
    state.step_one_completed = True

  def step_two(self, state: State):
    state.step_two_completed = True

  def step_three(self, state: State):
    state.step_three_completed = True


# Create an instance of PrometheusMetricsHook
prometheus_hook = PrometheusMetricsHook(
  app_name="my_app",
  prefix="my_service",
  labels={"env": "production", "version": "1.0.0"},
  buckets=[5, 10, 25, 50, 100, 250, 500, 1000, 2500, 5000, 10000]  # in milliseconds
)

# Inject the hook into your story class
inject_hooks(MonitoredStory, hooks=[StatusTracker(), ExecutionTimeTracker(), prometheus_hook])

# Execute the story
story = MonitoredStory()
state = story.State()
story(state)
```

#### Configuration Options

The standard PrometheusMetricsHook class accepts the following configuration parameters:

- `app_name` (str, default: 'dddkit_stories'): The name of the service to use in the metrics
- `prefix` (str, default: 'dddkit_stories'): The prefix to use for the metrics
- `labels` (dict[str, str], default: {}): A mapping of labels to add to the metrics
- `buckets` (list[str | float] | None, default: None): A list of buckets to use for the histogram. If not provided,
  defaults to [10, 25, 50, 100, 300, 500, 1000, 2000, 5000, 10000] milliseconds

### AIOPrometheus Hook

The `PrometheusMetricsHook` from the `dddkit.stories.aioprometheus` module uses the `aioprometheus` library and is more
suitable for asynchronous applications.

Register `StatusTracker` and `ExecutionTimeTracker` before the metrics hook. The first marks an early failure;
the second measures each step. The story histogram records the total duration of the executed steps once.

#### Usage

```python
from dataclasses import dataclass
from dddkit.stories import ExecutionTimeTracker, I, StatusTracker, Story, inject_hooks
from dddkit.stories.aioprometheus import PrometheusMetricsHook
from types import SimpleNamespace


@dataclass(frozen=True, slots=True)
class AsyncMonitoredStory(Story):
  I.step_one
  I.step_two
  I.step_three

  class State(SimpleNamespace):
    step_one_completed: bool = False
    step_two_completed: bool = False
    step_three_completed: bool = False

  def step_one(self, state: State):
    state.step_one_completed = True

  def step_two(self, state: State):
    state.step_two_completed = True

  def step_three(self, state: State):
    state.step_three_completed = True


# Create an instance of AIOPrometheusMetricsHook
prometheus_hook = PrometheusMetricsHook(
  app_name="my_async_app",
  prefix="my_async_service",
  labels={"env": "production", "version": "1.0.0"},
  buckets=[5, 10, 25, 50, 100, 250, 500, 1000, 2500, 5000, 10000]  # in milliseconds
)

# Inject the hook into your story class
inject_hooks(AsyncMonitoredStory, hooks=[StatusTracker(), ExecutionTimeTracker(), prometheus_hook])

# Execute the story
story = AsyncMonitoredStory()
state = story.State()
story(state)
```

#### Configuration Options

The AIOPrometheusMetricsHook class accepts similar configuration parameters:

- `app_name` (str, default: 'dddkit_stories'): The name of the service to use in the metrics
- `prefix` (str, default: 'dddkit_stories'): The prefix to use for the metrics
- `labels` (dict[str, str], default: {}): A mapping of labels to add to the metrics
- `buckets` (list[float] | None, default: None): A list of buckets to use for the histogram. If not provided,
  defaults to [10.0, 25.0, 50.0, 100.0, 300.0, 500.0, 1000.0, 2000.0, 5000.0, 10000.0] milliseconds

### Common Metrics Exposed

Both Prometheus hooks expose the following Prometheus metrics:

- `dddkit_stories_executions_latency_ms` - Histogram metric tracking total story execution time
  - Labels: `service`, `story_name`, `status`, and any custom labels
  - Help text: "Story Execution Time"

- `dddkit_stories_step_executions_latency_ms` - Histogram metric tracking individual step execution time
  - Labels: `service`, `story_name`, `step_name`, `status`, and any custom labels
  - Help text: "Story step execution time"

### Key Differences

The main difference between the two hooks is the underlying Prometheus library they use:

- Standard hook uses `prometheus_client` library and is suitable for synchronous applications
- AIOPrometheus hook uses `aioprometheus` library and provides better integration with async frameworks

### Grafana Dashboards

Example Grafana dashboards are provided in the `.grafana` folder to visualize the metrics exposed by the
Prometheus hooks, along with screenshot previews:

- `stories-execution-dashboard.json` - Dashboard showing overall story execution metrics including success rate, total
  executions, execution status, latency percentiles, and execution trends over time
- `stories-steps-execution-dashboard.json` - Dashboard showing detailed metrics for individual story steps including
  step duration, execution count, latency percentiles, and error tracking
- `stories.png` - Screenshot preview of the stories execution dashboard
- `stories_steps.png` - Screenshot preview of the stories steps execution dashboard

These screenshots provide visual examples of what the dashboards look like when properly configured with Prometheus
metrics from DDDKit stories.

## Project Structure

```shell
src/dddkit/
├── __init__.py
├── dataclasses/        # DDD patterns using dataclasses
│   ├── __init__.py
│   ├── aggregates.py
│   ├── changes_handler.py
│   ├── events.py
│   └── repositories.py
├── pydantic/          # DDD patterns using pydantic
│   ├── __init__.py
│   ├── aggregates.py
│   ├── changes_handler.py
│   ├── events.py
│   └── repositories.py
└── stories/           # Stories pattern for sequential operations
    ├── __init__.py
    ├── story.py       # Core Story implementation
    └── hooks.py       # Hook implementations for stories
```

## Contributing

Contributions are welcome! Here's how you can get started:

1. Fork the repository
2. Create a feature branch (`git checkout -b feature/amazing-feature`)
3. Make your changes
4. Add tests if applicable
5. Run the test suite (`make test`)
6. Commit your changes (`git commit -m 'Add amazing feature'`)
7. Push to the branch (`git push origin feature/amazing-feature`)
8. Open a Pull Request

### Development Commands

```shell
make install    # Install dependencies
make test       # Run tests
make lint       # Run linter
make format     # Run formatter
make build      # Build the package
```

## License

This project is licensed under the MIT License - see the [LICENSE](LICENSE) file for details.

## Development Status

This project is in production/stable state. All contributions and feedback are welcome.
