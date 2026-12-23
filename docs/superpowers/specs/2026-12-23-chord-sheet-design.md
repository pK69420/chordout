# chordout: MP3 to chord sheet, sheet music and player

Status: first version approved 2026-12-23. Revised at the user's request to add LilyPond sheet music and an app with sectional piano playback; revision approved 2026-12-23. Items marked **(call)** were chosen by Claude, not stated by the user.

## Intent

Turn an MP3 into a readable chord sheet with detailed chords (Cmaj7, Am9), and the sung melody as a second line of notes. Print it as sheet music, and let the user hear any section of it on a simple instrument.

Working assumption, offered to the user and not corrected: it is for learning and playing songs without working them out by ear.

## Goals, in order

1. MP3 in, chord sheet out, laid out in bars.
2. The voice isolated, and its melody written as notes on the sheet and as a MIDI file.
3. Sheet music made with a LilyPond script: the sung melody on a staff with chord names above it.
4. An app where the user picks a section of the song and hears it on a simple instrument such as piano.

## Non-goals for this version

- Live transcription, sorting notes by instrument, sheet music for anything but the sung melody, chords and piano pieces.
- Finding verses and choruses automatically. A section is any run of bars the user picks **(call)**.
- Loading an MP3 from inside the app. The command does the conversion and the app opens the result **(call)**. The app that does this has its own design, `2026-12-24-app-design.md`.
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
| `chords.txt` | the chord sheet, with the simple melody |
| `melody.mid`, `melody-detailed.mid` | the sung melody, simple and detailed |
| `vocals.wav`, `instrumental.wav` | the isolated voice, and everything else |
| `sheet.ly`, `sheet.pdf` | the LilyPond script, which can be corrected by hand, and the printed sheet music, with the simple melody |
| `sheet-detailed.ly`, `sheet-detailed.pdf` | the same with the detailed melody |
| `player.html` | the app; it opens in the browser when the command finishes |
| `song.json` | the same results as data, for later features |

`chords.txt`, four bars per row:

    My Song        Key: C (estimated)    Time: 4/4 (estimated)    Tempo: 92

    0:00
    Chords | Am9 . . .   | Cmaj7 . . . | Fmaj7 . G7 . | C . . .     |
    Voice  | E4 G4 A4    | B4 G4       | A4 C5        | B4          |

Each dot is a beat on which the chord continues. The voice line lists each bar's notes in order; exact timing is in the MIDI file. Columns widen to fit.

`player.html`:

    My Song      Key: C (estimated)   Tempo: 92                                  [Sheet music]
    [Play] [|<] [ ] Loop  [speaker] ----o  (*Simple*|Detailed)
    (Backing track|Original song|*Piano melody*|Backing + melody|Voice + chords|Voice only|No sound)  [x] Melody [x] Chords
              v
    1         |    .    .    .   2    .    .    .    3    .    .    .
    [ Am9     |                ] [ Cmaj7           ] [ Fmaj7  ] [ G7   ]
        [E4]  |    [G4]                [B4]
              |          [A4 ]            [G4 ]         [A4  ]
              ^ the "now" line; the song moves past it, right to left
    Bars 2-3  [Whole song]   Click a first and a last bar to pick a section
    | 1 Am9 . . . | 2 Cmaj7 . . . | 3 Fmaj7 . G7 . | 4 C . . . |

**Play-along (user request).** The strip is the main view, to scale in time. The current chord and note light up and what has been played fades. Position comes from the audio clock on every frame, so sound and picture can't drift apart. The strip can be dragged or scrolled when stopped, and a click plays from there. With reduced motion it steps by bar.

**Sound (user request).** One of seven: backing track, original song, piano melody, backing + melody, voice + chords, voice only, or no sound. The two layered ones are a user request: the transcribed melody on piano over the original backing track, and the original voice over the transcribed chords on piano. Their parts are turned down so that neither drowns the other and the sum doesn't clip, as measured on two songs. The Melody and Chords boxes belong to the piano melody alone, and are greyed out for the others: hiding them would move the strip. A song is only offered the sounds it has parts for. The separated voice and instrumental are in the page as MP3 and are decoded when first chosen. Both run on the piano's clock and are only turned up or down, so changing the sound keeps the place.

**Volume (user request).** A speaker button that mutes, also with M, and a slider, for everything that is heard. The browser's storage keeps the level between songs where it is allowed. Silence and levels under 20% are not kept, so that no page opens without sound **(call)**.

**The bars under the strip (call).** The strip shows about four bars; the overview shows the whole song and is where sections are picked. The sung notes are left out there, because the strip has them.

**Sheet music (user request).** A button at the top right opens the pages of the current version beside the strip, or over it in a narrow window, with a button that saves the PDF. It is closed at first.

With nothing picked, Play covers the whole song. Picking bars stops the sound. Pause keeps the place.

**Simple and detailed (user request).** The detailed melody keeps quick slides and ornaments as notes. The simple one starts a new note only where the model is surer of one, so most of them join the note beside them. The switch opens on Simple and changes the notes on the strip, the melody sound and the sheet music together, also while playing. A song without singing has no switch.

**Piano pieces (user request).** A recording without singing is an arrangement, so it is written for the right and left hand: a piano staff, `piano.mid` with a track for each hand, and Right and Left lines in `chords.txt`, two bars per row, instead of Voice. The strip shows both hands, the left one outlined as well as in another colour. The sounds are the original song, the piano and no sound, and each hand can be turned off to practise it.

**Song library (user request).** The user expected one app, not a separate file per song. `library.html`, beside the song folders, lists every folder that has both `song.json` and `player.html`: title, singing or piano piece, key, tempo and length, newest first by the time the player was made, with a search box for titles. It is written again after every conversion, and by `chordout --library FOLDER` after songs are moved, renamed or deleted. It is one offline page in the player's style.

The player links back with "All songs". A page opened from disk can't look for other files, so it shows the link when it was opened from the library or when its folder has the song's name **(call)**. A whole song folder moved away from its library therefore keeps a link that leads nowhere.

## Approaches considered

### Naming the chords

| | Trade-off |
|---|---|
| 1. Hand-written FFT chord matching | Transparent and easiest to take live, but weakest on detailed chords |
| **2. Pretrained chord model (chosen)** | Covers the detailed chords wanted; harder to explain its mistakes, and live needs more work |
| 3. Both, compared | Could flag unsure chords, but the most work and may flag too many correct ones |

The user was open to 2 or 3 and left the choice to Claude, also suggesting a vocal-to-MIDI and ACR (automatic chord recognition) pipeline. The choice is 2, plus our own vocal-to-MIDI step. Approach 3 can be added later without changing the rest.

### The app

| | Trade-off |
|---|---|
| **1. One self-contained web page per song (chosen, call)** | Works offline by double-clicking; nothing to install or keep running. Conversion stays in the command |
| 2. Local web app with a server | Could load MP3s in the browser, but needs a running server, progress and job handling |
| 3. Native Mac app | Feels most like an app; by far the most work |

### The piano sound

Made in the browser with Web Audio **(call)**: a plain, piano-like tone, with no downloads. Recorded piano samples would sound more real, but add large files. They can replace the tone later.

## How it works

    MP3 -> separation -> no voice -> chord model -> chords --+-> key
                      -> voice -> pitch -> notes ------------+-> sheet, JSON
        -> beat model -> evened beats and bars --------------+-> MIDI
                                                             +-> LilyPond script -> PDF
                                                             +-> player page

**Technology (call):** Python 3.12, managed with `uv`, on the user's Apple Silicon Mac.

1. **Chords:** `lv-chordia`, `submission` vocabulary. It includes maj7, m7, 7, 9, maj9, m9, 11, 13, sus, dim, aug and common slash chords. It has no 6th chords or m11. It is given the audio without the voice, which read better than the full mix in the accuracy check.
2. **Beats and bars:** `beat-this`, which returns beats and downbeats in seconds. Where the model mixed two beat levels, long gaps are split so the beats are even, but never faster than 140 BPM. The time signature, 3/4 or 4/4, is guessed for the whole song from the distances between downbeats, and beat 1 keeps one place. Beat 1 moves only when 10 more downbeats agree with a new place, as after a 2/4 bar or a slipped beat. Where at least a third of the downbeats are half a bar apart, the model can't tell beat 1 from beat 3: both places then count as one, and the bars start where the music starts. That does not apply if each place has a stretch of 10 bars of its own. Tempo is 60 / median beat gap.
3. **Separation:** `demucs`, default `htdemucs` model. The instrumental is the sum of the non-vocal stems.
4. **Vocal to MIDI (our code):**
   - GAME 1.0.3 medium (openvpi, MIT licence, ONNX) finds the notes, so a pitch repeated on a new syllable is a new note. The user rejected splitting by pitch alone, which merged those. A note edge needs a score of 0.05 in the detailed melody and 0.2 in the simple one; that a note is sung needs 0.2 in both.
   - The voice is given to GAME in phrases, split at pauses of 0.3 s or more. Its memory grows with the square of the length, so singing that goes on for more than 20 s is cut at the quietest spot. Both sides hear 1 s past the cut, so GAME hears at most 22 s at once, and each note there is kept once.
   - The same MP3 gives the same melody every time: GAME's sampling and the random shift in `demucs` have fixed seeds.
   - GAME's files (180 MB) are downloaded from its GitHub release the first time a song has singing, checked by SHA-256, and kept in `~/.cache/chordout`.
   - **FFT (user request):** a note is also cut where the voice's spectrum clearly gains new sound, away from the note's edges.
   - `swift-f0` on the voice gives pitch and confidence every 16 ms. The first and last fifth of a note are left out, where the voice comes from or goes to another pitch. If `swift-f0` is sure of at least half of the rest, the note gets the pitch the voice reaches: of all stretches half as long as that rest, the one with the highest median gives the pitch. A voice slides up into notes, dips inside them and falls away at their end, and a median over the whole note came out too low. But where 70% of the rest, and at least 80 ms, is within 0.25 semitone of GAME's pitch, that pitch stays: the voice held the note and only then rose out of it. And where the rest covers at most 1.2 semitones, as in vibrato of 0.6 to each side, its median is used. On the measured song that second rule gives 0.6 points with SwiftF0; with CREPE's pitches it gives 0.4 in the simple melody and costs 0.6 in the detailed one. Without a sure pitch GAME's own is used, and also where the pitch reached is more than 1.5 semitones from GAME's and not held: within half a semitone for 35% of the rest and at least 80 ms. So a consonant or slide doesn't become a wrong note. A piece cut off at an attack keeps its note's pitch under the same rule. Its model ships in the package (MIT licence). It replaced `librosa.pyin`, which was off the beat and weak on high and low notes.
   - Skip all of this where the voice track is only faint leakage. Drop notes under 50 ms.
   - Remove the singer's overall tuning offset. It is measured on the medians of whole notes, because the pitches reached lie above the tuning wherever the voice slides. If the notes don't agree on an offset (rap, speech), remove none.
   - **Key and chord (user request):** write each pitch as the nearest semitone. One outside both the key and the chord at the middle of the note must be sung clearly. This looks at the whole note with its ends: its median is within 0.25 semitone of that semitone, and 45% of its tracked pitches, at least 7 of them (0.11 s), are within 0.5; a note of 5 or 6 must have them all there. It is not written if the voice went on to a pitch more than 1.5 semitones away. If not clear, the note goes to the nearest semitone inside. So a held outside note stays, also with some vibrato, and a slide that happens to end near one doesn't make one. Without tracked pitches there is no such evidence, and the note goes inside. A minor key has the notes of its relative major; its raised 7th comes with the V chord. If more than 15% of the singing is clearly outside the key, the key is wrong for it, and pitches are only rounded.
   - Drop fake leaps: notes of 0.2 s or less, 8 or more semitones from the notes around them, where the pitch was unsure. Confident high notes stay.
   - **Transitions (user request):** a short note, under 0.16 s in the simple melody and 0.08 s in the detailed one, joins a touching neighbour at most 2 semitones away if the voice shows no new syllable there: loudness dips under 6 dB, and no clear attack from 35 ms before to 90 ms after its start, leaving out the last 35 ms, where the next note's attack begins. The weakest break joins first, the longer note gives the pitch, and no time is lost. A note that was joined, or that took one in, joins no further, so at most three become one. This runs on the notes as sung, before they are moved to the beat.
   - **A note left or slid down to:** the pitch reached is wrong where a voice holds a note and then falls or bumps away from it. So if the note written is not in the chord, the whole note is looked at once more, after the transitions are joined. If its first 6 tracked pitches (0.1 s) hold 5 in a row within 0.3 semitone, their median is a note of the chord, and the voice is near that at least as long as near the note written, the note of the chord is written. If the voice never stays within 1.2 semitones for 80 ms, so only slides, and ends on or below the next semitone down, that one is written if it is in the chord and the pitch reached is at most 1.25 above it. If the key doesn't fit the singing, neither is done.
   - **Repeats of a phrase:** `repeats.py` finds stretches of 4 bars that repeat: at least 65% of their notes have a partner at the same place in the bar (within 3.75% of a bar: 0.15 beat in 4/4, 0.11 in 3/4) and at most a semitone away. Each bar must be at least half alike itself, and a likeness more than 0.15 below a bar's closest one doesn't count, so a verse is not mixed with a similar pre-chorus. The partners' measured pitches must also differ by less than half a semitone in the median, over the stretch and in each bar, so a phrase that comes back a semitone higher or lower is no repeat. It looks at the simple melody, and the result is used for both versions.
     - A phrase can also repeat itself. Two groups of repeating bars form one wider group if they are as alike and as equal in pitch as that in the median, and each bar has one of the other group at most 4 bars away. Without that last limit, a chorus in a new key was pulled to a like bar of an earlier phrase.
     - The notes at one place in the bar vote on the pitch there, each for its own. At least 60% and at least two votes decide, at any distance. First the sure notes of the wider group vote. A note is sure if the voice stays within 1.2 semitones for 80 ms somewhere in it; a scoop does not. If they don't decide, all notes of the bar's own group vote. If those don't either, and the repeats differ by one semitone, all places in the bar that are split between the same two pitches decide.
     - Real variation is left alone where it can be told: a clear note, with at least 70% of its tracked pitches, and at least 80 ms, within 0.25 semitone of the pitch written; a note that the sure ones of its own group agree on, such as a different ending of the phrase; and a note that belongs to its own chord but not to the chord of any repeat that outvotes it. A variation sung less clearly is lost.
     - This comes last and changes pitches only, so no note is added, dropped or moved.
   - Write MIDI with `pretty_midi`, which `lv-chordia` already installs.
   - Some syllables are still missed and some notes cut in two; the user prefers extra notes to missing ones. A short real leap with an unsure pitch can be dropped, and a confident wrong one can stay.
   **Piano pieces:** without singing, `transkun` 2.0.1 (MIT licence, weights in the package) finds the notes of the whole recording. Our code does the rest:
   - Hands: a pitch divides them, and it moves with the music. Its path is chosen for the whole piece at once: away from the notes nearby, no hand reaching wider than 11 semitones, and moving little.
   - Notes at most 50 ms apart are struck together and snap as one, in both hands. A constant delay against the beats is measured for each song and removed. Up to a tenth of a beat it is clear. A longer one, up to 100 ms and less than a quarter of a beat, is removed only if the beats and halves carry clearly more notes that way, because it looks the same as being early for the next sixteenth.
   - A note lasts until the next in its hand if that is within 4 beats. The outer line, the top of the right hand or the bottom of the left, is held if it sounds 0.15 beat into the next note, and an inner note if it sounds a full beat into it. More than two lines in a hand are cut to two, keeping the one that began first.
   - Beats are added before the first and after the last one found where notes lie outside them, so every note is printed. The last bar is filled up.
5. **Key:** correlate how long each note sounds in the recognised chords with major and minor key profiles. Used for the header and to choose sharps or flats (Bb rather than A#).
6. **Layout (our code):** snap chord changes to the nearest beat. If two land on one beat, keep the one lasting longer. Translate labels such as `A:min9` to `Am9`, and slash degrees such as `C:maj/3` to `C/E`. No chord prints as `N.C.`.
   Notes snap too, when there are bars: starts go to sixteenths, slightly preferring plainer steps, or to triplets in stretches where the notes fit those clearly better. Notes on one step share it as 32nds, so none is merged or dropped. A note reaching less than 3/16 of a beat into another chord is kept out of it; one that reaches further stays whole. When a note is trimmed, the next one sung without a break starts on the chord too. Sheet music, MIDI, strip and piano sound use the snapped notes, and `song.json` also has the times as heard.
7. **Sheet music:** LilyPond 2.26, installed with `brew install lilypond`. (The PyPI package is an old Intel-only build.)
   - Our code writes the script and LilyPond draws it.
   - Notes are printed as snapped (step 6), with ties across bar lines.
   - The time signature is printed as an estimate. A short first bar is a pickup.
   - A bar without notes prints one slash per beat, to show where the chords change.
   - Low voices use the treble clef that sounds an octave down.
   - Known limits: swing comes out as sixteenths or triplets, triplet sixteenths as plain ones, and 6/8 songs in 3/4 or 4/4.
8. **Player:** one HTML page. All its data is in one JSON block: the song, the recording as MP3, and the sheet music as drawings and PDF. It is 4 to 10 MB. Chords play as block chords with a bass note, the melody as single notes. It holds both versions of the melody. It never uses the network.

## When things go wrong

- File missing, not readable as audio, silent, shorter than a second or longer than 7 minutes: one-line error, nonzero exit, nothing written. The limit was measured: the chord model reads the whole song at once, and 7 minutes takes 8.2 GB. There is no option to override it.
- Only MP3, WAV, FLAC and OGG are promised. For anything unreadable, the error says to convert it first, naming M4A.
- The folder can't be written: stop before the slow steps. A full disk later on: one-line error, nothing left behind. The same goes for Ctrl-C.
- Output folder already exists: stop and say so, since the user may have corrected the sheet by hand.
- A failure part-way: write results only after every step succeeds.
- No singing found: write a piano piece, and say so. If that has no notes either, leave out the MIDI files and write the chords only.
- No usable bars found: lay chords out by timestamp instead, and say so. Skip the sheet music; the player's sections are then chords instead of bars.
- LilyPond not installed: stop before the slow steps and give the install command.
- LilyPond fails on a song: the one exception to all-or-nothing. Keep every other file and `sheet.ly`, and say the PDF is missing. If only one version's sheet was drawn, the player shows it for both, with a note.
- The voice, beat or note model can't be downloaded or saved, or the note model's files are damaged: one-line error that says which, nothing written.
- The browser can't be opened: print the path of the player.
- The library page can't be written, or a `library.html` there isn't chordout's: say so in one line and leave it alone. The finished song is kept and opens.
- A `song.json` can't be read: leave that song out of the library and say so in one line. Fields that older versions didn't write are just not shown. A folder that can't be opened is skipped.

## Checking it

- **First task, before building the rest (done):** install the model packages together and run each on one real song. This was the biggest technical unknown.
- **Automated tests** for our own logic: chord-name translation, beat snapping, phrases, attacks and note pitches (from synthetic tones), sheet layout, note rounding, the LilyPond script, chord pitches, the player's data and the library page. No model downloads in these tests.
- **Accuracy check:** about three songs whose chords the user knows, compared bar by bar, with root, chord type and bar position scored separately. The user judges whether it is good enough to use.
- **Sheet music:** LilyPond draws every chord type and a test song without warnings.
- **Player:** playback logic runs in Node against a pretend audio clock, as part of the tests. Scrolling, sound and look are checked in a real browser.

## Order of work

1. Tools run together on one song.
2. Chord sheet without the Voice line. Usable on its own; accuracy check happens here.
3. Separation, vocal notes, MIDI and the Voice line.
4. LilyPond sheet music.
5. The player.
6. The song library.

## Left to the builder

Internal file layout, and progress messages.
