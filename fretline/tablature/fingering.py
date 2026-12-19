"""Map sounding MIDI notes to six-string tab using a bounded phrase search."""

from dataclasses import dataclass
from heapq import nsmallest
from numbers import Integral
from typing import NamedTuple


FRETS = 24
MAX_SPAN = 5  # Difference between fretted positions, excluding open strings.
CHORD_WINDOW = 0.040


class _Placement(NamedTuple):
    string: int
    fret: int
    pitch: int
    end: float
    start: float


@dataclass(slots=True)
class _Path:
    cost: float
    position: float | None
    ringing: tuple[_Placement, ...]
    time: float
    chord: tuple[_Placement, ...]
    previous: "_Path | None"


def _chords(notes):
    chord = []
    for note in sorted(notes, key=lambda n: n["start"]):
        # Anchor the window to the first onset so fast runs don't chain together.
        if chord and note["start"] > chord[0]["start"] + CHORD_WINDOW:
            yield chord
            chord = []
        chord.append(note)
    if chord:
        yield chord


def _shapes(chord, tuning, capo):
    """Build shapes one pitch at a time, retaining fallback paths for noisy chords."""
    shapes = [(0.0, ())]
    seen = set()
    for note in sorted(chord, key=lambda n: -n["confidence"]):
        pitch = note["pitch"]
        if pitch in seen:
            continue
        seen.add(pitch)
        options = []
        for index, base in enumerate(tuning):
            fret = pitch - base - capo
            if 0 <= fret <= FRETS - capo:
                options.append(_Placement(6 - index, fret, pitch, note["end"], note["start"]))
        if not options:
            continue

        candidates = []
        for cost, shape in shapes:
            # Dropping substantial notes is more expensive than a position change.
            candidates.append((cost + 25 + 30 * note["confidence"], shape))
            for new in options:
                if any(p.string == new.string for p in shape):
                    continue
                if new.fret and any(p.fret and abs(p.fret - new.fret) > MAX_SPAN for p in shape):
                    continue
                # Prefer lower frets and pitches in natural string order.
                crossings = sum((p.pitch - pitch) * (p.string - new.string) > 0 for p in shape)
                candidates.append((cost + 0.08 * new.fret + crossings, shape + (new,)))
        shapes = nsmallest(48, candidates, key=lambda item: item[0])

    for cost, shape in shapes:
        if not shape:
            continue
        frets = [p.fret for p in shape if p.fret]
        low, high = min(frets, default=0), max(frets, default=0)
        stretch = max(0, high - low - 3)
        yield cost + stretch ** 2, shape, low, high


def _extend(path, time, cost, shape, low, high):
    position = path.position
    if low:
        center = (low + high) / 2
        if position is not None:
            # A pause gives the player time to move their fretting hand.
            urgency = max(0, 1 - (time - path.time) / 0.8)
            cost += urgency * 0.65 * max(0, abs(center - position) - 2)
        position = center

    occupied = {p.string for p in shape}
    attacks = {p.pitch for p in shape}
    ringing = list(shape)
    for p in path.ringing:
        # Re-picking a pitch naturally ends its earlier sustain.
        if p.end <= time or p.pitch in attacks:
            continue
        too_far = low and p.fret and (p.fret < high - MAX_SPAN or p.fret > low + MAX_SPAN)
        if p.string in occupied or too_far:
            # Permit early damping if necessary. Tiny overlaps are often detector noise.
            cost += min(8, 40 * (p.end - time))
        else:
            ringing.append(p)
    return _Path(path.cost + cost, position, tuple(sorted(ringing)), time, shape, path)


def assign(notes, tuning, capo=0, *, timed=False):
    """Return timed tab groups and the number of unmatched input notes.

    Each note has start/end in seconds, an integer MIDI pitch, and confidence
    from 0 to 1. Tuning is six open MIDI pitches from string 6 to string 1.
    Fret numbers are relative to the capo. Pitches never change octave.
    """
    if len(tuning) != 6 or any(not isinstance(p, Integral) or not 0 <= p <= 127 for p in tuning):
        raise ValueError("Tuning must contain six MIDI pitches from string 6 to string 1.")
    if not isinstance(capo, Integral) or not 0 <= capo <= FRETS:
        raise ValueError(f"Capo must be an integer from 0 to {FRETS}.")

    paths = [_Path(0, None, (), 0, (), None)]
    dropped = 0
    for chord in _chords(notes):
        dropped += len(chord)
        time = chord[0]["start"]
        best = {}
        for shape in _shapes(chord, tuning, capo):
            for path in paths:
                candidate = _extend(path, time, *shape)
                # Only the hand position and ringing strings affect future choices.
                key = (candidate.position, candidate.ringing)
                if key not in best or candidate.cost < best[key].cost:
                    best[key] = candidate
        if best:
            paths = nsmallest(12, best.values(), key=lambda p: p.cost)

    groups = []
    path = paths[0]
    while path.previous is not None:
        placements = [
            {"string": p.string, "fret": p.fret, "pitch": p.pitch}
            for p in sorted(path.chord)
        ]
        if timed:
            # Group nearby attacks for fingering only. Preserve strum timing for playback.
            for note, placement in zip(placements, sorted(path.chord)):
                note.update(start=placement.start, end=placement.end)
        groups.append({"time": path.time, "notes": placements})
        dropped -= len(placements)
        path = path.previous
    return {"groups": groups[::-1], "dropped": dropped}
