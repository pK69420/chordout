"""The three pretrained models. Each is imported inside its function because they load slowly."""

from pathlib import Path

import numpy as np

from chordout.song import Chord


def recognise_chords(path: Path) -> list[Chord]:
    from lv_chordia.chord_recognition import chord_recognition

    # lv-chordia looks for relative paths in its own install folder.
    found = chord_recognition(audio_path=str(path.resolve()), chord_dict_name="submission")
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

    device = "mps" if torch.backends.mps.is_available() else "cpu"
    separator = Separator("htdemucs", device=device)
    # Not separate_audio_file: it keeps MP3 padding, so stems lag the beats and chords by 25 ms.
    audio, sr = soundfile.read(path, dtype="float32", always_2d=True)
    wav = convert_audio(torch.from_numpy(audio.T), sr, separator.samplerate, separator.audio_channels)
    _, stems = separator.separate_tensor(wav)
    vocals = stems.pop("vocals")
    return vocals.numpy(), sum(stems.values()).numpy(), separator.samplerate
