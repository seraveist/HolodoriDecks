"""Synthetic SUS contracts; no game chart is approved by these fixtures.

The sync job installs the pinned parser/converter before running this module.
Core-only installations can still run the independent validator tests below.
"""
import copy
import hashlib
import importlib.util
from io import StringIO
from pathlib import Path

import pytest

from holodori_decksim.chart_assets import COUNTS, headers, validate_timeline


def sus_fixture(*, direction=None, critical=False, damage=0, ghost=0):
    counts = dict.fromkeys(COUNTS.values(), 0)
    counts.update(LONG_START=1, LONG_CONTINUE=7)
    counts["LONG_FLICK_END" if direction else "LONG_END"] = 1
    values = {"MUSIC_ID": "m9999", "FULL_COMBO_NOTE_COUNT": "9",
              "DAMAGE_NOTE_COUNT": str(damage), "GHOST_NOTE_COUNT": str(ghost)}
    values.update({f"{name}_NOTE_COUNT": str(value) for name, value in counts.items()})
    lines = [f"#{name} {value}" for name, value in values.items()]
    lines += ["#BPM01:120", "#00008:01", "#000320:11", "#001320:21"]
    lines += [f"#SP_SKILL 000 {slot - 1}/4 {slot}" for slot in range(1, 5)]
    lines += ["#SP_SKILL 001 0/1 5", "#0000C:0102", "#0010D:0102"]
    if direction:
        lines += [f"#00152:{direction}1"]
    if critical:
        lines += ["#00112:21"]
    if damage:
        lines += ["#00016:41"]
    if ghost:
        lines += ["#COLOR0001:ffffff80", "#0009200001:11", "#0019200001:21"]
    return ("\n".join(lines) + "\n").encode()


def parse(raw):
    parser = pytest.importorskip("holodori.scores")
    return parser.chart_metadata(*parser.load_sus(StringIO(raw.decode())))


CHART = {"musicId": "m9999", "fullComboNoteCount": 9}


@pytest.mark.parametrize("direction", [None, "1", "3", "4"])
@pytest.mark.parametrize("critical", [False, True])
def test_pinned_parser_end_categories_times_and_sp(direction, critical):
    raw = sus_fixture(direction=direction, critical=critical)
    meta = parse(raw)
    result = validate_timeline(meta, CHART, headers(raw, "m9999", 9))
    kind = ("critical_" if critical else "") + ("long_flick_end" if direction else "long_end")
    assert result["notes"][-1] == [kind, 2.0]
    assert [time for _, time in result["notes"]] == [index / 4 for index in range(9)]
    assert [skill["combo"] for skill in result["skills"]] == [0, 2, 4, 6, 8]
    assert [skill["time"] for skill in result["skills"]] == [0, 0.5, 1, 1.5, 2]
    assert result["fever"] == {"start": 2.0, "end": 3.0}


def test_equal_total_and_timestamps_do_not_allow_end_reclassification():
    raw = sus_fixture()
    ordinary = parse(raw)
    flick = parse(sus_fixture(direction="1"))
    assert len(ordinary["notes"]) == len(flick["notes"]) == 9
    assert [time for _, time in ordinary["notes"]] == [time for _, time in flick["notes"]]
    # Deliberately pair the wrong classification with the ordinary SUS counts.
    # This recreates the rejection mechanism, not any of the six real charts.
    with pytest.raises(ValueError, match="parser long_end count differs") as error:
        validate_timeline(flick, CHART, headers(raw, "m9999", 9))
    assert "long_end=parsed:0/sus:1" in str(error.value)
    assert "long_flick_end=parsed:1/sus:0" in str(error.value)


@pytest.mark.parametrize("damage,ghost", [(1, 0), (0, 2), (1, 2)])
def test_pinned_parser_special_notes_still_fail_closed(damage, ghost):
    raw = sus_fixture(damage=damage, ghost=ghost)
    meta = parse(raw)
    assert len(meta["notes"]) == 9
    with pytest.raises(ValueError, match="unsupported damage/ghost notes") as error:
        validate_timeline(meta, CHART, headers(raw, "m9999", 9))
    assert f"damage={damage}, ghost={ghost}" in str(error.value)


def test_visual_ghost_exception_is_bound_to_the_verified_asset():
    verified = {
        **CHART, "musicId": "m0408", "difficulty": "EXPERT",
        "susSha256": "c4afaf6768789cc93e81c16eead790c5ee19d9b2ac917e3b6b4770fa6749c4a7",
    }
    raw = sus_fixture(ghost=48)
    values = headers(raw, "m9999", 9)
    meta = valid_metadata()
    assert len(validate_timeline(meta, verified, values)["notes"]) == 9
    with pytest.raises(ValueError, match="unsupported damage/ghost notes"):
        validate_timeline(meta, {**verified, "susSha256": "0" * 64}, values)
    with pytest.raises(ValueError, match="unsupported damage/ghost notes"):
        validate_timeline(meta, verified, {**values, "GHOST_NOTE_COUNT": "49"})
    with pytest.raises(ValueError, match="unsupported damage/ghost notes"):
        validate_timeline(meta, verified, {**values, "DAMAGE_NOTE_COUNT": "1"})


def valid_metadata():
    return {"notes": [["long_start", 0.0]] + [
        ["long_continuation", index / 4] for index in range(1, 8)
    ] + [["long_end", 2.0]], "skills": [
        {"skill_slot_no": slot, "time": (slot - 1) / 2, "skill_starts_at_combo": (slot - 1) * 2}
        for slot in range(1, 6)], "fever": {"start": 2.0, "end": 3.0}}


@pytest.mark.parametrize("failure", ["missing", "slot_order", "same_time", "decreasing_combo", "combo_range", "nan"])
def test_sp_guards_remain_required(failure):
    meta = valid_metadata()
    if failure == "missing":
        meta["skills"].pop()
    elif failure == "slot_order":
        meta["skills"][0]["skill_slot_no"] = 2
    elif failure == "same_time":
        meta["skills"][1]["time"] = 0
    elif failure == "decreasing_combo":
        meta["skills"][2]["skill_starts_at_combo"] = 1
    elif failure == "combo_range":
        meta["skills"][4]["skill_starts_at_combo"] = 10
    else:
        meta["skills"][0]["time"] = float("nan")
    with pytest.raises(ValueError, match="SP"):
        validate_timeline(meta, CHART, headers(sus_fixture(), "m9999", 9))


@pytest.mark.parametrize("failure", ["lost_note", "unknown_kind", "nan_time", "negative_time", "out_of_order", "bad_fever"])
def test_note_and_fever_guards_remain_required(failure):
    meta = valid_metadata()
    if failure == "lost_note":
        meta["notes"].pop()
    elif failure == "unknown_kind":
        meta["notes"][0][0] = "damage"
    elif failure == "nan_time":
        meta["notes"][0][1] = float("nan")
    elif failure == "negative_time":
        meta["notes"][0][1] = -1
    elif failure == "out_of_order":
        meta["notes"].reverse()
    else:
        meta["fever"]["end"] = meta["fever"]["start"]
    with pytest.raises(ValueError):
        validate_timeline(meta, CHART, headers(sus_fixture(), "m9999", 9))


def test_validation_does_not_repair_or_mutate_parser_output():
    meta = valid_metadata()
    meta["notes"][-1][0] = "long_flick_end"
    before = copy.deepcopy(meta)
    with pytest.raises(ValueError, match="long_end"):
        validate_timeline(meta, CHART, headers(sus_fixture(), "m9999", 9))
    assert meta == before


def audit_module():
    path = Path(__file__).resolve().parents[1] / "scripts/audit-chart-timelines.py"
    spec = importlib.util.spec_from_file_location("chart_timeline_audit", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("source_hash", [None, "0" * 64])
def test_offline_audit_refuses_unverified_bytes_before_parsing(source_hash):
    raw = sus_fixture()
    calls = []
    chart = {**CHART, "susSha256": source_hash}
    with pytest.raises(ValueError, match="SUS SHA-256"):
        audit_module().audit_raw(raw, chart, parser=lambda data: calls.append(data))
    assert calls == []


def test_offline_audit_reports_special_rejection_without_publishing():
    raw = sus_fixture(ghost=2)
    chart = {**CHART, "susSha256": hashlib.sha256(raw).hexdigest()}
    result = audit_module().audit_raw(raw, chart, parser=lambda data: valid_metadata())
    assert result["status"] == "rejected"
    assert result["sourceVerifiedAgainstCommittedSusSha256"] is True
    assert result["specialNoteCounts"] == {"damage": 0, "ghost": 2}
    assert "notes" not in result


def test_offline_audit_requires_the_pinned_installed_tool_revisions(monkeypatch):
    module = audit_module()
    class WrongDistribution:
        def read_text(self, name):
            return '{"vcs_info":{"commit_id":"wrong"}}'
    monkeypatch.setattr(module, "distribution", lambda name: WrongDistribution())
    with pytest.raises(ValueError, match="tool revision"):
        module.require_pinned_toolchain()

@pytest.mark.parametrize("encoded", [False, True])
def test_visual_guides_need_independent_stream_equivalence(encoded):
    parser = pytest.importorskip("holodori.scores")
    from holodori_decksim.chart_assets import verified_source_timeline
    raw = sus_fixture(ghost=2)
    if encoded:
        raw = raw.replace(b"0009200001:11", b"0009200001:0x0A1105").replace(b"0019200001:21", b"0019200001:210x0b")
    values = headers(raw, "m9999", 9)
    score, lengths = parser.load_sus(StringIO(raw.decode()))
    result, _ = verified_source_timeline(raw, score, lengths, {**CHART, "difficulty": "EXPERT"}, values, parser.load_sus, parser.chart_metadata)
    assert len(result["skills"]) == 5 and len(result["notes"]) == 9
    with pytest.raises(ValueError, match="unsupported damage/ghost"):
        verified_source_timeline(raw, score, lengths, {**CHART, "difficulty": "EXPERT"}, {**values, "GHOST_NOTE_COUNT": "3"},
                                 parser.load_sus, parser.chart_metadata)


@pytest.mark.parametrize("grid", [False, True])
def test_short_chart_sp_markers_match_both_independent_encodings(grid):
    from holodori_decksim.chart_assets import short_chart_sp_slots
    text = "#0000B:010xA002" if grid else "#SP_SKILL 000 0/4 1\n#SP_SKILL 000 1/4 2"
    slots = short_chart_sp_slots(text, "m9999")
    assert slots == [1, 2]
    meta = valid_metadata()
    meta["skills"] = meta["skills"][:2]
    values = headers(sus_fixture(), "m9999", 9)
    assert validate_timeline(meta, CHART, values, source_slots=slots)["sourceSpSlots"] == [1, 2]
    with pytest.raises(ValueError, match="SP"):
        validate_timeline(meta, CHART, values, source_slots=[1])
    assert short_chart_sp_slots("", "m9999") == []
    assert short_chart_sp_slots(text, "m0001") is None


def test_guide_controls_are_preserved_but_do_not_count_as_ghost_notes():
    parser = pytest.importorskip("holodori.scores")
    from holodori_decksim.chart_assets import verified_source_timeline
    raw = sus_fixture(ghost=3).replace(b"#0009200001:11", b"#0009200001:11413171")
    def evaluate(source):
        score, lengths = parser.load_sus(StringIO(source.decode()))
        return verified_source_timeline(source, score, lengths, {**CHART, "difficulty": "EXPERT"}, headers(source, "m9999", 9),
                                        parser.load_sus, parser.chart_metadata)[0]
    assert len(evaluate(raw)["notes"]) == 9
    for invalid in (raw.replace(b"GHOST_NOTE_COUNT 3", b"GHOST_NOTE_COUNT 5"),
                    raw.replace(b"11413171", b"11613171")):
        with pytest.raises(ValueError, match="unsupported damage/ghost"):
            evaluate(invalid)


def double_fixture():
    # Synthetic right-side critical tap in a 24-lane grid. Keep a left hold
    # and a compressed rest so a projection cannot change event timing.
    text = sus_fixture().decode().replace("#000320:11", "#000320:12").replace("#001320:21", "#001320:22")
    text = text.replace("FULL_COMBO_NOTE_COUNT 9", "FULL_COMBO_NOTE_COUNT 10")
    text = text.replace("NORMAL_NOTE_COUNT 0", "NORMAL_NOTE_COUNT 1")
    return (text + "#0001o:0x0122\n").encode()


def project_fixture(raw, **overrides):
    parser = pytest.importorskip("holodori.scores")
    from holodori_decksim.chart_assets import verified_source_timeline
    chart = dict(musicId="m9999", difficulty="EXPERT", susSha256=hashlib.sha256(raw).hexdigest(),
                 fullComboNoteCount=10)
    chart.update(overrides)
    score, lengths = parser.load_sus(StringIO(raw.decode()))
    return verified_source_timeline(raw, score, lengths, chart, headers(raw, "m9999", chart["fullComboNoteCount"]),
                                    parser.load_sus, parser.chart_metadata)[0]


def test_right_half_single_requires_a_reversible_grid_and_independent_timing_check():
    raw = double_fixture()
    assert len(parse(raw)["notes"]) == 9
    checked = project_fixture(raw)
    assert len(checked["notes"]) == 10
    assert ["critical_tap", 1.0] in checked["notes"]
    assert checked["parserAdapter"]["recoveredSingles"] == 1
    assert checked["parserAdapter"]["sourceSusSha256"] == hashlib.sha256(raw).hexdigest()
    assert [m["combo"] for m in checked["skills"]] == [0, 2, 4, 7, 9]
    with pytest.raises(ValueError, match="digest mismatch"):
        project_fixture(raw, susSha256="a" * 64)


@pytest.mark.parametrize("replacement", [b"1n:0x0122", b"1o:0x0121", b"1o:0x0124",
                                           b"1o:0x0", b"1i:0x0122", b"1o:0x0120", b"7o:0x0122"])
def test_unsupported_lanes_bounds_and_truncated_cells_are_rejected(replacement):
    from holodori_decksim.chart_parser import double_grid_views
    assert double_grid_views(double_fixture().replace(b"1o:0x0122", replacement).decode()) is None


@pytest.mark.parametrize("change", ["kind", "time", "critical", "hold", "slot", "fever", "duplicate"])
def test_grid_projection_cannot_change_an_event_or_marker(change):
    from holodori_decksim.chart_assets import _check_grid_projection
    left = {"notes": [["long_start", 1]], "skills": [{"skill_slot_no": 1, "time": 2}], "fever": None}
    right = {**left, "notes": [["long_start", 1], ["critical_flick", 1.5]]}
    projected = copy.deepcopy(right)
    if change == "kind": projected["notes"][1][0] = "critical_tap"
    if change == "time": projected["notes"][1][1] = 1.6
    if change == "critical": projected["notes"][1][0] = "flick"
    if change == "hold": projected["notes"][0][1] = 1.1
    if change == "slot": projected["skills"][0]["time"] = 1
    if change == "fever": projected["fever"] = {"start": 1, "end": 2}
    if change == "duplicate": projected["notes"].append(["critical_flick", 1.5])
    with pytest.raises(ValueError, match="Double grid changed"):
        _check_grid_projection(left, right, projected)


def test_projected_chart_still_needs_exact_sus_categories():
    raw = double_fixture().replace(b"NORMAL_NOTE_COUNT 1", b"NORMAL_NOTE_COUNT 0")
    raw = raw.replace(b"FLICK_NOTE_COUNT 0", b"FLICK_NOTE_COUNT 1")
    with pytest.raises(ValueError, match="parser tap count differs"):
        project_fixture(raw)


def mixed_grid(marker="17"):
    # Two slides share an end lane and beat. Only the wider end has a flick.
    raw = double_fixture().decode()
    for name, old, new in (("FULL_COMBO", 10, 19), ("LONG_START", 1, 2),
                           ("LONG_CONTINUE", 7, 14), ("LONG_FLICK_END", 0, 1)):
        raw = raw.replace(f"{name}_NOTE_COUNT {old}", f"{name}_NOTE_COUNT {new}")
    return (raw + f"#000341:17\n#001321:27\n#00152:{marker}\n").encode()


def test_projected_grid_keeps_odd_width_for_the_unique_shared_flick():
    raw = mixed_grid()
    assert len(parse(raw)["notes"]) == 18
    result = project_fixture(raw, fullComboNoteCount=19)
    assert len(result["notes"]) == 19
    assert result["notes"][-2:] == [["long_end", 2.0], ["long_flick_end", 2.0]]
    assert result["parserAdapter"]["recoveredSingles"] == 1
    assert [m["combo"] for m in result["skills"]] == [0, 4, 8, 13, 17]
    assert result["fever"] == {"start": 2.0, "end": 3.0}


@pytest.mark.parametrize("marker", ["15", "17\n#00152:17"])
def test_projection_cannot_invent_or_choose_between_flick_markers(marker):
    with pytest.raises(ValueError, match="parser long_end count differs"):
        project_fixture(mixed_grid(marker), fullComboNoteCount=19)
