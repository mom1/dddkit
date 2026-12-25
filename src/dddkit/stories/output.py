from __future__ import annotations

from inspect import get_annotations, getattr_static
from sys import modules
from types import SimpleNamespace
from typing import Annotated, ClassVar, Generic, Protocol, TypeVar, cast, get_args, get_origin, get_type_hints

_T = TypeVar('_T')
_R_co = TypeVar('_R_co', covariant=True)


class _Input:
    """Metadata identifying an input to a Story."""


class _Result:
    """Metadata identifying the result of a Story."""


Input = Annotated[_T, _Input]
Result = Annotated[_T, _Result]


class _OutputAlias(Protocol):
    __parameters__: tuple[object, ...]

    def __getitem__(self, parameters: tuple[object, ...], /) -> _OutputAlias: ...


def _output_origin(base: object) -> type[Output[object]] | None:
    origin = get_origin(base) or base
    if isinstance(origin, type) and issubclass(origin, Output):
        return origin
    return None


def _check_result_hint(cls: type[Output[object]], name: str, hint: object, expected: object) -> None:
    # Annotated flattens inside out: only metadata before Result belongs to T.
    args = get_args(hint)
    expected_args = get_args(expected) if get_origin(expected) is Annotated else (expected,)
    if args[: args.index(_Result, 1)] != expected_args:
        raise TypeError(f'{cls.__qualname__}.{name}: {hint} does not match Output[{expected}]')


class Output(Generic[_R_co]):
    """Expose the single marked state field as the result of a Story."""

    __slots__: tuple[str, ...] = ()
    __result_name: ClassVar[str]
    __contract: ClassVar[_OutputAlias]

    def __init_subclass__(cls) -> None:
        super().__init_subclass__()
        bases = [
            (base, parent)
            for base in vars(cls).get('__orig_bases__', cls.__bases__)
            if (parent := _output_origin(base)) is not None
        ]
        if len(bases) != 1 or bases[0][0] is Output:
            raise TypeError(f'{cls.__qualname__} requires Output[T]')
        ((base, parent),) = bases
        try:
            hints = get_type_hints(cls, include_extras=True)
            contract = cls.__specialize_contract(base, parent)
        except NameError as exc:
            raise TypeError(f'{cls.__qualname__}: unresolved annotation: {exc}') from exc

        if 'result' in hints or getattr_static(cls, 'result') is not getattr_static(Output, 'result'):
            raise TypeError(f'{cls.__qualname__}: result is reserved by Output')
        fields = {
            name: hint
            for name, hint in hints.items()
            if get_origin(hint) is Annotated and _Result in get_args(hint)[1:]
        }
        if len(fields) != 1:
            raise TypeError(f'{cls.__qualname__} requires exactly one Result field, found {len(fields)}')
        name, hint = next(iter(fields.items()))
        if not cls.__inherits_result(parent, name):
            (expected,) = get_args(contract)
            _check_result_hint(cls, name, hint, expected)
        cls.__result_name = name
        cls.__contract = contract

    @classmethod
    def __specialize_contract(cls, base: object, parent: type[Output[object]]) -> _OutputAlias:
        if base is parent:
            return parent.__contract
        # get_type_hints(cls) resolves fields but not forward references in generic bases.
        alias = SimpleNamespace(__annotations__={'output': base})
        # Match get_type_hints(cls): module names take precedence over class names.
        resolved = get_type_hints(alias, dict(vars(cls)), vars(modules[cls.__module__]), include_extras=True)['output']
        if parent is Output:
            return cast('_OutputAlias', resolved)
        contract = parent.__contract
        parameters = contract.__parameters__
        if not parameters:
            return contract
        parent_parameters = cast('tuple[object, ...]', vars(parent)['__parameters__'])
        bindings = dict(zip(parent_parameters, get_args(resolved), strict=True))
        return contract[tuple(bindings.get(parameter, parameter) for parameter in parameters)]

    @classmethod
    def __inherits_result(cls, parent: type[Output[object]], name: str) -> bool:
        if parent is Output or name != parent.__result_name:
            return False
        # Only the declaration already checked in the parent may reuse its contract.
        owner = next(base for base in cls.__mro__ if name in get_annotations(base))
        return owner in parent.__mro__

    @property
    def result(self) -> _R_co:
        """Read the marked field without copying it or defaulting a missing value to None."""
        return cast('_R_co', getattr(self, type(self).__result_name))
