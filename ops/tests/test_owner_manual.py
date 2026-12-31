"""The manual of a seat with an offline owner (OWNER-WALLET.md) against the script it
describes: what it says is enabled, the commands and options it names, and the
names and messages it quotes."""

import argparse
import re
import shlex
import subprocess

import pytest
import tos_owner as towner
from ops_support import SCRIPTS
from test_elections import elections

ops = elections.ops
TESTNET = SCRIPTS.parent
MANUAL = TESTNET / "OWNER-WALLET.md"
# The options that name and steer the owner's tool on a command.
OWNER_TOOL_FLAGS = {
    "--owner-tosctl",
    "--owner-tosctl-config",
    "--valid-for",
    "--owner-new-ledger",
}


class _Parser(Exception):
    pass


@pytest.fixture(scope="module")
def commands():
    """subcommand -> the option strings its parser takes, from the script's own
    parser, which main() builds and hands to parse_args."""

    def caught(self, *args, **kwargs):
        raise _Parser(self)

    patch = pytest.MonkeyPatch()
    patch.setattr(argparse.ArgumentParser, "parse_args", caught)
    try:
        with pytest.raises(_Parser) as got:
            elections.main(["owner-idle"])
    finally:
        patch.undo()
    parser = got.value.args[0]
    assert "--profile" in parser._option_string_actions
    (sub,) = [a for a in parser._actions if isinstance(a, argparse._SubParsersAction)]
    return {
        name: {flag for action in child._actions for flag in action.option_strings}
        for name, child in sub.choices.items()
    }


def manual() -> str:
    return MANUAL.read_text()


def flat(text: str) -> str:
    return " ".join(text.split())


def code_blocks(language: str) -> list[str]:
    return re.findall(rf"^```{language}\n(.*?)^```$", manual(), flags=re.S | re.M)


def script_runs() -> list[list[str]]:
    """Every run of the script in the manual's command blocks, as its words."""
    runs = []
    for block in code_blocks("bash"):
        joined = block.replace("\\\n", " ")
        for line in joined.splitlines():
            if not line.startswith(
                ('python3 "$S" ', 'python3 "$OPS/ops/scripts/tos-elections.py" ')
            ):
                continue
            # Placeholders are in angle brackets; a shell would not take them.
            words = shlex.split(re.sub(r"<[^<>]*>", "X", line), comments=True)
            if words[1] == "$OPS/ops/scripts/tos-elections.py":
                assert words[2:4] == ["--profile", "$OPS/ops/network/profile-mainnet.json"]
                runs.append(words[4:])
            else:
                assert words[2] != "fee-wallet" and "--to-fee-wallet" not in words
                runs.append(words[2:])
    return runs


def tool_runs(text: str) -> list[list[str]]:
    """Every run of the owner's tool in the command blocks of `text`, as the words after
    `tosctl`."""
    runs = []
    for block in re.findall(r"^ *```bash\n(.*?)^ *```$", text, flags=re.S | re.M):
        for line in block.replace("\\\n", " ").splitlines():
            words = shlex.split(re.sub(r"<[^<>]*>", "X", line), comments=True)
            if words and words[0] == "tosctl":
                runs.append(words[1:])
    return runs


def section(text: str, heading: str) -> str:
    """The text under one heading, up to the next heading of the same or a higher level."""
    level = len(heading) - len(heading.lstrip("#"))
    parts = text.split(f"\n{heading}\n")
    assert len(parts) == 2, f"the manual has no section {heading!r}, or more than one"
    rest = parts[1]
    return re.split(rf"^#{{1,{level}}} ", rest, maxsplit=1, flags=re.M)[0]


def test_the_manual_says_which_operations_are_enabled_as_the_script_has_them():
    table = re.search(
        r"<!-- enabled-operations.*?-->\n(.*?)<!-- /enabled-operations -->", manual(), re.S
    )
    assert table, "the table of enabled operations lost its markers"
    rows = re.findall(r"^\| `([^`]+)` \| \d+ \| (yes|no) \|$", table.group(1), re.M)
    assert len(rows) == len(dict(rows)) >= 8
    said = {name for name, enabled in rows if enabled == "yes"}
    assert said == set(elections.OFFLINE_OWNER_OPERATIONS), (
        "OWNER-WALLET.md, 'What a seat with an offline owner can do': set the rows to "
        "what OFFLINE_OWNER_OPERATIONS holds now, and bring the section of each operation "
        "in line with its code"
    )


def test_every_command_and_option_of_an_offline_owner_is_in_the_manual(commands):
    text = manual()
    own = sorted(name for name in commands if name.startswith("owner-"))
    assert own == ["owner-abandon", "owner-close", "owner-fund", "owner-idle", "owner-seen"]
    for name in own:
        assert f"`{name}" in text, name
    # Every option the parser gives a command that exists only for such a seat, or
    # that the manual is the one description of.
    assert "fee-wallet" in commands
    for name in (*own, "fee-wallet"):
        for flag in commands[name] - {"-h", "--help"}:
            assert flag in text, (name, flag)
    for flag in ("--quantum-owner", "--owner-wallet"):
        assert flag in commands["pool"] and flag in text
    parser = argparse.ArgumentParser()
    elections.owner_tool_arguments(parser)
    tool_flags = {f for a in parser._actions for f in a.option_strings} - {"-h", "--help"}
    assert tool_flags == OWNER_TOOL_FLAGS
    for flag in tool_flags:
        assert f"`{flag}" in text, flag
    for name in ("onboard", "second-unit"):
        assert tool_flags <= commands[name]


def test_every_run_in_the_manual_is_one_the_script_takes(commands):
    runs = script_runs()
    assert len(runs) > 20
    seen = set()
    for words in runs:
        name = words[0]
        seen.add(name)
        assert name in commands, f"the manual runs {name!r}, which the script does not have"
        known = commands[name]
        for word in words[1:]:
            if word == "${C[@]}":
                assert "--confirm-rpc" in commands[name], f"{name} takes no node options"
            elif word == "${O[@]}":
                assert "--owner-tosctl" in known, f"{name} takes no option of the owner's tool"
            elif word.startswith("--"):
                flag = word.split("=", 1)[0]
                assert flag in known, f"the manual gives {name} the option {flag}"
    assert {"pool", "onboard", "second-unit", "retry", "reconcile"} <= seen
    assert {"owner-idle", "owner-seen", "owner-close", "owner-abandon"} <= seen
    assert {"withdraw", "return-principal", "change-validator"} <= seen
    assert {"owner-fund", "fee-wallet", "top-up"} <= seen


def test_the_names_the_manual_quotes_are_the_scripts():
    text = manual()
    assert elections.WAITING_EXIT == 3 and "exit status 3" in flat(text)
    for name in (
        f"{elections.OWNER_WALLETS_DIR}/<WALLET>/{elections.OWNER_IDENTITY_FILE}",
        f"{elections.OWNER_WALLETS_DIR}/<WALLET>/{elections.OWNER_CONFIG_FILE}",
        f"{towner.REQUESTS_DIR}/<operation>/g<N>/{towner.REQUEST_DIR}/",
        f"{towner.REQUESTS_DIR}/<operation>/g<N>/{towner.SIGNED_FILE}",
        f"{ops.OPERATIONS_DIR}/<operation>.jsonl",
        f"{ops.OPERATIONS_DIR}/.lock",
        f"{towner.SEEN_DIR}/",
        elections.OWNER_IDENTITY_SCHEMA,
        elections.OWNER_CONFIG_SCHEMA,
        ops.OWNER_KIND_OFFLINE,
    ):
        assert name in text, name
    states = ("planned", *towner.OPEN_STATES, *towner.FINISHED_STATES)
    for word in (*states, *towner.RESULTS):
        assert f"`{word}`" in text, word
    for seconds in (towner.OBSERVE_TIMEOUT, towner.PREPARE_TIMEOUT, towner.SEND_TIMEOUT):
        assert f"{seconds} s" in text, seconds
    tool = towner.Tool(SCRIPTS / "tosctl", SCRIPTS / "identity", SCRIPTS / "config")
    assert f"\n  {tool.sign_command()}\n" in text


def test_the_printed_example_is_written_as_the_script_writes_it():
    """The block of the signing screen's lines in the manual's example, and the
    table of what each order prints, against the function that makes the lines."""
    text = manual()
    digits = "<64 hex digits>"
    plan = {
        "order": "deposit",
        "wallet": f"0:{digits}",
        "destination": f"-1:{digits}",
        "order_args": {"pool": "node-1", "amount_nanotos": 10_000 * 10**9},
    }
    request = {
        "order": {"deposit": {"pool": "node-1", "amount_nanotos": 10_000 * 10**9}},
        "terms": {"rescue": False, "epoch": 0, "nonce": 1, "deadline": 1_800_001_800},
    }
    lines = towner.screen_lines("principal-node-1", plan, request, digits)
    block = "".join(f"{name:>{towner.SCREEN_NAME_WIDTH}}  {value}\n" for name, value in lines)
    assert block in text
    assert f"deadline 1800001800 ({towner.screen_utc(1_800_001_800)})." in text
    for title in (*towner.SCREEN_TITLES.values(), *towner.SCREEN_TRANSFER_TITLES.values()):
        assert f"`{title}`" in text, title
    assert f"`{towner.screen_tos(5 * 10**9)}`" in text
    # The words for a withdrawal of all, as the script prints them.
    request["order"] = {
        "withdraw": {
            "pool": "node-1",
            "amount_nanotos": towner.WITHDRAW_ALL_NANOTOS,
            "attach_nanotos": towner.WITHDRAW_ATTACH_NANOTOS,
        }
    }
    asked = dict(towner.screen_lines("w", dict(plan, order="withdraw"), request, digits))
    assert f"    requested amount  {asked['requested amount']}\n" in text


@pytest.mark.parametrize(
    "words",
    [
        "waits for the owner's signature",
        "expired unused",
        "prepare this business under another name",
        "is not handed to the owner",
        "the wallet was used without this journal",
        "holds the operations journal lock",
        "wait for it, then run again",
        "is not available yet for a seat with an offline",
        "is not to be signed or sent",
        "exists with another plan",
        "and is otherwise left to expire",
        "whether the message was sent is unknown",
        "the owner's tool did not answer within",
        "the owner's tool prepared no request for",
        "name by name. A line that differs, or one of these that the",
        "After `deadline` the screen also says how many seconds are left",
        "the request was prepared on and the pool's operator; the manual lists all",
        "The three lines of the recipient above are the exception",
        "--new needs a new id. To go on with",
        "another amount or another target is another operation, under a name of its own",
        "it is settled with what the pool paid and is not sent again",
        "A person starts another attempt with `retry --step",
        "its address is never typed, name it with",
        "nothing is paid into the fee wallet without its cap",
        "this one was put here by hand",
        "it would hold more than its cap of",
        "network or another epoch and cannot sign here; nothing is paid to it",
        "the wallet's address is not established; nothing was signed, sent or recorded",
        "the address the identity file states is not the one its wallet id,",
        "the owner's tool refuses the identity file",
        "was ended by signal",
        "changed while the identity was",
        "recording an offline owner needs the owner's tool",
        "an offline owner's order needs the owner's tool",
        "and is not paid:",
        "pool (it pays out to the seat's offline owner alone)",
        "wallet never used (initial_authority true, candidate false)",
        "the journal holds no settled first funding of",
        "sent again",
        "is settled and is not the step its name says",
        "offline owner is not admitted:",
    ],
)
def test_the_messages_the_manual_quotes_are_printed_by_the_script(words):
    assert words in flat(manual()), "the manual no longer quotes it"
    sources = "".join(
        (SCRIPTS / name).read_text()
        for name in (
            "tos-elections.py",
            "tos_owner.py",
            "tos_ops.py",
            "tos-coordinator.py",
        )
    )
    assert words in sources, "the script no longer prints it: correct the manual"


def test_what_the_manual_says_of_the_network_and_the_tools_environment_is_the_scripts():
    text = flat(manual())
    # Where the network's two values are read before and after genesis.
    source = (SCRIPTS / "tos-elections.py").read_text()
    for name in ("global_id.value", "genesis.auth_network_tag.value"):
        assert f"`{name}`" in text and name in source, name
    assert "`genesis.json`" in text and '"network_tag_hex"' in source
    # The environment a command gives the tool: no vault among it.
    owner = (SCRIPTS / "tos_owner.py").read_text()
    assert 'for k in ("PATH", "HOME", "LANG", "TMPDIR")' in owner and "VAULT_URL" not in owner
    assert "`PATH`, `HOME`, `LANG`, `TMPDIR` and `CONFIG_PATH`" in text
    # The only identity schema a registration accepts, and the algorithm that makes it.
    assert elections.OWNER_IDENTITY_SCHEMA == "tos-quantum-self-pay-identity-v2"
    assert towner.IDENTITY_FORMATS[elections.OWNER_IDENTITY_SCHEMA] == (2, 2592)
    assert "--algorithm mldsa87" in text


def test_what_the_manual_says_of_the_identity_check_is_the_scripts():
    text = flat(manual())
    tool = towner.Tool(SCRIPTS / "tosctl", SCRIPTS / "identity", SCRIPTS / "config")
    seen = []

    def run(command, **options):
        seen.append((command, options))
        return subprocess.CompletedProcess(command, 0, b"", b"")

    tool.runner = run
    tool.check_identity()
    ((command, options),) = seen
    # The command, its environment and its time.
    assert command[1:4] == ["wallet", "owner", "check-identity"]
    assert "<tool> wallet owner check-identity --quantum-identity" in text
    assert command[4:] == ["--quantum-identity", str(tool.identity)]
    assert set(options["env"]) <= {"PATH", "HOME", "LANG", "TMPDIR"}
    assert "It is given only `PATH`, `HOME`, `LANG` and `TMPDIR`, and 60 s to answer" in text
    assert options["timeout"] == towner.IDENTITY_CHECK_TIMEOUT == 60
    assert "did not answer within 60 s (check-identity)" in text
    # The report, its fields that are compared, and where a success is written.
    assert f"the report `{towner.IDENTITY_REPORT}` with the result `ok`" in text
    compared = ("derived_address", "stated_address", "schema", "wallet_version", "global_id")
    compared += ("namespace", "workchain", "pools", "initial_authority", "candidate")
    source = (SCRIPTS / "tos-elections.py").read_text()
    for name in compared:
        assert name in towner.IDENTITY_REPORT_FIELDS and f"`{name}`" in text, name
        assert f'("{name}", ' in source or f'"{name}",\n' in source, name
    assert f"`{elections.OWNER_IDENTITY_CHECKS_FILE}`" in text
    assert elections.OWNER_IDENTITY_CHECKS_FILE in manual().split("### Files and directories")[1]
    assert elections.OWNER_IDENTITY_SCHEMA in text
    assert towner.IDENTITY_FORMATS[elections.OWNER_IDENTITY_SCHEMA][0] == 2
    # What a line must be to count, and the one place that asks for it.
    assert elections.ops.owner_funding_step("<name>") == "fund-owner-<name>"
    assert "**Until `fund-owner-<name>` is settled, its report shows a wallet never used**" in text
    assert "`initial_authority` `true` and `candidate` `false`" in text
    assert f"its signed line names (`{elections.ops.OWNER_IDENTITY_CHECK_FIELD}`)" in text
    assert "is a `fund` of the bootstrap wallet to the seat's recorded owner" in text
    assert "passes one guard before its signature" in text
    assert "passes it again before `resubmit` sends it once more" in text
    guard = (SCRIPTS / "tos_ops.py").read_text()
    assert "def offline_owner_guard(" in guard and '("pool", "pool (it pays out' in guard
    assert "The guard runs no tool" in text
    assert "the line names the tool by its SHA-256" in text
    assert "have no tool to compare with and take the line of any" in text
    # The registration in the manual gives the tool.
    (pool,) = [words for words in script_runs() if words[0] == "pool"]
    assert "--owner-tosctl" in pool and "--quantum-owner" in pool


def test_the_manual_ends_a_left_over_tool_by_force_only():
    text = manual()
    # The tool need not end on the plain termination signal and can go on to send, so
    # no instruction may use it, and none may continue a stopped tool.
    kills = [
        line.strip()
        for line in text.splitlines()
        if re.match(r"\s*(sudo\s+)?(kill|pkill|killall)\b", line)
    ]
    assert kills == ["kill -KILL <PID>"], kills
    assert not re.search(r"kill\s+-(?!KILL\b)|SIGCONT|SIGTERM", text)
    # What the command itself sends when it dies is that plain signal: a second line only.
    owner = (SCRIPTS / "tos_owner.py").read_text()
    assert "libc.prctl(1, signal.SIGTERM, 0, 0, 0)" in owner
    assert "the tool need not end on it" in flat(text)
    # After the forced end: the lock is looked at, never touched, and nothing is assumed unsent.
    assert "fuser -v ./ceremony/operations/.lock" in text
    # That look is a diagnostic; the rerun taking the lock is what shows it free.
    assert "does not establish that the lock is free" in flat(text)
    assert "is the operation's own command taking it when it is run again" in flat(text)
    assert 'the outcome is unknown, never "not sent"' in flat(text)
    assert "**Never delete, move, replace or recreate the lock file.**" in text


def test_the_documents_of_ordinary_seats_point_to_the_manual():
    for name in ("CEREMONY.md", "README.md"):
        assert "OWNER-WALLET.md" in (TESTNET / name).read_text(), name
    anchors = set(
        re.findall(r"OWNER-WALLET\.md#([a-z0-9-]+)", (TESTNET / "CEREMONY.md").read_text())
    )
    headings = re.findall(r"^#+ (.+)$", manual(), re.M)
    made = {re.sub(r"[^a-z0-9 -]", "", h.lower()).replace(" ", "-") for h in headings}
    assert anchors and anchors <= made, anchors - made


RESCUE_KEY_ABSENT = "this machine's vault does not hold the wallet's current rescue key"
KEYS_HEADING = "### The 24 words, the rescue key and the key inventory"


def owner_runs(runs: list[list[str]], command: str) -> list[list[str]]:
    return [run for run in runs if run[:3] == ["wallet", "owner", command]]


def test_the_wallet_is_made_on_the_rescue_machine_and_the_daily_key_is_handed_over():
    """Whoever follows the manual's commands makes the wallet on the rescue machine, takes
    the daily key out of that vault, and has it alone on the signing machine, which is
    never given the 24 words."""
    text = manual()
    register = section(text, "## 3. Register the seat")
    runs = tool_runs(register)
    created = [run for run in runs if run[:2] == ["wallet", "create"]]
    assert len(created) == 1, "the registration shows one creation of the owner's wallet"
    # Both keys are made where the rescue key stays: on the rescue machine, without --only.
    assert "--only" not in created[0]
    assert "**Owner, on the rescue machine: create the wallet.**" in register
    assert "on the signing machine: create the wallet" not in register
    # The creation is followed by the export that takes the daily key out of that vault,
    # and that by the import.
    exports, imports = owner_runs(runs, "export-daily-key"), owner_runs(runs, "import-daily-key")
    assert len(exports) == 1 and len(imports) == 1
    assert "--remove-from-vault" in exports[0], "the daily key stays beside the rescue key"
    assert runs.index(created[0]) < runs.index(exports[0]) < runs.index(imports[0])
    # The signing machine's step is the import, and no command there reads the words.
    keys = section(register, KEYS_HEADING)
    signing = keys.split("6. **On the signing machine: import the daily key.**")[1]
    signing = signing.split("7. **Decide where the rescue key waits.**")[0]
    assert [run[:3] for run in tool_runs(signing)] == [["wallet", "owner", "import-daily-key"]]
    for forbidden in ("--mnemonic-backup-file", "self-pay-restore", "wallet create", "words"):
        assert forbidden not in signing, forbidden
    # Anywhere in the manual: the one command that reads words into a vault of a wallet
    # that exists stores the rescue key alone, and every export removes what it wrote.
    for run in tool_runs(text):
        if run[:2] == ["wallet", "self-pay-restore"]:
            assert run[run.index("--only") + 1] == "rescue", " ".join(run)
        if run[:3] == ["wallet", "owner", "export-daily-key"]:
            assert "--remove-from-vault" in run, " ".join(run)
    words = flat(register)
    assert "**Destroy the words files**" in words
    assert "They are never typed on the signing machine." in words
    assert "**Destroy the transfer file**" in words
    assert "the passphrase apart from them" in words
    (signing_row,) = [
        line for line in text.splitlines() if line.startswith("| Offline signing machine")
    ]
    assert "the rescue key" in signing_row.split("|")[3]
    assert "the 24 words, in a file or typed, at any time" in signing_row.split("|")[3]


def test_the_rescue_key_has_its_section_with_the_inventory_by_role():
    text = manual()
    register = section(text, "## 3. Register the seat")
    keys = flat(section(register, KEYS_HEADING))
    assert "**The key inventory.**" in keys
    # The inventory is the listing's Role column, on each machine.
    assert "`tosctl key ls`" in keys and "a `Role` column: `daily` or `rescue`" in keys
    assert "`Keys: (1)` with the role `daily`" in keys
    assert "`Keys: (1)` with the role `rescue`" in keys
    assert "A vault that shows both roles for the wallet, `Keys: (2)`" in keys
    assert RESCUE_KEY_ABSENT in keys
    assert "for the daily key only: this vault does not hold the rescue key." in keys
    assert "for the rescue key only: this vault does not hold the daily key." in keys
    # It is not taken with the command that adds two keys to a vault with the rescue key.
    assert not owner_runs(tool_runs(register), "new-keys")
    # The paper is proven where the wallet was made, and the words go nowhere else.
    assert "Prove one paper, still on the rescue machine" in keys
    assert "is the rescue key ever on the daily signing machine" in keys
    assert "`self-pay-restore` is never run there" in keys
    # The team's default, and what a rescue needs then.
    assert "*On paper only (the procedure for the team's seat).*" in keys
    assert "destroy the rescue machine's vault file" in keys
    assert "restored there from the paper with the command of step 3" in keys
    # What the hand-over does not do.
    assert "An old copy of a vault file still holds a key that was removed" in keys
    assert "12 bytes or more" in keys and "use a long random one" in keys
    limits = flat(section(text, "## 9. Limits"))
    for gone in ("has no inventory of a vault by role", "cannot make the two new keys"):
        assert gone not in limits, gone
    for words in (
        "**Two ledgers do not see each other.**",
        "holds both for a moment: it must be the offline rescue machine",
        "**Old copies and backups of a vault file still contain a key that was removed",
        "**The transfer file is only as strong as its passphrase.**",
        "one of 12 bytes",
        "destroy the file after the import",
    ):
        assert words in limits, words


def test_rescue_and_migration_say_what_to_do_with_the_ledger_of_the_machine_that_signs_next():
    text = manual()
    wrong = section(text, "## 7. When things go wrong")
    rescue = section(wrong, "### The signing machine is lost, or its key may be exposed: rescue")
    migration = flat(section(wrong, "### New keys for a wallet that works: migration"))
    steps = flat(rescue)
    for order in ("`pause`", "`migrate --successor new-keys.json --policy 1`"):
        assert order in steps, order
    assert "**Never restore without `--only rescue`**" in steps
    # The new daily key goes to the signing machine in a transfer file: no command of the
    # rescue reads words on a signing machine.
    runs = tool_runs(rescue)
    assert not [run for run in runs if run[:2] == ["wallet", "self-pay-restore"]]
    assert [run[2] for run in runs if run[:2] == ["wallet", "owner"]] == [
        "new-keys",
        "export-daily-key",
        "import-daily-key",
    ]
    (handed,) = owner_runs(runs, "export-daily-key")
    assert "--successor" in handed and "--remove-from-vault" in handed
    (taken,) = owner_runs(runs, "import-daily-key")
    assert "--mnemonic-backup-file" not in taken
    assert "the new words are not typed on any signing machine" in steps
    assert "after `submit` has answered `confirmed`" in steps
    assert (
        "**The removal is refused until a migration to the new key was signed on this machine**"
        in steps
    )
    assert "the identity file does not name the new daily key yet" in steps
    assert "import the new daily key from the transfer file" in migration
    assert "`--only daily`" not in steps and "`--only daily`" not in migration
    ledger = steps.split("**The signing ledger of the machine that signs next.**")[1]
    for words in (
        "*The rescue machine's first signature* takes `--new-ledger`",
        "*The new signing machine's first signature* takes `--new-ledger`",
        "the typed words `new ledger`",
        "Never put the coordinator's online ledger in its place",
        'An answer of `unknown` is not "not paid"',
    ):
        assert words in ledger, words
    assert "**The signing machine keeps its ledger**: no `--new-ledger`" in migration
    assert "`owner-idle` first" in migration
    # The headings the two procedures are linked by.
    assert "(#new-keys-for-a-wallet-that-works-migration)" in text
    assert "(#the-24-words-the-rescue-key-and-the-key-inventory)" in text
