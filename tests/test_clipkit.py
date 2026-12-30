"""Unit and FFmpeg integration tests for clipkit."""

from __future__ import annotations

import io
import json
import shutil
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from clipkit.cli import main
from clipkit.core import (
    ClipKitError,
    MediaInfo,
    build_card_command,
    build_concat_filter_command,
    build_trim_command,
    concat_videos,
    create_card,
    escape_filter_path,
    parse_size,
    parse_time,
    probe_media,
    trim_video,
)

HAS_FFMPEG = bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))


class TestHelpers(unittest.TestCase):
    def test_parse_size_valid(self) -> None:
        self.assertEqual(parse_size("1280x720"), (1280, 720))
        self.assertEqual(parse_size("1920X1080"), (1920, 1080))

    def test_parse_size_rejects_bad_or_odd(self) -> None:
        for bad in ("1280", "127x720", "0x720", "axb"):
            with self.subTest(bad=bad):
                with self.assertRaises(ClipKitError):
                    parse_size(bad)

    def test_parse_time(self) -> None:
        self.assertEqual(parse_time("12.5"), 12.5)
        self.assertEqual(parse_time("01:30"), 90.0)
        self.assertEqual(parse_time("01:02:03.5"), 3723.5)
        with self.assertRaises(ClipKitError):
            parse_time("-1")
        with self.assertRaises(ClipKitError):
            parse_time("1:2:3:4")

    def test_escape_filter_path_escapes_colons_and_quotes(self) -> None:
        escaped = escape_filter_path(Path("file'name.txt"))
        self.assertIn(r"\'", escaped)
        if ":" in str(Path("file'name.txt").resolve()):
            self.assertIn(r"\:", escaped)

    def test_build_card_command_includes_drawtext_when_text_file_given(self) -> None:
        cmd = build_card_command(
            Path("out.mp4"),
            duration=2.5,
            size="640x360",
            text_file=Path("title.txt"),
            font_path=Path("font.ttf"),
        )
        self.assertIn("-vf", cmd)
        vf = cmd[cmd.index("-vf") + 1]
        self.assertTrue(vf.startswith("drawtext="))
        self.assertIn("expansion=none", vf)

    def test_build_trim_command_rejects_end_and_duration(self) -> None:
        with self.assertRaises(ClipKitError):
            build_trim_command(Path("a.mp4"), Path("b.mp4"), start=1, end=5, duration=4)

    def test_build_trim_command_copy_places_ss_before_input(self) -> None:
        cmd = build_trim_command(
            Path("in.mp4"), Path("out.mp4"), start=2.0, end=5.0, copy=True
        )
        self.assertLess(cmd.index("-ss"), cmd.index("-i"))
        self.assertIn("-c", cmd)
        self.assertIn("copy", cmd)

    def test_build_concat_filter_synthesizes_silence_for_mixed_audio(self) -> None:
        clips = [
            MediaInfo("a.mp4", 2.0, 100, 640, 360, 30.0, "h264", "aac"),
            MediaInfo("b.mp4", 1.5, 100, 320, 240, 24.0, "h264", None),
        ]
        cmd = build_concat_filter_command(clips, Path("out.mp4"), size="640x360")
        self.assertIn("anullsrc=channel_layout=stereo:sample_rate=48000", cmd)
        fc = cmd[cmd.index("-filter_complex") + 1]
        self.assertIn("concat=n=2:v=1:a=1[outv][outa]", fc)


@unittest.skipUnless(HAS_FFMPEG, "ffmpeg/ffprobe not installed")
class TestFFmpegIntegration(unittest.TestCase):
    def test_card_trim_concat_probe_workflow(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            intro = root / "intro.mp4"
            outro = root / "outro.mp4"
            trimmed = root / "trimmed.mp4"
            final = root / "final.mp4"

            create_card(
                intro, title="Hello 100%!", duration=1.0, size="320x180", fps=24
            )
            create_card(outro, duration=1.0, size="320x180", fps=24, color="#1f2937")
            trim_video(intro, trimmed, start=0.0, duration=0.5)
            concat_videos([trimmed, outro], final, fps=24)

            info = probe_media(final)
            self.assertEqual((info.width, info.height), (320, 180))
            self.assertEqual(info.video_codec, "h264")
            self.assertEqual(info.audio_codec, "aac")
            self.assertAlmostEqual(info.duration, 1.5, delta=0.2)

            buf = io.StringIO()
            with redirect_stdout(buf):
                exit_code = main(["probe", str(final), "--json"])
            self.assertEqual(exit_code, 0)
            payload = json.loads(buf.getvalue())
            self.assertEqual(payload["video_codec"], "h264")
            self.assertTrue(payload["has_audio"])


if __name__ == "__main__":
    unittest.main()
