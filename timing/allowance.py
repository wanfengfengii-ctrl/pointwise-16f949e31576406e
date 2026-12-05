from dataclasses import dataclass

from timing.coverage import BeatEvidence


@dataclass(frozen=True)
class AllowanceTally:
    quota: int
    beats: tuple[tuple[int, str], ...]
    through_beat: int
    charged: int
    possible_charged: int
    possible_end_beat: int | None
    proven_end_beat: int | None


def classify_beat(evidence: dict[str, BeatEvidence]):
    if any(fact.paused for fact in evidence.values()):
        return 'paused'
    if 'judge' in evidence and 'host' in evidence:
        return 'charged'
    return 'unknown'


def tally_allowance(quota, opened_at, through, known):
    beats = []
    charged = possible = 0
    earliest = proven = None
    last = opened_at
    for beat in range(opened_at + 1, through + 1):
        kind = classify_beat(known.get(beat, {}))
        beats.append((beat, kind))
        last = beat
        if kind != 'paused':
            possible += 1
            if possible == quota:
                earliest = beat
        if kind == 'charged':
            charged += 1
            if charged == quota:
                proven = beat
                break
    return AllowanceTally(quota, tuple(beats), last, charged, possible, earliest, proven)
