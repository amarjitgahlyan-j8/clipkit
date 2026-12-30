"""Command-line interface for clipkit."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Optional

from clipkit import __version__
from clipkit.core import (
    ClipKitError,
    concat_videos,
    create_card,
    parse_time,
    probe_media,
    trim_video,
)


def _format_size(num_bytes: int) -> str:
    if num_bytes < 1024:
        return f"{num_bytes} B"
    if num_bytes < 1024 * 1024:
        return f"{num_bytes / 1024:.1f} KiB"
    return f"{num_bytes / (1024 * 1024):.2f} MiB"


def build_parser() -> argparse.ArgumentParser:
    """Construct the top-level argument parser."""
    parser = argparse.ArgumentParser(
        prog="clipkit",
        description="Minimal Python + FFmpeg CLI for basic video creation.",
    )
    parser.add_argument(
        "--version", action="version", version=f"%(prog)s {__version__}"
    )
    sub = parser.add_subparsers(dest="command", required=True)

    card = sub.add_parser("card", help="Generate a solid-color title or end card MP4.")
    card.add_argument("output", type=Path, help="Output MP4 path.")
    card.add_argument("--title", default=None, help="Optional centered text.")
    card.add_argument(
        "--duration", type=float, default=3.0, help="Duration in seconds (default: 3)."
    )
    card.add_argument(
        "--size",
        default="1280x720",
        help="Resolution WIDTHxHEIGHT (default: 1280x720).",
    )
    card.add_argument("--fps", type=int, default=30, help="Frame rate (default: 30).")
    card.add_argument(
        "--color", default="#111827", help="Background color (default: #111827)."
    )
    card.add_argument(
        "--text-color", default="white", help="Title text color (default: white)."
    )
    card.add_argument(
        "--font-size", type=int, default=64, help="Font size in pixels (default: 64)."
    )
    card.add_argument(
        "--font", type=Path, default=None, help="Optional path to a TTF/OTF font file."
    )

    trim = sub.add_parser("trim", help="Trim a video clip.")
    trim.add_argument("input", type=Path, help="Input video path.")
    trim.add_argument("output", type=Path, help="Output video path.")
    trim.add_argument(
        "--start", default="0", help="Start time (seconds, MM:SS, or HH:MM:SS)."
    )
    cut_group = trim.add_mutually_exclusive_group()
    cut_group.add_argument(
        "--end", default=None, help="End time (seconds, MM:SS, or HH:MM:SS)."
    )
    cut_group.add_argument(
        "--duration", default=None, help="Clip duration (seconds, MM:SS, or HH:MM:SS)."
    )
    trim.add_argument(
        "--copy", action="store_true", help="Fast stream copy instead of re-encoding."
    )

    concat = sub.add_parser("concat", help="Join multiple video clips into one MP4.")
    concat.add_argument("inputs", nargs="+", type=Path, help="Input clips in order.")
    concat.add_argument("-o", "--output", type=Path, required=True, help="Output MP4.")
    concat.add_argument(
        "--size", default=None, help="Target WIDTHxHEIGHT (default: first clip's size)."
    )
    concat.add_argument(
        "--fps", type=int, default=30, help="Target frame rate (default: 30)."
    )
    concat.add_argument(
        "--copy",
        action="store_true",
        help="Fast concat demuxer stream copy (inputs must match codec/size).",
    )

    probe = sub.add_parser("probe", help="Inspect a media file using ffprobe.")
    probe.add_argument("input", type=Path, help="Media file path.")
    probe.add_argument("--json", action="store_true", help="Output JSON.")

    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Run the clipkit CLI and return a POSIX exit code."""
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        if args.command == "card":
            out = create_card(
                args.output,
                title=args.title,
                duration=args.duration,
                size=args.size,
                fps=args.fps,
                color=args.color,
                text_color=args.text_color,
                font_size=args.font_size,
                font=args.font,
            )
            print(f"Created card: {out}")
        elif args.command == "trim":
            out = trim_video(
                args.input,
                args.output,
                start=parse_time(args.start),
                end=parse_time(args.end) if args.end is not None else None,
                duration=(
                    parse_time(args.duration) if args.duration is not None else None
                ),
                copy=args.copy,
            )
            print(f"Trimmed video: {out}")
        elif args.command == "concat":
            out = concat_videos(
                args.inputs,
                args.output,
                size=args.size,
                fps=args.fps,
                copy=args.copy,
            )
            print(f"Concatenated {len(args.inputs)} clips: {out}")
        elif args.command == "probe":
            info = probe_media(args.input)
            if args.json:
                print(json.dumps(info.to_dict(), indent=2))
            else:
                dims = (
                    f"{info.width}x{info.height}"
                    if info.width and info.height
                    else "unknown"
                )
                fps = f"{info.fps} fps" if info.fps else "unknown fps"
                print(f"File:     {info.path}")
                print(f"Duration: {info.duration:.3f} s")
                print(f"Size:     {_format_size(info.size_bytes)}")
                print(f"Video:    {info.video_codec or 'none'} ({dims}, {fps})")
                print(f"Audio:    {info.audio_codec or 'none'}")
    except ClipKitError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    return 0
