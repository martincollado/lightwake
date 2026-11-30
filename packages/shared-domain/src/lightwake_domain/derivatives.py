# SPDX-License-Identifier: AGPL-3.0-or-later
"""Which renditions an original gets (ADR-028). Pure: no database, no codec.

A profile names a format, a size and the quality the search must reach; its `version` goes up
whenever its parameters change, so old renditions are recognised and rebuilt (the storage key and
the unique row carry it). The original is never part of this: it stays as uploaded.
"""

from dataclasses import dataclass

# Widths offered to `srcset` and the API (`?w=`). Never upscaled: a narrower original stops early.
IMAGE_WIDTHS: tuple[int, ...] = (320, 640, 1280, 1920)
# SSIMULACRA2 targets (0..100, 90 ~ visually lossless at 1:1): web views and the canvas need to
# hold up when zoomed; the guide's thumbnails are seen small on a phone.
WEB_MIN_SSIM2 = 80.0
GUIDE_MIN_SSIM2 = 70.0

# Asset kinds whose images get renditions. Exports, guides and Resolve packages are documents, and
# a rendition of a rendition is never made.
IMAGE_KINDS = frozenset(
    {"frame", "reference", "scouting_photo", "rush_still", "stock", "gear_photo"}
)


@dataclass(frozen=True)
class ImageProfile:
    name: str  # "img.avif.w640"
    fmt: str  # "avif" | "webp"
    width: int
    min_ssim2: float
    version: int = 1

    @property
    def mime(self) -> str:
        return f"image/{self.fmt}"

    @property
    def suffix(self) -> str:
        return f".{self.fmt}"


def _image_profiles() -> tuple[ImageProfile, ...]:
    out = [
        ImageProfile(f"img.{fmt}.w{w}", fmt, w, WEB_MIN_SSIM2)
        for fmt in ("avif", "webp")
        for w in IMAGE_WIDTHS
    ]
    out.append(ImageProfile("img.avif.guide", "avif", 640, GUIDE_MIN_SSIM2))
    return tuple(out)


IMAGE_PROFILES: tuple[ImageProfile, ...] = _image_profiles()


# Listening renditions of audio (ADR-028): Opus for the web and the guide, AAC-LC in M4A where a
# client cannot play Opus. Loudness normalisation (EBU R128, two-pass loudnorm) is applied to the
# rendition only, never to the original, and only for voice and music: effects keep their level,
# because the mix computes each cue's gain from the original's measured loudness.
LISTEN_LUFS = -16.0
LISTEN_TRUE_PEAK = -1.5


@dataclass(frozen=True)
class AudioProfile:
    name: str  # "aud.voice.opus"
    codec: str  # "opus" | "aac"
    bitrate_k: int
    channels: int | None  # None keeps the original's
    normalize: bool
    version: int = 1

    @property
    def mime(self) -> str:
        return "audio/ogg" if self.codec == "opus" else "audio/mp4"

    @property
    def suffix(self) -> str:
        return ".ogg" if self.codec == "opus" else ".m4a"


AUDIO_PROFILES_BY_KIND: dict[str, tuple[AudioProfile, ...]] = {
    "voice": (
        AudioProfile("aud.voice.opus", "opus", 64, 1, True),
        AudioProfile("aud.voice.aac", "aac", 96, 1, True),
    ),
    "music": (
        AudioProfile("aud.music.opus", "opus", 128, 2, True),
        AudioProfile("aud.music.aac", "aac", 192, 2, True),
    ),
    "sfx": (
        AudioProfile("aud.sfx.opus", "opus", 96, None, False),
        AudioProfile("aud.sfx.aac", "aac", 128, None, False),
    ),
}

Profile = ImageProfile | AudioProfile
ALL_PROFILES: tuple[Profile, ...] = (
    *IMAGE_PROFILES,
    *(p for ps in AUDIO_PROFILES_BY_KIND.values() for p in ps),
)
PROFILES_BY_NAME: dict[str, Profile] = {p.name: p for p in ALL_PROFILES}


# Effects that already arrive in a lossy codec (MP3, AAC/M4A) get no listening rendition: they are
# small, their level is not normalised anyway, and re-encoding a lossy file only adds loss (and, for
# AAC, bytes). They are served as uploaded. Lossless effects (WAV, FLAC) still get Opus and AAC.
LOSSY_AUDIO_MIMES = frozenset({"audio/mpeg", "audio/mp3", "audio/mp4", "audio/aac", "audio/x-m4a"})


def profiles_for(kind: str, mime: str, origin: str) -> tuple[Profile, ...]:
    """The renditions an asset should have; empty when it gets none."""
    if origin == "derived":
        return ()
    if kind in IMAGE_KINDS and mime.startswith("image/"):
        return IMAGE_PROFILES
    if mime.startswith("audio/"):
        if kind == "sfx" and mime.split(";", 1)[0].strip().lower() in LOSSY_AUDIO_MIMES:
            return ()
        return AUDIO_PROFILES_BY_KIND.get(kind, ())
    return ()


def widths_for(original_width: int) -> tuple[int, ...]:
    """The rendition widths worth making for an original: never wider than it, and at least the
    narrowest one so a small original still gets a modern format."""
    usable = tuple(w for w in IMAGE_WIDTHS if w <= original_width)
    return usable or IMAGE_WIDTHS[:1]
