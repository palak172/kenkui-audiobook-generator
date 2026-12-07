"""Local text-to-speech engine built on Kyutai Pocket TTS (runs on CPU, no API key).

The model is loaded once in a background thread at startup. Voice states are
cached, and a lock serialises synthesis (the model is not thread-safe) one
segment at a time, so voice previews can still run during a long book render.
"""

from __future__ import annotations

import io
import logging
import os
import threading
import wave
from pathlib import Path

import numpy as np

log = logging.getLogger("kenkui.engine")

# Built-in English voices shipped with Pocket TTS. These work without a
# Hugging Face account. Cloning your own voice needs the gated model.
VOICES = [
    {"id": "alba", "name": "Alba", "gender": "female"},
    {"id": "marius", "name": "Marius", "gender": "male"},
    {"id": "javert", "name": "Javert", "gender": "male"},
    {"id": "jean", "name": "Jean", "gender": "male"},
    {"id": "fantine", "name": "Fantine", "gender": "female"},
    {"id": "cosette", "name": "Cosette", "gender": "female"},
    {"id": "eponine", "name": "Eponine", "gender": "female"},
    {"id": "azelma", "name": "Azelma", "gender": "female"},
    {"id": "anna", "name": "Anna", "gender": "female"},
    {"id": "vera", "name": "Vera", "gender": "female"},
    {"id": "charles", "name": "Charles", "gender": "male"},
    {"id": "paul", "name": "Paul", "gender": "male"},
    {"id": "george", "name": "George", "gender": "male"},
    {"id": "mary", "name": "Mary", "gender": "female"},
    {"id": "jane", "name": "Jane", "gender": "female"},
    {"id": "michael", "name": "Michael", "gender": "male"},
    {"id": "eve", "name": "Eve", "gender": "female"},
    {"id": "bill_boerst", "name": "Bill", "gender": "male"},
    {"id": "peter_yearsley", "name": "Peter", "gender": "male"},
    {"id": "stuart_bell", "name": "Stuart", "gender": "male"},
    {"id": "caro_davy", "name": "Caro", "gender": "female"},
]
VOICE_IDS = {v["id"] for v in VOICES}

# Pocket TTS pins torch to 1 thread on import. Measured on a 16-core laptop:
# 1 thread 1.31x real time, 2 threads 1.41x, 8 threads 1.29x. So 2 is the default.
DEFAULT_THREADS = 2
CHAPTER_TAIL_MS = 1500  # silence after each chapter


class Cancelled(Exception):
    pass


def write_chapter_wav(out: Path, sample_rate: int, plan, synth, should_stop, on_chars) -> int:
    """Render a chapter plan [(voice, text, pause_ms)] to a WAV file. Returns the frame count.

    Writes to a .part file and renames it at the end, so a half-written chapter is never
    mistaken for a cached one.
    """
    if should_stop():
        raise Cancelled()
    tmp = out.with_suffix(".part")
    frames = 0
    try:
        with wave.open(str(tmp), "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(sample_rate)
            for voice, text, pause in plan:
                if should_stop():
                    raise Cancelled()
                gap = np.zeros(int(sample_rate * pause / 1000), dtype=np.int16)
                pcm = synth(voice, text)
                wf.writeframes(gap.tobytes())
                wf.writeframes(pcm.tobytes())
                frames += len(gap) + len(pcm)
                on_chars(len(text))
            tail = np.zeros(int(sample_rate * CHAPTER_TAIL_MS / 1000), dtype=np.int16)
            wf.writeframes(tail.tobytes())
            frames += len(tail)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    tmp.replace(out)
    return frames


def tensor_to_pcm(audio) -> np.ndarray:
    audio = audio.detach().float().cpu().reshape(-1).clamp_(-1.0, 1.0).numpy()
    return (audio * 32767.0).astype(np.int16)


class TTSEngine:
    def __init__(self) -> None:
        self.language = os.getenv("KENKUI_TTS_LANGUAGE", "english")
        self.device = os.getenv("KENKUI_DEVICE", "cpu")
        self.quantize = os.getenv("KENKUI_QUANTIZE", "0") == "1"
        self.threads = int(os.getenv("KENKUI_THREADS", "0") or 0) or DEFAULT_THREADS

        self._model = None
        self._voices: dict[str, object] = {}
        self._lock = threading.Lock()
        self._ready = threading.Event()
        self.state = "idle"  # idle | loading | ready | error
        self.error: str | None = None

    # ------------------------------------------------------------------ lifecycle
    def start_loading(self) -> None:
        if self.state in ("loading", "ready"):
            return
        self.state = "loading"
        threading.Thread(target=self._load, name="tts-loader", daemon=True).start()

    def _load(self) -> None:
        try:
            import torch
            from pocket_tts import TTSModel

            log.info("Loading Pocket TTS (%s, device=%s, quantize=%s)...", self.language, self.device, self.quantize)
            model = TTSModel.load_model(language=self.language, quantize=self.quantize)
            torch.set_num_threads(self.threads)  # after import: pocket_tts sets 1 on import
            if self.device != "cpu":
                if self.device.startswith("cuda") and not torch.cuda.is_available():
                    log.warning("KENKUI_DEVICE=%s but CUDA is not available; using CPU", self.device)
                else:
                    model = model.to(self.device)
            model.eval()
            self._model = model
            self.sample_rate = model.sample_rate
            self.state = "ready"
            log.info("Pocket TTS ready (sample rate %d Hz)", self.sample_rate)
        except Exception as exc:  # surfaced to the UI via /api/status
            log.exception("Failed to load TTS model")
            self.error = f"{type(exc).__name__}: {exc}"
            self.state = "error"
        finally:
            self._ready.set()

    def wait_ready(self, timeout: float | None = None) -> None:
        self.start_loading()
        self._ready.wait(timeout)
        if self.state != "ready":
            raise RuntimeError(self.error or "TTS model is still loading")

    # ------------------------------------------------------------------ synthesis
    def _voice_state(self, voice_id: str):
        if voice_id not in VOICE_IDS:
            voice_id = "alba"
        state = self._voices.get(voice_id)
        if state is None:
            state = self._model.get_state_for_audio_prompt(voice_id)
            self._voices[voice_id] = state
        return state

    def synthesize(self, voice_id: str, text: str) -> np.ndarray:
        """Return 16-bit mono PCM for `text`, spoken by `voice_id`."""
        self.wait_ready()
        text = text.strip()
        if not text:
            return np.zeros(0, dtype=np.int16)
        with self._lock:
            state = self._voice_state(voice_id)
            audio = self._model.generate_audio(state, text, copy_state=True)
        return tensor_to_pcm(audio)

    def silence(self, ms: int) -> np.ndarray:
        return np.zeros(int(self.sample_rate * ms / 1000), dtype=np.int16)

    def to_wav_bytes(self, pcm: np.ndarray) -> bytes:
        buf = io.BytesIO()
        with wave.open(buf, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(self.sample_rate)
            wf.writeframes(pcm.tobytes())
        return buf.getvalue()


engine = TTSEngine()
