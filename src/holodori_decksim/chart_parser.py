"""Checked input adapters for overlapping flick ends and double-width grids."""
import hashlib
import re
from collections import defaultdict
from copy import deepcopy

ADAPTER_VERSION = "pr93-single-flick-end-v1"
VERIFIED_SOURCES = {
    "m0405:EXPERT": "33e0de7f1ada49f7fc53a5648fe1659f55c154a1423ca10c85ff7c198b305f6a",
    "m0407:EXPERT": "b2993c6e188fb90040e084caf8fac3493490d7dd924eef4abf9b7daff0accc0e",
    "m0462:EXPERT": "77802e354f4f4e2fce96fdd20158af72a4a49ad48d607caa7812195716bb2dd1",
    "m0388:HARD": "5b164dd572cf42d72a0281d3894cbee42bfc632df24339ee704b963021665a99",
    "m0388:EXPERT": "ed8bcdb1a26186b3d5cc54a8d09481b35139192ccc7fd09b5e14d597c19687f9",
    "m0549:HARD": "72ae9a37765f72709ffe4b3cae202c410748b637c4ee3d608f2b4d9288c9789c",
    "m0549:EXPERT": "9816bc7cbe4fa7646f1e8fd595bdf314389b82a0aef613996102ec963cd16557",
    "m0551:EXPERT": "f40637f62fe12bc91f3d30a357547a37c7d5b4db1849d700974f4eec461ee317",
}


def repair_verified_chart(score, raw, bar_lengths, chart):
    key = f"{chart['musicId']}:{chart['difficulty']}"
    if VERIFIED_SOURCES.get(key) != hashlib.sha256(raw).hexdigest():
        return score, []
    return repair_overlapping_flick_ends(score, raw.decode("utf-8-sig"), bar_lengths)


def repair_overlapping_flick_ends(score, text, bar_lengths, *, strict=False):
    from sonolus_converters.holodori_sus.loader import _holodori_notes
    from sonolus_converters.sus.loader import _get_bars, TICKS_PER_BEAT
    from sonolus_converters.notes.slide import Slide, SlideEndPoint

    bars = _get_bars(bar_lengths or [(0, 4.0)], TICKS_PER_BEAT)
    markers = defaultdict(list)
    for raw in text.splitlines():
        line = raw.strip()
        colon = line.find(":", 1)
        if not line.startswith("#") or colon < 0:
            continue
        header = line[1:colon].strip()
        if len(header) != 5 or not header[:3].isdigit() or header[3] != "5":
            continue
        for note in _holodori_notes(header, header[4], line[colon + 1:].strip(), bars, int(header[:3]), 0):
            if note.type in (1, 3, 4):
                markers[(note.tick, note.lane)].append(note)

    result = deepcopy(score)
    ends = defaultdict(list)
    for note in result.notes:
        if isinstance(note, Slide):
            for conn in note.connections:
                if isinstance(conn, SlideEndPoint):
                    key = (round(conn.beat * TICKS_PER_BEAT), round(conn.lane - conn.size + 8))
                    ends[key].append(conn)
    changes = []
    for key, group in ends.items():
        if len(group) < 2 or not markers[key]:
            continue
        if len(markers[key]) != 1:
            continue  # no candidate repair without an unambiguous single marker
        marker = markers[key][0]
        matching = [end for end in group if round(end.size * 2) == marker.width]
        if not matching:
            continue  # no candidate repair without a width-matched endpoint
        if strict and (len({getattr(end, "critical", None) for end in matching}) != 1
                       or any(getattr(end, "direction", None) is None for end in group)):
            continue
        selected = matching[0]  # stable original parser order for identical ends
        for end in group:
            end.direction = {1: "up", 3: "left", 4: "right"}[marker.type] if end is selected else None
        changes.append({"tick": key[0], "lane": key[1], "markerWidth": marker.width,
                        "overlappingEnds": len(group), "reclassifiedEnds": len(group) - 1})
    return result, changes


def double_grid_views(text):
    """Project a losslessly divisible 24-lane grid and produce a right-half control.

    The converter accepts singles only at lanes 2..13. Swapping the halves
    makes it emit the other singles without changing any width or time cell.
    Leave BPM, bar lengths, SP, Fever, hold slots and guide colors untouched.
    """
    alphabet = "0123456789abcdefghijklmnopqrstuvwxyz"
    scaled, swapped = [], []
    right_edge = 0
    for line in text.splitlines():
        stripped = line.strip()
        if not re.match(r"^#\d{3}", stripped) or re.match(r"^#\d{3}0[28ABCD]:", stripped):
            scaled.append(line)
            swapped.append(line)
            continue
        match = re.fullmatch(r"(#\d{3})([1356])([0-9a-z])([a-zA-Z0-9]*):\s*([a-zA-Z0-9]+)", stripped)
        if not match:
            return None
        measure, kind, lane_char, suffix, grid = match.groups()
        if (len(suffix) != {"1": 0, "3": 1, "5": 0, "6": 5}[kind]
                or (kind == "6" and not re.fullmatch("[a-zA-Z0-9][a-fA-F0-9]{4}", suffix))):
            return None
        lane = alphabet.index(lane_char)
        if lane % 2 or not 2 <= lane <= 24:
            return None
        cells = []
        i = 0
        while i < len(grid):
            size = 4 if grid.startswith("0x", i) else 2
            cell = grid[i:i + size]
            if len(cell) != size:
                return None
            i += size
            if cell.startswith("0"):
                cells.append(cell)
                continue
            width = alphabet.find(cell[1])
            if width <= 0 or width % 2 or lane + width > 26:
                return None
            right_edge = max(right_edge, lane + width)
            cells.append(cell[0] + alphabet[width // 2])
        scaled.append(measure + kind + alphabet[2 + (lane - 2) // 2] + suffix + ":" + "".join(cells))
        opposite = lane + 12 if lane < 14 else lane - 12
        swapped.append(measure + kind + alphabet[opposite] + suffix + ":" + grid)
    if right_edge != 26:
        return None
    return "\n".join(scaled) + "\n", "\n".join(swapped) + "\n"
