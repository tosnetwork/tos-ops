"""The public files of an offline owner's wallet before a genesis: what the manifest
step admits and records about them, and what the genesis step compares again."""

import hashlib
import json
import os

import pytest
import test_owner_seats as seats
import test_wallet_identities as twi
import testnet_lib as lib

coordinator = twi.coordinator
SEAT = seats.SEAT
MANIFEST_OUTPUTS = (
    "genesis-records.json",
    "genesis-set.json",
    "operators.json",
    "standby-set.json",
    "validator-pq.pub",
)
# The digest of every file of a ceremony without an offline owner after the manifest
# step, by name, taken on the tree before the step knew of such an owner.
UNMARKED_MANIFEST = "22366b5ddfda259fec461a9817cbccc36aced5f887f7005dc8ef90ca0ec69e18"


def file_hashes(ceremony) -> dict:
    return {
        str(p.relative_to(ceremony)): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(ceremony.rglob("*"))
        if p.is_file()
    }


def test_a_ceremony_without_an_offline_owner_gets_the_same_manifest(tmp_path):
    ceremony = twi.pool_ceremony(tmp_path)
    twi.manifest(tmp_path, ceremony)
    files = file_hashes(ceremony)
    assert coordinator.OWNER_WALLETS_MANIFEST not in files
    digest = hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest()
    assert digest == UNMARKED_MANIFEST


def test_the_file_names_are_the_ones_the_owner_commands_read():
    elections = coordinator.elections_module()
    assert coordinator.OWNER_WALLETS_DIR == elections.OWNER_WALLETS_DIR
    assert set(coordinator.OWNER_WALLET_FILES) == {
        elections.OWNER_IDENTITY_FILE,
        elections.OWNER_CONFIG_FILE,
    }
    assert coordinator.OWNER_KIND_OFFLINE == elections.ops.OWNER_KIND_OFFLINE
    assert coordinator.OWNER_KIND_COORDINATOR == elections.ops.OWNER_KIND_COORDINATOR


def mark(ceremony, seat="node-1", name=SEAT, wallet=SEAT, place=True):
    """Record the pool of `seat` under `name` with an offline owner, as
    `pool --quantum-owner` leaves it, with its two public files."""
    path = ceremony / "pools.json"
    pools = json.loads(path.read_text())
    entry = pools.pop(seat)
    pools[name] = dict(
        entry,
        owner=seats.WALK_OWNER,
        operator=seats.WALK_OPERATOR,
        owner_kind="quantum-offline",
        owner_wallet=wallet,
    )
    path.write_text(json.dumps(pools))
    if place:
        seats.place_owner_wallet(
            ceremony,
            wallet,
            seats.walk_identity(pools=[dict(seats.walk_identity()["pools"][0], name=name)]),
        )
        # And the line that says the owner's tool derived the owner's address.
        seats.record_identity_check(ceremony, name)
    return ceremony / "owner-wallets" / wallet


def marked_ceremony(tmp_path):
    ceremony = twi.pool_ceremony(tmp_path)
    return ceremony, mark(ceremony)


def test_the_manifest_records_the_hashes_of_an_offline_owners_files(tmp_path):
    (tmp_path / "plain").mkdir()
    plain = twi.pool_ceremony(tmp_path / "plain")
    twi.manifest(tmp_path / "plain", plain)
    ceremony, directory = marked_ceremony(tmp_path)
    twi.manifest(tmp_path, ceremony)
    assert json.loads((ceremony / coordinator.OWNER_WALLETS_MANIFEST).read_text()) == {
        SEAT: {
            "owner": seats.WALK_OWNER,
            "owner_wallet": SEAT,
            "files": {
                name: hashlib.sha256((directory / name).read_bytes()).hexdigest()
                for name in ("owner-online.json", "wallet-identity.json")
            },
        }
    }
    # Who signs for the owner changes nothing in what the genesis is made from.
    for name in MANIFEST_OUTPUTS:
        assert (ceremony / name).read_bytes() == (plain / name).read_bytes()


def refused_manifest(tmp_path, ceremony, message):
    with pytest.raises(lib.TestnetError, match=message):
        twi.manifest(tmp_path, ceremony)
    for name in (*MANIFEST_OUTPUTS, coordinator.OWNER_WALLETS_MANIFEST):
        assert not (ceremony / name).exists()


def test_the_manifest_refuses_an_extra_file_beside_the_public_files(tmp_path):
    ceremony, directory = marked_ceremony(tmp_path)
    (directory / "owner-offline.json").write_text("{}")
    refused_manifest(tmp_path, ceremony, "holds exactly the regular files")


@pytest.mark.parametrize("missing", ["owner-online.json", "wallet-identity.json"])
def test_the_manifest_refuses_a_missing_public_file(tmp_path, missing):
    ceremony, directory = marked_ceremony(tmp_path)
    (directory / missing).unlink()
    refused_manifest(tmp_path, ceremony, "holds exactly the regular files")


@pytest.mark.parametrize("name", ["owner-online.json", "wallet-identity.json"])
def test_the_manifest_takes_a_public_file_of_the_size_the_owners_tool_reads_and_no_larger(
    tmp_path, name
):
    limit = 1 << 20
    assert coordinator.elections_module().OWNER_FILE_MAX_BYTES == limit
    ceremony, directory = marked_ceremony(tmp_path)
    content = (directory / name).read_bytes()
    # Valid JSON all the same: only its size differs.
    (directory / name).write_bytes(content + b" " * (limit + 1 - len(content)))
    refused_manifest(tmp_path, ceremony, f"{name} is larger than 1048576 bytes")
    (directory / name).write_bytes(content + b" " * (limit - len(content)))
    # The owner's address is established for the identity file as it is now.
    seats.record_identity_check(ceremony)
    twi.manifest(tmp_path, ceremony)
    recorded = json.loads((ceremony / coordinator.OWNER_WALLETS_MANIFEST).read_text())
    assert (
        recorded[SEAT]["files"][name] == hashlib.sha256((directory / name).read_bytes()).hexdigest()
    )


def test_an_owner_command_refuses_a_public_file_larger_than_the_owners_tool_reads(tmp_path):
    ceremony, directory = marked_ceremony(tmp_path)
    path = directory / "wallet-identity.json"
    path.write_bytes(path.read_bytes() + b" " * (1 << 20))
    with pytest.raises(lib.TestnetError, match="is larger than 1048576 bytes"):
        coordinator.elections_module().seat_owner(ceremony, SEAT)


def test_a_genesis_refuses_a_public_file_grown_beyond_the_tools_size(tmp_path, monkeypatch, capsys):
    ceremony, args, runs, directory = genesis_with_owner(tmp_path, monkeypatch)
    path = directory / "owner-online.json"
    path.write_bytes(path.read_bytes() + b" " * (1 << 20))
    assert coordinator.main(args) == 1
    assert "owner-online.json is larger than 1048576 bytes" in capsys.readouterr().err
    assert runs == []


def rewritten(path, change) -> None:
    path.write_bytes(change(path.read_bytes()))


def nested(content: bytes, arrays: int) -> bytes:
    """The object with one more field: `arrays` arrays inside one another."""
    return content.replace(b"{", b'{"x": ' + b"[" * arrays + b"]" * arrays + b", ", 1)


NOT_AS_THE_TOOL_READS = {
    "utf-16 with a mark": lambda b: b.decode().encode("utf-16"),
    "utf-16 without a mark": lambda b: b.decode().encode("utf-16-le"),
    "utf-32 with a mark": lambda b: b.decode().encode("utf-32"),
    "utf-32 without a mark": lambda b: b.decode().encode("utf-32-be"),
    "utf-8 with a mark": lambda b: b"\xef\xbb\xbf" + b,
    "not utf-8": lambda b: b.replace(b"{", b'{"note": "\xff", ', 1),
    "a key twice": lambda b: b.replace(b"{", b'{"schema": "tos-other", ', 1),
    "a key twice, nested": lambda b: b.replace(b"{", b'{"x": {"a": 1, "a": 1}, ', 1),
    "NaN": lambda b: b.replace(b"{", b'{"x": NaN, ', 1),
    "Infinity": lambda b: b.replace(b"{", b'{"x": -Infinity, ', 1),
    "half a surrogate pair": lambda b: b.replace(b"{", b'{"x": "\\ud800", ', 1),
    "something after the value": lambda b: b + b" {}",
    "too deep": lambda b: nested(b, 127),
    "far too deep": lambda b: nested(b, 100000),
}


@pytest.mark.parametrize("case", sorted(NOT_AS_THE_TOOL_READS))
@pytest.mark.parametrize("name", ["owner-online.json", "wallet-identity.json"])
def test_the_manifest_refuses_a_public_file_the_owners_tool_would_not_read(tmp_path, name, case):
    ceremony, directory = marked_ceremony(tmp_path)
    rewritten(directory / name, NOT_AS_THE_TOOL_READS[case])
    refused_manifest(tmp_path, ceremony, f"{name} is not JSON as the owner's tool reads it")


def test_a_field_the_checks_do_not_read_is_still_only_given_once_and_in_utf8(tmp_path):
    # A UTF-8 file with text outside ASCII and white space after the value passes.
    ceremony, directory = marked_ceremony(tmp_path)
    path = directory / "wallet-identity.json"
    value = json.loads(path.read_text())
    value["name"] = "caf\u00e9 \U0001f511"
    content = json.dumps(value, ensure_ascii=False).encode() + b"\n \t\r\n"
    # As deep as the tool follows: the object and 126 arrays in it.
    path.write_bytes(nested(content, 126))
    seats.record_identity_check(ceremony)
    twi.manifest(tmp_path, ceremony)


def test_the_manifest_refuses_a_public_file_that_is_a_link(tmp_path):
    ceremony, directory = marked_ceremony(tmp_path)
    target = tmp_path / "elsewhere.json"
    target.write_bytes((directory / "owner-online.json").read_bytes())
    (directory / "owner-online.json").unlink()
    os.symlink(target, directory / "owner-online.json")
    refused_manifest(tmp_path, ceremony, "holds exactly the regular files")


def test_the_manifest_refuses_a_directory_for_a_seat_without_the_marker(tmp_path):
    ceremony = twi.pool_ceremony(tmp_path)
    seats.place_owner_wallet(ceremony, "node-1")
    refused_manifest(tmp_path, ceremony, "no seat recorded with an offline owner names")


def test_the_manifest_refuses_a_second_directory_beside_the_seats(tmp_path):
    ceremony, _ = marked_ceremony(tmp_path)
    seats.place_owner_wallet(ceremony, "spare")
    refused_manifest(tmp_path, ceremony, r"holds \['spare'\], which no seat")


def test_the_manifest_refuses_a_file_in_place_of_the_directories(tmp_path):
    ceremony, _ = marked_ceremony(tmp_path)
    (ceremony / "owner-wallets" / "note.txt").write_text("x")
    refused_manifest(tmp_path, ceremony, r"holds \['note.txt'\], which no seat")


def test_the_manifest_refuses_a_marked_seat_without_its_directory(tmp_path):
    ceremony = twi.pool_ceremony(tmp_path)
    mark(ceremony, place=False)
    refused_manifest(
        tmp_path, ceremony, f"{SEAT} is recorded with an offline owner, but its directory"
    )


def test_the_manifest_refuses_linked_directories(tmp_path):
    ceremony, directory = marked_ceremony(tmp_path)
    kept = tmp_path / "kept"
    directory.rename(kept)
    os.symlink(kept, directory)
    refused_manifest(tmp_path, ceremony, "but its directory .* is missing")
    directory.unlink()
    (ceremony / "owner-wallets").rmdir()
    (tmp_path / "all").mkdir()
    kept.rename(tmp_path / "all" / SEAT)
    os.symlink(tmp_path / "all", ceremony / "owner-wallets")
    refused_manifest(tmp_path, ceremony, "owner-wallets is not a directory")


def test_the_manifest_refuses_an_owner_kind_it_does_not_know(tmp_path):
    ceremony = twi.pool_ceremony(tmp_path)
    seats.write_pool_record(ceremony, "node-2", owner_kind="ledger")
    refused_manifest(tmp_path, ceremony, "node-2 with the unknown owner kind 'ledger'")


def test_the_manifest_refuses_two_seats_naming_one_owner_wallet(tmp_path):
    ceremony, _ = marked_ceremony(tmp_path)
    mark(ceremony, seat="node-2", name="second", place=False)
    refused_manifest(tmp_path, ceremony, "without an owner wallet of its own")


def test_the_manifest_checks_the_public_files_as_the_owner_commands_do(tmp_path):
    ceremony, directory = marked_ceremony(tmp_path)
    identity = seats.walk_identity(address=seats.OTHER_OWNER)
    (directory / "wallet-identity.json").write_text(json.dumps(identity))
    refused_manifest(tmp_path, ceremony, f"is the wallet {seats.OTHER_OWNER}, not {SEAT}'s owner")


def test_the_manifest_refuses_an_owner_wallet_made_for_another_namespace(tmp_path):
    ceremony, _ = marked_ceremony(tmp_path)
    seats.of_another_namespace(ceremony)
    refused_manifest(
        tmp_path,
        ceremony,
        f"of the namespace '{seats.OTHER_NAMESPACE}', not of this network's AUTH tag "
        f"{seats.AUTH_TAG}",
    )


def test_the_manifest_refuses_an_owner_whose_address_the_owners_tool_did_not_derive(tmp_path):
    """The validator id of the seat's pool follows from the owner's address: an
    address nobody derived from the identity's keys is not carried into a genesis."""
    ceremony, directory = marked_ceremony(tmp_path)
    checks = ceremony / seats.CHECKS
    line = checks.read_text()
    checks.unlink()
    refused_manifest(
        tmp_path, ceremony, f"{SEAT}'s offline owner is not admitted: {seats.CHECKS} holds no check"
    )
    # Derived for the file as it was: a file with other content is another file.
    checks.write_text(line)
    path = directory / "wallet-identity.json"
    path.write_text(json.dumps(dict(json.loads(path.read_text()), wallet_id=43)))
    refused_manifest(tmp_path, ceremony, "owner wallet identity as it is now")
    # A seat recorded with another pool is not the one the tool derived a pool for.
    seats.record_identity_check(ceremony)
    pools = json.loads((ceremony / "pools.json").read_text())
    recorded = dict(json.loads(checks.read_text().splitlines()[-1]), pool="-1:" + "5e" * 32)
    checks.write_text(json.dumps(recorded) + "\n")
    refused_manifest(tmp_path, ceremony, "is not admitted")
    assert json.loads((ceremony / "pools.json").read_text()) == pools
    seats.record_identity_check(ceremony)
    twi.manifest(tmp_path, ceremony)


def test_what_a_registration_leaves_may_precede_the_manifest(tmp_path):
    root = seats.Path(os.environ.get("TOS_ROOT", seats.Path.home() / "tos"))
    elections = coordinator.elections_module()
    if not (root / elections.SINGLE_NOMINATOR_CODE).is_file():
        pytest.skip("TOS_ROOT has no single-nominator code")
    ceremony = lib.private_dir(tmp_path / "ceremony")
    seats.place_owner_wallet(ceremony)
    seats.elections.stake_pool(seats.pool_args(ceremony, root), 2)
    assert (ceremony / seats.CHECKS).is_file()
    assert coordinator.staking_ceremony(ceremony) == ceremony
    coordinator.owner_address_established(ceremony, SEAT)


def test_the_manifest_admits_an_offline_owner_for_the_team_pool_only(tmp_path):
    ceremony = twi.pool_ceremony(tmp_path)
    # The second record is an external validator's.
    mark(ceremony, seat="node-2")
    refused_manifest(tmp_path, ceremony, "is not a pool of the genesis set")


# ---------------------------------------------------------------- the genesis step


def genesis_with_owner(tmp_path, monkeypatch):
    """A ceremony ready for its genesis whose manifest step recorded an offline owner."""
    ceremony, args, runs = twi.genesis_setup(tmp_path, monkeypatch, b"\x07" * 32)
    pool = "-1:" + hashlib.sha256(b"pool-1").hexdigest()
    (ceremony / "pools.json").write_text(json.dumps({"node-1": {"pool": pool}}))
    directory = mark(ceremony)
    recorded = coordinator.owner_wallet_files(ceremony)
    (ceremony / coordinator.OWNER_WALLETS_MANIFEST).write_text(json.dumps(recorded))
    return ceremony, args, runs, directory


def refused_genesis(args, runs, capsys):
    assert coordinator.main(args) == 1
    assert "are not the ones the manifest step recorded" in capsys.readouterr().err
    assert runs == []


def test_a_genesis_follows_a_manifest_with_an_unchanged_offline_owner(tmp_path, monkeypatch):
    ceremony, args, runs, _ = genesis_with_owner(tmp_path, monkeypatch)
    assert coordinator.main(args) == 0
    assert runs == ["run-a", "run-b"]


def test_a_genesis_refuses_an_owner_wallet_of_another_namespace_that_a_manifest_pinned(
    tmp_path, monkeypatch, capsys
):
    """The manifest's record of the files is not what makes them this network's: a
    record made of files for another namespace does not carry them into a genesis."""
    ceremony, args, runs, directory = genesis_with_owner(tmp_path, monkeypatch)
    seats.of_another_namespace(ceremony)
    recorded = coordinator.owner_wallet_files(ceremony)
    (ceremony / coordinator.OWNER_WALLETS_MANIFEST).write_text(json.dumps(recorded))
    assert coordinator.main(args) == 1
    assert f"not of this network's AUTH tag {seats.AUTH_TAG}" in capsys.readouterr().err
    assert runs == [] and not (ceremony / "genesis.json").exists()


def test_a_genesis_refuses_an_owner_whose_address_is_not_established(tmp_path, monkeypatch, capsys):
    ceremony, args, runs, _ = genesis_with_owner(tmp_path, monkeypatch)
    (ceremony / seats.CHECKS).unlink()
    assert coordinator.main(args) == 1
    assert f"{SEAT}'s offline owner is not admitted" in capsys.readouterr().err
    assert runs == [] and not (ceremony / "genesis.json").exists()
    seats.record_identity_check(ceremony)
    assert coordinator.main(args) == 0


@pytest.mark.parametrize("changed", ["owner-online.json", "wallet-identity.json"])
def test_a_genesis_refuses_a_public_file_changed_after_the_manifest(
    tmp_path, monkeypatch, capsys, changed
):
    ceremony, args, runs, directory = genesis_with_owner(tmp_path, monkeypatch)
    path = directory / changed
    path.write_text(json.dumps(dict(json.loads(path.read_text()), global_id=3)))
    refused_genesis(args, runs, capsys)


def test_a_genesis_refuses_an_offline_owner_the_manifest_did_not_record(
    tmp_path, monkeypatch, capsys
):
    ceremony, args, runs, _ = genesis_with_owner(tmp_path, monkeypatch)
    (ceremony / coordinator.OWNER_WALLETS_MANIFEST).unlink()
    refused_genesis(args, runs, capsys)


def test_a_genesis_refuses_an_owner_changed_in_the_record(tmp_path, monkeypatch, capsys):
    ceremony, args, runs, _ = genesis_with_owner(tmp_path, monkeypatch)
    seats.write_pool_record(ceremony, SEAT, owner=seats.OTHER_OWNER)
    refused_genesis(args, runs, capsys)


def test_a_genesis_refuses_a_marker_taken_from_the_record(tmp_path, monkeypatch, capsys):
    ceremony, args, runs, _ = genesis_with_owner(tmp_path, monkeypatch)
    seats.write_pool_record(ceremony, SEAT, owner_kind=None)
    assert coordinator.main(args) == 1
    assert "no seat recorded with an offline owner names" in capsys.readouterr().err
    assert runs == []


@pytest.mark.parametrize("what", ["extra", "missing"])
def test_a_genesis_refuses_another_set_of_files_than_the_manifest_saw(
    tmp_path, monkeypatch, capsys, what
):
    ceremony, args, runs, directory = genesis_with_owner(tmp_path, monkeypatch)
    if what == "extra":
        (directory / "notes.txt").write_text("x")
    else:
        (directory / "owner-online.json").unlink()
    assert coordinator.main(args) == 1
    assert "holds exactly the regular files" in capsys.readouterr().err
    assert runs == []
