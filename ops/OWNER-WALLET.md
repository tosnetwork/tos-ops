# A seat whose pool owner signs on an offline machine

This manual is for two readers:

- the **operator of the coordinator**, who runs `tos-elections.py` on the
  coordinator, and
- the **owner**, who holds the offline signing machine and the wallet's 24 words.

It covers a seat that `pools.json` records with `owner_kind` `quantum-offline`:
its pool owner is a wallet in workchain 0 whose keys are never on the
coordinator. Every order of that owner is signed on the owner's own machine with
the wallet's own tool, `tosctl wallet owner`. For a seat whose owner key is held
on the coordinator (every seat without `owner_kind`), nothing here applies: use
[CEREMONY.md](CEREMONY.md).

A word on names. CEREMONY.md and the script's help call the key of an ordinary
seat's owner "the owner's offline key": it is kept on the coordinator and signs
there. In this manual "offline owner" always means the other thing: an owner
whose keys are on a machine of their own, without a network.

The tool itself (its files, its signing ledger, its keys, a pause, a lock, new
keys, a frozen account) is described by its own help and by
`doc/wallet-quantum-self-pay.md` of the node's source tree. This manual does not
repeat that text; it says where the coordinator's commands meet it.

## Contents

1. [What is where, and who is trusted with what](#1-what-is-where-and-who-is-trusted-with-what)
2. [The cycle: prepare, carry, sign, carry back, submit](#2-the-cycle-prepare-carry-sign-carry-back-submit)
3. [Register the seat](#3-register-the-seat)
4. [Onboarding: `onboard` and `second-unit`](#4-onboarding-onboard-and-second-unit)
5. [Withdraw, return principal, change the operator](#5-withdraw-return-principal-change-the-operator)
6. [Owner transfers, the fee wallet and top-ups](#6-owner-transfers-the-fee-wallet-and-top-ups)
7. [When things go wrong](#7-when-things-go-wrong)
8. [A hung owner tool and the journal lock](#8-a-hung-owner-tool-and-the-journal-lock)
9. [Limits](#9-limits)

### What a seat with an offline owner can do

`tos-elections.py` refuses every owner operation of such a seat that is not
in its table of enabled operations. This table says which sections of the manual
describe commands that run today. `ops/tests/test_owner_manual.py` compares
it with the script, so it cannot stay behind.

<!-- enabled-operations: keep in step with OFFLINE_OWNER_OPERATIONS -->

| Operation | Section | Enabled |
| --- | --- | --- |
| `onboard` | 4 | yes |
| `onboard --no-host` | 4 | yes |
| `second-unit` | 4 | yes |
| `withdraw` | 5 | yes |
| `return-principal` | 5 | yes |
| `change-validator` | 5 | yes |
| `owner-fund` | 6 | yes |
| `top-up` | 6 | yes |
| `vacate` | 5 | yes |

<!-- /enabled-operations -->

An owner operation that is not in the table is refused with `... is not
available yet for a seat with an offline owner ...; nothing was signed, sent or
recorded`.

The team's own pool and the pool of an external seat may have an offline owner.
A standby pool may not, and `promote` is not available: see [Limits](#9-limits).
On the main network a pool that is made after genesis always has an offline
owner: the commands make no new owner key on the coordinator there.

## 1. What is where, and who is trusted with what

| Place | Holds | Never holds |
| --- | --- | --- |
| Paper, with the owner | the wallet's 24 words: the only backup, and both keys of the wallet | |
| Offline signing machine, with the owner | the daily key, and only that key, in the tool's local vault, received in a transfer file; the tool; the wallet's identity file; the offline owner configuration (`owner-offline.json`); the tool's signing ledger | a network connection; the rescue key; the 24 words, in a file or typed, at any time |
| Rescue machine: a second offline machine, with the owner | the rescue key in a vault of its own; the tool; the identity file; an owner configuration and a signing ledger of its own. The wallet is made here, so it holds both keys until the daily key is handed over (section 3), and both new keys while a migration is made (section 7) | a network connection; the wallet's daily key once it is handed over |
| Coordinator | the tool (for `prepare` and `submit` only); the wallet's **public** identity file and the online owner configuration; the request directories; the operations journal; the tool's online ledger | any key of the owner wallet, its 24 words, a vault for it |

What the coordinator's commands do and do not do:

- They run two commands of the tool, `prepare` and `submit`, and never `sign`.
  The tool is started with a reduced environment (`PATH`, `HOME`, `LANG`,
  `TMPDIR`, and `CONFIG_PATH` when `--owner-tosctl-config` is given), so it gets
  no vault from the coordinator's environment.
- They never make, look for or accept a key of the owner. `pool
  --quantum-owner` refuses a seat that already has an owner key on the
  coordinator, and a step that would make or use one is refused with `... has no
  owner key on this machine; nothing was made, signed, sent or recorded`.
- **They establish that the registered address follows from the keys in the
  identity file, and not that the owner holds those keys.** An identity file
  states its wallet's address, and only the owner's tool can compute that
  address from the wallet id, the network and the two birth keys. Before
  anything is paid to the owner, the coordinator has the tool derive it
  (`check-identity`, section 3) and refuses unless it is the registered address.
  Value sent to a stated address that the keys do not give would be out of
  their reach. Who holds the keys is still not proven: the first proof of
  possession is the first order that the wallet executes; until then the
  bootstrap wallet's funding rests on the person who placed the files having
  placed the owner's own.

Whether a request was signed, used, expired or executed is always the tool's
answer. The journal on the coordinator records how far a piece of business has
come and what the tool said; it draws no conclusion of its own, and the local
clock decides nothing.

### What the coordinator checks before it hands a request to the owner

A request is handed over (the sign command is printed) only when all of this
holds. Otherwise either nothing is prepared, or the request that the tool wrote
is recorded and held back: `generation N of OP is not to be signed or sent:
...`, or `... is not handed to the owner: ...`. A request that was held back is
never sent, also when a signed file for it turns up.

- No other operation of the same owner wallet is unfinished (one request of a
  wallet is out at a time).
- The command's own conditions held when the request was prepared (amounts,
  balances, the pool's code and roles on both validators, election windows: the
  same conditions as for a seat whose key is held on the coordinator). They are
  checked before a request is prepared and again before a signed order is sent,
  **not at every hand-over**: a later run that finds the request still open and
  unsigned prints the same text again without asking them anew.
- The request file has the known form and names this operation.
- Its order is the planned one, field for field. For a withdrawal and a change
  of operator this includes the value the tool attaches (0.5 TOS and 0.2 TOS,
  the tool's defaults; the coordinator never passes another).
- It does not ask for the rescue key's signature. No command here does.
- The tool ended with exit status 0, and the request hash and the deadline it
  printed are those of the file. The request hash is computed on the coordinator
  from the file, not taken from the tool's output.
- For an order to the pool: the line `pool <name> <address>` that the tool
  printed names the seat's recorded pool, which is the address derived from the
  recorded owner, the recorded operator and the pinned pool code.
- The request stands at the next place of the wallet's sequence that the journal
  expects (one past the last order the journal knows as used). If not, the
  wallet was used without this journal: see
  [The wallet was used elsewhere](#the-wallet-was-used-elsewhere).

### What the coordinator checks before it sends a signed order

- First, with a `submit` that sends nothing, what became of the request. Only
  the answer `open` (not used, deadline not passed) lets a run go on to send.
- `signed.json` is a regular file in the generation's directory.
- The request was not withheld, and it still stands at the expected place of the
  wallet's sequence.
- The command's own conditions hold **again, now**.
- Every `submit` names the request hash of the generation it is for
  (`--expect-request`). The tool refuses a signed file that holds another
  request before it reads its ledger or sends anything, so a signed file placed
  in the wrong directory, or one of an earlier generation, sends nothing.

A result is accepted only when its one JSON line names this operation, this
request hash and the planned order, and agrees with the tool's exit status. A
`confirmed` result must carry the amounts of the plan, and then the command's
own reading must agree as well (for a deposit: the tool reports exactly the
planned amount as credited, and both validators read the recorded pool active,
with the pinned code and the expected roles). Anything else leaves the operation
as it is and is never taken for success.

## 2. The cycle: prepare, carry, sign, carry back, submit

Every order of the owner takes **two runs of the same coordinator command**,
with the owner's signature between them: the first prepares the request, the
second sends the signed order and, when the chain answers in time, settles it in
the same run. Further runs are needed only while something waits.

| # | Where | Who | What |
| --- | --- | --- | --- |
| 1 | coordinator | operator | Runs the command. It checks, has the tool prepare a request, prints what to carry and the sign command, and ends with **exit status 3**. |
| 2 | removable media | owner | Carries the request directory to the signing machine. |
| 3 | signing machine | owner | Runs `sign`, compares the screen (below), types the operation id. |
| 4 | removable media | owner | Carries the signed file back. |
| 5 | coordinator | operator | Places the signed file as `signed.json` in the generation's directory and runs **the same command again**. It looks, checks again, sends, and records the result. |

A run that cannot finish because the chain has not answered yet also ends with
exit status 3; run it again.

### Shell variables used below

```bash
S=/opt/tos-testnet/scripts/tos-elections.py
C=(--ceremony ./ceremony --tos-root "$TOS_ROOT" --fift "$TOS_ROOT/build/crypto/fift"
   --rpc <RPC_URL> --confirm-rpc <CONFIRM_RPC_URL>)   # two team nodes, as in CEREMONY.md §8.1
# The owner wallet's tool on the coordinator, built with the wallet commands,
# and its general configuration file (the tool's submit needs its chain_rpc section).
OWNER_TOSCTL=<PATH_TO_TOSCTL>
O=(--owner-tosctl "$OWNER_TOSCTL" --owner-tosctl-config <TOSCTL_CONFIG_FILE>)
```

`--owner-tosctl PATH` is required for every command that asks the tool for an
order, and for every command that pays the owner wallet or records it: the tool
derives the wallet's address first (section 3). The other options of the tool:

| Option | Meaning |
| --- | --- |
| `--owner-tosctl-config FILE` | the tool's general configuration file; passed to the tool as `CONFIG_PATH`. Without it the tool looks for `tosctl-config.json` in the current directory |
| `--valid-for SECONDS` | how long a request stays valid for signing; the tool's default (1,800 s) when not given. The tool accepts 600 to 3,600 s and nothing else (`the validity must be between 600 and 3600 s`) |
| `--owner-new-ledger` | lets the tool start its ledger with this request. Only for a wallet of which no earlier signature can still be used; read the tool's own text on its signing ledger first |

These options are refused for a seat whose owner key is held on the coordinator.
The SHA-256 of the tool's executable is written into the journal with every
request and every sending run.

### Files and directories

All below the ceremony directory:

```
owner-wallets/<WALLET>/wallet-identity.json   the wallet's public identity file (placed by a person)
owner-wallets/<WALLET>/owner-online.json      the online owner configuration (placed by a person)
owner-identity-checks.jsonl                   one line for every identity file from which the tool derived a seat's owner address, append only
owner-requests/<operation>/g<N>/request/      generation N of the operation: the request directory the tool wrote
owner-requests/<operation>/g<N>/signed.json   the signed order, placed by a person
operations/<operation>.jsonl                  the journal of the operation, append only
operations/.lock                              the journal lock (never delete or replace it; section 8)
owner-seen/<address with : as _>.jsonl        a person's records that the wallet was used elsewhere
```

An **operation** is one attempt at a piece of business under one name. The name
is also the tool's `--operation`, so it is at most 64 letters, digits, dots,
underscores and dashes; a longer one is refused when it is planned, never
shortened.

Under one name the tool may be asked for several requests one after the other,
the **generations** `g1`, `g2`, ... Each has a directory of its own. A
generation's directory is never changed or removed, and `g<N+1>` exists only
after the tool has proven `g<N>` expired.

The journal states of such an operation:

| State | Meaning |
| --- | --- |
| `planned` | the plan is fixed; no request is out (none yet, or every one so far is proven expired) |
| `prepared` | a request is written and may be signed |
| `broadcast` | a sending `submit` was started at least once; the result is not final yet |
| `settled` | done |
| `failed` | the wallet used the request and the order did not happen |
| `closed-manual` | a person ended it as not executed (`owner-close --not-executed`) or gave it up (`owner-abandon`); the name is never prepared again |

What each result of the tool does to the journal. Any other value, also one a
later version of the tool may add, leaves the journal as it is, ends the command
with an error and is never taken for success:

| Result of the tool | Journal | Then |
| --- | --- | --- |
| `confirmed` | `settled`, when the command's own reading agrees | the command goes on |
| `failed` | `failed` | a person may `retry`, under a new name (section 7) |
| `expired` | the generation is closed; back to `planned` | run again: the next generation under the same name |
| `open` (only from a look) | unchanged | the request may be signed, or, with `signed.json` in place, sent |
| `unknown` | unchanged, or `broadcast` after a sending run | run again later; never another name (section 7) |

### What the first run prints

For the first deposit of the seat `node-1` (the amounts and addresses are
examples):

```text
principal-node-1: generation 1, request <64 hex digits>, deadline 1800001800 (2027-01-15 08:30:00 UTC).
The owner carries ceremony/owner-requests/principal-node-1/g1/request to the offline machine and runs there, in the directory that now holds `request`:
  tosctl wallet owner sign --quantum-identity wallet-identity.json --owner-config owner-offline.json --request request --output signed.json
The tool writes `signed.json` there. It is carried back, the signed order is placed at ceremony/owner-requests/principal-node-1/g1/signed.json and this command is run again.
Before typing the operation id, the owner compares the signing screen with these lines, name by name. A line that differs, or one of these that the screen does not show, means: do not sign.
           operation  principal-node-1
               order  deposit into the pool
                pool  node-1 -1:<64 hex digits>
        wallet sends  10000.000000000 TOS (10000000000000 nanotos) to -1:<64 hex digits>, mode 3, bounceable
              wallet  0:<64 hex digits>
                 key  daily
     epoch and nonce  0 1
            deadline  2027-01-15 08:30:00 UTC
        request hash  <64 hex digits>
After `deadline` the screen also says how many seconds are left. The screen has more lines without a counterpart here, including the network, the state the request was prepared on and the pool's operator; the manual lists all screen-only lines.
tos-elections: waiting for the owner: principal-node-1 waits for the owner's signature
```

- **The first line** names the operation, the generation, the request hash and
  the deadline, in Unix seconds and as the UTC time the screen shows.
- **The second line names the one directory that is carried**, by its path on
  the coordinator. The `sign` command below it names every file as it is on the
  signing machine, in the directory into which `request` was copied: no path of
  the coordinator appears in it. `wallet-identity.json` and `owner-offline.json`
  are the owner's own trusted files on that machine; they are never carried with
  a request.
- **The block of right-aligned lines** is written exactly as the tool's signing
  screen writes them: the same names, the same order, the same formats, two
  spaces after the name. The owner takes the printout along (on paper, or as a
  photograph of the coordinator's screen; not on the medium that carries the
  request) and compares line by line.

All of this text follows from the operation's plan and from the request as the
journal holds it, which was compared with the plan when it was prepared. Nothing
of it comes from the command line of the run that prints it, so **every later
run that hands the same generation over prints the same text**, word for word.

Which lines the block holds, by order:

| Order | `order` line | Lines of its own |
| --- | --- | --- |
| deploy-pool | `deploy a pool with its first deposit` | `pool`, `initial owner` (this wallet), `wallet sends` (the deposit to the pool, `not bounceable`) |
| deposit | `deposit into the pool` | `pool`, `wallet sends` (the amount to the pool) |
| withdraw | `withdraw from the pool` | `pool`, `requested amount`, `paid to` (this wallet), `wallet sends` (the 0.5 TOS the order carries to the pool) |
| change-operator | `change the pool's operator` | `pool`, `new operator`, `wallet sends` (the 0.2 TOS the order carries to the pool) |
| transfer to a typed address | `transfer in workchain 0` or `transfer to the masterchain (workchain -1)` | `recipient`, `wallet sends` (the amount to the recipient) |
| transfer by identity | `transfer to a wallet named by its birth identity (workchain 0)` | `recipient`, `recipient birth daily key (SHA-256)`, `recipient birth rescue key`, `wallet sends` (`not bounceable`) |

Every block begins with `operation` and ends with `wallet` (the owner wallet's
address), `key`, `epoch and nonce`, `deadline` and `request hash`.

An amount is written as `5.000000000 TOS (5000000000 nanotos)`. The one
exception is a withdrawal with `--all`: the printout says

```text
    requested amount  all the pool can pay (the screen shows one billion TOS, the amount that stands for all)
```

and the screen shows that amount as a number. One billion TOS is more than any
pool holds; the pool pays what it can.

**Lines the screen shows and the printout does not.** They come from the signing
machine's own files and from the proven state the request was prepared on, which
the plan and the request file do not hold. None of them is a reason to skip the
comparison of the printed lines; each has its own check:

| Screen line | Shown for | What the owner does with it |
| --- | --- | --- |
| `network` | every order | must be this network's global id and AUTH namespace, from the owner's own records (the values the wallet was created with) |
| `initial operator` | pool deployment | must be the operator the seat was registered with (`pools.json`, the `pool` command's output) |
| `pool operation` | withdrawal, change of operator | the code of the pool's operation; nothing to compare it with here. It is fixed by the `order` line |
| `state read at` | every order | the time and block of the proven state, and its age. A state that is old against the deadline means the request was carried late: mind the time left |
| `wallet balance then` | every order | the owner wallet's balance in that state. It must cover what `wallet sends`; a balance the owner did not expect is a reason to stop and ask |
| `first use` | the wallet's first order | `this order also activates the wallet`. Expected exactly once, for the first order the wallet ever runs (the first deposit or the pool deployment); on a later order, stop |
| `pool balance then`, `pool operator then` | orders to an existing pool | the pool as it was in that state. The operator must be the one the owner knows to hold the validator role now |
| `pool can pay` | withdrawal | what the pool could pay in that state. With `NOTE  the pool will pay less than requested` a fixed amount could be paid short, judged by that earlier state; what the pool pays is decided when the order arrives (section 5) |
| `pool state` | pool deployment | `not proven; expected before a deployment`: the signing machine has no proof of the pool's state. The line does not show that the pool does not exist: a pool can also be deployed after the request was prepared, and a signed deployment that reaches an existing pool is a further deposit into it. On any other order, stop |
| `recipient state`, `recipient check` | transfer by identity | what the online machine reported of the recipient (not verified), and whether a trusted recipient file was given (section 6) |
| `NOTE`, `WARNING` | when the tool has one | read it; it states a consequence of this order |

### What is carried

**Each trip has a directory of its own on the signing machine.** The printed
`sign` command always names `request` and `signed.json`, and the tool writes
`signed.json` only as a new file. From the second trip on, the `request`
directory and the `signed.json` of the trip before would be in the way in a
shared directory. So: for every trip make a new, empty directory on the signing
machine, copy the carried `request` directory into it as it is, and run `sign`
there (naming the two trusted files by where they are on that machine). Never
reuse, rename into place or overwrite a `request` directory or a `signed.json`
of an earlier trip, and carry back only the `signed.json` of this trip's
directory.

| Direction | What | Secret? |
| --- | --- | --- |
| coordinator → signing machine | the whole directory `owner-requests/<operation>/g<N>/request/` (the request file and the proofs it rests on) | no |
| signing machine → coordinator | the one file `sign` wrote; it becomes `owner-requests/<operation>/g<N>/signed.json` | no; but it is the permission to move the money, valid until its deadline |

### What the owner compares on the signing machine

On the signing machine, in the directory into which `request` was copied:

```bash
tosctl wallet owner sign --quantum-identity wallet-identity.json \
  --owner-config owner-offline.json --request request --output signed.json
```

`sign` checks the proofs against its own anchor, rebuilds the request from its
own identity file and shows every value it is about to sign. It then asks:
`Type the operation id to sign, or anything else to stop.` There is no option
that skips the question.

The owner **must** compare the screen with the coordinator's printout before
typing: every line of the printed block must be on the screen with the same
value. For the lines that carry the money the printout alone is not the
reference, because it comes from the machine the owner does not trust with
their keys:

| Screen line | Must equal the printout, and |
| --- | --- |
| `operation`, `request hash`, `epoch and nonce` | nothing more: they tie the screen to this request |
| `deadline` | the screen adds `(in N s)` after the same UTC time |
| `pool` (orders to the pool) | the seat's name and pool address the owner knows from registration (`pools.json`) |
| `wallet sends` | the amount the owner agreed to, and the destination |
| `requested amount`, `paid to` (withdrawal) | the amount the owner agreed to; this wallet |
| `new operator` (change of operator) | the address the host's operator gave the owner |
| `initial owner` (pool deployment) | this wallet. The screen also shows `initial operator`, which the printout does not: the seat's recorded operator |
| `recipient` (transfer) | the address the owner means to pay, from a reference of the owner's own (section 6) |
| `wallet`, `key` | this wallet; `daily`. `key` is never `rescue` for a request from these commands |
| `network` (screen only) | this network, from the owner's own records |

The plan as the journal holds it (the order, its amount in nanotos, the
destination):

```bash
head -n 1 ./ceremony/operations/<OPERATION>.jsonl | python3 -m json.tool
```

If any line differs, do not type the operation id. Nothing was signed; tell the
operator, and see [section 7](#7-when-things-go-wrong).

`sign` refuses a request with fewer than 300 seconds left, so carry the request
without delay and keep the signing machine's clock right.

### Exit statuses of the coordinator's commands

| Status | Meaning |
| --- | --- |
| 0 | the step, or the whole command, is done |
| 3 | waiting: for the owner's signature, for the tool's answer about a request that is out, for the operator of the host, or for other seats. Nothing is wrong; run the same command again when the wait is over |
| 1 | refused or failed; the message says what and why |

`owner-idle` uses 1 for "not idle" (section 7).

## 3. Register the seat

Before genesis for the genesis validator's seat; for a seat that joins the
running network see also
[A seat that joins after genesis](#a-seat-that-joins-after-genesis).

**Owner, on the rescue machine: create the wallet.** The wallet is not made on
the machine that will sign the seat's orders. Both keys follow from the 24
words, so the machine that makes the wallet holds both keys for a moment: it
must be the second offline machine, the *rescue machine*, which keeps the
rescue key. The signing machine is given the daily key alone, in a transfer
file, and never sees the words (next section). The operator names the
network's two values: its global id and its AUTH tag (64 hex digits; before
genesis they are `global_id.value` and `genesis.auth_network_tag.value` of the
network's profile, afterwards ConfigParams 19 and 48 of the chain). The tag
changes with every epoch of the testnet.

```bash
tosctl wallet create --name <WALLET_NAME> --type quantum --algorithm mldsa87 \
  --quantum-global-id <GLOBAL_ID> --quantum-namespace <AUTH_TAG_HEX> \
  --quantum-identity wallet-identity.json \
  --mnemonic-backup-file <WORDS_DIRECTORY>/wallet-words.txt
```

- `--algorithm mldsa87` makes the wallet whose identity file has the schema
  `tos-quantum-self-pay-identity-v2`, the only one registration accepts.
- **It stores both keys** in the vault that `VAULT_URL` names: a vault in a
  local file (`file://`), nothing else. Whoever gets a vault with both keys can
  pause, lock and migrate the wallet as well as spend from it. The vault does
  not stay like that: the next section takes the daily key out of it before
  any value is sent to the wallet.
- It prints the wallet's address and public keys, and writes the public
  identity file `wallet-identity.json` and the 24 words (`wallet-words.txt`, a
  new private file). The words are written to that file only, never to the
  screen. **Both keys follow from the 24 words**, so the file is not left on
  this machine, and it never reaches the signing machine: the next section
  says where the words go.
- `tosctl wallet owner new-keys` is **not** this command: it makes the new keys
  of a migration of an existing wallet.

### The 24 words, the rescue key and the key inventory

The owner does this once, when the wallet is made and before any value is sent
to it. It needs the two offline machines with the tool; no network on either.
Steps 1 to 5 are done on the rescue machine.

1. **Keep the words file off the disk.** Before the command above is run,
   `<WORDS_DIRECTORY>` is made: a new directory of the owner's user alone on a
   filesystem that lives in memory, for example:

   ```bash
   mkdir -m 700 /dev/shm/owner-words      # <WORDS_DIRECTORY>
   ```

   What is written there is gone when the machine is switched off (a machine
   with swap space can still write it out: use one without, or with encrypted
   swap). A words file that was written to a disk is destroyed with
   `shred -u <FILE>`, and on a flash disk or a journaling filesystem that may
   leave a copy behind; this is why the file is not put there.
2. **Write the 24 words on paper by hand**, in their order, twice. The two
   papers are kept in two places, apart from each other and from both machines.
   No photograph, no printer, no file anywhere else.
3. **Prove one paper, still on the rescue machine.** Type the words from the
   paper into a new file in the directory of step 1 (the file must have mode
   0600; the tool refuses a words file that its group or others can read), and
   run:

   ```bash
   tosctl wallet self-pay-restore --quantum-identity wallet-identity.json \
     --mnemonic-backup-file <WORDS_DIRECTORY>/typed-words.txt --only rescue
   ```

   It prints `restored the wallet's first keys` and the wallet's address. Words
   that do not give both keys of the identity file are refused, so this answer
   says that the paper restores the daily key as well. The record that is
   already in the vault is checked and left as it is. Do not fund the wallet
   before this has worked.
4. **Destroy the words files** (`shred -u`). From here the 24 words are on
   paper only. They are never typed on the signing machine.
5. **Write the daily key into a transfer file and take it out of this vault.**
   `tosctl key ls` shows two rows for the wallet here, one with the role
   `daily` and one with the role `rescue`. Then:

   ```bash
   tosctl wallet owner export-daily-key --quantum-identity wallet-identity.json \
     --output daily-key.transfer --remove-from-vault
   ```

   It asks for a passphrase twice, without showing it. It writes the daily key
   alone into the new file, sealed under the passphrase, reads the file back
   from the disk and opens it, and only then takes the daily key out of this
   vault. It prints the wallet's address, `daily key (SHA-256)` with the key's
   fingerprint, and `The daily key was taken out of this machine's vault. It is
   now in the transfer file and in the 24 words only.` The command has no way
   to write a rescue key. **The transfer file is only as strong as its
   passphrase**: the tool takes one of 12 bytes or more (at most 1,024); use a
   long random one. `tosctl key ls` now shows one row, `rescue`.
6. **On the signing machine: import the daily key.** Carry the transfer file
   and the public `wallet-identity.json` there on a medium, and the passphrase
   apart from them: not on the same medium and not in the same message. On the
   signing machine:

   ```bash
   tosctl wallet owner import-daily-key --quantum-identity wallet-identity.json \
     --transfer-file daily-key.transfer
   ```

   It asks for the passphrase once and prints the wallet's address, the same
   fingerprint as the export, `the current daily key of the identity file` and
   `The daily key is stored in this machine's vault and signs for the public
   key above. Destroy the transfer file.` It makes one signature with the
   stored key and verifies it with the public key of the identity file.
   `tosctl key ls` here shows one row, `daily`. **Destroy the transfer
   file** (`shred -u`) on both machines and on the medium.

   What the import refuses, each with `nothing was written`:

   ```text
   command failed: the transfer file does not open: the passphrase is wrong, or the file was changed after it was written; nothing was written
   command failed: this machine's vault holds a rescue key of this wallet. The daily key is imported on the signing machine, which never holds the rescue key; nothing was written
   command failed: the transfer file holds another daily key than the identity file names. Use the identity file that names this key, or --successor with the public file of the new keys; nothing was written
   ```
7. **Decide where the rescue key waits.** The tool supports both:
   - *On paper only (the procedure for the team's seat).* After step 6,
     destroy the rescue machine's vault file. No machine holds the rescue key
     then. When it is needed, an offline machine that is not the signing
     machine is made ready (the tool, the proof verifier and anchor, the
     identity file, an owner configuration of its own), and the rescue key
     alone is restored there from the paper with the command of step 3. The
     signing ledger of the rescue machine is kept (it holds no key).
   - *In the rescue machine's vault.* The machine then stays offline, switched
     off and locked away like the paper. It saves typing 24 words in an
     emergency and is one more thing to guard.

   In neither case is the rescue key ever on the daily signing machine, and
   `self-pay-restore` is never run there: a machine that has read the words
   could hold the rescue key.
8. **Check the inventory of both vaults** (below), and write down the date.

**The key inventory.** `tosctl key ls`, on each machine with that machine's
`VAULT_URL`, prints `Keys: (N)` and one row per record, with the algorithm and
a `Role` column: `daily` or `rescue` for a key of an owner's wallet. The row
cuts a long name, so the full name follows on a line of its own. As observed in
the rehearsal, on the signing machine after step 6:

```text
OK Keys: (1)

  Name                           Algorithm          Role     Extractable  Created              Public Key
  self-pay:0:<16 hex digits>...  ml-dsa-87          daily    Yes          <DATE>
      record self-pay:0:<64 hex digits>:ml-dsa-87
```

- **After this section** the signing machine shows `Keys: (1)` with the role
  `daily`, and the rescue machine `Keys: (1)` with the role `rescue`, if it
  keeps its vault (with the rescue key on paper only there is no second vault
  to list). A vault that shows both roles for the wallet, `Keys: (2)`, is one
  that can do everything: only the rescue machine's, and only between the
  creation and step 5.
- A key that a migration installed has the first 32 hex digits of the SHA-256
  of its public key after the algorithm in its `record` line; compare them
  with the fingerprint that `new-keys`, the export and the import print.
- `Created` is when this vault's record was made: on the machine that imported
  a key it is the time of the import, not of the key's creation.
- **The first signature on a machine says which key it holds**, when the wallet
  has been used before: after the words `new ledger` (section 2, the options)
  the screen says `The new ledger starts from this state; your answer is
  recorded with it, for the daily key only: this vault does not hold the rescue
  key.`, or `for the rescue key only: this vault does not hold the daily key.`
  A wallet that was never used shows no such line at its first signature.
- **A request for the key that a machine does not hold is not signed there.**
  The tool shows the order and asks for the operation id first, and then ends
  with `command failed: this machine's vault does not hold the wallet's current
  rescue key` (or `... daily key`); no signed file is written.
- The export takes out the one key it writes. A migration does not remove the
  older keys by itself, so the counts change with a migration; follow the
  export procedure and do not delete a key's record by hand (`key rm`): see
  [new keys](#new-keys-for-a-wallet-that-works-migration).
- **An old copy of a vault file still holds a key that was removed.** The
  removal rewrites the vault file; a backup, a snapshot or a copy on another
  disk made before it is a vault with both keys. Make none of the rescue
  machine's vault between the creation and step 5, and destroy any that
  exists.

Repeat the inventory after every import, every restore and every migration.

Then the owner adds the seat's pool to `wallet-identity.json`, the same in the
copy of each machine (the tool's own documentation, "Files to provision"):

```json
"pools": [{ "name": "<SEAT_NAME>", "initial_operator": "-1:<64 hex digits>" }]
```

and writes each offline machine's own owner configuration (`owner-offline.json`:
the same `global_id` and `namespace`, a ledger on that machine, its proof
verifier and anchor, and **no** `online` section).

**The signing machine needs a writable `/tmp`.** As observed in the rehearsal,
`sign` makes a private directory there while it checks the request's proof.
Where the tool runs in a sandbox or a container without a writable `/tmp`,
`sign` fails; give it one (in the rehearsal: `--tmpfs /tmp`).

**Directories the tool accepts.** The tool refuses to work with a vault, a
ledger or a configuration in a directory that others could change. Each such
directory, and every directory above it, must belong to the user who runs the
tool (above it: to that user or to root) and must not be writable by its group
or by others. One exception is accepted, for a directory above only: one that
belongs to root and has the sticky bit, such as `/tmp`. On the signing machine
and on the coordinator alike:

```bash
chmod go-w <DIRECTORY>      # for example mode 0700 or 0755, never 0775 or 0777
```

A refusal names the directory, its mode and its owner (`persistence directory
... is writable by its group (mode 0775); run 'chmod go-w ...' or use a private
directory`). On the coordinator this concerns the directory of the online
ledger and the one of the tool's general configuration; the ceremony's own
directories are made private by the commands.

**Owner, to the operator, by a way both trust:** the wallet's address
(`0:<64 hex digits>`) and the public identity file `wallet-identity.json`, with
the pool added. No key, no words, no vault, and not `owner-offline.json`.

**Operator: write the online owner configuration** `owner-online.json`. It is
written on the coordinator, not by the owner, because it holds absolute paths
of the coordinator:

```json
{
  "schema": "tos-owner-config-v1",
  "global_id": <GLOBAL_ID>,
  "namespace": "<AUTH_TAG_HEX>",
  "ledger": "/absolute/path/owner-ledger.json",
  "proof": {
    "executable": "/absolute/path/tos-proof-verify",
    "anchor_file": "/absolute/path/anchor.json",
    "timeout_seconds": 60
  },
  "online": {
    "liteserver_config": "/absolute/path/global.config.json",
    "live_state_file": "/absolute/path/live-state.json",
    "live_max_age_seconds": 60
  }
}
```

`global_id` and `namespace` must be those of the identity file. The file is
registered, and pinned by the manifest, **before genesis**, while the anchor it
names can exist only after genesis: that works because the file holds paths.
Choose the paths before genesis and put the files there afterwards; the file
itself must not change between the manifest and the genesis.

**What the coordinator needs before the first request** (`prepare` and `submit`
run there; `sign` never does):

| Needed | For | Where it comes from |
| --- | --- | --- |
| a full node of the coordinator's own, with a lite server and JSON-RPC | the proofs a request rests on, and reading what became of a request | **required**: the coordinator runs its own node of this network; the proofs are not taken from somebody else's server |
| `liteserver_config` | `prepare`, `submit`: where the tool gets proven state | the network's global configuration naming that lite server |
| `proof.executable`, `proof.anchor_file` | checking every proof against the zero state | the proof verifier built with the tool; the anchor made from the network's zero state (`tos-proof-verify anchor --zerostate ...`), so **only after genesis** |
| the tool's general configuration (`--owner-tosctl-config`) with `chain_rpc` | `submit`: sending, and the transaction history of the wallet, the pool and the recipients | `tosctl config generate`, then the placeholder replaced by the JSON-RPC endpoint of the coordinator's node |
| `ledger` | the online ledger of requests | made by the tool at the first request, with `--owner-new-ledger` |
| a vault | nothing | **none on the coordinator**: `prepare` and `submit` ask for no key, and the commands pass no `VAULT_URL` to the tool (its environment is `PATH`, `HOME`, `LANG`, `TMPDIR` and `CONFIG_PATH`) |

**Operator:** place the two public files:
**Operator:** place the two public files:

```
./ceremony/owner-wallets/<WALLET>/wallet-identity.json
./ceremony/owner-wallets/<WALLET>/owner-online.json
```

`<WALLET>` is the owner wallet's name in this ceremony (for example the seat's
name). Then record the seat:

```bash
python3 "$S" pool --name node-1 --operator <OPERATOR_WALLET> \
  --ceremony ./ceremony --tos-root "$TOS_ROOT" --fift "$TOS_ROOT/build/crypto/fift" \
  --quantum-owner <OWNER_WALLET_ADDRESS> --owner-wallet <WALLET> \
  --owner-tosctl "$OWNER_TOSCTL"
```

It makes no key and moves no value. It refuses unless:

- **the owner's tool derives `--quantum-owner` from the identity file** (below:
  "The address must follow from the identity's keys");

- `--quantum-owner` is in workchain 0 and is the address in the identity file;
- the identity file has the schema `tos-quantum-self-pay-identity-v2` and
  names **exactly one pool**: the seat's name, with `initial_operator` equal to
  `--operator`;
- the identity is **of this network**: its `global_id` and its `namespace` are
  the network's global id and AUTH tag. Before genesis that is what the profile
  announces (the one named with `--profile`, or the default one); once
  `genesis.json` exists it is what that file records of the created state. A
  wallet made for another namespace, for example the epoch before, is refused.
  Which of two texts is printed depends on the configuration file. The two
  public files are compared with each other first, so when `owner-online.json`
  names this network and the identity file another (the case of the rehearsal),
  the text is:

  ```text
  .../owner-online.json has the namespace '<ITS NAMESPACE>', the identity '<ITS NAMESPACE>': not one network's
  ```

  When both files agree with each other and are another network's:

  ```text
  ... is a wallet of the namespace '<ITS NAMESPACE>', not of this network's AUTH tag <THE TAG> (<WHERE IT WAS READ>): it was made for another network or another epoch and cannot sign here; nothing is paid to it
  ```

  The same holds for the global id (`... has the global_id ..., the identity
  ...: not one network's`, or `... is of the network N, not M (...)`).

  The same comparison is made on **every later check of the public files**, by
  every command that acts for the owner, by the manifest step and by the genesis
  step: a file swapped after registration is refused before anything is paid;
- the configuration has the schema `tos-owner-config-v1` with an `online`
  section, and the same `global_id` and `namespace` as the identity;
- no other seat names the same owner address or the same `<WALLET>` (one owner
  wallet owns one seat's pool);
- the seat has no owner key on the coordinator (who signs for a seat's owner
  never changes);
- once the genesis records exist, the pool is not a standby's. A pool they do
  not name yet is recorded: its seat is registered by `tos-coordinator.py join`
  afterwards, and nothing is paid to it before that.

It prints, and writes to `pools.json`:

```json
{
  "name": "node-1",
  "validator_id": "<64 hex digits>",
  "pool": "-1:<64 hex digits>",
  "owner": "0:<64 hex digits>",
  "operator": "-1:<64 hex digits>",
  "owner_kind": "quantum-offline",
  "owner_wallet": "<WALLET>"
}
```

**Owner:** keep the printed `pool` address: it is the reference for the `pool`
line of every later signing screen, where the signing machine shows the address
it computed itself from its own identity file.

`tos-coordinator.py manifest` admits `owner-wallets/<WALLET>/` with exactly
these two files and records their SHA-256 in `owner-wallets.json`; `genesis`
refuses when they changed since. Both steps also refuse a seat whose owner
address is not established for the identity file as it is (below). The files
are public. They are placed by a person and are not copied or rewritten by any
command here.

### A seat that joins after genesis

The team holds the owner wallets of the external seats' pools, **one wallet and
one set of 24 words for each seat**. Each is made and split as described above.
Then, in this order:

1. **Addresses into the roster.** One JSON file names the owner of every node:

   ```bash
   cat > owners.json <<'EOF'
   {"ext-01": "0:<64 hex digits>", "ext-02": "0:<64 hex digits>"}
   EOF
   python3 tos-coordinator.py --profile PROFILE roster ... --pool-owners owners.json
   ```

   No owner key is made for these nodes. An address is used for one node only and
   never changes afterwards.
2. **The operator makes the bundle** with that address as `--pool-owner`.
3. **Check the bundles** with `intake`, without `--register`. Each seat's
   operator wallet is then in `OUT/intake.json`, field `accepted[].wallet`.
4. **The pool into the identity file**, in every copy of it: the node's name and
   that operator wallet as `initial_operator`. Place `wallet-identity.json` and
   `owner-online.json` in `owner-wallets/<NODE>/`: here `<WALLET>` is the node's
   name.
5. **Record and register the seats:**

   ```bash
   python3 tos-coordinator.py --profile PROFILE intake <bundles> --register ... \
     --owner-tosctl "$OWNER_TOSCTL"
   python3 tos-coordinator.py --profile PROFILE join --ceremony DIR --intake OUT/intake.json
   ```
6. Go on with `onboard --no-host` (section 4), **one seat after the other**: a seat
   whose principal is signed but not settled does not count for the others.

### The address must follow from the identity's keys

The identity file states the wallet's address. Whether that address is the one
its wallet id, the network and its two birth keys produce, only the tool can
compute. The coordinator therefore runs, with the executable given as
`--owner-tosctl`:

```text
<tool> wallet owner check-identity --quantum-identity ./ceremony/owner-wallets/<WALLET>/wallet-identity.json
```

The tool reads that one file, asks no network, configuration, vault or ledger
and writes nothing. It is given only `PATH`, `HOME`, `LANG` and `TMPDIR`, and 60 s
to answer. The check passes only when the tool ends with status 0 and prints
exactly one line, the report `tos-owner-identity-check-v1` with the result `ok`
and exactly the fields of that format, and when that report says:

| Field of the report | Must be |
| --- | --- |
| `derived_address` and `stated_address` | the seat's recorded owner (`--quantum-owner`) |
| `schema`, `wallet_version` | `tos-quantum-self-pay-identity-v2`, 2 |
| `global_id`, `namespace` | this network's, read as for the registration |
| `workchain` | 0 |
| `pools` | exactly one: the seat's name, the recorded operator, and as `address` the recorded pool, which the coordinator derived itself from the pinned pool code |
| `initial_authority`, `candidate` | `true` and `false`, **until the seat's first funding is settled** (`fund-owner-<name>`, as defined below), whichever command runs the check: the file of a wallet that was never used records no pause and no migration. After that first payment no check asks either, because an owner may change the wallet's keys and its address stays |

The identity file and the tool's executable are hashed before and after the
run; a change of either in between is a refusal. A report with a field the
coordinator does not know is refused as well: a new field could carry a finding
that an older coordinator would pass over, so a tool that prints more needs
scripts that know what the addition means.

**Where it runs, and the one place that asks for its result.** Each success is
written as one line to `owner-identity-checks.jsonl`: the seat, its owner,
operator, pool and owner wallet, the SHA-256 of the identity file and of the
tool, and the tool's report as it was printed.

Two addresses of the seat hold value on the strength of the identity file: the
owner wallet, and the seat's pool, which pays out to the owner's address alone.
Every message that a key held by the coordinator signs passes one guard before
its signature, whichever command made it and however its destination was
named, and every signed message passes it again before `resubmit` sends it
once more. A message to one of those two addresses is refused there unless a
line counts for the seat. The guard runs no tool; the commands that pay a seat
do, as the table says.

| When | What happens |
| --- | --- |
| `pool --quantum-owner` | the tool is run; nothing is recorded on a refusal |
| `onboard`, both forms, until `fund-owner-<name>` is settled | the tool is run at the start, before the bootstrap wallet signs anything for the seat (also `fund-op-<name>`), and again right before `fund-owner-<name>` |
| `second-unit`, until `fund-second-<name>` is settled | the tool is run before the bootstrap wallet pays the owner again |
| `fund --to <the owner's address or the pool's>`, also with `--dry-run`; `resubmit` of a message to either; any other message of a key held by the coordinator to either | no tool is run: refused by the guard unless a line counts for the identity file as it is now |
| the manifest and the genesis step | no tool is run: refused unless a line counts for the identity file as it is now |
| an order of the owner (`deploy-pool`, deposits, withdrawals, transfers) | the tool's own `prepare` derives the address. The coordinator runs `check-identity` only when no line counts for the identity file and the tool as they are now, before it plans anything |
| counting the seats that can stand | no tool is run: a seat without a line that counts for its identity file as it is now is not counted |

A line counts when all of this holds:

- It is for the exact content of the identity file and for the seat's record as
  they are now. **A file that changed afterwards has another SHA-256, and
  nothing that was established for the old file passes for the new one.** The
  tool itself rewrites the identity file when the owner pauses or migrates the
  wallet; the next command that pays or orders asks the tool again, and the
  seat counts again from then on.
- Its report gives the seat's recorded owner as the derived and as the stated
  address, and the line names the tool by its SHA-256.
- **Until `fund-owner-<name>` is settled, its report shows a wallet never
  used**: `initial_authority` `true` and `candidate` `false`. A line without
  these never lets the first payment through, whichever command wrote it.
  The name of the step proves nothing by itself. The first payment counts as
  made only when the newest record of that step is a `fund` of the bootstrap
  wallet to the seat's recorded owner, settled with the two transactions of its
  settlement, and its signed line names (`owner_identity_check`) a line of
  this file for this seat and owner that shows a wallet never used. A record
  of that name that pays another account, comes from another wallet or
  command, or is not settled leaves these terms in force.
- For a command that is given `--owner-tosctl`: it was made by that very
  executable. A tool that was replaced by another build derives the address
  again. The guard, the manifest, the genesis step and the count of standing
  seats have no tool to compare with and take the line of any; which executable
  a line must come from is not pinned (section 9).

**What the operator sees on a refusal**, and what to do. A refusal of the
check itself says `the wallet's address is not established; nothing was signed,
sent or recorded`, and one that comes from the tool repeats the tool's own
line in quotes, with every character outside printable ASCII escaped:

| The message says | Meaning | What to do |
| --- | --- | --- |
| `the address the identity file states is not the one its wallet id, network and birth keys give (check-identity, exit status 3)` | the file is well formed and its `address` is not the derived one. The tool's line names both | **Pay nothing.** The file was edited, mixed from two wallets or made by another tool. Ask the owner for the file as the wallet's tool wrote it and compare the address by a second channel, then place that file and run the command again |
| `the owner's tool refuses the identity file (check-identity, exit status 1)` | the tool's line names the defect: a cut or empty file, a key of the wrong size, an invalid pool or authority section | the same: obtain the owner's file again |
| `exit status 2`, another status, `was ended by signal N` | the executable is not the owner's tool with this command, or it crashed | check `--owner-tosctl`; use the tool build that made the wallet |
| `did not answer within 60 s (check-identity)` | the tool hung; it was ended | run the command again; a tool that hangs on one small file is not the right executable |
| `ended with status 0 but ...` | no report, more than one line, another format, or a field that is missing, unknown or not of its kind | the tool and these scripts do not fit: use the matching pair, never an edited report |
| `the owner's tool reports for ... the <field> ..., not ...` | the tool derived something else than the coordinator records: another address, network, pool or operator, or (first payment only) a file that records a pause or a migration | compare the named field with the seat's line in `pools.json` and with what the owner states. A file with a pause or a migration before the first payment: the owner hands over the file of the unused wallet, or makes a new wallet |
| `... changed while the identity was checked` | the identity file or the executable was replaced during the run | find out who writes there; run again when nobody does |
| `recording an offline owner needs the owner's tool` / `an offline owner's order needs the owner's tool` | `--owner-tosctl` was not given | give it |
| `... is <seat>'s offline owner and is not paid: owner-identity-checks.jsonl holds no check of ... as it is now`, or the same with `is <seat>'s pool (it pays out to the seat's offline owner alone)` | a key held by the coordinator was asked to pay the owner's address or the pool's (`fund`, `resubmit`, a step of a command), and the identity file is not one the tool derived the owner's address from. After `resubmit` the message ends with `Nothing was sent again` | do not pay by `fund` and do not resubmit; run the seat's own command (`onboard`, `second-unit`), which asks the tool. A signed message that was not sent stays as it is until it expires |
| `... is not paid: the journal holds no settled first funding of <seat>'s owner (fund-owner-<name>, from the bootstrap wallet to ...), and owner-identity-checks.jsonl holds no check ... that shows a wallet never used (initial_authority true, candidate false)` | the first payment is due, and the only lines for the identity file come from a file that records a pause or a migration | the owner hands over the file of the unused wallet, or makes a new wallet; then run `onboard` |
| `<seat>'s offline owner is not admitted: ...` (manifest, genesis) | the same, before genesis | run the seat's `pool --quantum-owner ... --owner-tosctl` again; it asks the tool and writes the line |

## 4. Onboarding: `onboard` and `second-unit`

The steps, amounts and conditions are those of every seat
([CEREMONY.md §8.1](CEREMONY.md#81-onboarding-a-genesis-validator-for-elections)).
What differs is who signs for the owner:

| Step (operation name) | Seat whose key is on the coordinator | Seat with an offline owner |
| --- | --- | --- |
| `fund-owner-<name>` | bootstrap wallet pays the owner | the same, to the owner wallet the public files name |
| `activate-owner-<name>` | the owner's self-deployment | **none**: the wallet deploys itself with its first order |
| `deploy-pool-<name>` (`onboard --no-host` only) | signed on the coordinator | the tool's `deploy-pool` order: one signing trip |
| `principal-<name>` | signed on the coordinator | the tool's `deposit` order: one signing trip |
| `principal2-<name>` (`second-unit`) | signed on the coordinator | the tool's `deposit` order: one signing trip |

With `onboard --host` the host's operator wallet deploys the pool as before, so
only `principal-<name>` needs the owner.

As for every seat, a command goes on from an earlier step only when its settled
record is that step for this seat, not merely a record of that name
([CEREMONY.md §8.1](CEREMONY.md#81-onboarding-a-genesis-validator-for-elections)):
for an order of the owner that is its plan (the order, the pool, the amount) with
the request and the tool's result. Otherwise the command stops with
`operation <id> is settled and is not the step its name says` before a request
is prepared. `return-principal` holds the seat's first principal to the same: no
return is prepared on a record of that name that is not the deposit. The amounts
compared are the profile's as it is now; were they changed after the deposit
settled, the commands stop, and the principal is not stranded: `withdraw --all`
does not use the comparison.

**The first `onboard` of a seat needs `--owner-new-ledger`**, added to the
command below, once: the tool on the coordinator has no ledger of requests for
the wallet yet. Without it the bootstrap payments settle and the command then
stops, with nothing recorded for the owner's order:

```text
the owner's tool prepared no request for deploy-pool-NAME (exit status 1): command failed: there is no signing ledger at .../online-ledger.json; copy the current one there, or pass --new-ledger if no earlier signature of this wallet can still be used; nothing was recorded
```

Run the same command again with `--owner-new-ledger`; later runs do not take
it. Read the tool's text on its ledger first (section 2, the options).

### A host the team operates

```bash
python3 "$S" onboard "${C[@]}" --name node-1 --host <HOST> --ssh-key <KEY> "${O[@]}"
```

### A host only its operator touches

The team pool taken this way needs `--team-operator-run`:

```bash
python3 "$S" onboard "${C[@]}" --name node-1 --no-host --team-operator-run "${O[@]}"
```

The command the coordinator prints for the host's operator (`sudo python3
.../tos-operator.py onboard --name NAME --pool=POOL --owner=OWNER`) names no
source directory: the coordinator does not know the host's. On a host whose tos
checkout is not at `/var/lib/tos-build/tos` the operator adds `--tos-root DIR`;
without it the command stops with `cannot read the pinned pool code ...: pass
--tos-root, the tos checkout ...`.

### Money that another wallet pays: `--owner-funded`

`fund-owner-<name>` and `fund-second-<name>` come from the bootstrap wallet, whose
key is an Ed25519 key. When the team's money is in a post-quantum wallet (the
treasury, [section 6](#move-the-teams-money-to-post-quantum-wallets)), pay the
seat's owner from there and add `--owner-funded` to `onboard --no-host` or
`second-unit`:

1. Run the seat's command with `--owner-funded` before paying. The first run of
   `onboard` **pays the operator wallet its fee money** (`fund-op-<name>`, from the
   bootstrap wallet); then it refuses with what the owner needs and what
   is missing: `--owner-funded: node-1's owner 0:... holds 0.000000000 TOS, less
   than the <NEEDED> of fund-owner-node-1: <AMOUNT> TOS are missing, with the fees
   of the payment's arrival.` Nothing is recorded for that step.
2. Pay **what is missing** from the treasury **by the seat's identity file**
   (the tool's `transfer --to-identity`): a wallet that was never used accepts no
   other check of its address. `owner-fund --to-wallet` is only for a payment from
   the owner of another registered seat; the treasury has no pool and is none.
3. Run the command again. Once both validators show the amount, the step is
   recorded as settled with the kind `owner-funded`, and nothing is signed for it
   here. Later runs need the option no more.

A funding that is already recorded as the bootstrap wallet's and is not settled is
refused with `--owner-funded`: finish it without the option.

The record says that the owner held the amount, not who paid it.

**The deposit's request ends before the next election opens.** For a seat that joins a
running network, `onboard` and `second-unit` hand out no deposit that could still run
then (`the owner's request could still run <N> s into the next election`). Give a
shorter `--valid-for`, at least 600 s, or run the command again after that election
closes. A request that was prepared and then refused ends by its own deadline.

### The second unit

After election 1's result is final, on the schedule of every seat:

```bash
python3 "$S" second-unit "${C[@]}" --name node-1 "${O[@]}"
```

### How each of them runs

1. **Operator:** run the command. Before the bootstrap wallet signs anything
   for the seat, the tool must derive the owner's address from the identity
   file (section 3); on a refusal nothing is signed. Then the steps signed on
   the coordinator (`fund-op-`, `fund-owner-`, `fund-second-`) run as always. At
   the first step that needs the owner it prints the hand-over text of section 2
   and ends with exit status 3.
2. **Owner:** carry `owner-requests/<step>/g1/request/`, sign, compare (section
   2), carry the signed file back. The very first order of a new wallet shows
   `first use  this order also activates the wallet`.
3. **Operator:** place the file as `owner-requests/<step>/g1/signed.json` and
   run the same command again. It sends the order and settles the step only when
   the tool confirms the planned amount as credited to the pool and both
   validators read the pool with the pinned code and the expected roles. Then it
   goes on to the next step, which may be the next signing trip.
4. Repeat until the command ends with exit status 0 (or, for `onboard
   --no-host`, with status 3 naming the host operator's command, as for every
   seat).

`onboard --no-host` therefore needs two trips (`deploy-pool-`, `principal-`),
`onboard --host` one, `second-unit` one. The first use of the tool's ledger on a
machine needs `--owner-new-ledger` on the coordinator's command once and
`--new-ledger` at `sign` once; read the tool's text on its signing ledger before
either.

A signed order whose conditions no longer hold when the operator runs the
command again is not sent (section 7).

### What other seats see of this seat's onboarding

Before a principal goes to a seat that joined after genesis, or back to a
returning group, the coordinator counts the seats that can stand in the next
election. A seat whose pool is deployed and whose first principal has not
settled is part of that count only while its own onboarding, run now, would ask
the owner for exactly that deposit. For a seat with an offline owner this is
read from the journal, the request directories and the chain, without the
owner's tool, and everything that cannot be known that way counts as "not now":

- a `principal-<name>` whose request is out, signed or not, or whose result is
  `unknown` or `failed`;
- a request directory that holds something the journal does not know;
- another unfinished order of the owner wallet, a planned one included;
- a condition of the deposit that does not hold (the pool as both validators
  read it, what the owner holds);
- a pool that its team host deployed (`onboard --host`): whether that host is
  ready for the principal is seen only by a run of `onboard` on it;
- a ceremony that records no earlier epochs. Every run of `onboard` checks the
  seat's operator and owner wallets against the earlier epochs it is told with
  `--previous-ceremony`. For a seat with an offline owner the run writes those
  epochs to `previous-epochs.json` in the ceremony directory; the record only
  grows, and a later run reads it also when it is not told again. Whoever
  counts the seat for another seat reads that record and nothing else. Give
  `--previous-ceremony` once for every earlier epoch at the seat's first
  `onboard`. Where no earlier epoch exists there is nothing to record, and the
  seat counts for the others only once its first principal has settled. The main
  network has no earlier epoch, and there this condition does not apply;
- a wallet of the seat that a recorded earlier epoch used: `onboard` refuses
  it, whether this run is told that epoch again or not;
- an owner address that is not established for the identity file as it is
  now (no line of `owner-identity-checks.jsonl` for this file; before the
  first funding of the owner has settled, none that shows a wallet never
  used). The count never asks the owner's tool. Run the seat's `onboard`
  with `--owner-tosctl`: it asks the tool, records the answer, and goes on;
- anything that stands where `onboard` writes before it asks the tool and is
  not what it writes there, for instance after a restore: a request directory
  under `owner-requests/` or the journal's directory that is not a private
  directory of the coordinator's user (mode 0700, no link); a link or a
  directory where a file of the journal, a lock file, `wallets.json` or
  `previous-epochs.json` belongs, or where one of them is first written
  (`.NAME.tmp` beside it). `onboard` names the path and refuses. Restore the
  ceremony directory with its modes and without links;
- a step of the onboarding that is journaled with another amount or another
  wallet than the profile and the seat's records give it now, whether that step
  is settled or not. `onboard` refuses such a step ("exists with other
  parameters", "exists with another plan") before it comes to the principal, so
  no other seat counts on that principal. Do not change `elections.pool_tos`,
  `pool_deploy_tos`, `pool_owner_reserve_tos` or `operator_funding_tos` while a
  seat's onboarding is under way: it goes on only with the amounts its steps
  were planned with.

The question itself changes nothing: it runs no program and writes no file. In
a ceremony that has no operations journal yet it leaves the journal's empty
directory and lock file, as any command would.

What the count guarantees, and what it cannot. Where it counts a seat with an
offline owner, that seat's `onboard`, run in the same state, goes on to prepare
the principal: the two agree on the journal, the plans, the recorded wallets
and earlier epochs, the chain as both validators read it, and the type,
ownership and mode of every path `onboard` writes or locks before it asks the
tool. It cannot foresee what happens only at the moment of the write: a full
disk, an I/O error, a file that changes between the count and the run. Then
the seat's own `onboard` refuses or waits and names the cause; fix it and run
`onboard` again. A principal that another seat was sent on the earlier count
is not lost and needs no undoing: it is in that seat's own pool, owned by its
owner, its operation `principal-NAME` settled or finished by a rerun of that
seat's `onboard`, and the pool stakes it. What is open until the delayed seat
has its principal is the size of the next validator set, which may fall below
three; if that seat cannot be finished before the election opens, the owner of
the seat that was sent a principal can take it back between elections with
`withdraw --name NAME --id ID --new --all`.

`onboard` prepares the principal's request in the same run that settles the
step before it. In practice such a seat therefore counts for the others from
the moment its first principal has **settled**: finish the team seat's
onboarding, the owner's signing trip included, before the principals of seats
that wait for a full group. Their commands end with exit status 3 until then
and are run again.

## 5. Withdraw, return principal, change the operator

The ids, amounts and refusals are those of a seat whose key is on the
coordinator ([CEREMONY.md §8.1](CEREMONY.md#81-onboarding-a-genesis-validator-for-elections)).
Each is one order of the tool and one signing trip, run as in section 2:

| Command | Operation name | Order of the tool | The tool attaches |
| --- | --- | --- | --- |
| `withdraw --id ID (--amount TOS \| --all)` | `ID` | `withdraw` | 0.5 TOS |
| `return-principal --name NAME` | `return-NAME-N` | `deposit` | the amount itself |
| `change-validator --id ID --to ADDR` | `ID` | `change-operator` | 0.2 TOS |

`--new` creates the operation `ID` and never continues one: on an existing id
it refuses with `operation ID exists; --new needs a new id. To go on with ID, run
this command again without --new`. Every later run of the same business is
**the same command without `--new`**. `--dry-run` checks the conditions, asks
the tool nothing and records nothing.

**An operation never changes its parameters.** A run that names an existing
operation with another amount, another target, `--all` in place of an amount or
another purpose is refused, for every operation of sections 5 and 6, and also
while the request waits for the owner (the request is then not handed over
again):

```text
operation ID exists with another plan (differing: [...]); another amount or another target is another operation, under a name of its own: nothing was prepared or sent
```

For a transfer the message also says what the operation is as planned (its
kind, amount, destination and purpose): that, and not what the command named, is
what is out or goes out under this name. The way to other parameters is a new
operation under an id of its own; the old plan, once every request of it is
proven expired, is given up with `owner-abandon` (section 7).

### Withdraw

```bash
python3 "$S" withdraw "${C[@]}" --name node-1 --id withdraw-node-1-1 --new --amount 100 --dry-run
python3 "$S" withdraw "${C[@]}" --name node-1 --id withdraw-node-1-1 --new --amount 100 "${O[@]}"
# after the owner signed and signed.json is in place:
python3 "$S" withdraw "${C[@]}" --name node-1 --id withdraw-node-1-1 --amount 100 "${O[@]}"
```

Refused while an election is open, before the seat's principal is settled, and
unless the pool keeps the stakes it has ready (`--amount` takes rewards only).

The owner compares `requested amount` and `paid to` on the screen; the pool
always pays the owner wallet itself. When the pool cannot pay the whole amount,
the screen says so: `NOTE  the pool will pay less than requested`.

The settled result is printed and appended once to `withdrawals.jsonl`, with
three amounts in nanotos:

| Field | Meaning |
| --- | --- |
| `requested_nanotos` | what the order asked the pool for; `null` for `--all` |
| `pool_paid_nanotos` | what the pool took from its own balance |
| `arrived_nanotos` | what the owner wallet was credited. The difference to `pool_paid_nanotos` is the unspent part of the attached value and the fees; it is not a short payment |
| `short_nanotos` | what a fixed `--amount` asked for and the pool did not pay; 0 for `--all` |

A withdrawal that the owner closed as executed with `owner-close` (section 7)
is recorded with `closed_by` `owner-close` and without amounts: the tool gave
none.

**`--all`** takes the principal too. It asks the pool for 1,000,000,000 TOS,
more than any pool holds, and the pool pays what it has above its reserve of
1 TOS. Whatever the pool paid, the withdrawal is settled and the command ends
with exit status 0.

```bash
python3 "$S" withdraw "${C[@]}" --name node-1 --id withdraw-node-1-2 --new --all "${O[@]}"
python3 "$S" withdraw "${C[@]}" --name node-1 --id withdraw-node-1-2 --all "${O[@]}"
```

**A pool that paid less than a fixed `--amount`** ran the request all the same.
The tool confirms it, the journal records it `settled`, and `withdrawals.jsonl`
records what was paid and, in `short_nanotos`, what is missing. The command then
**ends with an error (exit status 1), every time it is run for that id**:

```text
withdrawal ID: the pool paid P nanotos, S less than the R asked for (staked funds return to the pool after the Elector releases them). The request ran: it is settled with what the pool paid and is not sent again. To take the rest, start another withdrawal under a new --id
```

It is never recorded as the full withdrawal and is never sent again. Do not
`retry` it. The rest is a new withdrawal:

```bash
python3 "$S" withdraw "${C[@]}" --name node-1 --id withdraw-node-1-3 --new --amount <REST> "${O[@]}"
```

### Return of principal

After a withdrawal with `--all`, to put back what the pool lacks:

```bash
python3 "$S" return-principal "${C[@]}" --name node-1 --dry-run
python3 "$S" return-principal "${C[@]}" --name node-1 "${O[@]}"
# after the owner signed:
python3 "$S" return-principal "${C[@]}" --name node-1 "${O[@]}"
```

The operation is named `return-<name>-<N>` by the command. Its amount is what
the pool lacked when the return was planned and never changes under that name.

**The amount is what the pool lacks, not what the withdrawal took.** It is one
stake (`elections.stake_tos`) for each unit of principal the seat was given and
the Elector does not hold, less what the pool has above its reserve of 1 TOS,
plus 1 TOS for fees. `withdraw --all` takes more: the margin of the first
principal and the rewards. In the rehearsal a withdrawal of 10008.999 TOS was
followed by a return of 10003 TOS (`dry run: return-NAME-1: 10003.000000000 TOS
back to POOL; nothing prepared or sent`); the difference stays in the owner
wallet. When nothing is lacking the command prints `NAME: the pool and the
Elector hold its principal; nothing to return` and ends with exit status 0.

**Three rules hold a return back.** They are checked when the request is
prepared and again before the signed order is sent, the second time with the
smaller margin. Each ends the command with exit status 3 and a line that starts
with `tos-elections: the principal waits:`; nothing is prepared or sent,
and the command is run again later.

- At least three seats, the team's included, must be able to stand in the next
  election:

  ```text
  the principal waits: N seats can stand in the next election, the team's included: with fewer than 3 equal validators one offline stops the chain. Run onboard for the other seats of the group (return-principal: name them all with --group), then run this command again
  ```

  A network with two seats can therefore never return a principal with this
  command. **The one exception is the sole validator**: a seat registered at
  genesis that returns alone (no other seat in its `--group`), while no other
  seat stands in an open election and no other registered seat was given a
  principal, has one sent or holds one in its pool. Nobody else's election can
  then end with two validators, and its return is not held back by any of the
  three rules.
- Not while an election is open:

  ```text
  the principal waits: election N is open until T: the principal goes out between elections, so the whole group stands in the same one. Run this command again after it closes
  ```

- Not too close to the next election. The margin is 900 s, or a quarter of the
  gap between two elections when that is less; before the signed order is sent
  it is 600 s, or an eighth of the gap:

  ```text
  the principal waits: the next election may open in S s, too soon for the whole group's principals to arrive. Run this command again after that election closes
  ```

**When to run the dry run again.** `return-principal --dry-run` applies the same
rules and prepares nothing; its answer holds for the moment it is given. After
`the principal waits:` for an open election, run it again once that election
has closed (the time `T` in the line, as the chain's clock); after the margin's
line, once the election that is about to open has closed; after the count of
seats, once the other seats of the group are onboarded or named with `--group`.
Run it again right before the real command in any case: the gap is short. The
amount is read again as well. A request whose amount is no longer what the pool
lacks is not sent (`POOL lacks X TOS of its principal, not Y: close this plan if
it was never signed (owner-abandon) and run again`).

**A seat whose unit is out while an election is open misses that election.**
`withdraw` is refused while an election is open, so the unit leaves in a gap;
if it is not back in the pool, with the margin above, before the next election
opens, the return waits until that election has closed and the seat does not
stand in it. Plan the withdrawal and the return for the same gap, and count
both signing trips into it.

`--group NAME` (repeatable) names other seats whose principal goes back in the
same gap; an open return keeps its group.

When the pool lacks another amount by the time the signed order is back, nothing
is sent. The request is left to expire; after the tool has proven it expired the
plan is given up with `owner-abandon` (section 7), and the next run plans the
next return with the amount that is missing then.

A return that the tool reports as `failed` **blocks every further return of
that seat** until a person acts. `return-principal` then refuses, before it
reads the chain:

```text
return-NAME-N failed and the wallet used its request: no other return is planned by itself. A person starts another attempt with `retry --step return-NAME-N --reason TEXT`; if its amount no longer fits what the pool lacks, that attempt is given up with owner-abandon and this command is run again
```

```bash
python3 "$S" retry "${C[@]}" --step return-node-1-1 --reason "<TEXT>"
python3 "$S" return-principal "${C[@]}" --name node-1 "${O[@]}"
```

Another seat that names this one in its `--group` is answered from the same
reading: while this seat's return is failed, out, or held back by another
unfinished order of the owner wallet, it does not count as one that can return
its principal now. Nor does a pool with an offline owner that is not the team's
own: it is no pool to refill, for its own command or for a group.

### Change of operator

```bash
python3 "$S" change-validator "${C[@]}" --name node-1 --id change-node-1-1 --new --to=<NEW_OPERATOR> --dry-run
python3 "$S" change-validator "${C[@]}" --name node-1 --id change-node-1-1 --new --to=<NEW_OPERATOR> "${O[@]}"
# after the owner signed:
python3 "$S" change-validator "${C[@]}" --name node-1 --id change-node-1-1 --to=<NEW_OPERATOR> "${O[@]}"
```

`<NEW_OPERATOR>` must be a masterchain wallet that is neither the pool nor its
owner and does not hold the role already. Refused while an election is open.

The owner compares `new operator` on the screen with the address the host's
operator gave, obtained by a way other than the carried directory.

The change is appended to `validator-changes.jsonl` only after `get_roles` on
both validators showed the owner and the new wallet. While the tool cannot say
what became of the order, the seat's records stay as they are. `pools.json`
keeps the operator the pool's address derives from, and the `initial_operator`
of the wallet's identity file is not changed either: both only fix the pool's
address. Never edit either to follow a change.

### Take a seat back from an operator that is gone: `vacate`

For an external seat without a stake in the open election, as for every seat
([CEREMONY.md](CEREMONY.md)); what differs is who signs. Only a masterchain wallet
can ask the Elector for a stake, and the owner is in workchain 0. So the **fee
wallet** takes the pool's validator role. That role can stake and recover; it can
never take money out of the pool, which pays its owner alone.

```bash
python3 "$OPS/ops/scripts/tos-elections.py" --profile "$OPS/ops/network/profile-mainnet.json" \
  vacate "${C[@]}" --name ext-01 "${O[@]}"
```

`OPS` is the reviewed checkout, as in section 6.

Before it, the fee wallet must be active (`fee-wallet --activate`, section 6) and
the owner needs about 1 TOS for its two orders. Run the command again until it says
`"principal_recovered": true`:

| Step | Signed by |
| --- | --- |
| `vacate-take-<name>-<election>`: the role goes to the fee wallet | the owner: one signing trip |
| `vacate-back-<name>-<election>`: only when the seat staked after all | the owner: one signing trip |
| `vacate-withdraw-<name>-<k>`: what is free in the pool | the owner: one signing trip |
| `vacate-recover-<name>-<k>`: a stake the Elector released | the fee wallet, here |

Every stake that was still frozen takes one recovery and one more withdrawal. A
`deploy-pool` or any other order of the same wallet that is open must be finished
first.

## 6. Owner transfers, the fee wallet and top-ups

Money leaves the owner wallet in one way only: a `transfer` order that the owner
signs on the offline machine. There is no online wallet in between for principal
or rewards.

### `owner-fund`: one transfer, three kinds of recipient

```bash
python3 "$S" owner-fund "${C[@]}" --name node-1 --id <ID> --new \
  <RECIPIENT_OPTION> --amount <TOS> --purpose <LABEL> "${O[@]}"
```

`--purpose` is a short lower-case label that is written into the record.
`--new`, the id, `--dry-run` and the refusal of other parameters under an
existing id are as in section 5. The business check, asked when the transfer is
planned, before a request is prepared and again before the signed order is sent:
the owner keeps the value, a withdrawal message and its fee, and the second unit
that still waits.

Exactly one recipient option:

| Option | Recipient | Bounceable | Settles when |
| --- | --- | --- | --- |
| `--to <ADDRESS>` | an **active** account of workchain 0 or of the masterchain | yes: it comes back when the account does not take it | the tool confirms it with the requested and the credited amount |
| `--to-wallet <WALLET>` | another wallet of the owner's kind, **active or not**, by its public identity file: the name of a recorded owner wallet, or the absolute path of the file | **no: this payment does not come back** | the tool confirms the credit (`settlement` `credit-only`) |
| `--to-fee-wallet` | the fee wallet, at the address its key derives | yes | as `--to` |

`--to` never pays a recorded pool or pool owner, the blackhole, the Elector or
the owner itself. **The fee wallet is named with `--to-fee-wallet` only**: its
typed address is refused with `... is the fee wallet: its address is never
typed, name it with --to-fee-wallet`. The tool pays a typed address only when it
proves the account active; a wallet that is not active yet is paid by
`--to-wallet` and in no other way.

`--to-wallet` takes either the name of an owner wallet that a seat of this
ceremony records (never the seat's own), or the **absolute** path of a wallet's
public identity file; anything else is refused. The file must be of this
network.

**Rewards out of the team pool:** `withdraw` (pool → owner wallet), then
`owner-fund --to <ADDRESS>`.

```bash
python3 "$S" owner-fund "${C[@]}" --name node-1 --id rewards-1 --new \
  --to=<ADDRESS> --amount 500 --purpose rewards "${O[@]}"
```

The owner compares `recipient` and `wallet sends` on the screen with the
address they mean to pay, from their own records.

**First money of another offline owner wallet:**

```bash
python3 "$S" owner-fund "${C[@]}" --name node-1 --id first-money-node-2 --new \
  --to-wallet <WALLET_OR_ABSOLUTE_PATH> --amount 20 --purpose first-money "${O[@]}"
```

The identity file is copied beside the request, as
`owner-requests/<ID>/g<N>/recipient-identity.json`, and the request carries the
recipient's whole birth identity; the signing machine computes the address from
it. That proves that the address belongs to that identity. **It does not prove
that this identity is the wallet the owner means to pay**: a whole file swapped
for another valid one passes. Only the owner can catch that. The printed block
(section 2) holds the recipient's three lines, in this one place:

```text
           recipient  0:<64 hex digits>
recipient birth daily key (SHA-256)  <64 hex digits>
recipient birth rescue key  <64 hex digits>
```

and the text after the block says how they differ from every other line:

```text
The three lines of the recipient above are the exception: the owner compares them on the signing screen with a reference obtained independently of this machine (the wallet's own owner, by another way), not with this printout or the copied file.
```

If the signing machine holds the recipient's identity file from a way the owner
trusts, add it to the sign command:

```bash
tosctl wallet owner sign --quantum-identity wallet-identity.json \
  --owner-config owner-offline.json --recipient-identity <TRUSTED_RECIPIENT_FILE> \
  --request request --output signed.json
```

The tool then compares and refuses a request that pays another wallet. Without
it the screen says `no trusted recipient file was given: compare the address
with a reference you obtained yourself`. The screen also carries `not
bounceable: this payment will not come back`, and reports the recipient's state
as the online machine saw it, marked `not verified on this machine`.

The result reports `credited_nanotos` and `sent_nanotos` apart, with
`recipient_executed` and `recipient_status`. A credit smaller than what was sent
(a storage debt of the recipient was taken from it) still settles, with a
warning: the money is out.

**A payment by identity whose result stays `unknown` has no manual close.** The
tool cannot tell, for example, a credit that a storage debt took whole from no
credit at all. `owner-close` is for a changed authority only (section 7), and
nothing else closes it: the operation stays open, it is never paid again by
these commands, and it keeps every other operation of the owner wallet out for
as long as the tool answers `unknown`. Plan the first money of a wallet with
that in mind: an amount well above any storage debt, and a recipient whose
identity file was checked.

**A transfer by identity whose `prepare` was refused** (the tool refuses a
frozen recipient, a payment below the recipient's storage debt, a file of
another network) leaves a `planned` operation with the copied identity file in
its first generation's directory and no request. `owner-abandon` (section 7)
gives such a plan up: the copy alone, unchanged, does not count as a request
that may be in the owner's hands.

### The fee wallet

The operator wallets' fee money is small and frequent, so it does not come from
the owner wallet on every occasion. For seats with an offline owner it comes from
the **fee wallet**:

- a wallet v3 in the masterchain (subwallet `0x46454557`);
- **its key is on the coordinator**, made there once: `secret/fee-wallet.pk`,
  with its address and self-deploy message in `fee-wallet/` and the label
  `fee-wallet` in `wallets.json`;
- it is no owner and never holds principal;
- it never holds more than its cap, the network profile's
  `elections.fee_wallet_max_tos` (a positive whole number of TOS);
- it pays top-ups only, and only to the wallet that holds the validator role of
  a recorded pool.

**Nothing is made or paid until the cap is set.** The mainnet profile
(`network/profile-mainnet.json`) sets `elections.fee_wallet_max_tos` to 70; the
other profiles in the repository do not set it. Until a network's profile does,
`fee-wallet` and `owner-fund --to-fee-wallet` refuse, before a key or a file is
made, with `... nothing is paid into the fee wallet without its cap; set it in
the network's profile`. Setting it is a decision about how much may sit under an
online key.

**Basis of the mainnet's 70 TOS** (decided by the owner on 2026-12-30): one team
seat; a term of 65,536 s, about 18 hours, so about 40 elections in a month; an
operator wallet passes on about 1.44 TOS per seat and election (measured); the
owner funds the fee wallet about once a month; 20 % margin. 1.44 x 40 x 1.2 =
69.1, rounded up to 70. The cap scales with the team's seats that have an
offline owner: about 58 TOS per seat and month before the margin, so two such
seats need 139, three 208. A shorter funding interval lowers it in proportion.

**How the cap is held.** The journal holds it, for every message that is signed
on the coordinator and pays an address this ceremony records for the fee wallet,
whatever command made the message and however its destination was named: the
bootstrap wallet's `fund` included. Before such a message is signed, with the
journal lock held, what the fee wallet holds now (as both validators report it),
what other unfinished operations may still pay into it, and this payment must
stay within the cap together; a balance that cannot be read refuses the payment.
A sweep into the fee wallet is refused outright. For an owner transfer, which
is signed elsewhere, the same question is asked when it is planned, before its
request is prepared and again before the signed order is sent. The refusal
names what still fits:

```text
the fee wallet ADDRESS holds B nanotos and C more may be on their way: with V nanotos it would hold more than its cap of M nanotos (elections.fee_wallet_max_tos); at most R nanotos fit now
```

For these mainnet examples use a complete, reviewed tos-ops checkout.
Set `OPS` to its absolute path and verify the mainnet profile against the
approved ceremony. Keep the same working directory for the relative ceremony
path in `C` from section 2.

Show it (the first run makes it; a first `owner-fund --to-fee-wallet` makes it
as well):

```bash
python3 "$OPS/ops/scripts/tos-elections.py" --profile "$OPS/ops/network/profile-mainnet.json" fee-wallet "${C[@]}"
```

It prints the address, state, balance and cap (`fee_wallet`, `state`,
`nanotos`, `max_nanotos`). Nobody ever types the fee wallet's address: it is
derived from the key on every call and compared with the recorded one.

**`--previous-ceremony DIR`** (repeatable; on `fee-wallet` and on `owner-fund`
with `--to-fee-wallet`) names the ceremony directory of an earlier epoch. Every
epoch of the testnet uses the same global id, so a wallet key that survived a
reset would accept again what was signed for it then. With the option the fee
wallet's address is compared with every wallet those ceremonies record, and a
wallet an earlier epoch used is refused before anything is recorded. Give it
once for each earlier epoch, as for `pool` and `onboard`, on every run that may
make the fee wallet or finish making it; without it nothing of an earlier epoch
is looked at.

**The order in which it is made** keeps a key from being usable before the
journal knows its address. The key is first kept as `secret/fee-wallet.pk.new`;
then the self-deploy message and the address file are written and the address is
recorded in `wallets.json`; only then the key gets its name. What a later run
does after an interruption:

| The run stopped | The next run |
| --- | --- |
| before the address was recorded anywhere | starts over with a **new key**: the old one never had an address anyone knew |
| after the address was recorded, before the key had its name | finishes from the key that waits, which must derive the recorded address |
| after the key had its name | finds the wallet and makes nothing |

Refused, with nothing changed: a recorded fee wallet whose key is missing (no
second fee wallet is made); a waiting or named key that does not derive the
recorded address; and a key under its final name without its address file and
record, which no run leaves behind (`... so this one was put here by hand.
Nothing is paid from it or into it; restore its address file and its record, or
take the key away`).

**What the cap does not cover.** The cap is held for the addresses the ceremony
records. A key that a person puts on the coordinator by hand, with no address
file and no record, has an address the journal does not know: these commands
pay nothing from it or into it, but a payment that some other message makes to
that address is not counted against the cap. Do not place keys by hand.

**Activation.** The tool pays a typed address only when it is active, and a
wallet v3 has no identity file, so the owner cannot make the fee wallet's first
payment. Its first money comes from the bootstrap wallet, within the cap, with
its code (operations `fund-fee-wallet` and `activate-fee-wallet`, both signed on
the coordinator):

```bash
python3 "$OPS/ops/scripts/tos-elections.py" --profile "$OPS/ops/network/profile-mainnet.json" fee-wallet "${C[@]}" --activate --amount <TOS>
```

A second run sends nothing; a run with another `--amount` than the planned
first money is refused and names the planned amount. The main network keeps its
bootstrap wallet for later validators and refuses its sweep. On a test network,
**activate the fee wallet before the bootstrap wallet is retired** (its sweep):
afterwards a fee wallet that is not active has no way to its first money, because the owner's tool does
not pay a typed address that is not active and nothing else on the coordinator
holds money.

**Adding to it** afterwards is an owner transfer, one signing trip:

```bash
python3 "$OPS/ops/scripts/tos-elections.py" --profile "$OPS/ops/network/profile-mainnet.json" owner-fund "${C[@]}" --name node-1 --id fee-wallet-1 --new \
  --to-fee-wallet --amount <TOS> --purpose fee-wallet "${O[@]}"
```

Refused unless the fee wallet is active with the code, key and subwallet of the
key held on the coordinator, and stays within its cap; both are asked again
before the signed order is sent.

### Move the team's money to post-quantum wallets

Two kinds of money are held by Ed25519 keys after genesis: the bootstrap wallet,
and the genesis pool with its owner. Neither key can be exchanged, so the money is
moved to new wallets. Nothing here is done while another operation of the same
wallet is open.

**The treasury.** One more post-quantum wallet, made and split as in section 3,
with no pool.

1. Prove that it can pay: send 10 TOS with `fund --to=<TREASURY>`, then send 1 TOS back
   to the bootstrap wallet, signed on the offline machine (the tool's `prepare`,
   `sign`, `submit` with the order `transfer`).
2. Only then move the balance with `fund`. Leave what the operators' fee money
   still needs: `fund-op-<name>` comes from the bootstrap wallet.

**The team's pool.** A pool's owner never changes, and two nodes never share a pool
or a consensus key. So the team's new pool is a new seat on a second host:

1. Register it with an offline owner together with the first external seats, and
   bring it in with them. The old pool stays in the set meanwhile.
2. When the new pool is **in office** and the set would keep at least 3 validators
   without the old one, stop the elections on the old host
   (`disable-elections.sh`). The node itself runs on until its last term ends.
3. When the Elector has released the old pool's last stake and the pool has it
   back, take it out with `withdraw --all`.
4. Send the old owner's balance to the treasury: `owner-fund --to=<TREASURY>`. The
   owner keeps about 1.3 TOS, which a last withdrawal would cost; the command
   refuses an amount that leaves less.
5. What stays behind, for good: about 1 TOS in the pool (its storage reserve), that
   rest of the owner's, and in the bootstrap wallet what `fund` leaves for its fee.
   Keep the old keys until only these rests are left and no stake of the pool is at
   the Elector.

The operator wallets and the fee wallet stay Ed25519 wallets: the Elector takes
orders from the masterchain only, and the post-quantum owner wallet exists in
workchain 0. They hold fee money, and no right to a pool's money.

### Top-up

```bash
python3 "$OPS/ops/scripts/tos-elections.py" --profile "$OPS/ops/network/profile-mainnet.json" top-up "${C[@]}" --name node-1 --id top-up-node-1-1 --new --amount 5 --dry-run
python3 "$OPS/ops/scripts/tos-elections.py" --profile "$OPS/ops/network/profile-mainnet.json" top-up "${C[@]}" --name node-1 --id top-up-node-1-1 --new --amount 5
```

For a seat with an offline owner **the owner signs nothing and no option of the
tool is given**: the fee wallet pays, signed on the coordinator with the fee
wallet's key, as an operation of kind `fund` in the ordinary journal. The payee
is never a parameter: it is the wallet holding the validator role of the seat's
recorded pool on chain, read again where the message is signed, which may be
active or not deployed yet, as for every top-up ([CEREMONY.md, "Topping up an operator
wallet"](CEREMONY.md#topping-up-an-operator-wallet)). The fee wallet must hold
the value and a fee.

Because this message is signed on the coordinator, an interrupted `top-up`
follows the ordinary journal's rules (`reconcile`, `resubmit`), not section 7.

## 7. When things go wrong

The rule behind every case: **run the operation's own command again.** Each run
first asks the tool what became of the request that is out, before any other
condition, and records the answer. A person decides only where the text below
says so.

Read-only, at any time: what the journal holds of the wallet.

```bash
python3 "$S" owner-idle --ceremony ./ceremony --owner-wallet <WALLET>
python3 "$S" reconcile "${C[@]}"
```

`reconcile` lists an offline owner's orders; it does not settle them. `record
--settled`, `record --failed`, `resubmit` and `baseline` are refused for them.

### The request expired before it was signed

`sign` refused (fewer than 300 seconds left), or the trip took too long.

- **Journal:** `prepared`, generation N open. No signed file exists.
- **Safe:** running the same command again, as often as needed. Until the tool
  has **proven** the request expired (the wallet's sequence did not move and the
  chain's time passed the deadline) nothing new is prepared; the run repeats the
  hand-over text or says that the tool cannot tell yet. The coordinator's clock
  does not count.
- **Then:** the run that gets the proof ends with `generation N of OP expired
  unused (...); run this command again to prepare the next one under the same
  name` (exit status 3). The next run writes `g<N+1>`.
- **Never:** change the plan under the same name. A run that names an existing
  operation with another amount or target is refused: `operation OP exists with
  another plan (differing: [...]); nothing was prepared or sent`. Another amount
  is another operation, under a name of its own. The old plan, once every
  request of it is proven expired, is given up with
  [`owner-abandon`](#owner-abandon-give-up-a-plan-that-is-no-longer-wanted).

### The result is `unknown`

```text
the owner's tool cannot say yet what became of generation N of OP (...); run this command again. Never prepare this business under another name
```

Exit status 3.

- **Journal:** unchanged; `broadcast` when a sending run was started.
- **Safe:** running the same command again, later. A later run only looks, and
  sends the same signed file again only if the tool answers `open`.
- When the endpoint disappears after the broadcast, the sending run waits about
  three minutes (183 s in the rehearsal) before it ends with exit status 3; the
  next run, with the endpoint back, finds the transaction and settles.
- **Never:** send it again by another way, prepare the business under another
  name, or `retry` it. An order whose outcome is unknown may have paid.
- **What a person checks** when the answer stays the same: the tool searches the
  newest 256 transactions of each account. Beyond that, look in a block explorer
  with the whole history: first the owner wallet, for the external message whose
  body holds the request hash; then the pool or the recipient, for the message
  the wallet sent in that transaction. While the wallet's nonce of the daily key
  is still the one of the request, the request was not used. There is no command
  that closes a plain `unknown` by hand; it stays open, and it keeps every other
  operation of the wallet out, until the tool can answer.

### The result is `failed`

```text
operation OP failed: <detail>. The wallet used the request; a person may start another attempt, under a new name, with `retry`
```

Exit status 1.

- **Journal:** `failed`, final under this name. The wallet used the request; the
  order did not happen at the target.
- **Never retried automatically.** The same command run again refuses and names
  `retry`.
- **`retry` is a person's decision**, after reading `detail` and looking at the
  target. It makes a new attempt named `<step>.attempt-<N>`, which takes over the
  plan and nothing of a request, and starts with `g1`. Then run the operation's
  own command again; it works on the new attempt.

```bash
python3 "$S" retry "${C[@]}" --step <STEP> --reason "<TEXT>"
```

- **`failed` with a positive credit is never paid again under the same name**
  (transfers by identity, section 6). A payment that
  credited an account which the crediting transaction left frozen is `failed`
  with `credited_nanotos` above 0: the money is out. `retry` is refused for it.
  A person looks at the recipient's account; a further payment is another
  operation under an id of its own, which the owner signs.

### A condition changed after the owner signed

The signed file is back, but the command's own conditions no longer hold (an
election opened, the pool's gap changed, the owner would keep too little, the
fee wallet would pass its cap).

- **What it says:** the condition that failed, then the text below.
- **Journal:** unchanged, `prepared`.
- **Safe:** run the command again when the condition holds again and the
  deadline has not passed: it is sent then. Or let it expire; the next request
  under the same name follows as above.
- **Never:** send the signed file with the tool by hand. Until its deadline the
  signature is valid for whoever holds the file: it is only on the coordinator
  and with the owner. Keep it so.

```text
Nothing was sent: the signed request of OP (generation N, request ...) is sent by this command only while this check passes, and is otherwise left to expire (deadline ...); after the owner's tool has proven it expired, this command prepares the next request under the same name
```

### The wallet was used elsewhere

```text
generation N of OP is not handed to the owner: the request stands at epoch E, nonce K of the wallet's daily key (authority ...), but the journal expects epoch E', nonce K': the wallet was used without this journal. A person finds out what used the wallet, then records it with `owner-seen --owner-wallet NAME --reason ...`; nothing was sent
```

Something moved the wallet's sequence that the journal does not know: the rescue
key, a pause, a lock, new keys, an order made with the tool directly.

- **Journal:** `prepared`; the request is held back.
- **First** find out what it was, until every transaction of the wallet since
  the last journaled order can be named. If the owner did not make it, somebody
  else holds a key: stop, and use the tool's own recovery (its help for `prepare
  pause`, `prepare migrate`, `new-keys`; its text "When the wallet was used
  without this ledger").
- **Then**, at a terminal, run `owner-seen` (below). It asks the person to type
  the operation id of the held request, and records that request's place as
  where the wallet's sequence goes on (in `owner-seen/`). It changes no
  operation. Run the operation's command again: the same request is handed over.

```bash
python3 "$S" owner-seen --ceremony ./ceremony --owner-wallet <WALLET> --reason "<WHAT USED THE WALLET>"
```

- The signing machine has its own, stronger check: `sign` stops when the
  wallet's proven state shows requests its ledger did not sign, and goes on only
  with `--adopt-chain-state` and a typed confirmation. The coordinator's check
  is an early warning; the signing machine's is the gate.
- As observed in the rehearsal:
  - `--new-ledger` and `--adopt-chain-state` exclude each other; the tool
    refuses the two together. `--adopt-chain-state` is for a machine that has a
    ledger; with a ledger that already accounts for the wallet's state it is
    refused (`there is nothing to adopt. Leave out --adopt-chain-state`).
  - **Typing `adopt chain state` records the adoption at once**, before the
    order is shown. An owner who then declines the signature (types anything but
    the operation id: `not confirmed; nothing was signed`) has still adopted the
    chain's state: the next `sign` of that machine shows the order without
    asking again.
  - A machine without a ledger (`there is no signing ledger at ...`) starts one
    with `--new-ledger` and the typed words `new ledger`. For a wallet that has
    been used, the new ledger starts from the state the chain shows (`NOTE  the
    wallet has been used (epoch E, next daily nonce N, next rescue nonce M), and
    this ledger has no record from before`) and records the answer. A signature
    made earlier with the lost ledger stays unknown to it and can still execute
    until its deadline, at most 3,600 s after it was made.

### Before a pause, a lock or new keys: `owner-idle`

A pause, a lock or a migration voids every request signed before it and not
executed, and the tool can then never say whether such a request ran before the
change. So: **no change of the wallet's authority while an operation of the
wallet is unfinished.**

```bash
python3 "$S" owner-idle --ceremony ./ceremony --owner-wallet <WALLET>
```

It reads the journal and the request directories only, prints `{"seat": ...,
"owner": ..., "open": [...]}` and exits 0 when nothing is unfinished, 1 when
something is. Finish what it lists (run each one's own command), or wait until
it is proven expired, first. It cannot stop a control order made with the tool
directly: it is a rule with a check, not a guarantee. A pause in an emergency
(a key may be exposed) does not wait for it; the cleanup is `owner-close`.

The control orders themselves (`pause`, `lock`, `migrate`, and anything with the
rescue key) are not run by the coordinator's commands. The owner uses the tool
directly, and records the use with `owner-seen` at the next request.

**After a `lock` no coordinator command can drive the seat any more.** A lock
disables the daily key's algorithm of the wallet for good, also after a
migration; only the rescue key signs from then on. Every order these commands
plan is one for the daily key, and a request that asks for the rescue key's
signature is never handed over or sent by them. So for a locked wallet
`onboard`, `second-unit`, `withdraw`, `return-principal`, `change-validator`
and `owner-fund` end without a usable request, for good. What remains:

- the owner, with the tool directly: every order (`withdraw`, `deposit`,
  `change-operator`, `transfer`) prepared with `--rescue` and signed on the
  machine whose vault holds the rescue key, so principal and rewards can still
  be taken out;
- `top-up` from the fee wallet, which needs no signature of the owner;
- everything the host's operator does with the operator wallet (the election
  task, stake recovery).

The coordinator's records no longer follow what the owner does then. A `pause`
has the same effect for as long as it lasts; a migration with a working daily
key ends it. Lock a wallet only when the daily algorithm itself is broken.

**A command run after the lock leaves a plan behind.** The tool prepares
nothing (`the owner's tool prepared no request for OP (exit status 1): command
failed: the daily algorithm of this wallet is locked; only the rescue key signs
(--rescue); nothing was recorded`), but the operation stays in the journal as
`planned`, and `owner-idle` lists it and exits 1 until it is given up with
`owner-abandon --id OP` (below). Nothing of it can ever be signed.

**The tool's `--pool` takes the seat's name.** In the orders the owner prepares
with the tool directly (`prepare ... deposit --pool <SEAT_NAME> --amount-nanotos
N`, and `withdraw`, `change-operator` alike), `--pool` is the name under which
the identity file lists the pool, not the pool's address. An address is refused:
`the identity file has no pool named "-1:..."`.

### The signing machine is lost, or its key may be exposed: rescue

The daily key alone can withdraw the pool's principal. When the signing machine
is gone, was out of the owner's hands, or may have been read, the owner takes
the wallet back with the rescue key. Every step here is the owner's, with the
tool directly; the operator runs `prepare` and `submit` on the coordinator with
the seat's public files:

```bash
I=(--quantum-identity ./ceremony/owner-wallets/<WALLET>/wallet-identity.json
   --owner-config ./ceremony/owner-wallets/<WALLET>/owner-online.json)
CONFIG_PATH=<TOSCTL_CONFIG_FILE> "$OWNER_TOSCTL" wallet owner prepare "${I[@]}" \
  --operation <OPERATION_ID> --output <NEW_REQUEST_DIRECTORY> <ORDER>
CONFIG_PATH=<TOSCTL_CONFIG_FILE> "$OWNER_TOSCTL" wallet owner submit "${I[@]}" \
  --signed <SIGNED_FILE>
```

1. **Stop the seat's owner operations.** No new coordinator command for the
   seat. `owner-idle` (above) lists what is open; when a key may be exposed, do
   not wait for it.
2. **Make the rescue machine ready**: an offline machine that is not the lost
   one, with the tool, the proof verifier and anchor, a copy of the
   coordinator's `wallet-identity.json` of the seat (the tool keeps that copy
   current), and an owner configuration of its own that names a ledger on this
   machine. If the rescue key waits on paper, restore it here
   ([section 3](#the-24-words-the-rescue-key-and-the-key-inventory), step 3)
   and check `tosctl key ls`: one row, `rescue`. **Never restore without
   `--only rescue`** on this machine.
3. **Pause, when the daily key may be in other hands.** `<ORDER>` is `pause`.
   The rescue machine signs it; `submit` answers `confirmed` with `the daily key
   is paused: the wallet has policy 2; it is in epoch N`. From then on the
   daily key signs nothing, and every request it signed before and that the
   wallet has not executed is void. A pause can be skipped when the machine is
   known to be destroyed and step 5 follows at once.
4. **While the wallet is paused the rescue machine signs every order**:
   `withdraw`, `deposit`, `change-operator` and `transfer`, prepared with
   `--rescue` among the options of `prepare`. Without it, `prepare` refuses:
   `command failed: the daily key of this wallet is paused; only the rescue key
   signs (--rescue)`. Use this to take principal out if that cannot wait.
5. **New keys.** On the rescue machine, with new file names in a memory
   directory as in section 3:

   ```bash
   tosctl wallet owner new-keys --quantum-identity wallet-identity.json \
     --mnemonic-backup-file <WORDS_DIRECTORY>/new-words.txt --output new-keys.json
   ```

   It needs the rescue key in this vault, makes 24 new words, stores **both**
   new keys in this vault and prints the new rescue key and the SHA-256 of the
   new daily key. Both must be here until the migration is signed: `sign`
   proves each of them from this vault. The new daily key leaves it in step 7.
   Write the new words on paper, twice, as in section 3; carry the public
   `new-keys.json` to the coordinator.
6. **Migrate.** `<ORDER>` is `migrate --successor new-keys.json --policy 1`. On
   the rescue machine's screen compare the two keys under `AFTERWARDS` with
   what `new-keys` printed, then sign. `submit` answers `confirmed` with `the
   wallet holds the new keys; it is in epoch N`. The coordinator's identity
   file now names the new keys as the current ones.
7. **A new signing machine for the new daily key.** The new key is handed
   over as the first one was (section 3, steps 5 and 6); the new words are not
   typed on any signing machine. On the rescue machine, after `submit` has
   answered `confirmed`:

   ```bash
   tosctl wallet owner export-daily-key --quantum-identity wallet-identity.json \
     --successor new-keys.json --output new-daily.transfer --remove-from-vault
   ```

   It prints the fingerprint of the new daily key and that the key was taken
   out of this vault. Before that it says `This is the daily key of a change
   that no proof has shown installed yet.` when the rescue machine's own
   identity file still holds the migration as a candidate, which is the case
   until that machine sees a later request of the wallet.

   **The removal is refused until a migration to the new key was signed on
   this machine**, before any passphrase is asked:

   ```text
   command failed: the identity file does not name the new daily key yet: no migration to it was signed on this machine, and `sign` needs both new keys in this vault for that. Export without --remove-from-vault now, and with it after the migration is confirmed; nothing was written
   ```

   The tool allows the removal from the signature on. Wait for `confirmed` all
   the same: a migration that fails or expires is signed again, and that needs
   both new keys in this vault.

   Then, on a machine with a new vault, with the coordinator's identity file as
   it is now, an owner configuration of its own, the transfer file, and the
   passphrase carried apart:

   ```bash
   tosctl wallet owner import-daily-key --quantum-identity wallet-identity.json \
     --transfer-file new-daily.transfer
   ```

   It prints `the current daily key of the identity file`. An identity file
   from before the migration is refused (`the transfer file holds another
   daily key than the identity file names. ...`). Destroy the transfer file on
   both machines and on the medium. Check the inventory: `Keys: (1)` with the
   role `daily` here, and no row of the new daily key on the rescue machine.
8. **One small order from the new signing machine**, until `submit` answers
   `confirmed`. Only then is the new daily key known to work. For a seat, the
   next coordinator command is held back once (`the wallet was used without
   this journal`); record what was done with `owner-seen`.
9. **Clear up.**
   - The rescue machine's vault now holds the old rescue key and the new one
     (`Keys: (2)`, both with the role `rescue`), and the new daily key as well
     if step 7 was done without `--remove-from-vault`. Where the rescue key
     waits on paper only (the team's seat): destroy that vault file and every
     words file, and restore the new rescue key from the new paper with
     `--only rescue` when it is next needed (`restored the current keys of the
     identity file`, `Keys: (1)`). Where the vault is kept: the record of the
     old rescue key does no harm; destroy every words file.
   - A machine that once held both keys and from which the current daily key
     was exported keeps the daily keys of earlier migrations (rows with the
     role `daily` whose `record` line names another fingerprint). They sign
     nothing for the wallet.
   - Destroy the old papers. The old keys sign nothing for the wallet any more,
     but an account that was deleted for unpaid storage and is opened again
     obeys the wallet's **first** keys: this is one more reason to keep at
     least 1 TOS in the wallet, and the first words are not kept "just in
     case".
   - If the lost machine turns up, it is not used again. Its `sign` ends with
     `command failed: the wallet obeys other keys than the current ones of this
     identity file. Its keys were replaced without this file: ...`; given the
     new identity file it asks about the wallet's history and, after the words
     `adopt chain state`, says `Your answer is recorded for no key: this vault
     holds none of this wallet.` and signs nothing.

**The signing ledger of the machine that signs next.** Each machine has its
own ledger, and no ledger knows what another machine signed.

- *The rescue machine's first signature* takes `--new-ledger` at `sign` and
  the typed words `new ledger`. The screen then says `NOTE  the wallet has been
  used (epoch E, next daily nonce N, next rescue nonce M), and this ledger has
  no record from before` and `... your answer is recorded with it, for the
  rescue key only: this vault does not hold the daily key.` The tool's warning
  there (wait until the deadline of every earlier signature has passed, at most
  3,600 s) is about one payment made twice. A pause and a migration pay
  nothing, so they are signed at once. Once one of them is `confirmed`, a
  request the lost machine signed and that has not been executed can no longer
  be executed. It proves nothing about a request that was executed before it:
  the lost machine may have signed a payment that went through while its
  confirmation never reached you.
- *A payment made in the place of one the lost machine may have made* is
  therefore signed only after you have settled what happened to the first one,
  also when the pause or the migration is already confirmed. Look at the
  wallet's transactions on the chain from the last result you hold up to the
  confirmed pause or migration, and at the balance of the account that was to
  be paid. An answer of `unknown` is not "not paid", and a deadline that has
  passed does not undo a payment that was executed. The two ledgers cannot see
  each other, so no tool refuses the second payment; this check is yours.
- *The new signing machine's first signature* takes `--new-ledger` and the
  words `new ledger` in the same way, and says `for the daily key only: this
  vault does not hold the rescue key.` After a confirmed migration no deadline
  has to be waited for: what the lost machine signed and was not executed can
  no longer be executed. A payment that repeats one of the lost machine's
  still needs the check above. A new ledger is what was rehearsed. Never put the coordinator's online ledger in its place, and
  an older copy of the lost machine's ledger makes `sign` ask about everything
  that copy does not know.
- *Later signatures of the rescue machine* use the ledger it has. Keep that
  file when the vault is destroyed.
- *A signed file of the lost machine that is sent after the change is not
  executed.* As observed in the rehearsal, `submit` of an order that the old
  daily key had signed, sent after the migration and before its deadline,
  answered `unknown` with `authority_changed` true (`the transaction of the
  wallet is not found`), and the wallet made no transaction for it. For an
  operation of the coordinator that was open at the change, this is the case
  of `owner-close` (below).

### New keys for a wallet that works: migration

A planned change of both keys, with the signing machine at hand.

1. `owner-idle` first, and go on only when it exits 0.
2. Steps 2, 5 and 6 of the rescue above: the rescue machine restores the rescue
   key if it waits on paper, makes the new keys, and signs the migration. A
   rescue machine that has signed before uses its ledger as it is; `sign` asks
   nothing about the daily key's orders, which were signed elsewhere by
   arrangement.
3. On the signing machine: put the coordinator's identity file, which now names
   the new keys, in the place of the old one, and import the new daily key
   from the transfer file that the rescue machine wrote after the confirmed
   migration (step 7 above: `export-daily-key --successor new-keys.json
   --remove-from-vault` there, `import-daily-key` here). The vault then holds
   the old daily key and the new one (`Keys: (2)`, both with the role
   `daily`); the import replaces no record, and `sign` uses the new one. **The signing machine keeps its
   ledger**: no `--new-ledger`, no `--adopt-chain-state`, and `sign` asks no
   question about the migration, which a machine with the daily key alone is
   not asked about. Until the new identity file and the new key are there,
   `sign` refuses with `the wallet obeys other keys than the current ones of
   this identity file`.
4. Steps 8 and 9 of the rescue above.

If the migration fails or expires, the old keys remain the wallet's keys:
destroy nothing, and prepare it again.

### `owner-close`: the authority changed while a request was open

```text
the wallet's authority changed while generation N of OP was open, and the owner's tool cannot tell whether the request ran before that. Running this command again will not change it; nothing is prepared or renamed. Only the owner can decide, from the wallet's whole history: see `owner-close`
```

- **Journal:** `prepared` or `broadcast`; the tool answers `unknown` with
  `authority_changed` true, and will always do so. The request can never execute
  **from now on**; what is not known is whether it executed **before** the
  change.
- **Only then** is `owner-close` the right command. It refuses a plain
  `unknown`, a finished operation, and a record that is not an offline owner's.
- **The owner** looks at every transaction of the wallet from the one before the
  request was prepared to the one that changed the authority, on a node or
  explorer that holds the whole history, for the request hash. Then, at a
  terminal, one of the two commands below. It asks the tool once more without
  sending anything, then asks the person to type the operation id.
  `--executed` ends the operation as `settled` (the result carries no amounts; a
  withdrawal's record shows them empty). `--not-executed` ends it as
  `closed-manual`: another attempt needs `retry` and gets a new name, and the
  old name is never prepared again.

```bash
# The request ran: name its transaction and logical time.
python3 "$S" owner-close --ceremony ./ceremony "${O[@]}" --id <OPERATION> \
  --executed --tx <TX_HASH> --lt <LOGICAL_TIME> \
  --source "<WHERE THE HISTORY WAS READ>" --decided-by "<OWNER>" --reason "<TEXT>"

# The request did not run: name the first and last transaction read
# (the last is the one that changed the authority) and how many were read.
python3 "$S" owner-close --ceremony ./ceremony "${O[@]}" --id <OPERATION> \
  --not-executed --checked-from <TX_HASH> --checked-to <TX_HASH> --checked-count <N> \
  --source "<WHERE THE HISTORY WAS READ>" --decided-by "<OWNER>" --reason "<TEXT>"
```

- **This path is not safe; it only puts the risk in the open.** A wrong
  `--not-executed` leads to a second payment that nothing here can notice.
- **Nothing checks what is typed after `--executed`.** The command does not look
  up `--tx` or `--lt`, on the chain or anywhere else. In the rehearsal it
  accepted a transaction of the wallet that was not the request's (the pause
  itself) and recorded the operation as `settled`. Its own question says so:
  `Close OP (generation N, request HASH) as executed, decided by WHO? The tool
  cannot check this. Type the operation id to confirm:`. A wrong `--executed`
  records as done a payment that was never made (for a deposit: principal that
  is not in the pool), and no later command notices. The transaction named is
  the owner's statement and nothing more.
- Afterwards the next request of the wallet stands in a new epoch: record it
  with `owner-seen` as above.

### `owner-abandon`: give up a plan that is no longer wanted

For an operation that is `planned`, whose every request ever written is recorded
as proven expired (or none was written), and whose next generation's directory
holds nothing. Typical: the amount is no longer the right one; a return of
principal whose gap changed; a transfer by identity whose `prepare` the tool
refused (the copy of the recipient's identity file in the generation's
directory, unchanged, is not in the way).

```bash
python3 "$S" owner-abandon --ceremony ./ceremony --id <OPERATION> \
  --decided-by "<NAME>" --reason "<TEXT>"
```

At a terminal; it asks the person to type the operation id. It sends and reads
nothing. The operation becomes `closed-manual`, its name is never prepared again,
and it no longer keeps the wallet's other operations out. It refuses an
operation with a request open: finish that by running its own command until the
request is proven expired. `record --abandoned` is not the command for an
offline owner's order.

Which of the four:

| Situation | Command |
| --- | --- |
| About to pause, lock or change keys | `owner-idle` first |
| A request was held back: the wallet was used without the journal, and a person knows by what | `owner-seen` |
| An open request under a changed authority (`unknown` with `authority_changed` true) | `owner-close`, by the owner |
| A planned operation, all requests proven expired, not wanted any more | `owner-abandon` |
| Anything else that is open | the operation's own command, again |

### The owner wallet's account is frozen or gone

The tool refuses every order for a frozen account, so a run ends with `the
owner's tool prepared no request for OP (exit status N): ...; nothing was
recorded` and the operation stays `planned`. Recovery is the tool's own; from
its help:

| Command | Help text |
| --- | --- |
| `tosctl wallet owner keep-state` | Online: write the wallet's present state to a file, to restore the account with if it is ever frozen |
| `tosctl wallet owner restore-state` | Online: for a frozen wallet, check a kept state against the frozen hash and write the file that a transfer from any funded wallet carries to restore the account |
| `tosctl wallet self-pay-restore` | Restore keys of a Quantum self-pay wallet from their 24 words |
| `tosctl wallet owner new-keys` | Offline: make the two keys that a migration will install |

Keep at least 1 TOS in the owner wallet at all times, and keep its state after
every order, with the seat's public files (it holds nothing secret):

```bash
"$OWNER_TOSCTL" wallet owner keep-state \
  --quantum-identity ./ceremony/owner-wallets/<WALLET>/wallet-identity.json \
  --owner-config ./ceremony/owner-wallets/<WALLET>/owner-online.json \
  --output <NEW_STATE_FILE>
```

Run it only while no coordinator command for the wallet is running. For a
deleted account the tool has no supported recovery: stop and contact the team
before sending anything to the address.

### A command crashed or was interrupted

Run the same command again. Every transition is written to the journal before
the next step, and the run that follows starts with the look.

| Stopped | The next run |
| --- | --- |
| before the tool wrote the request | prepares the same generation |
| after the tool wrote the request, before the journal line | records the request it finds. For an order to the pool, the tool's own statement of the pool was lost with that run, so the request is **withheld**: it is not handed over, stays open until the tool proves it expired, and the next generation follows. Run the command again after its deadline |
| after `prepared` | hands the same request over again |
| during or after sending, before the result was recorded | looks; records the result the tool gives now. If it says `whether the message was sent is unknown: generation N stays open ...`, run it again |
| after the result line | reports the settled record; sends nothing |

A lost signed file with the request directory still there: sign the same
directory again (the signing ledger hands out the same bytes), or let the request
expire. A lost request directory: the journal holds the request file's text, and
the look uses a copy rebuilt from it; that copy has no proofs and cannot be
signed.

## 8. A hung owner tool and the journal lock

One lock covers the whole journal: `operations/.lock` in the ceremony directory.
Every command takes it, and **every tool process that a command starts inherits
it**. The lock belongs to the open file, not to the command: while the tool, or
a program the tool started, is alive, the lock is held, also when the command
that started it was killed. This is deliberate. Nothing may give an operation
up, call the wallet idle or start another run before a request or a message that
the tool is about to put out exists.

The consequence: **a hung tool keeps the journal locked**, and every command,
for every wallet of the ceremony, ends with

```text
another run, or a signing tool that a run started and that is still running, holds the operations journal lock (...); wait for it, then run again
```

A command that is still alive ends its tool by itself: 180 s for a look, 300 s
for `prepare`, 420 s for a sending run (`the owner's tool did not answer within
N s ...; nothing was recorded from this run: run the command again`). On Linux
the tool is also sent a termination signal when its command dies; the tool
need not end on it. A tool that survives both keeps the lock.

**See who holds it:**

```bash
fuser -v ./ceremony/operations/.lock
```

It lists every process that has the lock file open, with its process id and
command name. A coordinator command that is still working shows up as well:
wait for it. Look at a listed process before touching it:

```bash
ps -o pid,ppid,etime,args -p <PID>
```

**The fix is to end that process by its id, by force**, and only when it is
positively the owner's tool (or a program it started) left over from a command
that is gone:

```bash
kill -KILL <PID>
```

Only the forced signal is used. On the plain termination signal the tool need
not end: it can go on with the operation it was in, and a tool that was waiting
for an answer can then still send its message. The same holds for a process
that is **stopped** (state `T` in `ps -o pid,stat,args -p <PID>`: it was
suspended, for example with Ctrl-Z or by a debugger): never continue it first.
The forced signal ends a stopped process as it is; one that is continued
resumes its work.

A program the tool had started is not ended with it and holds the lock on its
own; it is listed by `fuser` and ended the same way, by its id.

**Look whether it is gone**, without touching the lock file:

```bash
ps -p <PID>
fuser -v ./ceremony/operations/.lock
```

Both only look, and both are a diagnostic, not a proof. `ps` lists no process
once it is gone. An empty answer of `fuser` does not establish that the lock is
free: a user who may not see every process is not shown a file that such a
process has open, and a permission error is not "free" either. What establishes
that the lock is free is the operation's own command taking it when it is run
again. That command refuses with the text above while anything holds the lock,
so a wrong reading of `fuser` cannot lead to two runs at once.

**Then settle the operation through its own command**: run it again. It starts
with the look, so what the ended tool had or had not done is read from the tool
and the chain. Until that look has recorded a result, **the outcome is unknown,
never "not sent"**: a tool that was ended during a sending run may have put its
message out before it died. Do not send it another way, prepare the business
under another name or `retry` it (section 7, "The result is `unknown`").

**Never delete, move, replace or recreate the lock file.** The lock is on the
open file. A new file at the same path is a different lock: the next command
would take it while the hung tool still runs, and two runs could then prepare or
send for the same wallet. For the same reason do not copy the ceremony directory
and work in the copy while a tool is alive.

## 9. Limits

### What is trusted local state

- **The tool's signing ledger is not tamper-evident.** The tool checks the
  file's format and its wallet; it cannot notice an entry that was changed or
  removed by hand, or an older copy put in its place. What protects the signing
  machine's ledger is where it lives. One signing machine per key of a wallet
  (the daily key on one, the rescue key on another; section 3), and never two
  machines for the same key; never edit a ledger; a ledger in doubt is treated
  as lost (the tool's text on its signing ledger).
- **Two ledgers do not see each other.** The daily machine's ledger does not
  know what the rescue machine signed, and the reverse. The tool refuses an
  operation that was used through the other key only within one ledger. With
  the keys on two machines, that an order is not paid once by each key rests on
  the owner: a payment is signed with `--rescue` only while the wallet is
  paused, or after what the daily machine signed has expired (section 7).
- **The coordinator's journal** (`operations/`, `owner-seen/`) is append-only
  files that the commands trust. It is not sealed either. Move the ceremony
  directory (with `owner-requests/`) and the tool's online ledger together when
  the coordinator moves.
- **The seat's public files** are placed by a person. Their SHA-256 is pinned by
  the manifest for genesis only; afterwards the tool may rewrite the identity
  file when the wallet's authority changes. What holds from then on is that the
  owner's address was derived from the file as it is
  (`owner-identity-checks.jsonl`, section 3).
- **`owner-identity-checks.jsonl`** is an append-only file that the commands
  trust, like the journal. A line says that the executable with the recorded
  SHA-256 derived the address; nothing pins which executable that must be. A
  command that is given the tool asks for a line of that executable; the guard
  before a signature has no tool and takes the line of any. A person who can
  write the ceremony directory can write a line, and can write the journal
  record that ends the terms of a first payment.
- **Possession of the keys is not established** by registration or by
  `check-identity` (section 1): the tool derives an address from public keys
  and proves nothing about who holds the private ones.
- **`owner-close` and `owner-seen` record a person's judgement.** The commands
  check the form and the preconditions, not the judgement.
- The coordinator's sequence check is an early warning. The check that binds is
  the signing machine's.

### What the tool cannot tell apart

- A request under a changed authority: executed before the change, or never.
  The answer stays `unknown` with `authority_changed` true (`owner-close`).
- A record with no known expiry where another request executed at its place in
  the wallet's sequence: the tool cannot tell "this request ran, further back
  than the 256 transactions it searches" from "another request used the nonce".
  The answer is `unknown`. The commands here avoid the case by never preparing a
  second request of a wallet while one is unfinished, and by closing a
  generation only on a proven expiry; it can arise only when the wallet is used
  outside the journal.
- Whether a pool exists already at `sign`: a `deploy-pool` order for an existing
  pool of the wallet adds a deposit to it.
- For a transfer by identity: whether the identity in the request is the wallet
  the owner means (only the owner's reference, or `--recipient-identity`, tells),
  and the recipient's state (reported by the online machine only).

### What is not available

- **A standby pool has no offline owner, and `promote` is refused** where either
  seat has one: a promotion is signed with keys held on the coordinator.
- **One owner wallet owns one seat's pool.**
- A pause, a lock, a migration and every use of the rescue key are the owner's,
  with the tool directly.
- **Both keys follow from one set of 24 words**, so the machine that creates
  the wallet, or the new keys of a migration, holds both for a moment: it must
  be the offline rescue machine. The tool cannot make a rescue key that the
  words of the daily key do not give. Whoever reads the paper has both keys;
  the split is between the machines, not in the backup.
- **Old copies and backups of a vault file still contain a key that was
  removed from it.** `export-daily-key --remove-from-vault` rewrites the vault
  file of that machine and nothing else (section 3).
- **The transfer file is only as strong as its passphrase.** The tool accepts
  one of 12 bytes; use a long random one, carry it apart from the file, and
  destroy the file after the import. Until then, whoever has the file and the
  passphrase has the daily key.
- The owner wallet's history is not scanned on the coordinator (the gate that a
  wallet whose key is held there passes before every signature). The fence, the
  sequence check and the signing machine's ledger stand in its place.

### Verified in rehearsal

The commands were first tested with a stand-in for the tool and a simulated
chain, and against result lines and request files that the real tool wrote.
On 2026-12-30 they were rehearsed with the real tool, built from the branch that
carries it, on two machines: one chain with two seats, and a second with three
seats for the return of principal. No finding of that rehearsal put value at
risk; what it showed the manual had wrong is corrected in the sections named.
The same day the two keys were rehearsed apart, on the second chain: a new
wallet with a pool of its own, used with the tool directly, its daily key on
one machine and its rescue key on another, each machine in a sandbox without a
network. That wallet owns no seat, so the coordinator's journal took no part in
those rows.
Last, on the same chain, the hand-over of the daily key in a transfer file was
rehearsed as section 3 and section 7 now describe it, with a build of the tool
that has the two commands: a new wallet made on the rescue machine, and the
registered owner of a seat, whose keys were put apart in the same way, for the
coordinator's journal. An offline machine was a unix user in a sandbox without
a network there as well: 44 runs of the tool, no network system call.

| What | Verified in rehearsal |
| --- | --- |
| `pool --quantum-owner`; the manifest and genesis admit the public files | yes, both runs |
| `check-identity` of the real tool at registration and before `fund-owner-` and `fund-second-`, in a ceremony | yes, both runs |
| A refusal of `check-identity` (status 3, status 1) with the real tool leaves nothing signed | no |
| A wallet made for another network is refused at registration | yes (the text for two public files that disagree; section 3) |
| An identity file rewritten by the real tool after a pause or a migration is derived again and the seat counts again | partly: an order after a migration ran; the count of seats was not looked at |
| `fund-owner-` to a workchain-0 owner settles on both validators | yes |
| `onboard --host`: `principal-` through one signing trip | no (the offline seat was onboarded with `--no-host`) |
| `onboard --no-host --team-operator-run`: `deploy-pool-` and `principal-` | yes, both runs |
| `second-unit`: `principal2-` | yes |
| The pool address computed by the tool equals the recorded one | yes |
| The signing screen lines named in section 2, for each order | yes: 31 comparisons of the printed lines with the screen, all equal |
| Time needed for one signing trip against the 1,800 s default | not measured; every trip of both runs fitted the default |
| `withdraw --amount`, `withdraw --all`, a short payment | `--amount` and `--all` yes, and the refusals while an election is open and for too much; a short payment no |
| `return-principal`, also with a changed gap | yes, twice, on a chain with three seats, and its hold-back while an election is open; a changed gap no |
| `change-validator` to a second host | yes, and back |
| `owner-fund --to` (workchain 0 and masterchain) | yes |
| `owner-fund --to-wallet` to a wallet that is not active yet | yes |
| `fee-wallet --activate`, `owner-fund --to-fee-wallet`, `top-up` from the fee wallet | yes |
| A request left to expire; the next generation under the same name | yes (validity 600 s) |
| A lost signed file; a signed file in the wrong directory | yes |
| A command killed before and after sending | at the crash points request, send, broadcast and settled yes; a kill by a signal no |
| The endpoint lost before and after the broadcast (`unknown`) | yes |
| A signed order withheld by a changed condition | yes |
| `owner-seen` after a use outside the journal | yes |
| `owner-idle`, then a pause; `owner-close` in both forms | yes; `--executed` as a command path only, with a transaction that was not the request's (section 7) |
| `owner-abandon` | yes |
| A lock; a new ledger on the signing machine; `--adopt-chain-state` | yes |
| A hung tool found with `fuser` and ended by its id | yes |
| `keep-state`, `restore-state` for a frozen account | `keep-state` and the refusal of `restore-state` yes; a frozen account no |
| Where the coordinator's `prepare` gets its proofs from; the endpoint in the tool's `chain_rpc` | yes: the coordinator's full node over JSON-RPC, workchain 0 included |
| The tool's key import | no |
| The wallet made on the rescue machine, both keys in its vault; the words proven there with `--only rescue`; `key ls` with the roles `daily` and `rescue`; `export-daily-key --remove-from-vault`; `import-daily-key` on the signing machine; one row on each machine afterwards | yes. The words were proven from a file in memory, in the place of a paper typed by hand; the passphrase was not carried by a person |
| An order of the imported daily key, its machine's first signature with `--new-ledger`, settled on the chain | yes: `confirmed`, for the new wallet, and `settled` for an operation of the seat's owner through the coordinator |
| The import refused: a wrong passphrase; a vault that holds a rescue key of the wallet; an identity file that names another daily key. The removal of a new daily key refused before its migration is signed | yes, with the texts quoted in sections 3 and 7 |
| Rescue with the signing machine gone and the keys handed over by file: pause, new keys, migration, the new daily key exported with removal after `confirmed`, imported on a new machine, that machine's first order | yes: `confirmed`; the rescue machine listed `rescue` rows only afterwards |
| The rescue key alone restored with `--only rescue` on a machine without a vault of the wallet (rehearsed with the earlier procedure, in which the wallet was made on the signing machine with `--only daily`) | yes. The words went from machine to machine encrypted, in the place of a paper typed by hand |
| A words file in a private directory under `/dev/shm`, for `wallet create` and for `self-pay-restore`; a words file with mode 0644 refused | yes, with a wallet made for this test only |
| An order of the daily key from the signing machine; a rescue request refused there; a daily request refused on the rescue machine | yes |
| Rescue with the signing machine gone: pause, a withdrawal with `--rescue`, new keys, migration, a new signing machine with the new daily key, an order from it | yes |
| The lost machine afterwards: `sign` refused with its own and with the new identity file; an order it had signed before, sent after the migration | yes: nothing signed; `unknown` with `authority_changed` true, no transaction |
| The rescue machine's vault destroyed and the rescue key restored from the new words, then signing with the ledger it had | yes, twice |
| A planned migration with the signing machine at hand: the new daily key beside the old one (imported from a transfer file, and in the earlier run restored from the words), the ledger kept, no question at `sign` | yes, both ways |
| `owner-idle`, `owner-close` and `owner-seen` for a seat after a rescue with the keys apart | yes, for a registered owner: an operation that was open, and signed on the lost machine, was answered with the text of `owner-close` and closed with `--not-executed`; the next operation was held back once, recorded with `owner-seen`, signed with the new daily key and `settled`; `owner-idle` exits 0 again. `--executed` after such a rescue no |
| A physical air gap on the owner's own hardware: machines without any network hardware, disk encryption, swap | no |
| A paper written and typed by hand; a passphrase carried by a person; a transfer file or an old copy of a vault that was left undestroyed | no |
