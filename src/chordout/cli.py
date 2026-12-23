"""The `chordout` command: analyse one song and write its folder."""

import argparse
import json
import os
import sys
import tempfile
import warnings
from contextlib import contextmanager
from dataclasses import asdict
from pathlib import Path

import librosa
import numpy as np

from chordout import models
from chordout.names import estimate_key
from chordout.sheet import render_sheet
from chordout.song import Song

SILENCE = 1e-3  # peak level, about -60 dB


class InputError(Exception):
    """The file can't be used; the message is for the user."""


def _say(message: str) -> None:
    print(message, flush=True)


@contextmanager
def _quiet_decoders():
    """The MP3 decoder is C code that writes straight to file descriptor 2."""
    sys.stderr.flush()
    saved = os.dup(2)
    try:
        with open(os.devnull, "w") as devnull:
            os.dup2(devnull.fileno(), 2)
        yield
    finally:
        os.dup2(saved, 2)
        os.close(saved)


def _load(path: Path) -> tuple[np.ndarray, int]:
    try:
        # librosa warns about its fallback decoder before giving up.
        with _quiet_decoders(), warnings.catch_warnings():
            warnings.simplefilter("ignore")
            audio, sr = librosa.load(path, sr=None, mono=True)
    except Exception as error:
        raise InputError(f"can't read {path} as audio") from error
    if np.abs(audio).max(initial=0) < SILENCE:
        raise InputError(f"{path} is silent")
    return audio, int(sr)


def analyse(path: Path) -> Song:
    _say("Reading audio...")
    audio, sr = _load(path)
    _say("Recognising chords...")
    chords = models.recognise_chords(path)
    _say("Finding beats...")
    beats, downbeats = models.find_beats(audio, sr)
    _say("Estimating key...")
    key, flats = estimate_key(librosa.feature.chroma_cqt(y=audio, sr=sr).mean(axis=1))
    tempo = float(60 / np.median(np.diff(beats))) if len(beats) > 1 else None
    return Song(path.stem, key, flats, tempo, beats, downbeats, chords, [])


def save(song: Song, folder: Path) -> None:
    """All files or none: build beside the target, then rename into place."""
    with tempfile.TemporaryDirectory(dir=folder.parent, prefix=".chordout-") as temporary:
        out = Path(temporary) / "out"
        out.mkdir()
        (out / "chords.txt").write_text(render_sheet(song), encoding="utf-8")
        data = json.dumps(asdict(song), ensure_ascii=False, indent=1, allow_nan=False)
        (out / "song.json").write_text(data + "\n", encoding="utf-8")
        out.rename(folder)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="chordout", description="Turn a song into a chord sheet.")
    parser.add_argument("song", type=Path, help="an MP3 or other audio file")
    path = parser.parse_args(argv).song
    folder = path.with_suffix("")
    try:
        if not path.is_file():
            raise InputError(f"{path} not found")
        if folder.exists():
            raise InputError(f"{folder} already exists; move or rename it first")
        song = analyse(path)
        _say("Writing files...")
        save(song, folder)
    except InputError as error:
        print(f"chordout: {error}", file=sys.stderr)
        return 1
    _say(f"Done: {folder / 'chords.txt'}")
    return 0
