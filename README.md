# clipkit

A minimal, zero-dependency Python + FFmpeg CLI for everyday video creation tasks.

## Features

- **`card`** — Generate a solid-color title or end card MP4 (with optional centered text and silent stereo audio).
- **`trim`** — Cut a segment from a video by start time and end time or duration (frame-accurate re-encode or `--copy` stream copy).
- **`concat`** — Join multiple clips into one MP4 (auto-normalized resolution/FPS/audio or fast `--copy` demuxer mode).
- **`probe`** — Inspect duration, resolution, frame rate, codecs, and file size via `ffprobe`.

## Requirements

- Python 3.9+
- `ffmpeg` and `ffprobe` available on `PATH`

## Install

```bash
pip install -e .
```

You can also run it without installing:

```bash
PYTHONPATH=src python -m clipkit --help
```

## Quickstart

```bash
# 1. Create a 3-second intro title card
clipkit card intro.mp4 --title "Episode 01" --duration 3 --size 1280x720

# 2. Trim a clip from 00:05 to 00:15
clipkit trim raw.mp4 segment.mp4 --start 00:05 --end 00:15

# 3. Create an end card
clipkit card outro.mp4 --title "Thanks for watching" --duration 2 --color "#111827"

# 4. Concatenate clips into one normalized MP4
clipkit concat intro.mp4 segment.mp4 outro.mp4 -o final.mp4

# 5. Inspect the result
clipkit probe final.mp4 --json
```

## Development

```bash
ruff check .
ruff format --check .
PYTHONPATH=src python -m unittest discover -s tests -v
```

Integration tests run automatically when `ffmpeg` and `ffprobe` are available on `PATH`.

## License

[MIT](LICENSE)
