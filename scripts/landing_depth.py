# SPDX-License-Identifier: AGPL-3.0-or-later
"""Rebuild the landing's depth map and blurred plate from its photograph.

The landing (ADR-050) turns one photograph into a scene: every pixel is pushed back by a depth
value. This script estimates that depth with Depth-Anything-V2-Small (Apache-2.0), smooths it a
little so the mesh has no steps, and packs it as 16 bits in the red and green channels of a PNG.
It also writes the blurred copy the scene shows where the camera would see behind an edge.

It is run by hand when the photograph changes, never by the build:

    uv run --with torch --with transformers --with pillow --with numpy \\
        scripts/landing_depth.py apps/web/public/landing

The model is downloaded on first use. The posters (`poster-N.jpg`) are captures of the scene and
are not produced here.
"""

from __future__ import annotations

from pathlib import Path
import sys

import numpy as np
from PIL import Image, ImageFilter
import torch
from transformers import AutoImageProcessor, AutoModelForDepthEstimation

MODEL = "depth-anything/Depth-Anything-V2-Small-hf"


def estimate_depth(photo: Image.Image) -> np.ndarray:
    """Relative depth in 0..1 (1 = nearest), at the size of the photograph."""
    device = "mps" if torch.backends.mps.is_available() else "cpu"
    processor = AutoImageProcessor.from_pretrained(MODEL)
    model = AutoModelForDepthEstimation.from_pretrained(MODEL).to(device)
    inputs = processor(
        images=photo,
        return_tensors="pt",
        size={"height": 770, "width": 1372},
        keep_aspect_ratio=True,
        ensure_multiple_of=14,
    ).to(device)
    with torch.no_grad():
        predicted = model(**inputs).predicted_depth
    resized = torch.nn.functional.interpolate(
        predicted.unsqueeze(1), size=photo.size[::-1], mode="bicubic", align_corners=False
    )
    depth = resized.squeeze().cpu().numpy().astype(np.float32)
    return (depth - depth.min()) / (depth.max() - depth.min())


def smooth(depth: np.ndarray) -> np.ndarray:
    """A small separable Gaussian; the three outer rows and columns keep their value."""
    kernel = np.exp(-0.5 * (np.arange(-3, 4) / 1.2) ** 2)
    kernel /= kernel.sum()
    out = np.apply_along_axis(lambda row: np.convolve(row, kernel, mode="same"), 1, depth)
    out = np.apply_along_axis(lambda col: np.convolve(col, kernel, mode="same"), 0, out)
    out[:3], out[-3:], out[:, :3], out[:, -3:] = depth[:3], depth[-3:], depth[:, :3], depth[:, -3:]
    return np.clip(out, 0, 1)


def pack_rg(depth: np.ndarray) -> Image.Image:
    """16-bit depth as an RGB image: high byte in red, low byte in green."""
    quantised = (depth * 65535).astype(np.uint32)
    rgb = np.zeros((*depth.shape, 3), np.uint8)
    rgb[..., 0] = quantised >> 8
    rgb[..., 1] = quantised & 255
    return Image.fromarray(rgb)


def main(folder: Path) -> None:
    photo = Image.open(folder / "photo.jpg").convert("RGB")
    pack_rg(smooth(estimate_depth(photo))).save(folder / "depth-rg.png")
    photo.filter(ImageFilter.GaussianBlur(9)).save(folder / "photo-blur.jpg", quality=88)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: landing_depth.py <folder with photo.jpg>")
    main(Path(sys.argv[1]))
