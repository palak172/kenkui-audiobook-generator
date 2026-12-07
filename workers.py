"""Worker processes that narrate chapters in parallel.

Pocket TTS generation is a Python-heavy autoregressive loop, so threads do not
scale (the GIL serialises them). Separate processes do. Measured on a 16-core
laptop: 1 process 1.39x real time, 2 processes 2.12x, 4 processes 2.34x.

This module runs inside spawned child processes. Keep its imports light and free
of side effects.
"""

from __future__ import annotations

import logging
from pathlib import Path

from engine import VOICE_IDS, write_chapter_wav, tensor_to_pcm

_model = None
_voices: dict = {}
_progress = None


def init(threads: int, language: str, quantize: bool, progress_queue) -> None:
    global _model, _progress
    logging.disable(logging.WARNING)
    import torch
    from pocket_tts import TTSModel

    _model = TTSModel.load_model(language=language, quantize=quantize)
    torch.set_num_threads(threads)
    _progress = progress_queue


def ping() -> bool:
    """No-op used to start (and load the model in) each worker ahead of the first job."""
    return _model is not None


def _synth(voice: str, text: str):
    if voice not in VOICE_IDS:
        voice = "alba"
    state = _voices.get(voice)
    if state is None:
        state = _voices[voice] = _model.get_state_for_audio_prompt(voice)
    return tensor_to_pcm(_model.generate_audio(state, text, copy_state=True))


def render(job_id: str, plan, out_path: str, cancel_path: str) -> int:
    cancel = Path(cancel_path)
    return write_chapter_wav(
        Path(out_path),
        _model.sample_rate,
        plan,
        _synth,
        should_stop=cancel.exists,
        on_chars=lambda n: _progress.put((job_id, n)),
    )
