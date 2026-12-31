"""seat-selection.py: the December 5 seat rule on a synthetic applicant list (no real applicants)."""

import csv
import importlib.util
import io
import json

import pytest
from testnet_support import DATA, SCRIPTS

spec = importlib.util.spec_from_file_location("seat_selection", SCRIPTS / "seat-selection.py")
seat = importlib.util.module_from_spec(spec)
spec.loader.exec_module(seat)

APPLICANTS = DATA / "seat-selection" / "applicants.csv"
# The synthetic applications below are from the November registration, judged at
# its deadline (2026-11-30 23:59 JST). The script's default is now owner decision
# 70's package deadline (test_the_default_deadline_is_decision_70s).
REGISTRATION_DEADLINE = "2026-11-30T15:00:00Z"


@pytest.fixture(autouse=True)
def registration_deadline(monkeypatch):
    monkeypatch.setattr(seat, "DEFAULT_DEADLINE", REGISTRATION_DEADLINE)


def test_the_default_deadline_is_decision_70s(tmp_path, monkeypatch):
    monkeypatch.undo()
    assert seat.DEFAULT_DEADLINE == "2026-12-02T00:00:00Z"
    table = [good("noon", "2026-12-01T12:00:00Z"), good("late", "2026-12-02T00:00:00Z")]
    out = tmp_path / "result.json"
    # The manual fallback exactly as the packet runs it, without --deadline.
    seat.main([str(write(tmp_path, table)), "--out", str(out)])
    result = json.loads(out.read_text())
    assert [a["name"] for a in result["seats"]] == ["noon"]
    assert result["ineligible"][0]["failed"] == [
        "registered at 2026-12-02T00:00:00Z, after the deadline"
    ]


def rows():
    return seat.read_applicants(APPLICANTS)


def write(tmp_path, table):
    path = tmp_path / "applicants.csv"
    with path.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=seat.COLUMNS)
        writer.writeheader()
        writer.writerows(table)
    return path


def good(name, registered_at="2026-11-24T00:00:00Z", **changes):
    row = {
        "name": name,
        "registered_at": registered_at,
        "os": "Ubuntu 24.04",
        "arch": "x86_64",
        "vcpu": "8",
        "ram_gb": "16",
        "ram_visible_gib": "15.6",
        "disk_type": "nvme",
        "disk_free_gib": "230",
        "public_ipv4": "yes",
        "sha256_accel": "yes",
        "independent": "yes",
        "duplicate_of": "",
    }
    row.update(changes)
    return row


def test_synthetic_list_seats_waiting_list_and_reasons():
    result = seat.select(rows())
    seated = [a["name"] for a in result["seats"]]
    # Registration order, not CSV order: op-07 registered after op-12.
    assert seated[:6] == ["op-01", "op-02", "op-03", "op-04", "op-05", "op-06"]
    assert seated[6:12] == ["op-08", "op-09", "op-10", "op-11", "op-12", "op-07"]
    assert len(seated) == 20 and seated[-1] == "op-20"
    assert [a["name"] for a in result["waiting_list"]] == ["op-21", "just-in-time"]
    assert [a["position"] for a in result["waiting_list"]] == [1, 2]
    reasons = {a["name"]: a["failed"] for a in result["ineligible"]}
    assert set(reasons) == {
        "low-cpu",
        "low-ram",
        "low-visible",
        "spinning",
        "small-disk",
        "nat-only",
        "no-sha",
        "windows",
        "riscv",
        "late",
        "team-member",
        "second-account",
        "not-stated",
    }
    assert reasons["low-cpu"] == ["4 vCPUs, need 6"]
    assert reasons["low-ram"] == ["8 GB RAM, need 12", "7.7 GiB OS-visible memory, need 11"]
    assert reasons["small-disk"] == ["150 GiB free disk, need 160"]
    # second-account applied earlier than op-05, the same operator's later application.
    assert reasons["second-account"] == [
        "same operator as op-05, whose latest complete application before the deadline is "
        "judged: one seat per operator"
    ]
    assert reasons["not-stated"] == ["vCPU count not stated", "free disk not stated"]
    assert result["external_validators"] == 20
    assert result["recruitment_gate"]["passes"] is True
    # N = 1 + 20: the team's one validator and 20 external ones.
    assert result["disk_floor"]["validators"] == 21
    assert result["disk_floor"]["floor_gib"] == 160


def test_jst_offset_and_deadline_boundary():
    result = seat.select(rows())
    first = result["seats"][0]
    assert first["name"] == "op-01" and first["registered_at"] == "2026-11-23T00:30:00Z"
    # 23:59:59 JST is in time; 15:00:00 UTC (00:00 JST on December 1) is late.
    assert result["waiting_list"][-1]["registered_at"] == "2026-11-30T14:59:59Z"
    assert any(a["name"] == "late" for a in result["ineligible"])


def test_unknown_items_stay_eligible_but_are_listed_to_confirm():
    op03 = next(a for a in seat.select(rows())["seats"] if a["name"] == "op-03")
    assert op03["failed"] == []
    assert len(op03["confirm"]) == 4
    assert any("Debian 12" in note for note in op03["notes"])


def test_boundary_values_qualify():
    op04 = next(a for a in seat.select(rows())["seats"] if a["name"] == "op-04")
    assert op04["failed"] == [] and op04["confirm"] == []


def test_six_vcpus_qualify_and_five_do_not(tmp_path):
    table = [
        good("six", "2026-11-24T00:00:00Z", vcpu="6"),
        good("five", "2026-11-24T01:00:00Z", vcpu="5"),
    ]
    result = seat.select(seat.read_applicants(write(tmp_path, table)))
    assert [a["name"] for a in result["seats"]] == ["six"]
    five = next(a for a in result["ineligible"] if a["name"] == "five")
    assert five["failed"] == ["5 vCPUs, need 6"]


def test_recruitment_gate_fails_below_five(tmp_path):
    table = [good(f"x{i}", f"2026-11-24T0{i}:00:00Z") for i in range(4)]
    table.append(good("team", independent="no"))
    table.append(good("dup", "2026-11-25T00:00:00Z", duplicate_of="x0"))
    result = seat.select(seat.read_applicants(write(tmp_path, table)))
    gate = result["recruitment_gate"]
    assert gate["qualified_independent_applicants"] == 4
    assert gate["distinct_independent_applicants"] == 4
    assert gate["passes"] is False
    assert result["external_validators"] == 4
    assert seat.main([str(tmp_path / "applicants.csv")]) == 1


def test_exactly_five_passes_and_fewer_seats_than_qualified(tmp_path):
    table = [good(f"x{i}", f"2026-11-24T0{i}:00:00Z") for i in range(5)]
    result = seat.select(seat.read_applicants(write(tmp_path, table)), seats=3)
    assert result["recruitment_gate"]["passes"] is True
    assert [a["name"] for a in result["seats"]] == ["x0", "x1", "x2"]
    assert [a["name"] for a in result["waiting_list"]] == ["x3", "x4"]


def test_tie_is_reported_and_broken_by_row_order(tmp_path):
    table = [good("b"), good("a")]
    result = seat.select(seat.read_applicants(write(tmp_path, table)))
    assert [a["name"] for a in result["seats"]] == ["b", "a"]
    assert result["registration_order_ties"] == [["b", "a"]]


@pytest.mark.parametrize(
    "table, message",
    [
        ([good("a"), good("A")], "appears twice"),
        ([good("a", registered_at="2026-11-24T00:00:00")], "no UTC offset"),
        ([good("a", registered_at="yesterday")], "not ISO 8601"),
        ([good("a", duplicate_of="ghost")], "names no applicant"),
        ([good("a", duplicate_of="a")], "the row itself"),
        (
            [
                good("a"),
                good("b", duplicate_of="a"),
                good("c", duplicate_of="b"),
            ],
            "itself a duplicate",
        ),
        ([good("a", independent="")], "independent must be yes or no"),
        ([good("a", sha256_accel="maybe")], "sha256_accel"),
        ([], "no applicants"),
    ],
)
def test_input_errors_refuse(tmp_path, table, message):
    with pytest.raises(seat.SelectionError, match=message):
        seat.select(seat.read_applicants(write(tmp_path, table)))


def judged(tmp_path, table, **kwargs):
    result = seat.select(seat.read_applicants(write(tmp_path, table)), **kwargs)
    seated = {a["name"]: a for a in result["seats"]}
    waiting = {a["name"]: a for a in result["waiting_list"]}
    ineligible = {a["name"]: a["failed"] for a in result["ineligible"]}
    return result, seated, waiting, ineligible


@pytest.mark.parametrize("anchor_on_latest", [False, True])
def test_the_latest_complete_application_is_judged_with_its_own_time(tmp_path, anchor_on_latest):
    """An operator who corrected their details: the later application counts, ranked by its time."""
    first = good("op-a-1", "2026-11-24T00:00:00Z", vcpu="4")
    latest = good("op-a-2", "2026-11-26T00:00:00Z")
    if anchor_on_latest:
        first["duplicate_of"] = "op-a-2"
    else:
        latest["duplicate_of"] = "op-a-1"
    table = [first, good("op-b", "2026-11-25T00:00:00Z"), latest]
    result, seated, _, ineligible = judged(tmp_path, table)
    assert list(seated) == ["op-b", "op-a-2"]
    assert seated["op-a-2"]["registered_at"] == "2026-11-26T00:00:00Z"
    assert seated["op-a-2"]["failed"] == []
    assert ineligible["op-a-1"][-1].startswith("same operator as op-a-2, whose latest complete")
    # One operator, two rows: the gate counts it once.
    assert result["recruitment_gate"]["distinct_independent_applicants"] == 2


def test_a_later_application_that_fails_the_hardware_is_still_the_one_judged(tmp_path):
    table = [
        good("op-a-1", "2026-11-24T00:00:00Z"),
        good("op-a-2", "2026-11-26T00:00:00Z", disk_free_gib="120", duplicate_of="op-a-1"),
    ]
    _, seated, _, ineligible = judged(tmp_path, table)
    assert seated == {}
    assert ineligible["op-a-2"] == ["120 GiB free disk, need 160"]
    assert "same operator as op-a-2" in ineligible["op-a-1"][-1]


def test_an_application_after_the_deadline_does_not_replace_one_in_time(tmp_path):
    table = [
        good("op-a-1", "2026-11-29T00:00:00Z"),
        good("op-a-2", "2026-11-30T15:00:00Z", duplicate_of="op-a-1"),
    ]
    _, seated, _, ineligible = judged(tmp_path, table)
    assert list(seated) == ["op-a-1"]
    assert seated["op-a-1"]["registered_at"] == "2026-11-29T00:00:00Z"
    assert ineligible["op-a-2"][0] == "registered at 2026-11-30T15:00:00Z, after the deadline"
    assert "same operator as op-a-1" in ineligible["op-a-2"][-1]


def test_an_operator_with_every_application_late_is_judged_on_the_latest(tmp_path):
    table = [
        good("op-a-1", "2026-11-30T16:00:00Z"),
        good("op-a-2", "2026-12-01T00:00:00Z", duplicate_of="op-a-1"),
    ]
    _, seated, _, ineligible = judged(tmp_path, table)
    assert seated == {}
    assert ineligible["op-a-2"] == ["registered at 2026-12-01T00:00:00Z, after the deadline"]
    assert "same operator as op-a-2" in ineligible["op-a-1"][-1]


def test_three_applications_by_one_operator_judge_only_the_latest_in_time(tmp_path):
    table = [
        good("op-a-1", "2026-11-24T00:00:00Z"),
        good("op-a-2", "2026-11-27T00:00:00Z", duplicate_of="op-a-1"),
        good("op-a-3", "2026-11-25T00:00:00Z", duplicate_of="op-a-1"),
    ]
    _, seated, _, ineligible = judged(tmp_path, table)
    assert list(seated) == ["op-a-2"]
    assert set(ineligible) == {"op-a-1", "op-a-3"}


def test_the_docstring_describes_free_text_applications_not_a_form():
    doc = seat.__doc__
    assert "registration form" not in doc
    assert "free text" in doc
    assert "latest complete application before --deadline is judged" in doc


def test_missing_column_refuses(tmp_path):
    path = tmp_path / "short.csv"
    path.write_text("name,registered_at\na,2026-11-24T00:00:00Z\n")
    with pytest.raises(seat.SelectionError, match="missing columns"):
        seat.read_applicants(path)


def test_seat_count_and_disk_threshold_bounds():
    with pytest.raises(seat.SelectionError, match="--seats"):
        seat.select(rows(), seats=21)
    assert len(seat.select(rows(), seats=20)["seats"]) == 20
    with pytest.raises(seat.SelectionError, match="--seats"):
        seat.select(rows(), seats=0)
    with pytest.raises(seat.SelectionError, match="below the announced"):
        seat.select(rows(), min_disk=150)


@pytest.mark.parametrize(
    "validators, floor",
    [(4, 80), (7, 100), (10, 110), (13, 130), (16, 140), (19, 160), (20, 160), (21, 160)],
)
def test_disk_floor_formula(validators, floor):
    result = seat.disk_floor_gib(validators)
    assert result["floor_gib"] == floor
    assert result["signatures_per_certificate"] == -(-2 * validators // 3)


def test_disk_floor_at_21_reproduces_the_profile_basis():
    # host_requirements: 84 + 24 + 8 + 12 = 128 GB, 137 GiB with 15 %, + 20 GiB = 157 GiB.
    result = seat.disk_floor_gib(21)
    assert result["consensus_and_states_gb_per_h"] == 2.8
    assert result["archive_gb_per_h"] == 0.45
    assert result["estimate_gb"] == pytest.approx(128.3, abs=0.05)
    assert result["need_gib"] == pytest.approx(157.4, abs=0.05)


def test_disk_floor_out_of_range():
    for n in (3, 22):
        with pytest.raises(seat.SelectionError):
            seat.disk_floor_gib(n)


def test_main_writes_a_new_json_file_only(tmp_path, capsys):
    out = tmp_path / "result.json"
    assert seat.main([str(APPLICANTS), "--out", str(out)]) == 0
    written = json.loads(out.read_text())
    assert written["external_validators"] == 20
    assert "recruitment gate: 22 qualified" in capsys.readouterr().out
    assert seat.main([str(APPLICANTS), "--out", str(out)]) == 2
    assert "File exists" in capsys.readouterr().err


def test_render_lists_every_section():
    text = seat.render(seat.select(rows()))
    for heading in (
        "SEATS (20):",
        "WAITING LIST (2):",
        "NOT ELIGIBLE (13):",
        "E = 20",
        "disk floor for N = 21: 160 GiB",
    ):
        assert heading in text
    assert io.StringIO(text).readline().startswith("35 applicants")
