# chordout: MP3 to chord sheet

Status: approved 2026-12-23. Items marked **(call)** were chosen by Claude, not stated by the user.

## Intent

Turn an MP3 into a readable chord sheet with detailed chords (Cmaj7, Am9), and the sung melody as a second line of notes.

Working assumption, offered to the user and not corrected: it is for learning and playing songs without working them out by ear.

## Goals, in order

1. MP3 in, chord sheet out, laid out in bars.
2. The voice isolated, and its melody written as notes on the sheet and as a MIDI file.

## Non-goals for this version

- Play-along screen: committed as the next feature, see "Next: the UI".
- Sheet music, live transcription, sorting notes by instrument.
- Lyrics, harmonies or backing vocals as separate lines, training our own models.

## Anti-goals

- A sheet that looks finished but can't be followed: wrong bar lines are as bad as wrong chords.
- Reducing chords to plain major/minor to look more accurate.
- Uploading the user's music anywhere. Models may be downloaded on first run; audio stays on the Mac.

## What the user sees

    $ chordout "My Song.mp3"

Creates a folder `My Song/` beside the MP3 **(call)**:

| File | Contents |
|---|---|
| `chords.txt` | the chord sheet |
| `melody.mid` | the sung melody |
| `vocals.wav`, `instrumental.wav` | the isolated voice, and everything else |
| `song.json` | the same results as data, for the later play-along screen |

`chords.txt`, four bars per row:

    My Song        Key: C (estimated)    Tempo: 92

    0:00
    Chords | Am9 . . .   | Cmaj7 . . . | Fmaj7 . G7 . | C . . .     |
    Voice  | E4 G4 A4    | B4 G4       | A4 C5        | B4          |

Each dot is a beat on which the chord continues. The voice line lists each bar's notes in order; exact timing is in the MIDI file. Columns widen to fit.

## Approaches considered

| | Trade-off |
|---|---|
| 1. Hand-written FFT chord matching | Transparent and easiest to take live, but weakest on detailed chords |
| **2. Pretrained chord model (chosen)** | Covers the detailed chords wanted; harder to explain its mistakes, and live needs more work |
| 3. Both, compared | Could flag unsure chords, but the most work and may flag too many correct ones |

The user was open to 2 or 3 and left the choice to Claude, also suggesting a vocal-to-MIDI and ACR (automatic chord recognition) pipeline. The choice is 2, plus our own vocal-to-MIDI step. Approach 3 can be added later without changing the rest.

## How it works

    MP3 -> chord model (full mix) ------> chords --+
        -> beat model ------------------> bars ----+-> sheet, JSON
        -> separation -> voice -> pitch -> notes --+-> MIDI

**Technology (call):** Python 3.12, managed with `uv`, on the user's Apple Silicon Mac.

1. **Chords:** `lv-chordia`, `submission` vocabulary. It includes maj7, m7, 7, 9, maj9, m9, 11, 13, sus, dim, aug and common slash chords. It has no 6th chords or m11. It is given the original mix, because that is the documented use. Try the voice-free version during the accuracy check and keep whichever is better.
2. **Beats and bars:** `beat-this`, which returns beats and downbeats in seconds. Tempo is 60 / median beat gap.
3. **Separation:** `demucs`, default `htdemucs` model. The instrumental is the sum of the non-vocal stems.
4. **Vocal to MIDI (our code):**
   - `librosa.pyin` on the voice gives pitch and voiced/unvoiced per frame.
   - Smooth out vibrato and slides, round to semitones, split when the pitch changes or the voice stops, and drop very short notes.
   - Write MIDI with `pretty_midi`, which `lv-chordia` already installs.
   - Repeated notes sung on one pitch without a gap will merge into one. Accept this and state it as a known limit.
5. **Key:** correlate the song's average chroma with major and minor key profiles. Used for the header and to choose sharps or flats (Bb rather than A#).
6. **Layout (our code):** snap chord changes to the nearest beat. If two land on one beat, keep the one lasting longer. Translate labels such as `A:min9` to `Am9`, and slash degrees such as `C:maj/3` to `C/E`. No chord prints as `N.C.`.

## When things go wrong

- File missing, or not readable as audio: one-line error, nonzero exit, nothing written.
- Output folder already exists: stop and say so, since the user may have corrected the sheet by hand.
- A failure part-way: write results only after every step succeeds.
- No singing found: leave out the Voice line and the MIDI file, and say so.
- No usable bars found: lay chords out by timestamp instead, and say so.

## Checking it

- **First task, before building the rest:** install the three tools together and run each on one real song. None has been run yet, and this is the biggest technical unknown. Report run time.
- **Automated tests** for our own logic: chord-name translation, beat snapping, note splitting (from synthetic tones of known pitch) and sheet layout. No model downloads in these tests.
- **Accuracy check:** about three songs whose chords the user knows, compared bar by bar, with root, chord type and bar position scored separately. The user judges whether it is good enough to use.

## Order of work

1. Tools run together on one song.
2. Chord sheet without the Voice line. Usable on its own; accuracy check happens here.
3. Separation, vocal notes, MIDI and the Voice line.

## Next: the UI

The user asked that this not be forgotten. Once the chord sheet works, the next feature is a play-along screen in the spirit of Simply Piano and guitar chord apps: the song plays while the chords and sung notes move with it, and the voice or the band can be muted. It gets its own design and look-and-feel discussion before it is built.

This version prepares for it by saving `song.json` (chords, notes, beats and bars, all with times in seconds) and the two separated audio files.

## Left to the builder

Smoothing window, minimum note length, internal file layout, and progress messages.
