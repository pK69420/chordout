"""Readable chord and note names, and the key of a song."""

import numpy as np

SHARPS = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
FLATS = ["C", "Db", "D", "Eb", "E", "F", "Gb", "G", "Ab", "A", "Bb", "B"]

QUALITIES = {
    "maj": "", "min": "m", "aug": "aug", "dim": "dim", "sus2": "sus2", "sus4": "sus4",
    "sus4(b7)": "7sus4", "7": "7", "maj7": "maj7", "min7": "m7", "dim7": "dim7",
    "hdim7": "m7b5", "9": "9", "maj9": "maj9", "min9": "m9", "11": "11", "13": "13",
}
# The bass note of a slash chord: (letters, semitones) above the root.
DEGREES = {"2": (1, 2), "b3": (2, 3), "3": (2, 4), "5": (4, 7), "b7": (6, 10)}
LETTERS = "CDEFGAB"

# Krumhansl-Kessler profiles, from the tonic.
MAJOR = [6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88]
MINOR = [6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17]
FLAT_KEYS = {"F", "Bb", "Eb", "Ab", "Db", "Dm", "Gm", "Cm", "Fm", "Bbm", "Ebm"}


def chord_name(label: str, flats: bool) -> str:
    """`A:min9` to `Am9`, `C:maj/3` to `C/E`, `N` to `N.C.`."""
    if label == "N":
        return "N.C."
    root, _, quality = label.partition(":")
    quality, _, degree = quality.partition("/")
    names = FLATS if flats else SHARPS
    pitch = "C D EF G A B".index(root[0]) + root.count("#") - root.count("b")
    name = names[pitch % 12] + QUALITIES.get(quality, f"({quality})")
    if degree:
        name += "/" + bass_name(names[pitch % 12], degree, flats)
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


def note_name(midi: int, flats: bool) -> str:
    """Scientific pitch name: 60 is C4."""
    return f"{(FLATS if flats else SHARPS)[midi % 12]}{midi // 12 - 1}"


def estimate_key(chroma: np.ndarray) -> tuple[str, bool]:
    """Key of 12 average pitch-class strengths from C, and whether it is spelled with flats."""
    _, tonic, suffix = max(
        (np.corrcoef(chroma, np.roll(profile, tonic))[0, 1], tonic, suffix)
        for suffix, profile in (("", MAJOR), ("m", MINOR))
        for tonic in range(12)
    )
    flat = FLATS[tonic] + suffix
    return (flat, True) if flat in FLAT_KEYS else (SHARPS[tonic] + suffix, False)
