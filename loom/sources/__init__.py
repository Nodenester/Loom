"""Source registry — discover and instantiate data sources by name."""

from .base import RawEvent, BaseSource

_REGISTRY: dict[str, type[BaseSource]] = {}


def register_source(cls: type[BaseSource]) -> type[BaseSource]:
    """Decorator to register a source class."""
    _REGISTRY[cls.name.fget(cls) if isinstance(cls.name, property) else cls().__class__.__name__] = cls
    return cls


def register(name: str):
    """Decorator with explicit name: @register('yfinance')"""
    def wrapper(cls: type[BaseSource]) -> type[BaseSource]:
        _REGISTRY[name] = cls
        return cls
    return wrapper


def get_source(name: str, **kwargs) -> BaseSource:
    """Instantiate a registered source by name."""
    if name not in _REGISTRY:
        raise KeyError(f"Unknown source '{name}'. Available: {list(_REGISTRY.keys())}")
    return _REGISTRY[name](**kwargs)


def list_sources() -> list[str]:
    """Return all registered source names."""
    return sorted(_REGISTRY.keys())
