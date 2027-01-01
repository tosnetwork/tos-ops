#!/usr/bin/env python3
"""Mutation guards for the operations journal, the election task, the handover checker,
the release fetch, the tosctl installer and the rpc role's installer and unit templates.

Each mutant replaces one exact snippet of a script, runs the whole suite and
restores the file. Every mutant must make a test fail: only pytest's exit 1
with a failed test counts as killed. The run itself fails when a pattern does
not occur exactly once (a guard that silently stopped running), when two mutants
are identical, when a mutated file does not compile (Python by ast, shell by
`bash -n`; unit templates are not compiled), when the unmutated suite is
not green, when any mutant survives, or when a mutant's run is invalid (pytest
exits 2-5, a collection error, or a timeout).

    TOS_ROOT=<tos checkout> python ops/tests/mutants.py [LABEL ...]

LABEL is the first word of a mutant's label (O4, N14b, ...); none runs them all.
Not collected by pytest.
"""

import ast
import os
import re
import subprocess
import sys
from pathlib import Path

W = Path(__file__).resolve().parents[1]
FAILED = re.compile(r"\b[1-9]\d* failed\b")
ERRORS = re.compile(r"\b[1-9]\d* errors?\b")
OPS = W / "scripts/tos_ops.py"
EL = W / "scripts/tos-elections.py"
IDENTITY_TESTS = W / "tests/test_owner_identity.py"
CO = W / "scripts/tos-coordinator.py"
OW = W / "scripts/tos_owner.py"
HO = W / "scripts/check-handover.py"
LIB = W / "scripts/tos_lib.py"
FETCH = W / "scripts/fetch-release.py"
INSTALL = W / "scripts/install-node.sh"
NAMING_SH = W / "scripts/host-naming.sh"
NAMING_PY = W / "scripts/host_naming.py"
INSTALL_TOSCTL = W / "scripts/install-tosctl.sh"
BUILD = W / "scripts/build-node-binaries.sh"
OPERATOR = W / "scripts/tos-operator.py"
VHOST = W / "scripts/validator_host.py"
PREFLIGHT = W / "scripts/preflight.py"
INDEX_UNIT = W / "systemd/testnet/tos-testnet-wallet-index.service"
RPC_UNIT = W / "systemd/testnet/tos-testnet-rpc.service"
COLLECTOR = W / "scripts/load_finality_collector.py"
CHECK = W / "scripts/check-nodes.py"

M = [
    # The bootstrap wallet's sweep, its burn and the epoch genesis check.
    (
        "S1 sweep prerequisite ConfigParam 5 not read",
        EL,
        "    burning = operations.both(\n        lambda node: lib.check_burning_config(operations.config_cell(node, 5))\n    )",
        '    burning = {"blackhole": ops.BLACKHOLE, "fee_burn": (0, 1)}',
    ),
    (
        "S2 sweep send mode not checked",
        OPS,
        'mode = SWEEP_MODE if params["kind"] == "sweep" else WALLET_V3_MODE',
        'mode = decoded["mode"]',
    ),
    (
        "S3 sweep shape not checked",
        OPS,
        'if params["kind"] == "sweep" and (\n            params["destination"] != BLACKHOLE',
        'if False and (\n            params["destination"] != BLACKHOLE',
    ),
    (
        "S4 sweep settles without deleting the wallet",
        OPS,
        '        if tx["end_status"] != "nonexist":\n            return "failed", dict(',
        '        if False:\n            return "failed", dict(',
    ),
    (
        "S5 sweep credited at the blackhole settles",
        OPS,
        'if delivery["in_value"] != message["value"] or delivery["credit"] != 0 or delivery["out"]:',
        "if False:",
    ),
    (
        "S6 sweep settles without its burn block",
        OPS,
        '        if expect is None:\n            block = delivery["block"]',
        '        if expect is None:\n            return "settled", evidence\n            block = delivery["block"]',
    ),
    (
        "S7 burn block not authenticated by its file hash",
        OPS,
        'if hashlib.sha256(boc).digest() != b64hash(block_id["file_hash"]):',
        "if False:",
    ),
    ("S8 ValueFlow.burned not reconciled", OPS, 'if flow["burned"] != burned:', "if False:"),
    (
        "S9 gate ignores the retired bootstrap wallet",
        OPS,
        '        retired = self.bootstrap_retired(wallet)\n        if retired:\n            raise OperationRefused(\n                f"the bootstrap wallet has been swept',
        '        retired = None\n        if retired:\n            raise OperationRefused(\n                f"the bootstrap wallet has been swept',
    ),
    (
        "S10 fund signs a dry run after the sweep",
        EL,
        '    retired = operations.bootstrap_retired(BOOTSTRAP_WALLET)\n    if retired:\n        raise lib.OpsError(\n            f"the bootstrap wallet has been swept ({retired}); it funds nothing',
        '    retired = None\n    if retired:\n        raise lib.OpsError(\n            f"the bootstrap wallet has been swept ({retired}); it funds nothing',
    ),
    (
        "S11 deleted wallet found on one validator only",
        OPS,
        "return self.both(read)\n\n    def bootstrap_retired",
        "return self.read_both(read)[0]\n\n    def bootstrap_retired",
    ),
    (
        "S12 operator recovery floor ignored",
        EL,
        '        if balance < floor:\n            raise lib.OpsError(\n                f"op-{name} holds',
        '        if False:\n            raise lib.OpsError(\n                f"op-{name} holds',
    ),
    (
        "S13 frozen stake not checked",
        EL,
        'if member is None or member["stake"] <= 0 or member["banned"]:',
        "if member is None:",
    ),
    (
        "S14 genesis set taken for an elected one",
        EL,
        "            if len(results) != 1:\n",
        "            if False:\n",
    ),
    (
        "S24 set with two Elector results accepted",
        EL,
        "            if len(results) != 1:\n",
        "            if not results:\n",
    ),
    (
        "S15 onboarding not required before the sweep",
        EL,
        '            if step_state(name, step) != "settled":\n                op_id = journal.newest(',
        "            if False:\n                op_id = journal.newest(",
    ),
    (
        "S16 sweep receipt bound to send mode 3",
        OPS,
        '!= (SWEEP_MODE if record["kind"] == "sweep" else WALLET_V3_MODE)',
        "!= WALLET_V3_MODE",
    ),
    (
        "S17 genesis without ConfigParam 5 accepted",
        LIB,
        "    if 5 not in params:\n",
        "    if False:\n",
    ),
    (
        "S18 genesis ConfigParam 5 not critical accepted",
        LIB,
        "if 10 not in params or 5 not in hashmap_items(params[10], 32):",
        "if False:",
    ),
    (
        "S19 genesis bootstrap balance not checked",
        LIB,
        "if held != bootstrap_nanotos:",
        "if False:",
    ),
    (
        "S20 genesis ConfigParam 15 not read back",
        LIB,
        '    if actual != expected:\n        raise OpsError(f"ConfigParam 15 in the zero state',
        '    if False:\n        raise OpsError(f"ConfigParam 15 in the zero state',
    ),
    ("S21 unbalanced ValueFlow accepted", LIB, "if credit != debit:", "if False:"),
    (
        "S22 top-up spends the owner's withdrawal money",
        EL,
        "if balance < value + transfer_fee + OWNER_MESSAGE_NANOTOS + ops.FEE_ALLOWANCE_NANOTOS // 10:",
        "if False:",
    ),
    (
        "S25 top-up to a frozen operator wallet accepted",
        EL,
        '    if state == "uninitialized":\n        if has_code:',
        "    if True:\n        if has_code:",
    ),
    (
        "S26 top-up to an undeployed account reported with code accepted",
        EL,
        '        if has_code:\n            raise lib.OpsError(\n                f"the operator wallet {operator} is reported uninitialized',
        '        if False:\n            raise lib.OpsError(\n                f"the operator wallet {operator} is reported uninitialized',
    ),
    (
        "S27 top-up reads the operator wallet's state on one validator",
        EL,
        "    state, has_code = operations.both(read)",
        "    state, has_code = read(operations.nodes[0])",
    ),
    (
        "S28 top-up to an active account that is no wallet accepted",
        EL,
        '        if operations.identity(operator) is None:\n            raise lib.OpsError(\n                f"the operator wallet {operator} is active but',
        '        if False:\n            raise lib.OpsError(\n                f"the operator wallet {operator} is active but',
    ),
    (
        "S29 top-up does not check the operator wallet's state",
        EL,
        '        checked["state"] = operator_wallet_state(operations, operator)',
        '        checked["state"] = "uninitialized"',
    ),
    # owner-fund to a named destination.
    (
        "OF1 owner-fund destination refusals ignored",
        EL,
        "    if destination in refused:",
        "    if False:",
    ),
    (
        "OF2 owner-fund accepts another workchain",
        EL,
        '    if not destination.startswith("0:"):',
        "    if False:",
    ),
    (
        "OF3 a zero amount passes parse_tos",
        EL,
        '    if nanotos <= 0:\n        raise lib.OpsError(f"{what} must be positive: {value!r}")',
        "    pass",
    ),
    (
        "OF10 owner_keeps leaves out the transfer's own fee",
        EL,
        "    transfer_fee = ops.FEE_ALLOWANCE_NANOTOS // 10\n",
        "    transfer_fee = 0\n",
    ),
    (
        "OF4 owner-fund checks only after the record exists",
        EL,
        "        with operations.journal.lock(owner):\n            operations.gate(owner, args.id)\n        prerequisites()",
        "        pass",
    ),
    (
        "OF5 owner-fund bounceable",
        EL,
        '        {"label": f"owner-fund-{name}", "purpose": purpose},\n        bounce=False,',
        '        {"label": f"owner-fund-{name}", "purpose": purpose},\n        bounce=True,',
    ),
    (
        "OF6 owner-fund purpose unchecked",
        EL,
        "    if not PURPOSE.fullmatch(purpose):",
        "    if False:",
    ),
    (
        "OF7 owner-fund merges another transfer under an id",
        EL,
        '    if existing is not None and (\n        existing.get("kind") != "owner-fund"',
        '    if False and (\n        existing.get("kind") != "owner-fund"',
    ),
    (
        "OF8 owner-fund purpose not recorded",
        EL,
        '{"label": f"owner-fund-{name}", "purpose": purpose}',
        '{"label": f"owner-fund-{name}"}',
    ),
    (
        "S23 genesis check not called",
        CO,
        '    bootstrap_check = lib.zero_state_bootstrap(\n        (built / "zerostate.boc").read_bytes(), wallet_nanotos, total_nanotos, schedule\n    )',
        "    bootstrap_check = {}",
    ),
    (
        "CH1 handover signature check ignored",
        HO,
        'if not verify_fn(member["pk"], payload, sig):',
        "if False:",
    ),
    (
        "CH2 handover certificate set source ignored",
        HO,
        'if source not in sets or sets[source]["boc"] != sets[k]["boc"]:',
        "if False:",
    ),
    (
        "CH3 handover session commitment ignored",
        HO,
        'if (cert.get("cc_seqno"), cert.get("validator_set_hash")) != (',
        'if False and (cert.get("cc_seqno"), cert.get("validator_set_hash")) != (',
    ),
    ("CH4 handover extended-term binding ignored", HO, "if not bound_ok[s]:", "if False:"),
    (
        "CH5 handover extended term refused (the old window rule)",
        HO,
        '            term = "extended_term"\n',
        '            term = "extended_term"\n            failures.append("outside the term")\n',
    ),
    (
        "CH6 handover block before its term accepted",
        HO,
        "if not isinstance(t, int) or isinstance(t, bool) or t < since:",
        "if not isinstance(t, int) or isinstance(t, bool):",
    ),
    (
        "CH7 handover full-id agreement ignored",
        HO,
        "if len(ids) == 1 and next(iter(ids))[2] == str(s):",
        "if True:",
    ),
    ("CH8 handover header field agreement ignored", HO, "if len(fields) != 1:", "if False:"),
    (
        "CH9 handover shard-top agreement ignored",
        HO,
        "if len(tops) == 1 and next(iter(tops)):",
        "if True:",
    ),
    (
        "CH10 handover set byte agreement ignored",
        HO,
        '        if len(cells) != 1 or None in cells:\n            failures.append(f"ConfigParam 34 at source',
        '        if False:\n            failures.append(f"ConfigParam 34 at source',
    ),
    (
        "CH11 handover set outside both post-handover sets accepted",
        HO,
        'if roles[s] == "other":',
        "if False:",
    ),
    (
        "CH12 handover role contiguity ignored",
        HO,
        'failures.append(\n                "handover roles are not contiguous',
        'print(\n                "handover roles are not contiguous',
    ),
    (
        "CH13 handover installing key block ignored",
        HO,
        'headers[last_out].get("is_key_block") is True and selected.get(first_in) == last_out',
        "True",
    ),
    ("CH14 handover zero state ignored", HO, 'full_id(info.get("init") or {}) != zero', "False"),
    (
        "CH15 handover global id ignored",
        HO,
        'if header.get("global_id") != global_id:',
        "if False:",
    ),
    (
        "CH16 handover wrong-term binding accepted",
        HO,
        'if boc != sets[selected[s]]["boc"]:',
        "if False:",
    ),
    (
        "CH17 handover substitution block unchecked",
        HO,
        "elif substitute_block(collection, k) != read_at:",
        "elif False:",
    ),
    (
        "CH18 handover supplement skipped",
        HO,
        "    supplement(collection, {n.name: n for n in nodes})",
        "    pass",
    ),
    ("CH19 handover pacing removed", HO, "            if gap > 0:", "            if False:"),
    ("CH20 handover allow-list removed", HO, "if method not in READ_ONLY_METHODS:", "if False:"),
    ("CH21 handover journal skipped", HO, "self.journal.write(", "(lambda entry: None)("),
    ("CH22 handover interval floor removed", HO, "if interval < MIN_INTERVAL:", "if False:"),
    (
        "CH23 handover collect boundary disagreement ignored",
        HO,
        "        if settled and len(centers) == 1:\n",
        "        if settled:\n",
    ),
    (
        "CH30 handover collect boundary lookup on a lagging head accepted",
        HO,
        "        settled = bool(centers) and lowest >= max(int(c[2]) for c in centers) + HEAD_MARGIN\n",
        "        settled = bool(centers)\n",
    ),
    ("CH24 handover collect does not wait", HO, "while now() < args.boundary + 1:", "while False:"),
    ("CH25 handover certificate controls unchecked", HO, "if accepted != expect:", "if False:"),
    (
        "CH26 handover accepted control ignored",
        HO,
        'failures.append(f"control accepted: {name}")',
        "pass",
    ),
    (
        "CH27 handover session ids unchecked",
        HO,
        '        if len(ids) != 1:\n            failures.append(f"catchain seqno',
        '        if False:\n            failures.append(f"catchain seqno',
    ),
    ("CH28 handover collect zero state ignored", HO, 'if full_id(r["init"]) != zero:', "if False:"),
    (
        "CH29 handover verify boundary disagreement ignored",
        HO,
        "if len(centers) != 1:\n        failures.append",
        "if False:\n        failures.append",
    ),
    (
        "O56 checkpoint unexecuted receipt accepted",
        OPS,
        "if any(q >= end for q in receipts):",
        "if False:",
    ),
    ("O55 checkpoint head regression ignored", OPS, "if cp and (", "if False and ("),
    (
        "O42 checkpoint gate falls back to baseline",
        OPS,
        "if self.bootstrap_identity(wallet):\n            return self.verify_bootstrap_prefix(wallet)",
        "if False:\n            return self.verify_bootstrap_prefix(wallet)",
    ),
    (
        "O43 checkpoint anchor fetched",
        OPS,
        'if cursor == boundary or cursor is None or int(cursor["lt"]) == 0:',
        'if cursor is None or int(cursor["lt"]) == 0:',
    ),
    (
        "O44 checkpoint counter evidence omitted",
        OPS,
        '        if end - start > len(receipts):\n            raise Unknown("unexplained seqno interval: insufficient verified terminal receipts")\n        for seqno in range(start, end):\n            if seqno not in receipts:\n                raise Unknown(f"unexplained seqno {seqno}: no verified terminal receipt")',
        '        receipts = {q: receipts.get(q, {"id": "unverified", "seqno": q}) for q in range(end)}',
    ),
    ("O45 checkpoint duplicate receipts allowed", OPS, "if seqno in receipts:", "if False:"),
    (
        "O46 checkpoint timeouts treated as retention",
        OPS,
        'isinstance(cause, lib.RpcError)\n                        and cause.code == -32603\n                        and "lt not in db" in cause.message',
        "isinstance(cause, lib.RpcError)",
    ),
    (
        "O47 checkpoint pinned identity ignored",
        OPS,
        "if not data.end() or identity != expected or seqno == 0xFFFFFFFF:",
        "if False:",
    ),
    (
        "O48 checkpoint certificate digest ignored",
        OPS,
        'or cp.get("digest") != certificate_digest(body)',
        "or False",
    ),
    (
        "O49 checkpoint fork silently selected",
        OPS,
        '            if len(children) != 1:\n                raise Unknown("checkpoint certificates fork or have a missing parent")',
        '            if not children:\n                raise Unknown("missing parent")\n            if len(children) > 1:\n                certificates = {children[0]["digest"]: children[0]}',
    ),
    (
        "O50 checkpoint copied to retry",
        OPS,
        '                    "checkpoint",\n                    "gate_witness",\n                    "checkpoint_refusal",',
        "",
    ),
    ("O51 checkpoint dry run writes", OPS, "if not dry_run and cp:", "if cp:"),
    (
        "O52 checkpoint open operations ignored",
        OPS,
        'raise OperationRefused("checkpoint refuses an open bootstrap operation")',
        "pass",
    ),
    ("O53 checkpoint certificate terminal path omitted", OPS, 'entry["checkpoint"] = cp', "pass"),
    (
        "O54 checkpoint verification one node only",
        OPS,
        "return self.both(read)\n\n    def bootstrap_state",
        "return self.read_both(read)[0]\n\n    def bootstrap_state",
    ),
    (
        "O32 gate precedes plan creation",
        OPS,
        'record = self.journal.record(op_id)\n            if state_of(record) in (None, "planned"):',
        'record = self.begin(op_id, params)\n            if state_of(record) in (None, "planned"):',
    ),
    (
        "O33 matching unsigned funding intent ignored",
        OPS,
        '                if any(\n                    message.get("destination")',
        '                if False and any(\n                    message.get("destination")',
    ),
    (
        "O34 signing evidence ignored",
        OPS,
        "or any(line.get(key) is not None for key in signed_fields)",
        "or False",
    ),
    (
        "O35 abandoned history disagreement ignored",
        OPS,
        'if observations[0]["history"] != observations[1]["history"]:',
        "if False:",
    ),
    ("O36 aborted inbound intent ignored", OPS, 'messages.append(decoded["internal"])', "pass"),
    (
        "O37 last absence recheck removed",
        OPS,
        "# Recheck both validators immediately before the terminal append.\n            artifacts = self.signed_artifacts(record, op_id)\n            evidence = self.fund_plan_absence(record, since)",
        "# Recheck both validators immediately before the terminal append.\n            artifacts = self.signed_artifacts(record, op_id)\n            pass",
    ),
    (
        "O38 baseline hides planned transfer",
        OPS,
        '                "history": node.history(record["wallet"], head, None if head else since),\n',
        '                "history": node.history(record["wallet"], self.journal.baseline(record["wallet"]), since),\n',
    ),
    (
        "O39 nonfund plan abandoned",
        OPS,
        '            if state_of(record) != "planned" or not closable:\n',
        "            if False:\n",
    ),
    (
        "O39b owner-fund plan cannot be abandoned",
        OPS,
        'ABANDONABLE_KINDS = ("fund", "owner-fund", "withdraw", "change-validator", "recover-stake")\n',
        'ABANDONABLE_KINDS = ("fund", "withdraw", "change-validator", "recover-stake")\n',
    ),
    (
        "O39c an unexpired signed artifact does not block abandonment",
        OPS,
        '                if not all(now > artifact["valid_until"] for now in times):',
        "                if False:",
    ),
    (
        "O39d the operator copy is exported before the signed journal line",
        EL,
        "        op_id, params, sign, lambda decoded: None, prerequisites, expect, export=export\n",
        "        op_id, params, lambda seqno: (lambda b: (export(b, seqno), b)[1])(sign(seqno)), lambda decoded: None, prerequisites, expect\n",
    ),
    (
        "O40 stale validators accepted for abandonment",
        OPS,
        "if any(now < since for now in chain_times):",
        "if False:",
    ),
    (
        "O41 earlier transfer blocks abandonment",
        OPS,
        'relevant = [tx for tx in history if tx["utime"] >= since]',
        "relevant = history",
    ),
    (
        "DH11 masterchain lookup uses account prefix instead of full shard",
        OPS,
        "if int(wc) == lib.MASTERCHAIN:",
        "if False:",
    ),
    (
        "DH10 block pagination cursor omitted",
        OPS,
        'after = {"after_account": rows[-1]["account"], "after_lt": str(rows[-1]["lt"])}',
        "after = {}",
    ),
    (
        "DH1 busy recipient searched through account history",
        OPS,
        "found = self.read_both(lambda node: node.delivery(destination, message_hash, created_lt))",
        'found = self.read_both(lambda node: next((tx for tx in node.history(destination, None) if tx["in_kind"] == "internal" and tx["in_hash"] == message_hash), None))',
    ),
    (
        "DH2 wrong inbound message accepted",
        OPS,
        'if tx["in_kind"] == "internal" and tx["in_hash"] == message_hash:',
        'if tx["in_kind"] == "internal":',
    ),
    (
        "DH3 transaction page block identity ignored",
        OPS,
        'if page.get("id") != block or type(page.get("incomplete")) is not bool:',
        'if type(page.get("incomplete")) is not bool:',
    ),
    (
        "DH4 header block identity ignored",
        OPS,
        'if header.get("id") != block or int(header["end_lt"]) < cursor:',
        'if int(header["end_lt"]) < cursor:',
    ),
    (
        "DH5 reported transaction hash ignored",
        OPS,
        'b64hash(row["hash"]).hex(),',
        'lib.parse_boc(base64.b64decode(row["data"])).hash().hex(),',
    ),
    (
        "DH6 nonprogressing transaction page accepted",
        OPS,
        "if previous is not None and position <= previous:",
        "if False:",
    ),
    (
        "DH7 inclusive lookup boundary repeated",
        OPS,
        'cursor = int(header["end_lt"]) + 1',
        'cursor = int(header["end_lt"])',
    ),
    (
        "DH8 second validator delivery ignored",
        OPS,
        "if found[0] != found[1]:",
        "if False:",
    ),
    (
        "DH9 delivery block budget bypassed",
        OPS,
        "budget = DELIVERY_BLOCKS if budget is None else budget",
        "budget = DELIVERY_BLOCKS * 10 if budget is None else budget",
    ),
    (
        "ER9 changed current election parameters accepted",
        OPS,
        "if not c.end() or values != expected:",
        "if not c.end():",
    ),
    (
        "ER10 custom profile ignored",
        OPS,
        'ceiling = lib.load_profile(self.profile_path)["elections"].get("stake_order_nanotos")',
        'ceiling = lib.load_profile()["elections"].get("stake_order_nanotos")',
    ),
    (
        "ER11 current time substituted for the message time",
        OPS,
        'or not active - start_before <= tx["utime"] < active - end_before',
        "or not active - start_before <= int(self.clock()) < active - end_before",
    ),
    (
        "ER1 election message classification disabled",
        OPS,
        '        path = self.ceremony / "pools.json"',
        '        return None\n        path = self.ceremony / "pools.json"',
    ),
    (
        "ER2 a message to a different pool accepted",
        OPS,
        'or message["destination"] != matches[0]',
        "or False",
    ),
    (
        "ER3 stake order value ignored",
        OPS,
        '        if not 0 < message["value"] <= ceiling:\n            return None\n\n        genesis',
        "        if False:\n            return None\n\n        genesis",
    ),
    (
        "ER4 additional outbound message ignored",
        OPS,
        'if len(tx["out"]) != 1:',
        'if not tx["out"]:',
    ),
    (
        "ER5 a stake order outside the election window accepted",
        OPS,
        'or not active - start_before <= tx["utime"] < active - end_before',
        "or False",
    ),
    (
        "ER6 current window trusts only first validator",
        OPS,
        "elected_for, start_before, end_before, _held = self.both(window)",
        "elected_for, start_before, end_before, _held = window(self.nodes[0])",
    ),
    (
        "ER7 current profile substituted for genesis",
        OPS,
        'expected = tuple(genesis["election_params"][name] for name in lib.ELECTION_PARAM_NAMES)',
        'expected = tuple(lib.load_profile(self.profile_path)["genesis"]["election_params"][name] for name in lib.ELECTION_PARAM_NAMES)',
    ),
    (
        "ER8 unknown message opcode treated as new stake",
        OPS,
        "if opcode not in kinds:\n                return None",
        "if opcode not in kinds:\n                opcode = 0x4E73744B",
    ),
    (
        "ET1 recover-stake classification removed",
        OPS,
        '                0x47657424: ("recover-stake", 200_000_000),',
        "",
    ),
    (
        "ET2 update-validator-set classification removed",
        OPS,
        '                0x06: ("update-validator-set", 200_000_000),',
        "",
    ),
    (
        "ET3 validator-deposit classification removed",
        OPS,
        '                0x04: ("validator-deposit", 10_000_000_000),',
        "",
    ),
    (
        "ET4 process-withdraw-requests classification removed",
        OPS,
        '                0x02: ("process-withdraw-requests", 200_000_000),',
        "",
    ),
    (
        "ET5 maintenance value ceiling ignored",
        OPS,
        'if not b.end() or not 0 < message["value"] <= ceiling:',
        "if not b.end():",
    ),
    (
        "ET6 maintenance trailing fields ignored",
        OPS,
        'if not b.end() or not 0 < message["value"] <= ceiling:',
        'if not 0 < message["value"] <= ceiling:',
    ),
    (
        "ET7 withdraw queue batch bound ignored",
        OPS,
        'if kind == "process-withdraw-requests" and b.bits(8) != 8:',
        'if kind == "process-withdraw-requests" and b.bits(8) < 0:',
    ),
    (
        "ET8 pool message StateInit allowed",
        OPS,
        "if init is not None:\n                return None\n            opcode = b.bits(32)",
        "if False:\n                return None\n            opcode = b.bits(32)",
    ),
    (
        "ET9 query id not decoded",
        OPS,
        "query_id = b.bits(64)\n            # runner.rs",
        "query_id = 0\n            b.bits(64)\n            # runner.rs",
    ),
    (
        "W5 owner artifacts published without the shared ceremony lock",
        EL,
        "    with lib.wallet_records_lock(ceremony):\n        pools = read_pools(ceremony)\n        paths = pool_owner_paths(ceremony, name)\n",
        '    with __import__("contextlib").nullcontext():\n        pools = read_pools(ceremony)\n        paths = pool_owner_paths(ceremony, name)\n',
    ),
    (
        "W1 withdrawal resubmit bypasses the shared preflight",
        EL,
        '                    withdrawal_preflight(\n                        operations,\n                        args.tos_root,\n                        record["destination"],\n                        record["wallet"],\n                        record["requested_nanotos"],\n                    )',
        "                    pass",
    ),
    (
        "W2 initial withdrawal bypasses the shared preflight",
        EL,
        "        withdrawal_preflight(operations, args.tos_root, pool, owner, requested_nanotos)",
        "        pass",
    ),
    (
        "W3 short retained payment settles an explicit request",
        OPS,
        'if requested is not None and payment["value"] < requested:',
        "if False:",
    ),
    (
        "W4 all withdrawals incorrectly require the requested sentinel amount",
        OPS,
        '        requested = record["requested_nanotos"]',
        '        requested = record["requested_nanotos"] or 10**30',
    ),
    (
        "Q1 withdrawal trusts the first election view",
        EL,
        "    election = operations.both(lambda node: Chain(node.url, node.rpc).active_election())\n    if election:",
        "    election = Chain(operations.nodes[0].url, operations.nodes[0].rpc).active_election()\n    if election:",
    ),
    (
        "Q2 network identity cached across decisions",
        OPS,
        "    def check_network(self) -> None:\n        genesis =",
        "    def check_network(self) -> None:\n        if getattr(self, '_network_checked', False):\n            return\n        self._network_checked = True\n        genesis =",
    ),
    (
        "Q3 shared reads omit network revalidation",
        OPS,
        "        self.check_network()\n        return [read(node) for node in self.nodes]",
        "        return [read(node) for node in self.nodes]",
    ),
    (
        "Q4 pool updates omit the shared lock",
        EL,
        "    with lib.wallet_records_lock(ceremony):\n        pools = read_pools(ceremony)\n        entry = dict(pools.get(name, {}))\n",
        '    with __import__("contextlib").nullcontext():\n        pools = read_pools(ceremony)\n        entry = dict(pools.get(name, {}))\n',
    ),
    (
        "O1 gate ignores unexplained activity",
        OPS,
        '            if (\n                leaves(tx, wallet)\n                and tx["hash"] not in explained\n                and self.election_message(wallet, tx) is None\n            ):\n                described',
        "            if False:\n                described",
    ),
    (
        "O2 gate ignores other open operations",
        OPS,
        'if record["id"] != op_id and state_of(record) in ("planned", "signed", "broadcast"):',
        "if False:",
    ),
    (
        "O3 a self-message counts as value leaving",
        OPS,
        'return any(m["destination"] != wallet for m in tx["out"])',
        'return bool(tx["out"])',
    ),
    (
        "O4 validators' histories not compared",
        OPS,
        "        if histories[0] != histories[1]:\n",
        "        if False:\n",
    ),
    ("O5 global id not checked", OPS, 'if decoded["global_id"] != self.global_id:', "if False:"),
    ("O6 seqno not checked", OPS, 'if decoded["seqno"] != seqno:', "if False:"),
    (
        "O7 expiry not checked",
        OPS,
        'if not now < decoded["valid_until"] <= now + ttl + TTL_SKEW:',
        "if False:",
    ),
    (
        "O8 internal message not compared",
        OPS,
        "        if actual != expected:",
        "        if False:",
    ),
    (
        "O9 signing wallet not checked",
        OPS,
        'if decoded["destination"] != params["wallet"]:',
        "if False:",
    ),
    (
        "O10 broadcast before the signed line",
        OPS,
        '            crash_point(op_id, "signed")\n            # A copy of the signed message for the operator (ceremony/sent/) is written\n            # only now, after the signed journal line is durable: a crash before it\n            # leaves no signed bytes outside the journal next to a planned record.\n            if export is not None:\n                export(boc, decoded["seqno"])\n            self.nodes[0].call("sendBoc", boc=base64.b64encode(boc).decode())',
        '            self.nodes[0].call("sendBoc", boc=base64.b64encode(boc).decode())\n            # A copy of the signed message for the operator (ceremony/sent/) is written\n            # only now, after the signed journal line is durable: a crash before it\n            # leaves no signed bytes outside the journal next to a planned record.\n            if export is not None:\n                export(boc, decoded["seqno"])\n            crash_point(op_id, "signed")',
    ),
    (
        "O11 an open operation is sent again",
        OPS,
        '            if state_of(record) in ("signed", "broadcast"):\n                raise OperationRefused(\n                    f"operation {op_id} is open',
        '            if False:\n                raise OperationRefused(\n                    f"operation {op_id} is open',
    ),
    (
        "O12 wallet transaction found without the hash",
        OPS,
        'if tx["in_kind"] == "external" and tx["in_hash"] == record["external_hash"]\n',
        'if tx["in_kind"] == "external"\n',
    ),
    (
        "O13 not exactly the required message accepted",
        OPS,
        'if len(tx["out"]) != 1 or len(wanted) != 1:',
        "if not wanted:",
    ),
    (
        "O14 a bounced credit settles",
        OPS,
        '            if any(m["bounced"] for m in delivery["out"]):\n                return "failed", dict(evidence, form="b", reason="the credit bounced")',
        '            if False:\n                return "failed", dict(evidence, form="b", reason="the credit bounced")',
    ),
    ("O15 destination failure ignored", OPS, "if not took_effect(delivery):", "if False:"),
    ("O16 receipt may bounce", OPS, '            and not receipt["out"]\n', ""),
    (
        "O17 receipt credit not compared",
        OPS,
        '            and receipt["credit"] == payment["value"]\n',
        "",
    ),
    (
        "O18 expiry without margin",
        OPS,
        'if any(t < record["valid_until"] + EXPIRY_MARGIN for t in times):',
        'if any(t < record["valid_until"] for t in times):',
    ),
    (
        "O19 activation may expire",
        OPS,
        'if record["kind"] == "activate-owner" or record["valid_until"] == ACTIVATION_VALID_UNTIL:',
        "if False:",
    ),
    (
        "O20 (d) without identity",
        OPS,
        "if not identity or current is None or list(current) != list(identity):",
        "if False:",
    ),
    (
        "O21 resubmit after the seqno moved",
        OPS,
        '                if self.seqno(wallet) != record["seqno"]:\n                    raise OperationRefused("the wallet\'s seqno moved; the message cannot execute")',
        '                if False:\n                    raise OperationRefused("the wallet\'s seqno moved; the message cannot execute")',
    ),
    (
        "O22 record --settled ignores the hint",
        OPS,
        '            if hint not in (evidence.get("wallet_tx"), evidence.get("destination_tx")):\n                raise OperationRefused(\n',
        "            if False:\n                raise OperationRefused(\n",
    ),
    (
        "O23 record --failed without terminal evidence",
        OPS,
        'if outcome != "failed" or evidence.get("form") != form:',
        "if False:",
    ),
    ("O24 parameters may change", OPS, "        if mismatch:", "        if False:"),
    (
        "O25 a failed id retried",
        OPS,
        '            if state_of(record) == "failed":\n                raise OperationRefused(\n                    f"operation {op_id} failed (',
        '            if False:\n                raise OperationRefused(\n                    f"operation {op_id} failed (',
    ),
    ("O26 torn line accepted", OPS, 'if text and not text.endswith("\\n"):', "if False:"),
    ("O27 no lock", OPS, "fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)", "pass"),
    (
        "O28 a directory fsync syncs nothing",
        OPS,
        "    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)\n    try:\n        os.fsync(fd)\n",
        "    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)\n    try:\n        pass\n",
    ),
    (
        "O29 no dedup",
        OPS,
        "                if tx_hash in seen:\n                    continue\n",
        "",
    ),
    (
        "O30 boundary not required",
        OPS,
        '                if boundary:\n                    raise Unknown(f"{self.url}: {address} boundary {boundary} not in its history")\n',
        "",
    ),
    (
        "O31 network not checked",
        OPS,
        '                raise OperationRefused(f"{node.url} serves another network (zero state)")',
        "                pass",
    ),
    (
        "E1 pool owned by the operator",
        EL,
        "        owner = ensure_pool_owner(args, name, global_id, previous)\n        pool = pool_address(single_nominator_code(args.tos_root), owner, operator)\n",
        "        owner = ensure_pool_owner(args, name, global_id, previous)\n        pool = pool_address(single_nominator_code(args.tos_root), operator, operator)\n",
    ),
    (
        "E2 principal one TOS short",
        EL,
        "            principal,\n            None,\n",
        "            principal - NANO,\n            None,\n",
    ),
    (
        "E3 principal without the pool check",
        EL,
        '        require(f"activate-owner-{name}")\n        verify_pool_both(operations, args.tos_root, pool, owner, operator, validator)\n',
        '        require(f"activate-owner-{name}")\n',
    ),
    (
        "E4 principal without the balance check",
        EL,
        "if balance < principal + ops.FEE_ALLOWANCE_NANOTOS // 10:",
        "if False:",
    ),
    (
        "E5 withdraw without the owner-role check",
        EL,
        "    owner_role_check(operations, tos_root, pool, owner)\n",
        "",
    ),
    (
        "E6 withdraw during an election",
        EL,
        "    if election:\n        raise lib.OpsError(",
        "    if False:\n        raise lib.OpsError(",
    ),
    (
        "E7 --new on an existing id",
        EL,
        'def withdraw_id_record(operations: ops.Operations, args: argparse.Namespace) -> dict | None:\n    record = operations.journal.record(args.id)\n    if args.new and record is not None:\n        raise lib.OpsError(f"operation {args.id} exists; --new needs a new id")',
        'def withdraw_id_record(operations: ops.Operations, args: argparse.Namespace) -> dict | None:\n    record = operations.journal.record(args.id)\n    if False:\n        raise lib.OpsError(f"operation {args.id} exists; --new needs a new id")',
    ),
    (
        "E10 readiness not checked",
        EL,
        '    staking_readiness(operations, host, pool, amounts["stake"])',
        "    pass",
    ),
    (
        "E13 host pool configuration not compared",
        VHOST,
        '    if entry is not None and (entry.get("address"), entry.get("owner")) != registered:',
        "    if False:",
    ),
    (
        "E15 the node's staking account not compared",
        VHOST,
        '    if bound != pool.split(":")[1]:',
        "    if False:",
    ),
    (
        "E21 a pool short of its first stake is ready",
        EL,
        "    if available < stake_nanotos:",
        "    if False:",
    ),
    (
        "E22 the second unit goes out before election 1 is final",
        EL,
        "        if not first_election_final(state):\n",
        "        if False:\n",
    ),
    (
        "E23 a participant outside the seat registry is not flagged",
        EL,
        '    flagged = [\n        r["pool"] for r in rows if not r["registered"] or r["standby"] or r["seat_below_its_stake"]\n    ] + [entry["pool"] for entry in funded]',
        '    flagged = [r["pool"] for r in rows if r["standby"] or r["seat_below_its_stake"]] + [entry["pool"] for entry in funded]',
    ),
    (
        "E24 the sweep does not wait for the second unit",
        EL,
        'ONBOARDING_STEPS = ("fund-op", "fund-owner", "principal", "fund-second", "principal2")',
        'ONBOARDING_STEPS = ("fund-op", "fund-owner", "principal")',
    ),
    (
        "E25 onboarding funds two stakes up front",
        LIB,
        "    if not unit <= pool_tos < 2 * unit:\n",
        "    if not unit <= pool_tos:\n",
    ),
    (
        "E17 the host's operator wallet not compared with the recorded one",
        EL,
        "    if on_host != operator:",
        "    if False:",
    ),
    (
        "E18 a pool genesis does not name is onboarded",
        EL,
        "\n    if account not in registered:\n",
        "\n    if False:\n",
    ),
    (
        "E19 a recorded pool that does not derive is trusted",
        EL,
        '    if pool != expected:\n        raise lib.OpsError(\n            f"{POOLS_FILE} records',
        '    if False:\n        raise lib.OpsError(\n            f"{POOLS_FILE} records',
    ),
    (
        "E20 a basechain operator wallet accepted for a pool",
        EL,
        '    if not operator.startswith("-1:"):\n        raise lib.OpsError(f"the operator wallet',
        '    if False:\n        raise lib.OpsError(f"the operator wallet',
    ),
    (
        "ER12 stake order algorithm not checked",
        OPS,
        "                if stake <= 0 or algorithm not in lib.PQ_CONSENSUS_LENGTHS:\n                    return None\n",
        "                if stake <= 0:\n                    return None\n",
    ),
    (
        "ER13 stake order trailing data accepted",
        OPS,
        "                    check_consensus_bytes(signature, signature_size)\n                if not b.end():\n                    return None\n",
        "                    check_consensus_bytes(signature, signature_size)\n",
    ),
]


M += [
    (
        "N1 the record read before the lock (the original race)",
        OPS,
        '        with self.journal.lock(wallet):\n            op_id = self.journal.newest(step)\n            record = self.journal.record(op_id)\n            if state_of(record) in (None, "planned"):\n                self.gate(wallet, op_id)\n            if record is None and before_plan:\n                before_plan()\n            params = self.with_plan_head(record, params)\n            record = self.begin(op_id, params)\n',
        '        op_id = self.journal.newest(step)\n        record = self.journal.record(op_id) or self.begin(op_id, params)\n        with self.journal.lock(wallet):\n            if state_of(record) in (None, "planned"):\n                self.gate(wallet, op_id)\n',
    ),
    (
        "N2 watch does not re-read a settled record",
        OPS,
        '                record = self.journal.record(op_id)\n                if state_of(record) == "settled":\n                    return record\n',
        "                record = self.journal.record(op_id)\n",
    ),
    (
        "N3 BOC not checked against the transaction id",
        OPS,
        "        if root.hash().hex() != tx_hash:",
        "        if False:",
    ),
    (
        "N4 transaction not bound to account and lt",
        OPS,
        "        if f\"{address.split(':')[0]}:{account}\" != address or lt != tx_lt:",
        "        if False:",
    ),
    (
        "N5 histories compared by length only",
        OPS,
        "        if histories[0] != histories[1]:",
        "        if len(histories[0]) != len(histories[1]):",
    ),
    (
        "N6 an unretained receipt left pending",
        OPS,
        '            failed = dict(evidence, form="b", reason="the owner did not retain the payment")\n            failed["explains"] = evidence["explains"] + [receipt["hash"]]\n            failed["receipt_out"] = [m["hash"] for m in receipt["out"]]\n            return "failed", failed',
        '            return "pending", dict(evidence, reason="payment emitted, not retained")',
    ),
    (
        "N7 resubmit ignores the wallet identity",
        OPS,
        '                    not record.get("identity")\n                    or current is None\n                    or list(current) != record["identity"]\n',
        "                    False\n",
    ),
    (
        "N8 resubmit judges expiry by the earliest validator",
        OPS,
        '                if any(t >= record["valid_until"] for t in times):',
        '                if min(times) >= record["valid_until"]:',
    ),
    (
        "N9 (c) judged by the latest validator",
        OPS,
        'if any(t < record["valid_until"] + EXPIRY_MARGIN for t in times):',
        'if max(times) < record["valid_until"] + EXPIRY_MARGIN:',
    ),
    (
        "N10 resubmit without the balance check",
        OPS,
        'if self.balance(wallet) < record["value"] + FEE_ALLOWANCE_NANOTOS:',
        "if False:",
    ),
    (
        "N11 activation resubmitted over an initialized account",
        OPS,
        '                if state != "uninitialized":',
        "                if False:",
    ),
    (
        "N12 subwallet not checked",
        OPS,
        'if decoded["subwallet"] != params.get("subwallet"):',
        "if False:",
    ),
    (
        "N13 funding credit not compared",
        OPS,
        'if delivery["credit"] != message["value"] or message["value"] != record["value"]:',
        "if False:",
    ),
    (
        "N14 one write call only (new record)",
        OPS,
        '            count = os.write(fd, data[written:])\n            if count <= 0:\n                raise OperationRefused(f"{tmp}: the journal write',
        '            count = os.write(fd, data[written:]) or len(data)\n            written = len(data) - count\n            if count <= 0:\n                raise OperationRefused(f"{tmp}: the journal write',
    ),
    (
        "N15 a write that made no progress ignored",
        OPS,
        '                raise OperationRefused(f"{path}: the journal write made no progress")',
        "                break",
    ),
    (
        "N16 retry of a non-failed attempt",
        OPS,
        '            if state_of(record) != "failed":',
        "            if False:",
    ),
    ("E16 operator subwallet guessed", EL, "    return data[2]", "    return 0"),
]


M += [
    (
        "R28 directory not fsynced (append)",
        OPS,
        "    fsync_dir(path.parent)\n\n\ndef publish_new",
        "\n\ndef publish_new",
    ),
]


M += [
    (
        "F1 prerequisites read the original attempt",
        EL,
        '        return ops.state_of(journal.record(journal.newest(step))) == "settled"',
        '        return ops.state_of(journal.record(step)) == "settled"',
    ),
    (
        "F2 a new record written in place",
        OPS,
        "        if path.exists():\n            append_line(path, entry)\n        else:\n            publish_new(path, entry)",
        "        append_line(path, entry)",
    ),
    (
        "F3 (d) without the seqno match",
        OPS,
        '            and external_seqno(t) == record["seqno"]\n',
        "",
    ),
    (
        "F4 activation resubmitted without its fee budget",
        OPS,
        "                if self.balance(wallet) < ACTIVATION_FEE_NANOTOS:",
        "                if False:",
    ),
]


M += [
    (
        "N14b one write call only (append)",
        OPS,
        '            count = os.write(fd, data[written:])\n            if count <= 0:\n                raise OperationRefused(f"{path}: the journal write',
        '            count = os.write(fd, data[written:]) or len(data)\n            written = len(data) - count\n            if count <= 0:\n                raise OperationRefused(f"{path}: the journal write',
    ),
    (
        "F2b new record's directory not fsynced",
        OPS,
        "        os.unlink(tmp)\n    fsync_dir(path.parent)\n",
        "        os.unlink(tmp)\n",
    ),
]


M += [
    (
        "F5 (d) matches only single-transfer competitors",
        OPS,
        '        return decode_signed_header(messages.take_ref())["seqno"]',
        '        return decode_external(lib.serialize_boc(messages.take_ref()))["seqno"]',
    ),
]

M += [
    (
        "F6 (d) counts an aborted attempt as the consumer",
        OPS,
        '            and took_effect(t)\n            and external_seqno(t) == record["seqno"]\n',
        '            and t["compute_success"]\n            and external_seqno(t) == record["seqno"]\n',
    ),
    (
        "F7 an aborted run of the message is its wallet transaction",
        OPS,
        "            if took_effect(tx):\n                return tx",
        "            return tx",
    ),
    (
        "F8 compute success alone means the state changed",
        OPS,
        'return bool(tx["compute_success"]) and tx["aborted"] is False',
        'return bool(tx["compute_success"])',
    ),
    (
        "F9 a destination that computed and aborted is accepted",
        OPS,
        "if not took_effect(delivery):",
        'if not delivery["compute_success"]:',
    ),
]

_EXPIRY = (
    "        times = self.utimes()\n"
    '        if any(t < record["valid_until"] + EXPIRY_MARGIN for t in times):\n'
    "            raise OperationRefused(\n"
    "                f\"block times {times} are not all past valid_until {record['valid_until']} + \"\n"
    '                f"{EXPIRY_MARGIN} s; the message can still execute"\n'
    "            )\n"
)
_ABSENCE = (
    "        if self.find_wallet_tx(record) is not None:\n"
    '            raise OperationRefused("the message was accepted; this is not expiry")\n'
    '        if self.seqno(record["wallet"]) != record["seqno"]:\n'
    '            raise OperationRefused("the wallet\'s seqno moved; prove (d) instead")\n'
)

M += [
    ("G1 (c) reads absence before expiry", OPS, _EXPIRY + _ABSENCE, _ABSENCE + _EXPIRY),
    (
        "G2 (d) accepts the message itself from the later scan",
        OPS,
        '            and t["in_hash"] == record["external_hash"]\n'
        "            and took_effect(t)\n"
        "            for t in history\n",
        "            and False\n            for t in history\n",
    ),
    (
        "G3 no last read before a failure record",
        OPS,
        'if form in ("c", "d") and self.find_wallet_tx(record) is not None:',
        "if False:",
    ),
]

M += [
    ("H1 a partly published genesis rerun", CO, "    if leftover:\n", "    if False:\n"),
    (
        "H2 the zero-state AUTH policy checked on the published copy",
        CO,
        "    built = runs[0]\n",
        "    built = ceremony\n    for name in OUTPUTS:\n"
        "        shutil.copyfile(runs[0] / name, ceremony / name)\n",
    ),
    (
        "H3 a record naming no recorded pool accepted",
        CO,
        '        if record["validator_id"] not in staking:',
        "        if False:",
    ),
    (
        "H4 a used ceremony directory accepted",
        CO,
        '    if extra:\n        raise lib.OpsError(\n            f"{path} holds {extra}; only',
        '    if False:\n        raise lib.OpsError(\n            f"{path} holds {extra}; only',
    ),
]


M += [
    (
        "U3 other planned operations ignored",
        OPS,
        'if record["id"] != op_id and state_of(record) in ("planned", "signed", "broadcast"):',
        'if record["id"] != op_id and state_of(record) in ("signed", "broadcast"):',
    ),
    (
        "U4 baseline allowed over a planned operation",
        OPS,
        '                if state_of(record) in ("planned", "signed", "broadcast"):',
        '                if state_of(record) in ("signed", "broadcast"):',
    ),
    # The December 5 plan: the genesis set, the election limits and the weights.
    (
        "P1 a team-only election is not simulated",
        LIB,
        "    if alone is None or len(alone) != team:\n",
        "    if False:\n",
    ),
    (
        "P2 min_total_stake ignored by the simulation",
        LIB,
        "    if total < min_total:\n",
        "    if False:\n",
    ),
    (
        "P3 a stake cut by a max factor is accepted",
        LIB,
        '        if member["true_stake_nanotos"] != member["stake_nanotos"]:\n',
        "        if False:\n",
    ),
    (
        "P4 the profile's bootstrap total is not compared",
        LIB,
        "            if given[key] != plan[key]:\n",
        "            if False:\n",
    ),
    (
        "P5 the manifest loop keeps four records",
        LIB,
        '        (TEMPLATE_MANIFEST_LOOP_LINE, f"  }} {count} times drop"),\n',
        "",
    ),
    (
        "P6 the genesis set is not read back",
        LIB,
        '    actual = [(v["validator_id"], v["key_id"], v["adnl_id"]) for v in found["validators"]]\n',
        "    actual = expected\n",
    ),
    (
        "P7 a team pool is onboarded without its host",
        EL,
        '    if team and not team_operator_run:\n        raise lib.OpsError(\n            f"{name}\'s pool {pool} is in the genesis set: the team pool runs on a team host "',
        '    if False:\n        raise lib.OpsError(\n            f"{name}\'s pool {pool} is in the genesis set: the team pool runs on a team host "',
    ),
    (
        "P8 the sweep accepts a pool no record registers",
        EL,
        "        if account not in registered:\n            raise lib.OpsError(\n",
        "        if False:\n            raise lib.OpsError(\n",
    ),
    (
        "P9 a team pool is onboarded before the ceremony plan is set",
        LIB,
        "        election_plan(profile)\n        factor = max_factor_text(tosctl_max_factor(profile))\n",
        "        factor = max_factor_text(tosctl_max_factor(profile))\n",
    ),
    (
        "P10 a team pool's tosctl is not probed",
        EL,
        '        vh.check_tosctl_max_factor(host, amounts["max_factor"], amounts["stake"] // NANO)\n',
        "        pass\n",
    ),
    (
        "P11 the tosctl probe accepts any read-back",
        VHOST,
        "        accepted = len(found) == 1 and abs(float(found[0][0]) - float(factor)) < 1e-6\n",
        "        accepted = True\n",
    ),
    (
        "P12 a funded pool missing from a set is accepted",
        EL,
        "            if missing:\n",
        "            if False:\n",
    ),
    (
        "P13 a foreign validator in a set is accepted",
        EL,
        "            if foreign:\n",
        "            if False:\n",
    ),
    (
        "P14 a team pool can be excluded",
        EL,
        "            if team:\n                raise lib.OpsError(",
        "            if False:\n                raise lib.OpsError(",
    ),
    (
        "P15 a half-onboarded external is waited for silently",
        EL,
        '            if step_state(name, step) != "settled":\n                op_id = journal.newest(',
        "            if False:\n                op_id = journal.newest(",
    ),
    (
        "P16 an external pool may change tosctl's default factor",
        LIB,
        "    if factor[1] != TOSCTL_DEFAULT_MAX_FACTOR:\n",
        "    if False:\n",
    ),
    (
        "P17 a never-funded external is not reported",
        EL,
        "            not_onboarded.append(name)\n",
        "            pass\n",
    ),
    (
        "P18 a profile of the team-multiple model is accepted",
        LIB,
        "    stale = [key for key in REMOVED_ELECTION_KEYS if key in e]\n    if stale:",
        "    stale = [key for key in REMOVED_ELECTION_KEYS if key in e]\n    if False:",
    ),
    (
        "P19 the stall threshold needs more than two thirds online",
        LIB,
        "        k for k in range(1, len(weights) + 1) if finalizes(sum(weights[-k:]), total)\n",
        "        k for k in range(1, len(weights) + 1) if 3 * sum(weights[-k:]) > 2 * total\n",
    ),
    (
        "P20 more than 20 external validators are planned",
        LIB,
        "    if external > max_external:\n",
        "    if False:\n",
    ),
    (
        "P21 an exclusion without a recorded pool is accepted",
        EL,
        "        if name not in pools:\n",
        "        if False:\n",
    ),
    (
        "P22 ConfigParam 34's total weight is not compared",
        LIB,
        '    if total_weight != sum(v["weight"] for v in validators):\n',
        "    if False:\n",
    ),
    (
        "P23 finality at more than two thirds",
        LIB,
        "    return 3 * weight >= 2 * total\n",
        "    return 3 * weight > 2 * total\n",
    ),
    (
        "P24 a max stake above one credited unit is accepted",
        LIB,
        '    if limits["max_stake_tos"] != unit_cap:\n',
        '    if limits["max_stake_tos"] < unit_cap:\n',
    ),
    (
        "P25 the printed operator command separates the addresses",
        EL,
        '        f"--pool={pool} --owner={owner}" + (" --standby" if standby else "")',
        '        f"--pool {pool} --owner {owner}" + (" --standby" if standby else "")',
    ),
    (
        "P26 a space-separated masterchain address is not joined",
        LIB,
        "            and HYPHEN_ADDRESS.match(argv[i + 1])\n",
        "            and False\n",
    ),
    (
        "P27 the Elector credit is modeled as the order less 1 TOS",
        LIB,
        "    return stake_nanotos + surplus_nanotos\n",
        "    return stake_nanotos - ELECTOR_CONFIRMATION_NANOTOS\n",
    ),
    # The clock discipline: NTP at all times, within 100 ms.
    (
        "C1 an unsynchronised clock passes the clock check",
        W / "scripts/check-host-disk.py",
        '    if facts.get("clock_synced") is not True:\n',
        "    if False:\n",
    ),
    (
        "C2 a clock beyond the offset limit passes the clock check",
        W / "scripts/check-host-disk.py",
        "    elif abs(offset) > max_offset_ms:\n",
        "    elif False:\n",
    ),
    (
        "C3 preflight ignores the clock offset and daemon",
        PREFLIGHT,
        '        facts.get("ntp") == "yes" and disciplined and has_source and close,\n',
        '        facts.get("ntp") == "yes" and has_source,\n',
    ),
    (
        "C4 the watch raises no clock anomaly",
        W / "scripts/watch-nodes.py",
        "            found.extend(self.clock(name, current))\n",
        "",
    ),
    (
        "C5 enable-elections starts on any clock",
        W / "scripts/enable-elections.sh",
        'python3 "$HERE/check-clock.py" \\\n',
        'true "$HERE/check-clock.py" \\\n',
    ),
    # Upgrading a validator host.
    (
        "UP1 upgrade-node stops a node that is behind",
        W / "scripts/upgrade-node.sh",
        '[ "$age" -le "$MAX_HEAD_AGE" ] || die "the node is',
        'true || die "the node is',
    ),
    (
        "UP2 upgrade-node leaves the node down when installing fails",
        W / "scripts/upgrade-node.sh",
        "    STOPPED=1\n",
        "    STOPPED=0\n",
    ),
    (
        "UP3 upgrade-node starts elections on a head that did not rise",
        W / "scripts/upgrade-node.sh",
        '[ "$head" -gt "$before" ]',
        '[ "$head" -ge "$before" ]',
    ),
    (
        "UP7 upgrade-node takes the first head after the start for new blocks",
        W / "scripts/upgrade-node.sh",
        '[ "$head" -gt "$first" ]',
        '[ "$head" -ge "$first" ]',
    ),
    (
        "UP4 upgrade-node counts the custody line of the old process",
        W / "scripts/upgrade-node.sh",
        '! [[ "$now" > "$started" ]]',
        "false",
    ),
    (
        "UP5 upgrade-node ignores a changed validator id",
        W / "scripts/upgrade-node.sh",
        '[ "$custody" != "$old_id" ]',
        "false",
    ),
    (
        "UP6 upgrade-node restarts at any time",
        W / "scripts/upgrade-node.sh",
        '    || die "it is $(date',
        '    || true "it is $(date',
    ),
    (
        "UP8 upgrade-node starts a half-installed version again",
        W / "scripts/upgrade-node.sh",
        'copy_binaries "$SAVED" "$BIN"',
        "true",
    ),
    (
        "UP9 upgrade-node takes a half-installed version for installed",
        W / "scripts/upgrade-node.sh",
        'for name in "${BINARIES[@]}"; do cmp',
        "for name in validator-engine; do cmp",
    ),
    (
        "UP10 upgrade-node allows two swaps at once",
        W / "scripts/upgrade-node.sh",
        "flock -n 9 || die",
        "true || die",
    ),
    (
        "UP11 upgrade-node forgets the record on a rerun",
        W / "scripts/upgrade-node.sh",
        'if [ -f "$STATE" ]',
        "if false",
    ),
    (
        "UP12 upgrade-node accepts an engine that does not run",
        W / "scripts/upgrade-node.sh",
        '"$RELEASE/validator-engine" -V 2>/dev/null | grep -F "$REV" >/dev/null',
        "true",
    ),
    (
        "UP13 upgrade-node misses a unit waiting for its restart",
        W / "scripts/upgrade-node.sh",
        "inactive|failed|unknown) return 1",
        "inactive|failed|unknown|activating) return 1",
    ),
    # Stopping new stakes at the end of a round.
    (
        "DE1 disable-elections accepts a binding that is still enabled",
        W / "scripts/disable-elections.sh",
        '.get("enable") is False else 1)',
        '.get("enable") is not None else 1)',
    ),
    (
        "DE2 disable-elections ignores a task that did not apply the change",
        W / "scripts/disable-elections.sh",
        '  found=$(grep -E "$failure" <<<"$log"',
        '  found=$(grep -E "^$" <<<"$log"',
    ),
    (
        "DE3 disable-elections leaves the running task unrestarted",
        W / "scripts/disable-elections.sh",
        'systemctl restart "$UNIT" || tell',
        'true "$UNIT" || tell',
    ),
    (
        "C6 a validator is activated on any clock",
        INSTALL,
        '    python3 "$HERE/check-clock.py" \\\n',
        '    true "$HERE/check-clock.py" \\\n',
    ),
    (
        "SC1 a schedule needing a third stake per pool is accepted",
        LIB,
        '    if values["stake_held_for"] + values["elections_start_before"] > values["elected_for"]:\n',
        "    if False:\n",
    ),
    (
        "C7 ntpd's system offset keeps its sign",
        W / "scripts/check-host-disk.py",
        "    return round(-value, 3) if value else 0.0\n",
        "    return round(value, 3) if value else 0.0\n",
    ),
    (
        "C8 a peer's last sample stands for the system offset",
        W / "scripts/check-host-disk.py",
        '    system = _output(["ntpq", "-c", "rv 0 offset", NTPQ_HOST], run)\n',
        '    system = "offset=%s" % -float(peers.split("*", 1)[1].split()[8]) if "*" in peers else None\n',
    ),
    (
        "C9 clock_unsynced is not debounced",
        W / "scripts/watch-nodes.py",
        '                found.remove(f"{name}:clock_unsynced")\n',
        "                pass\n",
    ),
    (
        "C10 the boot grace passes at any uptime",
        W / "scripts/check-clock.py",
        "        if up is not None and up < args.boot_grace:\n",
        "        if True:\n",
    ),
]


NETWORK = W.parent / "production/network_check.py"
M += [
    (
        "NC1 foreign zero state accepted",
        NETWORK,
        'if full_id(info["init"]) != expected_zero:',
        "if False:",
    ),
    (
        "NC2 divergent full block ids accepted",
        NETWORK,
        "if len(set(ids.values())) != 1:",
        "if False:",
    ),
    ("NC3 stale heads called healthy", NETWORK, "if newest_age > args.max_age:", "if False:"),
    ("NC4 foreign header global id accepted", NETWORK, "    if foreign:\n", "    if False:\n"),
    (
        "NC5 Elector full-set commitment bypassed",
        NETWORK,
        'matching = [p for p in elector["past"] if p["hash"] == vset["hash"]]',
        'matching = [p for p in elector["past"] if len(p["members"]) == vset["total"]][:1]',
    ),
    (
        "NC6 frozen identities and weights ignored",
        NETWORK,
        'actual == expected, "Config validator members/weights differ from Elector frozen result"',
        'True, "Config validator members/weights differ from Elector frozen result"',
    ),
    (
        "NC7 consensus proof verification bypassed",
        NETWORK,
        "        a, r = json.dumps(anchor).encode(), json.dumps(request).encode()",
        '        return {"status": "verified", "target": request["target"]}\n        a, r = json.dumps(anchor).encode(), json.dumps(request).encode()',
    ),
    (
        "NC8 invalid proof route answer downgraded to equality",
        NETWORK,
        'if exc.code != -32601 or exc.reason != "METHOD_NOT_FOUND":',
        "if False:",
    ),
    (
        "NC9 initial-set commitment ignored",
        NETWORK,
        'require(current["hash"] == initial_hash, "unelected current set differs from initial set")',
        'require(True, "unelected current set differs from initial set")',
    ),
    (
        "NC10 version floor bypassed",
        NETWORK,
        'require(version >= args.min_version, "ConfigParam 8 version below required minimum")',
        'require(True, "ConfigParam 8 version below required minimum")',
    ),
    (
        "NC11 expected AUTH tag bypassed",
        NETWORK,
        'policy["network"] == hash_bytes(args.expected_auth_tag),',
        "True,",
    ),
    (
        "NC12 PQ key id not rederived",
        NETWORK,
        'require(key_id == derived, "validator key id differs from public key")',
        'require(True, "validator key id differs from public key")',
    ),
    (
        "NC13 identical current and previous terms accepted",
        NETWORK,
        'previous["since"] < current["since"] and previous["until"] <= current["since"],',
        "True,",
    ),
    (
        "NC14 authenticated header timestamp ignored",
        NETWORK,
        'require(\n                int(verified["target"]["gen_utime"]) == int(header["gen_utime"]),',
        "require(\n                True,",
    ),
]


M += [
    (
        "NC15 historical lookup uses the wrong time selector",
        NETWORK,
        'unixtime=decode_set(sets[34])["since"] - 1',
        'utime=decode_set(sets[34])["since"] - 1',
    )
]


M += [
    (
        "NC16 mandatory AUTH skipped on an older version",
        NETWORK,
        "or 48 in lib.hashmap_items(sets[9], 32)",
        "or False",
    )
]


M += [
    (
        "NC17 configured Elector locator bypassed",
        NETWORK,
        "elector_addr = elector_address(sets[1])",
        "elector_addr = ELECTOR",
    ),
    (
        "NC18 inconsistent held zero anchors accepted",
        NETWORK,
        'require(anchor["seqno"] != 0 or anchor == zero, "conflicting zero and init anchors")',
        'require(True, "conflicting zero and init anchors")',
    ),
    (
        "NC19 held init block equality ignored",
        NETWORK,
        'full_id(held["id"]) == full_id(identity["anchor"]),',
        "True,",
    ),
    (
        "NC20 retained election accepted instead of active result",
        NETWORK,
        """    matched_ids = [p["election_id"] for p in matching]
    require(
        vset["hash"] == elector["active_hash"],
        f"validator set commitment matches elections {matched_ids}, not Elector active election "
        f"{elector['active_id']} ({elector['active_hash']})",
    )
    matching = [p for p in matching if p["election_id"] == elector["active_id"]]""",
        "",
    ),
    (
        "NC21 active election id ignored",
        NETWORK,
        '    matching = [p for p in matching if p["election_id"] == elector["active_id"]]',
        "",
    ),
    (
        "NC22 retained previous election bypasses historical active binding",
        NETWORK,
        '    raise NetworkError("previous set requires its historical active Elector result")',
        """    record = next(p for p in elector["past"] if p["hash"] == previous["hash"])
    return {"current": compare_elected(current, elector), "previous": compare_elected(
        previous, dict(elector, active_id=record["election_id"], active_hash=record["hash"]))}""",
    ),
    (
        "NC23 initial current set uses only the first proof source",
        NETWORK,
        'verifier, rpc, sources, identity["anchor"], first_id, [34], now(), elector_addr',
        'verifier, rpc, [proof_url], identity["anchor"], first_id, [34], now(), elector_addr',
    ),
    (
        "NC24 historical initial set uses only the first proof source",
        NETWORK,
        '                    sources,\n                    identity["anchor"],',
        '                    [proof_url],\n                    identity["anchor"],',
    ),
    (
        "NC25 proof transport failure prevents source fallback",
        NETWORK,
        '        except OSError as exc:\n            unavailable.append({"url": url, "reason": str(exc)})',
        "        except OSError:\n            raise",
    ),
    (
        "NC26 verification failure retried as a transport failure",
        NETWORK,
        '        except OSError as exc:\n            unavailable.append({"url": url, "reason": str(exc)})',
        '        except (OSError, NetworkError) as exc:\n            unavailable.append({"url": url, "reason": str(exc)})',
    ),
    # Reads at a block a node has not applied yet: bounded retry, narrow classification.
    (
        "NA1 not-applied retry without a bound",
        LIB,
        "                if remaining <= 0:\n                    raise",
        "                if False:\n                    raise",
    ),
    (
        "NA2 not-applied retry bound multiplied",
        LIB,
        "deadline = now() + NOT_APPLIED_RETRY_SECONDS",
        "deadline = now() + 10 * NOT_APPLIED_RETRY_SECONDS",
    ),
    (
        "NA3 not-applied delay never grows",
        LIB,
        "delay = min(delay * 2, NOT_APPLIED_MAX_DELAY)",
        "delay = min(delay, NOT_APPLIED_MAX_DELAY)",
    ),
    (
        "NA4 not-applied read not retried",
        LIB,
        "                if not block_not_applied(exc):\n                    raise",
        "                if True:\n                    raise",
    ),
    (
        "NA5 every node error retried",
        LIB,
        "                if not block_not_applied(exc):\n                    raise",
        "                if False:\n                    raise",
    ),
    (
        "NA6 classification ignores the reason",
        LIB,
        '        and exc.reason == "UPSTREAM_UNAVAILABLE"\n',
        "",
    ),
    ("NA7 classification ignores the retryable flag", LIB, "        and exc.retryable\n", ""),
    (
        "NA8 classification ignores the message",
        LIB,
        "        and NOT_APPLIED_TEXT.search(exc.message) is not None\n",
        "",
    ),
    (
        "NA9 classification ignores error 651",
        LIB,
        r'NOT_APPLIED_TEXT = re.compile(r"\bError : 651 : .*\bis not applied\b", re.DOTALL)',
        r'NOT_APPLIED_TEXT = re.compile(r"\bis not applied\b", re.DOTALL)',
    ),
    (
        "NA10 sendBoc retried",
        LIB,
        "        if method in NEVER_RETRIED_METHODS:\n",
        "        if False:\n",
    ),
    (
        "NA11 a wrapped call wrapped again",
        LIB,
        'if getattr(rpc, "retries_not_applied", False):',
        "if False:",
    ),
    (
        "NA12 operations nodes read without the retry",
        OPS,
        "        self._rpc = lib.retrying_reads(rpc)",
        "        self._rpc = rpc",
    ),
    (
        "NA13 load chain reads without the retry",
        EL,
        "        self._rpc = lib.retrying_reads(rpc)",
        "        self._rpc = rpc",
    ),
    # The load command on a shared endpoint: request budget, read retries, safety
    # window, bounded seqno polls and wallet-transaction scans.
    (
        "LB1 request budget never waits",
        LIB,
        "                if len(sent) < self.requests:",
        "                if True:",
    ),
    (
        "LB2 load calls bypass the budget",
        EL,
        "lib.retrying_transient_reads(lib.budgeted(transport, budget), sleep=sleep",
        "lib.retrying_transient_reads(transport, sleep=sleep",
    ),
    (
        "LB3 load operations off the budget",
        EL,
        "                operations_for(args, global_id, rpc)\n",
        "                operations_for(args, global_id)\n",
    ),
    (
        "LB4 rate limit not retried",
        LIB,
        '        if exc.code == RATE_LIMITED_CODE or exc.reason == "RATE_LIMITED":\n            return True',
        '        if exc.code == RATE_LIMITED_CODE or exc.reason == "RATE_LIMITED":\n            return False',
    ),
    (
        "LB5 non-retryable upstream error retried",
        LIB,
        '        return exc.reason == "UPSTREAM_UNAVAILABLE" and exc.retryable',
        '        return exc.reason == "UPSTREAM_UNAVAILABLE"',
    ),
    (
        "LB6 load broadcast retried",
        LIB,
        "        if method not in NEVER_RETRIED_METHODS:",
        "        if True:",
    ),
    (
        "LB7 transient retry without a bound",
        LIB,
        "                if left <= 0:\n                    raise",
        "                if False:\n                    raise",
    ),
    (
        "LB8 one failed safety read stops",
        EL,
        "        if silent >= self.unanswered_stop():",
        "        if True:",
    ),
    (
        "LB9 a silent node never stops",
        EL,
        "        if silent >= self.unanswered_stop():",
        "        if False:",
    ),
    (
        "LB10 an answer does not reset the window",
        EL,
        '        self.__dict__.setdefault("unanswered_since", {}).pop(key, None)',
        "        pass",
    ),
    (
        "LB11 start check tolerates a failed read",
        EL,
        '                if strict:\n                    return f"{url} did not answer: {exc}"',
        '                if False:\n                    return f"{url} did not answer: {exc}"',
    ),
    (
        "LB12 refill tolerates any read error",
        EL,
        "                    if not lib.transient_read_error(exc):",
        "                    if False:",
    ),
    (
        "LB13 poll interval does not scale",
        EL,
        "    return max(POLL_SECONDS, relayers / SEQNO_POLLS_PER_SECOND)",
        "    return POLL_SECONDS",
    ),
    (
        "LB14 every relayer polled every tick",
        EL,
        '        due = [r for r in busy if now >= r.inflight.get("poll_at", 0)]',
        "        due = busy",
    ),
    (
        "LB15 one getter call per batch",
        EL,
        "            if now < item[2] - VERIFY_FALLBACK_SECONDS:",
        "            if False:",
    ),
    (
        "LB16 wallet scan never pages",
        EL,
        "            if reached or seen is None or len(page) < limit or cursor is None:",
        "            if True:",
    ),
    (
        "LB17 wallet scan reads past the last lt seen",
        EL,
        "                if seen is not None and lt <= seen:",
        "                if False:",
    ),
    (
        "LB18 refused submission counted executed",
        EL,
        '    if compute.get("success") is not True or action.get("success") is not True:',
        "    if False:",
    ),
    (
        "LB19 expired external stays watched",
        EL,
        '            self.unwatch(flight["ids"])\n            self.fail(',
        "            self.fail(",
    ),
    (
        "LB20 budget validated by its average rate",
        LIB,
        "    if demand > LOAD_SHARE_REQUESTS:",
        "    if requests * NODE_PER_IP_WINDOW > LOAD_SHARE_REQUESTS * seconds:",
    ),
    (
        "LB21 window demand counts one burst",
        LIB,
        "    return requests * int(bursts)",
        "    return requests",
    ),
    (
        "LB22 verification pass without a deadline",
        EL,
        '        with lib.read_deadline(pass_end):\n            if getattr(self, "qualification", None):',
        '        if True:\n            if getattr(self, "qualification", None):',
    ),
    (
        "LB23 safety pass without a deadline",
        EL,
        "        with lib.read_deadline(None if strict else self.clock() + SAFETY_PASS_SECONDS):",
        "        with lib.read_deadline(None):",
    ),
    (
        "LB24 relayer poll pass without a deadline",
        EL,
        "            with lib.read_deadline(pass_end):\n                return self.try_seqno(relayer)",
        "            if True:\n                return self.try_seqno(relayer)",
    ),
    (
        "LB25 unanswered window starts at the safety read",
        EL,
        "            since = min(since, failing)",
        "            pass",
    ),
    (
        "LB26 endpoint failures not recorded",
        LIB,
        "            self.since.setdefault(url, self.clock())",
        "            pass",
    ),
    (
        "LB27 read retries outlive the pass deadline",
        LIB,
        "                if cutoff is not None:\n                    deadline = min(deadline, cutoff)",
        "                if False:\n                    deadline = min(deadline, cutoff)",
    ),
    (
        "LB28 reads start after the pass deadline",
        LIB,
        "            if cutoff is not None and now() >= cutoff:",
        "            if False:",
    ),
    (
        "LB29 budget waits past the deadline",
        LIB,
        "            if deadline is not None and now + wait > deadline:",
        "            if False:",
    ),
    (
        "LB30 skipped read counted as a failure",
        EL,
        "        if isinstance(exc, lib.ReadDeadline) and failing is None:",
        "        if False:",
    ),
    (
        "LB31 native collector gets no admission",
        EL,
        "            admit=self.native_admission(),",
        "            admit=None,",
    ),
    (
        "LB32 native history attempt not charged",
        COLLECTOR,
        '                require(self.admit(endpoint, deadline), "capture deadline expired")',
        "                pass",
    ),
    (
        "LB33 native history rate limit not retried",
        COLLECTOR,
        "RETRIED_RPC_CODES = (-32603, -32005)",
        "RETRIED_RPC_CODES = (-32603,)",
    ),
    (
        "LB34 budget admits after the deadline",
        LIB,
        "                if deadline is not None and now >= deadline:",
        "                if False:",
    ),
    (
        "LB35 transport keeps its full timeout",
        LIB,
        "            return rpc(url, method, timeout=wait, **params)",
        "            return rpc(url, method, **params)",
    ),
    (
        "LB36 call sent after the deadline",
        LIB,
        "        if remaining <= 0:\n            raise ReadDeadline",
        "        if False:\n            raise ReadDeadline",
    ),
    (
        "LB37 load transport not deadline bounded",
        EL,
        "    transport = lib.health_tracked(lib.deadline_bounded(rpc, clock), health)",
        "    transport = lib.health_tracked(rpc, health)",
    ),
    (
        "LB38 a skipped retry hides the attempt made",
        LIB,
        "                if last is not None:\n                    raise last from None",
        "                if False:\n                    raise last from None",
    ),
    (
        "LB39 safety reads always in natural order",
        EL,
        "        order = checks if strict else sorted(checks, key=lambda check: tried[check[0]])",
        "        order = checks",
    ),
    (
        "LB40 a failing safety read keeps first place",
        EL,
        "                if not isinstance(exc, lib.ReadDeadline):\n                    tried[name] = self.clock()",
        "                if False:\n                    tried[name] = self.clock()",
    ),
    (
        "LB41 safety observation age unbounded",
        EL,
        "            if unread >= stop:",
        "            if False:",
    ),
    (
        "LB42 verification phases never alternate",
        EL,
        '        self.verify_first = second if skipped else "scan"',
        '        self.verify_first = "scan"',
    ),
    (
        "LB43 a skipped getter read is not reported",
        EL,
        "                except lib.ReadDeadline:\n                    # Not started for the pass deadline: due again next pass.\n"
        "                    untried.append(query_id)\n                    continue\n",
        "",
    ),
    (
        "LB44 an untried qualified id becomes unconfirmed",
        EL,
        "                except lib.ReadDeadline:\n                    untried.append((query, item[2]))\n"
        "                    continue\n",
        "",
    ),
    (
        "LB45 qualified prelude error tolerated",
        EL,
        "                    if not isinstance(exc, lib.ReadDeadline):\n                        return str(exc)",
        "                    if False:\n                        return str(exc)",
    ),
    (
        "LB46 qualified first-source answer not kept",
        EL,
        "                        if query not in first and self.processed(wallet, query):",
        "                        if self.processed(wallet, query):",
    ),
    (
        "LB47 untried qualified ids queued last",
        EL,
        "        checks[:0] = [(now, [query], grace) for query, grace in untried]",
        "        checks.extend([(now, [query], grace) for query, grace in untried])",
    ),
    (
        "LB48 a wait cut by the deadline counted as failed",
        LIB,
        "            if wait < timeout and now() >= cutoff:",
        "            if False:",
    ),
    (
        "LB49 endpoint record counts reads not made",
        LIB,
        "        except ReadDeadline:\n            raise  # not sent, or cut short by its caller's deadline: no outcome\n",
        "",
    ),
    (
        "LB50 qualified fee ignores per-relayer top-ups",
        EL,
        "        topped = sum(latest[address][1] for address in addresses)",
        "        topped = 0",
    ),
    (
        "LB51 qualified id verified without its confirmation",
        EL,
        "                        done = query in first and self.processed_on(",
        "                        done = query in first or self.processed_on(",
    ),
    (
        "FR1 provenance tag and commit ignored",
        FETCH,
        '        if record.get(key) != expected:\n            raise Refused(\n                f"release-provenance.json records {key}',
        '        if False:\n            raise Refused(\n                f"release-provenance.json records {key}',
    ),
    (
        "FR2 artifact build commit ignored",
        FETCH,
        'if entry.get("head_sha") != rev:',
        "if False:",
    ),
    (
        "FR3 file absent from SHA256SUMS accepted",
        FETCH,
        "            if name not in sums:\n                raise Refused(",
        "            if name not in sums:\n                continue\n                raise Refused(",
    ),
    (
        "FR4 SHA256SUMS digest ignored",
        FETCH,
        "if sums[name] != actual[name]:",
        "if False:",
    ),
    (
        "FR5 artifact zip digest ignored",
        FETCH,
        "if actual[archive_name] != recorded:",
        "if False:",
    ),
    (
        "FR6 binary not bound to the artifact zip",
        FETCH,
        "if member != actual[asset]:",
        "if False:",
    ),
    (
        "FR7 existing out overwritten",
        FETCH,
        '    if out.exists() or out.is_symlink():\n        raise Refused(f"{out} already exists',
        '    if False:\n        raise Refused(f"{out} already exists',
    ),
    (
        "FR8 missing asset tolerated",
        FETCH,
        "        if error.code == 404:\n            raise Refused(",
        "        if error.code == 404:\n            return\n            raise Refused(",
    ),
    (
        "FR9 check-release result ignored",
        FETCH,
        '        if result.returncode != 0:\n            raise Refused(f"check-release.sh',
        '        if False:\n            raise Refused(f"check-release.sh',
    ),
    (
        "FR10 malformed SHA256SUMS line accepted",
        FETCH,
        '        if not match:\n            raise Refused(f"SHA256SUMS line',
        '        if not match:\n            continue\n            raise Refused(f"SHA256SUMS line',
    ),
    (
        "FR11 plain http off loopback accepted",
        FETCH,
        'if parsed.scheme == "https" or (parsed.scheme == "http" and loopback):',
        'if parsed.scheme in ("https", "http"):',
    ),
    (
        "FR12 node artifact workflow ignored",
        FETCH,
        'if entry.get("workflow") != NODE_WORKFLOW:',
        "if False:",
    ),
    (
        "FR13 build record not bound to the zip",
        FETCH,
        '        members[build_info] = "BUILD-INFO"\n',
        "",
    ),
    (
        "FR14 build record revision ignored",
        FETCH,
        'if fields.get("tos_revision") != rev:',
        "if False:",
    ),
    (
        "FR15 build record binary digests ignored",
        FETCH,
        "if listed.get(name) != digest:",
        "if False:",
    ),
    (
        "FR16 missing library accepted",
        FETCH,
        "    if missing:\n        libraries = sorted(",
        "    if False:\n        libraries = sorted(",
    ),
    ("FR17 old glibc accepted", FETCH, "if glibc < MIN_GLIBC:", "if False:"),
    (
        "FR18 reported commit ignored",
        FETCH,
        "if not report.reported(ran.stdout, rev):",
        "if False:",
    ),
    (
        "FR19 runtime check skipped",
        FETCH,
        "glibc = check_runnable(stage, binaries, rev)",
        'glibc = "2.39"',
    ),
    (
        "FR20 loader failure ignored",
        FETCH,
        'if loader.returncode != 0 or "not a dynamic executable" in output:',
        "if False:",
    ),
    (
        "FR21 missing package not named",
        FETCH,
        '    "libjemalloc.so.2": "libjemalloc2",\n',
        "",
    ),
    ("FR22 libgsl27 not named", FETCH, '    "libgsl.so.27": "libgsl27",\n', ""),
    ("FR23 libblas3 not named", FETCH, '    "libblas.so.3": "libblas3",\n', ""),
    (
        "FR24 libreadline8t64 not named",
        FETCH,
        '    "libreadline.so.8": "libreadline8t64",\n',
        "",
    ),
    ("FR25 libatomic1 not named", FETCH, '    "libatomic.so.1": "libatomic1",\n', ""),
    (
        "FR26 build record needed lines not compared",
        FETCH,
        "        check_needed(stage, binaries, needed)\n",
        "",
    ),
    ("FR27 needed mismatch accepted", FETCH, "if actual != needed[name]:", "if False:"),
    (
        "FR28 binary without a needed line accepted",
        FETCH,
        "        if name not in needed:\n            raise",
        "        if name not in needed:\n            continue\n            raise",
    ),
    (
        "FR29 a binary's missing libraries dropped",
        FETCH,
        "        if absent:\n",
        "        if False:\n",
    ),
    (
        "FR30 unknown missing library not named",
        FETCH,
        "        if unknown:\n",
        "        if False:\n",
    ),
    ("FR31 missing readelf not named", FETCH, "    if readelf is None:\n", "    if False:\n"),
    (
        "FR32 tosctl asked for its commit with -V",
        FETCH,
        'TOSCTL_COMMIT_REPORT = CommitReport(option="--version",',
        'TOSCTL_COMMIT_REPORT = CommitReport(option="-V",',
    ),
    (
        "FR33 tosctl commit accepted inside a longer line",
        FETCH,
        'text="COMMIT_ID: {rev}", whole_line=True)',
        'text="COMMIT_ID: {rev}", whole_line=False)',
    ),
    (
        "FR34 tosctl not asked for its commit",
        FETCH,
        '    "tosctl": TOSCTL_COMMIT_REPORT,\n',
        "",
    ),
    ("FR35 libssl3t64 not named for libssl", FETCH, '    "libssl.so.3": "libssl3t64",\n', ""),
    (
        "FR36 libssl3t64 not named for libcrypto",
        FETCH,
        '    "libcrypto.so.3": "libssl3t64",\n',
        "",
    ),
    (
        "FR37 tosctl recipe lines not required",
        FETCH,
        "            required_keys=ROLE_REQUIRED_RECIPE_KEYS.get(role, ()),\n",
        "",
    ),
    (
        "FR38 tosctl recipe lines not recorded",
        FETCH,
        '        *TOSCTL_RECIPE_KEYS,\n        "build_os",',
        '        "build_os",',
    ),
    (
        "FR39 a node role needs tosctl",
        FETCH,
        '    "dht": ["dht-server", "generate-random-id"],',
        '    "dht": ["dht-server", "generate-random-id", "tosctl"],',
    ),
    (
        "FR40 tosctl fetch points at install-node.sh",
        FETCH,
        "    if args.role == TOSCTL_ROLE:\n",
        "    if False:\n",
    ),
    (
        "FR41 validator and full node roles need tosctl",
        FETCH,
        '        "tos-pq-consensus-key",\n    ],\n    "fullnode": [',
        '        "tos-pq-consensus-key",\n        "tosctl",\n    ],\n    "fullnode": [',
    ),
    (
        "VH1 validator role on an architecture without a backend",
        FETCH,
        '    if host is None:\n        raise Refused(\n            f"a validator must verify',
        '    if False:\n        raise Refused(\n            f"a validator must verify',
    ),
    (
        "VH2 validator CPU flags not checked",
        FETCH,
        "    if missing:\n        raise Refused(\n            f\"this host's CPU does not show",
        "    if False:\n        raise Refused(\n            f\"this host's CPU does not show",
    ),
    (
        "VH3 validator host check skipped",
        FETCH,
        '    if role == "validator":\n        check_validator_host(arch)\n',
        "",
    ),
    (
        "VH4 arm64 features read from the flags line",
        FETCH,
        'cpuinfo_key="Features",',
        'cpuinfo_key="flags",',
    ),
    (
        "VH5 x86-64 flags read from the Features line",
        FETCH,
        'cpuinfo_key="flags",',
        'cpuinfo_key="Features",',
    ),
    (
        "VH6 the last CPU of cpuinfo decides",
        FETCH,
        "            flags = set(value.split())\n            break\n",
        "            flags = set(value.split())\n",
    ),
    *[
        (
            f"VH{number} validator not asked for {flag}",
            FETCH,
            "cpu_flags=(" + ", ".join(f'"{name}"' for name in flags) + "),",
            "cpu_flags=(" + "".join(f'"{name}", ' for name in flags if name != flag) + "),",
        )
        for number, (flags, flag) in enumerate(
            [
                (flags, flag)
                for flags in (
                    ("sha_ni", "ssse3", "sse4_1", "sse4_2"),
                    ("aes", "pmull", "sha1", "sha2"),
                )
                for flag in flags
            ],
            7,
        )
    ],
    (
        "VB1 validator build backend not checked",
        FETCH,
        '        if role == "validator":\n            check_validator_build(arch, backends)\n',
        "",
    ),
    (
        "VB2 arm64 release without the backend line accepted",
        FETCH,
        "line_required=True,",
        "line_required=False,",
    ),
    (
        "VB3 x86-64 release without the backend line refused",
        FETCH,
        "line_required=False,",
        "line_required=True,",
    ),
    (
        "VB4 build without the backend accepted",
        FETCH,
        "    if not backends[host.backend]:\n",
        "    if False:\n",
    ),
    (
        "VB5 arm64 build judged by the x86-64 switch",
        FETCH,
        '        backend="TOS_SLHDSA_ARMV8_SHA2",\n        line_required=True,',
        '        backend="TOS_SLHDSA_SHA_NI",\n        line_required=True,',
    ),
    (
        "VB6 unknown backend switch accepted",
        FETCH,
        "if switch not in SLHDSA_SWITCHES or switch in backends or state not in",
        "if switch in backends or state not in",
    ),
    (
        "VB7 repeated backend switch accepted",
        FETCH,
        "if switch not in SLHDSA_SWITCHES or switch in backends or state not in",
        "if switch not in SLHDSA_SWITCHES or state not in",
    ),
    (
        "VB8 backend switch value other than ON or OFF accepted",
        FETCH,
        ' or switch in backends or state not in ("ON", "OFF"):',
        " or switch in backends:",
    ),
    (
        "VB9 backend line missing a switch accepted",
        FETCH,
        "        if len(backends) == len(SLHDSA_SWITCHES):\n",
        "        if True:\n",
    ),
    (
        "VB10 second backend line accepted",
        FETCH,
        '            if backends is not None:\n                raise Refused(f"the node build record has two',
        '            if False:\n                raise Refused(f"the node build record has two',
    ),
    (
        "VB11 backend line not recorded in BUILD-INFO",
        FETCH,
        '    "flags",\n    SLHDSA_KEY,\n',
        '    "flags",\n',
    ),
    (
        "IT1 tosctl release not checked",
        INSTALL_TOSCTL,
        'bash "$HERE/check-release.sh" "$RELEASE" "$REV" tosctl || die',
        "true || die",
    ),
    (
        "IT2 linked tosctl accepted",
        INSTALL_TOSCTL,
        '[ ! -L "$RELEASE/tosctl" ] || die',
        "true || die",
    ),
    (
        "IT3 release without a source accepted",
        INSTALL_TOSCTL,
        '[ -n "$TAG" ] || die',
        "true || die",
    ),
    (
        "IT4 release with two sources accepted",
        INSTALL_TOSCTL,
        '[ "$(wc -l <<<"$TAG")" = 1 ] || die',
        "true || die",
    ),
    (
        "IT5 release without a provenance digest accepted",
        INSTALL_TOSCTL,
        '[[ "$PROVENANCE" =~ ^[0-9a-f]{64}$ ]] || die',
        "true || die",
    ),
    (
        "IT6 SHA256SUMS entry of tosctl not read as one digest",
        INSTALL_TOSCTL,
        '[[ "$EXPECTED" =~ ^[0-9a-f]{64}$ ]] || die',
        "true || die",
    ),
    (
        "IT7 staged copy not compared with SHA256SUMS",
        INSTALL_TOSCTL,
        '[ "$ACTUAL" = "$EXPECTED" ] \\\n',
        "true \\\n",
    ),
    (
        "IT8 failed --version accepted",
        INSTALL_TOSCTL,
        '[ "$STATUS" = 0 ] \\\n',
        "true \\\n",
    ),
    (
        "IT9 reported commit ignored",
        INSTALL_TOSCTL,
        'grep -qxF "COMMIT_ID: $REV" <<<"$REPORTED" \\\n',
        "true \\\n",
    ),
    (
        "IT10 reported commit accepted inside a longer line",
        INSTALL_TOSCTL,
        'grep -qxF "COMMIT_ID: $REV"',
        'grep -qF "COMMIT_ID: $REV"',
    ),
    (
        "IT11 test prefix accepted from root",
        INSTALL_TOSCTL,
        'if [ -n "$PREFIX" ] && [ "$(/usr/bin/id -u)" = 0 ]; then die',
        "if false; then die",
    ),
    (
        "IT12 test prefix guard reads the injectable EUID",
        INSTALL_TOSCTL,
        'if [ -n "$PREFIX" ] && [ "$(/usr/bin/id -u)" = 0 ]; then die',
        'if [ -n "$PREFIX" ] && [ "$EUID" = 0 ]; then die',
    ),
    (
        "IT13 unprivileged install accepted",
        INSTALL_TOSCTL,
        '[ "$(id -u)" = 0 ] || die "run as root"',
        'true || die "run as root"',
    ),
    (
        "IT14 installed record without the release source",
        INSTALL_TOSCTL,
        """  awk '$1 != "tos_revision" && $1 != "sha256" && $1 != "installed"' "$INFO"\n""",
        "",
    ),
    (
        "IT15 staged files left behind on a refusal",
        INSTALL_TOSCTL,
        "trap cleanup EXIT\n",
        "trap - EXIT\n",
    ),
    (
        "IT16 pinned revision not validated by the installer",
        INSTALL_TOSCTL,
        '[[ "$REV" =~ ^[0-9a-f]{40}$ ]] || die',
        "true || die",
    ),
    (
        "IT17 missing --release not refused by the installer",
        INSTALL_TOSCTL,
        '[ -n "$RELEASE" ] || die',
        "true || die",
    ),
    (
        "RR1 rpc install role without the services",
        INSTALL,
        "tos-pq-consensus-key \\\n      tos-rpc tos-wallet-index ;;",
        "tos-pq-consensus-key ;;",
    ),
    (
        "RR2 rpc build without tos-wallet-index",
        BUILD,
        "tos-pq-consensus-key tos-rpc tos-wallet-index) ;;",
        "tos-pq-consensus-key tos-rpc) ;;",
    ),
    (
        "RR3 rpc fetch without tos-rpc",
        FETCH,
        '        "tos-pq-consensus-key",\n        "tos-rpc",\n',
        '        "tos-pq-consensus-key",\n',
    ),
    (
        "RR4 preflight ignores running rpc services",
        INSTALL,
        '"${TOS_UNIT_PREFIX}dht"\n  "${TOS_UNIT_PREFIX}wallet-index" "${TOS_UNIT_PREFIX}rpc")\n',
        '"${TOS_UNIT_PREFIX}dht")\n',
    ),
    (
        "RR5 rpc activation skips the binary check",
        INSTALL,
        "  require_role_binaries\n  id tos-rpc >/dev/null 2>&1 || die",
        "  id tos-rpc >/dev/null 2>&1 || die",
    ),
    (
        "RR6 index source database writable",
        INDEX_UNIT,
        "ReadOnlyPaths=/var/lib/tos/fullnode\nReadWritePaths=/var/lib/tos-wallet-index\n",
        "ReadWritePaths=/var/lib/tos-wallet-index /var/lib/tos/fullnode\n",
    ),
    (
        "RR7 index listens on every address",
        INDEX_UNIT,
        "--listen 127.0.0.1:8083",
        "--listen 0.0.0.0:8083",
    ),
    (
        "RR8 index started before the full node",
        INDEX_UNIT,
        "After=network-online.target time-sync.target tos-testnet-fullnode.service\n",
        "After=network-online.target time-sync.target\n",
    ),
    (
        "RR9 public RPC writable by default",
        RPC_UNIT,
        "Environment=TOS_RPC_MODE=--readonly\n",
        "Environment=TOS_RPC_MODE=--submission-address 127.0.0.1:8081\n",
    ),
    (
        "RR10 public RPC listens on every address",
        RPC_UNIT,
        "--listen 127.0.0.1:8080",
        "--listen 0.0.0.0:8080",
    ),
    (
        "RR11 public RPC started before the index",
        RPC_UNIT,
        "tos-testnet-fullnode.service tos-testnet-wallet-index.service\n",
        "tos-testnet-fullnode.service\n",
    ),
    (
        "RR12 public RPC writes the node database",
        RPC_UNIT,
        "InaccessiblePaths=-/var/lib/tos -/var/lib/tos-wallet-index -/var/lib/tos-ctl\n",
        "ReadWritePaths=/var/lib/tos/fullnode\n",
    ),
    # tosctl's master wallet (init-operator.sh, tos-operator.py master-wallet).
    (
        "MW1 a different master wallet is kept",
        OPERATOR,
        '    if current == MASTER_WALLET:\n        return "keep"',
        '    if True:\n        return "keep"',
    ),
    (
        "MW2 an existing master wallet is set again",
        OPERATOR,
        '    if current is None:\n        return "set"',
        '    if True:\n        return "set"',
    ),
    (
        "MW5 the refusal prints the configured record",
        OPERATOR,
        "f\"a different master wallet is configured (fields that differ: {', '.join(differ)}; \"",
        "f\"a different master wallet is configured ({json.dumps(current)}; fields that differ: {', '.join(differ)}; \"",
    ),
    (
        "MW3 init-operator.sh replaces the master wallet",
        W / "scripts/init-operator.sh",
        "--secret-name master-wallet-secret --version V3R2 >/dev/null",
        "--secret-name master-wallet-secret --version V3R2 --force >/dev/null",
    ),
    (
        "MW4 init-operator.sh skips the required check",
        W / "scripts/init-operator.sh",
        'master-wallet --config "$CONFIG_PATH" --require >/dev/null',
        'master-wallet --config "$CONFIG_PATH" >/dev/null',
    ),
    (
        "RR13 rpc liteserver not on loopback",
        OPERATOR,
        'LOOPBACK = "127.0.0.1"',
        'LOOPBACK = "0.0.0.0"',
    ),
    (
        "RR14 rpc liteserver config from the placeholder",
        OPERATOR,
        "    if lib.is_pregenesis(global_config):\n",
        "    if False:\n",
    ),
    (
        "RR15 rpc liteserver key unchecked",
        OPERATOR,
        "    if len(liteserver_pub) != 36 or not liteserver_pub.startswith(",
        "    if False and not liteserver_pub.startswith(",
    ),
    (
        "RR16 retirement keeps the retired index",
        W / "scripts/retire-host.sh",
        "rm -rf --one-file-system /var/lib/tos-ctl /var/lib/tos-wallet-index\n",
        "rm -rf --one-file-system /var/lib/tos-ctl\n",
    ),
    (
        "RR17 preflight running-service guard removed",
        INSTALL,
        '  for unit in "${NODE_UNITS[@]}"; do\n    if systemctl is-active --quiet "$unit"; then die',
        '  for unit in "${NODE_UNITS[@]}"; do\n    if false; then die',
    ),
    (
        "RR18 prepare writes before its preflight",
        INSTALL,
        "  prepare) preflight; prepare ;;",
        "  prepare) prepare; preflight ;;",
    ),
    (
        "RR19 binaries writes before its preflight",
        INSTALL,
        "  binaries) preflight; binaries ;;",
        "  binaries) binaries; preflight ;;",
    ),
    (
        "RR20 preflight ignores a running DHT node",
        INSTALL,
        'NODE_UNITS=("${TOS_UNIT_PREFIX}validator" "${TOS_UNIT_PREFIX}fullnode" "${TOS_UNIT_PREFIX}dht"\n',
        'NODE_UNITS=("${TOS_UNIT_PREFIX}validator" "${TOS_UNIT_PREFIX}fullnode"\n',
    ),
    (
        "RR21 index not part of the full node",
        INDEX_UNIT,
        "PartOf=tos-testnet-fullnode.service\n",
        "",
    ),
    (
        "RR22 public RPC not part of the index",
        RPC_UNIT,
        "PartOf=tos-testnet-wallet-index.service\n",
        "",
    ),
    (
        "RR23 index not started with the full node",
        INDEX_UNIT,
        "WantedBy=tos-testnet-fullnode.service\n",
        "",
    ),
    (
        "RR24 public RPC not started with the index",
        RPC_UNIT,
        "WantedBy=tos-testnet-wallet-index.service\n",
        "",
    ),
    (
        "RR25 index start condition removed",
        INDEX_UNIT,
        "ExecCondition=/bin/systemctl is-active --quiet tos-testnet-fullnode.service\n",
        "",
    ),
    (
        "RR26 public RPC start condition removed",
        RPC_UNIT,
        "ExecCondition=/bin/systemctl is-active --quiet tos-testnet-wallet-index.service\n",
        "",
    ),
    (
        "RR27 index start condition back to ExecStartPre",
        INDEX_UNIT,
        "ExecCondition=/bin/systemctl is-active --quiet tos-testnet-fullnode.service\n",
        "ExecStartPre=/bin/systemctl is-active --quiet tos-testnet-fullnode.service\n",
    ),
    (
        "RR28 public RPC start condition as ExecStartPre",
        RPC_UNIT,
        "ExecCondition=/bin/systemctl is-active --quiet tos-testnet-wallet-index.service\n",
        "ExecStartPre=/bin/systemctl is-active --quiet tos-testnet-wallet-index.service\n",
    ),
    (
        "RR29 guide prepares the rpc role after activating the full node",
        W / "OPERATOR.md",
        "sudo /opt/tos-testnet/scripts/install-node.sh prepare --role rpc\n"
        "sudo /opt/tos-testnet/scripts/install-node.sh activate --role fullnode \\\n"
        "  --global-config <GLOBAL_CONFIG_JSON> --sha256 <PUBLISHED_SHA256> "
        "--genesis <PUBLISHED_GENESIS_DIRECTORY>\n",
        "sudo /opt/tos-testnet/scripts/install-node.sh activate --role fullnode \\\n"
        "  --global-config <GLOBAL_CONFIG_JSON> --sha256 <PUBLISHED_SHA256> "
        "--genesis <PUBLISHED_GENESIS_DIRECTORY>\n"
        "sudo /opt/tos-testnet/scripts/install-node.sh prepare --role rpc\n",
    ),
    (
        "RR30 test prefix accepted from root",
        INSTALL,
        'if [ -n "$PREFIX" ] && [ "$(/usr/bin/id -u)" = 0 ]; then die',
        "if false; then die",
    ),
    (
        "RR31 test prefix guard reads the injectable EUID",
        INSTALL,
        'if [ -n "$PREFIX" ] && [ "$(/usr/bin/id -u)" = 0 ]; then die',
        'if [ -n "$PREFIX" ] && [ "$EUID" = 0 ]; then die',
    ),
]

# Onboarding an operator-run host: the coordinator's chain-only checks
# (onboard --no-host), the operator's host-side script and the local preflight.
M += [
    (
        "NH1 the owner deploys before it reads active",
        EL,
        '        if operations.state(owner) != "active":\n            raise lib.OpsError(f"the pool owner',
        '        if False:\n            raise lib.OpsError(f"the pool owner',
    ),
    (
        "NH2 the owner deploys without keeping the principal",
        EL,
        "        owner_keeps(operations, owner, deploy_nanotos + principal + ops.FEE_ALLOWANCE_NANOTOS // 10)",
        "        pass",
    ),
    (
        "NH3 done without the operator wallet active",
        EL,
        '    if state != "active":\n        raise WaitingForOperator(',
        "    if False:\n        raise WaitingForOperator(",
    ),
    (
        "NH4 done without a stake order's fee money",
        EL,
        '    if balance < floor:\n        raise lib.OpsError(\n            f"the operator wallet',
        '    if False:\n        raise lib.OpsError(\n            f"the operator wallet',
    ),
    (
        "NH5 hand-off before the pool holds its first stake",
        EL,
        '    pool_holds_a_stake(operations, pool, amounts["stake"])\n',
        "",
    ),
    (
        "NH6 an open operator-wallet deployment is ignored",
        EL,
        '    if earlier is not None and earlier.get("kind") != OWNER_DEPLOY_KIND:',
        "    if False:",
    ),
    (
        "OB1 the pool's validator role not compared on the host",
        OPERATOR,
        "    if validator != wallet:",
        "    if False:",
    ),
    (
        "OB2 the pool's owner not compared on the host",
        OPERATOR,
        "    if owner != expected_owner:",
        "    if False:",
    ),
    (
        "OB3 the host configures a pool without the principal",
        OPERATOR,
        "    if not standby and not moved and pool_balance - POOL_STORAGE_NANOTOS < stake:",
        "    if False:",
    ),
    (
        "OB4 elections enabled without the custody check",
        OPERATOR,
        "    vh.check_custody(host, pool)\n",
        "",
    ),
    (
        "OB5 a rerun restarts the election task",
        OPERATOR,
        '    if not created and unit == "active" and vh.elections_enabled(host, name):',
        "    if False:",
    ),
    (
        "OB6 an unfunded operator wallet is activated",
        OPERATOR,
        "        if wallet_balance < ops.ACTIVATION_FEE_NANOTOS:",
        "        if False:",
    ),
    (
        "OB7 the host configures an undeployed pool",
        OPERATOR,
        '    if pool_state != "active":',
        "    if False:",
    ),
    # A moved seat's pool in tosctl: by address alone, and the repair of a host
    # registered with the owner.
    (
        "MV1 onboard --moved registers the pool like a new seat's",
        OPERATOR,
        "    pending = vh.configure_pool(host, name, pool, owner, step, moved=moved)\n",
        "    pending = vh.configure_pool(host, name, pool, owner, step)\n",
    ),
    (
        "MV2 a moved seat's pool is added with its owner",
        VHOST,
        '        by_owner = "" if moved else f" --owner {owner}"\n        host.tosctl(f"config pool add',
        '        by_owner = f" --owner {owner}"\n        host.tosctl(f"config pool add',
    ),
    (
        "MV3 a new seat's pool is added without its owner",
        VHOST,
        '        by_owner = "" if moved else f" --owner {owner}"\n        host.tosctl(f"config pool add',
        '        by_owner = ""\n        host.tosctl(f"config pool add',
    ),
    (
        "MV4 a moved seat's address-only entry is not taken as registered",
        VHOST,
        "    registered = (pool, None) if moved else (pool, owner)",
        "    registered = (pool, owner)",
    ),
    (
        "MV5 a new seat's address-only entry is taken as registered",
        VHOST,
        "    registered = (pool, None) if moved else (pool, owner)",
        "    registered = (pool, None)",
    ),
    (
        "MV6 a moved seat replaces any pool entry",
        VHOST,
        '        if not moved or (entry.get("address"), entry.get("owner")) != (pool, owner):',
        "        if not moved:",
    ),
    (
        "MV7 the repair runs under a running election task",
        VHOST,
        '    if unit not in {"inactive", "failed"}:',
        "    if False:",
    ),
    (
        "MV8 the repair removes a binding that is not idle",
        VHOST,
        '        if binding.get("status", "idle") != "idle":',
        "        if False:",
    ),
    (
        "MV9 the repair removes a binding it did not write",
        VHOST,
        '    if binding is not None:\n        if (binding.get("wallet"), binding.get("pool")) != (f"op-{name}", f"pool-{name}"):',
        "    if binding is not None:\n        if False:",
    ),
    (
        "MV10 a running task with its binding disabled is taken for a working one",
        OPERATOR,
        '    if not created and unit == "active" and vh.elections_enabled(host, name):',
        '    if unit == "active":',
    ),
    (
        "MV14 onboarding ends with elections disabled for the node",
        OPERATOR,
        "    if not vh.elections_enabled(host, name):\n        raise lib.OpsError(",
        "    if False:\n        raise lib.OpsError(",
    ),
    (
        "MV15 any binding counts as enabled",
        VHOST,
        '    return (config.get("bindings", {}).get(name) or {}).get("enable") is True',
        "    return True",
    ),
    (
        "MV11 a refused binding removal is reported as tosctl's bare error",
        VHOST,
        "        except lib.OpsError as exc:\n            raise lib.OpsError(\n"
        '                f"tosctl does not remove the binding',
        "        except ValueError as exc:\n            raise lib.OpsError(\n"
        '                f"tosctl does not remove the binding',
    ),
    (
        "MV12 the repair removes the pool under its binding",
        VHOST,
        '            host.tosctl(f"config bind rm --node {name}")\n',
        "            pass\n",
    ),
    (
        "MV13 the repaired pool is not registered again",
        VHOST,
        "        else:\n            entry = None\n    if entry is None:",
        "    if entry is None:",
    ),
    (
        "PL1 local mode reports untested ingress as passed",
        PREFLIGHT,
        '                "WARN",\n                "provider ingress not tested',
        '                "PASS",\n                "provider ingress not tested',
    ),
    (
        "PL2 local listen ignores a missing sender",
        PREFLIGHT,
        "        missing = [s for s in names if (s, port) not in accepted]",
        "        missing = []",
    ),
    (
        "PL3 local mode runs without root",
        PREFLIGHT,
        '    if os.geteuid() != 0:\n        raise lib.OpsError("run --local as root',
        '    if False:\n        raise lib.OpsError("run --local as root',
    ),
    (
        "SH1 preflight passes a validator without the SHA-256 flags",
        PREFLIGHT,
        "    if missing:\n        flag_result = Result(",
        "    if False:\n        flag_result = Result(",
    ),
    (
        "SH2 preflight accepts any SHA-256 backend",
        PREFLIGHT,
        '        if rc == "0" and backend == need.backend:',
        '        if rc == "0":',
    ),
    (
        "SH3 preflight passes an unbuilt SHA-256 backend",
        PREFLIGHT,
        '            "WARN",\n            f"{NOT_YET_VERIFIABLE}: no built',
        '            "PASS",\n            f"{NOT_YET_VERIFIABLE}: no built',
    ),
    (
        "SH4 preflight reads only the x86-64 cpuinfo line",
        PREFLIGHT,
        "grep -m1 -E '^(flags|Features)[[:space:]]*:' /proc/cpuinfo",
        "grep -m1 -E '^(flags)[[:space:]]*:' /proc/cpuinfo",
    ),
    # Review fixes: settlement of pool deployments, the no-SSH guard, the listener's
    # sources, successors of a failed team-host deployment and the operator's checks.
    (
        "RV1 onboard --no-host calls ssh",
        EL,
        '    step(f"operator wallet {operator}, staking pool {pool} (operator-run host, no access)")\n',
        '    step(f"operator wallet {operator}, staking pool {pool} (operator-run host, no access)")\n'
        '    subprocess.run(["/usr/bin/ssh", "-V"], capture_output=True)\n',
    ),
    (
        "RV2 a read error fails a delivered pool deployment",
        EL,
        '        return "pending", dict(evidence, reason=f"the pool could not be read yet: {exc}")',
        '        return "failed", dict(evidence, form="b", reason=str(exc))',
    ),
    (
        "RV3 a definite pool mismatch stays pending",
        EL,
        '    except PoolMismatch as exc:\n        return "failed", dict(evidence, form="b", reason=str(exc))',
        '    except PoolMismatch as exc:\n        return "pending", dict(evidence, reason=str(exc))',
    ),
    (
        "RV4 wrong pool roles read as a read error",
        EL,
        '        raise PoolMismatch(f"{pool} reports roles',
        '        raise lib.OpsError(f"{pool} reports roles',
    ),
    (
        "RV5 the listener counts loopback probes",
        PREFLIGHT,
        '    if ipaddress.IPv4Address(source).is_loopback:\n        return "sent over loopback"',
        '    if False:\n        return "sent over loopback"',
    ),
    (
        "RV6 the listener counts probes from this host's addresses",
        PREFLIGHT,
        "    if source in local:\n",
        "    if False:\n",
    ),
    (
        "RV7 the listener ignores the named sender address",
        PREFLIGHT,
        "    if expected is not None and source != expected:",
        "    if False:",
    ),
    (
        "RV8 the listener captures on any interface",
        PREFLIGHT,
        "    proc = run(host, capture_command(ports, seconds, interface), seconds + 20)",
        "    proc = run(host, capture_command(ports, seconds), seconds + 20)",
    ),
    (
        "RV9 an unfinished team-host deployment is succeeded",
        EL,
        '        if state != "failed":\n            how = (',
        "        if False:\n            how = (",
    ),
    (
        "RV10 a successor of an attempt that did not fail",
        OPS,
        '            if state_of(record) != "failed" or record.get("kind") not in from_kinds:',
        "            if False:",
    ),
    (
        "RV11 the operator script ends with the election unit inactive",
        OPERATOR,
        '    if unit != "active":\n        raise lib.OpsError(',
        "    if False:\n        raise lib.OpsError(",
    ),
    (
        "RV12 the operator script trusts the pool's code",
        OPERATOR,
        "    if code_hash != pinned_code:",
        "    if False:",
    ),
    (
        "RV13 the coordinator calls the host side verified",
        EL,
        '        "host_binding_and_election_task": "UNVERIFIED",',
        '        "host_binding_and_election_task": "verified",',
    ),
    (
        "RV14 a live pool is deployed again after a failed team-host attempt",
        EL,
        '    if (earlier is None or replaces) and operations.state(pool) == "active":',
        '    if earlier is None and operations.state(pool) == "active":',
    ),
    (
        "RV15 a probe payload counts for another port than its packet's",
        PREFLIGHT,
        "            if destination_port is not None and port != destination_port:",
        "            if False:",
    ),
    # History paging through a validator that loads few transactions per request.
    (
        "HP1 a page the node cannot load in time is not shrunk",
        OPS,
        "                    if size <= 1 or not node_lookup_timeout(exc):",
        "                    if True:",
    ),
    (
        "HP2 any history error shrinks the page",
        OPS,
        "                    if size <= 1 or not node_lookup_timeout(exc):",
        "                    if size <= 1:",
    ),
    (
        "HP3 every page starts at the full size again",
        OPS,
        "        while slots > 0:\n            while True:",
        "        while slots > 0:\n            size = 1 if since is not None else HISTORY_PAGE\n"
        "            while True:",
    ),
    (
        "HP4 the history cap counts requests, not transactions",
        OPS,
        "            slots -= size\n",
        "            slots -= HISTORY_PAGE\n",
    ),
    (
        "HP5 any internal error counts as the node's lookup timeout",
        OPS,
        '        and NODE_LOOKUP_TIMEOUT.search(cause.message or "") is not None\n',
        "",
    ),
    (
        "HP6 the lookup timeout text under another code shrinks the page",
        OPS,
        "        and cause.code == -32603\n        and NODE_LOOKUP_TIMEOUT",
        "        and NODE_LOOKUP_TIMEOUT",
    ),
]

# The network kind: which global id a profile may name, what a mainnet profile
# must hold, and how the genesis script and record follow the kind.
M += [
    (
        "K1 an unknown network kind is taken",
        LIB,
        "    if not isinstance(value, str) or value not in NETWORK_KINDS:\n",
        "    if False:\n",
    ),
    (
        "K2 a mainnet kind takes any global id",
        LIB,
        "        if value != MAINNET_GLOBAL_ID:\n",
        "        if False:\n",
    ),
    (
        "K3 load_profile checks the global id without the kind",
        LIB,
        "    check_global_id(global_id, kind)\n    if kind == KIND_MAINNET:\n",
        "    check_global_id(global_id)\n    if kind == KIND_MAINNET:\n",
    ),
    (
        "K4 the mainnet requirements are not checked on load",
        LIB,
        "    if kind == KIND_MAINNET:\n        # Before the general checks",
        "    if False:\n        # Before the general checks",
    ),
    (
        "K5 a mainnet global id need not be confirmed",
        LIB,
        '    if entry.get("status") != "CONFIRMED":\n        raise OpsError(\n            f"a mainnet profile',
        '    if False:\n        raise OpsError(\n            f"a mainnet profile',
    ),
    (
        "K6 a mainnet profile without a pinned node commit",
        LIB,
        "    if profile_tos_revision(profile) is None:\n",
        "    if False:\n",
    ),
    (
        "K7 a mainnet profile with the shielded pool on",
        LIB,
        '    if features.get("shielded_pool") != SHIELDED_POOL_DISABLED:\n',
        "    if False:\n",
    ),
    (
        "K8 a mainnet profile with energy on",
        LIB,
        '    if features.get("energy") != "disabled":\n        raise OpsError(\n',
        "    if False:\n        raise OpsError(\n",
    ),
    (
        "K9 a mainnet profile with standby pools",
        LIB,
        "    if standby is not None and (standby != 0 or isinstance(standby, bool)):\n",
        "    if False:\n",
    ),
    (
        "K10 a mainnet profile with standby seats allowed",
        LIB,
        "    if cap != 0 or isinstance(cap, bool):\n",
        "    if False:\n",
    ),
    (
        "K11 a mainnet profile of a later campaign",
        LIB,
        "    if epoch != 1 or isinstance(epoch, bool):\n",
        "    if False:\n",
    ),
    (
        "K12 a mainnet profile loaded in a rehearsal environment",
        LIB,
        "    if REHEARSAL_ENV in os.environ:\n",
        "    if False:\n",
    ),
    (
        "K13 the mainnet patch rewrites the global id line",
        LIB,
        "            TEMPLATE_GLOBAL_ID_LINE\n            if is_mainnet\n",
        "            TEMPLATE_GLOBAL_ID_LINE\n            if False\n",
    ),
    (
        "K14 the patch checks the global id without the kind",
        LIB,
        "    check_global_id(global_id, kind)\n    is_mainnet = kind == KIND_MAINNET\n",
        "    check_global_id(global_id)\n    is_mainnet = kind == KIND_MAINNET\n",
    ),
    (
        "K15 the mainnet patch keeps the testnet epoch wording",
        LIB,
        "for TOS mainnet genesis\"'\n            if is_mainnet\n",
        "for TOS mainnet genesis\"'\n            if False\n",
    ),
    (
        "K16 the mainnet patch keeps the testnet tag comment",
        LIB,
        "{'mainnet' if is_mainnet else 'public testnet'}",
        "{'public testnet'}",
    ),
    (
        "K17 the confirmed global id ignores the kind",
        LIB,
        '    return check_global_id(entry.get("value"), network_kind(profile))\n',
        '    return check_global_id(entry.get("value"))\n',
    ),
    (
        "K18 the AUTH tag entry ignores the kind",
        LIB,
        '    global_id = check_global_id(profile.get("global_id", {}).get("value"), network_kind(profile))\n',
        '    global_id = check_global_id(profile.get("global_id", {}).get("value"))\n',
    ),
    (
        "K19 the network check ignores the recorded kind",
        CHECK,
        '    lib.check_global_id(genesis["global_id"], kind)\n',
        '    lib.check_global_id(genesis["global_id"])\n',
    ),
    (
        "K20 the genesis script keeps the testnet name",
        CO,
        "    script_name = lib.genesis_script_name(kind)\n",
        "    script_name = lib.genesis_script_name()\n",
    ),
    (
        "K21 the genesis patches as a testnet whatever the kind",
        CO,
        "            kind=kind,\n",
        "            kind=lib.KIND_TESTNET,\n",
    ),
    ("K22 the genesis record names no kind", CO, '        "kind": kind,\n', ""),
    (
        "K23 a leftover mainnet script is not seen",
        CO,
        "for name in genesis_published(kind) if",
        "for name in genesis_published(lib.KIND_TESTNET) if",
    ),
    (
        "K24 a mainnet genesis claims to have replaced the global id",
        CO,
        '                *([] if kind == lib.KIND_MAINNET else ["global id"]),\n',
        '                "global id",\n',
    ),
    # The names of a host's network: the marker, a host of one kind only, and
    # the tools that belong to a test network.
    (
        "HN1 the shell reader admits an unknown marker key",
        NAMING_SH,
        '      *) naming_die "$marker has the unknown key $key" ;;',
        "      *) : ;;",
    ),
    (
        "HN2 the shell reader trusts a marker others may write",
        NAMING_SH,
        "[ $(( 8#$mode & 8#022 )) -eq 0 ] \\",
        "[ $(( 8#$mode & 8#000 )) -eq 0 ] \\",
    ),
    (
        "HN3 the shell reader trusts a marker of any owner",
        NAMING_SH,
        '  [ "$1" = 0 ] && return 0\n  [ -n "$2" ] && [ "$1" = "$3" ]\n',
        '  [ "$1" = 0 ] && return 0\n  true\n',
    ),
    (
        "HN4 the shell reader admits another kind's unit prefix",
        NAMING_SH,
        '  [ "$unit_prefix" = "$TOS_UNIT_PREFIX" ] \\',
        '  [ -n "$unit_prefix" ] \\',
    ),
    (
        "HN5 the shell reader admits another kind's install root",
        NAMING_SH,
        '  [ "$root" = "$TOS_INSTALL_ROOT" ] \\',
        '  [ -n "$root" ] \\',
    ),
    (
        "HN6 the shell reader takes the last of a repeated key",
        NAMING_SH,
        '    case "$seen" in *" $key "*) naming_die "$marker names $key twice" ;; esac\n',
        "",
    ),
    (
        "HN7 the shell reader follows a marker that is a link",
        NAMING_SH,
        '  if [ ! -f "$marker" ] || [ -L "$marker" ]; then naming_die',
        '  if [ ! -f "$marker" ]; then naming_die',
    ),
    (
        "HN8 the shell reader accepts units of the other kind",
        NAMING_SH,
        '    naming_check_host "$TOS_NETWORK_KIND" "$prefix"\n',
        '    true "$TOS_NETWORK_KIND" "$prefix"\n',
    ),
    (
        "HN9 a mainnet host with a test network install tree is accepted",
        NAMING_SH,
        '    path=$2$NAMING_TESTNET_ROOT\n    if [ -e "$path" ] || [ -L "$path" ]; then',
        "    path=$2$NAMING_TESTNET_ROOT\n    if false; then",
    ),
    (
        "HN10 a mainnet unit on a host marked as a test network host is accepted",
        NAMING_SH,
        '    path=$units/$NAMING_MAINNET_PREFIX$role.service\n    if [ -e "$path" ] || [ -L "$path" ]; then',
        "    path=$units/$NAMING_MAINNET_PREFIX$role.service\n    if false; then",
    ),
    (
        "HN11 a profile of the other kind is accepted",
        NAMING_SH,
        '  [ "$kind" = "$TOS_NETWORK_KIND" ] \\',
        '  [ -n "$kind" ] \\',
    ),
    (
        "HN12 a test network tool runs on a mainnet host",
        NAMING_SH,
        '  [ "$TOS_NETWORK_KIND" != mainnet ] \\',
        "  true \\",
    ),
    (
        "HN20 the Python reader admits an unknown marker key",
        NAMING_PY,
        "        if key not in MARKER_KEYS:",
        "        if False:",
    ),
    (
        "HN21 the Python reader takes the last of a repeated key",
        NAMING_PY,
        "        if key in values:",
        "        if False:",
    ),
    (
        "HN22 the Python reader admits another kind's unit prefix",
        NAMING_PY,
        '    if values["TOS_UNIT_PREFIX"] != base.unit_prefix:',
        "    if False:",
    ),
    (
        "HN23 the Python reader admits another kind's install root",
        NAMING_PY,
        '    if values["TOS_INSTALL_ROOT"] != base.install_root:',
        "    if False:",
    ),
    (
        "HN24 the Python reader trusts a marker others may write",
        NAMING_PY,
        "    if mode & 0o022:",
        "    if False:",
    ),
    (
        "HN25 the Python reader trusts a marker of any owner",
        NAMING_PY,
        "    if owner != 0 and (test_uid is None or owner != test_uid):",
        "    if False:",
    ),
    (
        "HN26 the Python reader follows a marker that is a link",
        NAMING_PY,
        "    if not stat.S_ISREG(mode):",
        "    if False:",
    ),
    (
        "HN27 the Python reader accepts units of the other kind",
        NAMING_PY,
        "    check_host(naming, prefix)\n    return naming\n",
        "    return naming\n",
    ),
    (
        "HN28 a shipped mainnet file may still name a test network",
        NAMING_PY,
        "        if KIND_TESTNET in line.lower() and line not in MAINNET_COMMENTS:",
        "        if False:",
    ),
    (
        "HN29 missing or repeated anchors are accepted",
        NAMING_PY,
        "    if len(anchors) != 1:",
        "    if False:",
    ),
    (
        "HNC any comment may name the test network",
        NAMING_PY,
        "and line not in MAINNET_COMMENTS:",
        'and not line.lstrip().startswith("#"):',
    ),
    (
        "HNF accept another firewall table",
        NAMING_PY,
        '        if anchors[0] != f"table inet {MAINNET.nft_table} {{":',
        "        if False:",
    ),
    (
        "HN30 the host report trusts any marker file",
        W / "scripts/check-host-disk.py",
        "    if not stat.S_ISREG(facts.st_mode) or facts.st_uid != trusted_uid or facts.st_mode & 0o022:",
        "    if False:",
    ),
    (
        "HN31 the host report admits another kind's names",
        W / "scripts/check-host-disk.py",
        '        or (values["TOS_UNIT_PREFIX"], values["TOS_INSTALL_ROOT"]) != KIND_NAMES[kind]\n',
        "",
    ),
    (
        "HN32 the host report reads the test network unit on every host",
        W / "scripts/check-host-disk.py",
        "            args.unit = validator_unit()",
        '            args.unit = "tos-testnet-validator"',
    ),
    (
        "HN40 prepare installs the other kind over a marker",
        INSTALL,
        'if [ -n "$NETWORK" ] && [ "$NETWORK" != "$TOS_NETWORK_KIND" ]; then',
        "if false; then",
    ),
    (
        "HN41 prepare takes another profile than the marker's",
        INSTALL,
        'elif [ -n "$NETWORK_PROFILE" ] && [ "$NETWORK_PROFILE" != "$TOS_PROFILE" ]; then',
        "elif false; then",
    ),
    (
        "HN42 the installer reads a profile of the other kind",
        INSTALL,
        'PROFILE=${TOS_PROFILE_FILE:-$PROFILE}\nnaming_check_profile "$PROFILE"\n',
        "PROFILE=${TOS_PROFILE_FILE:-$PROFILE}\n",
    ),
    (
        "HN43 a mainnet host is activated as a standby",
        INSTALL,
        '  [ "$TOS_NETWORK_KIND" != mainnet ] || die "--standby is refused',
        '  true || die "--standby is refused',
    ),
    (
        "HN44 a mainnet host gets no marker",
        INSTALL,
        '  if [ -n "$WRITE_MARKER" ]; then',
        "  if false; then",
    ),
    (
        "HN45 the resources record names the test network unit on every host",
        LIB,
        "        unit = host_naming.load().validator_unit",
        "        unit = host_naming.TESTNET.validator_unit",
    ),
    (
        "HN46 the tools read their own tree's profile on a mainnet host",
        LIB,
        "    if naming.profile is None:\n        return HERE.parent",
        "    if True:\n        return HERE.parent",
    ),
    (
        "HN50 retire-host wipes a mainnet host",
        W / "scripts/retire-host.sh",
        'naming_refuse_mainnet "retire-host.sh deletes',
        ': "retire-host.sh deletes',
    ),
    (
        "HN58 a loopback rehearsal starts beside a mainnet node",
        W / "scripts/rehearse-loopback.sh",
        'naming_refuse_mainnet "rehearse-loopback.sh starts',
        ': "rehearse-loopback.sh starts',
    ),
    (
        "HN51 the service migration runs on a mainnet host",
        W / "scripts/migrate-nonroot-services.sh",
        'naming_refuse_mainnet "migrate-nonroot-services.sh moves',
        ': "migrate-nonroot-services.sh moves',
    ),
    (
        "HN52 upgrade-node drives the test network validator on every host",
        W / "scripts/upgrade-node.sh",
        "VALIDATOR=${TOS_UNIT_PREFIX}validator.service",
        "VALIDATOR=tos-testnet-validator.service",
    ),
    (
        "HN53 upgrade-node overlooks the other node services of a mainnet host",
        W / "scripts/upgrade-node.sh",
        'OTHER_UNITS=("${TOS_UNIT_PREFIX}fullnode" ',
        'OTHER_UNITS=("tos-testnet-fullnode" ',
    ),
    (
        "HN54 disable-elections restarts the test network task on every host",
        W / "scripts/disable-elections.sh",
        "UNIT=${TOS_UNIT_PREFIX}elections.service",
        "UNIT=tos-testnet-elections.service",
    ),
    (
        "HN55 the host steps use the test network names on every host",
        VHOST,
        '    return getattr(host, "naming", None) or host_naming.TESTNET',
        "    return host_naming.TESTNET",
    ),
    (
        "HN56 remove-old-builds removes the test network tree's copy on every host",
        W / "scripts/remove-old-builds.sh",
        'OLD_TREE=$OPT/$(basename "$TOS_INSTALL_ROOT").old',
        "OLD_TREE=$OPT/tos-testnet.old",
    ),
    (
        "HN57 the coordinator takes a remote host's marker on trust",
        NAMING_PY,
        "        check_marker_stat(int(match.group(1)), int(match.group(2), 16))\n",
        "",
    ),
]

BUNDLE = W / "scripts/tos_bundle.py"

# A seat with an offline owner: every refusal, the rules of its record, and the
# entries that keep such an owner to the team's own pool.
M += [
    (
        "OW1 withdraw runs for an offline owner",
        EL,
        '    if offline_owner_look(args, operations, name, "withdraw", []) == ops.OWNER_KIND_OFFLINE:\n        return offline_withdraw(args, operations)\n',
        '    owner_operation(ceremony, name, "withdraw")\n',
    ),
    (
        "OW2 change-validator runs for an offline owner",
        EL,
        '    kind = offline_owner_look(args, operations, name, "change-validator", [])\n    if kind == ops.OWNER_KIND_OFFLINE:\n        return offline_change_validator(args, operations)\n',
        '    owner_operation(ceremony, name, "change-validator")\n',
    ),
    (
        "OW3 top-up runs for an offline owner",
        EL,
        '    owner_operation(ceremony, name, "top-up")\n',
        "",
    ),
    (
        "OW4 owner-fund of an offline owner takes the path of a key held here",
        EL,
        "    if owner_kind == ops.OWNER_KIND_OFFLINE:\n        return offline_owner_fund(args, operations, global_id, waiting)\n",
        '    owner_operation(ceremony, name, "owner-fund")\n',
    ),
    (
        "OW5 second-unit has no entry gate for an offline owner",
        EL,
        '    owner_kind = offline_owner_look(\n        args, operations, name, "second-unit", [f"{SECOND_PRINCIPAL_STEP}-{name}"]\n    )\n',
        "    owner_kind = seat_owner_kind(Path(args.ceremony), name)\n",
    ),
    (
        "OW6 return-principal runs for an offline owner",
        EL,
        '    kind = offline_owner_look(args, operations, name, "return-principal", [])\n    if kind == ops.OWNER_KIND_OFFLINE:\n        return offline_return_principal(args, operations)\n',
        '    owner_operation(ceremony, name, "return-principal")\n',
    ),
    (
        "OW7 an offline owner's pool outside the team's counts as one to refill",
        EL,
        'kind = owner_operation(ceremony, name, "return-principal")',
        "kind = seat_owner_kind(ceremony, name)",
    ),
    (
        "EX1 a seat's own request that is out keeps it from being counted",
        EL,
        "    if own:\n        return standing.refusal is None and standing.step",
        "    if False:\n        return standing.refusal is None and standing.step",
    ),
    (
        "EX2 money that is not there is recorded as a funding",
        EL,
        "        if balance < needed:\n",
        "        if False:\n",
    ),
    (
        "EX3 another wallet's payment counts as an operation of the owner",
        OW,
        'if r.get("kind") != ops.OWNER_FUNDED_KIND',
        "if True",
    ),
    (
        "EX4 a recorded funding of another amount is taken as this one",
        EL,
        "    step = steps[0]\n    if operations.settled_as(op_id, [owner_funded_plan(owner, value)]) "
        "is not None:\n",
        "    step = steps[0]\n    if ops.state_of(operations.journal.record(op_id)) == \"settled\":\n",
    ),
    (
        "EX5 a payment seen on chain needs no named owner as its wallet",
        OPS,
        '    elif payer == (OWNER_FUNDED_KIND, record["destination"]):\n',
        "    elif payer[0] == OWNER_FUNDED_KIND:\n",
    ),
    (
        "EX6 a new owner key is made on the running main network",
        EL,
        "            refuse_new_main_network_owner_key(ceremony, name, global_id)\n        smartcont",
        "            pass\n        smartcont",
    ),
    (
        "EX7 the validator role moves to a fee wallet that is not active",
        EL,
        "        fee_wallet_is_active(operations, ceremony, taker)\n    state",
        "        pass\n    state",
    ),
    (
        "EX8 an open payment of the bootstrap wallet is passed over",
        EL,
        '    if asked and ops.state_of(record) != "settled":\n',
        "    if False:\n",
    ),
    (
        "EX9 a payment recorded meanwhile is overwritten",
        EL,
        "        seen = operations.journal.record(operations.journal.newest(op_id))\n"
        "        if seen is not None:\n",
        "        seen = None\n        if seen is not None:\n",
    ),
    (
        "EX10 a recovery that cannot go out leaves its plan",
        EL,
        "        before_plan=may_be_signed,\n",
        "",
    ),
    (
        "EX11 a pool that has not joined yet is paid",
        EL,
        "    refuse_unregistered_offline_pool(ceremony, to)\n\n\n",
        "\n\n",
    ),
    (
        "EX12 a key is made under another network's profile",
        EL,
        "    if recorded is not None and recorded != global_id:\n",
        "    if False:\n",
    ),
    (
        "EX13 a standby gets an offline owner in the roster",
        CO,
        "    if standby:\n        raise lib.OpsError(\n            f\"{path}: {', '.join(standby)} is a standby",
        "    if False:\n        raise lib.OpsError(\n            f\"{path}: {', '.join(standby)} is a standby",
    ),
    (
        "EX14 a key whose pool was never recorded becomes an owner after genesis",
        EL,
        '["key"].is_file() or name not in read_pools(ceremony)\n',
        '["key"].is_file()\n',
    ),
    (
        "EX15 a seat with a coordinator's key joins the running main network",
        CO,
        "                and kind != elections.ops.OWNER_KIND_OFFLINE\n",
        "                and False\n",
    ),
    (
        "EX16 a seat that staked in a later election is taken over",
        EL,
        "                if later is not None or exception is not None:\n                    taken",
        "                if exception is not None:\n                    taken",
    ),
    (
        "EX17 a stake in a later election does not give the role back",
        EL,
        "            if pool_staked_after(operations, account, intent) is not None:\n",
        "            if False:\n",
    ),
    (
        "EX18 a stake in the open election counts as recovered",
        EL,
        "        and not open_stake\n",
        "",
    ),
    (
        "EX19 a payment for the second unit may use up the withdrawal reserve",
        EL,
        "            needed += OWNER_MESSAGE_NANOTOS + 2 * (ops.FEE_ALLOWANCE_NANOTOS // 10)\n",
        "            pass\n",
    ),
    (
        "EX20 a vacancy is recorded over another open order of the owner",
        EL,
        "                owner_has_no_other_order(operations.journal, owner)\n",
        "                pass\n",
    ),
    (
        "EX21 a vacancy is cancelled before the role is seen back",
        EL,
        "                if holder != previous:\n",
        "                if False:\n",
    ),
    (
        "EX22 a recovery settles before the Elector's answer is back",
        OPS,
        "        for source, destination in ((pool, ELECTOR), (ELECTOR, pool)):\n",
        "        for source, destination in ((pool, ELECTOR),):\n",
    ),
    (
        "EX23 a seat whose principal was not supplied is vacated",
        EL,
        "        if waits_for_its_principal(\n            operations, ceremony, account, seat_stake, election[\"elect_close\"]\n        ) or",
        "        if",
    ),
    (
        "EX24 a seat whose second unit was not supplied is vacated",
        EL,
        "        ) or waits_for_its_second_unit(args, operations, name, account):\n",
        "        ):\n",
    ),
    (
        "EX25 a refused registration reserves the operator wallet",
        EL,
        "        if owner_key_would_be_new(ceremony, name):\n"
        "            refuse_new_main_network_owner_key(ceremony, name, global_id)\n"
        "        record_fresh_wallets",
        "        record_fresh_wallets",
    ),
    (
        "EX26 another roster's registered owner is given out again",
        CO,
        "        elections.one_owner_wallet_per_seat(pools, node, owner, node)\n",
        "",
    ),
    (
        "EX27 an answer that did not stay in the pool counts as recovered",
        OPS,
        '            or tx["credit"] != message["value"]\n',
        "",
    ),
    (
        "EX28 the Elector's refusal counts as a payout",
        OPS,
        "        if op == ELECTOR_REFUSES:\n",
        "        if False:\n",
    ),
    (
        "EX29 any settled operation of that name is the second unit",
        EL,
        '        if onboarding_state(args, operations, name, SECOND_PRINCIPAL_STEP) == "settled":\n',
        '        if ops.state_of(operations.journal.record(f"{SECOND_PRINCIPAL_STEP}-{name}")) == "settled":\n',
    ),
    (
        "EX30 a payment under way is asked for again",
        EL,
        '                    and record.get("destination") == owner\n',
        "                    and False\n",
    ),
    (
        "EX31 another order is taken for one of the vacancy",
        EL,
        '            and VACANCY_ORDER.match(record["id"])\n            and record.get("order") == VACANCY_ORDERS[VACANCY_ORDER.match(record["id"]).group(1)]\n',
        '            and record["id"].startswith("vacate-")\n',
    ),
    (
        "EX32 a deposit request may outlast the time before the election",
        EL,
        '            ends_before_it_opens(until, upcoming["opens"], left)\n',
        "            pass\n",
    ),
    (
        "EX33 the owner withdraws beside an unfinished recovery",
        EL,
        " and not recovering:\n",
        ":\n",
    ),
    (
        "EX34 an answer of the Elector that is not understood settles",
        OPS,
        "        if op not in (RECOVER_STAKE_OK, ELECTOR_REFUSES):\n",
        "        if False:\n",
    ),
    (
        "EX35 a takeover is handed out before the later elections are read",
        EL,
        "            hand_over=False,\n",
        "",
    ),
    (
        "EX36 the roster gives an offline owner to a seat with a key here",
        CO,
        "        if any(p.exists() for p in paths.values()):\n",
        "        if False:\n",
    ),
    (
        "EX37 a stake that is frozen beyond the election counts as one it had",
        EL,
        '            operations, ceremony, account, seat_stake, election["elect_close"]\n        ) or',
        "            operations, ceremony, account, seat_stake\n        ) or",
    ),
    (
        "EX39 a pool is paid while the registry is missing",
        EL,
        "            if not registry:\n                raise",
        "            if False:\n                raise",
    ),
    (
        "EX40 an owner funding that is not settled counts",
        EL,
        "                    if operations.settled_as(step, plans) is None:\n",
        "                    if operations.settled_as(step, plans) is False:\n",
    ),
    (
        "EX41 a vacancy is recorded without the owner's tool",
        EL,
        "        owner_tool(args, seat)\n        owner_identity_is_current(args, seat)\n",
        "",
    ),
    (
        "EX42 a refused recovery is paid for again",
        EL,
        "                and not recovery_was_refused(operations.journal, name)\n",
        "",
    ),
    (
        "EX43 the roster gives out an owner that another roster gave out",
        CO,
        "        elections.owner_is_reserved_for_no_other(Path(ceremony), node, owner)\n",
        "",
    ),
    (
        "EX44 a seat is registered with an owner that a roster gave to another",
        EL,
        "        owner_is_reserved_for_no_other(ceremony, name, owner)\n",
        "",
    ),
    (
        "EX45 a new deposit is handed out whatever its real deadline",
        OW,
        '            hand_out(entry["deadline"])\n',
        "            pass\n",
    ),
    (
        "EX46 an unsigned deposit is handed out again unchecked",
        OW,
        '                hand_out(generation.line["deadline"])\n',
        "                pass\n",
    ),
    (
        "EX47 a vacated seat keeps its second unit reserved",
        EL,
        "in vacated_validator_ids(Path(args.ceremony)):\n            return 0",
        "in vacated_validator_ids(Path(args.ceremony)):\n            pass",
    ),
    (
        "EX48 a vacancy is recorded before the owner's tool was looked at",
        EL,
        "        owner_tool(args, seat)\n        owner_identity_is_current(args, seat)\n",
        "        owner_tool(args, seat)\n",
    ),
    (
        "EX50 an owner that a roster reserved is paid before its address is derived",
        OPS,
        '            if label.startswith("pool-owner-") and str(identity).startswith("0:"):\n',
        "            if False:\n",
    ),
    (
        "EX51 a takeover is ordered over an exception recorded meanwhile",
        EL,
        "                exception = excused(ceremony, name, intent)\n",
        "                exception = None\n",
    ),
    (
        "EX52 a vacancy completes over an exception recorded meanwhile",
        EL,
        "            if excused(ceremony, name, intent) is not None:\n",
        "            if False:\n",
    ),
    (
        "EX53 a role change or recovery keeps no head of the history",
        OPS,
        '        if params["kind"] not in ("change-validator", "recover-stake"):\n',
        "        if True:\n",
    ),
    (
        "EX54 a recovery is planned on what the Elector held before",
        EL,
        "        due()\n        prerequisites()\n",
        "        prerequisites()\n",
    ),
    (
        "EX55 a roster records owners although a node has none",
        CO,
        '"pool_owner" not in e):\n',
        '"pool_owner" not in e and False):\n',
    ),
    (
        "EX56 a vacancy completes over an exception recorded during its last reads",
        EL,
        "                exempt = excused(ceremony, name, intent) is not None\n                if not exempt:\n                    record = dict(record, state=\"complete\"",
        "                exempt = False\n                if not exempt:\n                    record = dict(record, state=\"complete\"",
    ),
    (
        "EX57 an exception is recorded for a vacancy that is complete",
        EL,
        '        if vacancy.get("state") == "complete" and',
        "        if False and",
    ),
    (
        "EX58 a first unit's request is handed out in an open election",
        EL,
        "        if second or group:\n            joined_seat_may_be_funded(",
        "        return\n        if second or group:\n            joined_seat_may_be_funded(",
    ),
    (
        "EX59 a resumed recovery is signed without anything due",
        EL,
        "        may_be_signed,\n        before_plan",
        "        prerequisites,\n        before_plan",
    ),
    (
        "EX60 a typed transfer pays an owner that a roster reserved",
        EL,
        "    for address, (seat, what) in ops.offline_owner_payees(ceremony).items():\n",
        "    for address, (seat, what) in {}.items():\n",
    ),
    (
        "EX61 a standby is registered with an offline owner",
        CO,
        "    if standby:\n        raise lib.OpsError(\n            f\"{', '.join(standby)} is a standby: only a seat may have an offline owner. Nothing",
        "    if False:\n        raise lib.OpsError(\n            f\"{', '.join(standby)} is a standby: only a seat may have an offline owner. Nothing",
    ),
    (
        "EX62 a recovery that was given up keeps the vacancy waiting",
        EL,
        '        ops.state_of(record) == "failed"\n        and record.get("kind") == "recover-stake"\n',
        '        False\n        and record.get("kind") == "recover-stake"\n',
    ),
    (
        "EX63 a wallet of a recorded earlier epoch is registered",
        EL,
        "        epochs = [*previous, *(recorded_history(ceremony) or [])]\n",
        "        epochs = previous\n",
    ),
    (
        "EX64 the fee wallet is registered as a seat's operator",
        EL,
        "        operator_is_no_wallet_of_ours(ceremony, name, operator)\n",
        "",
    ),
    (
        "EX65 a vacancy lapses over an exception recorded during its last reads",
        EL,
        "                        exempt = excused(ceremony, name, intent) is not None\n",
        "                        exempt = False\n",
    ),
    (
        "EX66 a payout on its way is taken for nothing left",
        EL,
        "        operations.wait_blocks(PAYOUT_ARRIVAL_BLOCKS)\n        holdings",
        "        holdings",
    ),
    (
        "EX67 a recovery is sent again with nothing due",
        EL,
        "                recovery_may_be_sent_again(operations, record)\n",
        "                pass\n",
    ),
    (
        "EX68 a seat is registered with another seat's operator wallet",
        EL,
        'recorded_wallets(ceremony).items() if k != f"op-{name}"]',
        'recorded_wallets(ceremony).items() if not k.startswith("op-")]',
    ),
    (
        "EX69 a takeover is sent again over an exception",
        EL,
        "                takeover_may_be_sent_again(args, operations, record)\n",
        "                pass\n",
    ),
    (
        "EX70 an operator that came by a change of role is registered for another seat",
        EL,
        '        if change["name"] != name:\n            label =',
        "        if False:\n            label =",
    ),
    (
        "EX71 a second unit's request is handed out into an election that is too small",
        EL,
        "        if second or group:\n            joined_seat_may_be_funded(",
        "        if second or group:\n            return\n            joined_seat_may_be_funded(",
    ),
    (
        "EX72 the return of the only validator waits for an election",
        EL,
        "            return  # the only validator, as in joined_seat_may_be_funded\n",
        "            pass\n",
    ),
    (
        "EX73 a lapsed vacancy forgets whose the role was",
        EL,
        '            record["displaced"] = lapsed["displaced"]\n',
        "            pass\n",
    ),
    (
        "EX49 a roster records owners in another network's ceremony",
        CO,
        "                elections.ceremony_is_of_network(\n                    Path(args.ceremony), global_id, \"no pool owner is recorded\"\n                )\n",
        "                pass\n",
    ),
    (
        "OW8 vacate looks after an offline owner's orders of no other kind",
        EL,
        "== ops.OWNER_KIND_OFFLINE\n    )\n    pool, owner, _ = recorded_staking",
        "== ops.OWNER_KIND_COORDINATOR\n    )\n    pool, owner, _ = recorded_staking",
    ),
    (
        "OW9 promote does not check the standby's owner",
        EL,
        "    for seat_name in (name, seat):\n",
        "    for seat_name in (seat,):\n",
    ),
    (
        "OW10 promote does not check the vacated seat's owner",
        EL,
        "    for seat_name in (name, seat):\n",
        "    for seat_name in (name,):\n",
    ),
    (
        "OW11 onboard over SSH has no entry gate for an offline owner",
        EL,
        '    owner_kind = offline_owner_look(\n        args, operations, name, "onboard", [f"deploy-pool-{name}", f"principal-{name}"]\n    )\n',
        "    owner_kind = seat_owner_kind(ceremony, name)\n",
    ),
    (
        "OW12 onboard --no-host has no entry gate for an offline owner",
        EL,
        '    owner_kind = offline_owner_look(\n        args, operations, name, "onboard --no-host", [f"deploy-pool-{name}", f"principal-{name}"]\n    )\n',
        "    owner_kind = seat_owner_kind(ceremony, name)\n",
    ),
    (
        "OW13 an offline owner gets an activation step",
        EL,
        '    owner_operation(ceremony, name, f"activate-owner-{name}")\n',
        "",
    ),
    (
        "OW14 an offline owner funds the load",
        EL,
        '        owner_operation(Path(self.args.ceremony), name, "load funding")\n',
        "",
    ),
    (
        "OW15 an operation outside the enabled table is let through",
        EL,
        "    if operation not in OFFLINE_OWNER_OPERATIONS:\n",
        "    if False:\n",
    ),
    (
        "OW16 the enabled table holds an operation without its path",
        EL,
        '        "vacate",\n    }\n)\n',
        '        "vacate",\n        "promote",\n    }\n)\n',
    ),
    (
        "OW17 the dispatch lets a standby pool have an offline owner",
        EL,
        "    offline_owner_allowed(ceremony, name, pool, operation)\n",
        "",
    ),
    (
        "OW18 an external seat may not have an offline owner",
        EL,
        '    if genesis_staking_account(ceremony, pool) == "standby":\n        raise lib.OpsError(\n            f"{name} has an offline',
        '    if genesis_staking_account(ceremony, pool) != "team":\n        raise lib.OpsError(\n            f"{name} has an offline',
    ),
    (
        "OW19 a pool that is not registered may be paid as an offline owner's",
        EL,
        '    if registering and pool.split(":")[1].lower() not in registered_validator_ids(ceremony):\n',
        '    if pool.split(":")[1].lower() not in registered_validator_ids(ceremony):\n',
    ),
    (
        "OW20 an owner key is made for a seat with an offline owner",
        EL,
        '        coordinator_key_only(ceremony, name, f"an owner key for {name}")\n',
        "",
    ),
    (
        "OW21 the owner-key transfer signs for an offline owner",
        EL,
        '    coordinator_key_only(ceremony, name, f"signing {op_id} with the owner key")\n',
        "",
    ),
    (
        "OW22 the owner-key guard never refuses",
        EL,
        "    if seat_owner_kind(ceremony, name) != ops.OWNER_KIND_COORDINATOR:\n        raise",
        "    if False:\n        raise",
    ),
    (
        "OW23 an unknown owner kind is read as an offline owner",
        EL,
        "    if kind not in ops.OWNER_KINDS:\n",
        "    if False:\n",
    ),
    (
        "OW25 an owner wallet on a coordinator-held owner's record is ignored",
        EL,
        '        if "owner_wallet" in entry:\n',
        "        if False:\n",
    ),
    (
        "OW26 a seat with both kinds of owner files is accepted",
        EL,
        '    if paths["addr"].exists() or paths["init"].exists():\n',
        "    if False:\n",
    ),
    (
        "OW27 an incomplete offline owner record is not refused as one",
        EL,
        '    if not all(entry.get(k) for k in ("owner", "operator", "owner_wallet")):\n',
        "    if False:\n",
    ),
    (
        "OW28 any identity schema is accepted",
        EL,
        '    if identity.get("schema") != OWNER_IDENTITY_SCHEMA:\n',
        "    if False:\n",
    ),
    (
        "OW29 any owner configuration schema is accepted",
        EL,
        'if config.get("schema") != OWNER_CONFIG_SCHEMA or not isinstance(config.get("online"), dict):',
        'if not isinstance(config.get("online"), dict):',
    ),
    (
        "OW30 an owner configuration without its online section is accepted",
        EL,
        'if config.get("schema") != OWNER_CONFIG_SCHEMA or not isinstance(config.get("online"), dict):',
        'if config.get("schema") != OWNER_CONFIG_SCHEMA:',
    ),
    (
        "OW31 an identity outside workchain 0 is not refused as one",
        EL,
        '    if not address.startswith("0:"):\n        raise lib.OpsError(f"the owner wallet',
        '    if False:\n        raise lib.OpsError(f"the owner wallet',
    ),
    (
        "OW32 the identity of another wallet is accepted",
        EL,
        "    if address != owner:\n",
        "    if False:\n",
    ),
    (
        "OW33 an identity with several pools is accepted",
        EL,
        "if not isinstance(pools, list) or len(pools) != 1 or not isinstance(pools[0], dict):",
        "if not isinstance(pools, list) or len(pools) < 1 or not isinstance(pools[0], dict):",
    ),
    (
        "OW34 an identity whose pool is not named as the seat is accepted",
        EL,
        '    if pools[0].get("name") != name:\n',
        "    if False:\n",
    ),
    (
        "OW35 an identity deriving the pool from another operator is accepted",
        EL,
        '    if pools[0].get("initial_operator") != operator:\n',
        "    if False:\n",
    ),
    (
        "OW36 an owner configuration of another network is accepted",
        EL,
        "        if identity.get(key) is None or config.get(key) != identity[key]:\n",
        "        if False:\n",
    ),
    (
        "OW37 an owner wallet of another network is recorded",
        EL,
        '    if global_id is not None and identity["global_id"] != global_id:\n',
        "    if False:\n",
    ),
    (
        "OW38 a linked owner wallet file is read",
        OPS,
        "    if path.is_symlink() or not path.is_file():\n",
        "    if not path.is_file():\n",
    ),
    (
        "OW39 any owner wallet name is a path",
        OPS,
        "    if not isinstance(wallet, str) or not OWNER_WALLET_NAME.match(wallet):\n",
        "    if False:\n",
    ),
    (
        "OW40 one of the two offline owner options is enough",
        EL,
        "    if not (owner_text and wallet):\n",
        "    if False:\n",
    ),
    (
        "OW41 an offline owner outside workchain 0 is not refused as one",
        EL,
        '    if not owner.startswith("0:"):\n        raise lib.OpsError(f"the offline owner',
        '    if False:\n        raise lib.OpsError(f"the offline owner',
    ),
    (
        "OW42 a seat with an owner key is recorded again with an offline owner",
        EL,
        "        if any(path.exists() for path in paths.values()) or (\n            recorded",
        '        if paths["key"].exists() or (\n            recorded',
    ),
    (
        "OW43 a seat with a classic record is recorded again with an offline owner",
        EL,
        '            recorded and "owner_kind" not in recorded\n        ):\n            raise',
        "            False\n        ):\n            raise",
    ),
    (
        "OW44 the record takes a second seat for an owner wallet",
        EL,
        "            one_owner_wallet_per_seat(pools, name, check_raw_address(owner), owner_wallet)\n",
        "",
    ),
    (
        "OW45 two seats may name one owner address",
        EL,
        '        if entry.get("owner") == owner:\n',
        "        if False:\n",
    ),
    (
        "OW46 two seats may name one owner wallet",
        EL,
        '        if entry.get("owner_wallet") == wallet:\n',
        "        if False:\n",
    ),
    (
        "OW47 a record's owner kind and wallet can be changed",
        EL,
        "                if entry and entry.get(key) != value:\n",
        "                if False:\n",
    ),
    (
        "OW48 any owner kind is written to a record",
        EL,
        "            if owner_kind != ops.OWNER_KIND_OFFLINE or owner is None or owner_wallet is None:\n",
        "            if False:\n",
    ),
    (
        "OW49 an owner wallet without its kind is dropped silently",
        EL,
        "        elif owner_wallet is not None:\n",
        "        elif False:\n",
    ),
    (
        "OW50 an offline owner is recorded for a standby pool",
        EL,
        '        offline_owner_allowed(ceremony, name, pool, "recording it", registering=True)\n',
        "",
    ),
    (
        "OW51 the coordinator's signing run takes an offline owner",
        OPS,
        '        self.refuse_offline_owner(f"signing {step} on the coordinator", dict(params, id=step))\n',
        "",
    ),
    (
        "OW52 retry copies an offline owner's attempt",
        OPS,
        '            self.refuse_offline_owner("retry", record)\n',
        "",
    ),
    (
        "OW53 a successor attempt is planned for an offline owner",
        OPS,
        '            self.refuse_offline_owner(f"a new attempt of {step}", dict(params, id=step))\n',
        "",
    ),
    (
        "OW54 record --settled settles an offline owner's record from the chain",
        OPS,
        '            self.refuse_offline_owner("record --settled", self.journal.record(op_id))\n',
        "",
    ),
    (
        "OW55 record --failed closes an offline owner's record",
        OPS,
        '            self.refuse_offline_owner("record --failed", self.journal.record(op_id))\n',
        "",
    ),
    (
        "OW56 record --abandoned closes an offline owner's record",
        OPS,
        '            self.refuse_offline_owner("record --abandoned", record)\n',
        "",
    ),
    (
        "OW57 resubmit sends for an offline owner",
        OPS,
        '            self.refuse_offline_owner("resubmit", self.journal.record(op_id))\n',
        "",
    ),
    (
        "OW58 a baseline is recorded for an offline owner's wallet",
        OPS,
        '            self.refuse_offline_owner("baseline", wallet=wallet)\n',
        "",
    ),
    (
        "OW59 a record is an offline owner's only by its signer",
        OPS,
        "        if wallet not in seats and not by_tool:\n",
        "        if not by_tool:\n",
    ),
    (
        "OW60 a record is an offline owner's only by its wallet",
        OPS,
        "        if wallet not in seats and not by_tool:\n",
        "        if wallet not in seats:\n",
    ),
    (
        "OW61 the manual paths read an unknown owner kind as a coordinator key",
        OPS,
        "        if kind not in OWNER_KINDS:\n",
        "        if False:\n",
    ),
    (
        "OW62 reconcile settles an offline owner's record from the chain",
        OPS,
        '            if record.get("wallet") in offline_owners:\n',
        "            if False:\n",
    ),
    (
        "OW63 reconcile scans an offline owner's history",
        OPS,
        "            if wallet in offline_owners:\n",
        "            if False:\n",
    ),
    (
        "OW64 a bundle names a pool owner of any workchain",
        BUNDLE,
        '    owner = pool_owner_address(owner, "the pool owner")\n',
        "    owner = lib.check_raw_address(owner)\n",
    ),
    (
        "OW65 intake takes a roster owner of any workchain",
        BUNDLE,
        'owner = pool_owner_address(seat["pool_owner"], "the roster\'s pool owner")',
        'owner = lib.check_raw_address(seat["pool_owner"])',
    ),
    (
        "OW66 a role's workchain is read unsigned",
        VHOST,
        "    workchain -= 256 if workchain > 127 else 0\n",
        "",
    ),
    (
        "OW67 reconcile scans the wallet of a record the signing tool made",
        OPS,
        '                offline_owners.setdefault(record.get("wallet"), None)\n',
        "                pass\n",
    ),
    (
        "OW68 a plain pool writes for a seat marked with an offline owner",
        EL,
        '        coordinator_key_only(ceremony, name, f"pool without --quantum-owner for {name}")\n',
        "",
    ),
    (
        "OW69 a plain pool writes for a seat whose owner is reserved elsewhere",
        EL,
        "        owner_reservation_is_this_key(ceremony, name)\n        # Before the first",
        "        # Before the first",
    ),
    (
        "OW70 an owner key is made beside another owner's reservation",
        EL,
        "        owner_reservation_is_this_key(ceremony, name)\n        if owner_key_would",
        "        if owner_key_would",
    ),
    (
        "OW71 the reservation check never refuses",
        EL,
        "    if not held or (derived is not None and lib.wallet_identity(derived) != reserved):\n",
        "    if False:\n",
    ),
    (
        "OW72 a key held here is used whatever owner the seat's reservation names",
        EL,
        "    if not held or (derived is not None and lib.wallet_identity(derived) != reserved):\n",
        "    if not held:\n",
    ),
    (
        "OW79 the derived owner address is not compared with the seat's reservation",
        EL,
        "                owner_reservation_is_this_key(ceremony, name, address_from_file(made[1]))\n",
        "",
    ),
    (
        "OW80 a plain pool does not hold the records lock from its checks to its records",
        EL,
        '    with lib.wallet_records_lock(ceremony):\n        coordinator_key_only(ceremony, name, f"pool without',
        '    if True:\n        coordinator_key_only(ceremony, name, f"pool without',
    ),
    (
        "OW73 the marker is written before the seat's wallets are known to be recordable",
        EL,
        "        wallets_recordable(ceremony, wallets, epochs)\n",
        "",
    ),
    (
        "OW74 a label recorded with another identity passes the wallet check",
        EL,
        "        if existing.get(label, identity) != identity:\n",
        "        if False:\n",
    ),
    (
        "OW75 an offline owner is recorded beside a key file without its address",
        EL,
        "        if any(path.exists() for path in paths.values()) or (\n            recorded",
        '        if paths["addr"].exists() or (\n            recorded',
    ),
    (
        "OW76 the wallets are written before the marker",
        EL,
        "            owner_wallet=wallet,\n        )\n        record_fresh_wallets(ceremony, wallets, previous)\n",
        "            owner_wallet=wallet,\n        ) if record_fresh_wallets(ceremony, wallets, previous) else None\n",
    ),
    (
        "OW77 an offline owner's registration does not hold the records lock",
        EL,
        "    with lib.wallet_records_lock(ceremony):\n        pools = read_pools(ceremony)\n        paths = pool_owner_paths(ceremony, name)\n        recorded =",
        "    if True:\n        pools = read_pools(ceremony)\n        paths = pool_owner_paths(ceremony, name)\n        recorded =",
    ),
    (
        "OW78 a rerun does not write the wallets an interrupted registration left out",
        EL,
        "        record_fresh_wallets(ceremony, wallets, previous)\n        # Last: only",
        "        (recorded or record_fresh_wallets(ceremony, wallets, previous))\n        # Last: only",
    ),
]

# The public files of an offline owner before a genesis: what the manifest step
# admits and records, and what the genesis step compares again.
M += [
    (
        "OM1 a ceremony with owner-wallets/ is refused before the manifest",
        CO,
        '    "secret",\n    OWNER_WALLETS_DIR,\n    # What',
        '    "secret",\n    # What',
    ),
    (
        "OM2 a directory no offline owner's seat names is admitted",
        CO,
        '    if unnamed:\n        raise lib.OpsError(\n            f"{root} holds',
        '    if False:\n        raise lib.OpsError(\n            f"{root} holds',
    ),
    (
        "OM3 a marked seat without its directory is admitted",
        CO,
        "        if directory.is_symlink() or not directory.is_dir():\n",
        "        if directory.is_symlink():\n",
    ),
    (
        "OM4 a linked directory of an offline owner is followed",
        CO,
        "        if directory.is_symlink() or not directory.is_dir():\n",
        "        if not directory.is_dir():\n",
    ),
    (
        "OM5 an offline owner's directory may hold other files than the two",
        CO,
        "        if names != sorted(OWNER_WALLET_FILES) or not plain:\n",
        "        if not plain:\n",
    ),
    (
        "OM6 a linked public file is followed",
        CO,
        "        if names != sorted(OWNER_WALLET_FILES) or not plain:\n",
        "        if names != sorted(OWNER_WALLET_FILES):\n",
    ),
    (
        "OM7 the manifest does not record the offline owners' files",
        CO,
        "    if owner_wallets:\n        # The first output",
        "    if False:\n        # The first output",
    ),
    (
        "OM8 the manifest does not check the public files against the seat",
        CO,
        "        elections.seat_owner(ceremony, seat, profile)\n",
        "",
    ),
    (
        "OM9 the manifest admits an offline owner outside the genesis set",
        CO,
        '        if str(pools[seat].get("pool", "")).split(":")[-1].lower() not in team:\n',
        "        if False:\n",
    ),
    (
        "OM10 the genesis does not compare the offline owners' files again",
        CO,
        "    owner_wallets_unchanged(ceremony)\n",
        "",
    ),
    (
        "OM11 two seats may name one owner wallet",
        CO,
        "        if not isinstance(wallet, str) or not wallet or wallet in wallets:\n",
        "        if not isinstance(wallet, str) or not wallet:\n",
    ),
    (
        "OM12 the genesis compares the seats but not their files",
        CO,
        "    if now != recorded:\n",
        "    if set(now) != set(recorded):\n",
    ),
    (
        "OM13 the owner's address is not part of what the manifest records",
        CO,
        '            "owner": owner,\n            "owner_wallet": wallet,\n',
        '            "owner_wallet": wallet,\n',
    ),
    (
        "OM14 an unknown owner kind passes the manifest",
        CO,
        "        if kind not in (None, OWNER_KIND_COORDINATOR, OWNER_KIND_OFFLINE):\n",
        "        if False:\n",
    ),
    (
        "OM15 a linked owner-wallets directory is followed",
        CO,
        "    if root.is_symlink() or (root.exists() and not root.is_dir()):\n",
        "    if root.exists() and not root.is_dir():\n",
    ),
    (
        "OM16 a public file larger than the owner's tool reads is admitted",
        OPS,
        "    if len(content) > OWNER_FILE_MAX_BYTES:\n",
        "    if False:\n",
    ),
    (
        "OM17 the manifest hashes a public file without the size bound",
        CO,
        '                n: hashlib.sha256(read(directory / n, "the owner wallet file")).hexdigest()\n',
        "                n: lib.sha256_file(directory / n)\n",
    ),
    (
        "OM18 a public file in another encoding than UTF-8 is parsed",
        EL,
        '        text = content.decode("utf-8")\n        if text.startswith("\\ufeff"):\n            raise ValueError("a byte order mark")\n        value = json.loads(text, ',
        "        value = json.loads(content, ",
    ),
    (
        "OM19 a byte order mark before a public file's JSON is skipped",
        EL,
        '        if text.startswith("\\ufeff"):\n            raise ValueError("a byte order mark")\n',
        '        text = text.removeprefix("\\ufeff")\n',
    ),
    (
        "OM20 a key given twice in a public file is read as its last value",
        EL,
        "    if len(set(keys)) != len(keys):\n",
        "    if False:\n",
    ),
    (
        "OM21 NaN and Infinity are read from a public file",
        EL,
        "object_pairs_hook=_one_of_each_key, parse_constant=_no_constant)",
        "object_pairs_hook=_one_of_each_key)",
    ),
    (
        "OM22 half a surrogate pair is read from a public file",
        EL,
        '        value.encode("utf-8")\n    elif isinstance(value, (list, dict)):',
        "        pass\n    elif isinstance(value, (list, dict)):",
    ),
    (
        "OM23 a public file nested deeper than the owner's tool reads is admitted",
        EL,
        "        if depth > OWNER_JSON_MAX_DEPTH:\n",
        "        if False:\n",
    ),
    # The orders of an offline owner through the owner's own tool: the journal, the
    # request generations and the three commands of a person.
    (
        "OO1 a name longer than the tool takes is planned",
        OW,
        "    if not ops.SAFE_ID.match(op_id) or not TOOL_NAME.match(op_id):\n",
        "    if not ops.SAFE_ID.match(op_id):\n",
    ),
    (
        "OO2 a plan with a field it does not know is taken",
        OW,
        "    if unknown or missing:\n",
        "    if missing:\n",
    ),
    (
        "OO3 a plan of another signer is taken",
        OW,
        '    if plan["signer"] != ops.OFFLINE_SIGNER:\n',
        "    if False:\n",
    ),
    (
        "OO4 an order is journaled under another kind",
        OW,
        '    if plan["kind"] != kind:\n',
        "    if False:\n",
    ),
    (
        "OO5 an order with arguments it does not take is planned",
        OW,
        "    if not isinstance(args, dict) or sorted(args) != sorted(names):\n",
        "    if not isinstance(args, dict) or not set(names) <= set(args):\n",
    ),
    (
        "OO6 a zero amount is planned",
        OW,
        "not 0 < amount <= MAX_NANOTOS:",
        "not 0 <= amount <= MAX_NANOTOS:",
    ),
    (
        "OO7 a pool of another name than the seat's is planned",
        OW,
        '        if args["pool"] != plan["name"]:\n',
        "        if False:\n",
    ),
    (
        "OO8 a transfer to the own wallet is planned",
        OW,
        "        if destination == wallet:\n",
        "        if False:\n",
    ),
    (
        "OO9 a transfer that does not pay its destination is planned",
        OW,
        '        if args["to"] != destination or not re.match(',
        "        if not re.match(",
    ),
    (
        "OO10 a request with another order than the plan's is handed over",
        OW,
        '    if request["order"] != expected_order(plan):\n',
        "    if False:\n",
    ),
    (
        "OO11 a request for the rescue key is handed over",
        OW,
        '    if request["terms"]["rescue"]:\n',
        "    if False:\n",
    ),
    (
        "OO12 the tool inherits the vault of this machine",
        OW,
        '("PATH", "HOME", "LANG", "TMPDIR")',
        '("PATH", "HOME", "LANG", "TMPDIR", "VAULT_URL")',
    ),
    (
        "OO13 a submit runs without the expected request",
        OW,
        '        argv += ["--expect-request", expected]\n',
        "        argv += []\n",
    ),
    (
        "OO14 a look sends",
        OW,
        '        if not send:\n            argv.append("--no-broadcast")\n',
        '        if False:\n            argv.append("--no-broadcast")\n',
    ),
    (
        "OO15 a request file is sent as if it were signed",
        OW,
        "        if send and signed is None:\n",
        "        if False:\n",
    ),
    (
        "OO16 the first of several result lines is taken",
        OW,
        "    if len(lines) != 1:\n",
        "    if len(lines) < 1:\n",
    ),
    (
        "OO17 a result of another operation is recorded",
        OW,
        '    if line.get("operation") != op_id:\n',
        "    if False:\n",
    ),
    (
        "OO18 a result of another request is recorded",
        OW,
        '    if line.get("request_hash") != generation.request_hash:\n',
        "    if False:\n",
    ),
    (
        "OO19 a result of another order is recorded",
        OW,
        '    if line.get("order") != order:\n',
        "    if False:\n",
    ),
    (
        "OO20 a result that does not say whether the authority changed is recorded",
        OW,
        "    if changed is not None and not isinstance(changed, bool):\n",
        "    if False:\n",
    ),
    (
        "OO21 a signed run's result without its message is recorded",
        OW,
        "    if (signed and not (isinstance(message, str) and HASH.match(message))) or (\n",
        "    if (False) or (\n",
    ),
    (
        "OO22 a result that disagrees with the exit status is recorded",
        OW,
        '    if (done.returncode == 0) != (result == "confirmed"):\n',
        "    if False:\n",
    ),
    (
        "OO23 the result already is acted on",
        OW,
        "    if result not in RESULTS:\n",
        '    if result not in (*RESULTS, "already"):\n',
    ),
    (
        "OO24 unknown under a changed authority is an ordinary unknown",
        OW,
        '"authority-changed" if changed is True else "unknown"',
        '"unknown"',
    ),
    (
        "OO25 expired under a changed authority closes the generation",
        OW,
        '    if result in ("open", "expired") and changed is True:\n',
        "    if False:\n",
    ),
    (
        "OO26 open from a sending run is taken as a look's",
        OW,
        '    if result == "open" and send:\n',
        "    if False:\n",
    ),
    (
        "OO27 a confirmation without its amounts settles",
        OW,
        "        if not isinstance(value, str) or not AMOUNT.match(value):\n",
        "        if False:\n",
    ),
    (
        "OO28 a confirmation for another amount than planned settles",
        OW,
        '    if requested is not None and line["requested_nanotos"] != str(requested):\n',
        "    if False:\n",
    ),
    (
        "OO29 a confirmed order that is not the planned one is not named",
        OW,
        '        if order != plan["order"]:\n',
        "        if False:\n",
    ),
    (
        "OO30 an open record without its request is acted on",
        OW,
        "        if state in OPEN_STATES and current is None:\n            broken = True\n",
        "        if False:\n            broken = True\n",
    ),
    (
        "OO31 the fence lets a planned operation pass",
        OW,
        'if record["id"] != op_id and record.get("state") not in FINISHED_STATES:',
        'if record["id"] != op_id and record.get("state") not in (*FINISHED_STATES, "planned"):',
    ),
    (
        "OO32 the fence is gone",
        OW,
        'if record["id"] != op_id and record.get("state") not in FINISHED_STATES:',
        "if False:",
    ),
    (
        "OO33 nothing fences a new plan",
        OW,
        "                self.fence(wallet, op_id)\n                if business:\n",
        "                if business:\n",
    ),
    (
        "OO34 nothing fences a new request",
        OW,
        "            self.fence(wallet, op_id)\n            if business and not checked:\n",
        "            if business and not checked:\n",
    ),
    (
        "OO35 a plan is recorded without the business check",
        OW,
        "                if business:\n                    business()\n                checked = True\n",
        "                checked = True\n",
    ),
    (
        "OO36 a request is prepared without the business check",
        OW,
        "            if business and not checked:\n                business()\n",
        "            if False:\n                business()\n",
    ),
    (
        "OO37 a signed order is sent without the business check",
        OW,
        '        if business:\n            business()\n        ops.crash_point(op_id, "send")\n',
        '        ops.crash_point(op_id, "send")\n',
    ),
    (
        "OO38 an operation takes another plan",
        OW,
        '            self.same_plan(view, plan)\n            if view.state == "settled":',
        '            if view.state == "settled":',
    ),
    (
        "OO39 a failed operation is prepared again",
        OW,
        '            if view.state == "failed":\n',
        "            if False:\n",
    ),
    (
        "OO40 a manually closed name is prepared again",
        OW,
        "            if view.state == CLOSED_MANUAL:\n                raise",
        "            if False:\n                raise",
    ),
    (
        "OO41 a request out of sequence is handed to the owner",
        OW,
        "        self.require_signable(op_id, generation)\n        self.require_sequence(wallet, op_id, generation)\n        directory =",
        "        self.require_signable(op_id, generation)\n        directory =",
    ),
    (
        "OO42 a request out of sequence is sent",
        OW,
        "        self.require_signable(op_id, generation)\n        self.require_sequence(wallet, op_id, generation)\n        if business:",
        "        self.require_signable(op_id, generation)\n        if business:",
    ),
    (
        "OO43 a withheld request is handed to the owner",
        OW,
        "        self.require_signable(op_id, generation)\n        self.require_sequence(wallet, op_id, generation)\n        directory =",
        "        self.require_sequence(wallet, op_id, generation)\n        directory =",
    ),
    (
        "OO44 a withheld request is sent",
        OW,
        "        self.require_signable(op_id, generation)\n        self.require_sequence(wallet, op_id, generation)\n        if business:",
        "        self.require_sequence(wallet, op_id, generation)\n        if business:",
    ),
    (
        "OO45 a withheld reason is not recorded",
        OW,
        '        if withheld:\n            entry["withheld"] = withheld\n',
        '        if False:\n            entry["withheld"] = withheld\n',
    ),
    (
        "OO46 another authority at the expected place passes",
        OW,
        'if got != (epoch, nonce) or (authority is not None and line["authority_hash"] != authority):',
        "if got != (epoch, nonce):",
    ),
    (
        "OO47 operations before a recorded position still count",
        OW,
        "            if op_id not in skip\n",
        "            if True\n",
    ),
    (
        "OO48 owner-seen records without a reason",
        OW,
        '        if not reason.strip():\n            raise ops.OperationRefused("owner-seen needs a reason")\n',
        '        if False:\n            raise ops.OperationRefused("owner-seen needs a reason")\n',
    ),
    (
        "OO49 owner-seen records without a person",
        OW,
        '            confirm(\n                f"Record that',
        '            (lambda *a: None)(\n                f"Record that',
    ),
    (
        "OO50 owner-close records without a person",
        OW,
        '            confirm(\n                f"Close {op_id}',
        '            (lambda *a: None)(\n                f"Close {op_id}',
    ),
    (
        "OO51 a confirmation is taken without a terminal",
        OW,
        "    if not (sys.stdin.isatty() and sys.stderr.isatty()):\n",
        "    if False:\n",
    ),
    (
        "OO52 any answer confirms",
        OW,
        "    if answer != expected:\n",
        "    if False:\n",
    ),
    (
        "OO53 a linked signed order is followed",
        OW,
        '        if path.is_symlink() or not path.is_file():\n            raise ops.OperationRefused(f"{path} is not a regular file',
        '        if not path.is_file():\n            raise ops.OperationRefused(f"{path} is not a regular file',
    ),
    (
        "OO54 a request file changed on disk is shown to the tool",
        OW,
        " and path.read_text() == text:",
        ":",
    ),
    (
        "OO55 a pool order found after a stopped run is handed over",
        OW,
        '            if view.plan["order"] in POOL_ORDERS:\n',
        "            if False:\n",
    ),
    (
        "OO56 a request directory left by a stopped run is not adopted",
        OW,
        "        if self.published(directory):\n            # A run stopped",
        "        if False:\n            # A run stopped",
    ),
    (
        "OO57 a prepare that ended in an error is handed over",
        OW,
        '    if done.returncode != 0:\n        return f"the tool ended',
        '    if False:\n        return f"the tool ended',
    ),
    (
        "OO58 a printed request hash other than the file's passes",
        OW,
        '    if said.get("request_hash") != [digest]:\n',
        "    if False:\n",
    ),
    (
        "OO59 a printed deadline other than the file's passes",
        OW,
        '    if said.get("deadline") != [str(deadline)]:\n',
        "    if False:\n",
    ),
    (
        "OO60 a pool the tool computes differently passes",
        OW,
        '        if said.get("pool") != expected:\n',
        "        if False:\n",
    ),
    (
        "OO61 the tool's answer after sending is not kept",
        OW,
        "        if sent:\n            # The message may be out",
        "        if False:\n            # The message may be out",
    ),
    (
        "OO62 nothing is journaled before sending",
        OW,
        '        self.journal.append(\n            op_id,\n            {\n                "state": "broadcast",',
        '        (lambda *a: None)(\n            op_id,\n            {\n                "state": "broadcast",',
    ),
    (
        "OO63 a signed order is sent without one being there",
        OW,
        "        if signed is None:\n            if business and not hand_over:\n                business()\n            if hand_out:\n                hand_out(generation.line[\"deadline\"])\n            self.hand_over(op_id, wallet, generation, tool)\n",
        "        if False:\n            if business and not hand_over:\n                business()\n            if hand_out:\n                hand_out(generation.line[\"deadline\"])\n            self.hand_over(op_id, wallet, generation, tool)\n",
    ),
    (
        "OO64 owner-close takes a record of a key held here",
        OW,
        '            if record.get("signer") != ops.OFFLINE_SIGNER:\n                raise',
        "            if False:\n                raise",
    ),
    (
        "OO65 owner-close takes an operation with no open request",
        OW,
        "            if view.state not in OPEN_STATES:\n                raise",
        "            if False:\n                raise",
    ),
    (
        "OO66 owner-close takes an ordinary unknown",
        OW,
        '            if result.outcome != "authority-changed":\n',
        '            if result.outcome not in ("authority-changed", "unknown"):\n',
    ),
    (
        "OO67 a judgement with evidence of both kinds is recorded",
        OW,
        "    if kind not in forms or sorted(verdict) != sorted(common + forms[kind]):\n",
        "    if kind not in forms:\n",
    ),
    (
        "OO68 a judgement without source, decider or reason is recorded",
        OW,
        "        if not isinstance(verdict[key], str) or not verdict[key].strip():\n",
        "        if False:\n",
    ),
    (
        "OO69 a judgement with something else than a transaction hash is recorded",
        OW,
        "        if key in verdict and not (isinstance(verdict[key], str) and HASH.match(verdict[key])):\n",
        "        if False:\n",
    ),
    (
        "OO70 a judgement without its numbers is recorded",
        OW,
        "        if isinstance(value, bool) or not isinstance(value, int) or value < 1:\n",
        "        if False:\n",
    ),
    (
        "OO71 an unfinished attempt is retried",
        OW,
        '            if view.state not in ("failed", CLOSED_MANUAL):\n',
        "            if False:\n",
    ),
    (
        "OO72 a retry needs no reason",
        OW,
        '        if not reason.strip():\n            raise ops.OperationRefused("a retry needs a reason")\n',
        '        if False:\n            raise ops.OperationRefused("a retry needs a reason")\n',
    ),
    (
        "OO73 a retry under a name the tool does not take is planned",
        OW,
        "            successor = check_name(ops.attempt_id(step, n + 1))\n",
        "            successor = ops.attempt_id(step, n + 1)\n",
    ),
    (
        "OO74 an operation with a request not proven expired is given up",
        OW,
        '            if view.state != "planned" or len(prepared) != len(view.closed):\n',
        '            if view.state != "planned":\n',
    ),
    (
        "OO75 an operation that is not planned is given up",
        OW,
        '            if view.state != "planned" or len(prepared) != len(view.closed):\n',
        "            if len(prepared) != len(view.closed):\n",
    ),
    (
        "OO76 a request file of another operation is read",
        OW,
        '    if request["operation"] != op_id:\n',
        "    if False:\n",
    ),
    (
        "OO77 a request file with other fields is read",
        OW,
        "    if not isinstance(request, dict) or sorted(request) != keys:\n",
        "    if not isinstance(request, dict):\n",
    ),
    (
        "OO78 a request file of another schema is read",
        OW,
        '    if request["schema"] != REQUEST_SCHEMA:\n',
        "    if False:\n",
    ),
    (
        "OO79 the coordinator's signing run goes on over an owner's state",
        OPS,
        '            if state_of(record) != "planned":\n                # A state of another',
        "            if False:\n                # A state of another",
    ),
    (
        "OO80 owner-close takes evidence of both judgements",
        EL,
        "    if given or any(value is None for value in verdict.values()):\n",
        "    if any(value is None for value in verdict.values()):\n",
    ),
    (
        "OO81 owner-close goes on for a record of a key held here",
        EL,
        '    if record.get("signer") != ops.OFFLINE_SIGNER:\n        raise lib.OpsError(\n            f"operation {args.id} is not an offline owner\'s order; owner-close is',
        "    if False:\n        raise lib.OpsError(\n            f\"operation {args.id} is not an offline owner's order; owner-close is",
    ),
    (
        "OO82 owner-idle exits 0 with a request open",
        EL,
        '    if found:\n        print(\n            f"tos-elections: {seat.address} is not idle',
        '    if False:\n        print(\n            f"tos-elections: {seat.address} is not idle',
    ),
    (
        "OO83 an operation is available to an offline owner",
        EL,
        '        "vacate",\n    }\n)\n',
        '        "vacate",\n        "deposit",\n    }\n)\n',
    ),
    (
        "OO84 a planned operation does not keep the wallet from being idle",
        OW,
        "            if state in FINISHED_STATES:\n                continue\n",
        '            if state in (*FINISHED_STATES, "planned"):\n                continue\n',
    ),
    (
        "OO85 a request the journal does not know is not reported",
        OW,
        '                row["request_published"] = self.published(directory)\n',
        '                row["request_published"] = False\n',
    ),
    (
        "OO86 owner-close takes a plan whose request is not journaled for one without",
        OW,
        "                if os.path.lexists(directory / REQUEST_DIR):\n                    raise",
        "                if False:\n                    raise",
    ),
    (
        "OO87 a sending run without a result is said to have sent nothing",
        OW,
        "            if send\n            else",
        "            if False\n            else",
    ),
    (
        "OO88 an operation is given up while its next directory holds something",
        OW,
        "            if self.holds_something(directory) and (\n                directory.is_symlink()\n",
        "            if False and (\n                directory.is_symlink()\n",
    ),
    (
        "OO89 only a finished request directory keeps an operation from being given up",
        OW,
        "any(directory.iterdir())",
        "any(p.name == REQUEST_DIR for p in directory.iterdir())",
    ),
    (
        "OO90 an operation is given up without a person",
        OW,
        '            confirm(\n                f"Give up',
        '            (lambda *a: None)(\n                f"Give up',
    ),
    (
        "OO91 an operation is given up without a reason or a name",
        OW,
        '            if not isinstance(value, str) or not value.strip():\n                raise ops.OperationRefused(f"giving up',
        '            if False:\n                raise ops.OperationRefused(f"giving up',
    ),
    (
        "OO92 owner-abandon goes on for a record of a key held here",
        EL,
        '    if record.get("signer") != ops.OFFLINE_SIGNER:\n        raise lib.OpsError(\n            f"operation {args.id} is not an offline owner\'s order; owner-abandon',
        "    if False:\n        raise lib.OpsError(\n            f\"operation {args.id} is not an offline owner's order; owner-abandon",
    ),
    (
        "OO93 the tool does not inherit the journal lock",
        OW,
        "                pass_fds=(hold,),\n",
        "                pass_fds=(),\n",
    ),
    (
        "OO94 the tool is run without the journal lock held",
        OW,
        "        if hold is None:\n            raise ops.OperationRefused(\n                \"the owner's tool is run only",
        "        if False:\n            raise ops.OperationRefused(\n                \"the owner's tool is run only",
    ),
    (
        "OO95 the tool is not ended when its run dies",
        OW,
        "if self.die_with_parent else None",
        "if False else None",
    ),
    (
        "OO96 the held journal lock is not made known to a run",
        OPS,
        "        self.lock_fd = fd\n        try:\n",
        "        self.lock_fd = None\n        try:\n",
    ),
    # The one way a command of a seat with an offline owner reaches the owner's tool.
    (
        "OD1 an operation that is not enabled reaches the owner's tool",
        EL,
        "    if owner_operation(ceremony, name, operation) != ops.OWNER_KIND_OFFLINE:\n        raise lib.OpsError(\n            f\"{name}'s owner key is held on this machine: {step}",
        "    if seat_owner_kind(ceremony, name) != ops.OWNER_KIND_OFFLINE:\n        raise lib.OpsError(\n            f\"{name}'s owner key is held on this machine: {step}",
    ),
    (
        "OD2 a look is made for an operation that is not enabled",
        EL,
        "    kind = owner_operation(ceremony, name, operation)\n    if kind != ops.OWNER_KIND_OFFLINE:\n        given",
        "    kind = seat_owner_kind(ceremony, name)\n    if kind != ops.OWNER_KIND_OFFLINE:\n        given",
    ),
    (
        "OD3 an order without its reading is prepared",
        EL,
        "    if reading is None:\n        raise lib.OpsError(",
        "    if reading is None:\n        reading = lambda *a: (None, None)  # noqa: E731\n    if False:\n        raise lib.OpsError(",
    ),
    (
        "OD4 a pool order goes to a pool the seat's record does not name",
        EL,
        '        if owner != seat.address or plan["destination"] != pool:',
        "        if False:",
    ),
    (
        "OD5 a seat whose key is held here is handed to the owner's tool",
        EL,
        "    if owner_operation(ceremony, name, operation) != ops.OWNER_KIND_OFFLINE:\n        raise lib.OpsError(\n            f\"{name}'s owner key is held on this machine: {step}",
        "    if owner_operation(ceremony, name, operation) is None:\n        raise lib.OpsError(\n            f\"{name}'s owner key is held on this machine: {step}",
    ),
    (
        "OD6 an order is taken without its check of what it may spend",
        EL,
        '    if business is None:\n        raise lib.OpsError(f"{step} has no check',
        '    if False:\n        raise lib.OpsError(f"{step} has no check',
    ),
    (
        "OD7 a look goes on to prepare or to send",
        EL,
        "look_only if business is None else checked",
        "(lambda: None) if business is None else checked",
    ),
    (
        "OD8 a refusal before sending does not say that the request is left to expire",
        EL,
        "            if view is None or view.state not in owner_orders.OPEN_STATES:\n                raise\n",
        "            if True:\n                raise\n",
    ),
    (
        "OD9 a check that waits before sending ends the command as failed",
        EL,
        "            kind = type(exc) if isinstance(exc, waiting) else lib.OpsError\n",
        "            kind = lib.OpsError\n",
    ),
    (
        "OD10 a look acts on another wallet's order",
        EL,
        '        if record.get("wallet") != seat.address or record.get("name") != name:\n',
        "        if False:\n",
    ),
    (
        "OD11 a look runs a finished order again",
        EL,
        '        if record.get("state") not in ops.UNFINISHED_STATES:\n            continue\n        if record.get("wallet") != seat.address',
        '        if False:\n            continue\n        if record.get("wallet") != seat.address',
    ),
    (
        "OD12 a look takes a record of a key held here for the owner's",
        EL,
        '        if record is None or record.get("signer") != ops.OFFLINE_SIGNER:\n            continue\n',
        "        if record is None:\n            continue\n",
    ),
    (
        "OD13 waiting for the owner ends the command as failed",
        EL,
        '        print(f"tos-elections: waiting for the owner: {exc}", file=sys.stderr)\n        return WAITING_EXIT\n',
        '        print(f"tos-elections: waiting for the owner: {exc}", file=sys.stderr)\n        return 1\n',
    ),
    (
        "OD14 a seat whose key is held here takes the owner's tool options",
        EL,
        "        if given:\n            raise lib.OpsError(\n                f\"{name}'s owner key is held on this machine: its orders",
        "        if False:\n            raise lib.OpsError(\n                f\"{name}'s owner key is held on this machine: its orders",
    ),
    (
        "OD15 retry of an offline owner's order is not routed to its own path",
        EL,
        "        if offline_owner_record(ceremony, newest) is not None:\n",
        "        if False:\n",
    ),
    (
        "OD16 retry is routed for a wallet the seat does not name",
        EL,
        '    if entry.get("owner") != record.get("wallet"):\n        return None\n    return seat_owner(ceremony, name)',
        "    if False:\n        return None\n    return seat_owner(ceremony, name)",
    ),
    (
        "OD17 retry is routed for a record the owner's tool did not sign",
        EL,
        '    if not record or record.get("signer") != ops.OFFLINE_SIGNER:\n        return None\n    name = record.get("name")',
        '    if not record:\n        return None\n    name = record.get("name")',
    ),
    (
        "OD18 record --abandoned does not name owner-abandon",
        EL,
        "        if offline_owner_record(Path(operations.ceremony), journal.record(args.id)) is not None:\n",
        "        if False:\n",
    ),
    (
        "OD19 a confirmation settles without this side's reading",
        OW,
        '        if result.outcome == "confirmed" and settles is not None:\n',
        "        if False:\n",
    ),
    (
        "OD20 a failed order is read as a confirmation is",
        OW,
        '        if result.outcome == "confirmed" and settles is not None:\n',
        '        if result.outcome in ("confirmed", "failed") and settles is not None:\n',
    ),
    (
        "OD21 a prepared request to the bootstrap wallet does not hold the sweep",
        EL,
        '            and ops.state_of(record) in ops.UNFINISHED_STATES\n            and record["id"] != args.id\n',
        '            and ops.state_of(record) in ("planned", "signed", "broadcast")\n            and record["id"] != args.id\n',
    ),
    (
        "OD22 a prepared withdrawal does not count as a stake on its way out",
        EL,
        '                record.get("kind") == "withdraw" and ops.state_of(record) in ops.UNFINISHED_STATES\n',
        '                record.get("kind") == "withdraw" and ops.state_of(record) in ("planned", "signed", "broadcast")\n',
    ),
    (
        "OD23 a principal closed by a person counts as sent",
        EL,
        "            ops.state_of(sent) not in (None, *ops.UNSENT_STATES)\n",
        '            ops.state_of(sent) not in (None, "planned", "failed")\n',
    ),
    (
        "OD24 a return closed by a person stays the open return",
        EL,
        '            and existing["state"] not in ("settled", "failed", owner_orders.CLOSED_MANUAL)\n',
        '            and existing["state"] not in ("settled", "failed")\n',
    ),
    # The onboarding deposits of a seat with an offline owner.
    (
        "OA1 onboarding over SSH does not first look at a request that is out",
        EL,
        '    owner_kind = offline_owner_look(\n        args, operations, name, "onboard", [f"deploy-pool-{name}", f"principal-{name}"]\n    )\n',
        '    owner_kind = owner_operation(ceremony, name, "onboard")\n',
    ),
    (
        "OA2 onboarding without the host does not first look at a request that is out",
        EL,
        '    owner_kind = offline_owner_look(\n        args, operations, name, "onboard --no-host", [f"deploy-pool-{name}", f"principal-{name}"]\n    )\n',
        '    owner_kind = owner_operation(ceremony, name, "onboard --no-host")\n',
    ),
    (
        "OA3 second-unit does not first look at a request that is out",
        EL,
        '    owner_kind = offline_owner_look(\n        args, operations, name, "second-unit", [f"{SECOND_PRINCIPAL_STEP}-{name}"]\n    )\n',
        '    owner_kind = owner_operation(Path(args.ceremony), name, "second-unit")\n',
    ),
    (
        "OA4 an offline owner's principal is sent without the principal's conditions",
        EL,
        '            args, operations, operation or f"principal-{name}", offline_prerequisites\n',
        '            args, operations, operation or f"principal-{name}", lambda: None\n',
    ),
    (
        "OA5 an offline owner's deployment is sent without the deployment's conditions",
        EL,
        '            args, operations, "onboard --no-host", offline_prerequisites\n',
        '            args, operations, "onboard --no-host", lambda: None\n',
    ),
    (
        "OA6 an offline owner's second unit is sent without the second unit's conditions",
        EL,
        '            args, operations, "second-unit", offline_prerequisites\n',
        '            args, operations, "second-unit", lambda: None\n',
    ),
    (
        "OA7 an offline owner's deployment or principal is planned before the owner was funded",
        EL,
        '            for which in ("fund-op", "fund-owner"):',
        '            for which in ("fund-op",):',
    ),
    (
        "OA9 a deposit settles whatever amount the tool reports as credited",
        EL,
        "        if credited != str(amount):\n",
        "        if False:\n",
    ),
    (
        "OA10 a deposit settles without a reading of the pool",
        EL,
        '            verify_pool_both(operations, args.tos_root, pool, owner, operator, validator)\n        except PoolMismatch as exc:\n            return f"the tool confirmed',
        '            pass\n        except PoolMismatch as exc:\n            return f"the tool confirmed',
    ),
    (
        "OA11 a deposit settles while the pool cannot be read",
        EL,
        '        except lib.OpsError as exc:\n            raise owner_orders.OwnerWaiting(\n                f"the tool confirmed the {order} of {name}, but the pool could not be read on "',
        '        except lib.OpsError as exc:\n            return None\n            raise owner_orders.OwnerWaiting(\n                f"the tool confirmed the {order} of {name}, but the pool could not be read on "',
    ),
    (
        "OA12 an offline owner wallet of an earlier epoch is funded",
        EL,
        '    record_fresh_wallets(ceremony, {f"pool-owner-{name}": owner}, previous)\n    step(f"pool owner {owner} (signs on',
        '    step(f"pool owner {owner} (signs on',
    ),
    (
        "OA13 an offline owner is sent through the activation of a key held here",
        EL,
        "    fund = fund_offline_owner if kind == ops.OWNER_KIND_OFFLINE else fund_and_activate_owner\n",
        "    fund = fund_and_activate_owner\n",
    ),
    (
        "OA14 an offline owner's principal takes the path of a key held here",
        EL,
        '    if offline:\n        onboarding_order("principal", name, pool, principal).run(',
        '    if False:\n        onboarding_order("principal", name, pool, principal).run(',
    ),
    (
        "OA15 an offline owner's second unit takes the path of a key held here",
        EL,
        "    if owner_kind == ops.OWNER_KIND_OFFLINE:\n        onboarding_order(SECOND_PRINCIPAL_STEP, name, pool, second).run(",
        "    if False:\n        onboarding_order(SECOND_PRINCIPAL_STEP, name, pool, second).run(",
    ),
    (
        "OA16 an offline owner's deployment takes the path of a key held here",
        EL,
        "    if offline:\n        # The tool makes the pool's StateInit",
        "    if False:\n        # The tool makes the pool's StateInit",
    ),
    (
        "OA17 a principal of an offline owner is sent outside an enabled command",
        EL,
        'operation or f"principal-{name}", offline_prerequisites',
        'operation or "onboard", offline_prerequisites',
    ),
    (
        "OA18 an offline owner's order succeeds a failed deployment of the operator wallet",
        EL,
        '        if state == "failed" and offline:\n',
        "        if False:\n",
    ),
    (
        "OA19 onboard is not enabled for an offline owner",
        EL,
        '        "onboard",\n        "onboard --no-host",\n        "second-unit",\n        # What',
        '        "onboard --no-host",\n        "second-unit",\n        # What',
    ),
    (
        "OA20 onboard --no-host is not enabled for an offline owner",
        EL,
        '        "onboard",\n        "onboard --no-host",\n        "second-unit",\n        # What',
        '        "onboard",\n        "second-unit",\n        # What',
    ),
    (
        "OA21 second-unit is not enabled for an offline owner",
        EL,
        '        "onboard",\n        "onboard --no-host",\n        "second-unit",\n        # What',
        '        "onboard",\n        "onboard --no-host",\n        # What',
    ),
    (
        "OA22 a settled step asks for the owner's tool",
        EL,
        '    tool = None if done is not None and done.state == "settled" else owner_tool(args, seat)\n',
        "    tool = owner_tool(args, seat)\n",
    ),
    (
        "OA23 onboard takes no option of the owner's tool",
        EL,
        "    owner_tool_arguments(p_onboard)\n",
        "",
    ),
    (
        "OA24 second-unit takes no option of the owner's tool",
        EL,
        "    owner_tool_arguments(p_second)\n",
        "",
    ),
    (
        "OA25 an offline owner's principal is ordered with another amount",
        EL,
        'onboarding_order("principal", name, pool, principal).run(',
        'onboarding_order("principal", name, pool, principal + 1).run(',
    ),
    (
        "OA26 an offline owner's deployment is ordered with another amount",
        EL,
        'onboarding_order("deploy-pool", name, pool, deploy_nanotos).run(',
        'onboarding_order("deploy-pool", name, pool, deploy_nanotos + 1).run(',
    ),
    (
        "OA27 an offline owner's second unit is ordered with another amount",
        EL,
        "onboarding_order(SECOND_PRINCIPAL_STEP, name, pool, second).run(",
        "onboarding_order(SECOND_PRINCIPAL_STEP, name, pool, second + 1).run(",
    ),
    (
        "OA28 a deployment or a deposit has no reading of its result",
        EL,
        '        "deploy-pool": offline_pool_reading,\n        "deposit": offline_pool_reading,\n',
        '        "deploy-pool": lambda *a: (None, None),\n        "deposit": lambda *a: (None, None),\n',
    ),
    (
        "OA29 a deposit to a seat whose validator role moved never settles",
        EL,
        "            validator = seat_validator(operations, ceremony, name, pool, owner, operator)\n"
        "            verify_pool_both",
        "            validator = operator\n            verify_pool_both",
    ),
    (
        "OX1 a withdrawal checks its conditions before the look",
        EL,
        'waiting = None if args.dry_run else offline_look(args, operations, name, "withdraw", op_id)',
        "waiting = None",
    ),
    (
        "OX2 a change of operator checks its conditions before the look",
        EL,
        '        None if args.dry_run else offline_look(args, operations, name, "change-validator", op_id)\n',
        "        None\n",
    ),
    (
        "OX3 a return checks its conditions before the look",
        EL,
        '        waiting = offline_look(args, operations, name, "return-principal", op_id)\n',
        "        waiting = None\n",
    ),
    (
        "OX4 a withdrawal of an offline owner runs without the checks of the command",
        EL,
        '        withdrawal_preflight(operations, args.tos_root, pool, owner, requested)\n        if requested is not None:\n            keeps_its_principal(args, operations, name, pool, requested)\n\n    if args.dry_run:\n        print(\n            f"dry run: withdrawal {op_id} of {nanotos_text(amount)} TOS from {pool}; nothing "',
        '        if requested is not None:\n            keeps_its_principal(args, operations, name, pool, requested)\n\n    if args.dry_run:\n        print(\n            f"dry run: withdrawal {op_id} of {nanotos_text(amount)} TOS from {pool}; nothing "',
    ),
    (
        "OX5 a fixed withdrawal of an offline owner may take the principal",
        EL,
        '        withdrawal_preflight(operations, args.tos_root, pool, owner, requested)\n        if requested is not None:\n            keeps_its_principal(args, operations, name, pool, requested)\n\n    if args.dry_run:\n        print(\n            f"dry run: withdrawal {op_id} of',
        '        withdrawal_preflight(operations, args.tos_root, pool, owner, requested)\n        if False:\n            keeps_its_principal(args, operations, name, pool, requested)\n\n    if args.dry_run:\n        print(\n            f"dry run: withdrawal {op_id} of',
    ),
    (
        "OX6 an offline owner withdraws before the principal is settled",
        EL,
        '        raise waiting\n    principal = journal.record(journal.newest(f"principal-{name}"))\n    if existing is None and ops.state_of(principal) != "settled":\n',
        '        raise waiting\n    principal = journal.record(journal.newest(f"principal-{name}"))\n    if False:\n',
    ),
    (
        "OX7 a withdrawal settles whose plan is not all or one amount",
        EL,
        '    if intent not in WITHDRAW_INTENTS or (intent == "all") != (asked == WITHDRAW_ALL_NANOTOS):',
        "    if False:",
    ),
    (
        "OX8 a withdrawal settles with another requested amount than the plan's",
        EL,
        '    if requested != asked:\n        raise lib.OpsError(\n            f"the result is of a withdrawal',
        '    if False:\n        raise lib.OpsError(\n            f"the result is of a withdrawal',
    ),
    (
        "OX9 a withdrawal settles though the pool paid more than asked",
        EL,
        "    if paid > requested:",
        "    if False:",
    ),
    (
        "OX10 a withdrawal settles though more arrived than was paid",
        EL,
        "    if arrived > paid + owner_orders.WITHDRAW_ATTACH_NANOTOS:",
        "    if False:",
    ),
    (
        "OX11 an amount that is not a decimal string is taken",
        EL,
        "    if not isinstance(value, str) or not owner_orders.AMOUNT.match(value):",
        "    if value is None:",
    ),
    (
        "OX12 a withdrawal settles without the pool's owner read on the chain",
        EL,
        "            withdrawal_amounts(line, plan)\n            owner_role_check(operations, args.tos_root, pool, owner)\n",
        "            withdrawal_amounts(line, plan)\n",
    ),
    (
        "OX13 a withdrawal settles without its amounts",
        EL,
        "            withdrawal_amounts(line, plan)\n            owner_role_check(operations, args.tos_root, pool, owner)\n",
        "            owner_role_check(operations, args.tos_root, pool, owner)\n",
    ),
    (
        "OX14 a partial payment is recorded as the full withdrawal",
        EL,
        '        "short_nanotos": 0 if intent == "all" else requested - paid,',
        '        "short_nanotos": 0,',
    ),
    (
        "OX15 the amount asked for is recorded as what the pool paid",
        EL,
        '        "pool_paid_nanotos": paid,\n',
        '        "pool_paid_nanotos": requested,\n',
    ),
    (
        "OX16 a short payment ends the command as done",
        EL,
        '    if amounts["short_nanotos"]:\n        raise lib.OpsError(\n            f"withdrawal {record[\'id\']}: the pool paid',
        "    if False:\n        raise lib.OpsError(\n            f\"withdrawal {record['id']}: the pool paid",
    ),
    (
        "OX17 an operation is continued with other parameters",
        EL,
        "    if differing:\n        raise lib.OpsError(\n            f\"operation {record['id']} exists with another plan",
        "    if False:\n        raise lib.OpsError(\n            f\"operation {record['id']} exists with another plan",
    ),
    (
        "OX18 --new continues an offline owner's operation",
        EL,
        '    if args.new and record is not None:\n        raise lib.OpsError(\n            f"operation {args.id} exists; --new needs a new id. To go on with',
        '    if False:\n        raise lib.OpsError(\n            f"operation {args.id} exists; --new needs a new id. To go on with',
    ),
    (
        "OX19 an offline owner's operation is made without --new",
        EL,
        '    if not args.new and record is None:\n        raise lib.OpsError(f"no operation {args.id}; create {what} with --new")',
        '    if False:\n        raise lib.OpsError(f"no operation {args.id}; create {what} with --new")',
    ),
    (
        "OX20 a deposit settles with another requested amount than the plan's",
        EL,
        "        if requested != str(amount):\n",
        "        if False:\n",
    ),
    (
        "OX23 a change of operator settles whatever the pool shows",
        EL,
        "        if any(tuple(shown) != (owner, planned) for shown in roles):",
        "        if False:",
    ),
    (
        "OX24 a change of operator settles on one validator's answer",
        EL,
        "            roles = [Chain(node.url, node.rpc).pool_roles(pool) for node in operations.nodes]",
        "            roles = [Chain(node.url, node.rpc).pool_roles(pool) for node in operations.nodes[:1]]",
    ),
    (
        "OX25 a change of operator settles without the pool's code and owner read",
        EL,
        "            owner_role_check(operations, args.tos_root, pool, owner)\n            roles = [Chain(",
        "            roles = [Chain(",
    ),
    (
        "OX26 the seat's records change though the pool does not show the operator",
        EL,
        "            seen = list(pool_roles_both(operations, pool))\n        if seen != [owner, validator]:\n",
        "            seen = list(pool_roles_both(operations, pool))\n        if False:\n",
    ),
    (
        "OX27 the seat's records change outside the records lock",
        EL,
        '    with lib.wallet_records_lock(ceremony):\n        seen = (record.get("observed") or {}).get("roles")',
        '    if True:\n        seen = (record.get("observed") or {}).get("roles")',
    ),
    (
        "OX28 a change that is not settled enters the seat's records",
        EL,
        '    if record.get("state") != "settled" or not replaced:',
        "    if not replaced:",
    ),
    (
        "OX29 a finished operation is recorded twice in its list",
        EL,
        '    if result["id"] in recorded:\n        return False',
        "    if False:\n        return False",
    ),
    (
        "OX30 an offline owner changes the operator while an election is open",
        EL,
        '        if election:\n            raise lib.OpsError(\n                f"election {election} is open: the election task stakes through this pool; "\n                "change the validator between elections"\n            )\n        if pool_roles_both(operations, pool)[1] == validator:\n            raise lib.OpsError(f"{validator} already holds {name}\'s validator role")\n        needed = owner_orders.CHANGE_ATTACH_NANOTOS + ops.FEE_ALLOWANCE_NANOTOS // 10\n',
        '        if False:\n            raise lib.OpsError(\n                f"election {election} is open: the election task stakes through this pool; "\n                "change the validator between elections"\n            )\n        if pool_roles_both(operations, pool)[1] == validator:\n            raise lib.OpsError(f"{validator} already holds {name}\'s validator role")\n        needed = owner_orders.CHANGE_ATTACH_NANOTOS + ops.FEE_ALLOWANCE_NANOTOS // 10\n',
    ),
    (
        "OX31 an offline owner's change to the wallet that holds the role is prepared",
        EL,
        '        if pool_roles_both(operations, pool)[1] == validator:\n            raise lib.OpsError(f"{validator} already holds {name}\'s validator role")\n        needed = owner_orders.CHANGE_ATTACH_NANOTOS + ops.FEE_ALLOWANCE_NANOTOS // 10\n',
        '        if False:\n            raise lib.OpsError(f"{validator} already holds {name}\'s validator role")\n        needed = owner_orders.CHANGE_ATTACH_NANOTOS + ops.FEE_ALLOWANCE_NANOTOS // 10\n',
    ),
    (
        "OX32 a change is prepared for an owner that cannot pay what the tool attaches",
        EL,
        "        needed = owner_orders.CHANGE_ATTACH_NANOTOS + ops.FEE_ALLOWANCE_NANOTOS // 10\n        if operations.balance(owner) < needed:",
        "        needed = owner_orders.CHANGE_ATTACH_NANOTOS + ops.FEE_ALLOWANCE_NANOTOS // 10\n        if False:",
    ),
    (
        "OX33 the change's attachment is not the tool's own",
        EL,
        "        needed = owner_orders.CHANGE_ATTACH_NANOTOS + ops.FEE_ALLOWANCE_NANOTOS // 10\n",
        "        needed = OWNER_MESSAGE_NANOTOS + ops.FEE_ALLOWANCE_NANOTOS // 10\n",
    ),
    (
        "OX34 an offline owner's change runs without the pool's owner read",
        EL,
        '        operations.check_network()\n        owner_role_check(operations, args.tos_root, pool, owner)\n        election = operations.both(lambda node: Chain(node.url, node.rpc).active_election())\n        if election:\n            raise lib.OpsError(\n                f"election {election} is open: the election task stakes through this pool; "\n                "change the validator between elections"\n            )\n        if pool_roles_both(operations, pool)[1] == validator:\n            raise lib.OpsError(f"{validator} already holds {name}\'s validator role")\n        needed = owner_orders.CHANGE_ATTACH_NANOTOS + ops.FEE_ALLOWANCE_NANOTOS // 10\n',
        '        operations.check_network()\n        election = operations.both(lambda node: Chain(node.url, node.rpc).active_election())\n        if election:\n            raise lib.OpsError(\n                f"election {election} is open: the election task stakes through this pool; "\n                "change the validator between elections"\n            )\n        if pool_roles_both(operations, pool)[1] == validator:\n            raise lib.OpsError(f"{validator} already holds {name}\'s validator role")\n        needed = owner_orders.CHANGE_ATTACH_NANOTOS + ops.FEE_ALLOWANCE_NANOTOS // 10\n',
    ),
    (
        "OX35 a change is continued for another wallet than it names",
        EL,
        '    if existing is not None and planned.get("new_operator") != validator:',
        "    if False:",
    ),
    (
        "OX36 an offline owner hands the role to the pool or to itself",
        EL,
        '    if validator in (pool, owner):\n        raise lib.OpsError(f"{validator} is the pool or its owner, not a validator wallet")\n    existing = operations.journal.record(op_id)\n    offline_new_or_known(args, existing, "a change")',
        '    if False:\n        raise lib.OpsError(f"{validator} is the pool or its owner, not a validator wallet")\n    existing = operations.journal.record(op_id)\n    offline_new_or_known(args, existing, "a change")',
    ),
    (
        "OX37 an offline owner hands the role to a wallet off the masterchain",
        EL,
        '    pool, owner = offline_seat_pool(ceremony, name)\n    validator = check_raw_address(args.to)\n    if not validator.startswith("-1:"):',
        "    pool, owner = offline_seat_pool(ceremony, name)\n    validator = check_raw_address(args.to)\n    if False:",
    ),
    (
        "OX38 the replaced wallet is read again after the change was planned",
        EL,
        '    intent = existing.get("intent") if existing else None\n',
        "    intent = None\n",
    ),
    (
        "OX39 a failed return is followed by another one by itself",
        EL,
        '        if record.get("signer") == ops.OFFLINE_SIGNER and record.get("state") == "failed":',
        "        if False:",
    ),
    (
        "OX40 a return the look found done is not reported",
        EL,
        '        if existing is not None and ops.state_of(looked) == "settled":',
        "        if False:",
    ),
    (
        "OX41 an open return goes on with another group",
        EL,
        "                if given and group != kept:\n",
        "                if False:\n",
    ),
    (
        "OX42 a return that is not the offline owner's is gone on with",
        EL,
        '        if existing.get("signer") != ops.OFFLINE_SIGNER or kept is None or not value:',
        "        if False:",
    ),
    (
        "OX43 an offline owner returns a principal the seat never had",
        EL,
        '            if onboarding_state(args, operations, name, "principal") != "settled":\n                raise lib.OpsError(f"{name} never had its first principal: onboard sends it")\n            if existing is not None:',
        '            if False:\n                raise lib.OpsError(f"{name} never had its first principal: onboard sends it")\n            if existing is not None:',
    ),
    (
        "OX44 a signed return is sent with the margin of a first check",
        EL,
        "        signing = journal.record(journal.newest(op_id)) is not None\n",
        "        signing = False\n",
    ),
    (
        "OX45 a return of an offline owner runs without the checks of the command",
        EL,
        "        if now.refusal is not None:\n            raise now.refusal\n        if (now.op_id, now.group)",
        "        if (now.op_id, now.group)",
    ),
    (
        "OX46 an open return forgets the seats that go back with it",
        EL,
        "                group = kept\n            from_records = False",
        "            from_records = False",
    ),
    (
        "OX47 a changed gap names a command an offline owner's plan does not take",
        EL,
        '            same_gap(args, operations, name, pool, value, "owner-abandon")\n            owner_keeps(',
        '            same_gap(args, operations, name, pool, value, "record --abandoned")\n            owner_keeps(',
    ),
    (
        "OX48 an offline seat's return is judged by the gate of a key held here",
        EL,
        "    if seat_owner_kind(Path(args.ceremony), name) == ops.OWNER_KIND_OFFLINE:\n        # No message of an offline owner",
        "    if False:\n        # No message of an offline owner",
    ),
    (
        "OX49 an offline seat's return counts while another order of the owner is open",
        OW,
        "        try:\n            self.fence(wallet, op_id)\n            # What stands",
        "        try:\n            # What stands",
    ),
    (
        "OX50 the group of an offline owner's return is not read from its plan",
        EL,
        '    kept = RETURN_INTENT.match(str(record.get("intent")))\n    return kept.group(1).split(",") if kept else None',
        "    return None",
    ),
    (
        "OX51 a withdrawal closed by the owner is reported with amounts nobody gave",
        EL,
        '    if record.get("by") == "owner-close":\n        # The owner judged that the request ran',
        "    if False:\n        # The owner judged that the request ran",
    ),
    (
        "OX52 the withdrawal order has no reading of its confirmation",
        EL,
        'OFFLINE_ORDER_READINGS["withdraw"] = withdrawal_reading\n',
        "",
    ),
    (
        "OX53 the change-operator order has no reading of its confirmation",
        EL,
        'OFFLINE_ORDER_READINGS["change-operator"] = operator_change_reading\n',
        "",
    ),
    (
        "OX54 an id the owner's tool does not take is planned",
        EL,
        "    return owner_orders.check_name(op_id)\n\n\ndef offline_new_or_known",
        "    return op_id\n\n\ndef offline_new_or_known",
    ),
    (
        "OX55 --all is planned as an amount",
        EL,
        'order_args, intent = {"pool": name, "amount_nanotos": amount}, "all" if args.all else "amount"',
        'order_args, intent = {"pool": name, "amount_nanotos": amount}, "amount"',
    ),
    (
        "OX56 a waiting look hides that the command names another plan",
        EL,
        "    try:\n        offline_owner_look(args, operations, name, operation, [step])\n    except owner_orders.OwnerWaiting as waiting:\n        return waiting\n    return None",
        "    offline_owner_look(args, operations, name, operation, [step])\n    return None",
    ),
    (
        "OX57 a command whose look waits goes on to its checks",
        EL,
        "    offline_same_plan(journal, op_id, order_args, intent)\n    if waiting is not None:\n        raise waiting\n",
        "    offline_same_plan(journal, op_id, order_args, intent)\n",
    ),
    (
        "OX58 a seat whose return failed counts for another seat's group",
        EL,
        "            offline_failed_return(journal, name)\n            op_id, existing = next_return(journal, name)\n            pool, owner, _ = recorded_staking",
        "            op_id, existing = next_return(journal, name)\n            pool, owner, _ = recorded_staking",
    ),
    (
        "OX59 others count a return whose next request directory holds something",
        OW,
        "        if self.holds_something(directory):\n            return (",
        "        if False:\n            return (",
    ),
    (
        "OX60 others count a return with a request out",
        OW,
        '        if view is not None and view.state != "planned":\n            return (',
        "        if False:\n            return (",
    ),
    (
        "OX61 the answer about a return is given without the journal lock",
        EL,
        "        with journal.reading(name):\n            offline_failed_return",
        "        if True:\n            offline_failed_return",
    ),
    (
        "OX62 a check within a run cannot read under the lock the run holds",
        OPS,
        '        if os.path.realpath(self.dir / ".lock") in Journal.held_here:\n            yield\n            return\n',
        "",
    ),
    (
        "OX63 others count a return the owner's orders hold back",
        EL,
        "        return self.refusal is None and self.held_back is None and self.value > 0",
        "        return self.refusal is None and self.value > 0",
    ),
    (
        "OX64 others count a return its own command refuses",
        EL,
        "        return self.refusal is None and self.held_back is None and self.value > 0",
        "        return self.held_back is None and self.value > 0",
    ),
    (
        "OX65 others count a seat that has nothing to return",
        EL,
        "        return self.refusal is None and self.held_back is None and self.value > 0",
        "        return self.refusal is None and self.held_back is None",
    ),
    (
        "OX66 a planned principal whose request may be out does not count as funded",
        EL,
        "            or offline_request_may_be_out(ceremony, sent)\n",
        "",
    ),
    (
        "OX67 others count a planned return for another amount than the pool lacks",
        EL,
        '            same_gap(args, operations, name, pool, value, "owner-abandon")\n            owner_keeps(',
        "            owner_keeps(",
    ),
    (
        "OX68 a return is planned for an owner that cannot pay it",
        EL,
        "            owner_keeps(operations, owner, value + reserved_second_unit(args, operations, name))\n            # The plan the command",
        "            # The plan the command",
    ),
    (
        "OX69 a return goes to a pool that is not the recorded one",
        EL,
        '            pool_to_refill(args, operations, name)\n            same_gap(args, operations, name, pool, value, "owner-abandon")',
        '            same_gap(args, operations, name, pool, value, "owner-abandon")',
    ),
    (
        "OX70 the lock a run holds is not known to its checks",
        OPS,
        "        Journal.held_here.add(held)\n",
        "",
    ),
    (
        "OS1 an offline seat's first principal is counted without asking its onboarding",
        EL,
        "                if seat_owner_kind(\n                    ceremony, name\n                ) == ops.OWNER_KIND_OFFLINE and not offline_principal_to_come(\n                    args, operations, name, own=account == own\n                ):\n                    continue\n",
        "",
    ),
    (
        "OS2 any step that would go on counts as the principal to come",
        EL,
        '    return standing.proceeds and standing.step == f"principal-{name}"',
        "    return standing.proceeds",
    ),
    (
        "OS3 a step that is held back counts as going on",
        EL,
        "        return self.step is not None and self.refusal is None and self.held_back is None",
        "        return self.step is not None and self.refusal is None",
    ),
    (
        "OS4 a refused step counts as going on",
        EL,
        "        return self.step is not None and self.refusal is None and self.held_back is None",
        "        return self.step is not None and self.held_back is None",
    ),
    (
        "OS5 the onboarding's standing is read without the journal lock",
        EL,
        "        with journal.reading(name):\n            seat = seat_owner(ceremony, name)\n            pool, owner, operator = recorded_staking(",
        "        if True:\n            seat = seat_owner(ceremony, name)\n            pool, owner, operator = recorded_staking(",
    ),
    (
        "OS6 the owner's orders are not asked whether the step would be prepared",
        EL,
        "                return answer(held_back=unchecked or orders.standing(step, owner))",
        "                return answer(held_back=unchecked)",
    ),
    (
        "OS8 a funding that is signed, sent or failed counts as going on",
        OPS,
        '        if state != "planned":\n            raise OperationRefused(\n                f"operation {op_id} is {state}: a run does not sign it again',
        '        if False:\n            raise OperationRefused(\n                f"operation {op_id} is {state}: a run does not sign it again',
    ),
    (
        "OS9 a funding counts as going on past the bootstrap wallet's gate",
        OPS,
        "            self.gate(wallet, op_id)\n            self.fee_wallet_guard(op_id, params)\n            self.offline_owner_guard(params)\n            self.journal.appendable(op_id)",
        "            self.fee_wallet_guard(op_id, params)\n            self.offline_owner_guard(params)\n            self.journal.appendable(op_id)",
    ),
    (
        "OS10 a funding counts as going on from a bootstrap wallet that cannot pay it",
        EL,
        '                if balance < value + ops.FEE_ALLOWANCE_NANOTOS:\n                    raise lib.OpsError(f"the bootstrap wallet holds {balance / NANO:.9f} TOS")\n                return True',
        "                return True",
    ),
    (
        "OS11 a seat whose key is held here gets an offline owner's standing",
        EL,
        '            if seat.kind != ops.OWNER_KIND_OFFLINE:\n                raise lib.OpsError(\n                    f"{name}\'s owner key is held on this machine: its onboarding is signed "',
        '            if False:\n                raise lib.OpsError(\n                    f"{name}\'s owner key is held on this machine: its onboarding is signed "',
    ),
    (
        "OS12 a standby pool has an offline owner's standing",
        EL,
        '            offline_owner_allowed(ceremony, name, pool, "its onboarding")\n',
        "",
    ),
    (
        "OS13 the second unit is next before the first has settled",
        EL,
        '                if not settled(f"principal-{name}"):\n                    raise lib.OpsError(f"operation principal-{name} is not settled")\n                if pool.split',
        "                if pool.split",
    ),
    (
        "OS14 a vacated seat has a second unit to come",
        EL,
        '                if pool.split(":")[1].lower() in vacated_validator_ids(ceremony):\n                    raise lib.OpsError(\n                        f"{name} was vacated: its principal is withdrawn, not topped up"\n                    )\n                if not settled(f"{SECOND_FUND_STEP}-{name}") and not first_election_final(',
        '                if not settled(f"{SECOND_FUND_STEP}-{name}") and not first_election_final(',
    ),
    (
        "OS15 the second unit's funding goes on before election 1 is final",
        EL,
        '                if not settled(f"{SECOND_FUND_STEP}-{name}") and not first_election_final(\n                    elector_state(operations)\n                ):\n                    step, value',
        "                if False:\n                    step, value",
    ),
    (
        "OS16 the second unit goes on to a pool that is not read as the seat's",
        EL,
        '                    verify_pool_both(operations, args.tos_root, pool, owner, operator, validator)\n                    owner_keeps(operations, owner, value)',
        '                    owner_keeps(operations, owner, value)',
    ),
    (
        "OS17 the second unit goes on for an owner that cannot pay it",
        EL,
        '                    owner_keeps(operations, owner, value)\n',
        "",
    ),
    (
        "OS18 a funding is answered as going on while the ceremony records no earlier epochs",
        EL,
        "                    return answer(held_back=unchecked)",
        "                    return answer()",
    ),
    (
        "OS19 a wallet of a recorded earlier epoch, or recorded as another one, is gone on with",
        EL,
        "            wallets_recordable(ceremony, labels, history or [])\n",
        "",
    ),
    (
        "OS20 an open deployment from the operator wallet is gone on with",
        EL,
        "            if from_its_host and not settled(step):\n                raise lib.OpsError(",
        "            if False:\n                raise lib.OpsError(",
    ),
    (
        "OS21 a pool found deployed is not read before its principal is next",
        EL,
        "                # Deployed already, and by no operation here: no order is needed.\n                verify_pool_both(operations, args.tos_root, pool, owner, operator)\n",
        "                # Deployed already, and by no operation here: no order is needed.\n                pass\n",
    ),
    (
        "OS22 the deployment goes on for an owner that cannot pay it and the principal",
        EL,
        '                    owner_keeps(\n                        operations,\n                        owner,\n                        value + amounts["principal"] + ops.FEE_ALLOWANCE_NANOTOS // 10,\n                    )\n                    return from_the_owner()',
        "                    return from_the_owner()",
    ),
    (
        "OS23 the principal goes on to a pool that is not read as the seat's",
        EL,
        '            verify_pool_both(operations, args.tos_root, pool, owner, operator)\n            owner_holds(operations, owner, value, "the principal")',
        '            owner_holds(operations, owner, value, "the principal")',
    ),
    (
        "OS24 the principal goes on for an owner that cannot pay it",
        EL,
        '            owner_holds(operations, owner, value, "the principal")\n',
        "",
    ),
    (
        "OS25 a pool deployed from its team host counts before its principal",
        EL,
        "            if from_its_host:\n                return answer(",
        "            if False:\n                return answer(",
    ),
    (
        "OS26 a run prepares or sends a step that is not the next one",
        EL,
        "    if now.step != step:\n        if now.step is not None:\n            # A step before this one is still to be done.",
        "    if False:\n        if now.step is not None:\n            # A step before this one is still to be done.",
    ),
    (
        "OS27 a run prepares or sends a step the standing refuses",
        EL,
        "    if now.refusal is not None:\n        raise now.refusal\n    if now.value != value:",
        "    if now.value != value:",
    ),
    (
        "OS28 a run prepares or sends another amount than the standing names",
        EL,
        "    if now.value != value:\n        raise lib.OpsError(",
        "    if False:\n        raise lib.OpsError(",
    ),
    (
        "OS29 the principal's run does not ask the standing",
        EL,
        '        offline_onboarding_check(\n            args, operations, name, FIRST_UNIT, f"principal-{name}", principal, profile\n        )\n',
        "",
    ),
    (
        "OS30 the deployment's run does not ask the standing",
        EL,
        "        offline_onboarding_check(args, operations, name, FIRST_UNIT, op_id, deploy_nanotos, profile)\n",
        "        pass\n",
    ),
    (
        "OS31 the second unit's run does not ask the standing",
        EL,
        '        offline_onboarding_check(\n            args,\n            operations,\n            name,\n            SECOND_UNIT,\n            f"{SECOND_PRINCIPAL_STEP}-{name}",\n            second,\n            profile,\n        )\n',
        "",
    ),
    (
        "OS32 an offline principal goes to a pool with another validator role",
        EL,
        '        if validator is not None:\n            raise lib.OpsError(\n                f"principal-{name} of an offline owner',
        '        if False:\n            raise lib.OpsError(\n                f"principal-{name} of an offline owner',
    ),
    (
        "OS33 an offline principal is prepared or sent without the group's check",
        EL,
        '        )\n        joined_seat_may_be_funded(args, operations, pool, signing=True)\n\n    if not settled(f"principal-{name}"):',
        '        )\n\n    if not settled(f"principal-{name}"):',
    ),
    (
        "OS34 an offline second unit is prepared or sent without the seat's check",
        EL,
        "            profile,\n        )\n        joined_seat_may_be_funded(args, operations, pool, second=True, signing=True)\n",
        "            profile,\n        )\n",
    ),
    (
        "OS35 a step that is settled is named as the next one",
        EL,
        "            if settled(step):\n                step, order, value = None, None, 0",
        "            if False:\n                step, order, value = None, None, 0",
    ),
    (
        "OS36 the standing takes its amounts from another profile than the run's",
        EL,
        '            if profile is None:\n                profile = lib.load_profile(getattr(args, "profile", lib.PROFILE_PATH))\n            amounts = lib.pool_amounts(profile, team, False)',
        '            profile = lib.load_profile(getattr(args, "profile", lib.PROFILE_PATH))\n            amounts = lib.pool_amounts(profile, team, False)',
    ),
    (
        "OS37 the answer for an order goes on with another plan than the one journaled",
        EL,
        "                orders.planned_as(step, wanted.plan(seat))\n",
        "",
    ),
    (
        "OS38 a funding journaled with other parameters is answered as it is journaled",
        OPS,
        "        if other:\n",
        "        if False:\n",
    ),
    (
        "OS39 a swept bootstrap wallet still funds for the answer",
        EL,
        "                bootstrap_not_swept(operations)\n",
        "",
    ),
    (
        "OS40 a funding is answered without the bootstrap wallet's key being here",
        EL,
        "                bootstrap_may_pay(ceremony, to)\n",
        "",
    ),
    (
        "OS41 the answer passes over the operator's funding",
        EL,
        '            for which in ("fund-op", "fund-owner"):',
        '            for which in ("fund-owner",):',
    ),
    (
        "OS42 the answer for the form without a host ignores that form's factor condition",
        EL,
        "                team_operator_run_factors(profile)\n",
        "                pass\n",
    ),
    (
        "OS44 a funding is answered past the fee wallet's cap",
        OPS,
        "            self.fee_wallet_guard(op_id, params)\n            self.offline_owner_guard(params)\n            self.journal.appendable(op_id)\n",
        "            self.offline_owner_guard(params)\n            self.journal.appendable(op_id)\n",
    ),
    (
        "OS45 a settled funding is answered as one to sign",
        OPS,
        '        if state == "settled":\n            return False\n        if state != "planned":',
        '        if state != "planned":',
    ),
    (
        "OS46 the comparison of a journaled plan passes a plan that differs",
        OW,
        "        if view is not None:\n            self.same_plan(view, plan)\n",
        "",
    ),
    (
        "OS62 a funding is answered as one to sign without the bootstrap wallet's address file",
        EL,
        '                if not (ceremony / "main-wallet.addr").is_file():',
        "                if False:",
    ),
    (
        "OS63 a directory passes where a command writes a file",
        LIB,
        "    elif not stat.S_ISREG(path.lstat().st_mode):",
        "    elif False:",
    ),
    (
        "OS64 the answer does not validate the two names of the record of earlier epochs",
        EL,
        "            history_writable(ceremony)\n            for path in lib.record_paths(ceremony / lib.WALLETS_FILE):",
        "            for path in lib.record_paths(ceremony / lib.WALLETS_FILE):",
    ),
    (
        "OS65 the answer does not validate the two names of the wallet record",
        EL,
        "            for path in lib.record_paths(ceremony / lib.WALLETS_FILE):\n                lib.check_entry(path, lib.RECORD_FILE)\n",
        "",
    ),
    (
        "OS68 a record is published without validating its two names",
        OPS,
        "    for entry_path in (path, tmp):\n        check_file(entry_path)\n",
        "",
    ),
    (
        "OS69 the journal lock is taken without validating what stands at it",
        OPS,
        '        check_file(self.dir / ".lock", lib.LOCK_FILE)\n',
        "",
    ),
    (
        "OS70 the lock of the wallet records is taken without validating what stands at it",
        LIB,
        "    check_entry(lock_path, LOCK_FILE)\n",
        "",
    ),
    (
        "OS72 a private directory is made without the validation the answer shares",
        LIB,
        "    check_entry(path, PRIVATE_DIR)\n    path.mkdir(mode=0o700, parents=False, exist_ok=True)",
        '    if path.is_symlink():\n        raise OpsError(f"{path} is a symlink")\n    path.mkdir(mode=0o700, parents=False, exist_ok=True)',
    ),
    (
        "OS73 the journal reads as a record what is no regular file",
        OPS,
        "        if not check_file(path):\n            return []\n        text = path.read_text()",
        "        if not path.exists():\n            return []\n        text = path.read_text()",
    ),
    (
        "OS74 an operation without a record is answered without looking where its first line is written",
        OPS,
        "        if not check_file(path):\n            check_file(tmp)\n",
        "        check_file(path)\n",
    ),
    (
        "OS75 a public record is written without validating the name it is written under first",
        LIB,
        "    if check_entry(tmp, RECORD_FILE):\n        # What a run that was stopped while writing left there.\n        tmp.unlink()\n",
        "    if os.path.lexists(tmp):\n        tmp.unlink()\n",
    ),
    (
        "OS76 a funding of an owner whose address is not established is answered as one to sign",
        OPS,
        "            self.fee_wallet_guard(op_id, params)\n            self.offline_owner_guard(params)\n            self.journal.appendable(op_id)\n",
        "            self.fee_wallet_guard(op_id, params)\n            self.journal.appendable(op_id)\n",
    ),
    (
        "OS77 a step is answered as going on for an owner whose address is not established",
        EL,
        "            unchecked = ops.owner_identity_unestablished(ceremony, name)\n",
        "            unchecked = None\n",
    ),
    (
        "OS78 the answer does not validate the record of the tool's identity checks",
        EL,
        "            lib.check_entry(ceremony / ops.OWNER_IDENTITY_CHECKS_FILE, lib.APPENDED_FILE)\n",
        "",
    ),
    (
        "OS79 a line of a ceremony record is appended without validating what stands at it",
        EL,
        "    lib.check_entry(path, lib.APPENDED_FILE)\n    fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW, 0o644)",
        "    fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW, 0o644)",
    ),
    (
        "OS47 an order is answered as going on while the ceremony records no earlier epochs",
        EL,
        "                return answer(held_back=unchecked or orders.standing(step, owner))",
        "                return answer(held_back=orders.standing(step, owner))",
    ),
    (
        "OS48 the answer checks the seat's wallets against no earlier epoch",
        EL,
        "            wallets_recordable(ceremony, labels, history or [])\n",
        "            wallets_recordable(ceremony, labels, [])\n",
    ),
    (
        "OS49 the answer passes a lock of the wallet records that the command cannot take",
        EL,
        "            lib.check_entry(lib.wallet_records_lock_path(ceremony), lib.LOCK_FILE)\n",
        "",
    ),
    (
        "OS50 a request directory that is not private is answered as one to prepare in",
        OW,
        "            for path in self.request_dirs(op_id, number):\n                lib.check_entry(path, lib.PRIVATE_DIR)\n",
        "",
    ),
    (
        "OS51 an order whose record is no regular file is answered as going on",
        OW,
        "                lib.check_entry(path, lib.PRIVATE_DIR)\n            self.journal.appendable(op_id)\n",
        "                lib.check_entry(path, lib.PRIVATE_DIR)\n",
    ),
    (
        "OS52 a funding whose record is no regular file is answered as going on",
        OPS,
        "            self.fee_wallet_guard(op_id, params)\n            self.offline_owner_guard(params)\n            self.journal.appendable(op_id)\n",
        "            self.fee_wallet_guard(op_id, params)\n            self.offline_owner_guard(params)\n",
    ),
    (
        "OS53 the answer compares a plan that is no plan of an order",
        OW,
        "        check_plan(plan)\n        view = self.view(check_name(self.journal.newest(step)))\n",
        "        view = self.view(check_name(self.journal.newest(step)))\n",
    ),
    (
        "OS54 the onboarding without a host checks an offline seat against the epochs of its run only",
        EL,
        '        args, operations, name, "onboard --no-host", [f"deploy-pool-{name}", f"principal-{name}"]\n    )\n    before_an_offline_owner_is_funded(args, name, owner_kind)\n    previous = previous_wallets(args)\n    if owner_kind == ops.OWNER_KIND_OFFLINE:\n',
        '        args, operations, name, "onboard --no-host", [f"deploy-pool-{name}", f"principal-{name}"]\n    )\n    before_an_offline_owner_is_funded(args, name, owner_kind)\n    previous = previous_wallets(args)\n    if False:\n',
    ),
    (
        "OS55 the onboarding over SSH checks an offline seat against the epochs of its run only",
        EL,
        '        args, operations, name, "onboard", [f"deploy-pool-{name}", f"principal-{name}"]\n    )\n    before_an_offline_owner_is_funded(args, name, owner_kind)\n    previous = previous_wallets(args)\n    if owner_kind == ops.OWNER_KIND_OFFLINE:\n',
        '        args, operations, name, "onboard", [f"deploy-pool-{name}", f"principal-{name}"]\n    )\n    before_an_offline_owner_is_funded(args, name, owner_kind)\n    previous = previous_wallets(args)\n    if False:\n',
    ),
    (
        "OS56 the epochs a run is told are not added to the ceremony's record",
        EL,
        "        if added:\n            lib.replace_record(",
        "        if False:\n            lib.replace_record(",
    ),
    (
        "OS59 a step that is not journaled is answered past a request the journal does not know",
        OW,
        "        number = 1 if view is None else self.next_generation(op_id)[0]\n        directory = self.generation_dir(op_id, number)\n        if self.holds_something(directory):",
        "        number = 1 if view is None else self.next_generation(op_id)[0]\n        directory = self.generation_dir(op_id, number)\n        if view is not None and self.holds_something(directory):",
    ),
    (
        "OS60 a directory open to others passes where a private one is written",
        LIB,
        "    if kind == PRIVATE_DIR:\n        check_private_dir(path)\n    elif",
        "    if kind == PRIVATE_DIR:\n        pass\n    elif",
    ),
    (
        "OS61 a symlink passes where a command writes",
        LIB,
        '    path = Path(path)\n    if path.is_symlink():\n        raise OpsError(f"{path} is a symlink")\n    if not os.path.lexists(path):',
        "    path = Path(path)\n    if not os.path.lexists(path):",
    ),
    (
        "OX71 the answer for a return goes on with another plan than the one journaled",
        EL,
        "            orders.planned_as(op_id, plan)\n",
        "",
    ),
]


# Transfers of a pool owner that signs on an offline machine, the fee wallet and the
# top-up it pays.
M += [
    (
        "OF101 a typed transfer may go to any workchain",
        OW,
        '        if args["to"] != destination or not re.match(r"^(0|-1):[0-9a-f]{64}$", destination):\n',
        '        if args["to"] != destination:\n',
    ),
    (
        "OF102 a transfer by identity may name another destination than its file",
        OW,
        "            if address != destination:\n",
        "            if False:\n",
    ),
    (
        "OF103 an identity file with an unknown field is taken",
        OW,
        "    if extra or absent:\n",
        "    if absent:\n",
    ),
    (
        "OF104 the daily key of an identity file may have any size",
        OW,
        '    sizes = (("namespace", 32), ("rescue_key", 32), ("primary_key", key_bytes))\n',
        '    sizes = (("namespace", 32), ("rescue_key", 32))\n',
    ),
    (
        "OF105 an identity file may name a masterchain address",
        OW,
        '    if not isinstance(address, str) or not re.match(r"^0:[0-9a-f]{64}$", address):\n',
        '    if not isinstance(address, str) or not re.match(r"^(0|-1):[0-9a-f]{64}$", address):\n',
    ),
    (
        "OF106 the identity file is not copied into the generation",
        OW,
        "            self.place_recipient(directory, plan)\n",
        "",
    ),
    (
        "OF107 a file found where the copy goes is given to the tool",
        OW,
        "        elif path.is_symlink() or not path.is_file() or path.read_text() != text:\n",
        "        elif False:\n",
    ),
    (
        "OF108 a request by identity may report anything of the recipient",
        OW,
        '    if request.get("recipient_reported", "active") not in RECIPIENT_REPORTS:\n',
        "    if False:\n",
    ),
    (
        "OF109 a request reports the recipient whatever its order",
        OW,
        "    if isinstance(order, dict) and IDENTITY_ORDER in order:\n",
        "    if isinstance(order, dict) and len(request) == 7:\n",
    ),
    (
        "OF110 a transfer by identity settles without the credit-only settlement",
        OW,
        '    if line.get("settlement") != CREDIT_ONLY:\n',
        "    if False:\n",
    ),
    (
        "OF111 a typed transfer settles by a credit alone",
        OW,
        '        if "settlement" in line:\n',
        "        if False:\n",
    ),
    (
        "OF112 the wallet may have sent another amount than planned",
        OW,
        '    if sent != plan["order_args"]["amount_nanotos"]:\n',
        "    if False:\n",
    ),
    (
        "OF113 a credit of nothing settles",
        OW,
        "    if not 0 < credited <= sent:\n",
        "    if not credited <= sent:\n",
    ),
    (
        "OF114 a credit above what was sent settles",
        OW,
        "    if not 0 < credited <= sent:\n",
        "    if not 0 < credited:\n",
    ),
    (
        "OF115 a frozen recipient settles",
        OW,
        '    if status not in ("active", "uninit"):\n',
        '    if status not in ("active", "uninit", "frozen", "nonexist"):\n',
    ),
    (
        "OF116 a recipient that is not active may have run its code",
        OW,
        '    if executed and status != "active":\n',
        "    if False:\n",
    ),
    (
        "OF117 the storage charge need not be reported",
        OW,
        '    for key in ("sent_nanotos", "storage_charged_nanotos"):\n',
        '    for key in ("sent_nanotos",):\n',
    ),
    (
        "OF118 whether the recipient ran its code need not be reported",
        OW,
        "    if not isinstance(executed, bool):\n",
        "    if False:\n",
    ),
    (
        "OF119 a failed payment that credited the recipient is retried",
        OW,
        '            if view.state == "failed" and credited:\n',
        "            if False:\n",
    ),
    (
        "OF120 a failed payment by identity is told the way to another attempt",
        OW,
        "                note = after_a_failed_payment(view.plan, result.line)\n",
        "                note = None\n",
    ),
    (
        "OF121 a later run of a failed payment is told the way to another attempt",
        OW,
        '                note = after_a_failed_payment(view.plan, view.last.get("result"))\n',
        "                note = None\n",
    ),
    (
        "OF122 an unknown payment by identity is not told to look at the recipient",
        OW,
        '                    if by_identity(view.plan)\n                    else ""\n',
        '                    if False\n                    else ""\n',
    ),
    (
        "OF123 the owner is not told what to compare on the signing screen",
        OW,
        '"screen-only lines." + self.recipient_note(plan, request, directory)',
        '"screen-only lines."',
    ),
    (
        "OF124 a planned transfer by identity cannot be given up",
        OW,
        "                or self.holds_more_than_the_recipient(directory, view.plan)\n            ):\n",
        "                or True\n            ):\n",
    ),
    (
        "OF125 a wallet named by its identity is given to the tool as an address",
        OW,
        '        return [order, "--to-identity", str(recipient), "--amount-nanotos", amount]\n',
        '        return [order, "--to", plan["destination"], "--amount-nanotos", amount]\n',
    ),
    (
        "OF126 a changed copy does not keep an operation from being given up",
        OW,
        '            if entry.read_text() != plan["order_args"]["to_identity"]:\n                return True\n',
        "",
    ),
    (
        "OF127 a failed payment without a credit is not told to look first",
        OW,
        '    return f"The wallet used the request. {look}; only after that look may a person `retry`"\n',
        "    return None\n",
    ),
    (
        "OF130 a transfer's open request is not looked at before the command's conditions",
        EL,
        "    looked = [args.id] if isinstance(args.id, str) and OWNER_FUND_ID.match(args.id) else []\n",
        "    looked = []\n",
    ),
    (
        "OF131 an offline owner's transfer does not ask what the owner keeps",
        EL,
        "            fee_wallet_within_cap(operations, fee, value, journal.newest(args.id))\n        owner_keeps(operations, owner, value + reserved_second_unit(args, operations, name))\n",
        "            fee_wallet_within_cap(operations, fee, value, journal.newest(args.id))\n",
    ),
    (
        "OF132 an offline owner's transfer spends the second unit that waits",
        EL,
        "            fee_wallet_within_cap(operations, fee, value, journal.newest(args.id))\n        owner_keeps(operations, owner, value + reserved_second_unit(args, operations, name))\n",
        "            fee_wallet_within_cap(operations, fee, value, journal.newest(args.id))\n        owner_keeps(operations, owner, value)\n",
    ),
    (
        "OF133 an offline owner pays the bootstrap wallet after it stopped funding",
        EL,
        "        bootstrap_still_funds(operations, destination)\n        if fee is not None:\n",
        "        if fee is not None:\n",
    ),
    (
        "OF134 an offline owner pays a fee wallet that is not active",
        EL,
        "            fee_wallet_is_active(operations, ceremony, fee)\n            fee_wallet_within_cap(operations, fee, value, journal.newest(args.id))\n",
        "            fee_wallet_within_cap(operations, fee, value, journal.newest(args.id))\n",
    ),
    (
        "OF135 an offline owner's payment to the fee wallet ignores its cap",
        EL,
        "            fee_wallet_within_cap(operations, fee, value, journal.newest(args.id))\n",
        "",
    ),
    (
        "OF136 the cap does not count what is on its way",
        OPS,
        "        if balance + coming + value > cap:\n",
        "        if balance + value > cap:\n",
    ),
    (
        "OF137 the cap does not count what the fee wallet holds",
        OPS,
        "        if balance + coming + value > cap:\n",
        "        if coming + value > cap:\n",
    ),
    (
        "OF138 the cap is one nanotos higher",
        OPS,
        "        if balance + coming + value > cap:\n",
        "        if balance + coming + value > cap + 1:\n",
    ),
    (
        "OF139 a profile without a cap means no cap",
        OPS,
        "    if isinstance(cap, bool) or not isinstance(cap, int) or cap <= 0:\n",
        "    if cap is None:\n        return 10**30\n    if isinstance(cap, bool) or not isinstance(cap, int) or cap <= 0:\n",
    ),
    (
        "OF140 a message signed here pays the fee wallet whatever its cap",
        OPS,
        "            self.fee_wallet_guard(op_id, params)\n            self.offline_owner_guard(params)\n        if record is None:\n            self.journal.append(",
        "            self.offline_owner_guard(params)\n        if record is None:\n            self.journal.append(",
    ),
    (
        "OF141 an offline owner pays a pool, an owner, the blackhole or the Elector by address",
        EL,
        "        if destination in never:\n            hint = (\n",
        "        if False:\n            hint = (\n",
    ),
    (
        "OF142 an offline owner's typed address may be its own",
        EL,
        '        if destination == seat.address:\n            raise lib.OpsError(f"{destination} is the owner itself")\n',
        "",
    ),
    (
        "OF143 the fee wallet's address may be typed",
        EL,
        "        if fee is not None and lib.wallet_identity(destination) == fee:\n",
        "        if False:\n",
    ),
    (
        "OF144 an offline owner's typed address may be of any workchain",
        EL,
        '        if not re.match(r"^(0|-1):", destination):\n',
        "        if False:\n",
    ),
    (
        "OF145 a transfer may name several recipients",
        EL,
        "    if sum((to is not None, wallet is not None, fee_wallet_asked)) != 1:\n",
        "    if sum((to is not None, wallet is not None, fee_wallet_asked)) < 1:\n",
    ),
    (
        "OF146 the seat's own owner wallet may be named as the recipient",
        EL,
        "        if target.name == seat.name:\n",
        "        if False:\n",
    ),
    (
        "OF147 the owner's own identity file may be the recipient's",
        EL,
        '    if destination == seat.address:\n        raise lib.OpsError(f"{file} is the identity',
        '    if False:\n        raise lib.OpsError(f"{file} is the identity',
    ),
    (
        "OF148 an identity file of another network is given to the tool",
        EL,
        '    if (birth["global_id"], birth["namespace"]) != (own.get("global_id"), own.get("namespace")):\n',
        "    if False:\n",
    ),
    (
        "OF149 the file read for a named wallet may be another owner's",
        EL,
        "    if target is not None and destination != target.address:\n",
        "    if False:\n",
    ),
    (
        "OF150 an identity file may be named by a relative path",
        EL,
        "        if not file.is_absolute():\n",
        "        if False:\n",
    ),
    (
        "OF151 a typed transfer settles with any credit",
        EL,
        "        if credited is None or not 0 < credited <= ordered:\n",
        "        if False:\n",
    ),
    (
        "OF152 an operation is continued as another transfer",
        EL,
        "    offline_same_plan(\n        journal,\n        args.id,\n        order_args,\n        purpose,\n",
        '    offline_same_plan(\n        journal,\n        "no-such-operation",\n        order_args,\n        purpose,\n',
    ),
    (
        "OF153 a transfer is created without --new, or continued with it",
        EL,
        '    offline_new_or_known(args, existing, "a transfer")\n',
        "",
    ),
    (
        "OF154 an offline owner's transfer takes any purpose",
        EL,
        "    if PURPOSE.fullmatch(purpose) is None:\n",
        "    if False:\n",
    ),
    (
        "OF155 a seat whose key is held here takes the other recipients",
        EL,
        '    if getattr(args, "to_wallet", None) or getattr(args, "to_fee_wallet", False) or not args.to:\n',
        "    if not args.to:\n",
    ),
    (
        "OF156 a dry run of an offline owner's transfer prepares a request",
        EL,
        '            f"({purpose}); nothing prepared"\n        )\n        return {"dry_run": True}\n',
        '            f"({purpose}); nothing prepared"\n        )\n',
    ),
    (
        "OF157 the order transfer has no reading of its result",
        EL,
        'OFFLINE_ORDER_READINGS["transfer"] = transfer_reading\n',
        "",
    ),
    (
        "OF160 the fee wallet is made before genesis",
        EL,
        '    if not (ceremony / "genesis.json").is_file():\n        raise lib.OpsError(f"{ceremony} has no genesis.json: the fee wallet',
        '    if False:\n        raise lib.OpsError(f"{ceremony} has no genesis.json: the fee wallet',
    ),
    (
        "OF161 a recorded fee wallet whose key is lost is taken as one that can sign",
        EL,
        '            if "waiting" not in found:\n                raise lib.OpsError(\n                    f"the fee wallet is recorded',
        '            if False:\n                raise lib.OpsError(\n                    f"the fee wallet is recorded',
    ),
    (
        "OF162 a key that derives another address than the recorded file is used",
        EL,
        '        if "addr" in found and paths["addr"].read_bytes() != addr:\n',
        "        if False:\n",
    ),
    (
        "OF163 a fee wallet other than the one wallets.json records is used",
        EL,
        "        if recorded is not None and lib.wallet_identity(address) != recorded:\n",
        "        if False:\n",
    ),
    (
        "OF164 a self-deploy message that is not the key's is kept",
        EL,
        '        if source == paths["key"] and "init" in found and paths["init"].read_bytes() != init:\n',
        "        if False:\n",
    ),
    (
        "OF165 a linked file of the fee wallet is followed",
        EL,
        "        if any(files[key].is_symlink() or not files[key].is_file() for key in found):\n",
        "        if False:\n",
    ),
    (
        "OF166 the fee wallet may be a seat's pool, owner or operator",
        EL,
        "        if lib.wallet_identity(address) in others:\n",
        "        if False:\n",
    ),
    (
        "OF167 the fee wallet may be outside the masterchain",
        EL,
        '        if not address.startswith("-1:"):\n            raise lib.OpsError(f"the fee wallet {address} is not in the masterchain")\n',
        "",
    ),
    (
        "OF168 a fee wallet of an earlier epoch comes back",
        EL,
        '        previous = previous_wallets(args) if getattr(args, "previous_ceremony", None) else []\n',
        "        previous = []\n",
    ),
    (
        "OF169 an account with other code or another key counts as the fee wallet",
        EL,
        '    if list(found) != [init["code_hash"], init["public_key"], init["subwallet"]]:\n',
        "    if False:\n",
    ),
    (
        "OF170 the fee wallet's address is not recorded",
        EL,
        "        lib.record_wallets(ceremony, fresh)\n        sync_directory(ceremony)\n",
        "",
    ),
    (
        "OF171 the fee wallet's first steps are sent again on every run",
        EL,
        "        if not settled(FEE_WALLET_FUND_STEP):\n            # The cap is asked where",
        "        if True:\n            # The cap is asked where",
    ),
    (
        "OF175 a top-up of an offline owner's seat takes the path of a key held here",
        EL,
        "    if seat_owner_kind(ceremony, name) == ops.OWNER_KIND_OFFLINE:\n        # An offline owner signs nothing for fee money: the fee wallet pays it.\n        return fee_wallet_top_up(args, operations, global_id)\n",
        "",
    ),
    (
        "OF176 the fee wallet pays for a seat whose owner key is held here",
        EL,
        '    if seat_owner_kind(ceremony, name) != ops.OWNER_KIND_OFFLINE:\n        raise lib.OpsError(\n            f"{name}\'s owner key is held on this machine: its owner pays its fee money, the "\n',
        '    if False:\n        raise lib.OpsError(\n            f"{name}\'s owner key is held on this machine: its owner pays its fee money, the "\n',
    ),
    (
        "OF177 the fee wallet pays the owner of a vacated seat",
        EL,
        '    operator = role_holder(operations, record["pool"])\n    if operator == seat.address:\n',
        '    operator = role_holder(operations, record["pool"])\n    if False:\n',
    ),
    (
        "OF178 the fee wallet pays a pool, an owner, the blackhole or the Elector",
        EL,
        "    if operator in refused:\n",
        "    if False:\n",
    ),
    (
        "OF179 the fee wallet pays the bootstrap wallet",
        EL,
        '    refused[ops.BOOTSTRAP_WALLET] = "the bootstrap wallet"\n',
        "",
    ),
    ("OF180 the fee wallet pays itself", EL, '    refused[fee] = "the fee wallet itself"\n', ""),
    (
        "OF181 the payee is not read again where the message is signed",
        EL,
        "        if fee_wallet_payee(ceremony, operations, name, fee) != operator:\n",
        "        if False:\n",
    ),
    (
        "OF182 the fee wallet pays more than it holds with its fee",
        EL,
        '        if balance < value + ops.FEE_ALLOWANCE_NANOTOS:\n            raise lib.OpsError(\n                f"the fee wallet {fee} holds',
        '        if False:\n            raise lib.OpsError(\n                f"the fee wallet {fee} holds',
    ),
    (
        "OF183 a top-up is signed by an account that is not the fee wallet",
        EL,
        "        fee_wallet_is_active(operations, ceremony, fee)\n        balance = operations.balance(fee)\n",
        "        balance = operations.balance(fee)\n",
    ),
    (
        "OF184 the fee wallet pays a frozen operator wallet",
        EL,
        "        checked.update(state=operator_wallet_state(operations, operator))\n",
        '        checked.update(state="active")\n',
    ),
    (
        "OF185 a top-up from the fee wallet is recorded before its conditions",
        EL,
        "            operations.gate(fee, args.id)\n        prerequisites()\n",
        "            operations.gate(fee, args.id)\n",
    ),
    (
        "OF186 a top-up from the fee wallet is created without --new",
        EL,
        '    if not args.new and existing is None:\n        raise lib.OpsError(f"no operation {args.id}; create a top-up with --new")\n    paths = fee_wallet_paths(ceremony)\n',
        "    paths = fee_wallet_paths(ceremony)\n",
    ),
    (
        "OF187 a top-up from the fee wallet takes --new for an operation that exists",
        EL,
        '        raise lib.OpsError(f"operation {args.id} exists; --new needs a new id")\n    if not args.new and existing is None:\n        raise lib.OpsError(f"no operation {args.id}; create a top-up with --new")\n    paths = fee_wallet_paths(ceremony)\n',
        '        pass\n    if not args.new and existing is None:\n        raise lib.OpsError(f"no operation {args.id}; create a top-up with --new")\n    paths = fee_wallet_paths(ceremony)\n',
    ),
    (
        "OF188 a dry run of a top-up from the fee wallet signs",
        EL,
        '                "`owner-fund --to-fee-wallet`"\n            )\n\n    if args.dry_run:\n',
        '                "`owner-fund --to-fee-wallet`"\n            )\n\n    if False:\n',
    ),
    (
        "OF189 the cap is asked only for a new record, not for a planned one",
        OPS,
        '        if state_of(record) in (None, "planned"):\n            self.fee_wallet_guard(op_id, params)\n',
        "        if record is None:\n            self.fee_wallet_guard(op_id, params)\n",
    ),
    (
        "OF190 the fee wallet is not known by its address file",
        OPS,
        "            if file.is_file() and not file.is_symlink():\n                data = file.read_bytes()\n",
        "            if False:\n                data = file.read_bytes()\n",
    ),
    (
        "OF191 the fee wallet is not known by its record",
        OPS,
        "                if FEE_WALLET_LABEL in recorded:\n",
        "                if False:\n",
    ),
    (
        "OF192 a fee wallet that is half made keeps every other payment waiting",
        OPS,
        "        return found\n\n    def fee_wallet_room(",
        '        if not found and os.path.lexists(self.ceremony / "secret" / "fee-wallet.pk.new"):\n            raise OperationRefused("the fee wallet is half made")\n        return found\n\n    def fee_wallet_room(',
    ),
    (
        "OF193 a sweep into the fee wallet is asked for an amount it does not have",
        OPS,
        '        if params["kind"] == "sweep":\n            raise OperationRefused(\n                f"{destination} is the fee wallet',
        '        if False:\n            raise OperationRefused(\n                f"{destination} is the fee wallet',
    ),
    (
        "OF194 the fee wallet's own message to itself is held to the cap",
        OPS,
        '        if lib.wallet_identity(params["wallet"]) in known:\n            return\n',
        "",
    ),
    (
        "OF195 a dry run of the bootstrap wallet signs a payment above the cap",
        EL,
        "        operations.fee_wallet_guard(op_id, planned)\n",
        "",
    ),
    (
        "OF196 fee-wallet makes its key before it knows its cap",
        EL,
        "    cap = fee_wallet_cap(args)\n    value = 0\n",
        "    ensure_fee_wallet(args, global_id, create=True)\n    cap = fee_wallet_cap(args)\n    value = 0\n",
    ),
    (
        "OF197 the first transfer makes the fee wallet before its cap is known",
        EL,
        "        fee_wallet_cap(args)\n        fee = ensure_fee_wallet(args, global_id, create=not args.dry_run)\n",
        "        fee = ensure_fee_wallet(args, global_id, create=not args.dry_run)\n",
    ),
    (
        "OF198 fee-wallet makes its key for a first amount above the cap",
        EL,
        "        if value <= 0 or value > cap:\n",
        "        if value <= 0:\n",
    ),
    (
        "OF199 another first amount than the planned one passes in silence",
        EL,
        '        if first is not None and first.get("value") != value:\n',
        "        if False:\n",
    ),
    (
        "OF200 a request that waits is handed over before the command is compared with it",
        EL,
        "        owner_kind, waiting = ops.OWNER_KIND_OFFLINE, exc\n",
        "        raise\n",
    ),
    (
        "OF203 the fee wallet's key gets its name before its address is recorded",
        EL,
        '        ops.crash_point(FEE_WALLET_LABEL, "derived")\n',
        '        if source != paths["key"]:\n            os.rename(waiting, paths["key"])\n            source = paths["key"]\n        ops.crash_point(FEE_WALLET_LABEL, "derived")\n',
    ),
    (
        "OF204 a key put under the fee wallet's name by hand keeps every other payment waiting",
        OPS,
        "        return found\n\n    def fee_wallet_room(",
        '        if not found and os.path.lexists(fee_wallet_files(self.ceremony)["key"]):\n            raise OperationRefused("a key without its address")\n        return found\n\n    def fee_wallet_room(',
    ),
    (
        "OF205 a key put under the fee wallet's name by hand is made a fee wallet",
        EL,
        '            if "addr" not in found or recorded is None:\n',
        "            if False:\n",
    ),
    (
        "OF206 a key that waits is replaced although its address is recorded",
        EL,
        "        elif published:\n",
        "        elif False:\n",
    ),
    (
        "OF207 a key that waits is kept although nobody knew its address",
        EL,
        '        published = "addr" in found or recorded is not None\n',
        '        published = "addr" in found or recorded is not None or "waiting" in found\n',
    ),
    (
        "OF208 records of the fee wallet that cannot be read keep every payment waiting",
        OPS,
        "        except (OSError, ValueError, lib.OpsError):\n            pass\n        try:\n",
        "        except OSError:\n            pass\n        try:\n",
    ),
]


# What the owner is handed to compare the signing screen with.
M += [
    (
        "OH1 a withdrawal of all is printed as an amount",
        OW,
        "        if value == WITHDRAW_ALL_NANOTOS:\n",
        "        if False:\n",
    ),
    (
        "OH2 the deadline is printed in this machine's local time",
        OW,
        'time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime(seconds))',
        'time.strftime("%Y-%m-%d %H:%M:%S UTC", time.localtime(seconds))',
    ),
    (
        "OH3 the sign command names paths of this machine",
        OW,
        'f"--owner-config owner-offline.json --request {REQUEST_DIR} --output {SIGNED_FILE}"',
        'f"--owner-config owner-offline.json --request {self.identity.parent / REQUEST_DIR} "\n'
        '            f"--output {self.identity.parent / SIGNED_FILE}"',
    ),
    (
        "OH4 a withdrawal is said to send what it asks the pool for",
        OW,
        '        lines.append(("paid to", f"{wallet} (this wallet)"))\n'
        '        value = order["attach_nanotos"]\n',
        '        lines.append(("paid to", f"{wallet} (this wallet)"))\n',
    ),
    (
        "OH5 a deployment is said to come back",
        OW,
        '        lines.append(("initial owner", f"{wallet} (this wallet)"))\n'
        '        bounce = "not bounceable"\n',
        '        lines.append(("initial owner", f"{wallet} (this wallet)"))\n',
    ),
    (
        "OH6 a payment by identity is said to come back",
        OW,
        '        lines.append(("recipient birth rescue key", birth["rescue_key"]))\n'
        '        bounce = "not bounceable"\n',
        '        lines.append(("recipient birth rescue key", birth["rescue_key"]))\n',
    ),
    (
        "OH7 the pool is not named",
        OW,
        '    if plan["order"] in POOL_ORDERS:\n        lines.append(("pool"',
        '    if False:\n        lines.append(("pool"',
    ),
    (
        "OH8 a transfer to the masterchain is named as one in workchain 0",
        OW,
        'SCREEN_TRANSFER_TITLES[order["recipient"].partition(":")[0]]',
        'SCREEN_TRANSFER_TITLES["0"]',
    ),
    (
        "OH9 the owner's wallet is not named",
        OW,
        '        ("wallet", wallet),\n',
        "",
    ),
    (
        "OH10 the place in the wallet's sequence is not named",
        OW,
        """        ("epoch and nonce", f"{terms['epoch']} {terms['nonce']}"),\n""",
        "",
    ),
    (
        "OH11 names are not aligned as on the screen",
        OW,
        "SCREEN_NAME_WIDTH = 20\n",
        "SCREEN_NAME_WIDTH = 24\n",
    ),
    (
        "OH12 an amount's nanotos are not padded",
        OW,
        "{nanotos % 10**9:09} TOS",
        "{nanotos % 10**9} TOS",
    ),
    (
        "OH13 the new operator is not named",
        OW,
        '        lines.append(("new operator", order["new_operator"]))\n',
        "",
    ),
    (
        "OH14 the text follows the request file beside the journal",
        OW,
        '        request = json.loads(generation.line["request_json"])\n        deadline',
        "        request = json.loads((directory / REQUEST_DIR / REQUEST_FILE).read_text())\n"
        "        deadline",
    ),
    (
        "OH15 the deadline is printed in seconds only",
        OW,
        'f"deadline {deadline} ({screen_utc(deadline)}).\\n"',
        'f"deadline {deadline}.\\n"',
    ),
    (
        "OH16 the recipient of a typed transfer is not named",
        OW,
        '    elif key == "transfer":\n        lines.append(("recipient", destination))\n',
        '    elif key == "transfer":\n        pass\n',
    ),
    (
        "OH17 the request hash is not among the lines to compare",
        OW,
        '        ("request hash", digest),\n',
        "",
    ),
    (
        "OH18 the recipient's birth keys are not printed",
        OW,
        '        lines.append(("recipient birth daily key (SHA-256)", daily))\n'
        '        lines.append(("recipient birth rescue key", birth["rescue_key"]))\n',
        "",
    ),
]


# An offline owner's wallet is of this ceremony's network: its global id and its
# AUTH namespace, at registration and on every later check of its public files.
M += [
    (
        "ON1 an owner wallet's namespace is not compared with the network's",
        EL,
        '    if identity["namespace"] != namespace:\n',
        "    if False:\n",
    ),
    (
        "ON2 an owner wallet's namespace is compared without regard to case",
        EL,
        '    if identity["namespace"] != namespace:\n',
        '    if identity["namespace"].lower() != namespace:\n',
    ),
    (
        "ON3 an owner wallet's global id is compared only where a caller names one",
        EL,
        '    if isinstance(identity["global_id"], bool) or identity["global_id"] != network_id:\n',
        "    if False:\n",
    ),
    (
        "ON4 the network of a ceremony with a genesis is still the profile's",
        EL,
        '    path = Path(ceremony) / "genesis.json"\n    if path.is_file():\n        try:\n            genesis',
        '    path = Path(ceremony) / "genesis.json"\n    if False:\n        try:\n            genesis',
    ),
    (
        "ON5 the profile a command was given is not the one compared with",
        EL,
        "    source = Path(profile) if profile is not None else lib.PROFILE_PATH\n",
        "    source = lib.PROFILE_PATH\n",
    ),
    (
        "ON6 a registration does not pass its profile on",
        EL,
        '            ceremony, name, owner, operator, wallet, global_id, getattr(args, "profile", None)\n',
        "            ceremony, name, owner, operator, wallet, global_id\n",
    ),
    (
        "ON7 a later check does not pass its profile on",
        EL,
        '        ceremony, name, owner, entry["operator"], entry["owner_wallet"], profile=profile\n',
        '        ceremony, name, owner, entry["operator"], entry["owner_wallet"]\n',
    ),
    (
        "ON8 a genesis does not check the owner wallets against its network",
        CO,
        "        elections_module().seat_owner(ceremony, seat, args.profile)\n",
        "",
    ),
    (
        "ON9 a genesis record without the tag passes for the profile's",
        EL,
        '            tag = lib.check_auth_network_tag(genesis["auth_policy"]["network_tag_hex"])\n',
        "            tag = lib.check_auth_network_tag(\n"
        '                genesis.get("auth_policy", {}).get("network_tag_hex")\n'
        '                or lib.profile_auth_network_tag(lib.load_profile())["tag"].hex()\n'
        "            )\n",
    ),
    # Before anything is paid to an offline owner, the owner's tool derives its
    # address from the identity file: the tool's answer, every path of value, and
    # what counts as established.
    (
        "OI1 the identity check is given the place of the tool's general configuration",
        OW,
        "                env=self.environment(general=False),\n",
        "                env=self.environment(),\n",
    ),
    (
        "OI2 the identity check has no time by which the tool must answer",
        OW,
        "                timeout=IDENTITY_CHECK_TIMEOUT,\n",
        "                timeout=None,\n",
    ),
    (
        "OI3 a report printed with exit status 1 is accepted",
        OW,
        "    status = done.returncode\n    if status != 0:\n",
        "    status = done.returncode\n    if status not in (0, 1):\n",
    ),
    (
        "OI4 a report printed with exit status 3 is accepted",
        OW,
        "    status = done.returncode\n    if status != 0:\n",
        "    status = done.returncode\n    if status not in (0, 3):\n",
    ),
    (
        "OI5 a second line beside the report is tolerated",
        OW,
        '    if len(lines) != 2 or lines[1] != "" or not lines[0].strip():\n',
        "    if not lines[0].strip():\n",
    ),
    (
        "OI6 the format of the report is not asked",
        OW,
        '    if report.get("report") != IDENTITY_REPORT or report.get("result") != "ok":\n',
        '    if report.get("result") != "ok":\n',
    ),
    (
        "OI7 the result of the report is not asked",
        OW,
        '    if report.get("report") != IDENTITY_REPORT or report.get("result") != "ok":\n',
        '    if report.get("report") != IDENTITY_REPORT:\n',
    ),
    (
        "OI8 a field of the report that this side does not know is tolerated",
        OW,
        "    if tuple(report) != IDENTITY_REPORT_FIELDS:\n",
        "    if not set(IDENTITY_REPORT_FIELDS) <= set(report):\n",
    ),
    (
        "OI9 the kind of a field of the report is not asked",
        OW,
        "        if not right(report[key]):\n",
        "        if False:\n",
    ),
    (
        "OI10 a key given twice in the report is read",
        OW,
        "        report = json.loads(lines[0], object_pairs_hook=_each_key_once, parse_constant=_no_constant)\n",
        "        report = json.loads(lines[0], parse_constant=_no_constant)\n",
    ),
    (
        "OI11 the tool's line of refusal is repeated as it is",
        OW,
        '    return json.dumps(lines[0][:TOOL_REASON_CHARS] if lines else "")\n',
        '    return lines[0][:TOOL_REASON_CHARS] if lines else ""\n',
    ),
    (
        "OI12 the derived address is not compared with the recorded owner",
        EL,
        '        ("derived_address", owner, f"{name}\'s recorded owner"),\n',
        "",
    ),
    (
        "OI13 the stated address is not compared with the recorded owner",
        EL,
        '        ("stated_address", owner, f"{name}\'s recorded owner"),\n',
        "",
    ),
    (
        "OI14 the identity format in the report is not compared",
        EL,
        '        ("schema", OWNER_IDENTITY_SCHEMA, "the identity format of an offline owner"),\n',
        "",
    ),
    (
        "OI15 the network in the report is not compared",
        EL,
        '        ("global_id", network_id, f"this network\'s ({source})"),\n',
        "",
    ),
    (
        "OI16 the namespace in the report is not compared",
        EL,
        '        ("namespace", namespace, f"this network\'s AUTH tag ({source})"),\n',
        "",
    ),
    (
        "OI17 the workchain in the report is not compared",
        EL,
        '        ("workchain", 0, "the workchain of an offline owner"),\n',
        "",
    ),
    (
        "OI18 the pool the tool computes is not compared with the recorded one",
        EL,
        '            [{"name": name, "initial_operator": operator, "address": pool}],\n',
        '            [dict(p, address=pool) for p in report["pools"]][:1] or [{}],\n',
    ),
    (
        "OI19 more than the seat's one pool is accepted",
        EL,
        '            [{"name": name, "initial_operator": operator, "address": pool}],\n',
        '            [{"name": name, "initial_operator": operator, "address": pool}] * len(report["pools"]),\n',
    ),
    (
        "OI20 a wallet paid for the first time may have changed its authority",
        EL,
        '        wanted += [("initial_authority", True, unused), ("candidate", False, unused)]\n',
        '        wanted += [("candidate", False, unused)]\n',
    ),
    (
        "OI21 a wallet paid for the first time may have a pending change",
        EL,
        '        wanted += [("initial_authority", True, unused), ("candidate", False, unused)]\n',
        '        wanted += [("initial_authority", True, unused)]\n',
    ),
    (
        "OI22 a file or tool changed during the check passes",
        EL,
        "    if after != before:\n",
        "    if False:\n",
    ),
    (
        "OI23 the same success is written again by every run",
        EL,
        "    if entry not in owner_identity_checks(ceremony):\n",
        "    if True:\n",
    ),
    (
        "OI24 what was established for another content of the identity file still counts",
        OPS,
        '        and line.get("identity_sha256") == digest\n',
        "",
    ),
    (
        "OI25 what was established for another record of the seat still counts",
        OPS,
        "        and all(line.get(key) == seat[key] for key in OWNER_IDENTITY_CHECK_KEYS)\n",
        '        and line.get("seat") == seat["seat"]\n',
    ),
    (
        "OI26 a line whose report derives another address counts",
        OPS,
        '        and line.get("identity_sha256") == digest\n        and line["report"].get("derived_address") == seat["owner"]\n',
        '        and line.get("identity_sha256") == digest\n',
    ),
    (
        "OI27 a key held here signs for an unestablished offline owner",
        OPS,
        "            self.fee_wallet_guard(op_id, params)\n            self.offline_owner_guard(params)\n        if record is None:",
        "            self.fee_wallet_guard(op_id, params)\n        if record is None:",
    ),
    (
        "OI28 registration does not ask the owner's tool",
        EL,
        '        if not getattr(args, "owner_tosctl", None):\n',
        "        if False:\n",
    ),
    (
        "OI29 registration holds the wallet to no first payment's terms",
        EL,
        "            first_funding=ops.first_payment_is_due(\n                ceremony, owner_seat_record(ceremony, name, proposed)\n            ),\n",
        "            first_funding=False,\n",
    ),
    (
        "OI30 registration records nothing of what the tool derived",
        EL,
        "        record_owner_identity(ceremony, derived)\n",
        "",
    ),
    (
        "OI31 an onboarding over SSH asks the tool only after the operator was paid",
        EL,
        '        args, operations, name, "onboard", [f"deploy-pool-{name}", f"principal-{name}"]\n    )\n    before_an_offline_owner_is_funded(args, name, owner_kind)\n',
        '        args, operations, name, "onboard", [f"deploy-pool-{name}", f"principal-{name}"]\n    )\n',
    ),
    (
        "OI32 an onboarding without a host asks the tool only after the operator was paid",
        EL,
        '        args, operations, name, "onboard --no-host", [f"deploy-pool-{name}", f"principal-{name}"]\n    )\n    before_an_offline_owner_is_funded(args, name, owner_kind)\n',
        '        args, operations, name, "onboard --no-host", [f"deploy-pool-{name}", f"principal-{name}"]\n    )\n',
    ),
    (
        "OI33 the first funding itself does not ask the tool",
        EL,
        "    if ops.first_payment_is_due(ceremony, owner_seat_record(ceremony, name)):\n        # Before the bootstrap wallet signs: the tool derives the address from the\n",
        "    if False:\n        # Before the bootstrap wallet signs: the tool derives the address from the\n",
    ),
    (
        "OI34 a check before the first payment does not hold the wallet to its terms",
        EL,
        "        first_funding=ops.first_payment_is_due(ceremony, owner_seat_record(ceremony, seat.name)),\n",
        "        first_funding=False,\n",
    ),
    (
        "OI35 a line of a later use lets the first payment through",
        OPS,
        '    if first_payment_is_due(ceremony, seat):\n        of_file = [line for line in of_file if shows_a_wallet_never_used(line["report"])]\n',
        '    if False:\n        of_file = [line for line in of_file if shows_a_wallet_never_used(line["report"])]\n',
    ),
    (
        "OI36 the second payment does not ask the tool",
        EL,
        '        if not settled(f"{SECOND_FUND_STEP}-{name}"):\n            establish_owner_identity(args, seat_owner(Path(args.ceremony), name))\n',
        "        if False:\n            establish_owner_identity(args, seat_owner(Path(args.ceremony), name))\n",
    ),
    (
        "OI37 an order after a rewritten identity file does not ask the tool",
        EL,
        "    owner_identity_is_current(args, seat)\n    plan = offline_order_plan(",
        "    plan = offline_order_plan(",
    ),
    (
        "OI38 a seat whose owner is not established counts as standing",
        EL,
        "                and owner_identity_unestablished(ceremony, name) is not None\n            ):\n",
        "                and False\n            ):\n",
    ),
    (
        "OI39 the manifest admits an owner whose address nobody derived",
        CO,
        "        elections.seat_owner(ceremony, seat, profile)\n        owner_address_established(ceremony, seat)\n",
        "        elections.seat_owner(ceremony, seat, profile)\n",
    ),
    (
        "OI40 a genesis admits an owner whose address is not established",
        CO,
        "        elections_module().seat_owner(ceremony, seat, args.profile)\n        owner_address_established(ceremony, seat)\n",
        "        elections_module().seat_owner(ceremony, seat, args.profile)\n",
    ),
    (
        "OI41 what a registration records of the tool's answer is refused before the manifest",
        CO,
        '    "owner-identity-checks.jsonl",\n',
        "",
    ),
    (
        "OI42 a later payment holds the owner to a first payment's terms",
        EL,
        "        first_funding=ops.first_payment_is_due(ceremony, owner_seat_record(ceremony, seat.name)),\n",
        "        first_funding=True,\n",
    ),
    (
        "OI43 the wallet version in the report is not compared",
        EL,
        '            "wallet_version",\n            owner_orders.IDENTITY_FORMATS[OWNER_IDENTITY_SCHEMA][0],\n            "the wallet version of that format",\n',
        '            "wallet_version",\n            report["wallet_version"],\n            "the wallet version of that format",\n',
    ),
    (
        "OI44 a signed message is sent again to an unestablished offline owner",
        OPS,
        '            self.offline_owner_guard(record, "sent again")\n',
        "",
    ),
    (
        "OI45 a dry run signs for an unestablished offline owner",
        EL,
        "        operations.offline_owner_guard(planned)\n",
        "",
    ),
    (
        "OI46 the pool of an offline owner is paid whatever its owner's identity",
        OPS,
        '            ("pool", "pool (it pays out to the seat\'s offline owner alone)"),\n',
        "",
    ),
    (
        "OI47 the wallet of an offline owner is paid whatever its identity",
        OPS,
        '            ("owner", "offline owner"),\n',
        "",
    ),
    (
        "OI48 an address written in another case is another address",
        OPS,
        "        found = offline_owner_payees(self.ceremony).get(destination.lower())\n",
        "        found = offline_owner_payees(self.ceremony).get(destination)\n",
    ),
    (
        "OI49 a first payment passes with a line that shows a changed authority",
        OPS,
        '    return report.get("initial_authority") is True and report.get("candidate") is False\n',
        '    return report.get("candidate") is False\n',
    ),
    (
        "OI50 a first payment passes with a line that shows a pending change",
        OPS,
        '    return report.get("initial_authority") is True and report.get("candidate") is False\n',
        '    return report.get("initial_authority") is True\n',
    ),
    (
        "OI51 a line of another tool counts for a command that has the tool",
        OPS,
        '        of_file = [line for line in of_file if line["tool_sha256"] == tool_sha256]\n',
        "",
    ),
    (
        "OI52 a line that names no tool counts",
        OPS,
        '        and isinstance(line.get("tool_sha256"), str)\n        and SHA256_HEX.match(line["tool_sha256"])\n',
        "",
    ),
    (
        "OI53 the first payment never counts as due",
        OPS,
        "    return first_payment(ceremony, seat) is None\n",
        "    return False\n",
    ),
    (
        "OI54 a journal that cannot be read counts as a settled first payment",
        OPS,
        '    except lib.OpsError:\n        return None\n    if (\n        state_of(record) != "settled"\n',
        '    except lib.OpsError:\n        return {}\n    if (\n        state_of(record) != "settled"\n',
    ),
    (
        "OI55 a command with the tool never asks it again",
        EL,
        "    if ops.owner_identity_unestablished(Path(args.ceremony), seat.name, made_by) is not None:\n",
        "    if False:\n",
    ),
    (
        "OI56 a command with the tool takes the line of any tool",
        EL,
        "    made_by = owner_tool(args, seat).sha256() if given else None\n",
        "    made_by = None\n",
    ),
    (
        "OI57 a line whose report states another address counts",
        OPS,
        '        and line["report"].get("stated_address") == seat["owner"]\n        and isinstance(line.get("tool_sha256"), str)\n',
        '        and isinstance(line.get("tool_sha256"), str)\n',
    ),
    (
        "OI58 the entry of an onboarding does not ask the tool before the first payment",
        EL,
        "    if ops.first_payment_is_due(ceremony, owner_seat_record(ceremony, name)):\n        establish_owner_identity(args, seat_owner(ceremony, name))\n",
        "    if False:\n        establish_owner_identity(args, seat_owner(ceremony, name))\n",
    ),
    (
        "OI59 a step of that name that is not settled counts as the first payment",
        OPS,
        '        state_of(record) != "settled"\n        or not isinstance(record.get("destination"), str)\n',
        '        not isinstance((record or {}).get("destination"), str)\n',
    ),
    (
        "OI60 a settled record of another kind counts as the first payment",
        OPS,
        '    payer = (record.get("kind"), record.get("wallet"))\n',
        '    payer = ("fund", record.get("wallet"))\n',
    ),
    (
        "OI61 a payment by another wallet counts as the first payment",
        OPS,
        '    if payer == ("fund", BOOTSTRAP_WALLET):\n',
        '    if payer[0] == "fund":\n',
    ),
    (
        "OI62 a settled payment to another account counts as the first payment",
        OPS,
        '        or record["destination"].lower() != seat["owner"].lower()\n',
        "",
    ),
    (
        "OI63 a record without the transactions of its settlement counts as the first payment",
        OPS,
        "        isinstance(evidence.get(key), str) and evidence[key] for key in needed\n",
        "        True for key in needed\n",
    ),
    (
        "OI64 the first payment need not be signed on the check it names",
        OPS,
        "            and all(line.get(key) == signed_on[key] for key in OWNER_IDENTITY_CHECK_HASHES)\n",
        "",
    ),
    (
        "OI65 the check a first payment was signed on need not show a wallet never used",
        OPS,
        '            and shows_a_wallet_never_used(line["report"])\n',
        "",
    ),
    (
        "OI66 the check a first payment was signed on may be another seat's",
        OPS,
        '            and line.get("seat") == seat["seat"]\n',
        "",
    ),
    (
        "OI67 the check a first payment was signed on may be of another owner",
        OPS,
        '            and line.get("owner") == seat["owner"]\n',
        "",
    ),
    (
        "OI68 the signed line does not name the check a payment was signed on",
        OPS,
        "                extra[OWNER_IDENTITY_CHECK_FIELD] = checked\n",
        "                pass\n",
    ),
    (
        "OI69 a new attempt takes over the check its failed predecessor was signed on",
        OPS,
        "                    OWNER_IDENTITY_CHECK_FIELD,\n",
        "",
    ),
    (
        "OI70 a first payment's check may name more than its two hashes",
        OPS,
        "    if not isinstance(signed_on, dict) or set(signed_on) != set(OWNER_IDENTITY_CHECK_HASHES):\n",
        "    if not isinstance(signed_on, dict) or not set(signed_on) >= set(OWNER_IDENTITY_CHECK_HASHES):\n",
    ),
    (
        "OI71 the message is signed without the guard being asked again",
        OPS,
        "            checked = self.offline_owner_guard(params)\n",
        "            checked = None\n",
    ),
    (
        "OI72 the review of signing and sending sites passes a site nobody listed",
        IDENTITY_TESTS,
        "        if found.get(site, 0) != expected:\n",
        "        if found.get(site, 0) < expected:\n",
    ),
    (
        "SR1 a settled step is not compared with what its name says",
        EL,
        "            operations.settled_as(label, plans)\n",
        "            del plans\n",
    ),
    (
        "SR2 a settled record that differs from its step counts as the step",
        OPS,
        "        if differences:\n",
        "        if False:\n",
    ),
    (
        "SR3 a settled record without the evidence of its settlement counts",
        OPS,
        "        if unproven:\n",
        "        if False:\n",
    ),
    (
        "SR4 a settled record needs no transaction of its wallet",
        OPS,
        '    wanted = ["wallet_tx"]\n',
        "    wanted = []\n",
    ),
    (
        "SR5 a settled record needs no transaction of its destination",
        OPS,
        '    if record.get("wallet") != record.get("destination"):\n        wanted.append("destination_tx")\n',
        "",
    ),
    (
        "SR6 an owner's order counts without its request",
        OPS,
        '        missing = [] if isinstance(request, str) and request else ["request_hash"]\n',
        "        missing = []\n",
    ),
    (
        "SR7 an owner's order counts without the tool's result",
        OPS,
        '        return missing if record.get("result") is not None else [*missing, "result"]\n',
        "        return missing\n",
    ),
    (
        "SR8 a settled record counts for a step the seat does not have",
        OPS,
        "        if not plans:\n",
        "        if False:\n",
    ),
    (
        "SR9 a bootstrap funding of another kind counts as the step",
        EL,
        '        return {"kind": "fund", "wallet": BOOTSTRAP_WALLET, "destination": to, "value": value}\n',
        '        return {"wallet": BOOTSTRAP_WALLET, "destination": to, "value": value}\n',
    ),
    (
        "SR10 a funding by another wallet counts as the step",
        EL,
        '        return {"kind": "fund", "wallet": BOOTSTRAP_WALLET, "destination": to, "value": value}\n',
        '        return {"kind": "fund", "destination": to, "value": value}\n',
    ),
    (
        "SR11 a funding of another account counts as the step",
        EL,
        '        return {"kind": "fund", "wallet": BOOTSTRAP_WALLET, "destination": to, "value": value}\n',
        '        return {"kind": "fund", "wallet": BOOTSTRAP_WALLET, "value": value}\n',
    ),
    (
        "SR12 a funding of another amount counts as the step",
        EL,
        '        return {"kind": "fund", "wallet": BOOTSTRAP_WALLET, "destination": to, "value": value}\n',
        '        return {"kind": "fund", "wallet": BOOTSTRAP_WALLET, "destination": to}\n',
    ),
    (
        "SR13 an owner's message of another kind counts as the step",
        EL,
        '            return {"kind": kind, "wallet": owner, "destination": pool, "value": value}\n',
        '            return {"wallet": owner, "destination": pool, "value": value}\n',
    ),
    (
        "SR14 a message of another wallet counts as the owner's step",
        EL,
        '            return {"kind": kind, "wallet": owner, "destination": pool, "value": value}\n',
        '            return {"kind": kind, "destination": pool, "value": value}\n',
    ),
    (
        "SR15 an owner's message to another account counts as the step",
        EL,
        '            return {"kind": kind, "wallet": owner, "destination": pool, "value": value}\n',
        '            return {"kind": kind, "wallet": owner, "value": value}\n',
    ),
    (
        "SR16 an owner's message of another amount counts as the step",
        EL,
        '            return {"kind": kind, "wallet": owner, "destination": pool, "value": value}\n',
        '            return {"kind": kind, "wallet": owner, "destination": pool}\n',
    ),
    (
        "SR17 a record of another kind counts as the owner's activation",
        EL,
        '        return [{"kind": "activate-owner", "wallet": owner, "destination": owner, "value": 0}]\n',
        '        return [{"wallet": owner, "destination": owner, "value": 0}]\n',
    ),
    (
        "SR18 another wallet's record counts as the owner's activation",
        EL,
        '        return [{"kind": "activate-owner", "wallet": owner, "destination": owner, "value": 0}]\n',
        '        return [{"kind": "activate-owner", "destination": owner, "value": 0}]\n',
    ),
    (
        "SR19 a message to another account counts as the owner's activation",
        EL,
        '        return [{"kind": "activate-owner", "wallet": owner, "destination": owner, "value": 0}]\n',
        '        return [{"kind": "activate-owner", "wallet": owner, "value": 0}]\n',
    ),
    (
        "SR20 a message with a value counts as the owner's activation",
        EL,
        '        return [{"kind": "activate-owner", "wallet": owner, "destination": owner, "value": 0}]\n',
        '        return [{"kind": "activate-owner", "wallet": owner, "destination": owner}]\n',
    ),
    (
        "SR21 a pool that began as a standby is held to a seat's first funding",
        EL,
        "    amounts = lib.pool_amounts(profile, team, began_as_standby)\n",
        "    amounts = lib.pool_amounts(profile, team)\n",
    ),
    (
        "SR22 a promoted standby's principal is held to a standby's amounts",
        EL,
        '    seat_principal = lib.pool_amounts(profile, team)["principal"]\n',
        '    seat_principal = amounts["principal"]\n',
    ),
    (
        "SR23 the steps of an onboarding are read by their state alone",
        EL,
        '        return state(name, step[: -len(suffix)]) == "settled"\n',
        '        return ops.state_of(operations.journal.record(operations.journal.newest(step))) == "settled"\n',
    ),
    (
        "SR24 a standby is ready by the state of its steps alone",
        EL,
        '        if state(name, step) != "settled":\n            raise lib.OpsError(\n                f"standby {name} is not ready: {step}-{name} is not settled',
        '        if ops.state_of(operations.journal.record(operations.journal.newest(f"{step}-{name}"))) != "settled":\n            raise lib.OpsError(\n                f"standby {name} is not ready: {step}-{name} is not settled',
    ),
    (
        "SR25 a principal is returned on the state of the first principal alone",
        EL,
        '    journal = operations.journal\n    if onboarding_state(args, operations, name, "principal") != "settled":\n',
        '    journal = operations.journal\n    if ops.state_of(journal.record(journal.newest(f"principal-{name}"))) != "settled":\n',
    ),
    (
        "SR26 a settled deployment under the step's name is taken as the host's",
        EL,
        '        if state == "settled" and settled(op_id):\n',
        '        if state == "settled":\n',
    ),
    (
        "SR27 a step of another seat is asked of this one",
        EL,
        "        if not step.endswith(suffix):\n",
        "        if False:\n",
    ),
    (
        "SR28 the step that would run is not compared with its record",
        OPS,
        "        mismatch = plan_differences(record, params)\n",
        "        mismatch = {}\n",
    ),
    (
        "SR29 an offline return is prepared on the state of the first principal alone",
        EL,
        '            if onboarding_state(args, operations, name, "principal") != "settled":\n                raise lib.OpsError(f"{name} never had',
        '            if ops.state_of(journal.record(journal.newest(f"principal-{name}"))) != "settled":\n                raise lib.OpsError(f"{name} never had',
    ),
    (
        "SR30 a unit counts as given by the state of a principal's record alone",
        EL,
        '    given = [state(name, step) == "settled" for step in ("principal", SECOND_PRINCIPAL_STEP)]\n',
        '    given = [ops.state_of(operations.journal.record(operations.journal.newest(f"{step}-{name}"))) == "settled" for step in ("principal", SECOND_PRINCIPAL_STEP)]\n',
    ),
    (
        "SR31 the second unit that waits is released by the state of a record alone",
        EL,
        "    deposited = state(name, SECOND_PRINCIPAL_STEP)\n",
        '    deposited = ops.state_of(journal.record(journal.newest(f"{SECOND_PRINCIPAL_STEP}-{name}")))\n',
    ),
    (
        "SR32 the funding of the second unit is read by its state alone",
        EL,
        '    unsent = state(name, SECOND_FUND_STEP) in (None, "planned", "failed")\n',
        '    unsent = funded is None or funded["state"] in ("planned", "failed")\n',
    ),
    (
        "SR33 the sweep reads a standby's funding by its state alone",
        EL,
        '                if step_state(name, step) != "settled":\n                    raise lib.OpsError(\n                        f"standby {name}: operation',
        '                if ops.state_of(journal.record(journal.newest(f"{step}-{name}"))) != "settled":\n                    raise lib.OpsError(\n                        f"standby {name}: operation',
    ),
    (
        "SR34 the sweep reads a late promoted standby's steps by their state alone",
        EL,
        '                if step_state(name, step) != "settled":\n                    raise lib.OpsError(\n                        f"promoted standby {name}: operation',
        '                if ops.state_of(journal.record(journal.newest(f"{step}-{name}"))) != "settled":\n                    raise lib.OpsError(\n                        f"promoted standby {name}: operation',
    ),
    (
        "SR35 the sweep reads a pool's onboarding by the state of its records alone",
        EL,
        '            if step_state(name, step) != "settled":\n                op_id = journal.newest(',
        '            if ops.state_of(journal.record(journal.newest(f"{step}-{name}"))) != "settled":\n                op_id = journal.newest(',
    ),
    (
        "SR36 a pool whose records are not its steps cannot be excluded from the sweep",
        EL,
        "        begun = any(\n",
        "        [step_state(name, step) for step in ONBOARDING_STEPS]\n        begun = any(\n",
    ),
    (
        "SR37 a seat whose first principal failed counts as one that can stand",
        EL,
        '                if sent == "failed":\n                    continue\n',
        "                if False:\n                    continue\n",
    ),
    (
        "SR38 a seat counts by a settled record that is not its first principal",
        EL,
        '                try:\n                    step_state(name, "principal")\n                except ops.OperationRefused:\n                    continue\n',
        "",
    ),
    (
        "PL4 plan takes a profile whose AUTH tag is not the hash of its rule",
        CO,
        "    lib.profile_auth_network_tag(profile)\n    intake = getattr(args",
        "    intake = getattr(args",
    ),
]


def suite(env: dict) -> subprocess.CompletedProcess:
    # The check of the patterns fails on every mutant: it would hide the survivors.
    skipped = f"--ignore={W / 'tests/test_mutant_patterns.py'}"
    options = ["-q", "-x", "-p", "no:cacheprovider", skipped]
    return subprocess.run(
        [sys.executable, "-m", "pytest", *options, str(W / "tests")],
        capture_output=True,
        text=True,
        env=env,
        cwd=W.parent,
        timeout=300,
    )


def last_line(result: subprocess.CompletedProcess) -> str:
    out = result.stdout.strip()
    return out.splitlines()[-1] if out else result.stderr[-200:]


def main(only: list[str]) -> int:
    if not os.environ.get("TOS_ROOT"):
        print("TOS_ROOT is not set", file=sys.stderr)
        return 2
    env = dict(os.environ)
    labels = [label.split()[0] for label, *_ in M]
    duplicated = sorted({x for x in labels if labels.count(x) > 1})
    if duplicated:
        print(f"FAIL: duplicate labels {duplicated}")
        return 1
    seen: dict = {}
    for label, path, old, new in M:
        key = (path, old, new)
        if key in seen:
            print(f"FAIL: {label} is identical to {seen[key]}")
            return 1
        seen[key] = label
    unknown = [x for x in only if x not in labels]
    if unknown:
        print(f"FAIL: no mutants {unknown}")
        return 1
    chosen = [m for m in M if not only or m[0].split()[0] in only]
    broken = []
    for label, path, old, _ in chosen:
        count = path.read_text().count(old)
        if count != 1:
            broken.append(f"{label}: pattern occurs {count} times in {path.name}")
    if broken:
        print("FAIL: patterns that do not match exactly once:")
        print("\n".join(f"  {b}" for b in broken))
        return 1
    # A mutant that does not compile only breaks collection: it proves nothing.
    uncompiled = []
    for label, path, old, new in chosen:
        mutated = path.read_text().replace(old, new)
        if path.suffix == ".py":
            try:
                ast.parse(mutated, filename=str(path))
            except SyntaxError as exc:
                uncompiled.append(f"{label}: {exc.msg} at line {exc.lineno}")
        elif path.suffix == ".sh":
            check = subprocess.run(["bash", "-n"], input=mutated, capture_output=True, text=True)
            if check.returncode != 0:
                uncompiled.append(f"{label}: bash -n: {check.stderr.strip()}")
    if uncompiled:
        print("FAIL: mutants that do not compile:")
        print("\n".join(f"  {u}" for u in uncompiled))
        return 1
    baseline = suite(env)
    if baseline.returncode != 0:
        print(f"FAIL: the unmutated suite is not green -- {last_line(baseline)}")
        return 1
    survivors, invalid = [], []
    for label, path, old, new in chosen:
        original = path.read_text()
        try:
            path.write_text(original.replace(old, new))
            try:
                result = suite(env)
                verdict, tail = classify(result), last_line(result)
            except subprocess.TimeoutExpired:
                verdict, tail = "INVALID", "timeout"
        finally:
            path.write_text(original)
        if verdict == "SURVIVED":
            survivors.append(label)
        elif verdict == "INVALID":
            invalid.append(label)
        print(f"{label}: {verdict} -- {tail}", flush=True)
    red = len(chosen) - len(survivors) - len(invalid)
    print(f"{red} of {len(chosen)} red; survivors: {survivors}; invalid: {invalid}")
    return 1 if survivors or invalid else 0


def classify(result: subprocess.CompletedProcess) -> str:
    """RED only for pytest's "tests failed" exit with a failed test reported.
    Exits 2-5 (interrupted, internal error, usage error, nothing collected) and
    collection errors say nothing about the mutant's sensitivity."""
    if result.returncode == 0:
        return "SURVIVED"
    summary = last_line(result)
    if result.returncode == 1 and FAILED.search(summary) and not ERRORS.search(summary):
        return "RED"
    return "INVALID"


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
