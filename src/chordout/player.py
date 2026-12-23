"""The player: one web page with the song, its sheet music and a simple piano."""

import base64
import json
import re
from dataclasses import asdict
from html import escape
from pathlib import Path

from chordout.lily import has_pickup
from chordout.names import chord_name, chord_pitches, note_name
from chordout.sheet import cells, grid_end, has_bars, snap_chords
from chordout.song import Chord, Song


def _held_chords(song: Song) -> list[Chord]:
    """Each chord until the next change, on the same times as the cells."""
    if not has_bars(song):
        return song.chords
    changes = snap_chords(song.chords, song.beats)
    starts = [song.beats[beat] for beat in changes]
    ends = [*starts[1:], grid_end(song.beats)]
    return [Chord(*held) for held in zip(starts, ends, changes.values())]


def player_data(song: Song) -> dict:
    held = _held_chords(song)
    # A piece has its harmony in its own notes.
    events = [] if song.is_piece else [
        {"start": chord.start, "end": chord.end, "midi": midi, "part": "chords"}
        for chord in held for midi in chord_pitches(chord.label)
    ]
    events += [
        {"start": note.start, "end": note.end, "midi": note.midi,
         "name": note_name(note.midi, song.flats), "part": part}
        for part, notes in (("melody", song.notes), ("right", song.right), ("left", song.left)) for note in notes
    ]
    return {"title": song.title, "key": song.key, "tempo": song.tempo,
            "cells": [asdict(cell) for cell in cells(song)],
            "chords": [{"start": chord.start, "end": chord.end,
                        "name": chord_name(chord.label, song.flats)} for chord in held],
            "events": events}


def _text(content: bytes) -> str:
    return base64.b64encode(content).decode()


def fill_page(name: str, values: dict[str, str]) -> str:
    """The template with its placeholders filled in, in the player's style."""
    folder = Path(__file__).parent
    values = {"style": (folder / "player.css").read_text(encoding="utf-8")} | values
    # In one pass, so a title that looks like a placeholder stays as it is.
    return re.sub(r"\{\{(\w+)\}\}", lambda match: values[match[1]], (folder / name).read_text(encoding="utf-8"))


def player_html(
    song: Song, detailed: Song | None = None, sheets: dict[str, dict] | None = None,
    audio: dict[str, bytes] | None = None, length: float = 0,
) -> str:
    """The whole page. With `detailed`, it can switch between `song` and that version.

    `sheets` holds the `svgs` and the `pdf` of "simple" and "detailed", where LilyPond drew them.
    `audio` holds the "vocals" and "instrumental" as MP3, `length` seconds long.
    """
    bars = has_bars(song)
    data = json.dumps({
        "unit": "bar" if bars else "chord",
        # As LilyPond numbers them: a pickup comes before bar 1.
        "first": 0 if bars and has_pickup(song) else 1,
        "beats": song.beats,
        "length": length,
        "simple": player_data(song),
        "detailed": player_data(detailed) if detailed else None,
        "sheets": {
            version: {"svgs": [_text(svg.encode()) for svg in sheet["svgs"]], "pdf": _text(sheet["pdf"])}
            for version, sheet in (sheets or {}).items()
        },
        "audio": {name: _text(mp3) for name, mp3 in (audio or {}).items()},
    }, allow_nan=False)
    return fill_page("player.html", {
        "script": Path(__file__).with_name("player.js").read_text(encoding="utf-8"),
        "title": escape(song.title),
        "key": escape(song.key),
        "meter": f"<span>Time: {song.meter}/4 (estimated)</span>" if song.meter else "",
        "tempo": "" if song.tempo is None else f"<span>Tempo: {song.tempo:.0f}</span>",
        "data": data.replace("<", r"\u003c"),
    })
