# Kenkui Audiobook Studio

A local web app that turns EPUB and PDF books into **multi-voice MP3 audiobooks**.
It finds who is speaking, gives each character their own neural voice, and builds
one `.mp3` file with chapter markers, title and author, and the cover art (M4B is available too, see `KENKUI_OUTPUT_FORMAT`).

Everything runs on your own computer. **No API keys and no paid services.**

## Requirements

| What | Why | Notes |
|---|---|---|
| Python 3.11–3.13 | runs the app | tested on 3.12 |
| ~1.5 GB disk | PyTorch (CPU) + the voice model | the model downloads automatically on first start (~200 MB) |
| Internet on first run | downloads the model from Hugging Face | after that it works offline |
| ffmpeg | encodes the MP3 | uses `ffmpeg` on PATH if present, otherwise the bundled `imageio-ffmpeg` |

## Setup

```powershell
py -3.12 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe app.py
```

Open http://127.0.0.1:5000. The status pill at the top right turns green once the voices have loaded.

## How it works

1. **Upload**: the whole book is parsed in reading order (EPUB spine and TOC, or PDF bookmarks).
2. **Characters**: speakers are found from dialogue tags (`"Hi," said Alice`, `Alice asked`).
   Untagged lines use the back-and-forth rule, and `"...," she said` goes to the character named just before.
   Anything left over is read by the **Other dialogue** voice.
3. **Cast**: choose one of 21 built-in voices per character. Preview plays a real line from the book.
4. **Render**: a background job narrates the chapters with progress, ETA and cancel. Each finished chapter is
   cached on disk, so re-running or resuming after a cancel skips the chapters already done.
5. **Encode**: ffmpeg packs everything into one 64 kbps mono MP3 with ID3 chapters, title/author tags and cover art.

## Speed

Measured on a 16-core laptop CPU (RTX 4050 not used):

| Setup | Speed |
|---|---|
| 1 process, 1 thread (pocket-tts default) | 1.3× real time |
| 1 process, 2 threads | 1.4× real time |
| **2 worker processes (default)** | **2.1× real time**: a 10-hour book takes about 5 hours |
| 4 worker processes | 2.3× real time, using twice the RAM |

Threads barely help because the generation loop is Python-bound, so parallel processes are the lever.
Re-running a book with the same cast reuses cached chapters almost instantly.

## Configuration (optional environment variables)

| Variable | Default | Purpose |
|---|---|---|
| `KENKUI_PORT` / `KENKUI_HOST` | `5000` / `127.0.0.1` | where the server listens |
| `KENKUI_WORKERS` | `2` | max chapters narrated in parallel. Each worker needs about 1 GB RAM; the app starts only as many as free RAM allows, and if a worker crashes it finishes the book in one process |
| `KENKUI_THREADS` | `2` | PyTorch threads per model |
| `KENKUI_QUANTIZE` | `0` | `1` = int8 model (less memory, but slower on the test laptop) |
| `KENKUI_DEVICE` | `cpu` | `cuda` if you install a CUDA build of PyTorch |
| `KENKUI_OUTPUT_FORMAT` | `mp3` | `mp3`, or `m4b` for an AAC audiobook file |
| `KENKUI_BITRATE` | `64k` | audio bitrate of the output |
| `KENKUI_MAX_UPLOAD_MB` | `200` | upload size limit |
| `KENKUI_WORK_DIR` | system temp | where uploads, cached chapters and finished audiobooks are stored |
| `HF_TOKEN` | – | only needed for voice cloning (see below) |

## Optional extras

- **Voice cloning (custom voices):** the cloning model is gated. Accept the terms at
  https://huggingface.co/kyutai/pocket-tts, then run `hf auth login` or set `HF_TOKEN`.
  The built-in voices work without this.
- **Scanned PDFs:** these have no text layer. Run them through OCR first (for example `ocrmypdf`).

## API

| Method | Path | Body / result |
|---|---|---|
| GET | `/api/status` | `{tts: loading\|ready\|error}` |
| POST | `/api/upload` | multipart `file` → chapters, roles, default cast, voices |
| GET | `/api/books/<id>/cover` | cover image |
| POST | `/api/preview` | `{voice, text}` → WAV |
| POST | `/api/generate` | `{book_id, voice_map, chapters, title, author}` → `{job_id}` |
| GET | `/api/jobs/<id>` | status, progress, ETA |
| POST | `/api/jobs/<id>/cancel` | stops after the current passage |
| GET | `/api/jobs/<id>/download` | the finished `.mp3` (or `.m4b`) |

## Frontend

The page is plain HTML, CSS and JS with no build step. It uses GSAP (ScrollTrigger, SplitText) and Lenis
smooth scrolling, served from `static/vendor/` so it also works offline. Animations respect the
operating system's reduced-motion setting.
