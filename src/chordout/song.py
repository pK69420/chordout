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
    heard: tuple[float, float] | None = None  # start and end as sung, once start and end are snapped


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
    meter: int | None = None  # beats per bar, once bars are found
    # What each hand plays, for a recording without singing.
    right: list[Note] = field(default_factory=list)
    left: list[Note] = field(default_factory=list)

    @property
    def is_piece(self) -> bool:
        return bool(self.right or self.left)
