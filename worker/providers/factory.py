"""Provider factory and registry for ImageTo3DProvider backends."""

from __future__ import annotations

import os

from .base import ImageTo3DProvider
from .sf3d import StableFast3DProvider
from .triposr import TripoSRProvider

DEFAULT_MODEL_BACKEND = "triposr"

_REGISTRY: dict[str, type[ImageTo3DProvider]] = {
    "triposr": TripoSRProvider,
    "sf3d": StableFast3DProvider,
}

_INSTANCES: dict[str, ImageTo3DProvider] = {}


def register_provider(name: str, provider_cls: type[ImageTo3DProvider]) -> None:
    key = name.strip().lower()
    _REGISTRY[key] = provider_cls
    _INSTANCES.pop(key, None)


def registered_providers() -> tuple[str, ...]:
    return tuple(_REGISTRY.keys())


def active_backend_name() -> str:
    return (os.environ.get("MODEL_BACKEND") or DEFAULT_MODEL_BACKEND).strip().lower()


def get_provider(name: str | None = None) -> ImageTo3DProvider:
    key = (name or active_backend_name()).strip().lower()
    if key not in _REGISTRY:
        raise ValueError(
            f"Unsupported MODEL_BACKEND={key!r}; registered providers: {', '.join(_REGISTRY)}"
        )
    instance = _INSTANCES.get(key)
    if instance is None:
        instance = _REGISTRY[key]()
        _INSTANCES[key] = instance
    if not instance.enabled:
        raise RuntimeError(
            f"Provider {key!r} is registered but disabled by configuration."
        )
    return instance
