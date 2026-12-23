import tracemalloc
from itertools import accumulate, pairwise

import pytest

from chordout.lily import melody_bars
from chordout.rhythm import add_beats, snap, steady_bars
from chordout.song import Note, Song

BEATS = [float(i) for i in range(16)]


def bars(*lengths, pickup=0):
    """Beats one second apart, and the index of the downbeat that starts each bar."""
    return ([float(i) for i in range(pickup + sum(lengths))],
            [float(i) for i in accumulate(lengths[:-1], initial=pickup)])


def snapped(notes, edges=(0,), beats=BEATS):
    return [(n.start, n.end) for n in snap([Note(*note, 60) for note in notes], beats, list(edges))]


# Bars

@pytest.mark.parametrize("lengths, pickup, meter", [
    ([4] * 6, 0, 4),
    ([4] * 6, 2, 4),
    ([3] * 6, 0, 3),
    ([3] * 6, 1, 3),
    ([6] * 4, 0, 3),
    ([8] * 4, 0, 4),
])
def test_even_bars_give_the_meter(lengths, pickup, meter):
    beats, downbeats = bars(*lengths, pickup=pickup)
    got, starts = steady_bars(beats, downbeats, 0.0)
    assert got == meter
    assert starts == beats[pickup::meter]


def test_half_bars_start_where_the_music_starts():
    beats, downbeats = bars(*[2] * 12)
    assert steady_bars(beats, downbeats, 0.1) == (4, beats[::4])
    assert steady_bars(beats, downbeats, 2.1) == (4, beats[2::4])
    # The music starts on neither place, a pickup, so the place with more downbeats wins.
    assert steady_bars([*beats, 24.0], [*downbeats, 24.0], 1.0) == (4, [*beats[::4], 24.0])


def test_a_rare_second_place_does_not_count():
    beats, downbeats = bars(*[4] * 8, 2, 2, *[4] * 8)
    assert steady_bars(beats, downbeats, 2.0) == (4, beats[::4])


@pytest.mark.parametrize("lengths", [
    [4] * 12 + [2] + [4] * 3 + [2] + [4] * 12,      # half a bar off for a while
    [4] * 6 + [3] + [4] * 4 + [5] + [4] * 6,
    [4] * 6 + [1, 1, 2] + [4] * 6,
])
def test_beat_one_stays_for_weak_evidence(lengths):
    beats, downbeats = bars(*lengths)
    assert steady_bars(beats, downbeats, 0.0) == (4, beats[::4])


@pytest.mark.parametrize("lengths", [
    [4] * 40 + [3] + [4] * 40,
    [4] * 12 + [3] + [4] * 60,      # a short first part
    [4] * 20 + [3] + [4] * 60,
    [4] * 40 + [3] + [4] * 14,
    [4] * 25 + [3] + [4] * 40,
    [4] * 30 + [3] + [4] * 60,
    [4] * 60 + [3] + [4] * 20,
    [3] * 28 + [2] + [3] * 40,
    [4] * 40 + [2] + [4] * 40,      # one 2/4 bar
    [4] * 20 + [2] + [4] * 50,
    [4] * 60 + [2] + [4] * 30,
    ([4] * 20 + [2]) * 3 + [4] * 20,
])
def test_beat_one_moves_for_lasting_evidence(lengths):
    beats, downbeats = bars(*lengths)
    assert steady_bars(beats, downbeats, 0.0) == (max(lengths), downbeats)


def test_a_beat_too_many_becomes_a_bar_of_its_own():
    beats, downbeats = bars(*[4] * 30, 5, *[4] * 60)
    _, got = steady_bars(beats, downbeats, 0.0)
    assert set(downbeats) < set(got) and len(got) == len(downbeats) + 1


def test_alternating_places_do_not_hide_a_lasting_move():
    beats, downbeats = bars(*[4] * 30, *[2] * 41, *[4] * 30)
    _, got = steady_bars(beats, downbeats, 0.0)
    assert set(downbeats[:30] + downbeats[-30:]) <= set(got)


def test_many_half_bars_start_with_the_music():
    # The model's downbeats for a recording whose bars are known: often on beat 3, and 22 bars in a row at first.
    beats, downbeats = bars(*[2] * 3, *[4] * 22, *[2] * 102, *[4] * 9, *[2] * 6, *[4] * 13, *[2] * 2, 1)
    assert len(beats) == 403
    assert steady_bars(beats, downbeats, 0.0) == (4, beats[::4])


@pytest.mark.parametrize("meter", [3, 4])
@pytest.mark.parametrize("before", [1, 4, 30])
@pytest.mark.parametrize("pickup", [0, 1, 2])
@pytest.mark.parametrize("pause", [5, 6, 7, 8, 23])
def test_bars_start_afresh_after_a_long_pause(meter, before, pickup, pause):
    resumed = meter * before - 1 + pause        # the pause starts on the last beat of a bar
    first = resumed + pickup
    beats = [float(i) for i in range(first + 4 * meter)]
    heard = beats[:meter * before] + beats[resumed:]
    downbeats = beats[:meter * before:meter] + beats[first::meter]
    _, got = steady_bars(beats, downbeats, 0.0, heard)
    assert set(downbeats) <= set(got)
    lengths = [int(b - a) for a, b in pairwise(got)]
    short = [i for i, length in enumerate(lengths) if length != meter]
    # Whole bars where they fit. Otherwise one short bar, the last to start in the pause.
    assert len(short) == (first % meter != 0) and all(resumed - meter < got[i + 1] <= resumed for i in short)


def test_a_long_pause_says_nothing_about_the_meter():
    beats = [float(i) for i in range(27)]
    heard = [beat for beat in beats if beat % 9 < 5]
    assert steady_bars(beats, [0.0, 4.0, 9.0, 13.0, 18.0, 22.0], 0.0, heard)[0] == 4


def test_downbeat_off_the_beat_takes_the_nearest():
    assert steady_bars(BEATS[:8], [0.02, 3.97], 0.0) == (4, [0.0, 4.0])


@pytest.mark.parametrize("beats, downbeats", [([], []), ([], [1.0]), ([1.0, 2.0], []), ([1.0], [1.0])])
def test_no_downbeats_no_meter(beats, downbeats):
    assert steady_bars(beats, downbeats, 0.0) == (None, [])


# Notes

def test_notes_go_to_the_nearest_sixteenth():
    assert snapped([(0.04, 0.47), (1.27, 1.49), (2.7, 3.55)]) == [(0, .5), (1.25, 1.5), (2.75, 3.5)]


def test_plainer_steps_are_slightly_preferred():
    assert snapped([(1.14, 2)]) == [(1, 2)]
    assert snapped([(1.39, 2)]) == [(1.5, 2)]
    assert snapped([(1.17, 2)]) == [(1.25, 2)]


def test_steps_follow_uneven_beats():
    assert snapped([(2.05, 2.9)], beats=[0.0, 1.0, 3.0, 4.0]) == [(2, 3)]


def test_heard_times_are_kept():
    assert snap([Note(0.04, 0.97, 60)], BEATS, [0]) == [Note(0, 1, 60, (0.04, 0.97))]


def test_a_small_spill_is_trimmed_to_the_chord():
    assert snapped([(2.5, 4.15)], [0, 4]) == [(2.5, 4)]


def test_a_slightly_early_note_starts_with_its_chord():
    assert snapped([(3.83, 5)], [0, 4]) == [(4, 5)]
    assert snapped([(3.83, 5)], [0]) == [(3.75, 5)]


def test_a_short_note_on_the_edge_goes_where_most_of_it_lies():
    assert snapped([(3.9, 4.17)], [0, 4]) == [(4, 4.25)]
    (start, end), = snapped([(3.83, 4.1)], [0, 4])
    assert start < end == 4
    (start, end), = snapped([(3.9, 4.06)], [0, 4])      # its nearest step is in the other slot
    assert start < end == 4


@pytest.mark.parametrize("spill", [.1, .16, .18])
def test_joined_notes_stay_joined_at_a_chord(spill):
    assert snapped([(2, 4 + spill), (4 + spill, 5)], [0, 4]) == [(2, 4), (4, 5)]


def test_a_rest_after_a_chord_change_stays():
    assert snapped([(2, 4.18), (4.3, 5)], [0, 4]) == [(2, 4), (4.25, 5)]


def test_a_note_that_carries_on_stays_whole():
    assert snapped([(3.5, 5)], [0, 4]) == [(3.5, 5)]
    assert snapped([(3.77, 4.5)], [0, 4]) == [(3.75, 4.5)]
    assert snapped([(1, 9.1)], [0, 4, 6, 9]) == [(1, 9)]


def test_a_short_gap_is_closed_but_not_past_a_chord():
    assert snapped([(0, .75), (1, 2), (2.5, 3)]) == [(0, 1), (1, 2), (2.5, 3)]
    assert snapped([(3, 4), (4.25, 5)], [0, 4]) == [(3, 4), (4.25, 5)]


def test_notes_on_one_step_share_it():
    got = snapped([(1, 1.06), (1.06, 1.12), (1.12, 2)])
    assert [start for start, _ in got] == [1, 1.125, 1.25]
    assert snapped([(1, 1.08), (1.08, 2)]) == [(1, 1.125), (1.125, 2)]


@pytest.mark.parametrize("notes", [
    [(i * .06, i * .06 + .05) for i in range(60)],        # faster than any step
    [(15.9 + i * .06, 15.95 + i * .06) for i in range(9)],
    [(1 + i * .13, 1.13 + i * .13) for i in range(80)],
])
def test_no_note_is_lost_merged_or_empty(notes):
    got = snapped(notes, [0, 1, 2, 3, 7])
    assert len(got) == len(notes)
    assert all(start < end for start, end in got)
    assert all(a[1] <= b[0] for a, b in pairwise(got))


def test_notes_outside_the_beats_are_kept_in_order():
    beats = [i + 1.5 for i in range(4)]
    got = snapped([(0, .1), (.1, .9), (1.6, 2.4), (8, 9)], beats=beats)
    assert len(got) == 4
    assert got[0][0] >= 0
    assert got[2:] == [(1.5, 2.5), (8, 9)]


def test_no_notes():
    assert snap([], BEATS, [0]) == []


def test_only_a_stretch_in_triplets_uses_thirds():
    off = [.02, -.03, .03, -.01, .02]
    straight = [(i / 2 + off[i % 5], i / 2 + .5) for i in range(1, 16)]
    triplets = [(8 + i / 3 + off[i % 5], 8 + (i + 1) / 3) for i in range(1, 24)]
    got = [start for start, _ in snapped(straight + triplets)]
    assert got == pytest.approx([i / 2 for i in range(1, 16)] + [8 + i / 3 for i in range(1, 24)])
    # One loose beat is not a stretch.
    assert [start for start, _ in snapped(straight + [(8.33, 8.66), (8.67, 9)])][-2:] == [8.25, 8.75]


def test_triplets_are_printed_as_triplets():
    notes = snap([Note(i / 3, (i + 1) / 3, 60) for i in range(24)] + [Note(8, 9.5, 62)], BEATS, [0])
    printed = melody_bars(Song("", "C", False, 60.0, BEATS, [0.0, 4.0, 8.0, 12.0], [], notes))
    assert printed[0] == " ".join([r"\tuplet 3/2 { c'8 c'8 c'8 }"] * 4)
    assert printed[2] == "d'4. r8 r2"
    held = snap([Note(i / 3, (i + 1) / 3, 60) for i in range(22)] + [Note(22 / 3, 9, 62)], BEATS, [0])
    printed = melody_bars(Song("", "C", False, 60.0, BEATS, [0.0, 4.0, 8.0, 12.0], [], held))
    assert printed[1].endswith(r"\tuplet 3/2 { c'8 d'4 ~ }")
    assert printed[2] == "d'4 r2."


# The end of a piece

@pytest.mark.parametrize("end, bars", [(5.5, 2), (8.1, 2), (8.4, 3), (14.5, 4)])
def test_beats_go_on_to_the_end_of_the_last_bar(end, bars):
    beats, downbeats = add_beats(BEATS[:7], [0.0, 4.0], 4, [Note(5, end, 60)])
    assert beats == [float(i) for i in range(4 * bars)]
    assert downbeats == [4.0 * i for i in range(bars)]


def test_a_short_note_after_the_last_beat_gets_a_bar():
    assert add_beats(BEATS[:4], [0.0], 4, [Note(4, 4.25, 60)]) == (BEATS[:8], [0.0, 4.0])


@pytest.mark.parametrize("first, start, beats, downbeats", [
    (3, 2.1, [2, 3, 4, 5, 6], [3]),                     # a pickup
    (6, .6, [0, 1, 2, 3, 4, 5, 6, 7, 8, 9], [2, 6]),    # and a whole bar
    (1.5, .1, [0, .5, 1.5, 2.5, 3.5, 4.5], [1.5]),      # never before the recording
    (3, 2.9, [3, 4, 5, 6], [3]),                        # it is still heard on the first beat
])
def test_notes_before_the_first_beat_get_beats(first, start, beats, downbeats):
    found = [first + i for i in range(4)]
    assert add_beats(found, [first], 4, [Note(start, start + .3, 60)]) == (beats, downbeats)


# Long songs

def test_a_long_line_needs_little_memory():
    notes = [Note(i / 4 + .02 * (i % 3), i / 4 + .2, 60) for i in range(8000)]
    tracemalloc.start()
    out = snap(notes, [float(i) for i in range(2001)], list(range(0, 2000, 2)))
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    assert [note.start for note in out] == [i / 4 for i in range(8000)]
    assert peak < 60e6


def test_a_crowd_of_notes_is_spread_over_as_many_steps():
    crowd = [Note(9 + i / 1000, 9.5, 60) for i in range(200)]
    before = [Note(i / 4, i / 4 + .2, 60) for i in range(36)]
    out = snapped([(n.start, n.end) for n in [*before, *crowd, Note(12, 13, 60), Note(40, 41, 60)]])
    starts = [start for start, _ in out]
    assert len(set(starts)) == 238 and starts == sorted(starts) and starts[-1] == 40
