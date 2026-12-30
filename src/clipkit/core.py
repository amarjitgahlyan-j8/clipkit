"""Core FFmpeg/FFprobe command builders and runners for clipkit."""

from __future__ import annotations

import json
import math
import os
import re
import shutil
import subprocess
import tempfile
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from fractions import Fraction
from pathlib import Path
from typing import Optional

_SIZE_RE = re.compile(r"^(\d+)x(\d+)$", re.IGNORECASE)


class ClipKitError(RuntimeError):
    """Raised when validation or an FFmpeg/FFprobe command fails."""


@dataclass(frozen=True)
class MediaInfo:
    """Normalized summary of a media file returned by ``ffprobe``."""

    path: str
    duration: float
    size_bytes: int
    width: Optional[int]
    height: Optional[int]
    fps: Optional[float]
    video_codec: Optional[str]
    audio_codec: Optional[str]

    @property
    def has_video(self) -> bool:
        return self.video_codec is not None

    @property
    def has_audio(self) -> bool:
        return self.audio_codec is not None

    def to_dict(self) -> dict[str, object]:
        data = asdict(self)
        data["has_video"] = self.has_video
        data["has_audio"] = self.has_audio
        return data


def require_binary(name: str) -> str:
    """Return the resolved path to ``name`` or raise :class:`ClipKitError`."""
    resolved = shutil.which(name)
    if not resolved:
        raise ClipKitError(f"Required executable '{name}' was not found on PATH.")
    return resolved


def parse_size(size: str) -> tuple[int, int]:
    """Parse ``WIDTHxHEIGHT`` into positive even integer dimensions."""
    match = _SIZE_RE.match(size.strip())
    if not match:
        raise ClipKitError(f"Invalid size '{size}'. Expected format WIDTHxHEIGHT.")
    width, height = int(match.group(1)), int(match.group(2))
    if width < 2 or height < 2 or width % 2 != 0 or height % 2 != 0:
        raise ClipKitError(
            f"Invalid size '{size}'. Dimensions must be even integers >= 2."
        )
    return width, height


def parse_time(value: str) -> float:
    """Parse seconds, ``MM:SS``, or ``HH:MM:SS`` into non-negative seconds."""
    raw = value.strip()
    if not raw:
        raise ClipKitError("Timestamp cannot be empty.")
    parts = raw.split(":")
    if len(parts) > 3:
        raise ClipKitError(f"Invalid timestamp '{value}'.")
    try:
        nums = [float(part) for part in parts]
    except ValueError as exc:
        raise ClipKitError(f"Invalid timestamp '{value}'.") from exc
    if any(not math.isfinite(num) or num < 0 for num in nums):
        raise ClipKitError(f"Timestamp '{value}' must be non-negative and finite.")
    seconds = 0.0
    for num in nums:
        seconds = seconds * 60.0 + num
    return seconds


def escape_filter_path(path: Path) -> str:
    """Escape a filesystem path for use inside an FFmpeg filtergraph option."""
    posix = str(path.resolve()).replace("\\", "/")
    return posix.replace(":", r"\:").replace("'", r"\'")


def find_default_font() -> Optional[Path]:
    """Locate a common sans-serif TrueType/OpenType font across platforms."""
    candidates = [
        Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts" / "arial.ttf",
        Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts" / "segoeui.ttf",
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
        Path("/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf"),
        Path("/System/Library/Fonts/Supplemental/Arial.ttf"),
        Path("/System/Library/Fonts/Helvetica.ttc"),
    ]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def _run_command(cmd: Sequence[str]) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip()
        raise ClipKitError(f"Command failed ({result.returncode}): {detail}")
    return result


def _parse_fps(raw_rate: Optional[str]) -> Optional[float]:
    if not raw_rate or raw_rate in {"0/0", "N/A"}:
        return None
    try:
        frac = Fraction(raw_rate)
    except (ValueError, ZeroDivisionError):
        return None
    return round(float(frac), 3) if frac > 0 else None


def probe_media(path: Path, *, ffprobe: Optional[str] = None) -> MediaInfo:
    """Inspect a media file via ``ffprobe`` and return a :class:`MediaInfo`."""
    if not path.is_file():
        raise ClipKitError(f"Input file not found: {path}")
    exe = ffprobe or require_binary("ffprobe")
    cmd = [
        exe,
        "-v",
        "error",
        "-print_format",
        "json",
        "-show_format",
        "-show_streams",
        str(path),
    ]
    result = _run_command(cmd)
    try:
        payload = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise ClipKitError(f"Could not parse ffprobe output for {path}.") from exc

    streams = payload.get("streams", [])
    fmt = payload.get("format", {})
    video = next((s for s in streams if s.get("codec_type") == "video"), None)
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)

    try:
        duration = float(fmt.get("duration", 0.0))
    except (TypeError, ValueError):
        duration = 0.0
    try:
        size_bytes = int(fmt.get("size", path.stat().st_size))
    except (TypeError, ValueError):
        size_bytes = path.stat().st_size

    return MediaInfo(
        path=str(path),
        duration=round(duration, 3),
        size_bytes=size_bytes,
        width=int(video["width"]) if video and video.get("width") else None,
        height=int(video["height"]) if video and video.get("height") else None,
        fps=_parse_fps(video.get("avg_frame_rate") or video.get("r_frame_rate"))
        if video
        else None,
        video_codec=video.get("codec_name") if video else None,
        audio_codec=audio.get("codec_name") if audio else None,
    )


def build_card_command(
    output: Path,
    *,
    duration: float = 3.0,
    size: str = "1280x720",
    fps: int = 30,
    color: str = "#111827",
    text_color: str = "white",
    font_size: int = 64,
    text_file: Optional[Path] = None,
    font_path: Optional[Path] = None,
    ffmpeg: str = "ffmpeg",
) -> list[str]:
    """Build the FFmpeg command to generate a solid-color title/end card MP4."""
    if not math.isfinite(duration) or duration <= 0:
        raise ClipKitError("Duration must be greater than 0.")
    if fps <= 0:
        raise ClipKitError("FPS must be greater than 0.")
    if font_size <= 0:
        raise ClipKitError("Font size must be greater than 0.")

    width, height = parse_size(size)
    cmd = [
        ffmpeg,
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-f",
        "lavfi",
        "-i",
        f"color=c={color}:s={width}x{height}:r={fps}:d={duration}",
        "-f",
        "lavfi",
        "-i",
        "anullsrc=channel_layout=stereo:sample_rate=48000",
    ]

    if text_file is not None:
        options = [
            f"textfile='{escape_filter_path(text_file)}'",
            "expansion=none",
            f"fontcolor={text_color}",
            f"fontsize={font_size}",
            "x=(w-text_w)/2",
            "y=(h-text_h)/2",
        ]
        if font_path is not None:
            options.insert(0, f"fontfile='{escape_filter_path(font_path)}'")
        cmd.extend(["-vf", "drawtext=" + ":".join(options)])

    cmd.extend(
        [
            "-t",
            f"{duration}",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "128k",
            "-movflags",
            "+faststart",
            "-shortest",
            str(output),
        ]
    )
    return cmd


def create_card(
    output: Path,
    *,
    title: Optional[str] = None,
    duration: float = 3.0,
    size: str = "1280x720",
    fps: int = 30,
    color: str = "#111827",
    text_color: str = "white",
    font_size: int = 64,
    font: Optional[Path] = None,
) -> Path:
    """Render a solid-color title/end card MP4 with optional centered text."""
    ffmpeg = require_binary("ffmpeg")
    output.parent.mkdir(parents=True, exist_ok=True)
    text_file: Optional[Path] = None
    font_path: Optional[Path] = None

    try:
        if title:
            if font is not None:
                if not font.is_file():
                    raise ClipKitError(f"Font file not found: {font}")
                font_path = font
            else:
                font_path = find_default_font()
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                newline="\n",
                suffix=".txt",
                delete=False,
            ) as tmp:
                tmp.write(title)
                text_file = Path(tmp.name)

        cmd = build_card_command(
            output,
            duration=duration,
            size=size,
            fps=fps,
            color=color,
            text_color=text_color,
            font_size=font_size,
            text_file=text_file,
            font_path=font_path,
            ffmpeg=ffmpeg,
        )
        _run_command(cmd)
        return output
    finally:
        if text_file is not None:
            text_file.unlink(missing_ok=True)


def build_trim_command(
    source: Path,
    output: Path,
    *,
    start: float = 0.0,
    end: Optional[float] = None,
    duration: Optional[float] = None,
    copy: bool = False,
    ffmpeg: str = "ffmpeg",
) -> list[str]:
    """Build the FFmpeg command to trim a video clip."""
    if not math.isfinite(start) or start < 0:
        raise ClipKitError("Start time must be non-negative.")
    if end is not None and duration is not None:
        raise ClipKitError("Specify either --end or --duration, not both.")
    if end is not None:
        if not math.isfinite(end) or end <= start:
            raise ClipKitError("End time must be greater than start time.")
        clip_duration: Optional[float] = round(end - start, 6)
    elif duration is not None:
        if not math.isfinite(duration) or duration <= 0:
            raise ClipKitError("Duration must be greater than 0.")
        clip_duration = duration
    else:
        clip_duration = None

    cmd = [ffmpeg, "-y", "-hide_banner", "-loglevel", "error"]
    if copy:
        if start > 0:
            cmd.extend(["-ss", f"{start}"])
        cmd.extend(["-i", str(source)])
        if clip_duration is not None:
            cmd.extend(["-t", f"{clip_duration}"])
        cmd.extend(["-c", "copy", "-avoid_negative_ts", "make_zero", str(output)])
        return cmd

    cmd.extend(["-i", str(source)])
    if start > 0:
        cmd.extend(["-ss", f"{start}"])
    if clip_duration is not None:
        cmd.extend(["-t", f"{clip_duration}"])
    cmd.extend(
        [
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "128k",
            "-movflags",
            "+faststart",
            str(output),
        ]
    )
    return cmd


def trim_video(
    source: Path,
    output: Path,
    *,
    start: float = 0.0,
    end: Optional[float] = None,
    duration: Optional[float] = None,
    copy: bool = False,
) -> Path:
    """Trim ``source`` to ``output`` using FFmpeg."""
    if not source.is_file():
        raise ClipKitError(f"Input file not found: {source}")
    ffmpeg = require_binary("ffmpeg")
    output.parent.mkdir(parents=True, exist_ok=True)
    cmd = build_trim_command(
        source,
        output,
        start=start,
        end=end,
        duration=duration,
        copy=copy,
        ffmpeg=ffmpeg,
    )
    _run_command(cmd)
    return output


def build_concat_filter_command(
    infos: Sequence[MediaInfo],
    output: Path,
    *,
    size: str,
    fps: int = 30,
    ffmpeg: str = "ffmpeg",
) -> list[str]:
    """Build a normalized FFmpeg ``concat`` filtergraph command."""
    if len(infos) < 2:
        raise ClipKitError("Concat requires at least two input clips.")
    if fps <= 0:
        raise ClipKitError("FPS must be greater than 0.")
    width, height = parse_size(size)
    include_audio = any(info.has_audio for info in infos)

    cmd = [ffmpeg, "-y", "-hide_banner", "-loglevel", "error"]
    for info in infos:
        cmd.extend(["-i", info.path])

    filter_parts: list[str] = []
    concat_inputs: list[str] = []
    next_input_idx = len(infos)

    for idx, info in enumerate(infos):
        if not info.has_video:
            raise ClipKitError(f"Input clip has no video stream: {info.path}")
        filter_parts.append(
            f"[{idx}:v]scale={width}:{height}:force_original_aspect_ratio=decrease,"
            f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,setsar=1,"
            f"fps={fps},format=yuv420p[v{idx}]"
        )
        concat_inputs.append(f"[v{idx}]")

        if include_audio:
            if info.has_audio:
                filter_parts.append(
                    f"[{idx}:a]aresample=48000,"
                    f"aformat=sample_fmts=fltp:channel_layouts=stereo[a{idx}]"
                )
            else:
                if info.duration <= 0:
                    raise ClipKitError(
                        f"Cannot synthesize silence for clip without duration: "
                        f"{info.path}"
                    )
                cmd.extend(
                    [
                        "-f",
                        "lavfi",
                        "-t",
                        f"{info.duration}",
                        "-i",
                        "anullsrc=channel_layout=stereo:sample_rate=48000",
                    ]
                )
                filter_parts.append(f"[{next_input_idx}:a]anull[a{idx}]")
                next_input_idx += 1
            concat_inputs.append(f"[a{idx}]")

    audio_flag = 1 if include_audio else 0
    filter_parts.append(
        f"{''.join(concat_inputs)}concat=n={len(infos)}:v=1:a={audio_flag}[outv]"
        + ("[outa]" if include_audio else "")
    )

    cmd.extend(["-filter_complex", ";".join(filter_parts), "-map", "[outv]"])
    if include_audio:
        cmd.extend(["-map", "[outa]", "-c:a", "aac", "-b:a", "128k"])
    else:
        cmd.append("-an")

    cmd.extend(
        [
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-movflags",
            "+faststart",
            str(output),
        ]
    )
    return cmd


def _format_concat_entry(path: Path) -> str:
    escaped = str(path.resolve()).replace("\\", "/").replace("'", r"'\''")
    return f"file '{escaped}'"


def concat_videos(
    inputs: Sequence[Path],
    output: Path,
    *,
    size: Optional[str] = None,
    fps: int = 30,
    copy: bool = False,
) -> Path:
    """Concatenate two or more video clips into ``output``."""
    if len(inputs) < 2:
        raise ClipKitError("Concat requires at least two input clips.")
    for clip in inputs:
        if not clip.is_file():
            raise ClipKitError(f"Input file not found: {clip}")

    ffmpeg = require_binary("ffmpeg")
    output.parent.mkdir(parents=True, exist_ok=True)

    if copy:
        list_file: Optional[Path] = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                newline="\n",
                suffix=".txt",
                delete=False,
            ) as tmp:
                tmp.write("\n".join(_format_concat_entry(p) for p in inputs) + "\n")
                list_file = Path(tmp.name)
            cmd = [
                ffmpeg,
                "-y",
                "-hide_banner",
                "-loglevel",
                "error",
                "-f",
                "concat",
                "-safe",
                "0",
                "-i",
                str(list_file),
                "-c",
                "copy",
                "-movflags",
                "+faststart",
                str(output),
            ]
            _run_command(cmd)
            return output
        finally:
            if list_file is not None:
                list_file.unlink(missing_ok=True)

    ffprobe = require_binary("ffprobe")
    infos = [probe_media(clip, ffprobe=ffprobe) for clip in inputs]
    target_size = size
    if target_size is None:
        first = infos[0]
        if not first.width or not first.height:
            raise ClipKitError(
                f"Could not determine resolution of {first.path}; pass --size."
            )
        target_size = f"{first.width}x{first.height}"

    cmd = build_concat_filter_command(
        infos, output, size=target_size, fps=fps, ffmpeg=ffmpeg
    )
    _run_command(cmd)
    return output
