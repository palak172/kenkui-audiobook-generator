"""Kenkui Audiobook Studio: EPUB/PDF -> multi-voice MP3 (or M4B) audiobook, fully local.

Run:  .venv\\Scripts\\python.exe app.py   then open http://127.0.0.1:5000
"""

from __future__ import annotations

import hashlib
import json
import logging
import multiprocessing as mp
import os
import queue
import re
import shutil
import subprocess
import tempfile
import threading
import time
import uuid
import wave
from collections import OrderedDict
from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor, wait
from concurrent.futures.process import BrokenProcessPool
from pathlib import Path

from flask import Flask, Response, jsonify, request, send_file, send_from_directory

from book import NARRATOR, OTHER, WORDS_PER_MINUTE, Book, parse_book, plan_chapter, summarize_chapters
import workers
from engine import VOICE_IDS, VOICES, Cancelled, engine, write_chapter_wav

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("kenkui")

BASE_DIR = Path(__file__).resolve().parent
WORK_DIR = Path(os.getenv("KENKUI_WORK_DIR") or Path(tempfile.gettempdir()) / "kenkui_audiobook_app")
WORK_DIR.mkdir(parents=True, exist_ok=True)
MAX_UPLOAD_MB = int(os.getenv("KENKUI_MAX_UPLOAD_MB", "200"))
OUTPUT_FORMAT = os.getenv("KENKUI_OUTPUT_FORMAT", "mp3").lower().lstrip(".")  # mp3 | m4b
if OUTPUT_FORMAT not in ("mp3", "m4b"):
    OUTPUT_FORMAT = "mp3"
BITRATE = os.getenv("KENKUI_BITRATE", "64k")  # speech is clear at 48-64k mono
MIMETYPES = {"mp3": "audio/mpeg", "m4b": "audio/mp4"}

app = Flask(__name__, static_folder=str(BASE_DIR / "static"), static_url_path="")
app.config["MAX_CONTENT_LENGTH"] = MAX_UPLOAD_MB * 1024 * 1024

BOOKS: dict[str, Book] = {}
JOBS: dict[str, dict] = {}
JOB_QUEUE: "queue.Queue[str]" = queue.Queue()
PREVIEW_CACHE: "OrderedDict[tuple[str, str], bytes]" = OrderedDict()
PREVIEW_CACHE_SIZE = 64
DEFAULT_PREVIEW = "The old house stood at the end of the lane, and nobody had lived there for years."


# --------------------------------------------------------------------------- helpers


def ffmpeg_exe() -> str:
    exe = os.getenv("FFMPEG_BINARY") or shutil.which("ffmpeg")
    if exe:
        return exe
    import imageio_ffmpeg

    return imageio_ffmpeg.get_ffmpeg_exe()


def safe_name(name: str) -> str:
    name = re.sub(r"[^\w\-. ]+", "", name).strip(" .")
    return name[:100] or "audiobook"


def default_cast(characters: list[dict]) -> dict[str, str]:
    """Give each role a distinct voice, matching detected gender where possible."""
    cast = {NARRATOR: "alba", OTHER: "jean"}
    pools = {
        g: [v["id"] for v in VOICES if v["gender"] == g and v["id"] not in cast.values()]
        for g in ("male", "female")
    }
    used = {"male": 0, "female": 0}
    for n, c in enumerate(characters):
        g = c["gender"] if c["gender"] in pools else ("male" if n % 2 == 0 else "female")
        cast[c["name"]] = pools[g][used[g] % len(pools[g])]
        used[g] += 1
    return cast


# --------------------------------------------------------------------------- routes


@app.route("/")
def index():
    return send_from_directory(app.static_folder, "index.html")


@app.route("/api/status")
def status():
    return jsonify({"tts": engine.state, "error": engine.error, "device": engine.device})


@app.errorhandler(413)
def too_large(_e):
    return jsonify({"error": f"File too large (limit {MAX_UPLOAD_MB} MB)."}), 413


@app.route("/api/upload", methods=["POST"])
def upload_book():
    file = request.files.get("file")
    if not file or not file.filename:
        return jsonify({"error": "No file uploaded."}), 400
    ext = Path(file.filename).suffix.lower()
    if ext not in {".epub", ".pdf"}:
        return jsonify({"error": "Unsupported file type. Please upload an .epub or .pdf file."}), 400

    book_id = uuid.uuid4().hex[:12]
    book_dir = WORK_DIR / book_id
    book_dir.mkdir(parents=True, exist_ok=True)
    src = book_dir / f"source{ext}"
    file.save(str(src))

    try:
        book = parse_book(src)
    except Exception as exc:
        log.exception("Failed to parse %s", file.filename)
        shutil.rmtree(book_dir, ignore_errors=True)
        return jsonify({"error": f"Could not read this book: {exc}"}), 400

    if not book.chapters:
        shutil.rmtree(book_dir, ignore_errors=True)
        msg = "No readable text found."
        if ext == ".pdf":
            msg += " This looks like a scanned/image PDF; run it through OCR first."
        return jsonify({"error": msg}), 400

    if book.title == src.stem:
        book.title = Path(file.filename).stem
    BOOKS[book_id] = book

    notice = ""
    if ext == ".pdf":
        notice = "PDF layout is approximate: headers, footers and columns may not be detected perfectly."
    if not book.characters:
        notice = (notice + " " if notice else "") + (
            "No tagged dialogue speakers were found, so the narrator and the "
            "'Other dialogue' voice will read the book."
        )

    words = sum(c.words for c in book.chapters)
    return jsonify({
        "book_id": book_id,
        "filename": file.filename,
        "title": book.title,
        "author": book.author,
        "has_cover": book.cover is not None,
        "notice": notice,
        "chapters": summarize_chapters(book),
        "total_minutes": round(words / WORDS_PER_MINUTE),
        "roles": [
            {"name": NARRATOR, "lines": None, "gender": "unknown", "sample": ""},
            *book.characters,
            {"name": OTHER, "lines": None, "gender": "unknown", "sample": ""},
        ],
        "cast": default_cast(book.characters),
        "voices": VOICES,
        "tts": engine.state,
        "format": OUTPUT_FORMAT,
    })


@app.route("/api/books/<book_id>/cover")
def book_cover(book_id: str):
    book = BOOKS.get(book_id)
    if not book or not book.cover:
        return jsonify({"error": "No cover."}), 404
    mime = "image/png" if book.cover_ext == "png" else "image/jpeg"
    return Response(book.cover, mimetype=mime, headers={"Cache-Control": "private, max-age=86400"})


@app.route("/api/preview", methods=["POST"])
def preview_voice():
    data = request.get_json(silent=True) or {}
    voice = data.get("voice") if data.get("voice") in VOICE_IDS else "alba"
    text = (data.get("text") or "").strip()[:240] or DEFAULT_PREVIEW

    key = (voice, text)
    wav = PREVIEW_CACHE.get(key)
    if wav is None:
        try:
            engine.wait_ready(timeout=300)
            wav = engine.to_wav_bytes(engine.synthesize(voice, text))
        except Exception as exc:
            return jsonify({"error": str(exc)}), 503
        PREVIEW_CACHE[key] = wav
        if len(PREVIEW_CACHE) > PREVIEW_CACHE_SIZE:
            PREVIEW_CACHE.popitem(last=False)
    PREVIEW_CACHE.move_to_end(key)
    return Response(wav, mimetype="audio/wav", headers={"Cache-Control": "private, max-age=3600"})


@app.route("/api/generate", methods=["POST"])
def generate_audiobook():
    data = request.get_json(silent=True) or {}
    book_id = data.get("book_id")
    book = BOOKS.get(book_id)
    if not book:
        return jsonify({"error": "Book not found. Please upload it again."}), 400

    voice_map = {k: v for k, v in (data.get("voice_map") or {}).items() if v in VOICE_IDS}
    chapters = data.get("chapters")
    if not isinstance(chapters, list) or not chapters:
        chapters = list(range(len(book.chapters)))
    chapters = sorted({int(i) for i in chapters if 0 <= int(i) < len(book.chapters)})
    if not chapters:
        return jsonify({"error": "Select at least one chapter."}), 400

    job_id = uuid.uuid4().hex[:12]
    JOBS[job_id] = {
        "id": job_id,
        "book_id": book_id,
        "title": (data.get("title") or book.title).strip()[:200],
        "author": (data.get("author") or book.author).strip()[:200],
        "voice_map": voice_map,
        "chapters": chapters,
        "status": "queued",
        "message": "Waiting in queue...",
        "progress": 0.0,
        "current_chapter": None,
        "eta_seconds": None,
        "output": None,
        "filename": None,
        "error": None,
        "created": time.time(),
        "cancel": threading.Event(),
    }
    JOB_QUEUE.put(job_id)
    return jsonify({"job_id": job_id})


@app.route("/api/jobs/<job_id>")
def job_status(job_id: str):
    job = JOBS.get(job_id)
    if not job:
        return jsonify({"error": "Job not found."}), 404
    return jsonify({k: v for k, v in job.items() if k not in ("cancel", "output", "voice_map")} | {
        "download_url": f"/api/jobs/{job_id}/download" if job["status"] == "done" else None,
    })


@app.route("/api/jobs/<job_id>/cancel", methods=["POST"])
def cancel_job(job_id: str):
    job = JOBS.get(job_id)
    if not job:
        return jsonify({"error": "Job not found."}), 404
    job["cancel"].set()
    if job["status"] == "queued":
        job["status"], job["message"] = "cancelled", "Cancelled."
    return jsonify({"ok": True})


@app.route("/api/jobs/<job_id>/download")
def download_job(job_id: str):
    job = JOBS.get(job_id)
    if not job or job["status"] != "done" or not job["output"] or not Path(job["output"]).exists():
        return jsonify({"error": "File not found."}), 404
    return send_file(job["output"], as_attachment=True, download_name=job["filename"],
                     mimetype=MIMETYPES.get(Path(job["output"]).suffix.lstrip("."), "application/octet-stream"))


# --------------------------------------------------------------------------- rendering


WORKERS = int(os.getenv("KENKUI_WORKERS", "0") or 0) or (2 if (os.cpu_count() or 1) >= 4 else 1)
WORKER_RAM_GB = 1.1  # one Pocket TTS model process at peak
RAM_RESERVE_GB = 1.0  # left for the OS and other apps
_pool: ProcessPoolExecutor | None = None
_pool_size = 0
_pool_lock = threading.Lock()
_progress_callbacks: dict = {}


def _drain_progress(q) -> None:
    """Forward (job_id, chars) progress messages from worker processes to their job."""
    while True:
        try:
            job_id, n = q.get()
        except (EOFError, OSError):
            return
        cb = _progress_callbacks.get(job_id)
        if cb:
            cb(n)


def available_ram_gb() -> float | None:
    """Free physical memory in GB, or None if it can't be read."""
    try:
        if os.name == "nt":
            import ctypes

            class MemStatus(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                            ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                            ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                            ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                            ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]

            st = MemStatus()
            st.dwLength = ctypes.sizeof(MemStatus)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st))
            return st.ullAvailPhys / 1024**3
        return os.sysconf("SC_AVPHYS_PAGES") * os.sysconf("SC_PAGE_SIZE") / 1024**3
    except Exception:
        return None


def affordable_workers() -> int:
    """How many worker processes fit in free RAM right now (capped by KENKUI_WORKERS)."""
    free = available_ram_gb()
    if free is None:
        return WORKERS
    return max(1, min(WORKERS, int((free - RAM_RESERVE_GB) / WORKER_RAM_GB)))


def get_pool() -> ProcessPoolExecutor | None:
    """The worker pool, or None when there isn't enough free RAM for 2+ workers."""
    global _pool, _pool_size
    with _pool_lock:
        if _pool is None:
            size = affordable_workers()
            if size < 2:
                log.info("Not enough free RAM for parallel workers (%.1f GB free); narrating in one process",
                         available_ram_gb() or 0)
                return None
            ctx = mp.get_context("spawn")
            q = ctx.Queue()
            _pool = ProcessPoolExecutor(
                size, mp_context=ctx, initializer=workers.init,
                initargs=(engine.threads, engine.language, engine.quantize, q),
            )
            _pool_size = size
            threading.Thread(target=_drain_progress, args=(q,), name="progress", daemon=True).start()
        return _pool


def reset_pool() -> None:
    global _pool
    with _pool_lock:
        if _pool is not None:
            _pool.shutdown(wait=False, cancel_futures=True)
        _pool = None


def chapter_cache_path(book_dir: Path, plan) -> Path:
    """Chapters are cached by a hash of their text and voices, so re-runs and resumes skip them."""
    key = hashlib.sha1(json.dumps(plan, ensure_ascii=False).encode("utf-8")).hexdigest()[:16]
    cache_dir = book_dir / "cache"
    cache_dir.mkdir(exist_ok=True)
    return cache_dir / f"{key}.wav"


def render_parallel(job: dict, book: Book, book_dir: Path, pool, pending, parts, on_chars) -> None:
    """Narrate chapters across the worker pool. Raises BrokenProcessPool if a worker dies."""
    cancel_file = book_dir / f"cancel_{job['id']}"
    cancel_file.unlink(missing_ok=True)
    _progress_callbacks[job["id"]] = on_chars
    job["current_chapter"] = None
    job["message"] = f"Narrating {len(pending)} chapters, {_pool_size} at a time..."
    futures = {
        pool.submit(workers.render, job["id"], plan, str(out), str(cancel_file)): (n, i, out)
        for n, i, plan, out in pending
    }
    remaining = set(futures)
    finished_count = 0
    try:
        while remaining:
            done, remaining = wait(remaining, timeout=0.5, return_when=FIRST_COMPLETED)
            if job["cancel"].is_set():
                cancel_file.touch()
            for f in done:
                n, i, out = futures[f]
                parts[n] = (book.chapters[i].title, out, f.result())
                finished_count += 1
            if job["progress"] > 0:
                job["message"] = (
                    f"Narrated {finished_count} of {len(pending)} chapters ({_pool_size} at a time)"
                )
    except BaseException as exc:
        cancel_file.touch()  # stop the other workers at their next passage
        for f in remaining:
            f.cancel()
        wait(remaining, timeout=120)
        if isinstance(exc, BrokenProcessPool):
            reset_pool()
        raise
    finally:
        _progress_callbacks.pop(job["id"], None)
        cancel_file.unlink(missing_ok=True)


def encode_audiobook(job: dict, book: Book, book_dir: Path, parts: list[tuple[str, Path, int]]) -> Path:
    """Join the chapter WAVs into one MP3 (ID3 chapters + cover) or M4B (MP4 chapters + cover)."""
    sr = engine.sample_rate
    work = book_dir / f"job_{job['id']}"
    work.mkdir(exist_ok=True)

    concat = work / "list.txt"
    concat.write_text("".join(f"file '{p.as_posix()}'\n" for _, p, _ in parts), encoding="utf-8")

    def esc(s: str) -> str:
        return re.sub(r"([=;#\\\n])", r"\\\1", s)

    meta = [";FFMETADATA1", f"title={esc(job['title'])}", f"album={esc(job['title'])}",
            f"artist={esc(job['author'])}", f"album_artist={esc(job['author'])}", "genre=Audiobook"]
    t = 0
    for title, _, frames in parts:
        end = t + round(frames * 1000 / sr)
        meta += ["[CHAPTER]", "TIMEBASE=1/1000", f"START={t}", f"END={end}", f"title={esc(title)}"]
        t = end
    meta_file = work / "meta.txt"
    meta_file.write_text("\n".join(meta) + "\n", encoding="utf-8")

    out = book_dir / f"{safe_name(job['title'])}.{OUTPUT_FORMAT}"
    base = [ffmpeg_exe(), "-hide_banner", "-loglevel", "error", "-y",
            "-f", "concat", "-safe", "0", "-i", str(concat), "-i", str(meta_file)]
    if OUTPUT_FORMAT == "mp3":
        # ID3v2.3 is read by nearly every player; ffmpeg writes the chapters as ID3 CHAP frames.
        codec = ["-c:a", "libmp3lame", "-b:a", BITRATE, "-ac", "1", "-id3v2_version", "3", "-f", "mp3"]
    else:
        codec = ["-c:a", "aac", "-b:a", BITRATE, "-ac", "1", "-movflags", "+faststart", "-f", "ipod"]
    audio_opts = ["-map", "0:a", "-map_metadata", "1", "-map_chapters", "1", *codec]

    cmd = base + audio_opts + [str(out)]
    if book.cover:
        cover = work / f"cover.{book.cover_ext}"
        cover.write_bytes(book.cover)
        cmd = base + ["-i", str(cover)] + audio_opts[:2] + ["-map", "2:v", "-c:v", "copy",
              "-disposition:v:0", "attached_pic"] + audio_opts[2:] + [str(out)]

    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0 and book.cover:  # some cover formats are rejected; retry without art
        log.warning("Cover embedding failed, retrying without cover: %s", res.stderr.strip()[-300:])
        res = subprocess.run(base + audio_opts + [str(out)], capture_output=True, text=True)
    if res.returncode != 0:
        raise RuntimeError(f"ffmpeg failed: {res.stderr.strip()[-500:]}")
    shutil.rmtree(work, ignore_errors=True)
    return out


def run_job(job: dict) -> None:
    book = BOOKS[job["book_id"]]
    book_dir = WORK_DIR / job["book_id"]
    voice_map = {NARRATOR: "alba", **job["voice_map"]}

    job["status"], job["message"] = "loading", "Loading the voice model (first run downloads ~200 MB)..."
    engine.wait_ready()

    plans = [(i, plan_chapter(book.chapters[i], voice_map)) for i in job["chapters"]]
    total_chars = sum(len(t) for _, plan in plans for _, t, _ in plan) or 1
    done_chars = 0
    synth_chars = 0
    synth_start = time.time()

    lock = threading.Lock()

    def on_chars(n: int, cached: bool = False):
        nonlocal done_chars, synth_chars
        with lock:
            done_chars += n
            job["progress"] = round(min(0.97, 0.97 * done_chars / total_chars), 4)
            if not cached:
                synth_chars += n
                rate = synth_chars / max(1e-6, time.time() - synth_start)
                job["eta_seconds"] = int(max(0, total_chars - done_chars) / rate) if rate > 0 else None

    job["status"] = "synthesizing"
    parts: list = [None] * len(plans)
    pending = []
    for n, (i, plan) in enumerate(plans):
        out = chapter_cache_path(book_dir, plan)
        if out.exists():
            with wave.open(str(out), "rb") as wf:
                parts[n] = (book.chapters[i].title, out, wf.getnframes())
            on_chars(sum(len(t) for _, t, _ in plan), cached=True)
        else:
            pending.append((n, i, plan, out))

    pool = get_pool() if WORKERS > 1 and len(pending) > 1 else None
    if pool is not None:
        try:
            render_parallel(job, book, book_dir, pool, pending, parts, on_chars)
        except BrokenProcessPool:
            # A worker died (usually the OS ran out of memory). Finished chapters are cached;
            # narrate the rest in this process instead of failing the whole book.
            log.warning("A narration worker crashed; finishing job %s in the main process", job["id"])
            job["message"] = "A narration worker stopped (low memory?). Continuing in one process..."

    todo = [p for p in pending if parts[p[0]] is None]
    for k, (n, i, plan, out) in enumerate(todo, 1):
        title = book.chapters[i].title
        if out.exists():  # finished by a worker just before the pool broke
            with wave.open(str(out), "rb") as wf:
                parts[n] = (title, out, wf.getnframes())
            continue
        job["current_chapter"] = title
        job["message"] = f"Narrating chapter {k} of {len(todo)}: {title}"
        frames = write_chapter_wav(out, engine.sample_rate, plan, engine.synthesize, job["cancel"].is_set, on_chars)
        parts[n] = (title, out, frames)

    job["status"], job["message"], job["eta_seconds"] = "encoding", f"Encoding {OUTPUT_FORMAT.upper()} with chapters...", None
    out = encode_audiobook(job, book, book_dir, parts)
    job["output"], job["filename"] = str(out), out.name
    total_sec = sum(f for _, _, f in parts) / engine.sample_rate
    job["progress"] = 1.0
    job["status"] = "done"
    job["message"] = (
        f"Done: {out.name} ({total_sec / 60:.1f} min of audio, "
        f"{len(parts)} chapter{'' if len(parts) == 1 else 's'})."
    )


def worker() -> None:
    while True:
        job_id = JOB_QUEUE.get()
        job = JOBS.get(job_id)
        if not job or job["status"] == "cancelled":
            continue
        started = time.time()
        try:
            run_job(job)
            log.info("Job %s finished in %.0fs", job_id, time.time() - started)
        except Cancelled:
            job["status"], job["message"] = "cancelled", "Cancelled. Finished chapters are cached and reused next time."
        except Exception as exc:
            log.exception("Job %s failed", job_id)
            job["status"], job["error"] = "error", str(exc)
            job["message"] = f"Failed: {exc}"


def prewarm_workers() -> None:
    """Once the main model is downloaded, start the worker pool so the first render starts at once."""
    try:
        engine.wait_ready()
        pool = get_pool()
        if pool is None:
            return
        for f in [pool.submit(workers.ping) for _ in range(_pool_size)]:
            f.result()
        log.info("%d narration workers ready", _pool_size)
    except Exception:
        log.warning("Could not pre-start narration workers", exc_info=True)


# Spawned worker processes re-import the main script as "__mp_main__". They must not
# start a model, a job thread or a pool of their own (that would spawn processes
# recursively), so only the real server does this. mp.parent_process() can't be used:
# it is not set yet while that import runs.
if __name__ != "__mp_main__":
    threading.Thread(target=worker, name="audiobook-worker", daemon=True).start()
    engine.start_loading()
    if WORKERS > 1:
        threading.Thread(target=prewarm_workers, name="prewarm", daemon=True).start()


if __name__ == "__main__":
    host = os.getenv("KENKUI_HOST", "127.0.0.1")
    port = int(os.getenv("KENKUI_PORT", "5000"))
    log.info("Open http://%s:%d  (%d narration worker%s)", host, port, WORKERS, "" if WORKERS == 1 else "s")
    app.run(host=host, port=port, debug=False, threaded=True)
