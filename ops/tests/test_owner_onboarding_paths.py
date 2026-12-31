"""Every path a command of the onboarding of a seat with an offline owner changes
or locks before it moves value, taken from a run of the command itself, is
validated by the answer others read about that command, through the helper its
own writer calls; and for each such path and each kind of entry its writer
refuses, the answer is "not now" where the command refuses."""

import path_trace
import pytest
import test_owner_onboarding_standing as st
import testnet_lib as lib
from offline_owner import seat  # noqa: F401 (a fixture)
from test_owner_onboarding_standing import (  # noqa: F401 (the fixtures)
    an_earlier_epoch,
    boarding,
    elector_idle,
    pinned_tos,
)


def turn(name):
    def reach(s):
        case = (st.CASES | st.FUNDINGS)[name]
        (st.its_turn if name in st.CASES else st.funding_turn)(s, case)
        return case

    return reach


def first_run(s):
    """Nothing of the seat's onboarding has run: the run that funds the operator
    also records the earlier epochs it is told."""
    case = st.FUNDINGS["fund-op"]
    case.before(s)
    return case


def told_another_epoch(s):
    """The principal is next, and this run is told one more earlier epoch, which
    it adds to the ceremony's record."""
    case = turn("principal")(s)
    more = st.earlier_ceremony(s, "one-more", {"op-older": "-1:" + "0d" * 32})
    s.args.previous_ceremony = [*s.args.previous_ceremony, more]
    return case


def wallet_record_lost(s):
    """The principal is next and the ceremony's record of wallets is gone: the
    run writes it again."""
    case = turn("principal")(s)
    (s.ceremony / lib.WALLETS_FILE).unlink()
    return case


def tool_replaced(s):
    """The principal is next and the owner's tool is another build than the one
    that derived the owner's address: the run asks it again and records its
    answer."""
    case = turn("principal")(s)
    s.executable.write_text(s.executable.read_text() + "# another build\n")
    return case


# scenario -> how its state is reached; it gives the step that is next there
SCENARIOS = {
    **{name: turn(name) for name in sorted(st.CASES | st.FUNDINGS)},
    "fund-op, the first run": first_run,
    "principal, told another epoch": told_another_epoch,
    "principal, the wallet record lost": wallet_record_lost,
    "principal, the owner's tool replaced": tool_replaced,
}
# What the command writes in each scenario beyond the journal and its lock: a
# scenario that stops writing one of these no longer holds its paths against
# the answer.
MUST_WRITE = {
    "fund-op, the first run": {"previous-epochs.json", ".previous-epochs.json.tmp"},
    "principal, told another epoch": {"previous-epochs.json", ".previous-epochs.json.tmp"},
    "principal, the wallet record lost": {"wallets.json", ".wallets.json.tmp"},
    "principal, the owner's tool replaced": {"owner-identity-checks.jsonl"},
    "principal": {"owner-requests/principal-node-1/g1"},
}


@pytest.mark.parametrize("scenario", sorted(SCENARIOS))
def test_the_answer_validates_every_path_its_command_writes(seat, scenario, tmp_path):  # noqa: F811
    s = seat
    case = SCENARIOS[scenario](s)
    asked, ran = path_trace.traces(s, lambda: st.standing(s, case), lambda: st.run(s, case))
    written = ran.under(s.ceremony)
    assert MUST_WRITE.get(scenario, set()) <= set(written)
    assert path_trace.unvalidated(s.ceremony, asked, ran) == []
    # The answer itself changes nothing but the journal's own lock.
    assert set(asked.under(s.ceremony)) <= {"operations", "operations/.lock"}
    print(
        f"\ntrace {scenario}: command {len(ran.accesses)} accesses, "
        f"{len(written)} paths changed or locked, "
        f"{len(ran.under(s.ceremony, kinds=(path_trace.READ, path_trace.LIST)))} read; "
        f"answer {len(asked.accesses)} accesses, {len(asked.validated_under(s.ceremony))} "
        f"paths validated, "
        f"{len(asked.under(s.ceremony, kinds=(path_trace.READ, path_trace.LIST)))} read"
    )


def test_a_writer_that_skips_the_validation_is_found(seat, monkeypatch):  # noqa: F811
    """The comparison is not satisfied by silence: a path the command writes and
    that nobody validated is named."""
    s = seat
    case = turn("principal")(s)
    real = st.elections.offline_owner_look

    def look_and_write(args, *rest, **more):
        (s.ceremony / "a-new-file").write_text("")
        return real(args, *rest, **more)

    monkeypatch.setattr(st.elections, "offline_owner_look", look_and_write)
    asked, ran = path_trace.traces(s, lambda: st.standing(s, case), lambda: st.run(s, case))
    assert path_trace.unvalidated(s.ceremony, asked, ran) == [
        "a-new-file (write): its writer does not call lib.check_entry"
    ]


def test_a_path_only_its_writer_validates_is_found(seat, monkeypatch):  # noqa: F811
    s = seat
    case = turn("principal")(s)
    real = st.elections.offline_owner_look

    def look_and_write(args, *rest, **more):
        path = s.ceremony / "a-new-file"
        lib.check_entry(path, lib.RECORD_FILE)
        path.write_text("")
        return real(args, *rest, **more)

    monkeypatch.setattr(st.elections, "offline_owner_look", look_and_write)
    asked, ran = path_trace.traces(s, lambda: st.standing(s, case), lambda: st.run(s, case))
    assert path_trace.unvalidated(s.ceremony, asked, ran) == [
        "a-new-file (write): the answer does not validate it as its writer does"
    ]


@pytest.mark.parametrize("scenario", sorted(SCENARIOS))
def test_a_wrong_entry_at_any_path_the_command_writes_is_not_now(seat, scenario, tmp_path):  # noqa: F811
    """Generated from the command's own trace: at each path it changes or locks,
    each entry its writer does not accept. The answer is "not now", the command
    refuses, and neither the owner's tool nor the chain is given anything."""
    s = seat
    case = SCENARIOS[scenario](s)
    work = tmp_path / "rows"
    work.mkdir()
    # Asked once before: the question leaves the journal's empty lock behind.
    assert st.standing(s, case).refusal is None
    kept = path_trace.keep(s.ceremony, work)
    _, ran = path_trace.traces(s, lambda: st.standing(s, case), lambda: st.run(s, case))
    rows = 0
    for path, wrong in path_trace.each_wrong_entry(s.ceremony, kept, ran, work):
        row = f"{scenario}: {wrong} at {path}"
        rows += 1
        assert not st.answer(s, case), row
        calls, sent = s.calls(), list(s.chain.sent)
        with pytest.raises(lib.TestnetError):
            st.run(s, case)
        assert not any(path_trace.moves_value(argv) for argv in s.calls()[len(calls) :]), row
        assert s.chain.sent == sent, row
    assert rows >= 3 * len(ran.under(s.ceremony))
    print(f"\nrows {scenario}: {rows}")


def test_the_record_of_earlier_epochs_is_validated_by_a_run_that_adds_nothing(seat):  # noqa: F811
    """What the answer refuses of the record's two names, the command refuses on
    every run, also one that is told no new epoch and would not write it."""
    s = seat
    case = turn("principal")(s)
    assert st.answer(s, case)
    (s.ceremony / f".{st.elections.HISTORY_FILE}.tmp").mkdir()
    now = st.standing(s, case)
    assert "is not a regular file" in str(now.refusal)
    with pytest.raises(lib.TestnetError) as refused:
        st.run(s, case)
    assert str(refused.value) == str(now.refusal)
    assert not st.goes_on(s, case)
