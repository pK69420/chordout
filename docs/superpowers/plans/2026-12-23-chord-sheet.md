# Chord Sheet Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `chordout song.mp3` writes a bar-by-bar chord sheet with detailed chords and the sung melody as notes, plus MIDI and separated audio.

**Architecture:** Three pretrained models (chords, beats, separation) sit behind thin wrappers in `models.py`. Our own pure functions name chords, estimate the key, turn pitch into notes and lay out the sheet. The CLI runs everything, then writes the output folder in one move.

**Tech Stack:** Python 3.12, uv, lv-chordia, beat-this, demucs, librosa, pretty_midi, pytest.

**Spec:** `docs/superpowers/specs/2026-12-23-chord-sheet-design.md`

## Global Constraints

- Python 3.12, managed with `uv`, on Apple Silicon.
- Audio never leaves the Mac. Only models may be downloaded.
- `lv-chordia` uses the `submission` vocabulary.
- Automated tests never download or run a model.
- Never overwrite an existing output folder. Write nothing unless every step succeeds.
- The play-along UI is the next feature, not part of this plan. `song.json` keeps all times in seconds for it.

## Review Focus

1. Song in 3/4, or with pickup beats before bar 1: bars follow the detected downbeats, never an assumed four beats (Task 3).
2. Instrumental song with faint leakage in the voice track: no invented melody (Task 6).
3. Non-English or dotted filenames, such as `เพลง v1.2.mp3`: the folder is `เพลง v1.2` (Task 4).
4. A file named `.mp3` that isn't audio: one-line error, no traceback, no folder (Task 4).
5. Ctrl-C or a crash part-way: no half-finished folder that blocks the next run (Task 4).

## Files

| File | Responsibility |
|---|---|
| `src/chordout/song.py` | `Chord`, `Note`, `Song` dataclasses |
| `src/chordout/names.py` | chord names, note names, key estimate |
| `src/chordout/sheet.py` | beat snapping, bars, text layout |
| `src/chordout/melody.py` | pitch to notes, MIDI |
| `src/chordout/models.py` | the only file that imports the three model packages |
| `src/chordout/cli.py` | arguments, errors, output folder |

---

### Task 1: Prove the tools work together

**Files:** Create `pyproject.toml`, `.gitignore`, `src/chordout/__init__.py`, `src/chordout/song.py`, `src/chordout/models.py`

**Interfaces — Produces:**
- `song.py`: `Chord(start: float, end: float, label: str)`, `Note(start: float, end: float, midi: int)`, `Song(title: str, key: str, flats: bool, tempo: float | None, beats: list[float], downbeats: list[float], chords: list[Chord], notes: list[Note])`
- `models.py`: `recognise_chords(path: Path) -> list[Chord]`, `find_beats(audio: np.ndarray, sr: int) -> tuple[list[float], list[float]]`, `separate(path: Path) -> tuple[np.ndarray, np.ndarray, int]` returning vocals, instrumental (both channels-first) and sample rate

- [ ] **Step 1:** Commit the spec and plan on `main`, then `git switch -c chord-sheet`.
- [ ] **Step 2:** Create the package with `uv init --package --python 3.12`, script entry `chordout = "chordout.cli:main"`. Run `uv add lv-chordia beat-this demucs librosa pretty_midi soundfile` and `uv add --dev pytest`. Ignore `.venv/`, `songs/`, `*.mp3`, `*.wav`. Expected: dependencies resolve. If they conflict, stop and report the conflict.
- [ ] **Step 3:** Write the dataclasses and the three wrappers:
  - Chords: `chord_recognition(audio_path=str(path), chord_dict_name="submission")`.
  - Beats: `beat_this.inference.Audio2Beats` on mono audio, `final0`, `device="cpu"`, `dbn=False`.
  - Separation: `demucs.api.Separator` with `htdemucs`, `device="mps"` when available, otherwise `"cpu"`. Instrumental is the sum of every stem except `vocals`.
  - Import each model package inside its function, so tests and error messages stay fast.
- [ ] **Step 4:** Ask the user for one MP3 in `songs/`. Run all three wrappers on it from a throwaway script in the scratchpad.

  Expected: labels like `A:min9`; beats and downbeats rising in seconds; vocals and instrumental of equal length. Report to the user the run time of each, the first ten chords, and anything that differs from the documentation.
- [ ] **Step 5:** Commit: `add project and model wrappers`.

### Task 2: Chord names and key

**Files:** Create `src/chordout/names.py`; Test `tests/test_names.py`

**Interfaces — Produces:** `chord_name(label: str, flats: bool) -> str`, `note_name(midi: int, flats: bool) -> str`, `estimate_key(chroma: np.ndarray) -> tuple[str, bool]` (12 averages starting at C; returns key name and whether to spell with flats)

- [ ] **Step 1: Write the failing tests**

```python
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
```

- [ ] **Step 2:** `uv run pytest tests/test_names.py`. Expected: FAIL, import error.
- [ ] **Step 3:** Implement. For the key, take the best Pearson correlation over 12 rotations of the Krumhansl-Kessler profiles:
  - major `6.35 2.23 3.48 2.33 4.38 4.09 2.52 5.19 2.39 3.66 2.29 2.88`
  - minor `6.33 2.68 3.52 5.38 2.60 3.53 2.54 4.75 3.98 2.69 3.34 3.17`
  - Flat keys: F, Bb, Eb, Ab, Db, Dm, Gm, Cm, Fm, Bbm, Ebm. All others use sharps.
- [ ] **Step 4:** Run again. Expected: PASS.
- [ ] **Step 5:** Commit: `add chord names and key estimate`.

### Task 3: Sheet layout

**Files:** Create `src/chordout/sheet.py`; Test `tests/test_sheet.py`

**Interfaces:**
- Consumes: `Song`, `Chord`, `Note`, `chord_name`, `note_name`
- Produces: `snap_chords(chords: list[Chord], beats: list[float]) -> dict[int, str]` (beat index to label), `bar_starts(beats: list[float], downbeats: list[float]) -> list[int]`, `render_sheet(song: Song) -> str`

Rules: a bar always opens with the chord in force, even if it began earlier. Notes go in the bar where they start; notes before the first beat go in the first bar and notes after the last beat in the last. Chords before the first beat snap to beat 0. Leave out the Voice line everywhere if the song has no notes.

- [ ] **Step 1: Write the failing tests**

```python
def song(**changes):
    base = Song("My Song", "C", False, 60.0, [float(i) for i in range(16)],
        [0.0, 4.0, 8.0, 12.0],
        [Chord(0, 4, "A:min9"), Chord(4, 8, "C:maj7"), Chord(8, 10, "F:maj7"),
         Chord(10, 12, "G:7"), Chord(12, 16, "C:maj")],
        [Note(0, 1, 64), Note(1, 2, 67), Note(2, 3, 69), Note(4, 5, 71),
         Note(5, 6, 67), Note(8, 9, 69), Note(9, 10, 72), Note(12, 13, 71)])
    return dataclasses.replace(base, **changes)

def test_full_sheet():
    assert render_sheet(song()) == """\
My Song        Key: C (estimated)    Tempo: 60

0:00
Chords | Am9 . . . | Cmaj7 . . . | Fmaj7 . G7 . | C . . . |
Voice  | E4 G4 A4  | B4 G4       | A4 C5        | B4      |
"""

def test_no_singing_has_no_voice_line():
    assert "Voice" not in render_sheet(song(notes=[]))

def test_held_chord_is_repeated_at_each_bar():
    assert "| Am . . . | Am . . . |" in render_sheet(song(chords=[Chord(0, 16, "A:min")], notes=[]))

def test_nearest_beat():
    assert snap_chords([Chord(0, 1.9, "C:maj"), Chord(1.9, 4, "G:7")], [0., 1., 2., 3.]) == {0: "C:maj", 2: "G:7"}

def test_longer_chord_wins_a_shared_beat():
    assert snap_chords([Chord(0, 1.8, "C:maj"), Chord(1.8, 2.1, "D:min"), Chord(2.1, 4, "G:7")],
                       [0., 1., 2., 3.]) == {0: "C:maj", 2: "G:7"}

def test_waltz_with_pickup():
    beats = [float(i) for i in range(7)]
    assert bar_starts(beats, [1.0, 4.0]) == [0, 1, 4]
    sheet = render_sheet(song(beats=beats, downbeats=[1.0, 4.0], chords=[Chord(0, 7, "C:maj")], notes=[]))
    assert "| C | C . . | C . . |" in sheet

def test_no_bars_falls_back_to_times():
    sheet = render_sheet(song(beats=[], downbeats=[], tempo=None))
    assert "No bars found" in sheet
    assert "0:04  Cmaj7" in sheet
    assert "Tempo" not in sheet
```

- [ ] **Step 2:** `uv run pytest tests/test_sheet.py`. Expected: FAIL, import error.
- [ ] **Step 3:** Implement. Four bars per row, a blank line between rows, each column as wide as its widest cell. Use the time fallback with fewer than two beats or no downbeats; there, each chord line is followed by the notes sung during it.
- [ ] **Step 4:** Run again. Expected: PASS.
- [ ] **Step 5:** Commit: `add chord sheet layout`.

### Task 4: Working command, chords only

**Files:** Create `src/chordout/cli.py`, `README.md`; Test `tests/test_cli.py`

**Interfaces:**
- Consumes: Tasks 1 to 3
- Produces: `main(argv: list[str] | None = None) -> int`, `analyse(path: Path) -> Song`, `save(song: Song, folder: Path) -> None`

- [ ] **Step 1: Write the failing tests.** An `mp3` fixture creates `tmp_path / "เพลง v1.2.mp3"` and replaces `cli.analyse` with a function returning a small `Song`.

```python
def test_writes_folder_named_after_song(mp3):
    assert main([str(mp3)]) == 0
    folder = mp3.parent / "เพลง v1.2"
    assert "Chords |" in (folder / "chords.txt").read_text(encoding="utf-8")
    assert json.loads((folder / "song.json").read_text(encoding="utf-8"))["chords"][0]["start"] == 0

def test_existing_folder_is_untouched(mp3, capsys):
    folder = mp3.parent / "เพลง v1.2"; folder.mkdir()
    (folder / "chords.txt").write_text("my edits")
    assert main([str(mp3)]) == 1
    assert (folder / "chords.txt").read_text() == "my edits"
    assert "already exists" in capsys.readouterr().err

def test_missing_file(tmp_path, capsys):
    assert main([str(tmp_path / "no.mp3")]) == 1
    assert "not found" in capsys.readouterr().err

def test_not_audio(tmp_path, capsys):          # uses the real analyse
    bad = tmp_path / "bad.mp3"; bad.write_text("hello")
    assert main([str(bad)]) == 1
    assert "can't read" in capsys.readouterr().err
    assert list(tmp_path.iterdir()) == [bad]

@pytest.mark.parametrize("error", [KeyboardInterrupt, OSError])
def test_interrupted_save_leaves_nothing(mp3, monkeypatch, error):
    def fail(song): raise error
    monkeypatch.setattr(cli, "render_sheet", fail)
    with pytest.raises(error):
        main([str(mp3)])
    assert list(mp3.parent.iterdir()) == [mp3]
```

- [ ] **Step 2:** `uv run pytest tests/test_cli.py`. Expected: FAIL, import error.
- [ ] **Step 3:** Implement.
  - `analyse` loads the audio with librosa before starting any model, so unreadable files fail at once. Only that load maps to "can't read"; model errors surface as themselves.
  - Key comes from the mean of `librosa.feature.chroma_cqt`. Tempo is 60 / median beat gap, or `None` with fewer than two beats.
  - `save` writes to a `tempfile.TemporaryDirectory` beside the target, then renames a subfolder into place.
  - Print one progress line per stage. README: install, usage, output files, known limits.
- [ ] **Step 4:** `uv run pytest`. Expected: all PASS.
- [ ] **Step 5:** Run `uv run chordout` on the real song and read the sheet.
- [ ] **Step 6:** Commit: `add chordout command`.
- [ ] **Step 7: Stop for the accuracy check.** Ask the user for about three songs whose chords they know. For each, compare the sheet bar by bar and score root, chord type and bar position separately. Repeat with the voice-free instrumental as chord input and keep the better source. Show the user the scores and get their go-ahead before Task 5.

### Task 5: Sung pitch to notes

**Files:** Create `src/chordout/melody.py`; Test `tests/test_melody.py`

**Interfaces — Produces:** `frames_to_notes(f0: np.ndarray, times: np.ndarray) -> list[Note]` (Hz, NaN where unvoiced), `transcribe(vocals: np.ndarray, sr: int) -> list[Note]` (mono), `write_midi(notes: list[Note], tempo: float | None, path: Path) -> None`

- [ ] **Step 1: Write the failing tests**

```python
STEP = 0.01
def notes_from(*parts):   # (midi pitch or None, seconds)
    midi = np.concatenate([np.full(round(s / STEP), np.nan if p is None else p) for p, s in parts])
    return frames_to_notes(librosa.midi_to_hz(midi), np.arange(len(midi)) * STEP)

def test_pitch_change_splits():
    notes = notes_from((60, .5), (64, .5))
    assert [n.midi for n in notes] == [60, 64]
    assert notes[1].start == pytest.approx(.5, abs=.03)

def test_silence_splits_same_pitch():
    assert [n.midi for n in notes_from((60, .5), (None, .2), (60, .5))] == [60, 60]

def test_vibrato_is_one_note():
    t = np.arange(0, 1, STEP)
    f0 = librosa.midi_to_hz(69 + .4 * np.sin(2 * np.pi * 5.5 * t))
    assert [n.midi for n in frames_to_notes(f0, t)] == [69]

def test_blip_is_dropped():
    assert notes_from((None, .3), (72, .04), (None, .3)) == []

def test_silence_has_no_notes():
    assert notes_from((None, 1)) == []

def test_real_tone():
    tone = .5 * np.sin(2 * np.pi * 440 * np.arange(22050) / 22050)
    assert [n.midi for n in transcribe(tone, 22050)] == [69]

def test_midi_round_trip(tmp_path):
    write_midi([Note(.5, 1, 60)], 92, tmp_path / "m.mid")
    note = pretty_midi.PrettyMIDI(str(tmp_path / "m.mid")).instruments[0].notes[0]
    assert (note.pitch, note.start) == (60, pytest.approx(.5, abs=.01))
```

- [ ] **Step 2:** `uv run pytest tests/test_melody.py`. Expected: FAIL, import error.
- [ ] **Step 3:** Implement. Within each voiced run, median-filter the pitch over 0.15 s, round to semitones, and start a new note at each change. Drop notes under 0.1 s. `transcribe` resamples to 22050 Hz and uses `librosa.pyin` with `fmin="C2"`, `fmax="C6"` converted to Hz. MIDI tempo defaults to 120 when unknown.
- [ ] **Step 4:** Run again. Expected: PASS.
- [ ] **Step 5:** Commit: `add vocal to notes`.

### Task 6: Add the voice to the command

**Files:** Modify `src/chordout/cli.py`, `src/chordout/melody.py`, `README.md`; Test `tests/test_cli.py`, `tests/test_melody.py`

**Interfaces:**
- Consumes: `separate`, `transcribe`, `write_midi`
- Produces: `has_singing(vocals: np.ndarray, instrumental: np.ndarray) -> bool`. `analyse` now returns `(Song, vocals, instrumental, sr)` and `save` takes those four plus `folder`.

- [ ] **Step 1: Write the failing tests.** Update the `mp3` fixture to the new `analyse` return value, with one note and one second of stereo noise per stem.

```python
def test_faint_leakage_is_not_singing():
    noise = np.random.default_rng(0).normal(0, .1, (2, 44100))
    assert has_singing(noise, noise)
    assert not has_singing(noise * .003, noise)
    assert not has_singing(noise * 0, noise * 0)

def test_all_files_written(mp3):
    main([str(mp3)])
    assert {p.name for p in (mp3.parent / "เพลง v1.2").iterdir()} == {
        "chords.txt", "song.json", "melody.mid", "vocals.wav", "instrumental.wav"}

def test_no_singing_skips_midi_and_says_so(mp3_without_notes, capsys):
    main([str(mp3_without_notes)])
    assert not (mp3_without_notes.parent / "เพลง v1.2" / "melody.mid").exists()
    assert "No singing found" in capsys.readouterr().out
```

- [ ] **Step 2:** `uv run pytest`. Expected: the new tests FAIL.
- [ ] **Step 3:** Implement. There is singing when the loudest one-second RMS of the vocals is within 40 dB of the instrumental's loudest; check it before `transcribe`. Write WAVs with `soundfile` (samples first, so transpose). Use the chord source chosen in Task 4.
- [ ] **Step 4:** `uv run pytest`. Expected: all PASS.
- [ ] **Step 5:** Run on one sung and one instrumental song. Listen to both WAVs, play the MIDI against the vocals, and adjust the smoothing window, minimum length or 40 dB limit if notes are clearly wrong. Report the result to the user.
- [ ] **Step 6:** Commit: `add voice isolation and sung melody`.
- [ ] **Step 7:** Tell the user the chord sheet is done and that the play-along UI design is next.
