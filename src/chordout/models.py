"""The four pretrained models. Each is imported inside its function because they load slowly."""

import io
import logging
import math
import os
import sys
import warnings
from contextlib import redirect_stderr
from pathlib import Path

import numpy as np

from chordout.song import Chord

# swift-f0's onnxruntime reports usage to Microsoft unless this is set before it is imported.
os.environ["ORT_DISABLE_TELEMETRY"] = "1"


def recognise_chords(path: Path) -> list[Chord]:
    # pydub, which lv-chordia imports, has invalid escapes that Python reports on first import.
    warnings.filterwarnings("ignore", category=SyntaxWarning, module=".*pydub")
    from lv_chordia.chord_recognition import chord_recognition

    # lv-chordia prints a progress line per model to stderr; pass on everything else.
    printed = io.StringIO()
    try:
        with redirect_stderr(printed):
            # lv-chordia looks for relative paths in its own install folder.
            found = chord_recognition(audio_path=str(path.resolve()), chord_dict_name="submission")
    finally:
        sys.stderr.writelines(
            line for line in printed.getvalue().splitlines(True) if not line.startswith("Inference: ")
        )
    return [Chord(c["start_time"], c["end_time"], c["chord"]) for c in found]


def find_beats(audio: np.ndarray, sr: int) -> tuple[list[float], list[float]]:
    """Beats and downbeats of mono audio."""
    from beat_this.inference import Audio2Beats

    beats, downbeats = Audio2Beats("final0", device="cpu", dbn=False)(audio, sr)
    return beats.tolist(), downbeats.tolist()


def separate(path: Path) -> tuple[np.ndarray, np.ndarray, int]:
    """Vocals, instrumental (both channels-first) and their sample rate."""
    import soundfile
    import torch
    from demucs.api import Separator
    from demucs.audio import convert_audio

    # Advice from huggingface.co to sign in, which downloading the model doesn't need.
    logging.getLogger("huggingface_hub.utils._http").addFilter(
        lambda record: "unauthenticated requests" not in record.getMessage()
    )
    device = "mps" if torch.backends.mps.is_available() else "cpu"
    separator = Separator("htdemucs", device=device)
    # Not separate_audio_file: it keeps MP3 padding, so stems lag the beats and chords by 25 ms.
    audio, sr = soundfile.read(path, dtype="float32", always_2d=True)
    wav = convert_audio(torch.from_numpy(audio.T), sr, separator.samplerate, separator.audio_channels)
    _, stems = separator.separate_tensor(wav)
    vocals = stems.pop("vocals")
    return vocals.numpy(), sum(stems.values()).numpy(), separator.samplerate


def track_pitch(audio: np.ndarray, sr: int):
    """Pitch, confidence and loudness of mono audio every 16 ms, as swift-f0's PitchResult."""
    from swift_f0 import SwiftF0

    return SwiftF0().detect(audio, sr)


def split_notes(pitch, hold_ms: float) -> list[tuple[float, float, float]]:
    """Start, end and unrounded MIDI pitch of each note in a `track_pitch` result."""
    from swift_f0 import segment_notes

    # Rounded to the ms, or float error makes touching notes overlap.
    return [(round(note.start, 3), round(note.end, 3), 69 + 12 * math.log2(note.pitch_hz / 440))
            for note in segment_notes(pitch, pitch_hold_ms=hold_ms)]
