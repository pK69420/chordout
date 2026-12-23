"""The six pretrained models. Each is imported inside its function because they load slowly."""

import errno
import http.client
import io
import logging
import os
import random
import shutil
import sys
import warnings
from contextlib import redirect_stderr
from pathlib import Path

import numpy as np

from chordout.song import Chord, Note

GAME = "GAME-1.0.3-medium-onnx"
GAME_URL = f"https://github.com/openvpi/GAME/releases/download/v1.0.3/{GAME}.zip"
GAME_SHA256 = "5b7a21e64c6310efac399f5d12838fffa70565be162436b5a4a65f290721e7d8"
GAME_PARTS = "encoder", "dur2bd", "segmenter", "bd2dur", "estimator"
# How likely a note edge must be: the detailed melody takes more of them than the simple one.
BOUNDARY_THRESHOLDS = 0.05, 0.2
SUNG_THRESHOLD = 0.2  # how likely it must be that a note is sung
SAMPLING_STEPS = 8


class ModelError(Exception):
    """A model can't be used; the message is for the user."""


# onnxruntime reports usage to Microsoft unless this is set before it is imported.
os.environ["ORT_DISABLE_TELEMETRY"] = "1"


def _not_downloaded(model: str, error: Exception) -> ModelError:
    if getattr(error, "errno", None) in (errno.ENOSPC, errno.EDQUOT, errno.EACCES, errno.EPERM, errno.EROFS):
        return ModelError(f"can't save the {model} model ({error})")
    return ModelError(f"can't download the {model} model ({error}); it is needed once, "
                      "so connect to the internet and run chordout again")


def _say_download(model: str, source: str, megabytes: int) -> None:
    print(f"Downloading the {model} model from {source} ({megabytes} MB, only once)...", flush=True)


def recognise_chords(path: Path) -> list[Chord]:
    # pydub, which lv-chordia imports, has invalid escapes that Python reports on first import.
    warnings.filterwarnings("ignore", category=SyntaxWarning, module=".*pydub")
    warnings.filterwarnings("ignore", category=RuntimeWarning, message="Couldn't find ff")  # only for other formats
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
    from torch.hub import get_dir

    if not Path(get_dir(), "checkpoints", "beat_this-final0.ckpt").exists():
        _say_download("beat", "cloud.cp.jku.at", 81)
    try:
        find = Audio2Beats("final0", device="cpu", dbn=False)
    except ValueError as error:  # beat-this puts this in place of the real problem
        if isinstance(error.__context__, (OSError, http.client.HTTPException)):
            raise _not_downloaded("beat", error.__context__) from error
        raise
    beats, downbeats = find(audio, sr)
    return beats.tolist(), downbeats.tolist()


def separate(path: Path) -> tuple[np.ndarray, np.ndarray, int]:
    """Vocals, instrumental (both channels-first) and their sample rate."""
    import soundfile
    import torch
    from demucs.api import Separator
    from demucs.audio import convert_audio
    from huggingface_hub import try_to_load_from_cache

    # Advice to sign in, which downloading the model doesn't need, and two lines per retry without internet.
    logging.getLogger("huggingface_hub.utils._http").setLevel(logging.ERROR)
    # Its second source, used when the first can't be reached, keeps it in another place.
    if not (try_to_load_from_cache("adefossez/HTDemucs", "955717e8.safetensors")
            or Path(torch.hub.get_dir(), "checkpoints", "955717e8-8726e21a.th").exists()):
        _say_download("voice", "huggingface.co", 84)
    device = "mps" if torch.backends.mps.is_available() else "cpu"
    try:
        separator = Separator("htdemucs", device=device)
    except (OSError, http.client.HTTPException) as error:
        raise _not_downloaded("voice", error) from error
    # Not separate_audio_file: it keeps MP3 padding, so stems lag the beats and chords by 25 ms.
    audio, sr = soundfile.read(path, dtype="float32", always_2d=True)
    wav = convert_audio(torch.from_numpy(audio.T), sr, separator.samplerate, separator.audio_channels)
    # demucs shifts the audio by a random amount, so without a seed each run hears a slightly different voice.
    state = random.getstate()
    random.seed(0)
    try:
        _, stems = separator.separate_tensor(wav)
    finally:
        random.setstate(state)
    if device == "mps":
        torch.mps.empty_cache()  # torch keeps gigabytes of graphics memory for a next time
    vocals = stems.pop("vocals").clone()  # a view would keep all four stems in memory
    return vocals.numpy(), sum(stems.values()).numpy(), separator.samplerate


def transcribe_piano(audio: np.ndarray, sr: int) -> list[Note]:
    """What a piano plays in mono audio."""
    # Advice for transkun's authors, not for the user.
    warnings.filterwarnings("ignore", category=FutureWarning, module="torch.jit")
    warnings.filterwarnings("ignore", category=UserWarning, module=r"torch\.utils\.checkpoint")
    warnings.filterwarnings("ignore", category=UserWarning, message="torch.utils.checkpoint")
    import librosa
    import moduleconf
    import torch
    import transkun.ModelTransformer

    # Not transkun's own command, which needs pkg_resources.
    files = Path(transkun.__file__).parent / "pretrained"
    config = moduleconf.parseFromFile(str(files / "2.0.conf"))["Model"].config
    model = transkun.ModelTransformer.TransKun(conf=config)
    try:
        model.load_state_dict(torch.load(files / "2.0.pt", map_location="cpu", weights_only=True)["state_dict"])
    except Exception as error:  # torch has several kinds for a missing, damaged or different file
        raise ModelError("the piano model is missing or damaged; run: uv sync --reinstall-package transkun") from error
    model.eval()
    audio = librosa.resample(audio, orig_sr=sr, target_sr=model.fs)
    with torch.inference_mode():
        found = model.transcribe(torch.from_numpy(audio)[:, None])
    # Pitches below 0 are the pedals.
    return [Note(float(n.start), float(n.end), int(n.pitch)) for n in found if n.pitch > 0]


def track_pitch(audio: np.ndarray, sr: int):
    """Pitch, confidence and loudness of mono audio every 16 ms, as swift-f0's PitchResult."""
    from swift_f0 import SwiftF0

    return SwiftF0().detect(audio, sr)


def _game_folder() -> Path:
    """GAME's model files, downloaded into the user's cache the first time."""
    import hashlib
    import tempfile
    import urllib.request
    import zipfile

    cache = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "chordout"
    folder = cache / GAME
    if folder.is_dir():
        return folder
    _say_download("note", "github.com", 180)
    try:
        with urllib.request.urlopen(GAME_URL, timeout=30) as response:
            archive = response.read()
    except (OSError, http.client.HTTPException) as error:
        raise _not_downloaded("note", error) from error
    if hashlib.sha256(archive).hexdigest() != GAME_SHA256:
        raise ModelError("the downloaded note model is damaged; run chordout again")
    try:
        cache.mkdir(parents=True, exist_ok=True)
        # In the cache, so that the finished folder appears in one move.
        with tempfile.TemporaryDirectory(dir=cache, prefix=".download-") as temporary:
            unpacked = Path(temporary) / GAME
            unpacked.mkdir()
            with zipfile.ZipFile(io.BytesIO(archive)) as files:
                # Only the files we need, under names we chose.
                for name in GAME_PARTS:
                    with files.open(f"{GAME}/{name}.onnx") as source, (unpacked / f"{name}.onnx").open("wb") as file:
                        shutil.copyfileobj(source, file)
            try:
                unpacked.rename(folder)
            except OSError:
                if not folder.is_dir():  # another run may have finished it first
                    raise
    except OSError as error:
        raise ModelError(f"can't save the note model in {cache} ({error})") from error
    return folder


def split_notes(voice: np.ndarray, sr: int, phrases: list[tuple[int, int]]
                ) -> list[list[list[tuple[float, float, float]]]]:
    """For each of `BOUNDARY_THRESHOLDS`, each phrase's sung notes as start, end and unrounded MIDI pitch.

    `voice` is mono at 44.1 kHz, and `phrases` the first and last sample of each stretch to read.
    """
    folder = _game_folder()
    import onnxruntime

    # The model drops boundaries at random while it samples; the seed gives a song the same notes every time.
    onnxruntime.set_seed(0)
    options = onnxruntime.SessionOptions()
    options.intra_op_num_threads = 4  # on an M4, more threads are slower
    try:
        parts = {name: onnxruntime.InferenceSession(folder / f"{name}.onnx", options,
                                                    providers=["CPUExecutionProvider"])
                 for name in GAME_PARTS}
    except Exception as error:  # onnxruntime has a class of its own for each kind of damage
        raise ModelError(f"the note model in {folder} is damaged; delete it and run chordout again") from error

    def run(name: str, values: dict) -> dict:
        part = parts[name]
        found = part.run(None, {i.name: values[i.name] for i in part.get_inputs()})
        return dict(zip((o.name for o in part.get_outputs()), found))

    versions = [[] for _ in BOUNDARY_THRESHOLDS]
    for first, last in phrases:
        seconds = np.array([(last - first) / sr], np.float32)
        phrase = {
            "waveform": voice[None, first:last].astype(np.float32),
            "duration": seconds,
            "durations": seconds[None],
            "language": np.array([0]),  # any language
            "radius": np.array(2),
        }
        phrase |= run("encoder", phrase)
        phrase |= run("dur2bd", phrase)
        phrase["known_boundaries"] = phrase["boundaries"]
        for notes, threshold in zip(versions, BOUNDARY_THRESHOLDS):
            values = phrase | {"threshold": np.array(threshold, np.float32)}
            for step in range(SAMPLING_STEPS):
                values["t"] = np.array([step / SAMPLING_STEPS], np.float32)
                values["prev_boundaries"] = values["boundaries"]
                values |= run("segmenter", values)
            values |= run("bd2dur", values)
            values |= run("estimator", values | {"threshold": np.array(SUNG_THRESHOLD, np.float32)})
            edges = first / sr + np.cumsum([0, *values["durations"][0]], dtype=float)
            notes.append([
                (float(start), float(end), float(midi))
                for start, end, midi, sung in zip(edges, edges[1:], values["scores"][0], values["presence"][0])
                if sung
            ])
    return versions
