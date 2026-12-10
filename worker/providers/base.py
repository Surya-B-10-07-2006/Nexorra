"""Abstract Image-to-3D provider contract (Dependency Inversion boundary)."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class GeneratedMesh:
    glb_bytes: bytes
    obj_bytes: bytes
    stl_bytes: bytes
    vertex_count: int
    bounds: list | None = None
    lod_med_bytes: bytes | None = None
    lod_low_bytes: bytes | None = None


class ImageTo3DProvider(ABC):
    """Abstract interface for single-image 3D reconstruction backends."""

    name: str = "base"

    @property
    def enabled(self) -> bool:
        return True

    @abstractmethod
    def load(self) -> Any:
        """Load and cache the underlying model weights onto the target device."""

    @abstractmethod
    def preprocess(self, image: bytes, bg_color: tuple[int, int, int] = (127, 127, 127)) -> Any:
        """Convert preprocessed RGBA/RGB bytes into the model's expected input image."""

    @abstractmethod
    def export_glb(self, mesh: Any, path: Path) -> bytes:
        """Export a reconstructed mesh (including textures/vertex colors) to GLB."""

    @abstractmethod
    def generate(
        self,
        image: bytes,
        work: Path,
        bg_color: tuple[int, int, int] = (127, 127, 127),
    ) -> GeneratedMesh:
        """Run 3D reconstruction and write model.glb, model.obj, and model.stl into work."""
