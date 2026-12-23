"""What we know about a song. All times are in seconds."""

from dataclasses import dataclass, field


@dataclass
class Chord:
    start: float
    end: float
    label: str


@dataclass
class Note:
    start: float
    end: float
    midi: int


@dataclass
class Song:
    title: str
    key: str
    flats: bool
    tempo: float | None
    beats: list[float]
    downbeats: list[float]
    chords: list[Chord]
    notes: list[Note]  # the detailed melody
    simple: list[Note] = field(default_factory=list)  # the simple melody
