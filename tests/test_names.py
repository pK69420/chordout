import numpy as np
import pytest

from chordout.names import chord_name, estimate_key, note_name


@pytest.mark.parametrize("label, flats, expected", [
    ("C:maj", False, "C"), ("A:min", False, "Am"), ("C:maj7", False, "Cmaj7"),
    ("A:min9", False, "Am9"), ("A:min7", False, "Am7"), ("G:7", False, "G7"),
    ("D:9", False, "D9"), ("F:maj9", False, "Fmaj9"), ("G:11", False, "G11"),
    ("G:13", False, "G13"), ("B:hdim7", False, "Bm7b5"), ("B:dim7", False, "Bdim7"),
    ("B:dim", False, "Bdim"), ("C:aug", False, "Caug"), ("D:sus2", False, "Dsus2"),
    ("D:sus4", False, "Dsus4"), ("G:sus4(b7)", False, "G7sus4"),
    ("A#:maj", True, "Bb"), ("Bb:maj", False, "A#"),
    ("C:maj/3", False, "C/E"), ("C:maj/5", False, "C/G"), ("C:maj/2", False, "C/D"),
    ("A:min/b3", False, "Am/C"), ("C:min/b7", True, "Cm/Bb"), ("N", False, "N.C."),
    # the slash chords of the submission vocabulary that are not above
    ("C:maj/b7", True, "C/Bb"), ("C:min/2", False, "Cm/D"), ("C:min/5", False, "Cm/G"),
    # lv-chordia spells these three roots as flats
    ("Eb:min7", False, "D#m7"), ("Ab:13", True, "Ab13"), ("B:maj/3", True, "B/D#"),
    # the bass is spelled from its interval above the root, not from the key
    ("D:maj/3", True, "D/F#"), ("E:maj/3", True, "E/G#"), ("C:maj/b7", False, "C/Bb"),
    ("Eb:min/b3", True, "Ebm/Gb"),
    # that would need F##, so the key's spelling is used
    ("D#:maj/3", False, "D#/G"),
])
def test_chord_name(label, flats, expected):
    assert chord_name(label, flats) == expected


def test_unknown_quality_is_shown_not_hidden():
    assert chord_name("C:weird", False) == "C(weird)"


def test_note_name():
    assert note_name(60, False) == "C4"
    assert note_name(70, True) == "Bb4"


@pytest.mark.parametrize("pitches, expected", [
    ({0: 3, 2: 1, 4: 2, 5: 1, 7: 2, 9: 1, 11: 1}, ("C", False)),
    ({5: 3, 7: 1, 9: 2, 10: 1, 0: 2, 2: 1, 4: 1}, ("F", True)),
    ({9: 3, 11: 1, 0: 2, 2: 1, 4: 2, 5: 1, 7: 1}, ("Am", False)),
])
def test_estimate_key(pitches, expected):
    assert estimate_key(np.array([pitches.get(i, 0) for i in range(12)])) == expected
