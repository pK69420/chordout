"""The `chordout` command: analyse one song and write its folder."""

import argparse
import io
import json
import os
import shutil
import sys
import tempfile
import warnings
import webbrowser
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import asdict, replace
from pathlib import Path

import librosa
import numpy as np
import soundfile

from chordout import models
from chordout.library import write_library
from chordout.lily import engrave, to_lilypond
from chordout.melody import has_singing, phrases, transcribe, write_midi
from chordout.names import chord_pitches, estimate_key
from chordout.piano import snap_hands, split_hands
from chordout.player import player_html
from chordout.rhythm import add_beats, snap, steady_bars
from chordout.sheet import even_beats, has_bars, render_sheet, snap_chords
from chordout.song import Chord, Song

SILENCE = 1e-3  # peak level, about -60 dB
LONGEST = 7 * 60  # seconds; this takes 8 GB of memory, mostly for the chords, and 10 minutes made a 16 GB Mac swap


class InputError(Exception):
    """The song can't be converted; the message is for the user."""


@contextmanager
def _writing(path: Path):
    try:
        yield
    except OSError as error:
        raise InputError(f"can't write {path}: {error.strerror or error}") from error
    except soundfile.LibsndfileError as error:  # it says "System error." when the disk is full
        raise InputError(f"can't write {path}; the disk may be full ({error})") from error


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
            # Not the length from the header, which can be several times too high in an MP3.
            audio, sr = librosa.load(path, sr=None, mono=True, duration=LONGEST + 1)
    except Exception as error:
        raise InputError(f"can't read {path} as audio; it needs to be MP3, WAV, FLAC or OGG, "
                         "so convert other formats, such as M4A, first") from error
    if len(audio) > LONGEST * sr:
        raise InputError(f"{path} is longer than {LONGEST // 60} minutes, and longer recordings need too much memory; "
                         "cut it into shorter files first")
    if np.abs(audio).max(initial=0) < SILENCE:
        raise InputError(f"{path} is silent")
    if len(audio) < sr:
        raise InputError(f"{path} is shorter than a second")
    return audio, int(sr)


def _chords_of(instrumental: np.ndarray, sr: int) -> list[Chord]:
    """Chords read better without the voice; the model wants a file."""
    with tempfile.TemporaryDirectory(prefix="chordout-") as temporary:
        path = Path(temporary) / "instrumental.wav"
        # Float, because a stem can peak above full scale.
        with _writing(path):
            soundfile.write(path, instrumental.T, sr, subtype="FLOAT")
        return models.recognise_chords(path)


def _chord_tones(chords: list[Chord]) -> np.ndarray:
    """How long each of the 12 pitch classes from C sounds in the chords."""
    totals = np.zeros(12)
    for chord in chords:
        for pitch in {note % 12 for note in chord_pitches(chord.label)}:
            totals[pitch] += chord.end - chord.start
    return totals


def _put_on_beats(song: Song) -> None:
    """Snap every note, and add beats where notes lie outside them, so that all are printed."""
    heard = song.notes, song.simple, song.right, song.left
    # Again for a note that only left the beats when it was snapped.
    for _ in range(2):
        notes = [*song.notes, *song.simple, *song.right, *song.left]
        if notes:
            song.beats, song.downbeats = add_beats(song.beats, song.downbeats, song.meter, notes)
        changes = list(snap_chords(song.chords, song.beats))
        song.notes, song.simple = (snap(melody, song.beats, changes) for melody in heard[:2])
        song.right, song.left = snap_hands(*heard[2:], song.beats, changes)


def analyse(path: Path) -> tuple[Song, np.ndarray, np.ndarray, int]:
    """The song, its vocals and instrumental (channels-first), and their sample rate."""
    _say("Reading audio...")
    audio, sr = _load(path)
    _say("Separating the voice...")
    vocals, instrumental, stem_sr = models.separate(path)
    _say("Recognising chords...")
    chords = _chords_of(instrumental, stem_sr)
    _say("Finding beats...")
    heard, downbeats = models.find_beats(audio, sr)
    beats = even_beats(heard)
    start = next((chord.start for chord in chords if chord.label != "N"), 0)
    meter, downbeats = steady_bars(beats, downbeats, start, heard)
    tempo = float(60 / np.median(np.diff(beats))) if len(beats) > 1 else None
    _say("Estimating key...")
    key, flats = estimate_key(_chord_tones(chords))
    notes, simple = [], []
    if has_singing(vocals, instrumental):
        _say("Writing down the melody...")
        voice = vocals.mean(axis=0)
        spans = phrases(voice, stem_sr)
        notes, simple = transcribe(voice, stem_sr, models.track_pitch(voice, stem_sr), spans,
                                   *models.split_notes(voice, stem_sr, spans), key, chords, downbeats)
    song = Song(path.stem, key, flats, tempo, beats, downbeats, chords, notes, simple, meter)
    if not notes:
        _say("No singing found. Writing down a piano piece for the right and left hand...")
        song.right, song.left = split_hands(models.transcribe_piano(audio, sr))
    if has_bars(song):
        _put_on_beats(song)
    return song, vocals, instrumental, stem_sr


def _engrave_all(scripts: dict[str, str], folder: Path) -> dict[str, list[str]]:
    """Sheet music for each version at once, and the SVG pages of those LilyPond could draw."""
    pages = {}
    with ThreadPoolExecutor() as pool:
        jobs = {name: pool.submit(engrave, ly, folder, name) for name, ly in scripts.items()}
        for name, job in jobs.items():
            try:
                pages[name] = job.result()
            except RuntimeError as error:
                print(f"chordout: no sheet music {name}.pdf, LilyPond failed: {error}",
                      file=sys.stderr)
    return pages


def _mp3(audio: np.ndarray, sr: int) -> bytes:
    """At a variable bit rate, about 100 to 140 kbit/s for stereo."""
    file = io.BytesIO()
    soundfile.write(file, audio.T, sr, format="MP3", bitrate_mode="VARIABLE", compression_level=.5)
    return file.getvalue()


def save(
    song: Song, vocals: np.ndarray, instrumental: np.ndarray, sr: int, folder: Path
) -> None:
    """All files or none, except the sheet music: build beside the target, then rename into place."""
    with tempfile.TemporaryDirectory(dir=folder.parent, prefix=".chordout-") as temporary:
        out = Path(temporary) / "out"
        out.mkdir()
        simple = replace(song, notes=song.simple)
        (out / "chords.txt").write_text(render_sheet(simple), encoding="utf-8")
        fields = asdict(song)
        fields["simple_notes"] = fields.pop("simple")
        if not song.is_piece:
            del fields["right"], fields["left"]
        data = json.dumps(fields, ensure_ascii=False, indent=1, allow_nan=False)
        (out / "song.json").write_text(data + "\n", encoding="utf-8")
        if song.notes:
            write_midi({"": simple.notes}, song.tempo, out / "melody.mid")
            write_midi({"": song.notes}, song.tempo, out / "melody-detailed.mid")
        if song.is_piece:
            write_midi({"Right hand": song.right, "Left hand": song.left}, song.tempo, out / "piano.mid")
        soundfile.write(out / "vocals.wav", vocals.T, sr)
        soundfile.write(out / "instrumental.wav", instrumental.T, sr)
        pages = {}
        if has_bars(song):
            scripts = {"sheet": to_lilypond(simple)}
            if song.notes:
                scripts["sheet-detailed"] = to_lilypond(song)
            pages = _engrave_all(scripts, out)
        sheets = {
            version: {"svgs": pages[name], "pdf": (out / f"{name}.pdf").read_bytes()}
            for version, name in (("simple", "sheet"), ("detailed", "sheet-detailed")) if name in pages
        }
        # Without singing, the vocals hold only faint leftovers.
        recording = {"instrumental": instrumental} | ({"vocals": vocals} if song.notes else {})
        page = player_html(simple, song if song.notes else None, sheets,
                           {name: _mp3(audio, sr) for name, audio in recording.items()},
                           instrumental.shape[1] / sr)
        (out / "player.html").write_text(page, encoding="utf-8")
        out.rename(folder)


def _update_library(folder: Path) -> None:
    for name in write_library(folder):
        print(f"chordout: left {name} out of the library, can't read its song.json", file=sys.stderr)
    _say(f"All songs: {folder / 'library.html'}")


def _open_player(player: Path) -> None:
    try:
        opened = webbrowser.open(player.resolve().as_uri())
    except (webbrowser.Error, OSError):
        opened = False
    if not opened:
        _say(f"Open this file in your browser: {player}")


def _check_lilypond() -> None:
    if not shutil.which("lilypond"):
        raise InputError("LilyPond is not installed; run: brew install lilypond")


def main(argv: list[str] | None = None) -> int:
    try:
        return _run(argv)
    except KeyboardInterrupt:
        print("chordout: stopped", file=sys.stderr)
        return 1


def _run(argv: list[str] | None) -> int:
    parser = argparse.ArgumentParser(prog="chordout", description="Turn a song into a chord sheet.")
    what = parser.add_mutually_exclusive_group(required=True)
    what.add_argument("song", type=Path, nargs="?", help="an MP3, WAV, FLAC or OGG file")
    what.add_argument("--library", type=Path, metavar="FOLDER",
                      help="only list the finished songs in FOLDER again, in its library.html")
    what.add_argument("--app", type=Path, metavar="FOLDER", nargs="?", const=Path.home() / "Music" / "chordout",
                      help="open the app, to add songs in the browser; they go to FOLDER, or else ~/Music/chordout")
    arguments = parser.parse_args(argv)
    if arguments.library:
        try:
            if not arguments.library.is_dir():
                raise InputError(f"{arguments.library} is not a folder")
            _update_library(arguments.library)
        except (InputError, OSError) as error:
            print(f"chordout: {error}", file=sys.stderr)
            return 1
        return 0
    if arguments.app:
        from chordout import app  # only here, because it uses this module
        try:
            _check_lilypond()
            return app.run(arguments.app)
        except (InputError, OSError) as error:
            print(f"chordout: {error}", file=sys.stderr)
            return 1
    path = arguments.song
    folder = path.with_suffix("")
    try:
        if not path.is_file():
            raise InputError(f"{path} not found")
        if folder == path:
            raise InputError(f"{path} has no extension; add one, such as .mp3")
        if folder.exists():
            raise InputError(f"{folder} already exists; move or rename it first")
        _check_lilypond()
        with _writing(folder), tempfile.TemporaryDirectory(dir=folder.parent, prefix=".chordout-"):
            pass  # better to find out now than after the slow steps
        song, vocals, instrumental, sr = analyse(path)
        if not song.notes and not song.is_piece:
            _say("No notes found, so there are only chords.")
        if not has_bars(song):
            _say("No bars found, so there is no sheet music.")
        _say("Writing files...")
        with _writing(folder):
            save(song, vocals, instrumental, sr, folder)
    except (InputError, models.ModelError) as error:
        print(f"chordout: {error}", file=sys.stderr)
        return 1
    _say(f"Done: {folder}")
    try:
        _update_library(folder.parent)
    except OSError as error:        # the song itself is safe
        print(f"chordout: the library page is not updated: {error}", file=sys.stderr)
    _open_player(folder / "player.html")
    return 0
