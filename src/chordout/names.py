"""Readable chord and note names, and the key of a song."""

import numpy as np

SHARPS = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
FLATS = ["C", "Db", "D", "Eb", "E", "F", "Gb", "G", "Ab", "A", "Bb", "B"]

QUALITIES = {
    "maj": "", "min": "m", "aug": "aug", "dim": "dim", "sus2": "sus2", "sus4": "sus4",
    "sus4(b7)": "7sus4", "7": "7", "maj7": "maj7", "min7": "m7", "dim7": "dim7",
    "hdim7": "m7b5", "9": "9", "maj9": "maj9", "min9": "m9", "11": "11", "13": "13",
}
# Semitones above the root.
INTERVALS = {
    "maj": (0, 4, 7), "min": (0, 3, 7), "aug": (0, 4, 8), "dim": (0, 3, 6),
    "sus2": (0, 2, 7), "sus4": (0, 5, 7), "sus4(b7)": (0, 5, 7, 10), "7": (0, 4, 7, 10),
    "maj7": (0, 4, 7, 11), "min7": (0, 3, 7, 10), "dim7": (0, 3, 6, 9), "hdim7": (0, 3, 6, 10),
    "9": (0, 4, 7, 10, 14), "maj9": (0, 4, 7, 11, 14), "min9": (0, 3, 7, 10, 14),
    "11": (0, 4, 7, 10, 14, 17), "13": (0, 4, 7, 10, 14, 21),
}
# The bass note of a slash chord: (letters, semitones) above the root.
DEGREES = {"2": (1, 2), "b3": (2, 3), "3": (2, 4), "5": (4, 7), "b7": (6, 10)}
LETTERS = "CDEFGAB"

# Krumhansl-Kessler profiles, from the tonic.
MAJOR = [6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88]
MINOR = [6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17]
FLAT_KEYS = {"F", "Bb", "Eb", "Ab", "Db", "Dm", "Gm", "Cm", "Fm", "Bbm", "Ebm"}


def _pitch_class(root: str) -> int:
    return ("C D EF G A B".index(root[0]) + root.count("#") - root.count("b")) % 12


def chord_pitches(label: str) -> list[int]:
    """MIDI notes to play a chord: the bass in 36-47, then the chord with its root in 48-59."""
    if label == "N":
        return []
    root, _, quality = label.partition(":")
    quality, _, degree = quality.partition("/")
    pitch = _pitch_class(root)
    bass = (pitch + DEGREES.get(degree, (0, 0))[1]) % 12
    return [36 + bass, *(48 + pitch + i for i in INTERVALS.get(quality, (0,)))]


def chord_name(label: str, flats: bool) -> str:
    """`A:min9` to `Am9`, `C:maj/3` to `C/E`, `N` to `N.C.`."""
    if label == "N":
        return "N.C."
    root, _, quality = label.partition(":")
    quality, _, degree = quality.partition("/")
    names = FLATS if flats else SHARPS
    pitch = _pitch_class(root)
    name = names[pitch] + QUALITIES.get(quality, f"({quality})")
    if degree:
        name += "/" + bass_name(names[pitch], degree, flats)
    return name


def bass_name(root: str, degree: str, flats: bool) -> str:
    """Spelled by its interval above the root; by `flats` if that needs a double accidental."""
    steps, semitones = DEGREES[degree]
    pitch = (SHARPS if "#" in root else FLATS).index(root) + semitones
    letter = LETTERS[(LETTERS.index(root[0]) + steps) % 7]
    shift = (pitch - SHARPS.index(letter) + 6) % 12 - 6
    if abs(shift) > 1:
        return (FLATS if flats else SHARPS)[pitch % 12]
    return letter + {-1: "b", 0: "", 1: "#"}[shift]


def key_notes(key: str) -> set[int]:
    """Pitch classes of a key such as `Bbm`: the same for a minor key as for its relative major.

    The raised 7th of a minor key belongs to its V chord, so it is not in here.
    """
    tonic = _pitch_class(key.removesuffix("m")) + (3 if key.endswith("m") else 0)
    return {(tonic + step) % 12 for step in (0, 2, 4, 5, 7, 9, 11)}


def note_name(midi: int, flats: bool) -> str:
    """Scientific pitch name: 60 is C4."""
    return f"{(FLATS if flats else SHARPS)[midi % 12]}{midi // 12 - 1}"


def estimate_key(chroma: np.ndarray) -> tuple[str, bool]:
    """Key of 12 pitch-class strengths from C, and whether it is spelled with flats."""
    if not np.ptp(chroma):  # no information, and corrcoef would warn
        return "C", False
    _, tonic, suffix = max(
        (np.corrcoef(chroma, np.roll(profile, tonic))[0, 1], tonic, suffix)
        for suffix, profile in (("", MAJOR), ("m", MINOR))
        for tonic in range(12)
    )
    flat = FLATS[tonic] + suffix
    return (flat, True) if flat in FLAT_KEYS else (SHARPS[tonic] + suffix, False)
