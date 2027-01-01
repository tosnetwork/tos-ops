#!/usr/bin/env python3
"""Bring the registered validators into ordinary elections (coordinator side),
and drive load through a post-quantum high-volume wallet.

The registered validators are every record in the ceremony's
genesis-records.json: the genesis set (genesis-set.json, the team's validator,
in the zero state) and the external validators registered before genesis, who
stand from the first election. Every pool stakes elections.stake_tos
(tos_lib.pool_amounts); a team pool is onboarded over SSH and only once the
ceremony has set elections.external_validators.

  fund    --ceremony DIR --tos-root DIR --fift PATH --rpc URL --confirm-rpc URL
          --to ADDRESS --amount TOS --label LABEL [--id ID] [--dry-run]
      Send TOS from the genesis bootstrap wallet (wallet v3 at -1:111...1).
      The transfer is signed with tos crypto/smartcont/wallet-v3.fif and a
      preloaded `<global id> constant tos-global-id`, so the signature commits
      to the testnet global id. Non-bounce, the sender pays fees, 300 s
      expiry. It is operation ID (default: the label; see onboard) and returns
      when both validators show it delivered. Refused once the bootstrap wallet
      has been swept (below), also with --dry-run. When ADDRESS is the fee
      wallet (fee-wallet, below) the payment is held to its cap, like every
      message signed here that pays it, whatever command made it.

  sweep   --ceremony DIR --tos-root DIR --fift PATH --rpc URL --confirm-rpc URL
          [--id ID] [--dry-run] [--exclude NAME ... --reason TEXT]
      The bootstrap wallet's final transfer, operation ID (default
      sweep-bootstrap): wallet-v3 send mode 160 (128 + 32: all of the remaining
      balance, then the account is deleted), value 0, non-bounce, empty body, to
      the ConfigParam 5 blackhole -1:ff...ff. Refused unless, read on both
      validators: live ConfigParam 5 names that blackhole and burns no fees;
      every pool in DIR/pools.json is registered in genesis-records.json and
      every genesis-set pool is recorded; the team pools' fund-op-, fund-owner-
      and principal- operations are settled, and an external pool's are either
      all settled (it was funded and must stand) or all absent (it was never
      funded: the report lists it as not onboarded, and its allocation is burned
      with the rest); ConfigParam 34 and 32 are both elected sets (each matched
      by an Elector result) holding every team pool and every funded external
      pool and no other validator, the previous one older; every
      pool holds a frozen, unbanned stake in both results; every operator wallet
      holds at least the first recovery's measured cash plus the fee allowance;
      and no other bootstrap operation is open. An external pool that was funded
      (any of its onboarding operations exists) but never stood refuses the sweep
      until it is excluded: --exclude NAME (repeat for each) with --reason TEXT
      writes a settled sweep-exclusion record, sweep-exclude-NAME, to the journal
      once every other prerequisite holds; later runs honor it. Its principal
      stays in its pool, whose owner key is offline here, and `withdraw` takes it
      out later. A team pool and a never-funded one cannot be excluded. With
      --dry-run, --exclude is checked and nothing is recorded. --dry-run checks all of that and
      the wallet's history and prints the transfer it would sign; it signs and
      writes nothing. A sweep settles when its transaction deleted the wallet and
      sent one message to the blackhole, the wallet reads deleted on both
      validators, the blackhole's transaction credited nothing, and the burn is
      verified in that block: the run stops pending with the block id, and a
      person runs record --settled --hint TX --block-boc FILE with that block's
      file (lite-client getblock with -D DIR saves it under its file hash). After
      it the bootstrap wallet is retired as a funding source: fund refuses.

  top-up  --name NAME --id ID [--new] --amount TOS --ceremony DIR --tos-root DIR
          --fift PATH --rpc URL --confirm-rpc URL [--dry-run]
      Fee money for NAME's operator wallet from its pool owner (the owner holds
      the reserve and the rewards it withdraws), as operation ID of kind
      owner-fund: a non-bounce transfer signed here with the owner's offline key,
      settled like fund (the operator's credit equals the value). The operator
      wallet is the one holding the pool's validator role on chain. It may be
      active, or not deployed yet (uninitialized, no code): a seat moved to a new
      host is topped up before its wallet activates itself from that balance. The
      dry run and the result name the state. Refused for a frozen wallet or any
      other state, and unless the owner keeps the value, a withdrawal message and
      its fee. --dry-run checks and signs nothing.
      For a seat with an offline owner the owner signs nothing: the fee wallet
      (see fee-wallet) pays, as operation ID of kind fund, signed here with the
      fee wallet's key, under the same conditions with the fee wallet in the
      owner's place (it must hold the value and a fee). It pays only the wallet
      holding the validator role of NAME's recorded pool, never a pool, a pool
      owner, the blackhole, the Elector, the bootstrap wallet or itself.

  owner-fund --name NAME --id ID [--new] --to ADDRESS --amount TOS --purpose LABEL
          --ceremony DIR --tos-root DIR --fift PATH --rpc URL --confirm-rpc URL [--dry-run]
      TOS from NAME's pool owner to a named workchain-0 address, as operation ID
      of kind owner-fund: the top-up's transfer (non-bounce, signed here with the
      owner's offline key, settled when the destination's credit equals the
      value, also for an undeployed wallet) with --purpose written into the
      record. Refused unless the amount is positive and the destination is a
      workchain-0 address that is not a recorded pool or pool owner, the
      blackhole or the Elector, and unless the owner keeps the value, a
      withdrawal message and its fee. These checks, and the gate (no other
      operation of the owner open, its history explained), run before the
      record is created, so a refused run leaves nothing open. --dry-run checks
      and signs nothing.
      For a seat with an offline owner (add --owner-tosctl PATH; one of --to,
      --to-wallet, --to-fee-wallet) the transfer is one order of the owner's own
      tool: the first run prepares a request and prints what the owner signs on
      the offline machine, and the command is run again (exit status 3 while it
      waits) until the tool reports what became of the request. Each run first
      looks at the open request, then checks what the owner must keep, then
      prepares or sends. An operation never changes under its name: a run that
      names another amount, recipient or purpose than ID was planned with is
      refused, also while the request waits for the owner, and says what is out;
      another payment is another operation (--new with a new --id). The
      recipient is given to the tool as it is named:
        --to ADDRESS        an account of workchain 0 or of the masterchain, which
                            the tool pays only when it proves it active (a wallet
                            that is not active yet is not paid this way); never a
                            recorded pool or pool owner, the blackhole, the
                            Elector, the owner itself or the fee wallet
        --to-wallet WALLET  another wallet of the owner's kind, active or not, by
                            its public identity file: the name of a recorded owner
                            wallet, or the absolute path of the file. The file is
                            copied beside the request, and the run prints the
                            address and the two birth keys the owner compares on
                            the signing screen with a reference of their own. The
                            payment is not bounceable and settles by its credit
                            alone; one that failed or whose outcome stays unknown
                            is never paid again by this tool: a person looks at
                            the recipient first
        --to-fee-wallet     the fee wallet, at the address its key derives, while
                            it is active and stays within elections.fee_wallet_max_tos

  fee-wallet [--activate --amount TOS] [--previous-ceremony DIR]... --ceremony DIR
          --tos-root DIR --fift PATH --rpc URL --confirm-rpc URL
      The wallet that pays the operators' fee money for seats with an offline
      owner: a wallet v3 in the masterchain (subwallet 0x46454557) whose key is
      created here once, in DIR/secret/fee-wallet.pk (address and self-deploy
      message in DIR/fee-wallet/, label fee-wallet in wallets.json). Prints its
      address, state and balance, and the most it may ever hold (the profile's
      elections.fee_wallet_max_tos, without which nothing is paid into it and
      no key or file is made).
      The key is kept as DIR/secret/fee-wallet.pk.new until the address file and
      the wallets.json record are written, and gets its name last: a run that
      was stopped is finished by running fee-wallet again (with the same address
      once it was recorded, with a new key before that), and it never keeps any
      other operation waiting. A key found under the final name without its
      recorded address was put there by hand: the commands that name the fee
      wallet refuse it, and the cap, which knows recorded addresses only, does
      not cover it.
      --activate gives it its first money from the bootstrap wallet
      (fund-fee-wallet) and its code (activate-fee-wallet); afterwards an offline
      owner adds to it with owner-fund --to-fee-wallet. A second run sends nothing.
      The cap holds for what the wallet has, what unfinished operations may still
      pay into it and the payment asked for, together; it is asked with the
      journal lock held before any message that pays the fee wallet is signed
      here, and for an offline owner's order when it is planned, before its
      request is prepared and before the signed order is sent.

  pool    --name NAME --operator ADDRESS --ceremony DIR --tos-root DIR --fift PATH
          [--previous-ceremony DIR]...
          [--quantum-owner ADDRESS --owner-wallet WALLET --owner-tosctl PATH]
      Before genesis, for one validator, team or external: record ADDRESS, the operator
      wallet `init-operator.sh --wallet-only` printed on the host, as op-NAME
      in DIR/wallets.json; make the pool owner, a wallet v3 in the masterchain
      (subwallet 0x504F4F4C) whose key is created here in
      DIR/secret/pool-owner-NAME.pk and never leaves this machine (address and
      self-deploy message in DIR/pool-owners/, label pool-owner-NAME in
      wallets.json); and derive the single-nominator pool of that owner and
      validator from the pinned code. The pool is the validator's staking
      account: its address is the validator id the operator's genesis record
      names and the node is bound to. Records pool, owner and operator in
      DIR/pools.json and prints them. Refuses a wallet an earlier epoch's
      ceremony recorded (see "Resets" below). Moves no value, reads no node.
      With --quantum-owner and --owner-wallet no owner key is made: the pool
      owner is ADDRESS, an existing workchain-0 wallet whose keys stay on its
      owner's offline machine, and pools.json records it with owner_kind
      "quantum-offline" and owner_wallet WALLET. A person first places that
      wallet's public identity file and online owner configuration in
      DIR/owner-wallets/WALLET/ (wallet-identity.json, owner-online.json); the
      identity must name this network, ADDRESS, and exactly one pool: NAME, with
      the operator given here, and the owner's tool PATH must derive ADDRESS and
      that pool from the identity's keys (`wallet owner check-identity`; each
      success is a line of DIR/owner-identity-checks.jsonl). The same is asked
      again before the bootstrap wallet pays the owner (onboard, second-unit).
      No key held here signs a message to that owner's address or to the seat's
      pool, and no such message is resubmitted, unless a line counts for the
      identity file as it is then: until fund-owner-NAME is settled as the
      bootstrap wallet's payment to that owner, only one whose report shows a
      wallet never used (tos_ops.py, Operations.offline_owner_guard,
      first_payment). The manifest and the genesis refuse such
      an owner likewise. One owner wallet owns
      one seat, who signs for a
      seat's owner never changes, and a standby pool has no such owner. A seat
      that joins after genesis is recorded before tos-coordinator.py join
      registers it; on the main network it has no other kind of owner. Such a seat is onboarded and given its second unit (onboard,
      second-unit; see "A seat with an offline owner" below), withdraws, returns
      its principal and changes its validator (withdraw, return-principal,
      change-validator), transfers with owner-fund and is topped up from the fee
      wallet (top-up). vacate takes it back from an operator that is gone. promote is
      refused: a standby has no offline owner.

  onboard --name NAME --host HOST --ssh-key FILE --ceremony DIR
          --tos-root DIR --fift PATH --rpc URL --confirm-rpc URL
          [--previous-ceremony DIR]...
      For one validator whose pool `pool` recorded and genesis-records.json
      names as a validator id (the team pool is the one in genesis-set.json),
      in order, stopping at the first failure:
      init-operator.sh on the host, refusing unless its operator wallet is the
      recorded op-NAME; fund it from the bootstrap wallet with fee money only
      (operator_funding_tos) and activate it; fund the pool owner with the
      stake money (the pool's principal, pool_owner_reserve_tos and
      pool_deploy_tos) and activate it; deploy the pool (the StateInit derived here
      from the pinned code, the owner and the operator wallet) with
      pool_deploy_tos from the operator wallet; register the pool and check
      any existing binding on the host; have the owner send the principal
      (pool_tos: one stake and the pool's headroom); check that the pool holds
      a stake and that the node reports custody for the pool's id;
      create a missing binding and run enable-elections.sh with the pool's stake.
      The second unit follows
      election 1 (second-unit, below).

      Every step that moves value is an operation (tos_ops.py; ids
      fund-op-, fund-owner-, activate-owner-, deploy-pool-, principal-NAME)
      journaled in DIR/operations/.
      The operator wallet's messages are built on the host by `tosctl wallet
      send --build-only` and checked, journaled and broadcast from here.
      Before each signature the signing wallet's history since its newest
      settled operation (or its baseline, or all of it when it has neither) is
      read on both --rpc and --confirm-rpc; unexplained transfers, another open
      operation of the wallet or history the two do not agree on refuse.
      Settlement is by hashes, on both. A rerun skips settled operations,
      resumes the configuration from the host's tosctl config, and refuses an
      open operation: a person resolves it with reconcile, record or resubmit.
      This form is for hosts the team operates. If the binding already exists
      disabled, confirm bidding should resume before adding --reenable-elections.
      Interrupted setup after binding creation requires the same confirmation.

  onboard --name NAME --no-host --ceremony DIR --tos-root DIR --fift PATH
          --rpc URL --confirm-rpc URL [--previous-ceremony DIR]...
      For a validator whose host only its operator touches: nothing here logs
      in to it. It takes an external pool, one genesis-records.json names that
      is not in the genesis set (the team pool is onboarded over SSH, on the
      team's own host; add --team-operator-run to take the team pool this way
      when no coordinator may log in to that host, and run
      tos-operator.py onboard there: refused for any other pool, and unless
      elections.max_factor equals elections.external_max_factor). The
      coordinator's steps, as the same
      journaled operations:
      fund-op- (fee money to the recorded operator wallet, which may still be
      undeployed), fund-owner-, activate-owner-, deploy-pool- (kind
      owner-deploy-pool: the owner sends the pool's StateInit with
      pool_deploy_tos, so the operator wallet sends nothing during onboarding)
      and principal-. Each is refused until its prerequisite reads on both
      validators (the owner active, the pool deployed with the pinned code and
      the two roles). Then it reads the operator's outcome on chain only: the
      pool still has its code and roles and holds a stake, and the operator
      wallet is active with at least a stake order and its fee. Until the
      operator wallet is active it prints the operator's command
      (tos-operator.py onboard on their host) and exits 3; rerun it after
      the operator reports done. The node's binding and the election task show
      on chain at the next election, as the pool's stake in the Elector.

  second-unit --name NAME --ceremony DIR --tos-root DIR --fift PATH
          --rpc URL --confirm-rpc URL
      Staged funding (owner decision 68). Onboarding funds one stake; this
      sends NAME's second unit (elections.second_unit_tos), the stake for the
      overlapping second election, and only once election 1's result is final:
      refused until both validators show the Elector's first election finished
      (its open election marked finished, or a past election recorded), and
      until NAME's principal- is settled. Two journaled operations:
      fund-second-NAME (bootstrap wallet to the pool owner) and
      principal2-NAME (the owner to the verified pool). Run it for every
      onboarded pool between election 1's close and election 2's opening
      (T + 22 h to T + 36 h); a rerun skips settled operations. The sweep
      waits for both.

  A seat with an offline owner: onboard (both forms) and second-unit, with
          --owner-tosctl PATH [--owner-tosctl-config FILE] [--valid-for SECONDS]
          [--owner-new-ledger]
      The same steps, amounts and conditions. What differs is who signs for the
      owner: fund-owner- pays the owner wallet named by the seat's public files
      and there is no activate-owner- (the wallet deploys itself with its first
      order); deploy-pool- (onboard --no-host), principal- and principal2- are
      orders of the owner's own tool, PATH. Each of them takes three runs of the
      same command. The first writes a request and ends with exit status 3,
      naming the directory the owner carries to the offline machine, the file to
      bring back and the request hash to compare there; nothing is handed over
      unless the pool the tool states is the seat's recorded and derived pool.
      After the signed order is placed, the next run sends it and settles the
      step only when the tool confirms the planned amount as credited and both
      validators read the pool with the pinned code and the expected roles.
      Every run first asks the tool what became of a request that is out, before
      any other condition; one owner wallet has one request out at a time. A
      signed order whose conditions no longer hold is not sent and is left to
      expire; a failed order is never sent again by itself (retry, below). These
      options are refused for a seat whose owner key is held here.
      With --owner-funded the bootstrap wallet pays the owner nothing: another
      wallet, in practice the team's own offline one, paid the same amount to the
      owner before (by the owner's identity file), and fund-owner- or fund-second-
      is recorded once both validators show that the owner holds it.

  participants --ceremony DIR --tos-root DIR --fift PATH --rpc URL --confirm-rpc URL
      Lists every participant of the Elector's open election, read on both
      validators (they must agree), with its stake, and flags any that is not
      a registered seat (DIR/genesis-records.json: the team pool and every
      seated external pool). Exit 0 when every participant is registered, 1
      when any is flagged or no election is open. Run it before each election
      closes. A flag cannot be blocked on chain: the coordinator announces it in
      the official channel and records it. Also flags a seat staking below a
      seat's unit and an unpromoted standby pool (standby-set.json) that stakes
      or holds more than its deployment credit, and lists the vacancies
      (seats_without_stake; not a seat still waiting for its second unit) and
      next_standby. Run at elections.vacancy_check_before_close_seconds (2 h)
      before elect_close in every election window.

  vacate --name SEAT [--reason TEXT] (common options)
      A seat with no stake in the open election and no recorded exception for
      it: an intent in vacancies.jsonl; the owner takes the pool's validator
      role (vacate-validator-SEAT); read on chain, with the election read again:
      complete, or, if the seat's stake landed meanwhile, the role goes back
      (vacate-restore-SEAT-k) and the vacancy is cancelled. Then the free
      principal is withdrawn (vacate-withdraw-SEAT-k). Rerun until
      principal_recovered: each unfrozen unit and every Elector credit for the
      pool is recovered (vacate-recover-SEAT-k), then withdrawn. Refused for the
      team pool and an unpromoted standby. For a seat with an offline owner the
      fee wallet takes the role and sends the recoveries, and the owner signs the
      role changes and the withdrawals offline (--owner-tosctl, as in onboard).

  promote --name STANDBY --vacated SEAT --probes FILE [--summary FILE] [--cancel]
          (common options)
      Standby #1 (standby-set.json order, less promoted, skipped and cancelled
      ones) into SEAT: refused unless SEAT's vacancy is complete and, read on
      chain now, its validator role is its owner and it has no stake in the
      open election; STANDBY is ready (a standby-probe row in --probes showing
      it synced within 8 h, onboarding settled, operator wallet active, its
      onboarding summary showing an active election unit; for a team host
      onboarded over SSH, onboard's own onboard-complete.jsonl record instead);
      its pool holds no principal; and the open
      election closes at least elections.promotion_min_seconds_before_close
      from now. An intent in promotions.jsonl, then fund-promote-STANDBY
      (bootstrap wallet to the owner, elections.pool_tos) and
      principal-STANDBY (owner to the pool), then complete. Its idle task
      stakes a seat's unit within a tick (40 s); from then on STANDBY is a seat.
      --cancel ends a stuck intent whose principal was never sent.

  skip-standby --name STANDBY --reason TEXT (common options)
      Pass an unready standby over (standby-skips.jsonl); the next is #1.

  excuse --name SEAT --election-id ID --exception X1..X6 --reason TEXT
      Record that SEAT's missing stake in election ID is excused under the
      reward rules' exceptions: vacate refuses it for that election.

  withdraw --name NAME --id ID [--new] --ceremony DIR --tos-root DIR --fift PATH
          --rpc URL --confirm-rpc URL (--amount TOS | --all)
          [--dry-run]
      Take stake principal out of NAME's pool (DIR/pools.json) to its owner, as
      operation ID (--new creates it; an existing id never changes its
      parameters, and a settled one only reports its outcome). The pool's
      WITHDRAW (op 0x1000, the pool's own withdraw.fif) is signed here with the
      owner's offline key as a bounceable 1 TOS transfer from the owner wallet.
      Refused while an election is open, and unless
      the pool is the recorded address with the pinned code and the owner role
      (the validator role may have been replaced). It settles when both
      validators show the pool's payment and the owner's transaction that kept
      it, at least the requested --amount (--all accepts a variable payment).
      A short payment is a terminal failure recording what was paid; a settled
      result is appended to DIR/withdrawals.jsonl. Only liquid balance can leave:
      a stake returns to the pool after stake_held_for.
      For a seat with an offline owner (pool --quantum-owner), with
      --owner-tosctl PATH [--owner-tosctl-config FILE] [--valid-for SECONDS]
      [--owner-new-ledger]: the same id, amounts and refusals, as a withdraw
      order of the owner's own tool, which attaches 0.5 TOS. A run first records
      what became of the id's open request, then checks what may leave, then
      prepares a request (exit status 3: the owner signs it on the offline
      machine and the same command is run again, without --new) or sends the
      signed order. A signed order that the checks no longer allow is not sent
      and is left to expire. The result records what the order asked for, what
      the pool paid and what arrived at the owner; --all asks for more than any
      pool holds and settles with what the pool paid. A pool that paid less
      than a fixed --amount ran the request all the same: it is settled with
      what was paid, the command ends with exit status 1 naming the rest, and
      the rest is another withdrawal under a new id. An order the tool reports
      as failed is never sent again; a person starts another attempt with retry.

  change-validator --name NAME --id ID [--new] --to ADDR --ceremony DIR
          --tos-root DIR --fift PATH --rpc URL --confirm-rpc URL [--dry-run]
      Give NAME's pool a new validator wallet ADDR (masterchain), as operation
      ID. The pool's CHANGE_VALIDATOR_ADDRESS (op 0x1001, the pool's own
      change-validator.fif) is signed here with the owner's offline key as a
      bounceable 0.1 TOS transfer from the owner wallet; the pool keeps the
      value. Refused while an election is open, when ADDR already holds the
      role, and unless the pool is the recorded address with the pinned code and
      the owner role. It settles when get_roles on both validators shows
      (owner, ADDR); a settled result is appended to DIR/validator-changes.jsonl.
      Restoring the operator wallet is the same command with --to set to it.
      For a seat with an offline owner, with --owner-tosctl PATH and its
      options as for withdraw: the same id and refusals, as a change-operator
      order of the owner's own tool, which attaches 0.2 TOS; look, check,
      prepare or send as for withdraw. The change is appended to
      DIR/validator-changes.jsonl only after get_roles on both validators
      showed (owner, ADDR); while the tool cannot say what became of the order,
      the seat's records stay as they are. pools.json keeps the operator the
      pool address derives from.

  reconcile | record --id ID (--settled | --failed a|b|c|d | --abandoned | --checkpoint) [--hint TX]
          [--block-boc FILE]
          | resubmit --id ID | baseline --wallet ADDR --reason TEXT
          (with --ceremony DIR --tos-root DIR --fift PATH --rpc URL --confirm-rpc URL)
      The person's side of an open operation (tos_ops.py): reconcile
      prints every record against the chain and every unexplained transfer;
      record verifies the evidence on both validators before it writes;
      resubmit sends the original message while it can still execute
      (a sweep's prerequisites are checked again first); record --settled of a
      sweep takes its burn block's file with --block-boc;
      baseline accepts a wallet's history from before the journal.
      Of these, an order of an offline owner takes only reconcile, which lists
      it, and retry (--step STEP --reason TEXT), after it failed or a person
      closed it as not executed: the new attempt takes over the plan and nothing
      of a request, and has a name of its own (STEP.attempt-N). An open one is
      finished by running its own command again; a planned one that is not
      wanted any more is given up with owner-abandon, not record --abandoned.

  owner-idle  --ceremony DIR --owner-wallet WALLET
  owner-seen  --ceremony DIR --owner-wallet WALLET --reason TEXT
  owner-close --ceremony DIR --owner-tosctl PATH [--owner-tosctl-config FILE]
          --id OPERATION
          (--executed --tx HASH --lt N |
           --not-executed --checked-from HASH --checked-to HASH --checked-count N)
          --source TEXT --decided-by NAME --reason TEXT
  owner-abandon --ceremony DIR --id OPERATION --decided-by NAME --reason TEXT
      For a seat with an offline owner (pool --quantum-owner); WALLET is its
      owner wallet's name. They read the journal and, owner-close only, ask the
      owner's own tool once without sending anything; none reads a node.
      owner-idle (read only) lists the wallet's operations whose request may
      still be signed or executed and exits 1 when there is one, 0 when there
      is none. Run it before every pause, lock or change of keys of the
      wallet: finish what it lists, or wait until it is proven expired, first.
      owner-seen is for a person at a terminal: after the wallet was used
      without this journal (the rescue key, a pause, a lock, new keys), the
      place of the request just prepared becomes where the wallet's sequence
      goes on. It changes no operation.
      owner-close is for the owner, at a terminal, and only when the wallet's
      authority changed while a request was open, so that the owner's tool
      answers unknown with authority_changed true: it then cannot tell whether
      the request ran before the change. The owner looks at every transaction
      of the wallet from the one before the request was prepared to the one
      that changed the authority, on a node or explorer with the whole
      history, and records the judgement with that evidence. --executed ends
      the operation as done. --not-executed ends it as closed-manual; another
      attempt then needs retry and gets a new name, and the old name is never
      prepared again. A wrong --not-executed leads to a second payment that
      nothing here can notice. Every other open request is finished by running
      its own command again.
      owner-abandon is for a person at a terminal: it gives up a planned
      operation that is not wanted any more, so that it no longer keeps the
      wallet's other operations out or the wallet from being idle. Only when
      every request ever written for it is recorded as proven expired (or none
      was written) and the directory of its next request holds nothing. Its
      name is never prepared again; it sends and reads nothing.

  load   --ceremony DIR --tos-root DIR --fift PATH --rpc URL --key-tool PATH
          --state DIR --funding-owner NAME
          [--target-gas-per-block N | --batches-per-second R]
          [--actions-per-batch K] [--duration S] [--relayers N]
          [--send-rpc URL]... [--watch-rpc URL]... [--transfers skip|deliver]
          [--deploy-amount TOS] [--relayer-amount TOS] [--dry-run]
          [--rpc-budget REQUESTS/SECONDS] [--unanswered-stop SECONDS]
          [--previous-ceremony DIR]...
      Load test through a post-quantum high-volume wallet
      (crypto/smartcont/pq-highload-wallet-code.fc). Once: an ML-DSA-44 key
      (tos-pq-key keygen) and the wallet state (new-pq-highload-wallet.fif)
      are created in the --state directory (0700, keys 0600; never put it in
      a repository), N wallet-v3 relayers on the basechain get their own keys
      there, and pool owner NAME (--funding-owner) funds and deploys all of
      them, each transfer an owner-fund operation: load never spends the
      bootstrap wallet. Their addresses go to DIR/wallets.json as
      load-<wallet address prefix>/highload and .../relayer-I, and an address an earlier epoch recorded is refused, so a
      --state directory is never carried over a reset. The wallet has no external handler: a relayer forwards each
      signed request in an internal message whose value pays the compute, and
      gets the rest back. Batches of K transfers are signed with tos-pq-key
      and go out up to four per relayer external message, spread over the
      --send-rpc endpoints (default --rpc; a node admits 30 external messages
      per 10 s from one JSON-RPC server, so high rates need several), at R
      batches/s or at the rate that puts N gas into each basechain block
      (block interval measured first; gas per batch from the wallet's profile,
      then from its own transactions). --transfers skip (default) asks for
      more than any balance, so the action phase skips each transfer: full
      compute, no message. deliver sends real transfers to the relayers, but a
      collator defers a sender's messages past 10 per block and drains them
      slowly, so it is refused above 40 transfers/s. The relayers pay for every
      batch and are topped up from the funding owner while the test runs.
      Query ids continue across runs (load-state.json). Each second it prints
      batches sent, accepted (the relayer's seqno moved), failed and executed
      (the wallet recorded the id); at the end it writes summary-<time>.json
      with batches, transfers, gas and the fees spent (balance delta of the
      wallet and the relayers, top-ups included). It stops after the messages
      in flight on SIGINT, and on its own when a --rpc or --watch-rpc node's
      masterchain head is older than 60 s, a balance (the funding owner's
      included, --owner-floor) falls below its floor, or a node has answered
      no safety read for --unanswered-stop seconds (default 30); one failed
      read never stops it, but any failed read before the start refuses it.
      A node admits 600 JSON-RPC requests per 10 s from one address, and every
      client behind the same tunnel shares them (the coordinator's monitor and
      samplers too): every call of a load run, funding and native-finality
      history pages included, waits for room in --rpc-budget per endpoint
      (default 200/10; refused unless it can never admit more than 200 in any
      10 s, so 100/5 or 20/1 pass and 1000/100 or 201/3.4 do not), and a read
      the node refuses for now (RATE_LIMITED, a timeout or another retryable
      UPSTREAM_UNAVAILABLE, a block it has not applied yet, no connection) is
      retried with backoff for up to 10 s (30 s for a block not applied); a
      broadcast is never repeated. Each pass of the send loop's reads (a
      safety check 10 s, a verification or relayer poll 5 s, qualified runs
      included, budget waits, retries and each request's own timeout included)
      is cut off at its deadline: no attempt starts after it, and a qualified
      check larger than one pass resumes at the read it had not finished
      (an id's --confirm-rpc answer, a source's genesis, a balance). The unanswered
      window starts at the endpoint's first failed attempt, whichever read
      made it. A safety check reads the least recently tried head or balance
      first, so a pass cut short resumes where it stopped, and any head or
      balance not read for --unanswered-stop seconds stops the run; the scan
      and the getter fallback take turns going first when a pass is cut short.
      Execution is read from the
      wallet's transaction list (one getTransactions page every 3 s, paged
      back to the last transaction already seen), not one getter call per
      batch; the processed? getter is asked only for an id still unseen 15 s
      before its 60 s grace ends. A relayer's seqno is first read 2 s after
      its send and then at most 4 times per second across all relayers.
      --dry-run signs one batch into DIR/dry-run-<time>/ and broadcasts nothing.

Resets. Every testnet epoch uses global id 2, so a wallet key that survives a
reset accepts again whatever was signed for it on an earlier epoch. pool, onboard
and load take --previous-ceremony once for every earlier epoch's ceremony directory
and refuse a wallet identity recorded there (its wallets.json, the bootstrap key
in its genesis.json, or for a ceremony older than both its secret/main-wallet.pk,
whose public key fift derives). A previous ceremony that records nothing is
refused. An operator whose host kept /var/lib/tos-ctl over the reset still has
the old wallet key; init-operator.sh then prints the old address and pool
refuses it before a pool is derived from it.

URL is a JSON-RPC endpoint of a live node (for example a validator's loopback
listener through an SSH tunnel, http://127.0.0.1:18081/jsonRPC). The amounts
are network/profile.json `elections`. The pool owners' keys and the bootstrap
key never leave this machine; the host only ever sees the signed messages.
"""

from __future__ import annotations

import argparse
import base64
import calendar
import functools
import json
import math
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import NamedTuple

sys.path.insert(0, str(Path(__file__).resolve().parent))

import host_naming  # noqa: E402
import tos_lib as lib  # noqa: E402
import tos_ops as ops  # noqa: E402
import tos_owner as owner_orders  # noqa: E402
import validator_host as vh  # noqa: E402
from load_finality_window import AdmissionClosed  # noqa: E402
from validator_host import check_custody, configure_pool, raw_from_friendly  # noqa: E402

BOOTSTRAP_WALLET = "-1:" + "1" * 64
NANO = 10**9


# ---------------------------------------------------------------- pure helpers


check_raw_address = lib.check_raw_address


def previous_wallets(args: argparse.Namespace) -> list[dict[str, str]]:
    """The wallet identities of every earlier epoch named with --previous-ceremony."""
    fift_lib = Path(args.tos_root) / "crypto" / "fift" / "lib"

    def derive(key: Path) -> bytes:
        return lib.wallet_public_key(Path(args.fift), fift_lib, key)

    return [lib.previous_wallets(Path(d), derive) for d in args.previous_ceremony or []]


def record_fresh_wallets(
    ceremony: Path, wallets: dict[str, str], previous: list[dict[str, str]]
) -> None:
    """Refuse a wallet an earlier epoch used, then add it to this epoch's wallets.json."""
    lib.record_wallets(ceremony, lib.check_fresh_wallets(wallets, previous))


# The earlier epochs whose wallets a seat with an offline owner was checked against:
# one label -> identity map per epoch, public, kept in the ceremony.
HISTORY_FILE = "previous-epochs.json"


def recorded_history(ceremony: Path) -> list[dict[str, str]] | None:
    """The earlier epochs this ceremony records (HISTORY_FILE), or None when it
    records none. A record that is not a regular file holding at least one epoch,
    each a map of wallet identities, is refused. It reads one file and changes
    nothing."""
    path = Path(ceremony) / HISTORY_FILE
    if not lib.check_entry(path, lib.RECORD_FILE):
        return None
    try:
        epochs = json.loads(path.read_text())["epochs"]
    except (ValueError, KeyError, TypeError) as exc:
        raise lib.OpsError(f"{path} is not a record of earlier epochs ({exc!r})") from exc
    if not isinstance(epochs, list) or not epochs:
        raise lib.OpsError(f"{path} records no earlier epoch")
    # An epoch without a wallet is refused where the wallets are checked against
    # it (lib.check_fresh_wallets), for the command and for whoever only asks.
    return [lib.check_wallet_map(epoch, f"{path}, epoch {n}") for n, epoch in enumerate(epochs, 1)]


def history_writable(ceremony: Path) -> None:
    """Refuse a record of earlier epochs that the next run told one more could
    not replace: what stands at its name, or at the name it is written under
    first, is not a regular file. It reads two directory entries and changes
    nothing."""
    for path in lib.record_paths(Path(ceremony) / HISTORY_FILE):
        lib.check_entry(path, lib.RECORD_FILE)


def seat_history(ceremony: Path, given: list[dict[str, str]]) -> list[dict[str, str]]:
    """The earlier epochs a seat with an offline owner is checked against: those the
    ceremony records and those this run was given (--previous-ceremony), which are
    added to the record before anything is checked against them. The record only
    grows: whoever asks about the seat later, for its own sake or another seat's,
    reads the same epochs (recorded_history), also when this run then refuses.
    Without a record and without --previous-ceremony there are none, and nothing
    is recorded."""
    ceremony = Path(ceremony)
    with lib.wallet_records_lock(ceremony):
        history_writable(ceremony)
        recorded = recorded_history(ceremony) or []
        named = [lib.check_wallet_map(epoch, "a previous epoch's wallet record") for epoch in given]
        added = [epoch for n, epoch in enumerate(named) if epoch not in recorded + named[:n]]
        if added:
            lib.replace_record(ceremony / HISTORY_FILE, {"epochs": recorded + added})
        return recorded + added


def recorded_wallets(ceremony: Path) -> dict[str, str]:
    """This epoch's wallets.json, label -> identity; empty before the first record."""
    path = Path(ceremony) / lib.WALLETS_FILE
    if path.is_symlink():
        raise lib.OpsError(f"{path} is a symlink")
    return lib.check_wallet_map(json.loads(path.read_text()), str(path)) if path.exists() else {}


def wallets_recordable(
    ceremony: Path, wallets: dict[str, str], previous: list[dict[str, str]]
) -> dict[str, str]:
    """What record_fresh_wallets would refuse, refused without writing: a wallet an
    earlier epoch used, or a label this epoch records with another identity. Called
    with the records lock held, so the answer still holds when the wallets are
    written. Returns `wallets` normalized."""
    fresh = lib.check_fresh_wallets(wallets, previous)
    existing = recorded_wallets(ceremony)
    for label, identity in fresh.items():
        if existing.get(label, identity) != identity:
            raise lib.OpsError(
                f"{lib.WALLETS_FILE} records wallet {label} as {existing[label]}, not "
                f"{identity}; a recorded wallet identity is never changed"
            )
    return fresh


def owner_is_reserved_for_no_other(ceremony: Path, name: str, owner: str) -> None:
    """Refuse an owner that wallets.json holds under another label than seat NAME's: a
    roster reserves an owner before its seat is registered. Called with the records
    lock held."""
    for label, identity in recorded_wallets(ceremony).items():
        if label != f"pool-owner-{name}" and identity == lib.wallet_identity(owner):
            raise lib.OpsError(f"{owner} is recorded as {label} in this ceremony, not as {name}'s")


def operator_is_no_wallet_of_ours(ceremony: Path, name: str, operator: str) -> None:
    """Refuse an operator wallet that wallets.json holds as anything but seat NAME's: the
    fee wallet serves no seat once it is a pool's operator, and the messages of a wallet
    that operates two pools cannot be told apart (Operations.election_message). A pool's
    record never changes. Called with the records lock held."""
    taken = [(k, v) for k, v in recorded_wallets(ceremony).items() if k != f"op-{name}"]
    # A wallet that came by a change of role is in no other record.
    for change in lib.validator_changes(ceremony):
        if change["name"] != name:
            label = f"an operator of {change['name']}"
            taken += [(label, lib.wallet_identity(change[k])) for k in ("previous", "validator")]
    # That file is written last: a change on its way is only in the journal.
    for order in ops.Journal(ceremony).all():
        if not order or order["kind"] != "change-validator" or order.get("name") == name:
            continue
        wallet = order.get("validator") or order.get("order_args", {}).get("new_operator")
        if wallet and ops.state_of(order) != "failed":
            label = f"the operator that {order['id']} gives {order.get('name')}"
            taken.append((label, lib.wallet_identity(wallet)))
    for label, identity in taken:
        if identity == lib.wallet_identity(operator):
            raise lib.OpsError(
                f"{name}'s operator wallet {operator} is recorded as {label} in this ceremony: an "
                "operator has a wallet of its own"
            )


def owner_reservation_is_this_key(ceremony: Path, name: str, derived: str | None = None) -> None:
    """Before an owner key is made or used for seat NAME: refuse when wallets.json
    already reserves the seat's owner and this machine holds no key for the seat,
    or the address `derived` from the key it holds is not the reserved one. Such a
    reservation is an owner signed for elsewhere (a registration that was
    interrupted, or is still running), and a key made beside it would leave the
    seat with two owners. A key kept here whose address file was lost is not
    refused: its address is derived again and then compared. A seat with an
    address file is left to the checks of that file against its key."""
    reserved = recorded_wallets(ceremony).get(f"pool-owner-{name}")
    if reserved is None:
        return
    paths = pool_owner_paths(ceremony, name)
    held = paths["key"].is_file() or paths["addr"].is_file()
    if not held or (derived is not None and lib.wallet_identity(derived) != reserved):
        raise lib.OpsError(
            f"{lib.WALLETS_FILE} reserves {name}'s pool owner as {reserved}, which is not an "
            "owner key held on this machine; no owner key is made or used for the seat"
        )


def parse_pool_deploy(text: str) -> str:
    """The pool address from `tosctl deploy pool --verbose`, only when it reports deployed.

    The command prints progress lines, then its result (DeployPoolResult:
    config, account_state, address, deployed, error) as one pretty-printed
    JSON object starting at a line of its own. Only that object is read, so an
    address inside account_state or the progress lines cannot be mistaken
    for the pool's.
    """
    start = text.rfind("\n{") + 1  # 0 when the object opens the output
    try:
        result = json.loads(text[start:])
    except json.JSONDecodeError:
        result = None
    if not isinstance(result, dict):
        raise lib.OpsError(f"no deploy result in the output: {text[-600:]}")
    if result.get("deployed") is not True or result.get("error"):
        raise lib.OpsError(f"the pool was not deployed: {result.get('error')!r}")
    return check_raw_address(str(result.get("address", "")))


# ---------------------------------------------------------------- chain


class Chain:
    def __init__(self, url: str, rpc=lib.rpc):
        self.url = url
        self.rpc = rpc

    @property
    def rpc(self):
        return self._rpc

    @rpc.setter
    def rpc(self, rpc) -> None:
        # A read at a block this node has not applied yet waits for it within a
        # bound (lib.retrying_reads); sendBoc is never repeated.
        self._rpc = lib.retrying_reads(rpc)

    def account(self, address: str) -> tuple[str, int]:
        info = self.rpc(self.url, "getAddressInformation", address=address)
        return info["state"], int(info["balance"])

    def seqno(self, address: str) -> int:
        result = self.rpc(self.url, "runGetMethod", address=address, method="seqno", stack=[])
        if result.get("exit_code") != 0:
            raise lib.OpsError(f"seqno of {address} failed: {result}")
        return int(result["stack"][0][1], 0)

    def code_hash(self, address: str) -> tuple[str, bytes | None]:
        """The account's state and the representation hash of its code (None without code)."""
        info = self.rpc(self.url, "getAddressInformation", address=address)
        code = info.get("code") or ""
        return info["state"], lib.parse_boc(base64.b64decode(code)).hash() if code else None

    def pool_roles(self, address: str) -> tuple[str, str]:
        """A single-nominator pool's get_roles: (owner, validator).

        The node lists a getter's results top of stack first, so the stack reads
        validator, owner."""
        result = self.rpc(self.url, "runGetMethod", address=address, method="get_roles", stack=[])
        return vh.decode_pool_roles(result, address)

    def send_boc(self, boc: bytes) -> None:
        self.rpc(self.url, "sendBoc", boc=base64.b64encode(boc).decode())

    def transactions(self, address: str, limit: int = 50) -> list:
        return self.rpc(self.url, "getTransactions", address=address, limit=limit)

    def active_election(self) -> int:
        """The Elector's open election id, 0 when none is open."""
        result = self.rpc(
            self.url, "runGetMethod", address=ELECTOR, method="active_election_id", stack=[]
        )
        if result.get("exit_code") != 0:
            raise lib.OpsError(f"active_election_id failed: {result}")
        return int(result["stack"][0][1], 0)

    def wait_active(self, address: str, seconds: int = 90) -> int:
        deadline = time.time() + seconds
        while time.time() < deadline:
            state, balance = self.account(address)
            if state == "active":
                return balance
            time.sleep(3)
        raise lib.OpsError(f"{address} did not become active within {seconds} s")


# ---------------------------------------------------------------- fund


def sign_wallet_v3(
    args: argparse.Namespace,
    global_id: int,
    key: Path,
    address_file: bytes,
    to: str,
    subwallet: int,
    seqno: int,
    amount: str,
    bounce: bool,
    init: Path | str | None = None,
    body: Path | None = None,
    run=subprocess.run,
    mode: int = ops.WALLET_V3_MODE,
) -> bytes:
    """A wallet-v3 transfer signed here, offline, with tos crypto/smartcont/wallet-v3.fif.

    The private key is copied into a private temporary directory only for the
    signing; a preloaded `<global id> constant tos-global-id` makes the signature
    commit to the network's global id. 300 s expiry, the sender pays fees (send
    mode 3), or `mode` (-m) for the bootstrap wallet's final sweep.
    """
    smartcont = Path(args.tos_root) / "crypto" / "smartcont"
    with tempfile.TemporaryDirectory(prefix="sign-") as work:
        work_dir = Path(work)
        lib.write_new(work_dir / "signer.pk", Path(key).read_bytes(), 0o600)
        (work_dir / "signer.addr").write_bytes(address_file)
        (work_dir / "gid.fif").write_text(f"{global_id} constant tos-global-id\n")
        argv = [
            args.fift,
            "-I",
            f"{Path(args.tos_root) / 'crypto' / 'fift' / 'lib'}:{smartcont}",
            "-L",
            "gid.fif",
            "-s",
            str(smartcont / "wallet-v3.fif"),
            "signer",
            to,
            str(subwallet),
            str(seqno),
            amount,
            "-b" if bounce else "-n",
            "-t",
            "300",
        ]
        if mode != ops.WALLET_V3_MODE:
            argv += ["-m", str(mode)]
        if init:
            argv += ["-I", str(Path(init).resolve())]
        if body:
            argv += ["-B", str(Path(body).resolve())]
        argv.append("query")
        result = run(argv, cwd=work_dir, capture_output=True, text=True)
        if result.returncode != 0 or not (work_dir / "query.boc").is_file():
            raise lib.OpsError(f"signing failed: {result.stdout[-400:]} {result.stderr[-400:]}")
        return (work_dir / "query.boc").read_bytes()


EMPTY_BODY_HASH = lib.cell_from_bits("").hash().hex()


def operations_for(args: argparse.Namespace, global_id: int, rpc=lib.rpc) -> ops.Operations:
    """The two validators value-moving steps run against: --rpc and --confirm-rpc."""
    confirm = getattr(args, "confirm_rpc", None)
    if not confirm:
        raise lib.OpsError(
            "value-moving steps need a second validator: --confirm-rpc URL (another node)"
        )
    return ops.Operations(
        Path(args.ceremony),
        [ops.Node(args.rpc, rpc), ops.Node(confirm, rpc)],
        global_id,
        profile_path=getattr(args, "profile", lib.PROFILE_PATH),
    )


def refuse_joined_pool(ceremony: Path, to: str) -> None:
    if to.split(":")[1].lower() in joined_validator_ids(ceremony):
        raise lib.OpsError(
            f"{to} is the pool of a seat that joined after genesis: its principal goes out "
            "through onboard, which waits until its whole group can stand"
        )
    refuse_unregistered_offline_pool(ceremony, to)


def refuse_unregistered_offline_pool(ceremony: Path, to: str) -> None:
    """A pool with an offline owner that is recorded for a running network and has not
    joined it yet is paid nothing."""
    ceremony = Path(ceremony)
    registry = (ceremony / GENESIS_RECORDS_FILE).is_file()
    if not registry and not (ceremony / lib.GENESIS_FILE).is_file():
        return
    for name, entry in read_pools(ceremony).items():
        if entry.get("pool") == to and entry.get("owner_kind") == ops.OWNER_KIND_OFFLINE:
            if not registry:
                raise lib.OpsError(
                    f"{ceremony / GENESIS_RECORDS_FILE} is missing: whether {name}, whose pool is "
                    f"{to}, has joined the network cannot be told; nothing was paid"
                )
            if to.split(":")[1].lower() not in registered_validator_ids(ceremony):
                raise lib.OpsError(
                    f"{to} is {name}'s pool, and {name} has not joined the network: register "
                    "it first (tos-coordinator.py join); nothing was paid"
                )


def bootstrap_may_pay(ceremony: Path, to: str) -> Path:
    """Refuse a bootstrap transfer to a pool that joined after genesis, or one for
    which the bootstrap key is not here. Returns the key's path."""
    refuse_joined_pool(ceremony, to)
    key = Path(ceremony) / "secret" / "main-wallet.pk"
    if not key.is_file():
        raise lib.OpsError(f"{key} is missing; the bootstrap key stays with the coordinator")
    return key


def bootstrap_not_swept(operations: ops.Operations) -> None:
    """Refuse a bootstrap transfer once the bootstrap wallet has been swept."""
    retired = operations.bootstrap_retired(BOOTSTRAP_WALLET)
    if retired:
        raise lib.OpsError(
            f"the bootstrap wallet has been swept ({retired}); it funds nothing any more: "
            "use top-up (an owner-fund operation from a pool owner)"
        )


def bootstrap_fund_plan(to: str, value: int, label: str, init_hash: str | None = None) -> dict:
    """The recorded parameters of a bootstrap transfer: the one place that makes
    them, for the command that journals and signs it (fund) and for whoever asks
    whether that command would go on with what is journaled."""
    return {
        "kind": "fund",
        "wallet": BOOTSTRAP_WALLET,
        "destination": to,
        "value": value,
        "bounce": False,
        "body_hash": EMPTY_BODY_HASH,
        "state_init_hash": init_hash,
        "label": label,
        # The bootstrap wallet is wallet v3 with subwallet 0 (gen-zerostate.fif).
        "subwallet": 0,
    }


def fund(args: argparse.Namespace, operations: ops.Operations, global_id: int) -> dict | None:
    """A bootstrap transfer as operation fund `args.op_id` (default: its label)."""
    to = check_raw_address(args.to)
    if not re.fullmatch(r"[0-9]+(\.[0-9]{1,9})?", str(args.amount)) or float(args.amount) <= 0:
        raise lib.OpsError(f"amount must be a positive number of TOS: {args.amount!r}")
    value = parse_tos(str(args.amount), "--amount")
    ceremony = Path(args.ceremony)
    key = bootstrap_may_pay(ceremony, to)
    init = getattr(args, "init", None)
    init_hash = lib.parse_boc(Path(init).read_bytes()).hash().hex() if init else None
    op_id = getattr(args, "op_id", None) or args.label
    bootstrap_not_swept(operations)

    def sign(seqno: int) -> bytes:
        return sign_wallet_v3(
            args,
            global_id,
            key,
            (ceremony / "main-wallet.addr").read_bytes(),
            to,
            0,
            seqno,
            nanotos_text(value),
            bounce=False,
            init=init,
        )

    if args.dry_run:
        # A dry run signs too: it is held to the fee wallet's cap like a run.
        planned = {"kind": "fund", "wallet": BOOTSTRAP_WALLET, "destination": to, "value": value}
        operations.fee_wallet_guard(op_id, planned)
        operations.offline_owner_guard(planned)
        seqno = operations.seqno(BOOTSTRAP_WALLET)
        boc = sign(seqno)
        sent = lib.private_dir(ceremony / "sent")
        stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
        lib.write_new(sent / f"{stamp}-seq{seqno}-{args.label}-dry-run.boc", boc, 0o600)
        print(f"dry run: bootstrap seqno {seqno}, {args.amount} TOS to {to}; signed, not sent")
        return None

    def prerequisites() -> None:
        balance = operations.balance(BOOTSTRAP_WALLET)
        if balance < value + ops.FEE_ALLOWANCE_NANOTOS:
            raise lib.OpsError(f"the bootstrap wallet holds {balance / NANO:.9f} TOS")

    params = bootstrap_fund_plan(to, value, args.label, init_hash)
    record = operations.run(op_id, params, sign, lambda decoded: None, prerequisites)
    print(f"{op_id}: {args.amount} TOS to {to} settled ({record['evidence']['destination_tx']})")
    return record


# ---------------------------------------------------------------- onboard


class Host:
    def __init__(self, host: str, ssh_key: str, user: str = "root"):
        self.target = f"{user}@{host}"
        self.base = ["ssh", "-i", ssh_key, "-o", "BatchMode=yes", "-p", "22", self.target]
        self._naming = None

    @property
    def naming(self) -> host_naming.Naming:
        """The host's unit names and install tree, from its marker; read once."""
        if self._naming is None:
            try:
                self._naming = host_naming.from_probe(self.run(host_naming.PROBE_COMMAND))
            except host_naming.NamingError as exc:
                raise lib.OpsError(f"{self.target}: {exc}") from exc
        return self._naming

    def run(self, command: str, timeout: int = 300) -> str:
        result = subprocess.run(
            self.base + [command], capture_output=True, text=True, timeout=timeout
        )
        if result.returncode != 0:
            raise lib.OpsError(
                f"{self.target}: {command[:80]!r} failed: {(result.stdout + result.stderr)[-800:]}"
            )
        return result.stdout

    def tosctl(self, arguments: str, timeout: int = 240) -> str:
        """tosctl on the host as its own user (validator_host.tosctl_command)."""
        return self.run(vh.tosctl_command(arguments, timeout), timeout=timeout + 30)

    def put(self, local: Path, remote: str, owner: str) -> None:
        """Write a local file on the host as `owner`, mode 0600.

        A root scp into a service user's directory would leave a file that
        service cannot rewrite; the bytes are streamed to a write that runs
        as the owner, and renamed into place only once complete.
        """
        script = 'umask 077 && cat > "$1.tmp" && mv -f "$1.tmp" "$1"'
        command = (
            f"runuser -u {shlex.quote(owner)} -- sh -c {shlex.quote(script)} "
            f"sh {shlex.quote(remote)}"
        )
        result = subprocess.run(
            self.base + [command], input=Path(local).read_bytes(), capture_output=True, timeout=120
        )
        if result.returncode != 0:
            raise lib.OpsError(
                f"{self.target}: writing {remote} as {owner} failed: "
                f"{result.stderr.decode(errors='replace')[-400:]}"
            )


# ---------------------------------------------------------------- the pool owner (offline)

# The single-nominator pool has two roles (tos crypto/smartcont/single-nominator-pool):
# the owner holds the funds and alone can withdraw them, and the validator (the
# operator wallet on the host) can only order a stake to the Elector and recover it.
# The pool itself stands in the election: its address is the validator id. The
# owner here is a wallet v3 in the masterchain whose key is made on this machine,
# beside the bootstrap key, and never copied to a host.
POOL_OWNER_SUBWALLET = 0x504F4F4C
POOLS_FILE = "pools.json"
WITHDRAWALS_FILE = "withdrawals.jsonl"
# The value an owner message carries; the pool sends what it does not spend back
# with the withdrawal (mode 64), so this is only an upper bound on the fee.
OWNER_MESSAGE_NANOTOS = NANO
VALIDATOR_CHANGES_FILE = lib.VALIDATOR_CHANGES_FILE
# CHANGE_VALIDATOR_ADDRESS sends nothing back: the pool keeps the message value.
CHANGE_MESSAGE_NANOTOS = NANO // 10
# What the pool keeps for storage (MIN_TOS_FOR_STORAGE in single-nominator-code.fc).
POOL_STORAGE_NANOTOS = NANO
# --all asks for more than any pool holds; the pool caps a withdrawal at its
# balance less the message value and its storage reserve.
WITHDRAW_ALL_TOS = "1000000000"


def nanotos_text(nanotos: int) -> str:
    if nanotos <= 0:
        raise lib.OpsError(f"an amount must be positive: {nanotos} nanotos")
    return f"{nanotos // NANO}.{nanotos % NANO:09d}"


# The single-nominator code tosctl deploys (its CODE_V1_1 is this file's hex), from
# the pinned tos tree the coordinator runs the ceremony from.
SINGLE_NOMINATOR_CODE = Path("crypto/smartcont/single-nominator-pool/single-nominator-code.hex")


def address_bits(address: str) -> str:
    workchain, account = check_raw_address(address).split(":")
    return "100" + format(int(workchain) & 0xFF, "08b") + format(int(account, 16), "0256b")


def single_nominator_code(tos_root: Path | str) -> lib.Cell:
    text = (Path(tos_root) / SINGLE_NOMINATOR_CODE).read_text().strip()
    return lib.parse_boc(bytes.fromhex(text))


def pool_state_init(code: lib.Cell, owner: str, validator: str) -> lib.Cell:
    """A single-nominator pool's StateInit, as the pool's init.fif and tosctl build it:
    the pinned code and a data cell of the two addresses, owner first."""
    data = lib.cell_from_bits(address_bits(owner) + address_bits(validator))
    # StateInit: no split depth, not special, code and data present, no library.
    return lib.cell_from_bits("00110", [code, data])


def pool_address(code: lib.Cell, owner: str, validator: str) -> str:
    """The masterchain address of a single-nominator pool with these roles."""
    return f"-1:{pool_state_init(code, owner, validator).hash().hex()}"


class PoolMismatch(lib.OpsError):
    """A definite answer that the account is not the expected pool: another
    address, an active account running other code, or other roles. A failed read
    (an RPC error, a timeout, validators that disagree, an account not active yet)
    is never this."""


def verify_pool(
    chain: Chain,
    tos_root: Path | str,
    pool: str,
    owner: str,
    operator: str,
    validator: str | None = None,
) -> None:
    """Refuse unless `pool` is the single-nominator pool of exactly these roles.

    Three checks, all made from this machine: the address is the one the pinned
    code and the deployment roles (owner, `operator`) derive to; on chain the
    account is active and runs the pinned code; and its get_roles answers this
    owner and `validator` (by default `operator`): the wallet that must hold the
    role now, another one after change-validator moved it (seat_validator). A host
    that prints another address, or a pool it owns itself, is refused before any
    principal is sent to it.
    """
    code = single_nominator_code(tos_root)
    pool = check_raw_address(pool)
    expected = pool_address(code, owner, operator)
    if pool != expected:
        raise PoolMismatch(
            f"{pool} is not the pool of owner {owner} and validator {operator}; "
            f"that pool is {expected}"
        )
    state, code_hash = chain.code_hash(pool)
    if state != "active":
        raise lib.OpsError(
            f"{pool} is {state}, not active with the pinned single-nominator code "
            f"{code.hash().hex()}"
        )
    if code_hash != code.hash():
        raise PoolMismatch(
            f"{pool} runs code {code_hash.hex() if code_hash else None}, not the pinned "
            f"single-nominator code {code.hash().hex()}"
        )
    roles = chain.pool_roles(pool)
    expected_roles = (owner, validator or operator)
    if roles != expected_roles:
        raise PoolMismatch(f"{pool} reports roles {roles}, not {expected_roles}")


def pool_owner_paths(ceremony: Path, name: str) -> dict[str, Path]:
    if not SAFE_NAME.match(name):
        raise lib.OpsError(f"not a node name: {name!r}")
    public = Path(ceremony) / "pool-owners"
    return {
        "key": Path(ceremony) / "secret" / f"pool-owner-{name}.pk",
        "addr": public / f"{name}.addr",
        "init": public / f"{name}-init.boc",
    }


def owner_key_would_be_new(ceremony: Path, name: str) -> bool:
    """Whether NAME's pool gets its owner only now. A key that was made before genesis
    for a pool that was never recorded counts as new."""
    return not pool_owner_paths(ceremony, name)["key"].is_file() or name not in read_pools(ceremony)


def ceremony_is_of_network(ceremony: Path, global_id: int, refusal: str) -> None:
    """Refuse a profile of another network than the one whose genesis the ceremony holds."""
    path = Path(ceremony) / lib.GENESIS_FILE
    recorded = json.loads(path.read_text()).get("global_id")
    if recorded is not None and recorded != global_id:
        raise lib.OpsError(
            f"{refusal}: {path} is of the network {recorded}, the profile of {global_id}; give "
            "this network's --profile"
        )


def refuse_new_main_network_owner_key(ceremony: Path, name: str, global_id: int) -> None:
    """Once the main network runs, a pool that holds principal has an offline owner.

    Which network that is, the ceremony's own genesis.json says: a command that was
    given another network's profile makes no key here at all."""
    if not (Path(ceremony) / lib.GENESIS_FILE).is_file():
        return
    ceremony_is_of_network(ceremony, global_id, f"no owner key is made here for {name}")
    if global_id == lib.MAINNET_GLOBAL_ID:
        raise lib.OpsError(
            f"no owner key is made here for {name}: on the main network a pool that joins after "
            "genesis has an offline post-quantum owner (pool --quantum-owner, OWNER-WALLET.md)"
        )


def ensure_pool_owner(
    args: argparse.Namespace, name: str, global_id: int, previous: list, run=subprocess.run
) -> str:
    """The pool owner's address, its key and init message made once with new-wallet-v3.fif.

    The key goes to the ceremony's private secret/ directory (0600); the address
    and the self-deploy message are public. A rerun reuses them, and every run
    derives the address from the key again and refuses unless it is the recorded
    one, so nothing is ever funded that this key cannot sign for (an address left
    without its key is refused). Refused when an earlier epoch recorded the address.
    """
    ceremony = Path(args.ceremony)
    with lib.wallet_records_lock(ceremony):
        # Both read under the lock that a registration of an offline owner holds
        # from its first check to its last write.
        coordinator_key_only(ceremony, name, f"an owner key for {name}")
        paths = pool_owner_paths(ceremony, name)
        if paths["addr"].is_file() and not paths["key"].is_file():
            raise lib.OpsError(
                f"{paths['addr']} exists but its key {paths['key']} does not; nothing that key "
                "cannot sign for is funded"
            )
        owner_reservation_is_this_key(ceremony, name)
        if owner_key_would_be_new(ceremony, name):
            refuse_new_main_network_owner_key(ceremony, name, global_id)
        smartcont = Path(args.tos_root) / "crypto" / "smartcont"
        with tempfile.TemporaryDirectory(prefix="pool-owner-") as work:
            work_dir = Path(work)
            (work_dir / "gid.fif").write_text(f"{global_id} constant tos-global-id\n")
            if paths["key"].is_file():
                lib.write_new(work_dir / "owner.pk", paths["key"].read_bytes(), 0o600)
            result = run(
                [
                    args.fift,
                    "-I",
                    f"{Path(args.tos_root) / 'crypto' / 'fift' / 'lib'}:{smartcont}",
                    "-L",
                    "gid.fif",
                    "-s",
                    str(smartcont / "new-wallet-v3.fif"),
                    "-1",
                    str(POOL_OWNER_SUBWALLET),
                    "owner",
                ],
                cwd=work_dir,
                capture_output=True,
                text=True,
                timeout=60,
            )
            made = [work_dir / f for f in ("owner.pk", "owner.addr", "owner-query.boc")]
            if result.returncode != 0 or not all(p.is_file() for p in made):
                raise lib.OpsError(f"pool owner wallet: {(result.stdout + result.stderr)[-600:]}")
            if paths["addr"].is_file():
                if paths["addr"].read_bytes() != made[1].read_bytes():
                    raise lib.OpsError(
                        f"{paths['key']} does not belong to the recorded pool owner "
                        f"{address_from_file(paths['addr'])}"
                    )
            else:
                # Before any file of the owner is written: the derived address is
                # the one wallets.json reserves for the seat, if it reserves one.
                owner_reservation_is_this_key(ceremony, name, address_from_file(made[1]))
                lib.private_dir(ceremony / "secret")
                if not paths["key"].is_file():
                    lib.write_new(paths["key"], made[0].read_bytes(), 0o600)
                paths["addr"].parent.mkdir(mode=0o755, exist_ok=True)
                if not paths["init"].is_file():
                    lib.write_new(paths["init"], made[2].read_bytes())
                lib.write_new(paths["addr"], made[1].read_bytes())
        address = address_from_file(paths["addr"])
        if not address.startswith("-1:"):
            raise lib.OpsError(f"the pool owner {address} is not in the masterchain")
    record_fresh_wallets(ceremony, {f"pool-owner-{name}": address}, previous)
    return address


def read_pools(ceremony: Path) -> dict:
    path = Path(ceremony) / POOLS_FILE
    return json.loads(path.read_text()) if path.is_file() else {}


def record_pool(
    ceremony: Path,
    name: str,
    pool=None,
    owner=None,
    operator=None,
    principal_sent=None,
    owner_kind=None,
    owner_wallet=None,
) -> dict:
    """Add or complete a validator's pool record in the ceremony's public pools.json.

    The pool, owner and operator of a recorded pool never change, and neither does
    who signs for its owner: `owner_kind` and `owner_wallet` are written with the
    record of an offline owner's seat and never added to, changed in or taken from
    an existing record. No other seat may name that owner or that owner wallet.
    """
    with lib.wallet_records_lock(ceremony):
        pools = read_pools(ceremony)
        entry = dict(pools.get(name, {}))
        if owner_kind is not None:
            if owner_kind != ops.OWNER_KIND_OFFLINE or owner is None or owner_wallet is None:
                raise lib.OpsError(
                    f"an owner kind is recorded only for an offline owner and its wallet: {name}"
                )
            for key, value in (("owner_kind", owner_kind), ("owner_wallet", owner_wallet)):
                if entry and entry.get(key) != value:
                    raise lib.OpsError(
                        f"{POOLS_FILE} records {name} {key} {entry.get(key)}, not {value}"
                    )
            one_owner_wallet_per_seat(pools, name, check_raw_address(owner), owner_wallet)
            entry["owner_kind"], entry["owner_wallet"] = owner_kind, owner_wallet
        elif owner_wallet is not None:
            raise lib.OpsError(f"an owner wallet is recorded only for an offline owner: {name}")
        for key, value in (
            ("pool", pool),
            ("owner", owner),
            ("operator", operator),
        ):
            if value is None:
                continue
            value = check_raw_address(value)
            if key in entry and entry[key] != value:
                raise lib.OpsError(f"{POOLS_FILE} records {name} {key} {entry[key]}, not {value}")
            entry[key] = value
        if principal_sent is not None:
            entry["principal_sent"] = bool(principal_sent)
        pools[name] = entry
        path = Path(ceremony) / POOLS_FILE
        tmp = Path(ceremony) / f".{POOLS_FILE}.{os.getpid()}.tmp"
        if tmp.exists() or tmp.is_symlink():
            tmp.unlink()
        lib.write_new_json(tmp, pools)
        os.replace(tmp, path)
        return entry


# ---------------------------------------------------------------- whose key signs for an owner

# The public files of an offline owner's wallet, in ceremony/owner-wallets/<owner_wallet>/:
# the wallet's identity file and the owner configuration of the online side, both as
# the wallet's own command-line tool writes and reads them. They are placed there by
# a person; nothing here copies or rewrites them, and no key is ever among them.
OWNER_WALLETS_DIR = ops.OWNER_WALLETS_DIR
OWNER_IDENTITY_FILE = ops.OWNER_IDENTITY_FILE
OWNER_CONFIG_FILE = "owner-online.json"
OWNER_IDENTITY_SCHEMA = "tos-quantum-self-pay-identity-v2"
OWNER_CONFIG_SCHEMA = "tos-owner-config-v1"


class SeatOwner(NamedTuple):
    """A seat's pool owner: its address, who signs for it (ops.OWNER_KINDS) and, for
    an offline owner, the name of its directory of public files."""

    name: str
    address: str
    kind: str
    wallet: str | None


def owner_wallet_paths(ceremony: Path, wallet: str) -> dict[str, Path]:
    directory = ops.owner_wallet_directory(ceremony, wallet)
    return {
        "dir": directory,
        "identity": directory / OWNER_IDENTITY_FILE,
        "config": directory / OWNER_CONFIG_FILE,
    }


# How this side reads one public file of an owner wallet, and the most it reads
# (tos_ops.py, where the guard of every payment reads the identity file too).
OWNER_FILE_MAX_BYTES = ops.OWNER_FILE_MAX_BYTES
owner_public_bytes = ops.owner_public_bytes


def _one_of_each_key(pairs: list[tuple[str, object]]) -> dict:
    keys = [key for key, _ in pairs]
    if len(set(keys)) != len(keys):
        raise ValueError("a key is given twice")
    return dict(pairs)


def _no_constant(name: str) -> None:
    raise ValueError(f"{name} is not a JSON value")


# How deep the owner's tool follows nested arrays and objects.
OWNER_JSON_MAX_DEPTH = 127


def _plain_value(value: object, depth: int = 1) -> None:
    """Refuse a string that is not Unicode text (half of a surrogate pair) and a
    value nested deeper than the owner's tool reads."""
    if isinstance(value, str):
        value.encode("utf-8")
    elif isinstance(value, (list, dict)):
        if depth > OWNER_JSON_MAX_DEPTH:
            raise ValueError("nested too deep")
        for item in value:
            _plain_value(item, depth + 1)
        if isinstance(value, dict):
            for item in value.values():
                _plain_value(item, depth + 1)


def _public_json(path: Path, what: str) -> dict:
    """The JSON object in a public file of an owner wallet, read as the owner's tool
    reads it, so that a file admitted here is one the tool can use: UTF-8 without a
    byte order mark and nothing else, each key once, no NaN or Infinity, no half of
    a surrogate pair, no deeper nesting, nothing after the value but white space."""
    content = owner_public_bytes(path, what)
    try:
        text = content.decode("utf-8")
        if text.startswith("\ufeff"):
            raise ValueError("a byte order mark")
        value = json.loads(text, object_pairs_hook=_one_of_each_key, parse_constant=_no_constant)
        _plain_value(value)
    except (ValueError, RecursionError) as exc:
        raise lib.OpsError(
            f"{what} {path} is not JSON as the owner's tool reads it (UTF-8, each key once)"
        ) from exc
    if not isinstance(value, dict):
        raise lib.OpsError(f"{what} {path} is not a JSON object")
    return value


def ceremony_network(ceremony: Path, profile: Path | None = None) -> tuple[int, str, str]:
    """(global id, AUTH namespace in lowercase hex, where both were read) of the
    network this ceremony is for. Once genesis.json exists it is what that file
    records of the state that was created: `global_id` and the network tag of
    ConfigParam 48 (`auth_policy.network_tag_hex`). Before genesis it is what the
    network's profile announces (`global_id.value`, `genesis.auth_network_tag.value`),
    the profile named with --profile or the one every tool reads by default.

    The tag is the namespace an owner wallet is made for (`--quantum-namespace` of
    its tool): the wallet's keys and every signature bind it, and all testnet
    epochs share one global id, so the tag alone tells one epoch's wallet from the
    next one's."""
    path = Path(ceremony) / "genesis.json"
    if path.is_file():
        try:
            genesis = json.loads(path.read_text())
            global_id = genesis["global_id"]
            tag = lib.check_auth_network_tag(genesis["auth_policy"]["network_tag_hex"])
        except (ValueError, KeyError, TypeError, lib.OpsError) as exc:
            raise lib.OpsError(
                f"{path} records no global id and AUTH network tag ({exc!r}): an offline "
                "owner's wallet cannot be told to be of this network"
            ) from exc
        if isinstance(global_id, bool) or not isinstance(global_id, int):
            raise lib.OpsError(f"{path} records the global id {global_id!r}")
        return global_id, tag.hex(), str(path)
    source = Path(profile) if profile is not None else lib.PROFILE_PATH
    loaded = lib.load_profile(source)
    tag = lib.profile_auth_network_tag(loaded)["tag"]
    return lib.confirmed_global_id(loaded), tag.hex(), str(source)


def check_owner_wallet(
    ceremony: Path,
    name: str,
    owner: str,
    operator: str,
    wallet: str,
    global_id: int | None = None,
    profile: Path | None = None,
) -> dict:
    """The identity of the offline owner wallet `wallet`, or a refusal: its public
    files are there, the identity names `owner` in workchain 0 and exactly one pool,
    the seat NAME with the recorded operator, the online configuration is of the
    same network, and that network is this ceremony's: its global id and its AUTH
    namespace (ceremony_network; and `global_id`, when given). A wallet made for
    another namespace has another network's keys and signatures: nothing is paid
    to it and nothing is prepared for it.

    One wallet owns one seat's pool: what a seat's owner must keep back is counted
    per seat, so two pools on one wallet would each spend what the other reserved."""
    paths = owner_wallet_paths(ceremony, wallet)
    identity = _public_json(paths["identity"], "the owner wallet identity")
    config = _public_json(paths["config"], "the owner's online configuration")
    if identity.get("schema") != OWNER_IDENTITY_SCHEMA:
        raise lib.OpsError(
            f"{paths['identity']} has the schema {identity.get('schema')!r}, not "
            f"{OWNER_IDENTITY_SCHEMA}"
        )
    if config.get("schema") != OWNER_CONFIG_SCHEMA or not isinstance(config.get("online"), dict):
        raise lib.OpsError(
            f"{paths['config']} is not an owner configuration of the online side "
            f"({OWNER_CONFIG_SCHEMA} with an online section)"
        )
    address = check_raw_address(str(identity.get("address", "")))
    if not address.startswith("0:"):
        raise lib.OpsError(f"the owner wallet {address} of {wallet} is not in workchain 0")
    if address != owner:
        raise lib.OpsError(
            f"{paths['identity']} is the wallet {address}, not {name}'s owner {owner}"
        )
    pools = identity.get("pools")
    if not isinstance(pools, list) or len(pools) != 1 or not isinstance(pools[0], dict):
        count = len(pools) if isinstance(pools, list) else 0
        raise lib.OpsError(
            f"{paths['identity']} names {count} pools: an owner wallet owns exactly one "
            f"pool, the seat's ({name})"
        )
    if pools[0].get("name") != name:
        raise lib.OpsError(
            f"{paths['identity']} names the pool {pools[0].get('name')!r}, not the seat {name}"
        )
    if pools[0].get("initial_operator") != operator:
        raise lib.OpsError(
            f"{paths['identity']} derives {name}'s pool from the operator "
            f"{pools[0].get('initial_operator')}, not the recorded {operator}"
        )
    for key in ("global_id", "namespace"):
        if identity.get(key) is None or config.get(key) != identity[key]:
            raise lib.OpsError(
                f"{paths['config']} has the {key} {config.get(key)!r}, the identity "
                f"{identity.get(key)!r}: not one network's"
            )
    if global_id is not None and identity["global_id"] != global_id:
        raise lib.OpsError(
            f"{paths['identity']} is of the network {identity['global_id']}, not {global_id}"
        )
    network_id, namespace, source = ceremony_network(ceremony, profile)
    if isinstance(identity["global_id"], bool) or identity["global_id"] != network_id:
        raise lib.OpsError(
            f"{paths['identity']} is of the network {identity['global_id']!r}, not {network_id} "
            f"({source})"
        )
    if identity["namespace"] != namespace:
        raise lib.OpsError(
            f"{paths['identity']} is a wallet of the namespace {identity['namespace']!r}, not "
            f"of this network's AUTH tag {namespace} ({source}): it was made for another "
            "network or another epoch and cannot sign here; nothing is paid to it"
        )
    return identity


def one_owner_wallet_per_seat(pools: dict, name: str, owner: str, wallet: str) -> None:
    """Refuse an offline owner or owner wallet that another seat already names."""
    for other, entry in pools.items():
        if other == name:
            continue
        if entry.get("owner") == owner:
            raise lib.OpsError(
                f"{owner} is already {other}'s owner: an owner wallet owns one seat's pool"
            )
        if entry.get("owner_wallet") == wallet:
            raise lib.OpsError(
                f"the owner wallet {wallet} is already {other}'s: an owner wallet owns one "
                "seat's pool"
            )


def offline_owner_allowed(
    ceremony: Path, name: str, pool: str, what: str, registering: bool = False
) -> None:
    """A seat may have an offline owner: the team's own pool, or an external seat.
    Either can be taken back from an operator that is gone (vacate). An unpromoted
    standby pool may not: promote needs an owner key held here.

    Checked against the registry once it exists. `registering` is for recording a
    seat that is to join the running network: its pool is recorded before its record
    is registered (tos-coordinator.py join), and nothing is paid to it until then,
    because every later command asks here again without it."""
    ceremony = Path(ceremony)
    if not (ceremony / GENESIS_RECORDS_FILE).is_file():
        return
    pool = check_raw_address(pool)
    if registering and pool.split(":")[1].lower() not in registered_validator_ids(ceremony):
        return
    if genesis_staking_account(ceremony, pool) == "standby":
        raise lib.OpsError(
            f"{name} has an offline owner but is a standby pool: only a seat may have one, so "
            f"{what} is refused"
        )


def seat_owner_kind(ceremony: Path, name: str) -> str:
    """Who signs for seat NAME's pool owner (ops.OWNER_KINDS), as pools.json records
    it: the coordinator's key unless the record says otherwise. An unknown kind is
    refused."""
    entry = read_pools(Path(ceremony)).get(name) or {}
    kind = entry.get("owner_kind", ops.OWNER_KIND_COORDINATOR)
    if kind not in ops.OWNER_KINDS:
        raise lib.OpsError(f"{POOLS_FILE} records {name} with the unknown owner kind {kind!r}")
    return kind


def seat_owner(ceremony: Path, name: str, profile: Path | None = None) -> SeatOwner:
    """The owner of seat NAME's pool and who signs for it. Every command that acts
    for a pool owner takes both from here.

    A seat pools.json records without `owner_kind` has a wallet v3 owner whose key
    this machine holds; its address is the one beside that key. A seat recorded as
    ops.OWNER_KIND_OFFLINE has a workchain-0 owner whose public files are checked on
    every call (check_owner_wallet); no key of it is looked for. An offline owner
    outside workchain 0, an unknown kind, or a seat with the files of both kinds is
    refused."""
    ceremony = Path(ceremony)
    entry = read_pools(ceremony).get(name) or {}
    kind = seat_owner_kind(ceremony, name)
    paths = pool_owner_paths(ceremony, name)
    if kind == ops.OWNER_KIND_COORDINATOR:
        if "owner_wallet" in entry:
            raise lib.OpsError(
                f"{POOLS_FILE} records {name} with an owner wallet but not as an offline owner"
            )
        # As it always was read: the key's generator already refuses an address
        # outside the masterchain when it makes the owner.
        return SeatOwner(name, address_from_file(paths["addr"]), kind, None)
    if paths["addr"].exists() or paths["init"].exists():
        raise lib.OpsError(
            f"{name} is recorded with an offline owner, but {paths['addr'].parent} holds a "
            "coordinator-held owner for it; a seat has one owner"
        )
    if not all(entry.get(k) for k in ("owner", "operator", "owner_wallet")):
        raise lib.OpsError(
            f"{POOLS_FILE} records {name}'s offline owner without its owner, operator or "
            "owner wallet"
        )
    owner = check_raw_address(entry["owner"])
    check_owner_wallet(
        ceremony, name, owner, entry["operator"], entry["owner_wallet"], profile=profile
    )
    return SeatOwner(name, owner, kind, entry["owner_wallet"])


# What a seat with an offline owner may do, by the names below. Each operation is
# added only together with its whole path, so such a seat's operation either has
# that path or is refused, and never reaches the signing, settlement or manual
# paths of a coordinator-held key.
OFFLINE_OWNER_OPERATIONS: frozenset[str] = frozenset(
    {
        # The owner's transfers, and the top-up the fee wallet pays.
        "owner-fund",
        "top-up",
        # The onboarding deposits: the pool's deployment and its two units.
        "onboard",
        "onboard --no-host",
        "second-unit",
        # What the pool pays back, what goes back into it, and who stakes from it.
        "withdraw",
        "return-principal",
        "change-validator",
        # The seat of an operator that is gone.
        "vacate",
    }
)


def owner_operation(ceremony: Path, name: str, operation: str) -> str:
    """The entry of every command that acts for seat NAME's pool owner, called before
    it reads, writes or sends anything. A seat whose owner key is held here goes on
    as it always did. A seat with an offline owner is refused unless `operation` is
    in OFFLINE_OWNER_OPERATIONS. Returns the owner kind.

    A standby pool is refused whatever the operation (offline_owner_allowed)."""
    ceremony = Path(ceremony)
    if seat_owner_kind(ceremony, name) == ops.OWNER_KIND_COORDINATOR:
        return ops.OWNER_KIND_COORDINATOR
    seat = seat_owner(ceremony, name)
    pool = (read_pools(ceremony).get(name) or {}).get("pool") or ""
    offline_owner_allowed(ceremony, name, pool, operation)
    if operation not in OFFLINE_OWNER_OPERATIONS:
        raise lib.OpsError(
            f"{operation} is not available yet for a seat with an offline owner: {name} "
            f"(owner {seat.address}); nothing was signed, sent or recorded"
        )
    return seat.kind


def offline_owner_seat(ceremony: Path, wallet: str) -> SeatOwner:
    """The seat whose offline owner's wallet is named `wallet`, its public files
    checked (seat_owner), or a refusal."""
    ceremony = Path(ceremony)
    owner_wallet_paths(ceremony, wallet)
    seats = [
        name
        for name, entry in read_pools(ceremony).items()
        if entry.get("owner_kind") == ops.OWNER_KIND_OFFLINE and entry.get("owner_wallet") == wallet
    ]
    if len(seats) != 1:
        raise lib.OpsError(f"{POOLS_FILE} records no seat with the offline owner wallet {wallet}")
    return seat_owner(ceremony, seats[0])


def owner_tool(args: argparse.Namespace, seat: SeatOwner) -> owner_orders.Tool:
    """The owner wallet's command-line tool for a seat's offline owner: the
    executable given with --owner-tosctl and the seat's two public files."""
    executable = getattr(args, "owner_tosctl", None)
    if not executable:
        raise lib.OpsError("an offline owner's order needs the owner's tool: --owner-tosctl PATH")
    if seat.kind != ops.OWNER_KIND_OFFLINE or seat.wallet is None:
        raise lib.OpsError(f"{seat.name} has no offline owner")
    paths = owner_wallet_paths(Path(args.ceremony), seat.wallet)
    valid_for = getattr(args, "valid_for", None)
    return owner_orders.Tool(
        Path(executable),
        paths["identity"],
        paths["config"],
        tosctl_config=getattr(args, "owner_tosctl_config", None),
        valid_for=int(valid_for) if valid_for is not None else None,
        new_ledger=bool(getattr(args, "owner_new_ledger", False)),
    )


# ------------------------------------------- an offline owner's address follows from its keys

# One line for every identity file whose address the owner's tool derived for a
# seat (ceremony/owner-identity-checks.jsonl). What a line must be to count, and
# the guard that asks for it before any key held here pays the seat, are in
# tos_ops.py (owner_identity_unestablished, Operations.offline_owner_guard);
# what runs the tool and writes the line is here.
OWNER_IDENTITY_CHECKS_FILE = ops.OWNER_IDENTITY_CHECKS_FILE
OWNER_IDENTITY_CHECK_KEYS = ops.OWNER_IDENTITY_CHECK_KEYS
owner_seat_record = ops.owner_seat_record
owner_identity_sha256 = ops.owner_identity_sha256
owner_identity_checks = ops.owner_identity_checks
owner_identity_unestablished = ops.owner_identity_unestablished


def owner_address_is_derived(
    ceremony: Path,
    name: str,
    tool: owner_orders.Tool,
    *,
    first_funding: bool,
    profile: Path | None = None,
    record: dict | None = None,
) -> dict:
    """Establish that the address this side records as seat NAME's offline owner is
    the one the wallet's birth identity produces, by asking the owner's tool
    (`check-identity`); returns what record_owner_identity writes, or refuses.

    An identity file states its wallet's address, and only the tool can compute it
    from the wallet id, the network and the two birth keys. Value sent to a stated
    address that the keys do not give is out of their reach, so nothing is paid to
    an offline owner before this passed for the file as it is now.

    Required: this side's own reading of the public files (check_owner_wallet); the
    tool's report (tos_owner.read_identity_check); the derived and the stated
    address both the recorded owner; the identity format and its wallet version;
    the network's global id and AUTH namespace (ceremony_network); workchain 0;
    exactly one pool, the seat's, with the recorded operator and the recorded pool
    address, which this side derived from the pinned pool code. With
    `first_funding`, for a wallet nothing was paid to yet, also the birth
    authority and no pending change of it: a file that records a pause or a
    migration is not that of a wallet never used. A later payment asks neither,
    because an owner may change the wallet's keys and its address stays. The
    report is recorded whole, so a reader of the line sees on which terms it was
    made (ops.owner_identity_unestablished asks for those of a first payment
    until the first funding is settled).

    The identity file and the tool are hashed before and after the run; a change of
    either in between is a refusal."""
    ceremony = Path(ceremony)
    seat = owner_seat_record(ceremony, name, record)
    owner, operator, pool, wallet = (seat[k] for k in ("owner", "operator", "pool", "owner_wallet"))
    check_owner_wallet(ceremony, name, owner, operator, wallet, profile=profile)
    path = owner_wallet_paths(ceremony, wallet)["identity"]
    if tool.identity != path.resolve():
        raise lib.OpsError(f"the owner's tool is given {tool.identity}, not {path}")
    nothing = "the wallet's address is not established; nothing was signed, sent or recorded"

    def hashes() -> tuple[str, str]:
        return owner_identity_sha256(ceremony, wallet), tool.sha256()

    try:
        before = hashes()
        report = owner_orders.read_identity_check(tool.check_identity())
        after = hashes()
    except ops.OperationRefused as exc:
        raise lib.OpsError(f"{name}'s owner wallet {path}: {exc}; {nothing}") from exc
    if after != before:
        raise lib.OpsError(
            f"{path} or the owner's tool {tool.executable} changed while the identity was "
            f"checked; {nothing}"
        )
    network_id, namespace, source = ceremony_network(ceremony, profile)
    wanted = [
        ("derived_address", owner, f"{name}'s recorded owner"),
        ("stated_address", owner, f"{name}'s recorded owner"),
        ("schema", OWNER_IDENTITY_SCHEMA, "the identity format of an offline owner"),
        (
            "wallet_version",
            owner_orders.IDENTITY_FORMATS[OWNER_IDENTITY_SCHEMA][0],
            "the wallet version of that format",
        ),
        ("global_id", network_id, f"this network's ({source})"),
        ("namespace", namespace, f"this network's AUTH tag ({source})"),
        ("workchain", 0, "the workchain of an offline owner"),
        (
            "pools",
            [{"name": name, "initial_operator": operator, "address": pool}],
            f"the one pool this side records and derives for {name}",
        ),
    ]
    if first_funding:
        unused = "a wallet that is paid for the first time has never changed its keys"
        wanted += [("initial_authority", True, unused), ("candidate", False, unused)]
    for key, want, what in wanted:
        got = report[key]
        if type(got) is not type(want) or got != want:
            raise lib.OpsError(
                f"the owner's tool reports for {path} the {key} {json.dumps(got)}, not "
                f"{json.dumps(want)} ({what}); {nothing}"
            )
    return dict(seat, identity_sha256=before[0], tool_sha256=before[1], report=report)


def record_owner_identity(ceremony: Path, entry: dict) -> None:
    """Write what owner_address_is_derived established, once for the same seat,
    identity file, tool and report."""
    if entry not in owner_identity_checks(ceremony):
        _append_jsonl(ceremony, OWNER_IDENTITY_CHECKS_FILE, entry)


def establish_owner_identity(args: argparse.Namespace, seat: SeatOwner) -> dict:
    """Run the owner's tool on the seat's identity file as it is now and record the
    success (owner_address_is_derived, record_owner_identity): on the terms of a
    first payment for as long as that payment is due (ops.first_payment_is_due),
    whatever the command is that asks."""
    ceremony = Path(args.ceremony)
    entry = owner_address_is_derived(
        ceremony,
        seat.name,
        owner_tool(args, seat),
        first_funding=ops.first_payment_is_due(ceremony, owner_seat_record(ceremony, seat.name)),
    )
    record_owner_identity(ceremony, entry)
    return entry


def owner_identity_is_current(args: argparse.Namespace, seat: SeatOwner) -> None:
    """For a command that pays or orders after the first payment: unless the seat's
    address counts as established for the identity file as it is now, the tool
    derives it again (the tool rewrites the file when the owner changes the
    wallet's keys). A command that is given the tool also asks for a line of that
    very executable, so a tool replaced by another build derives again; one that
    is given none, and needs none while nothing has to be asked of the owner, has
    nothing to compare with."""
    given = getattr(args, "owner_tosctl", None)
    made_by = owner_tool(args, seat).sha256() if given else None
    if ops.owner_identity_unestablished(Path(args.ceremony), seat.name, made_by) is not None:
        establish_owner_identity(args, seat)


def before_an_offline_owner_is_funded(args: argparse.Namespace, name: str, kind: str) -> None:
    """At the entry of an onboarding, before the bootstrap wallet signs anything for
    the seat, the operator's fee money included: while a seat's offline owner has
    not been paid, the owner's tool must derive its address from the identity file
    as it is now. A seat whose owner key is held here is left alone."""
    if kind != ops.OWNER_KIND_OFFLINE:
        return
    ceremony = Path(args.ceremony)
    if ops.first_payment_is_due(ceremony, owner_seat_record(ceremony, name)):
        establish_owner_identity(args, seat_owner(ceremony, name))


# ---------------------------------------------------------------- an offline owner's orders

# The options of a command that may ask the owner's tool for an order.
OWNER_TOOL_OPTIONS = (
    "owner_tosctl",
    "owner_tosctl_config",
    "valid_for",
    "owner_new_ledger",
    "owner_funded",
)


def owner_tool_arguments(parser: argparse.ArgumentParser) -> None:
    """The options of a command that, for a seat with an offline owner, asks the
    owner's tool for an order. A seat whose owner key is held here takes none."""
    parser.add_argument(
        "--owner-tosctl",
        metavar="PATH",
        help="for a seat with an offline owner: the owner wallet's own command-line tool",
    )
    parser.add_argument(
        "--owner-tosctl-config", metavar="FILE", help="that tool's general configuration file"
    )
    parser.add_argument(
        "--valid-for",
        type=int,
        metavar="SECONDS",
        help="how long a request stays valid for signing (the tool's default when not given)",
    )
    parser.add_argument(
        "--owner-new-ledger",
        action="store_true",
        help="let the tool start its ledger with this request; only for a wallet of which no "
        "earlier signature can still be used",
    )


def owner_funded_argument(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--owner-funded",
        action="store_true",
        help="for a seat with an offline owner: another wallet has paid the owner its stake "
        "money; the bootstrap wallet pays none, and the balance is read on both validators",
    )


class _LookOnly(Exception):
    """Stands in for the business check of a run that only looks at what became
    of an open request: raised where that run would go on to prepare or to send."""


# order -> f(args, operations, plan) -> (settles, observe): this side's own reading
# of a confirmed result of that order against its plan and the chain, and what is
# read of the target for the record (OwnerOrders.run). An order is entered here
# together with its whole path; one without an entry is never prepared or sent.
OFFLINE_ORDER_READINGS: dict = {}


def offline_pool_reading(args: argparse.Namespace, operations: ops.Operations, plan: dict):
    """This side's reading of a confirmed deployment of, or deposit to, a seat's
    pool (OFFLINE_ORDER_READINGS).

    The order counts as done only when the tool reports exactly the planned amount
    as asked for and as credited to the pool, and both validators read the recorded pool active,
    with the pinned code, the seat's owner and, in the validator role, the wallet
    that seat_validator names: the recorded operator, or the wallet a recorded
    change moved the role to. The pool's balance decides nothing: a pool may
    stake a deposit at once. It is read for the record only."""
    ceremony = Path(args.ceremony)
    name, order = plan["name"], plan["order"]
    amount = plan["order_args"]["amount_nanotos"]
    pool, owner, operator = recorded_staking(ceremony, name, args.tos_root)

    def settles(line: dict) -> str | None:
        requested = line.get("requested_nanotos")
        if requested != str(amount):
            return f"the tool reports a {order} of {requested} nanotos, not the planned {amount}"
        credited = line.get("credited_nanotos")
        if credited != str(amount):
            return (
                f"the tool reports {credited} nanotos credited to the pool {pool}, not the "
                f"planned {amount}"
            )
        try:
            validator = seat_validator(operations, ceremony, name, pool, owner, operator)
            verify_pool_both(operations, args.tos_root, pool, owner, operator, validator)
        except PoolMismatch as exc:
            return f"the tool confirmed the {order}, but the pool is not the expected one: {exc}"
        except lib.OpsError as exc:
            raise owner_orders.OwnerWaiting(
                f"the tool confirmed the {order} of {name}, but the pool could not be read on "
                f"both validators yet ({exc}); nothing was recorded. Run this command again"
            ) from exc
        return None

    def observe() -> dict:
        try:
            return {"pool": pool, "pool_nanotos": operations.balance(pool)}
        except lib.OpsError as exc:
            return {"pool": pool, "unread": str(exc)}

    return settles, observe


OFFLINE_ORDER_READINGS.update(
    {
        "deploy-pool": offline_pool_reading,
        "deposit": offline_pool_reading,
    }
)


def offline_owner_record(ceremony: Path, record: dict | None) -> SeatOwner | None:
    """The seat whose offline owner's order `record` is: the owner's tool signs it,
    and its wallet is the registered offline owner of the seat it names. None for
    any other record."""
    if not record or record.get("signer") != ops.OFFLINE_SIGNER:
        return None
    name = record.get("name")
    entry = read_pools(Path(ceremony)).get(name) if isinstance(name, str) else None
    if not entry or entry.get("owner_kind") != ops.OWNER_KIND_OFFLINE:
        return None
    if entry.get("owner") != record.get("wallet"):
        return None
    return seat_owner(ceremony, name)


def offline_owner_run(
    args: argparse.Namespace,
    operations: ops.Operations,
    seat: SeatOwner,
    step: str,
    plan: dict,
    business,
    hand_over: bool = True,
) -> dict:
    """One run of the owner's tool for one step of a seat with an offline owner
    (OwnerOrders.run), with this side's reading of the order's result. Reached only
    through offline_owner_order and offline_owner_look.

    A pool order goes only to the pool that the seat's record names and that its
    owner and operator derive (recorded_staking); the tool's own statement of the
    pool is compared with it when the request is prepared, and a request for any
    other pool is never handed to the owner. `business` is None for a run that only
    looks."""
    ceremony = Path(args.ceremony)
    reading = OFFLINE_ORDER_READINGS.get(plan["order"])
    if reading is None:
        raise lib.OpsError(
            f"the order {plan['order']} is not available yet for a seat with an offline "
            f"owner ({step}); nothing was prepared or sent"
        )
    if plan["order"] in owner_orders.POOL_ORDERS:
        pool, owner, _ = recorded_staking(ceremony, seat.name, args.tos_root)
        if owner != seat.address or plan["destination"] != pool:
            raise lib.OpsError(
                f"{step} names the pool {plan['destination']} of the owner {plan['wallet']}, "
                f"but {seat.name}'s recorded pool is {pool} of the owner {owner}; nothing was "
                "prepared or sent"
            )
    settles, observe = reading(args, operations, plan)
    orders = owner_orders.OwnerOrders(ceremony)
    done = orders.view(orders.journal.newest(step))
    # A settled step is only read back: no tool is run, so none is asked for.
    tool = None if done is not None and done.state == "settled" else owner_tool(args, seat)

    def look_only() -> None:
        raise _LookOnly()

    def checked() -> None:
        try:
            business()
        except lib.OpsError as exc:
            view = orders.view(orders.journal.newest(step))
            if view is None or view.state not in owner_orders.OPEN_STATES:
                raise
            # A request is out and its signed order is here, but what it would
            # spend is not allowed now.
            waiting = (WaitingForSeats, WaitingForOperator, owner_orders.OwnerWaiting)
            kind = type(exc) if isinstance(exc, waiting) else lib.OpsError
            current = view.current
            raise kind(
                f"{exc}. Nothing was sent: the signed request of {view.op_id} (generation "
                f"{current.number}, request {current.request_hash}) is sent by this command "
                f"only while this check passes, and is otherwise left to expire (deadline "
                f"{current.line.get('deadline')}); after the owner's tool has proven it "
                "expired, this command prepares the next request under the same name"
            ) from exc

    return orders.run(
        step,
        plan,
        tool,
        look_only if business is None else checked,
        observe,
        settles,
        hand_over,
        (lambda deadline: deposit_may_be_handed_out(args, operations, seat, plan, step, deadline))
        if plan["order"] == "deposit"
        else None,
    )


def offline_order_plan(
    seat: SeatOwner,
    order: str,
    order_args: dict,
    destination: str,
    intent: str | None = None,
    value: int | None = None,
) -> dict:
    """The plan of one order of a seat's offline owner, from the seat's record and
    what the command names: the one place that makes it, for the command that
    journals and runs it (offline_owner_order) and for whoever asks whether that
    command would go on with the plan that is journaled."""
    if order not in owner_orders.ORDERS:
        raise lib.OpsError(f"not an order of a pool owner: {order!r}")
    plan = {
        "kind": owner_orders.ORDERS[order][1],
        "wallet": seat.address,
        "destination": destination,
        "name": seat.name,
        "signer": ops.OFFLINE_SIGNER,
        "owner_wallet": seat.wallet,
        "order": order,
        "order_args": order_args,
    }
    if intent is not None:
        plan["intent"] = intent
    if value is not None:
        plan["value"] = value
    return plan


def offline_owner_order(
    args: argparse.Namespace,
    operations: ops.Operations,
    name: str,
    operation: str,
    step: str,
    order: str,
    order_args: dict,
    destination: str,
    business,
    intent: str | None = None,
    value: int | None = None,
) -> dict:
    """The one place through which a command of a seat with an offline owner asks
    the owner's tool for an order: `operation` must be enabled for such a seat
    (owner_operation), the plan is made from the seat's record, and the step is
    taken as far as it goes now (offline_owner_run). Returns the settled record.

    Raises OwnerWaiting, after the instructions for the owner were printed, while
    the owner has to sign or the tool cannot say yet what became of the request;
    the command then ends with the waiting exit status and is run again.
    `business()` is the command's check of what the order may spend."""
    ceremony = Path(args.ceremony)
    if owner_operation(ceremony, name, operation) != ops.OWNER_KIND_OFFLINE:
        raise lib.OpsError(
            f"{name}'s owner key is held on this machine: {step} is signed here, not by the "
            "owner's tool"
        )
    if business is None:
        raise lib.OpsError(f"{step} has no check of what it may spend; nothing was prepared")
    seat = seat_owner(ceremony, name)
    # Asked again when the identity file or the tool is not the one of the last
    # check, so that the seat counts as established for both as they are now.
    owner_identity_is_current(args, seat)
    plan = offline_order_plan(seat, order, order_args, destination, intent, value)
    return offline_owner_run(args, operations, seat, step, plan, business)


class PoolOrder(NamedTuple):
    """One order of an offline owner to its pool as a command names it: the
    operation, the tool's order and what makes its plan."""

    step: str
    order: str
    order_args: dict
    destination: str
    intent: str | None
    value: int

    def plan(self, seat: SeatOwner) -> dict:
        return offline_order_plan(
            seat, self.order, self.order_args, self.destination, self.intent, self.value
        )

    def run(self, args, operations, operation: str, business) -> dict:
        """offline_owner_order for this order, as part of the command `operation`."""
        return offline_owner_order(
            args,
            operations,
            self.order_args["pool"],
            operation,
            self.step,
            self.order,
            self.order_args,
            self.destination,
            business,
            intent=self.intent,
            value=self.value,
        )


# The owner's orders of a seat's onboarding: step -> the tool's order, and which of
# the pool's amounts (lib.pool_amounts) it moves.
ONBOARDING_ORDERS = {"deploy-pool": "deploy-pool", "principal": "deposit", "principal2": "deposit"}
ONBOARDING_AMOUNTS = {
    "deploy-pool": "deploy",
    "principal": "principal",
    "principal2": "second_unit",
}


def onboarding_order(step: str, name: str, pool: str, amount: int) -> PoolOrder:
    """The order of one step of NAME's onboarding: the one place that names it, for
    the command that runs it and for whoever asks whether that command would go
    on with the plan that is journaled."""
    args = {"pool": name, "amount_nanotos": amount}
    return PoolOrder(f"{step}-{name}", ONBOARDING_ORDERS[step], args, pool, None, amount)


def return_order(op_id: str, name: str, pool: str, value: int, group: list[str]) -> PoolOrder:
    """The order of a return of NAME's principal with its group, likewise."""
    args = {"pool": name, "amount_nanotos": value}
    return PoolOrder(op_id, "deposit", args, pool, f"return with {','.join(group)}", value)


def offline_owner_look(
    args: argparse.Namespace,
    operations: ops.Operations,
    name: str,
    operation: str,
    steps: list[str],
    hand_over: bool = True,
) -> str:
    """The first thing a command does for a seat with an offline owner, before any
    of its conditions: what became of the unfinished order of each of `steps`, by a
    run that sends nothing and prepares nothing. A result is recorded whatever the
    command's conditions would say now, so none of them can stand between a message
    that is out and its result. An unsigned request is handed to the owner again,
    unless `hand_over` is off: then the command's conditions decide that first. A seat whose owner key is held here is left alone.
    Returns the owner kind."""
    ceremony = Path(args.ceremony)
    kind = owner_operation(ceremony, name, operation)
    if kind != ops.OWNER_KIND_OFFLINE:
        given = [option for option in OWNER_TOOL_OPTIONS if getattr(args, option, None)]
        if given:
            raise lib.OpsError(
                f"{name}'s owner key is held on this machine: its orders are signed here and "
                f"take no option of the owner's tool ({', '.join(given)})"
            )
        return kind
    seat = seat_owner(ceremony, name)
    journal = operations.journal
    for step in steps:
        record = journal.record(journal.newest(step))
        if record is None or record.get("signer") != ops.OFFLINE_SIGNER:
            continue
        if record.get("state") not in ops.UNFINISHED_STATES:
            continue
        if record.get("wallet") != seat.address or record.get("name") != name:
            raise lib.OpsError(
                f"operation {record['id']} is an order of {record.get('wallet')} for "
                f"{record.get('name')}, not of {name}'s owner {seat.address}; reconcile it by hand"
            )
        first = journal.lines(record["id"])[0]
        plan = {k: v for k, v in first.items() if k in owner_orders.PLAN_FIELDS}
        try:
            offline_owner_run(args, operations, seat, step, plan, None, hand_over)
        except _LookOnly:
            pass
    return kind


def owner_idle(args: argparse.Namespace) -> int:
    """owner-idle: the unfinished operations of an offline owner's wallet, from the
    journal and the request directories. 0 when there is none."""
    ceremony = Path(args.ceremony)
    seat = offline_owner_seat(ceremony, args.owner_wallet)
    orders = owner_orders.OwnerOrders(ceremony)
    found = []
    # Read only: a ceremony without a journal has nothing open, and gets none here.
    if orders.journal.dir.is_dir():
        with orders.journal.lock(seat.address):
            found = orders.open_generations(seat.address)
    print(json.dumps({"seat": seat.name, "owner": seat.address, "open": found}, indent=2))
    if found:
        print(
            f"tos-elections: {seat.address} is not idle: {len(found)} unfinished "
            f"operation(s) ({', '.join(row['id'] for row in found)}). Run each one's own "
            "command again until it is finished; a request the tool wrote is recorded by "
            "that, and may still be signed or run until it is proven expired. Do not change "
            "the wallet's authority before",
            file=sys.stderr,
        )
        return 1
    return 0


def owner_seen(args: argparse.Namespace, confirm=owner_orders.terminal_confirm) -> dict:
    """owner-seen: a person records that the wallet was used outside the journal."""
    ceremony = Path(args.ceremony)
    seat = offline_owner_seat(ceremony, args.owner_wallet)
    entry = owner_orders.OwnerOrders(ceremony).seen(seat.address, args.reason, confirm)
    print(json.dumps(entry, indent=2))
    return entry


def owner_close(args: argparse.Namespace, confirm=owner_orders.terminal_confirm) -> dict:
    """owner-close: the owner's judgement of a request that a changed authority
    left undecidable, with its evidence."""
    ceremony = Path(args.ceremony)
    orders = owner_orders.OwnerOrders(ceremony)
    record = orders.journal.record(args.id)
    if record is None:
        raise lib.OpsError(f"no operation {args.id}")
    if record.get("signer") != ops.OFFLINE_SIGNER:
        raise lib.OpsError(
            f"operation {args.id} is not an offline owner's order; owner-close is for nothing else"
        )
    seat = seat_owner(ceremony, str(record.get("name")))
    if seat.kind != ops.OWNER_KIND_OFFLINE or seat.address != record.get("wallet"):
        raise lib.OpsError(
            f"operation {args.id} is not of the offline owner of seat {record.get('name')}"
        )
    if args.executed:
        verdict = {"verdict": "executed", "tx": args.tx, "lt": args.lt}
        unused = ("checked_from", "checked_to", "checked_count")
    else:
        verdict = {
            "verdict": "not-executed",
            "checked_from": args.checked_from,
            "checked_to": args.checked_to,
            "checked_count": args.checked_count,
        }
        unused = ("tx", "lt")
    given = [name for name in unused if getattr(args, name, None) is not None]
    if given or any(value is None for value in verdict.values()):
        raise lib.OpsError(
            "owner-close takes --executed with --tx and --lt, or --not-executed with "
            "--checked-from, --checked-to and --checked-count"
        )
    verdict.update(source=args.source, decided_by=args.decided_by, reason=args.reason)
    result = orders.close(args.id, owner_tool(args, seat), verdict, confirm)
    shown = ("id", "state", "by", "generation", "request_hash", "manual")
    print(json.dumps({k: result.get(k) for k in shown}, indent=2))
    return result


def owner_abandon(args: argparse.Namespace, confirm=owner_orders.terminal_confirm) -> dict:
    """owner-abandon: a person gives up a planned operation of an offline owner of
    which no request can run any more."""
    ceremony = Path(args.ceremony)
    orders = owner_orders.OwnerOrders(ceremony)
    record = orders.journal.record(args.id)
    if record is None:
        raise lib.OpsError(f"no operation {args.id}")
    if record.get("signer") != ops.OFFLINE_SIGNER:
        raise lib.OpsError(
            f"operation {args.id} is not an offline owner's order; owner-abandon is for "
            "nothing else"
        )
    result = orders.abandon(args.id, args.reason, args.decided_by, confirm)
    shown = ("id", "state", "by", "expired_generations", "decided_by", "reason")
    print(json.dumps({k: result.get(k) for k in shown}, indent=2))
    return result


def coordinator_key_only(ceremony: Path, name: str, what: str) -> None:
    """Refuse `what`, a step that makes or uses an owner key on this machine, for a
    seat with an offline owner, whatever OFFLINE_OWNER_OPERATIONS allows: that owner
    has no key here and must never get one."""
    if seat_owner_kind(ceremony, name) != ops.OWNER_KIND_COORDINATOR:
        raise lib.OpsError(
            f"{what} is not available for a seat with an offline owner: {name} has no "
            "owner key on this machine; nothing was made, signed, sent or recorded"
        )


def withdraw_body(
    args: argparse.Namespace, amount_tos: str, work: Path, run=subprocess.run
) -> Path:
    """The owner's WITHDRAW body (op 0x1000), from the pool's own withdraw.fif."""
    smartcont = Path(args.tos_root) / "crypto" / "smartcont"
    result = run(
        [
            args.fift,
            "-I",
            f"{Path(args.tos_root) / 'crypto' / 'fift' / 'lib'}:{smartcont}",
            "-s",
            str(smartcont / "single-nominator-pool" / "withdraw.fif"),
            amount_tos,
        ],
        cwd=work,
        capture_output=True,
        text=True,
        timeout=60,
    )
    body = work / "withdraw.boc"
    if result.returncode != 0 or not body.is_file():
        raise lib.OpsError(f"withdraw body: {(result.stdout + result.stderr)[-400:]}")
    return body


def owner_op_params(ceremony: Path, name: str, owner: str) -> dict:
    """The activation operation's parameters: the owner's own StateInit and key."""
    init = decode_init_message(pool_owner_paths(ceremony, name)["init"].read_bytes())
    return {
        "kind": "activate-owner",
        "wallet": owner,
        "destination": owner,
        "value": 0,
        "bounce": False,
        "body_hash": None,
        "state_init_hash": init["init_hash"],
        "code_hash": init["code_hash"],
        "public_key": init["public_key"],
        "subwallet": init["subwallet"],
    }


def decode_init_message(boc: bytes) -> dict:
    """A self-deployment message (new-wallet-v3.fif writes it): its StateInit's hash,
    code hash and public key (wallet v3 data: seqno, subwallet, public key)."""
    root = lib.parse_boc(boc)
    s = lib.Slice(root)
    if s.bits(2) != 0b10 or ops.read_address(s) is not None:
        raise lib.OpsError("not an external message")
    ops.read_address(s)
    ops.read_coins(s)
    if not s.bits(1):
        raise lib.OpsError("the self-deployment carries no StateInit")
    if s.bits(1):
        init = s.take_ref()
    else:
        start, ref_start = s.pos, s.ref
        for width in (5, 2):
            if s.bits(1):
                s.bits(width)
        for _ in range(3):
            if s.bits(1):
                s.take_ref()
        init = ops.span_cell(root, start, s.pos, ref_start, s.ref)
    i = lib.Slice(init)
    if i.bits(1) or i.bits(1) or not i.bits(1) or not i.bits(1) or i.bits(1):
        raise lib.OpsError("not a wallet StateInit (code and data, nothing else)")
    code, data = i.take_ref(), i.take_ref()
    d = lib.Slice(data)
    d.bits(32)
    subwallet = d.bits(32)
    return {
        "init_hash": init.hash().hex(),
        "code_hash": code.hash().hex(),
        "public_key": d.bytes(32).hex(),
        "subwallet": subwallet,
    }


def plan_head(operations: ops.Operations, owner: str, existing: dict | None) -> dict:
    """The owner's newest transaction as a plan is made, kept in the plan. If the plan is
    never signed, record --abandoned reads the owner's history back to it, also when
    the validators have pruned everything older."""
    if existing is None:
        return {"plan_head": operations.head(owner)}
    return {"plan_head": existing["plan_head"]} if "plan_head" in existing else {}


def owner_transfer(
    args: argparse.Namespace,
    operations: ops.Operations,
    global_id: int,
    name: str,
    op_id: str,
    kind: str,
    pool: str,
    value: int,
    body: Path | None,
    prerequisites,
    extra: dict | None = None,
    expect=None,
    bounce: bool = True,
    init: Path | None = None,
    admission_guard=None,
    before_run=None,
) -> dict:
    """A transfer from the pool owner, signed here with its offline key: bounceable
    to a pool, non-bounce (with a StateInit for a deployment) for owner-fund.
    `before_run(params)` sees the operation's exact parameters before it runs."""
    ceremony = Path(args.ceremony)
    coordinator_key_only(ceremony, name, f"signing {op_id} with the owner key")
    paths = pool_owner_paths(ceremony, name)
    if not paths["key"].is_file():
        raise lib.OpsError(f"{paths['key']} is missing; the pool owner key stays here")
    owner = seat_owner(ceremony, name).address
    body_hash = lib.parse_boc(body.read_bytes()).hash().hex() if body else EMPTY_BODY_HASH
    init_hash = lib.parse_boc(Path(init).read_bytes()).hash().hex() if init else None

    def sign(seqno: int) -> bytes:
        if admission_guard is not None:
            admission_guard()
        boc = sign_wallet_v3(
            args,
            global_id,
            paths["key"],
            paths["addr"].read_bytes(),
            pool,
            POOL_OWNER_SUBWALLET,
            seqno,
            nanotos_text(value),
            bounce=bounce,
            init=init,
            body=body,
        )
        return boc

    def export(boc: bytes, seqno: int) -> None:
        # The operator copy, written by run() only after the signed journal line.
        sent = lib.private_dir(ceremony / "sent")
        stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
        lib.write_new(sent / f"{stamp}-owner-{name}-seq{seqno}-{op_id}.boc", boc, 0o600)
        if admission_guard is not None:
            admission_guard()

    params = {
        "kind": kind,
        "wallet": owner,
        "destination": pool,
        "value": value,
        "bounce": bounce,
        "body_hash": body_hash,
        "state_init_hash": init_hash,
        "name": name,
        "subwallet": POOL_OWNER_SUBWALLET,
    }
    params.update(extra or {})
    if before_run is not None:
        before_run(params)
    return operations.run(
        op_id, params, sign, lambda decoded: None, prerequisites, expect, export=export
    )


def owner_role_check(operations: ops.Operations, tos_root, pool: str, owner: str) -> None:
    """For a withdrawal: the recorded pool, active, the pinned code, and the owner
    role, on both validators. The validator role may have been replaced
    (CHANGE_VALIDATOR_ADDRESS); the pool always pays its stored owner."""
    code = single_nominator_code(tos_root)
    for node in operations.nodes:
        chain = Chain(node.url, node.rpc)
        state, code_hash = chain.code_hash(pool)
        if state != "active" or code_hash != code.hash():
            raise lib.OpsError(f"{pool} is {state} or not the pinned single-nominator code")
        roles = chain.pool_roles(pool)
        if roles[0] != owner:
            raise lib.OpsError(f"{pool}'s owner is {roles[0]}, not {owner}")


def verify_pool_both(operations: ops.Operations, tos_root, pool, owner, operator, validator=None):
    for node in operations.nodes:
        verify_pool(Chain(node.url, node.rpc), tos_root, pool, owner, operator, validator)


def pool_deployment_outcome(operations, tos_root, pool, owner, operator, evidence):
    """A delivered pool deployment's settlement: settled when both validators read
    the pool with the pinned code and roles, failed only on a definite mismatch,
    and pending while a read fails, so a transient error never closes the step."""
    try:
        verify_pool_both(operations, tos_root, pool, owner, operator)
    except PoolMismatch as exc:
        return "failed", dict(evidence, form="b", reason=str(exc))
    except lib.OpsError as exc:
        return "pending", dict(evidence, reason=f"the pool could not be read yet: {exc}")
    return "settled", evidence


def withdraw_id_record(operations: ops.Operations, args: argparse.Namespace) -> dict | None:
    record = operations.journal.record(args.id)
    if args.new and record is not None:
        raise lib.OpsError(f"operation {args.id} exists; --new needs a new id")
    if not args.new and record is None:
        raise lib.OpsError(f"no operation {args.id}; create a withdrawal with --new")
    return record


def withdrawal_preflight(
    operations: ops.Operations, tos_root, pool: str, owner: str, requested_nanotos: int | None
) -> None:
    """The same safety checks apply before the first send and every resubmission."""
    operations.check_network()
    owner_role_check(operations, tos_root, pool, owner)
    election = operations.both(lambda node: Chain(node.url, node.rpc).active_election())
    if election:
        raise lib.OpsError(
            f"election {election} is open: the election task stakes from this balance; "
            "withdraw between elections"
        )
    pool_balance = operations.balance(pool)
    available = pool_balance - POOL_STORAGE_NANOTOS
    if available <= 0:
        raise lib.OpsError(f"the pool holds only {pool_balance / NANO:.9f} TOS")
    if requested_nanotos is not None and requested_nanotos > available:
        raise lib.OpsError(
            f"the pool holds {pool_balance / NANO:.9f} TOS, {available / NANO:.9f} withdrawable "
            "(staked funds return to the pool after the Elector releases them)"
        )
    if operations.balance(owner) < OWNER_MESSAGE_NANOTOS + ops.FEE_ALLOWANCE_NANOTOS // 10:
        raise lib.OpsError("the owner wallet cannot pay for the withdrawal message")


def withdraw(args: argparse.Namespace, operations: ops.Operations, global_id: int) -> dict:
    """Take stake principal out of a pool to its offline owner, as operation --id."""
    name = args.name
    ceremony = Path(args.ceremony)
    if offline_owner_look(args, operations, name, "withdraw", []) == ops.OWNER_KIND_OFFLINE:
        return offline_withdraw(args, operations)
    pool_record = read_pools(ceremony).get(name)
    if not pool_record or "pool" not in pool_record:
        raise lib.OpsError(f"{ceremony / POOLS_FILE} records no pool for {name}")
    owner = seat_owner(ceremony, name).address
    if pool_record["owner"] != owner:
        raise lib.OpsError(f"the pool's recorded owner {pool_record['owner']} is not {owner}")
    pool = pool_record["pool"]
    if not ops.SAFE_ID.match(args.id or ""):
        raise lib.OpsError(f"not an operation id: {args.id!r}")
    existing = withdraw_id_record(operations, args)
    amount_tos = WITHDRAW_ALL_TOS if args.all else nanotos_text(parse_tos(args.amount, "--amount"))
    principal = operations.journal.record(operations.journal.newest(f"principal-{name}"))
    if existing is None and ops.state_of(principal) != "settled":
        raise lib.OpsError(f"the principal of {name} is not settled; nothing to withdraw yet")

    requested_nanotos = None if args.all else parse_tos(args.amount, "--amount")

    def prerequisites() -> None:
        withdrawal_preflight(operations, args.tos_root, pool, owner, requested_nanotos)
        if requested_nanotos is not None:
            keeps_its_principal(args, operations, name, pool, requested_nanotos)

    with tempfile.TemporaryDirectory(prefix="withdraw-") as work:
        body = withdraw_body(args, amount_tos, Path(work))
        if args.dry_run:
            print(f"dry run: withdrawal {args.id} of {amount_tos} TOS from {pool}; nothing signed")
            prerequisites()
            return {"dry_run": True}
        if existing is None:
            # Refuse before the record exists: an open plan fences the owner's operations.
            with operations.journal.lock(owner):
                operations.gate(owner, args.id)
            prerequisites()
        record = owner_transfer(
            args,
            operations,
            global_id,
            name,
            args.id,
            "withdraw",
            pool,
            OWNER_MESSAGE_NANOTOS,
            body,
            prerequisites,
            {
                "amount_tos": amount_tos,
                "requested_nanotos": requested_nanotos,
                # A retried withdrawal has its own.
                **plan_head(
                    operations, owner, operations.journal.record(operations.journal.newest(args.id))
                ),
            },
        )
    result = {
        "id": args.id,
        "name": name,
        "pool": pool,
        "owner": owner,
        "amount_tos": amount_tos,
        "paid_nanotos": record["evidence"]["paid_nanotos"],
        "owner_tx": record["evidence"]["owner_tx"],
        "pool_tx": record["evidence"]["destination_tx"],
    }
    path = ceremony / WITHDRAWALS_FILE
    recorded = (
        {json.loads(line).get("id") for line in path.read_text().splitlines() if line}
        if path.is_file()
        else set()
    )
    if args.id not in recorded:  # asking for a settled id again reports it, once recorded
        fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW, 0o644)
        with os.fdopen(fd, "a") as out:
            out.write(json.dumps(result, sort_keys=True) + "\n")
    print(json.dumps(result, indent=2))
    return result


def change_validator_body(
    args: argparse.Namespace, validator: str, work: Path, run=subprocess.run
) -> Path:
    """The owner's CHANGE_VALIDATOR_ADDRESS body (op 0x1001), from the pool's own
    change-validator.fif."""
    smartcont = Path(args.tos_root) / "crypto" / "smartcont"
    result = run(
        [
            args.fift,
            "-I",
            f"{Path(args.tos_root) / 'crypto' / 'fift' / 'lib'}:{smartcont}",
            "-s",
            str(smartcont / "single-nominator-pool" / "change-validator.fif"),
            validator,
        ],
        cwd=work,
        capture_output=True,
        text=True,
        timeout=60,
    )
    body = work / "change-validator.boc"
    if result.returncode != 0 or not body.is_file():
        raise lib.OpsError(f"change-validator body: {(result.stdout + result.stderr)[-400:]}")
    return body


def pool_roles_both(operations: ops.Operations, pool: str) -> tuple[str, str]:
    """(owner, validator) of a pool; both validators must agree."""
    return tuple(operations.both(lambda node: Chain(node.url, node.rpc).pool_roles(pool)))


def validator_changed(operations: ops.Operations, rec: dict, delivery, evidence: dict):
    """A change settles when get_roles on both validators shows (owner, new validator)."""
    roles = [Chain(node.url, node.rpc).pool_roles(rec["destination"]) for node in operations.nodes]
    if all(r == (rec["wallet"], rec["validator"]) for r in roles):
        return "settled", dict(evidence, roles=[rec["wallet"], rec["validator"]])
    if any(r[0] != rec["wallet"] for r in roles):
        return "failed", dict(evidence, form="b", reason=f"the pool's owner changed: {roles}")
    return "pending", dict(evidence, reason=f"get_roles does not show the change yet: {roles}")


def change_validator(args: argparse.Namespace, operations: ops.Operations, global_id: int) -> dict:
    """Give a pool a new validator wallet, signed by its offline owner, as operation --id."""
    name = args.name
    ceremony = Path(args.ceremony)
    kind = offline_owner_look(args, operations, name, "change-validator", [])
    if kind == ops.OWNER_KIND_OFFLINE:
        return offline_change_validator(args, operations)
    pool_record = read_pools(ceremony).get(name)
    if not pool_record or "pool" not in pool_record:
        raise lib.OpsError(f"{ceremony / POOLS_FILE} records no pool for {name}")
    owner = seat_owner(ceremony, name).address
    if pool_record["owner"] != owner:
        raise lib.OpsError(f"the pool's recorded owner {pool_record['owner']} is not {owner}")
    pool = pool_record["pool"]
    if not ops.SAFE_ID.match(args.id or ""):
        raise lib.OpsError(f"not an operation id: {args.id!r}")
    validator = check_raw_address(args.to)
    if not validator.startswith("-1:"):
        raise lib.OpsError(
            f"{validator} is not a masterchain wallet; the pool stakes only from one"
        )
    if validator in (pool, owner):
        raise lib.OpsError(f"{validator} is the pool or its owner, not a validator wallet")
    record = operations.journal.record(args.id)
    if args.new and record is not None:
        raise lib.OpsError(f"operation {args.id} exists; --new needs a new id")
    if not args.new and record is None:
        raise lib.OpsError(f"no operation {args.id}; create a change with --new")
    if record is not None and record.get("validator") != validator:
        raise lib.OpsError(f"operation {args.id} names {record.get('validator')}, not {validator}")

    def prerequisites() -> None:
        operations.check_network()
        owner_role_check(operations, args.tos_root, pool, owner)
        election = operations.both(lambda node: Chain(node.url, node.rpc).active_election())
        if election:
            raise lib.OpsError(
                f"election {election} is open: the election task stakes through this pool; "
                "change the validator between elections"
            )
        if pool_roles_both(operations, pool)[1] == validator:
            raise lib.OpsError(f"{validator} already holds {name}'s validator role")
        if operations.balance(owner) < CHANGE_MESSAGE_NANOTOS + ops.FEE_ALLOWANCE_NANOTOS // 10:
            raise lib.OpsError("the owner wallet cannot pay for the change message")

    with tempfile.TemporaryDirectory(prefix="change-validator-") as work:
        body = change_validator_body(args, validator, Path(work))
        if args.dry_run:
            print(f"dry run: {args.id}: {pool}'s validator role to {validator}; nothing signed")
            prerequisites()
            return {"dry_run": True}
        previous = record["previous"] if record else pool_roles_both(operations, pool)[1]
        record = owner_transfer(
            args,
            operations,
            global_id,
            name,
            args.id,
            "change-validator",
            pool,
            CHANGE_MESSAGE_NANOTOS,
            body,
            prerequisites,
            {"validator": validator, "previous": previous},
            validator_changed,
        )
    result = {
        "id": args.id,
        "name": name,
        "pool": pool,
        "owner": owner,
        "previous": record["previous"],
        "validator": validator,
        "owner_tx": record["evidence"]["wallet_tx"],
        "pool_tx": record["evidence"]["destination_tx"],
    }
    path = ceremony / VALIDATOR_CHANGES_FILE
    recorded = (
        {json.loads(line).get("id") for line in path.read_text().splitlines() if line}
        if path.is_file()
        else set()
    )
    if args.id not in recorded:
        # History only (role_holder reads the role on chain), but kept durable before
        # the change is reported, like the journal.
        fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW, 0o644)
        with os.fdopen(fd, "a") as out:
            out.write(json.dumps(result, sort_keys=True) + "\n")
            out.flush()
            os.fsync(out.fileno())
        directory = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    print(json.dumps(result, indent=2))
    return result


# ---------------------------------------------------------------- an offline owner's pool orders

# What `withdraw --all` asks the pool for, in nanotos: more than any pool holds.
WITHDRAW_ALL_NANOTOS = int(WITHDRAW_ALL_TOS) * NANO
WITHDRAW_INTENTS = ("all", "amount")
# How a plan keeps what its order does not say: the wallet a change of operator
# replaces, and the seats whose principals go back in the same gap.
REPLACES_INTENT = re.compile(r"^replaces (-1:[0-9a-f]{64})$")
RETURN_INTENT = re.compile(r"^return with ([A-Za-z0-9_-]+(?:,[A-Za-z0-9_-]+)*)$")


def offline_operation_id(op_id: str | None) -> str:
    """An operation id given on the command line that the owner's tool takes as the
    name of an operation, or a refusal before anything is read or written."""
    if not ops.SAFE_ID.match(op_id or ""):
        raise lib.OpsError(f"not an operation id: {op_id!r}")
    return owner_orders.check_name(op_id)


def offline_new_or_known(args: argparse.Namespace, record: dict | None, what: str) -> None:
    """--new makes an operation and never continues one; without it the operation
    must exist. An order of an offline owner takes several runs of one command:
    the refusal of --new on an existing id says how to go on."""
    if args.new and record is not None:
        raise lib.OpsError(
            f"operation {args.id} exists; --new needs a new id. To go on with {args.id}, run "
            "this command again without --new"
        )
    if not args.new and record is None:
        raise lib.OpsError(f"no operation {args.id}; create {what} with --new")


def offline_look(
    args: argparse.Namespace, operations: ops.Operations, name: str, operation: str, step: str
) -> owner_orders.OwnerWaiting | None:
    """The look that opens a command of a seat with an offline owner
    (offline_owner_look) at the one step it works on. A look that ends waiting, for
    the owner's signature or for the tool's answer, is returned and not raised: the
    command first says whether it names this operation as it was planned, which
    reads no chain and can keep no result from being recorded, and then ends
    waiting."""
    try:
        offline_owner_look(args, operations, name, operation, [step])
    except owner_orders.OwnerWaiting as waiting:
        return waiting
    return None


def offline_same_plan(
    journal: ops.Journal,
    step: str,
    order_args: dict,
    intent: str | None = None,
    also: dict | None = None,
) -> None:
    """Refuse a command that names an existing operation with other parameters: a
    plan never changes under its name. `intent` is compared when it is given, and
    so is every field of `also` (the signer, the kind, the wallet, the destination
    and the value of a transfer), with which the refusal also says what the
    operation is as planned."""
    record = journal.record(journal.newest(step))
    if record is None:
        return
    given = {"order_args": order_args, "intent": intent, **(also or {})}
    differing = sorted(
        key for key, value in given.items() if value is not None and record.get(key) != value
    )
    planned = (
        f"as planned it is {record.get('kind')} of {record.get('value')} nanotos to "
        f"{record.get('destination')} ({record.get('intent')!r}), and that, not what this "
        "command names, is what is out or goes out under this name; "
        if also
        else ""
    )
    if differing:
        raise lib.OpsError(
            f"operation {record['id']} exists with another plan (differing: {differing}); "
            f"{planned}"
            "another amount or another target is another operation, under a name of its own: "
            "nothing was prepared or sent"
        )


def offline_seat_pool(ceremony: Path, name: str) -> tuple[str, str]:
    """The pool and the offline owner pools.json records for NAME, the owner being
    the one whose public files the seat names."""
    pool_record = read_pools(ceremony).get(name)
    if not pool_record or "pool" not in pool_record:
        raise lib.OpsError(f"{ceremony / POOLS_FILE} records no pool for {name}")
    owner = seat_owner(ceremony, name).address
    if pool_record["owner"] != owner:
        raise lib.OpsError(f"the pool's recorded owner {pool_record['owner']} is not {owner}")
    return pool_record["pool"], owner


def confirmed_amount(line: dict, key: str) -> int:
    """One amount of a confirmed result line of the owner's tool: a decimal string."""
    value = line.get(key)
    if not isinstance(value, str) or not owner_orders.AMOUNT.match(value):
        raise lib.OpsError(f"the result gives no amount {key} as a decimal string: {value!r}")
    return int(value)


def observed_pool(operations: ops.Operations, pool: str, owner: str) -> dict:
    """What both validators show of a pool and its owner, for the record of a
    finished order. It decides nothing, so a read that fails is recorded as that."""
    try:
        return {
            "pool_nanotos": operations.balance(pool),
            "owner_nanotos": operations.balance(owner),
            "roles": list(pool_roles_both(operations, pool)),
        }
    except lib.OpsError as exc:
        return {"unread": str(exc)}


def withdrawal_amounts(line: dict, plan: dict) -> dict:
    """The three amounts of a confirmed withdrawal, in nanotos, or a refusal: what
    the order asked the pool for (`requested`), what the pool took from its own
    balance (`pool_paid`) and what the owner's wallet was credited with (`arrived`).

    The requested amount is the plan's; `--all` is planned as more than any pool
    holds and as nothing else. The pool pays at most what it was asked for, and no
    more arrives than it paid and the order carried to it. A pool that paid less
    than a fixed amount asked for is `short` by the rest."""
    asked, intent = plan["order_args"]["amount_nanotos"], plan.get("intent")
    if intent not in WITHDRAW_INTENTS or (intent == "all") != (asked == WITHDRAW_ALL_NANOTOS):
        raise lib.OpsError(
            f"a withdrawal planned as {intent!r} for {asked} nanotos is none of this command's"
        )
    requested, paid, arrived = (
        confirmed_amount(line, key)
        for key in ("requested_nanotos", "pool_paid_nanotos", "arrived_nanotos")
    )
    if requested != asked:
        raise lib.OpsError(
            f"the result is of a withdrawal of {requested} nanotos, not the planned {asked}"
        )
    if paid > requested:
        raise lib.OpsError(
            f"the result says the pool paid {paid} nanotos, more than the {requested} asked for"
        )
    if arrived > paid + owner_orders.WITHDRAW_ATTACH_NANOTOS:
        raise lib.OpsError(
            f"the result says {arrived} nanotos arrived, more than the {paid} the pool paid "
            f"and the {owner_orders.WITHDRAW_ATTACH_NANOTOS} the order carried"
        )
    return {
        "requested_nanotos": None if intent == "all" else requested,
        "pool_paid_nanotos": paid,
        "arrived_nanotos": arrived,
        "short_nanotos": 0 if intent == "all" else requested - paid,
    }


def withdrawal_reading(args: argparse.Namespace, operations: ops.Operations, plan: dict):
    """This side's reading of a confirmed withdrawal (OFFLINE_ORDER_READINGS).

    It settles only when the result's three amounts are those of the plan
    (withdrawal_amounts) and both validators show the plan's pool active, with the
    pinned code and with the plan's wallet in the owner role: the pool pays its
    stored owner and nobody else. No balance is compared: a stake the Elector
    releases, or a reward, may reach the pool between the payment and this read."""
    pool, owner = plan["destination"], plan["wallet"]

    def settles(line: dict) -> str | None:
        try:
            withdrawal_amounts(line, plan)
            owner_role_check(operations, args.tos_root, pool, owner)
        except lib.OpsError as exc:
            return f"the confirmed withdrawal is not taken as done: {exc}"
        return None

    return settles, lambda: observed_pool(operations, pool, owner)


def operator_change_reading(args: argparse.Namespace, operations: ops.Operations, plan: dict):
    """This side's reading of a confirmed change of operator
    (OFFLINE_ORDER_READINGS).

    It settles only when each of the two validators shows the plan's pool active,
    with the pinned code, and get_roles answering exactly the plan's wallet as the
    owner and the planned wallet as the validator."""
    pool, owner = plan["destination"], plan["wallet"]
    planned = plan["order_args"]["new_operator"]

    def settles(line: dict) -> str | None:
        try:
            owner_role_check(operations, args.tos_root, pool, owner)
            roles = [Chain(node.url, node.rpc).pool_roles(pool) for node in operations.nodes]
        except lib.OpsError as exc:
            return f"the confirmed change of operator is not taken as done: {exc}"
        if any(tuple(shown) != (owner, planned) for shown in roles):
            return (
                f"the confirmed change of operator is not taken as done: get_roles does not "
                f"show ({owner}, {planned}) on both validators: {roles}"
            )
        return None

    return settles, lambda: observed_pool(operations, pool, owner)


OFFLINE_ORDER_READINGS["withdraw"] = withdrawal_reading
OFFLINE_ORDER_READINGS["change-operator"] = operator_change_reading


def append_result_once(path: Path, result: dict) -> bool:
    """Append `result` to a file of results, one JSON line each, unless a line with
    its id is there; durable before it is reported. Returns whether it was added."""
    recorded = (
        {json.loads(line).get("id") for line in path.read_text().splitlines() if line}
        if path.is_file()
        else set()
    )
    if result["id"] in recorded:
        return False
    fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW, 0o644)
    with os.fdopen(fd, "a") as out:
        out.write(json.dumps(result, sort_keys=True) + "\n")
        out.flush()
        os.fsync(out.fileno())
    directory = os.open(path.parent, os.O_RDONLY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)
    return True


def offline_withdraw(args: argparse.Namespace, operations: ops.Operations) -> dict:
    """withdraw for a seat whose owner signs on an offline machine: the same
    operation id, amounts and conditions, as an order of the owner's own tool.

    The look at what became of an open request comes before every condition;
    everything a withdrawal may take is decided here, by the checks of a seat whose
    key is held here (withdrawal_preflight, keeps_its_principal), when it is
    planned, before a request is prepared and again before the signed order is
    sent. `--all` asks the pool for more than it holds and records what it paid."""
    name, ceremony = args.name, Path(args.ceremony)
    op_id = offline_operation_id(args.id)
    waiting = None if args.dry_run else offline_look(args, operations, name, "withdraw", op_id)
    pool, owner = offline_seat_pool(ceremony, name)
    journal = operations.journal
    existing = journal.record(op_id)
    offline_new_or_known(args, existing, "a withdrawal")
    requested = None if args.all else parse_tos(args.amount, "--amount")
    amount = WITHDRAW_ALL_NANOTOS if args.all else requested
    order_args, intent = {"pool": name, "amount_nanotos": amount}, "all" if args.all else "amount"
    offline_same_plan(journal, op_id, order_args, intent)
    if waiting is not None:
        raise waiting
    principal = journal.record(journal.newest(f"principal-{name}"))
    if existing is None and ops.state_of(principal) != "settled":
        raise lib.OpsError(f"the principal of {name} is not settled; nothing to withdraw yet")

    def prerequisites() -> None:
        withdrawal_preflight(operations, args.tos_root, pool, owner, requested)
        if requested is not None:
            keeps_its_principal(args, operations, name, pool, requested)

    if args.dry_run:
        print(
            f"dry run: withdrawal {op_id} of {nanotos_text(amount)} TOS from {pool}; nothing "
            "prepared or sent"
        )
        prerequisites()
        return {"dry_run": True}
    record = offline_owner_order(
        args,
        operations,
        name,
        "withdraw",
        op_id,
        "withdraw",
        order_args,
        pool,
        prerequisites,
        intent=intent,
    )
    return offline_withdrawal_report(ceremony, name, pool, owner, record)


def offline_withdrawal_report(
    ceremony: Path, name: str, pool: str, owner: str, record: dict
) -> dict:
    """What a settled withdrawal of an offline owner took, recorded once in
    withdrawals.jsonl and printed: what the pool paid, never what it was asked for.

    A pool that paid less than a fixed amount asked for ran the request all the
    same: the withdrawal is settled with what was paid and is never sent again,
    and the command ends as refused, naming the rest, each time it is asked."""
    plan = {k: record[k] for k in owner_orders.PLAN_FIELDS if k in record}
    result = {
        "id": record["id"],
        "name": name,
        "pool": pool,
        "owner": owner,
        "amount_tos": nanotos_text(plan["order_args"]["amount_nanotos"]),
        "intent": plan.get("intent"),
        "request_hash": record.get("request_hash"),
        "message_hash": (record.get("result") or {}).get("message_hash"),
    }
    if record.get("by") == "owner-close":
        # The owner judged that the request ran; the tool gave no amounts for it.
        amounts = dict.fromkeys(
            ("requested_nanotos", "pool_paid_nanotos", "arrived_nanotos", "short_nanotos")
        )
        result["closed_by"] = "owner-close"
    else:
        amounts = withdrawal_amounts(record.get("result") or {}, plan)
    result.update(amounts)
    append_result_once(ceremony / WITHDRAWALS_FILE, result)
    print(json.dumps(result, indent=2))
    if amounts["short_nanotos"]:
        raise lib.OpsError(
            f"withdrawal {record['id']}: the pool paid {amounts['pool_paid_nanotos']} nanotos, "
            f"{amounts['short_nanotos']} less than the {amounts['requested_nanotos']} asked for "
            "(staked funds return to the pool after the Elector releases them). The request ran: "
            "it is settled with what the pool paid and is not sent again. To take the rest, "
            "start another withdrawal under a new --id"
        )
    return result


def record_operator_change(ceremony: Path, operations: ops.Operations, record: dict) -> dict:
    """The one place where a settled change of operator of an offline owner enters
    the seat's records (validator-changes.jsonl), under the records lock, once.

    Before the line is written the pool's operator must have been seen to be the
    planned one: in what this side read when the order settled or, for a change a
    person closed as executed, in what both validators show now. Otherwise the
    records stay as they are and a person looks."""
    owner, pool = record["wallet"], record["destination"]
    validator = record["order_args"]["new_operator"]
    replaced = REPLACES_INTENT.match(str(record.get("intent")))
    if record.get("state") != "settled" or not replaced:
        raise lib.OpsError(
            f"operation {record.get('id')} is not a settled change of operator of this command; "
            "the seat's records were not changed"
        )
    result = {
        "id": record["id"],
        "name": record["name"],
        "pool": pool,
        "owner": owner,
        "previous": replaced.group(1),
        "validator": validator,
        "request_hash": record.get("request_hash"),
        "message_hash": (record.get("result") or {}).get("message_hash"),
    }
    with lib.wallet_records_lock(ceremony):
        seen = (record.get("observed") or {}).get("roles")
        if seen != [owner, validator]:
            seen = list(pool_roles_both(operations, pool))
        if seen != [owner, validator]:
            raise lib.OpsError(
                f"{pool}'s roles are {seen}, not the owner {owner} and the planned operator "
                f"{validator}: the seat's records were not changed; a person looks at it"
            )
        append_result_once(ceremony / VALIDATOR_CHANGES_FILE, result)
    return result


def offline_change_validator(args: argparse.Namespace, operations: ops.Operations) -> dict:
    """change-validator for a seat whose owner signs on an offline machine: the same
    operation id and conditions, as a change-operator order of the owner's own
    tool. The pool's record of its operator, which only derives its address, is
    never changed; the change enters the seat's records when the pool shows it."""
    name, ceremony = args.name, Path(args.ceremony)
    op_id = offline_operation_id(args.id)
    waiting = (
        None if args.dry_run else offline_look(args, operations, name, "change-validator", op_id)
    )
    pool, owner = offline_seat_pool(ceremony, name)
    validator = check_raw_address(args.to)
    if not validator.startswith("-1:"):
        raise lib.OpsError(
            f"{validator} is not a masterchain wallet; the pool stakes only from one"
        )
    if validator in (pool, owner):
        raise lib.OpsError(f"{validator} is the pool or its owner, not a validator wallet")
    existing = operations.journal.record(op_id)
    offline_new_or_known(args, existing, "a change")
    planned = (existing or {}).get("order_args") or {}
    if existing is not None and planned.get("new_operator") != validator:
        raise lib.OpsError(
            f"operation {args.id} names {planned.get('new_operator')}, not {validator}"
        )
    order_args = {"pool": name, "new_operator": validator}
    offline_same_plan(operations.journal, op_id, order_args)
    if waiting is not None:
        raise waiting

    def prerequisites() -> None:
        operations.check_network()
        owner_role_check(operations, args.tos_root, pool, owner)
        election = operations.both(lambda node: Chain(node.url, node.rpc).active_election())
        if election:
            raise lib.OpsError(
                f"election {election} is open: the election task stakes through this pool; "
                "change the validator between elections"
            )
        if pool_roles_both(operations, pool)[1] == validator:
            raise lib.OpsError(f"{validator} already holds {name}'s validator role")
        needed = owner_orders.CHANGE_ATTACH_NANOTOS + ops.FEE_ALLOWANCE_NANOTOS // 10
        if operations.balance(owner) < needed:
            raise lib.OpsError("the owner wallet cannot pay for the change message")

    if args.dry_run:
        print(f"dry run: {op_id}: {pool}'s validator role to {validator}; nothing prepared or sent")
        prerequisites()
        return {"dry_run": True}
    # The wallet this change replaces is part of the plan, as read when it is made.
    intent = existing.get("intent") if existing else None
    if intent is None:
        intent = f"replaces {pool_roles_both(operations, pool)[1]}"
    record = offline_owner_order(
        args,
        operations,
        name,
        "change-validator",
        op_id,
        "change-operator",
        order_args,
        pool,
        prerequisites,
        intent=intent,
    )
    result = record_operator_change(ceremony, operations, record)
    print(json.dumps(result, indent=2))
    return result


def return_group(record: dict) -> list[str] | None:
    """The seats whose principals go back together with this return, as its record
    keeps them: in `group` when a key held here signs it, in the plan's intent when
    the owner's tool does."""
    if "group" in record:
        return record["group"]
    kept = RETURN_INTENT.match(str(record.get("intent")))
    return kept.group(1).split(",") if kept else None


def offline_failed_return(journal: ops.Journal, name: str) -> None:
    """Refuse while a return of NAME's principal that the owner's tool reported as
    failed has no later attempt: the wallet used that request, and only a person
    starts another one."""
    n = 1
    while True:
        step = f"return-{name}-{n}"
        record = journal.record(journal.newest(step))
        if record is None:
            return
        if record.get("signer") == ops.OFFLINE_SIGNER and record.get("state") == "failed":
            raise lib.OpsError(
                f"{record['id']} failed and the wallet used its request: no other return is "
                f"planned by itself. A person starts another attempt with `retry --step {step} "
                "--reason TEXT`; if its amount no longer fits what the pool lacks, that attempt "
                "is given up with owner-abandon and this command is run again"
            )
        n += 1


class ReturnStanding(NamedTuple):
    """Whether the return-principal command of a seat with an offline owner, run
    now, would go on to prepare a request, and what it would return."""

    op_id: str | None
    existing: dict | None
    pool: str | None
    value: int
    group: list[str]
    # Why the command refuses, and whether it does so from its records alone,
    # before anything of the chain is read.
    refusal: lib.OpsError | None
    from_records: bool
    # Why the owner's orders would not go on to prepare a request for it now.
    held_back: str | None

    @property
    def proceeds(self) -> bool:
        return self.refusal is None and self.held_back is None and self.value > 0


def offline_return_standing(
    args: argparse.Namespace,
    operations: ops.Operations,
    name: str,
    given: list[str] | None,
    in_run: bool = False,
) -> ReturnStanding:
    """The one answer to "would NAME's return-principal go on now, and if not, why",
    for a seat with an offline owner. The command acts on it; whoever asks about
    the seat for another seat's group only reads it (can_return_its_principal).

    It reads the journal, the request directories and the chain, under the journal
    lock, and changes nothing: it asks the owner's tool for nothing. What cannot be
    known without the tool, such as what became of a request that is out, is
    answered as "not now" (`held_back`). `given` is the group named with the
    question: an open return answers only for its own. `in_run` is the check of
    the command's own run, which holds the lock and knows what it is about to
    prepare or send: `held_back` is not asked there.

    Not part of it: whether the whole group can stand and whether the next
    election leaves the time (joined_seat_may_be_funded). The command checks that
    for its own group; whoever asks for another seat's group is that check."""
    ceremony, journal = Path(args.ceremony), operations.journal
    op_id = existing = pool = None
    value, group, from_records = 0, sorted({name, *(given or [])}), True

    def answer(refusal=None, held_back=None) -> ReturnStanding:
        return ReturnStanding(op_id, existing, pool, value, group, refusal, from_records, held_back)

    try:
        with journal.reading(name):
            offline_failed_return(journal, name)
            op_id, existing = next_return(journal, name)
            pool, owner, _ = recorded_staking(ceremony, name, args.tos_root)
            pools = read_pools(ceremony)
            unknown = [n for n in group if n not in pools]
            if unknown:
                raise lib.OpsError(
                    f"{ceremony / POOLS_FILE} records no pool for {', '.join(unknown)}"
                )
            if onboarding_state(args, operations, name, "principal") != "settled":
                raise lib.OpsError(f"{name} never had its first principal: onboard sends it")
            if existing is not None:
                value, kept = existing.get("value") or 0, return_group(existing)
                if existing.get("signer") != ops.OFFLINE_SIGNER or kept is None or not value:
                    value = 0
                    raise lib.OpsError(
                        f"{existing['id']} is open and is not a return of {name}'s offline "
                        "owner; reconcile it by hand"
                    )
                if given and group != kept:
                    raise lib.OpsError(
                        f"{existing['id']} is open with the group {', '.join(kept)}: finish "
                        "it, or give it up if no request of it can run any more (owner-abandon)"
                    )
                group = kept
            from_records = False
            if existing is None:
                value = principal_missing(args, operations, name, pool)
                if not value:
                    return answer()
            pool_to_refill(args, operations, name)
            same_gap(args, operations, name, pool, value, "owner-abandon")
            owner_keeps(operations, owner, value + reserved_second_unit(args, operations, name))
            # The plan the command would run with must be the one that is journaled.
            orders = owner_orders.OwnerOrders(ceremony)
            plan = return_order(op_id, name, pool, value, group).plan(seat_owner(ceremony, name))
            orders.planned_as(op_id, plan)
            if in_run:
                return answer()
            return answer(held_back=orders.standing(op_id, owner))
    except lib.OpsError as exc:
        return answer(refusal=exc)


def offline_return_principal(args: argparse.Namespace, operations: ops.Operations) -> dict:
    """return-principal for a seat whose owner signs on an offline machine: the same
    operation names, amount and conditions, as a deposit order of the owner's own
    tool. The amount is what the pool lacked when the return was planned and never
    changes under its name: when the pool lacks another amount by the time the
    signed order is here, nothing is sent, the request is left to expire, the plan
    is given up (owner-abandon) and the next run plans the next return.

    After its look the command goes by offline_return_standing: a refusal from the
    records ends it, a look that waits ends it waiting, and every other condition is
    the check of its run, before a request is prepared and before one is sent."""
    name = args.name
    journal = operations.journal
    op_id, existing = next_return(journal, name)
    waiting = None
    if not args.dry_run:
        waiting = offline_look(args, operations, name, "return-principal", op_id)
        looked = journal.record(journal.newest(op_id))
        if existing is not None and ops.state_of(looked) == "settled":
            # The look found the open return done: report it, as the run that sent
            # it would have.
            pool, _ = offline_seat_pool(Path(args.ceremony), name)
            return offline_return_report(operations, name, pool, looked)
    standing = offline_return_standing(args, operations, name, args.group, in_run=True)
    if standing.refusal is not None and standing.from_records:
        raise standing.refusal
    if waiting is not None:
        raise waiting
    if standing.refusal is not None and not standing.value:
        # Not even the amount could be read: there is nothing to plan a return of.
        raise standing.refusal
    if not standing.value:
        print(f"{name}: the pool and the Elector hold its principal; nothing to return")
        return {"name": name, "pool": standing.pool, "nanotos": 0}
    op_id, pool, value, group = standing.op_id, standing.pool, standing.value, standing.group

    def prerequisites(signing: bool | None = None) -> None:
        # Before the plan exists the wider margin of a first check holds; before a
        # request is prepared for an existing plan, and before the signed order is
        # sent, that of the last check before the money moves.
        if signing is None:
            signing = journal.record(journal.newest(op_id)) is not None
        now = offline_return_standing(args, operations, name, group, in_run=True)
        if now.refusal is not None:
            raise now.refusal
        if (now.op_id, now.group) != (op_id, group):
            raise lib.OpsError(
                f"{op_id} is no longer the return that {name} would make now; run this "
                "command again"
            )
        if signing:
            # A payout of the Elector on its way to the pool is in neither: let it arrive.
            operations.wait_blocks(PAYOUT_ARRIVAL_BLOCKS)
        joined_seat_may_be_funded(args, operations, pool, signing=signing, returning=group)
        same_gap(args, operations, name, pool, value, "owner-abandon")  # the reads take a while

    if args.dry_run:
        prerequisites(signing=False)
        print(f"dry run: {op_id}: {value / NANO:.9f} TOS back to {pool}; nothing prepared or sent")
        return {"dry_run": True}
    record = return_order(op_id, name, pool, value, group).run(
        args, operations, "return-principal", prerequisites
    )
    return offline_return_report(operations, name, pool, record)


def offline_return_report(operations: ops.Operations, name: str, pool: str, record: dict) -> dict:
    """What a settled return of an offline owner's principal put back, printed."""
    line = record.get("result") or {}
    credited = line.get("credited_nanotos")
    result = {
        "id": record["id"],
        "name": name,
        "pool": pool,
        "nanotos": record["value"],
        "credited_nanotos": int(credited) if isinstance(credited, str) else None,
        "request_hash": record.get("request_hash"),
        "message_hash": line.get("message_hash"),
        "pool_nanotos": operations.balance(pool),
    }
    print(json.dumps(result, indent=2))
    return result


# ---------------------------------------------------------------- owner-funded top-ups


def owner_keeps(operations: ops.Operations, owner: str, value: int) -> None:
    """The owner must pay `value` and this transfer's own fee, and keep one withdrawal
    message and its fee: it is the only wallet that can take principal and rewards
    out of its pool."""
    balance = operations.balance(owner)
    transfer_fee = ops.FEE_ALLOWANCE_NANOTOS // 10
    if balance < value + transfer_fee + OWNER_MESSAGE_NANOTOS + ops.FEE_ALLOWANCE_NANOTOS // 10:
        raise lib.OpsError(
            f"the pool owner {owner} holds {balance / NANO:.9f} TOS: it cannot pay "
            f"{value / NANO:.9f} TOS and keep a withdrawal message and its fee; withdraw "
            "rewards from the pool first"
        )


def operator_wallet_state(operations: ops.Operations, operator: str) -> str:
    """The state of a top-up's destination, as both validators report it: "active"
    (a wallet v3) or "uninitialized" (not deployed yet: no code and no data, so a
    non-bounceable credit stays there until the wallet activates itself from it).
    A frozen account cannot use the money and any other answer is not understood:
    both are refused, with the state found."""

    def read(node):
        info = node.account(operator)
        return info["state"], bool(info.get("code") or info.get("data"))

    state, has_code = operations.both(read)
    if state == "active":
        if operations.identity(operator) is None:
            raise lib.OpsError(
                f"the operator wallet {operator} is active but holds no wallet code and data"
            )
        return state
    if state == "uninitialized":
        if has_code:
            raise lib.OpsError(
                f"the operator wallet {operator} is reported uninitialized with code or data"
            )
        return state
    raise lib.OpsError(
        f"the operator wallet {operator} is {state}, neither active nor uninitialized "
        "(not deployed yet); no top-up"
    )


NOT_DEPLOYED_NOTE = (
    "the operator wallet is not deployed yet (uninitialized): it keeps this credit "
    "and activates itself from it (onboard --moved on its host)"
)


def top_up(args: argparse.Namespace, operations: ops.Operations, global_id: int) -> dict:
    """Fee money for NAME's operator wallet from its pool owner, as operation --id."""
    name = args.name
    ceremony = Path(args.ceremony)
    owner_operation(ceremony, name, "top-up")
    if seat_owner_kind(ceremony, name) == ops.OWNER_KIND_OFFLINE:
        # An offline owner signs nothing for fee money: the fee wallet pays it.
        return fee_wallet_top_up(args, operations, global_id)
    pool_record = read_pools(ceremony).get(name)
    if not pool_record or not all(pool_record.get(k) for k in ("pool", "owner", "operator")):
        raise lib.OpsError(f"{ceremony / POOLS_FILE} records no pool for {name}")
    owner = seat_owner(ceremony, name).address
    if pool_record["owner"] != owner:
        raise lib.OpsError(f"the pool's recorded owner {pool_record['owner']} is not {owner}")
    operator = role_holder(operations, pool_record["pool"])
    if operator == owner:
        raise lib.OpsError(
            f"{name}'s validator role is held by its owner (a vacancy); nothing to top up"
        )
    if not ops.SAFE_ID.match(args.id or ""):
        raise lib.OpsError(f"not an operation id: {args.id!r}")
    value = parse_tos(str(args.amount), "--amount")
    if value <= 0:
        raise lib.OpsError(f"--amount must be positive: {args.amount!r}")
    existing = operations.journal.record(args.id)
    if args.new and existing is not None:
        raise lib.OpsError(f"operation {args.id} exists; --new needs a new id")
    if not args.new and existing is None:
        raise lib.OpsError(f"no operation {args.id}; create a top-up with --new")

    checked = {}

    def prerequisites() -> None:
        operations.check_network()
        checked["state"] = operator_wallet_state(operations, operator)
        owner_keeps(operations, owner, value)

    if args.dry_run:
        prerequisites()
        print(
            f"dry run: {args.id}: {value / NANO:.9f} TOS from {owner} to {operator}; nothing signed"
        )
        if checked["state"] == "active":
            return {"dry_run": True}
        print(f"dry run: {args.id}: {NOT_DEPLOYED_NOTE}")
        return {"dry_run": True, "operator_state": checked["state"], "note": NOT_DEPLOYED_NOTE}
    record = owner_transfer(
        args,
        operations,
        global_id,
        name,
        args.id,
        "owner-fund",
        operator,
        value,
        None,
        prerequisites,
        {"label": f"top-up-{name}", "purpose": "operator fee money"},
        bounce=False,
    )
    result = {
        "id": args.id,
        "name": name,
        "owner": owner,
        "operator": operator,
        "nanotos": value,
        "owner_tx": record["evidence"]["wallet_tx"],
        "operator_tx": record["evidence"]["destination_tx"],
    }
    # As checked before signing; a rerun of a settled id checks and signs nothing
    # and reports the state the wallet has now. An active wallet adds nothing.
    state = checked.get("state") or operations.state(operator)
    if state != "active":
        result["operator_state"] = state
    if state == "uninitialized":
        result["note"] = NOT_DEPLOYED_NOTE
    print(json.dumps(result, indent=2))
    return result


PURPOSE = re.compile(r"[a-z0-9][a-z0-9 ._-]{0,79}")
# An operation id that may be looked up in the journal as a step of its own.
OWNER_FUND_ID = re.compile(r"^(?!.*\.attempt-)(?!.*\.\.)[a-z0-9][a-z0-9._-]{0,80}$")


def owner_fund_destination(ceremony: Path, to: str) -> str:
    """A workchain-0 destination for an owner's transfer, never a pool, a pool
    owner, the blackhole or the Elector."""
    destination = lib.check_raw_address(to)
    refused = {ops.BLACKHOLE: "the blackhole", ELECTOR: "the Elector"}
    for name, record in read_pools(ceremony).items():
        for role in ("pool", "owner"):
            if record.get(role):
                refused[record[role]] = f"{name}'s {role}"
    if destination in refused:
        raise lib.OpsError(f"{destination} is {refused[destination]}, not a destination")
    if not destination.startswith("0:"):
        raise lib.OpsError(f"{destination} is not a workchain-0 address")
    return destination


def bootstrap_still_funds(operations: ops.Operations, destination: str) -> None:
    """Nothing goes to the bootstrap wallet once it funds no more: it would be stuck."""
    if destination != ops.BOOTSTRAP_WALLET:
        return
    retired = operations.bootstrap_retired(destination) or next(
        (
            record["id"]
            for record in operations.journal.for_wallet(destination)
            if record.get("kind") == "sweep" and ops.state_of(record) in ("signed", "broadcast")
        ),
        None,
    )
    if retired or operations.state(destination) != "active":
        raise lib.OpsError(
            f"the bootstrap wallet funds nothing any more ({retired or 'not active'}): "
            "no transfer to it"
        )


def owner_fund(args: argparse.Namespace, operations: ops.Operations, global_id: int) -> dict:
    """TOS from NAME's pool owner to a named workchain-0 address, or back to the
    bootstrap wallet for the next seats, as operation --id."""
    name = args.name
    ceremony = Path(args.ceremony)
    # Before any condition of the command: what became of this transfer's open
    # request, for a seat whose owner signs on an offline machine.
    looked = [args.id] if isinstance(args.id, str) and OWNER_FUND_ID.match(args.id) else []
    waiting = None
    try:
        owner_kind = offline_owner_look(args, operations, name, "owner-fund", looked)
    except owner_orders.OwnerWaiting as exc:
        # Reported only after the command was compared with what is out: a person
        # who typed another amount or recipient is told so, not handed the request.
        owner_kind, waiting = ops.OWNER_KIND_OFFLINE, exc
    if owner_kind == ops.OWNER_KIND_OFFLINE:
        return offline_owner_fund(args, operations, global_id, waiting)
    if getattr(args, "to_wallet", None) or getattr(args, "to_fee_wallet", False) or not args.to:
        raise lib.OpsError(
            f"{name}'s owner key is held on this machine: its owner-fund takes --to ADDRESS, "
            "and neither --to-wallet nor --to-fee-wallet"
        )
    pool_record = read_pools(ceremony).get(name)
    if not pool_record or not pool_record.get("pool"):
        raise lib.OpsError(f"{ceremony / POOLS_FILE} records no pool for {name}")
    owner = seat_owner(ceremony, name).address
    if pool_record["owner"] != owner:
        raise lib.OpsError(f"the pool's recorded owner {pool_record['owner']} is not {owner}")
    if not ops.SAFE_ID.match(args.id or ""):
        raise lib.OpsError(f"not an operation id: {args.id!r}")
    purpose = str(args.purpose or "")
    if not PURPOSE.fullmatch(purpose):
        raise lib.OpsError(
            f"--purpose must be a short lower-case label (a-z 0-9 space . _ -): {purpose!r}"
        )
    destination = lib.check_raw_address(args.to)
    if destination != ops.BOOTSTRAP_WALLET:
        destination = owner_fund_destination(ceremony, args.to)
    if destination == owner:
        raise lib.OpsError(f"{destination} is the owner itself")
    value = parse_tos(str(args.amount), "--amount")
    if value <= 0:
        raise lib.OpsError(f"--amount must be positive: {args.amount!r}")
    existing = operations.journal.record(args.id)
    if args.new and existing is not None:
        raise lib.OpsError(f"operation {args.id} exists; --new needs a new id")
    if not args.new and existing is None:
        raise lib.OpsError(f"no operation {args.id}; create a transfer with --new")
    if existing is not None and (
        existing.get("kind") != "owner-fund"
        or existing.get("wallet") != owner
        or existing.get("destination") != destination
        or existing.get("value") != value
        or existing.get("purpose") != purpose
    ):
        raise lib.OpsError(
            f"operation {args.id} is another transfer ({existing.get('kind')} of "
            f"{existing.get('value')} to {existing.get('destination')}, {existing.get('purpose')!r})"
        )

    def prerequisites() -> None:
        operations.check_network()
        bootstrap_still_funds(operations, destination)
        owner_keeps(operations, owner, value + reserved_second_unit(args, operations, name))

    if args.dry_run:
        prerequisites()
        print(
            f"dry run: {args.id}: {value / NANO:.9f} TOS from {owner} to {destination} "
            f"({purpose}); nothing signed"
        )
        return {"dry_run": True}
    if existing is None:
        # Refuse before the record exists: a plan refused after begin() stays open
        # and fences the owner's other operations until it is abandoned.
        with operations.journal.lock(owner):
            operations.gate(owner, args.id)
        prerequisites()
    record = owner_transfer(
        args,
        operations,
        global_id,
        name,
        args.id,
        "owner-fund",
        destination,
        value,
        None,
        prerequisites,
        {"label": f"owner-fund-{name}", "purpose": purpose},
        bounce=False,
    )
    result = {
        "id": args.id,
        "name": name,
        "owner": owner,
        "destination": destination,
        "purpose": purpose,
        "nanotos": value,
        "owner_tx": record["evidence"]["wallet_tx"],
        "destination_tx": record["evidence"]["destination_tx"],
    }
    print(json.dumps(result, indent=2))
    return result


# ---------------------------------------------------------------- the fee wallet

# The wallet that pays the operators' fee money for seats with an offline owner: a
# wallet v3 in the masterchain whose key is held here, as the bootstrap wallet's
# is. It is no owner and never holds principal: an offline owner adds to it with
# owner-fund --to-fee-wallet, never above elections.fee_wallet_max_tos, and it pays
# only top-ups, to the wallet holding a pool's validator role.
FEE_WALLET_LABEL = ops.FEE_WALLET_LABEL
FEE_WALLET_SUBWALLET = 0x46454557
FEE_WALLET_FUND_STEP = "fund-fee-wallet"
FEE_WALLET_ACTIVATE_STEP = "activate-fee-wallet"


def fee_wallet_paths(ceremony: Path) -> dict[str, Path]:
    return ops.fee_wallet_files(ceremony)


# The name the fee wallet's key has until its address is recorded.
FEE_WALLET_KEY_BEING_MADE = "fee-wallet.pk.new"


def place_file(path: Path, data: bytes, mode: int) -> None:
    """Put `data` at `path` whole or not at all, replacing what is there: written
    beside it, synced, renamed, and the directory synced."""
    beside = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    if os.path.lexists(beside):
        beside.unlink()
    lib.write_new(beside, data, mode)
    os.replace(beside, path)
    sync_directory(path.parent)


def sync_directory(directory: Path) -> None:
    fd = os.open(directory, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def derive_fee_wallet(
    args: argparse.Namespace, global_id: int, key: bytes | None, run
) -> tuple[bytes, bytes, bytes]:
    """The key, the address file and the self-deploy message new-wallet-v3.fif
    gives for `key`, or for a key it makes when there is none; made in a directory
    of its own, nothing of it in the ceremony."""
    smartcont = Path(args.tos_root) / "crypto" / "smartcont"
    with tempfile.TemporaryDirectory(prefix="fee-wallet-") as work:
        work_dir = Path(work)
        (work_dir / "gid.fif").write_text(f"{global_id} constant tos-global-id\n")
        if key is not None:
            lib.write_new(work_dir / "fee.pk", key, 0o600)
        result = run(
            [
                args.fift,
                "-I",
                f"{Path(args.tos_root) / 'crypto' / 'fift' / 'lib'}:{smartcont}",
                "-L",
                "gid.fif",
                "-s",
                str(smartcont / "new-wallet-v3.fif"),
                "-1",
                str(FEE_WALLET_SUBWALLET),
                "fee",
            ],
            cwd=work_dir,
            capture_output=True,
            text=True,
            timeout=60,
        )
        made = [work_dir / f for f in ("fee.pk", "fee.addr", "fee-query.boc")]
        if result.returncode != 0 or not all(p.is_file() for p in made):
            raise lib.OpsError(f"fee wallet: {(result.stdout + result.stderr)[-600:]}")
        if key is not None and made[0].read_bytes() != key:
            raise lib.OpsError("fee wallet: the wallet generator changed the key it was given")
        return made[0].read_bytes(), made[1].read_bytes(), made[2].read_bytes()


def ensure_fee_wallet(
    args: argparse.Namespace, global_id: int, create: bool = False, run=subprocess.run
) -> str:
    """The fee wallet's address, derived from its key on every call and compared
    with the recorded one; nobody ever types it. With `create` the wallet is made
    once with new-wallet-v3.fif, under the records lock: a second run finds it and
    makes nothing.

    The order of making it is what keeps a key from ever being usable before its
    address is known to the journal, which holds every payment into a recorded
    address to the cap: the key is kept under another name (FEE_WALLET_KEY_BEING_MADE,
    in the ceremony's private secret/, 0600) until the self-deploy message, the
    address file and the record in wallets.json under FEE_WALLET_LABEL are written,
    and gets its name last. A run stopped before the address was recorded is
    started over with a new key: the old one never had an address anyone knew. A
    run stopped after it is finished from the key that waits, which must derive
    the recorded address.

    Refused: before genesis (the ceremony then holds only what precedes the
    manifest); a recorded address with no key to sign for it; a key that waits
    and does not derive the recorded address; a key under its final name without
    its recorded address (no run of this function leaves that); a key that does
    not derive what is recorded; an address outside the masterchain, one that a
    seat records as its pool, owner or operator, and one an earlier epoch used."""
    ceremony = Path(args.ceremony)
    if not (ceremony / "genesis.json").is_file():
        raise lib.OpsError(f"{ceremony} has no genesis.json: the fee wallet is made after genesis")
    with lib.wallet_records_lock(ceremony):
        paths = fee_wallet_paths(ceremony)
        waiting = paths["key"].with_name(FEE_WALLET_KEY_BEING_MADE)
        recorded = recorded_wallets(ceremony).get(FEE_WALLET_LABEL)
        files = dict(paths, waiting=waiting)
        found = sorted(key for key, file in files.items() if os.path.lexists(file))
        if any(files[key].is_symlink() or not files[key].is_file() for key in found):
            raise lib.OpsError(f"a file of the fee wallet in {ceremony} is not a regular file")
        published = "addr" in found or recorded is not None
        if "key" in found:
            if "addr" not in found or recorded is None:
                raise lib.OpsError(
                    f"{paths['key']} is here, but the fee wallet's address file is "
                    f"{'here' if 'addr' in found else 'missing'} and {lib.WALLETS_FILE} records "
                    f"{recorded}: a key is given this name only after both were written, so "
                    "this one was put here by hand. Nothing is paid from it or into it; "
                    "restore its address file and its record, or take the key away"
                )
            source = paths["key"]
        elif published:
            if "waiting" not in found:
                raise lib.OpsError(
                    f"the fee wallet is recorded ({recorded}, address file "
                    f"{'here' if 'addr' in found else 'missing'}) but its key {paths['key']} "
                    "is missing: nothing can be signed for it, and no second fee wallet is made"
                )
            source = waiting
        elif not create:
            raise lib.OpsError(
                "there is no fee wallet yet: make it with `fee-wallet`, or with a first "
                "`owner-fund --to-fee-wallet`"
            )
        else:
            # Nothing of an address was recorded: a key that waits never had one
            # anyone knew, and is replaced.
            source = None
        key, addr, init = derive_fee_wallet(
            args, global_id, None if source is None else source.read_bytes(), run
        )
        if len(addr) != 36:
            raise lib.OpsError("fee wallet: the wallet generator wrote no 36-byte address")
        address = f"{int.from_bytes(addr[32:], 'big', signed=True)}:{addr[:32].hex()}"
        if not address.startswith("-1:"):
            raise lib.OpsError(f"the fee wallet {address} is not in the masterchain")
        if "addr" in found and paths["addr"].read_bytes() != addr:
            raise lib.OpsError(
                f"{source} does not derive the recorded fee wallet "
                f"{address_from_file(paths['addr'])}; nothing was changed"
            )
        if recorded is not None and lib.wallet_identity(address) != recorded:
            raise lib.OpsError(
                f"{lib.WALLETS_FILE} records the fee wallet as {recorded}, not {address}, which "
                f"{source} derives; nothing was changed"
            )
        others = {
            identity: label
            for label, identity in recorded_wallets(ceremony).items()
            if label != FEE_WALLET_LABEL
        }
        for seat, entry in read_pools(ceremony).items():
            for role in ("pool", "owner", "operator"):
                if entry.get(role):
                    others[lib.wallet_identity(entry[role])] = f"{seat}'s {role}"
        if lib.wallet_identity(address) in others:
            raise lib.OpsError(
                f"the fee wallet {address} is {others[lib.wallet_identity(address)]}: it is "
                "a wallet of its own"
            )
        previous = previous_wallets(args) if getattr(args, "previous_ceremony", None) else []
        fresh = wallets_recordable(ceremony, {FEE_WALLET_LABEL: address}, previous)
        if source == paths["key"] and "init" in found and paths["init"].read_bytes() != init:
            raise lib.OpsError(f"{paths['init']} is not the self-deploy message of {paths['key']}")
        if source is None:
            lib.private_dir(ceremony / "secret")
            place_file(waiting, key, 0o600)
            ops.crash_point(FEE_WALLET_LABEL, "key")
        ops.crash_point(FEE_WALLET_LABEL, "derived")
        # The public part first: the address is recorded before the key has its name.
        paths["addr"].parent.mkdir(mode=0o755, exist_ok=True)
        if "init" not in found or paths["init"].read_bytes() != init:
            place_file(paths["init"], init, 0o644)
        if "addr" not in found:
            place_file(paths["addr"], addr, 0o644)
        ops.crash_point(FEE_WALLET_LABEL, "address")
        lib.record_wallets(ceremony, fresh)
        sync_directory(ceremony)
        ops.crash_point(FEE_WALLET_LABEL, "record")
        if source != paths["key"]:
            os.rename(waiting, paths["key"])
            sync_directory(paths["key"].parent)
        ops.crash_point(FEE_WALLET_LABEL, "renamed")
    return address


def fee_wallet_cap(args: argparse.Namespace) -> int:
    """The most the fee wallet may ever hold, in nanotos (ops.fee_wallet_cap)."""
    return ops.fee_wallet_cap(getattr(args, "profile", None) or lib.PROFILE_PATH)


def fee_wallet_within_cap(operations: ops.Operations, fee: str, value: int, op_id: str) -> None:
    """The cap for an order the owner's tool signs: asked under the journal lock when
    the order is planned, before its request is prepared and again before the
    signed order is sent. A message signed here is held to the same cap where it
    is signed (ops.fee_wallet_guard)."""
    operations.fee_wallet_room(fee, value, op_id)


def fee_wallet_is_active(operations: ops.Operations, ceremony: Path, fee: str) -> None:
    """Refuse unless both validators read the fee wallet as an active wallet v3 with
    the code, the key and the subwallet of the key held here."""
    init = decode_init_message(fee_wallet_paths(ceremony)["init"].read_bytes())
    found = operations.wallet_data(fee)
    if found is None:
        raise lib.OpsError(
            f"the fee wallet {fee} is not active yet: give it its first money and activate "
            "it with `fee-wallet --activate --amount TOS`"
        )
    if list(found) != [init["code_hash"], init["public_key"], init["subwallet"]]:
        raise lib.OpsError(
            f"the account {fee} is not the wallet of the fee wallet's key held here: {found}"
        )


def fee_wallet(args: argparse.Namespace, operations: ops.Operations, global_id: int) -> dict:
    """fee-wallet: make the fee wallet once and show it. With --activate also its
    first money, from the bootstrap wallet (fund-fee-wallet, within the cap), and
    its activation (activate-fee-wallet): it has no code yet, so an offline owner's
    transfer, which pays a typed address only when it is active, cannot be its
    first payment. A second run sends nothing."""
    ceremony = Path(args.ceremony)
    activate = bool(getattr(args, "activate", False))
    # Before a key or a file is made: everything this command can refuse for what
    # it was given. A fee wallet without a cap is one nothing may be paid into.
    cap = fee_wallet_cap(args)
    value = 0
    if activate:
        if not args.amount:
            raise lib.OpsError("fee-wallet --activate needs --amount TOS, its first money")
        value = parse_tos(str(args.amount), "--amount")
        if value <= 0 or value > cap:
            raise lib.OpsError(
                f"--amount {args.amount!r} is not a positive amount within the fee wallet's cap "
                f"of {cap} nanotos (elections.fee_wallet_max_tos)"
            )
    elif getattr(args, "amount", None):
        raise lib.OpsError("fee-wallet takes --amount only with --activate")
    fee = ensure_fee_wallet(args, global_id, create=True)
    if activate:
        first = operations.journal.record(operations.journal.newest(FEE_WALLET_FUND_STEP))

        def settled(step: str) -> bool:
            journal = operations.journal
            return ops.state_of(journal.record(journal.newest(step))) == "settled"

        def require(step: str) -> None:
            if not settled(step):
                raise lib.OpsError(f"operation {step} is not settled")

        if first is not None and first.get("value") != value:
            raise lib.OpsError(
                f"operation {first['id']} is the fee wallet's first money as planned, "
                f"{first.get('value')} nanotos, not {value}: run this command again with that "
                "amount; more is added by an offline owner with `owner-fund --to-fee-wallet`"
            )
        if not settled(FEE_WALLET_FUND_STEP):
            # The cap is asked where the bootstrap wallet's message is signed.
            fund(
                argparse.Namespace(
                    ceremony=args.ceremony,
                    tos_root=args.tos_root,
                    fift=args.fift,
                    to=fee,
                    amount=nanotos_text(value),
                    label=FEE_WALLET_LABEL,
                    op_id=FEE_WALLET_FUND_STEP,
                    dry_run=False,
                ),
                operations,
                global_id,
            )
        init_boc = fee_wallet_paths(ceremony)["init"].read_bytes()
        init = decode_init_message(init_boc)
        operations.run(
            FEE_WALLET_ACTIVATE_STEP,
            {
                "kind": "activate-owner",
                "wallet": fee,
                "destination": fee,
                "value": 0,
                "bounce": False,
                "body_hash": None,
                "state_init_hash": init["init_hash"],
                "code_hash": init["code_hash"],
                "public_key": init["public_key"],
                "subwallet": init["subwallet"],
            },
            lambda seqno: init_boc,
            lambda decoded: None,
            lambda: require(FEE_WALLET_FUND_STEP),
        )
    result = {
        "fee_wallet": fee,
        "state": operations.state(fee),
        "nanotos": operations.balance(fee),
        "max_nanotos": cap,
    }
    print(json.dumps(result, indent=2))
    return result


def not_a_payee(ceremony: Path) -> dict[str, str]:
    """address -> what it is, for every address that neither an offline owner's
    transfer to a typed address nor the fee wallet ever pays: the blackhole, the
    Elector, and every recorded pool and pool owner, an owner that a roster has only
    reserved included."""
    refused = {ops.BLACKHOLE: "the blackhole", ELECTOR: "the Elector"}
    for address, (seat, what) in ops.offline_owner_payees(ceremony).items():
        refused[address] = f"{seat}'s {what}"
    for seat, record in read_pools(ceremony).items():
        for role in ("pool", "owner"):
            if record.get(role):
                refused[record[role]] = f"{seat}'s {role}"
    return refused


def fee_wallet_payee(ceremony: Path, operations: ops.Operations, name: str, fee: str) -> str:
    """The one address the fee wallet pays for seat NAME: the wallet that holds the
    validator role of the seat's recorded pool on chain now. No caller names a
    destination. Refused for a seat whose owner key is held here (its owner pays its
    fee money), while the owner holds the role (a vacancy), and when the holder is
    a pool, a pool owner, the blackhole, the Elector, the bootstrap wallet or the
    fee wallet itself."""
    record = read_pools(ceremony).get(name)
    if not record or not all(record.get(k) for k in ("pool", "owner", "operator")):
        raise lib.OpsError(f"{ceremony / POOLS_FILE} records no pool for {name}")
    if seat_owner_kind(ceremony, name) != ops.OWNER_KIND_OFFLINE:
        raise lib.OpsError(
            f"{name}'s owner key is held on this machine: its owner pays its fee money, the "
            "fee wallet does not"
        )
    seat = seat_owner(ceremony, name)
    if record["owner"] != seat.address:
        raise lib.OpsError(f"the pool's recorded owner {record['owner']} is not {seat.address}")
    operator = role_holder(operations, record["pool"])
    if operator == seat.address:
        raise lib.OpsError(
            f"{name}'s validator role is held by its owner (a vacancy); nothing to top up"
        )
    refused = dict(not_a_payee(ceremony))
    refused[ops.BOOTSTRAP_WALLET] = "the bootstrap wallet"
    refused[fee] = "the fee wallet itself"
    if operator in refused:
        raise lib.OpsError(
            f"{name}'s validator role is held by {operator}, which is {refused[operator]}: the "
            "fee wallet pays an operator wallet and nothing else"
        )
    return operator


def fee_wallet_top_up(args: argparse.Namespace, operations: ops.Operations, global_id: int) -> dict:
    """Fee money for the operator wallet of NAME, a seat with an offline owner, from
    the fee wallet, as operation --id of kind fund: a non-bounce transfer signed
    here with the fee wallet's key and settled like every funding. The same
    conditions as a top-up paid by an owner whose key is held here, with the fee
    wallet in the owner's place; checked, with the gate, before the record exists."""
    name = args.name
    ceremony = Path(args.ceremony)
    fee = ensure_fee_wallet(args, global_id)
    operator = fee_wallet_payee(ceremony, operations, name, fee)
    owner = seat_owner(ceremony, name).address
    if not ops.SAFE_ID.match(args.id or ""):
        raise lib.OpsError(f"not an operation id: {args.id!r}")
    value = parse_tos(str(args.amount), "--amount")
    if value <= 0:
        raise lib.OpsError(f"--amount must be positive: {args.amount!r}")
    existing = operations.journal.record(args.id)
    if args.new and existing is not None:
        raise lib.OpsError(f"operation {args.id} exists; --new needs a new id")
    if not args.new and existing is None:
        raise lib.OpsError(f"no operation {args.id}; create a top-up with --new")
    paths = fee_wallet_paths(ceremony)
    checked = {}

    def prerequisites() -> None:
        operations.check_network()
        checked.update(state=operator_wallet_state(operations, operator))
        fee_wallet_is_active(operations, ceremony, fee)
        balance = operations.balance(fee)
        if balance < value + ops.FEE_ALLOWANCE_NANOTOS:
            raise lib.OpsError(
                f"the fee wallet {fee} holds {balance / NANO:.9f} TOS: it cannot pay "
                f"{value / NANO:.9f} TOS and its fee; an offline owner adds to it with "
                "`owner-fund --to-fee-wallet`"
            )

    if args.dry_run:
        prerequisites()
        print(
            f"dry run: {args.id}: {value / NANO:.9f} TOS from {fee} to {operator}; nothing signed"
        )
        if checked["state"] == "active":
            return {"dry_run": True}
        print(f"dry run: {args.id}: {NOT_DEPLOYED_NOTE}")
        return {"dry_run": True, "operator_state": checked["state"], "note": NOT_DEPLOYED_NOTE}
    if existing is None:
        # Refuse before the record exists: a plan refused after it stays open and
        # keeps every other top-up from the fee wallet out until it is abandoned.
        with operations.journal.lock(fee):
            operations.gate(fee, args.id)
        prerequisites()

    def sign(seqno: int) -> bytes:
        # The payee is read again where the message is made: the key signs for
        # the holder of the validator role and for no other address.
        if fee_wallet_payee(ceremony, operations, name, fee) != operator:
            raise lib.OpsError(f"{name}'s validator role moved; nothing was signed")
        return sign_wallet_v3(
            args,
            global_id,
            paths["key"],
            paths["addr"].read_bytes(),
            operator,
            FEE_WALLET_SUBWALLET,
            seqno,
            nanotos_text(value),
            bounce=False,
        )

    def export(boc: bytes, seqno: int) -> None:
        sent = lib.private_dir(ceremony / "sent")
        stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
        lib.write_new(sent / f"{stamp}-fee-wallet-seq{seqno}-{args.id}.boc", boc, 0o600)

    params = {
        "kind": "fund",
        "wallet": fee,
        "destination": operator,
        "value": value,
        "bounce": False,
        "body_hash": EMPTY_BODY_HASH,
        "state_init_hash": None,
        "name": name,
        "subwallet": FEE_WALLET_SUBWALLET,
        "label": f"top-up-{name}",
        "purpose": "operator fee money",
    }
    record = operations.run(
        args.id, params, sign, lambda decoded: None, prerequisites, export=export
    )
    result = {
        "id": args.id,
        "name": name,
        "owner": owner,
        "fee_wallet": fee,
        "operator": operator,
        "nanotos": value,
        "fee_wallet_tx": record["evidence"]["wallet_tx"],
        "operator_tx": record["evidence"]["destination_tx"],
    }
    state = checked.get("state") or operations.state(operator)
    if state != "active":
        result["operator_state"] = state
    if state == "uninitialized":
        result["note"] = NOT_DEPLOYED_NOTE
    print(json.dumps(result, indent=2))
    return result


# ---------------------------------------------------------------- an offline owner's transfers


def offline_fund_recipient(
    args: argparse.Namespace, global_id: int, seat: SeatOwner, value: int
) -> tuple[str, dict, str | None]:
    """(destination, the order's arguments, the fee wallet or None) of an offline
    owner's transfer: exactly one of

    --to ADDRESS       an account of workchain 0 or of the masterchain, by its typed
                       address, which the owner's tool pays only when it proves it
                       active; never a recorded pool or pool owner, the blackhole,
                       the Elector, the owner itself or the fee wallet
    --to-wallet WALLET another wallet of the owner's kind, which need not be active
                       yet, by its public identity file: the owner wallet of the
                       seat that records WALLET, or a file given by its path
    --to-fee-wallet    the fee wallet, by the address its key derives

    The tool is given what is named here and nothing else: a typed address stays a
    typed address, also when the tool then refuses it as not active."""
    ceremony = Path(args.ceremony)
    to, wallet = getattr(args, "to", None), getattr(args, "to_wallet", None)
    fee_wallet_asked = bool(getattr(args, "to_fee_wallet", False))
    if sum((to is not None, wallet is not None, fee_wallet_asked)) != 1:
        raise lib.OpsError(
            "owner-fund names one recipient: --to ADDRESS, --to-wallet WALLET or --to-fee-wallet"
        )
    never = not_a_payee(ceremony)
    if fee_wallet_asked:
        # Before a key or a file is made: without its cap nothing is paid into it.
        fee_wallet_cap(args)
        fee = ensure_fee_wallet(args, global_id, create=not args.dry_run)
        return fee, {"to": fee, "amount_nanotos": value}, fee
    if to is not None:
        destination = lib.check_raw_address(to)
        if not re.match(r"^(0|-1):", destination):
            raise lib.OpsError(f"{destination} is neither a workchain-0 nor a masterchain address")
        if destination == seat.address:
            raise lib.OpsError(f"{destination} is the owner itself")
        if destination in never:
            hint = (
                "; another owner's wallet is paid by its identity, with --to-wallet"
                if never[destination].endswith("'s owner")
                else ""
            )
            raise lib.OpsError(f"{destination} is {never[destination]}, not a destination{hint}")
        fee = recorded_wallets(ceremony).get(FEE_WALLET_LABEL)
        if fee is not None and lib.wallet_identity(destination) == fee:
            raise lib.OpsError(
                f"{destination} is the fee wallet: its address is never typed, name it with "
                "--to-fee-wallet"
            )
        return destination, {"to": destination, "amount_nanotos": value}, None
    if SAFE_NAME.match(wallet):
        # A registered owner wallet: the seat that records it, its files checked.
        target = offline_owner_seat(ceremony, wallet)
        if target.name == seat.name:
            raise lib.OpsError(f"{wallet} is {seat.name}'s own owner wallet")
        file = owner_wallet_paths(ceremony, wallet)["identity"]
    else:
        target, file = None, Path(wallet)
        if not file.is_absolute():
            raise lib.OpsError(
                f"--to-wallet takes the name of a recorded owner wallet or the absolute path "
                f"of a wallet's public identity file, not {wallet!r}"
            )
    try:
        identity = owner_public_bytes(file, "the recipient's identity file").decode("utf-8")
    except UnicodeDecodeError as exc:
        raise lib.OpsError(f"the recipient's identity file {file} is not UTF-8") from exc
    destination, birth = owner_orders.read_recipient_identity(identity)
    own = _public_json(
        owner_wallet_paths(ceremony, seat.wallet)["identity"], "the owner wallet identity"
    )
    if (birth["global_id"], birth["namespace"]) != (own.get("global_id"), own.get("namespace")):
        raise lib.OpsError(f"the recipient's identity file {file} is of another network")
    if destination == seat.address:
        raise lib.OpsError(f"{file} is the identity of the owner itself, {destination}")
    if target is not None and destination != target.address:
        raise lib.OpsError(
            f"{file} names {destination}, not {target.name}'s recorded owner {target.address}"
        )
    if destination in {k: v for k, v in never.items() if not v.endswith("'s owner")}:
        raise lib.OpsError(f"{destination} is {never[destination]}, not a destination")
    return destination, {"to_identity": identity, "amount_nanotos": value}, None


def transfer_reading(args: argparse.Namespace, operations: ops.Operations, plan: dict):
    """This side's reading of a confirmed transfer of an offline owner. The amounts
    of its result line, and for a transfer by identity its settlement by credit, are
    already those of the plan (tos_owner.amounts_mismatch). `settles` adds that
    something of what was ordered, and not more, was credited: less than the whole
    still settles, because the money is out, and is reported as a shortfall.
    `observe` records for the journal what both validators report of the
    destination and of the owner afterwards; it compares nothing with the chain
    and decides nothing, and a read that fails is recorded as such."""
    destination, owner = plan["destination"], plan["wallet"]
    ordered = plan["order_args"]["amount_nanotos"]

    def settles(line: dict) -> str | None:
        credited = owner_orders.credited_nanotos(line)
        if credited is None or not 0 < credited <= ordered:
            return (
                f"{destination} was credited {line.get('credited_nanotos')} nanotos of the "
                f"{ordered} ordered"
            )
        return None

    def observe() -> dict:
        def read(node):
            found = node.account(destination)
            return found["state"], int(found["balance"]), int(node.account(owner)["balance"])

        try:
            state, balance, left = operations.both(read)
        except lib.OpsError as exc:
            return {"destination": destination, "unread": str(exc)}
        return {
            "destination": destination,
            "destination_state": state,
            "destination_nanotos": balance,
            "owner_nanotos": left,
        }

    return settles, observe


OFFLINE_ORDER_READINGS["transfer"] = transfer_reading


def offline_owner_fund(
    args: argparse.Namespace,
    operations: ops.Operations,
    global_id: int,
    waiting: Exception | None = None,
) -> dict:
    """owner-fund for a seat whose owner signs on an offline machine: one transfer of
    the owner's tool, as operation --id. The command is run again after the owner
    signed, and again until the tool reports what became of the request.

    What the owner must keep is what an owner whose key is held here must keep
    (owner_keeps, with the second unit that waits); the bootstrap wallet is paid
    only while it still funds; the fee wallet only while it is active and stays
    within its cap. These are asked when the transfer is planned, before a request
    is prepared and before a signed order is sent."""
    name = args.name
    ceremony = Path(args.ceremony)
    pool_record = read_pools(ceremony).get(name)
    if not pool_record or not pool_record.get("pool"):
        raise lib.OpsError(f"{ceremony / POOLS_FILE} records no pool for {name}")
    seat = seat_owner(ceremony, name)
    owner = seat.address
    if pool_record["owner"] != owner:
        raise lib.OpsError(f"the pool's recorded owner {pool_record['owner']} is not {owner}")
    if not isinstance(args.id, str) or not OWNER_FUND_ID.match(args.id):
        raise lib.OpsError(f"not an operation id: {args.id!r}")
    owner_orders.check_name(args.id)
    purpose = str(args.purpose or "")
    if PURPOSE.fullmatch(purpose) is None:
        raise lib.OpsError(
            f"--purpose must be a short lower-case label (a-z 0-9 space . _ -): {purpose!r}"
        )
    value = parse_tos(str(args.amount), "--amount")
    if value <= 0:
        raise lib.OpsError(f"--amount must be positive: {args.amount!r}")
    destination, order_args, fee = offline_fund_recipient(args, global_id, seat, value)
    journal = operations.journal
    existing = journal.record(journal.newest(args.id))
    offline_new_or_known(args, existing, "a transfer")
    offline_same_plan(
        journal,
        args.id,
        order_args,
        purpose,
        {
            "signer": ops.OFFLINE_SIGNER,
            "kind": "owner-fund",
            "wallet": owner,
            "destination": destination,
            "value": value,
        },
    )
    if waiting is not None:
        raise waiting

    def business() -> None:
        operations.check_network()
        bootstrap_still_funds(operations, destination)
        if fee is not None:
            fee_wallet_is_active(operations, ceremony, fee)
            fee_wallet_within_cap(operations, fee, value, journal.newest(args.id))
        owner_keeps(operations, owner, value + reserved_second_unit(args, operations, name))

    if args.dry_run:
        business()
        print(
            f"dry run: {args.id}: {value / NANO:.9f} TOS from {owner} to {destination} "
            f"({purpose}); nothing prepared"
        )
        return {"dry_run": True}
    record = offline_owner_order(
        args,
        operations,
        name,
        "owner-fund",
        args.id,
        "transfer",
        order_args,
        destination,
        business,
        intent=purpose,
        value=value,
    )
    line = record.get("result") or {}
    result = {
        "id": record["id"],
        "name": name,
        "owner": owner,
        "destination": destination,
        "purpose": purpose,
        "nanotos": value,
        "request_hash": record.get("request_hash"),
    }
    if record.get("by"):
        # Closed by a person as executed: the tool reported no amounts.
        result["by"] = record["by"]
    reported = (
        "credited_nanotos",
        "settlement",
        "sent_nanotos",
        "storage_charged_nanotos",
        "recipient_executed",
        "recipient_status",
    )
    result.update({key: line[key] for key in reported if key in line})
    print(json.dumps(result, indent=2))
    credited = owner_orders.credited_nanotos(line)
    if credited is not None and credited < value and not record.get("by"):
        print(
            f"tos-elections: warning: {record['id']}: {destination} was credited {credited} "
            f"nanotos of the {value} sent; the transfer is settled and nothing is sent again",
            file=sys.stderr,
        )
    return result


# ---------------------------------------------------------------- the bootstrap wallet's sweep

SWEEP_ID = "sweep-bootstrap"
# What an operator wallet spent on its first stake recovery in epoch 5, inferred as
# the third stake window's debit less the second's (dated measurement, 2026-10-24;
# BOOTSTRAP-AMOUNT.md "Stake and recovery cash needed before first return"). After
# the sweep nothing refills an operator before its first returned stake, so each
# must already hold this and the fee allowance.
FIRST_RECOVERY_NANOTOS = 203_224_039
# The election task sends no stake order from a wallet below 1.4 TOS (the Elector's 1, the
# pool's 0.2 and the wallet's 0.2), and may have to pay for a recovery before it.
STAKE_ORDER_NANOTOS = 1_400_000_000 + FIRST_RECOVERY_NANOTOS
# Onboarding's steps and, after election 1, the second unit's (second-unit): the
# sweep waits for all of them for every pool it keeps.
ONBOARDING_STEPS = ("fund-op", "fund-owner", "principal", "fund-second", "principal2")
# An unpromoted standby pool's funding: no principal, no second unit.
STANDBY_ONBOARDING_STEPS = ("fund-op", "fund-owner")


def network_check():
    """The shared decoders of validator sets and the Elector (production/network_check.py)."""
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "production"))
    import network_check as shared

    return shared


def elected_sets(
    operations: ops.Operations, pools: dict[str, str], excluded: dict[str, str] | None = None
) -> dict:
    """ConfigParam 32 and 34 as both validators serve them, each an elected set with an
    Elector result that holds every pool of `pools` (name -> address) with a frozen,
    unbanned stake. A set may also hold an `excluded` pool, and nothing else. The
    genesis set has no Elector result, so it can be neither. Returns the summary the
    dry run and the record print."""
    shared = network_check()
    names = {pool.split(":")[1]: name for name, pool in pools.items()}
    wanted = set(names)
    allowed = wanted | {pool.split(":")[1] for pool in (excluded or {}).values()}

    def read(node):
        sets = {}
        for number in (32, 34):
            try:
                sets[number] = shared.decode_set(operations.config_cell(node, number))
            except lib.OpsError as exc:
                raise lib.OpsError(
                    f"{node.url}: ConfigParam {number} is not an installed validator set: {exc}"
                ) from exc
        info = node.account(ELECTOR)
        try:
            data = lib.parse_boc(base64.b64decode(info.get("data") or "", validate=True))
        except (ValueError, lib.OpsError) as exc:
            raise ops.Unknown(f"{node.url}: Elector data unavailable: {exc}") from exc
        elector = shared.decode_elector(data)
        out = {}
        for number, decoded in sets.items():
            ids = {v["id"] for v in decoded["validators"]}
            missing = sorted(names[i] for i in wanted - ids)
            if missing:
                raise lib.OpsError(
                    f"ConfigParam {number} lacks the pools of {missing}: every team pool and "
                    "every funded external pool must stand in two elected sets. An external "
                    "pool that was funded and never stood is excluded with "
                    "`sweep --exclude NAME --reason TEXT`"
                )
            foreign = sorted(i[:16] for i in ids - allowed)
            if foreign:
                raise lib.OpsError(
                    f"ConfigParam {number} holds validators no funded registered pool names: "
                    f"{foreign}"
                )
            results = [p for p in elector["past"] if p["hash"] == decoded["hash"]]
            if len(results) != 1:
                raise lib.OpsError(
                    f"ConfigParam {number} has no single Elector result: not an elected set "
                    "(the genesis set is not elected; wait for the second election)"
                )
            stakes = {m["id"]: m for m in results[0]["members"]}
            for pool in sorted(wanted):
                member = stakes.get(pool)
                if member is None or member["stake"] <= 0 or member["banned"]:
                    raise lib.OpsError(
                        f"the Elector holds no frozen, unbanned stake of pool {pool[:16]} "
                        f"for ConfigParam {number}"
                    )
            out[number] = {
                "set_hash": decoded["hash"],
                "utime_since": decoded["since"],
                "utime_until": decoded["until"],
                "election_id": results[0]["election_id"],
                "stakes_nanotos": {pool: stakes[pool]["stake"] for pool in sorted(wanted)},
            }
        if not out[32]["utime_since"] < out[34]["utime_since"]:
            raise lib.OpsError("ConfigParam 32 is not older than ConfigParam 34")
        return out

    return operations.both(read)


SWEEP_EXCLUSION_KIND = "sweep-exclusion"
SWEEP_EXCLUSION_PREFIX = "sweep-exclude-"


def sweep_exclusion_id(name: str) -> str:
    op_id = SWEEP_EXCLUSION_PREFIX + name
    if not ops.SAFE_ID.match(op_id):
        raise lib.OpsError(f"{name!r} cannot be named in an exclusion record")
    return op_id


def recorded_exclusions(journal) -> dict[str, dict]:
    """name -> the settled sweep-exclusion record `sweep --exclude` wrote."""
    out = {}
    for record in journal.all():
        if record and record.get("kind") == SWEEP_EXCLUSION_KIND:
            if ops.state_of(record) != "settled" or not record.get("name"):
                raise lib.OpsError(f"{record['id']} is not a complete exclusion record")
            out[record["name"]] = record
    return out


def sweep_standing(
    ceremony: Path,
    journal,
    step_state,
    exclude: dict[str, str] | None = None,
    test_ended: bool = False,
) -> dict:
    """Which pools the sweep waits for, from pools.json, the genesis records and the
    journal; refuses an unfinished onboarding. `step_state(name, step)` is step_states:
    a step counts as settled only as the step its name says, so that no record of
    another payment stands for a funding the sweep must wait for.

    Returns {"wanted": name -> pool (every team pool and every external pool whose
    principal- settled and that is not excluded), "excluded": name -> pool (recorded
    and `exclude`, an external pool whose onboarding began), "not_onboarded": [names
    and validator ids of registered external validators the bootstrap wallet never
    funded], "exclusions": name -> reason}. `exclude` is name -> reason, not yet
    recorded."""
    pools = read_pools(ceremony)
    registered = registered_validator_ids(ceremony)
    genesis_set = _validator_ids(ceremony, GENESIS_SET_FILE)
    by_id = {}
    for name, entry in pools.items():
        if not (entry.get("pool") and entry.get("operator")):
            raise lib.OpsError(f"{POOLS_FILE} records no pool and operator for {name}")
        account = str(entry["pool"]).split(":")[-1].lower()
        if account not in registered:
            raise lib.OpsError(
                f"{POOLS_FILE} records {name}'s pool {entry['pool']}, which "
                f"{GENESIS_RECORDS_FILE} does not register"
            )
        by_id[account] = name
    missing_team = sorted(i[:16] for i in genesis_set - set(by_id))
    if missing_team:
        raise lib.OpsError(f"{POOLS_FILE} records no pool for genesis validators {missing_team}")
    reasons = {
        name: record.get("reason", "") for name, record in recorded_exclusions(journal).items()
    }
    for name, reason in (exclude or {}).items():
        reasons.setdefault(name, reason)
    # A vacated seat is excluded by its vacancy; an unpromoted standby pool never
    # stood and holds no principal, so it needs only its onboarding funding.
    vacated = vacated_validator_ids(ceremony)
    promoted = promoted_validator_ids(ceremony)
    unfinished = sorted(
        e["name"]
        for e in latest_states(ceremony, PROMOTIONS_FILE).values()
        if e.get("state") not in ("complete", "cancelled")
    )
    if unfinished:
        raise lib.OpsError(
            f"the promotion of {unfinished} is not complete; finish it with promote, or "
            "cancel it with promote --cancel"
        )
    unpromoted = standby_validator_ids(ceremony) - promoted
    for name in pools:
        if str(pools[name]["pool"]).split(":")[-1].lower() in vacated:
            reasons.setdefault(name, "vacated (vacancies.jsonl)")
    # A promoted standby without its second unit blocks the sweep (the sweep would
    # burn the funding second-unit sends); only after the test is it excluded.
    for name in sorted(pools):
        account = str(pools[name]["pool"]).split(":")[-1].lower()
        # A promoted standby vacated in its turn is excluded by its vacancy instead
        # (second-unit refuses a vacated pool, so waiting for it would never end).
        late = account in promoted and account not in vacated
        if late and step_state(name, "principal2") != "settled":
            if not test_ended:
                raise lib.OpsError(
                    f"promoted standby {name} has no second unit yet: run `tos-elections.py "
                    f"second-unit --name {name}` once its first election's result is final, "
                    "then sweep (or sweep --test-ended after the test)"
                )
            for step in ("fund-op", "fund-owner", PROMOTE_FUND_STEP, "principal"):
                if step_state(name, step) != "settled":
                    raise lib.OpsError(
                        f"promoted standby {name}: operation {step}-{name} is not settled"
                    )
            reasons.setdefault(name, "promoted late (no second unit; the test has ended)")
    wanted, excluded, not_onboarded, standby = {}, {}, [], {}
    for name in sorted(pools):
        pool = pools[name]["pool"]
        account = str(pool).split(":")[-1].lower()
        team = account in genesis_set
        if account in unpromoted and name not in reasons:
            for step in STANDBY_ONBOARDING_STEPS:
                if step_state(name, step) != "settled":
                    raise lib.OpsError(
                        f"standby {name}: operation {step}-{name} is not settled; finish its "
                        f"onboarding, or exclude it with `sweep --exclude {name} --reason TEXT`"
                    )
            standby[name] = pool
            continue
        # Whether anything was journaled under the pool's steps at all: an
        # exclusion and the list of pools never funded go by that alone, so that a
        # pool whose records are not its steps can still be excluded.
        begun = any(
            journal.record(journal.newest(f"{step}-{name}")) is not None
            for step in ONBOARDING_STEPS
        )
        if name in reasons:
            if team:
                raise lib.OpsError(f"{name} is a team pool: a genesis validator is never excluded")
            if not begun:
                raise lib.OpsError(
                    f"{name} was never funded: it needs no exclusion, the sweep lists it as "
                    "not onboarded"
                )
            excluded[name] = pool
            continue
        if not team and not begun:
            not_onboarded.append(name)
            continue
        for step in ONBOARDING_STEPS:
            if step_state(name, step) != "settled":
                op_id = journal.newest(f"{step}-{name}")
                hint = (
                    ""
                    if team
                    else "; finish its onboarding, or exclude it with "
                    f"`sweep --exclude {name} --reason TEXT`"
                )
                raise lib.OpsError(
                    f"operation {op_id} is not settled; onboarding is not done{hint}"
                )
        wanted[name] = pool
    unrecorded = sorted(i for i in registered - set(by_id))
    not_onboarded += [f"validator id {i[:16]} (no pool recorded)" for i in unrecorded]
    return {
        "wanted": wanted,
        "excluded": excluded,
        "not_onboarded": not_onboarded,
        "exclusions": {name: reasons[name] for name in excluded},
        "standby": standby,
    }


def refuse_main_network_sweep(global_id: int) -> None:
    if global_id == lib.MAINNET_GLOBAL_ID:
        raise lib.OpsError(
            "the main network's bootstrap wallet is never swept: it funds the pools that "
            "join after genesis"
        )


def sweep_prerequisites(
    args: argparse.Namespace, operations: ops.Operations, exclude: dict | None = None
) -> dict:
    """Everything that must hold before the bootstrap wallet is swept, read on both
    validators; refuses otherwise. Returns what was found. `exclude` names external
    pools to treat as excluded that are not recorded yet (a dry run's)."""
    refuse_main_network_sweep(operations.global_id)  # a resubmit comes only through here
    operations.check_network()
    burning = operations.both(
        lambda node: lib.check_burning_config(operations.config_cell(node, 5))
    )
    ceremony = Path(args.ceremony)
    pools = read_pools(ceremony)
    journal = operations.journal
    # Every team pool and every external pool the bootstrap wallet funded: each must
    # have stood in two elected sets, unless an exclusion record says why not. A
    # registered external that was never funded left its allocation in the wallet,
    # and the sweep burns it.
    standing = sweep_standing(
        ceremony,
        journal,
        step_states(args, operations),
        exclude,
        test_ended=bool(getattr(args, "test_ended", False)),
    )
    sets = elected_sets(operations, standing["wanted"], standing["excluded"])
    floor = FIRST_RECOVERY_NANOTOS + ops.FEE_ALLOWANCE_NANOTOS
    operators = {}
    for name in sorted(standing["wanted"]):
        operator = role_holder(operations, pools[name]["pool"])
        balance = operations.balance(operator)
        if balance < floor:
            raise lib.OpsError(
                f"op-{name} holds {balance / NANO:.9f} TOS, less than a first recovery and its "
                f"fee ({floor / NANO:.9f}); top it up before the bootstrap wallet is swept"
            )
        operators[name] = balance
    for record in journal.all():
        # Also a transfer into the wallet: it would arrive after the wallet is gone.
        if (
            record
            and BOOTSTRAP_WALLET in (record.get("wallet"), record.get("destination"))
            and ops.state_of(record) in ops.UNFINISHED_STATES
            and record["id"] != args.id
        ):
            raise lib.OpsError(f"bootstrap operation {record['id']} is open")
    return {
        "config_param_5": {
            "blackhole": burning["blackhole"],
            "fee_burn": list(burning["fee_burn"]),
        },
        "elected_sets": {f"config_param_{k}": v for k, v in sets.items()},
        "stood": sorted(standing["wanted"]),
        "excluded": standing["exclusions"],
        "not_onboarded": standing["not_onboarded"],
        "operator_balances_nanotos": operators,
        "operator_floor_nanotos": floor,
    }


def requested_exclusions(args: argparse.Namespace) -> dict[str, str]:
    """`--exclude NAME` (repeatable) with one `--reason TEXT`, as name -> reason."""
    names = list(getattr(args, "exclude", None) or [])
    reason = (getattr(args, "reason", None) or "").strip()
    if not names:
        if reason:
            raise lib.OpsError("--reason goes with --exclude")
        return {}
    if not reason:
        raise lib.OpsError("--exclude needs --reason TEXT: the journal records why")
    pools = read_pools(Path(args.ceremony))
    for name in names:
        if not SAFE_NAME.match(name):
            raise lib.OpsError(f"not a node name: {name!r}")
        sweep_exclusion_id(name)
        if name not in pools:
            raise lib.OpsError(
                f"{name} has no pool in {POOLS_FILE}: only a recorded pool can be excluded"
            )
    return {name: reason for name in names}


def record_exclusions(operations: ops.Operations, ceremony: Path, exclude: dict[str, str]) -> None:
    """Journal each new exclusion; an existing one is kept as it is."""
    recorded = recorded_exclusions(operations.journal)
    pools = read_pools(ceremony)
    for name, reason in sorted(exclude.items()):
        if name in recorded:
            continue
        operations.journal.append(
            sweep_exclusion_id(name),
            {
                "state": "settled",
                "kind": SWEEP_EXCLUSION_KIND,
                "name": name,
                "pool": pools[name]["pool"],
                "reason": reason,
                "note": (
                    "funded and never stood in two elected sets; its principal stays in "
                    "the pool, whose owner key is offline here, and can be withdrawn later"
                ),
            },
        )


def sweep_params(op_id: str) -> dict:
    return {
        "kind": "sweep",
        "wallet": BOOTSTRAP_WALLET,
        "destination": ops.BLACKHOLE,
        "value": 0,
        "bounce": False,
        "body_hash": EMPTY_BODY_HASH,
        "state_init_hash": None,
        "label": op_id,
        # The bootstrap wallet is wallet v3 with subwallet 0 (gen-zerostate.fif).
        "subwallet": 0,
    }


def sweep(args: argparse.Namespace, operations: ops.Operations, global_id: int) -> dict:
    """The bootstrap wallet's final transfer to the blackhole, as operation --id.

    A test network only. The main network's bootstrap wallet funds the pools that join
    after genesis; its balance is spent on them and never burned (owner, 2026-12-27)."""
    refuse_main_network_sweep(global_id)
    op_id = args.id
    if not ops.SAFE_ID.match(op_id or ""):
        raise lib.OpsError(f"not an operation id: {op_id!r}")
    if operations.bootstrap_identity(BOOTSTRAP_WALLET) is None:
        raise lib.OpsError(
            "genesis.json records no main_wallet_public_key: the bootstrap wallet is not pinned"
        )
    retired = operations.bootstrap_retired(BOOTSTRAP_WALLET)
    if retired:
        record = operations.journal.record(retired)
        print(json.dumps({k: record.get(k) for k in ("id", "state", "evidence")}, indent=2))
        if retired != op_id:
            raise lib.OpsError(f"the bootstrap wallet was already swept by {retired}")
        return record
    ceremony = Path(args.ceremony)
    params = sweep_params(op_id)
    # The sweep burns the bootstrap wallet's whole balance (mode 160), which holds
    # the principal and second unit of every standby that may still be promoted:
    # it waits until none is left, or until the test has ended.
    waiting = standby_queue(ceremony)
    if waiting and not getattr(args, "test_ended", False):
        raise lib.OpsError(
            f"{len(waiting)} standby pool(s) may still be promoted and the bootstrap wallet "
            "holds their funding: sweep once none is left (promote or skip-standby), or "
            "with --test-ended after the test"
        )
    exclude = requested_exclusions(args)

    def prerequisites() -> None:
        sweep_prerequisites(args, operations)

    if args.dry_run:
        with operations.journal.lock(BOOTSTRAP_WALLET):
            found = sweep_prerequisites(args, operations, exclude)
            witness = operations.gate(BOOTSTRAP_WALLET, op_id)
        balance = operations.balance(BOOTSTRAP_WALLET)
        report = {
            "dry_run": True,
            "signed": False,
            "operation": op_id,
            "transfer": dict(params, mode=ops.SWEEP_MODE, seqno=witness["post_seqno"]),
            "bootstrap_balance_nanotos": balance,
            "burns_at_most_nanotos": balance,
            "prerequisites": found,
            "history": {
                k: witness[k] for k in ("origin", "head", "counter_interval", "pruned_gap")
            },
            "assumption": witness["assumption"],
        }
        print(json.dumps(report, indent=2))
        return report
    key = ceremony / "secret" / "main-wallet.pk"
    if not key.is_file():
        raise lib.OpsError(f"{key} is missing; the bootstrap key stays with the coordinator")
    if exclude:
        # Only exclusions under which every other prerequisite holds are recorded.
        sweep_prerequisites(args, operations, exclude)
        record_exclusions(operations, ceremony, exclude)

    def sign(seqno: int) -> bytes:
        return sign_wallet_v3(
            args,
            global_id,
            key,
            (ceremony / "main-wallet.addr").read_bytes(),
            ops.BLACKHOLE,
            0,
            seqno,
            "0",
            bounce=False,
            mode=ops.SWEEP_MODE,
        )

    record = operations.run(op_id, params, sign, lambda decoded: None, prerequisites)
    print(json.dumps({k: record.get(k) for k in ("id", "state", "evidence")}, indent=2))
    return record


# ---------------------------------------------------------------- host-built operator messages


def host_build(
    host, name: str, destination: str, value: int, state_init_b64=None, body_b64=None, bounce=False
) -> bytes:
    """The operator wallet's message, built and signed by tosctl on the host and not
    broadcast there (`wallet send --build-only`). The coordinator decodes and
    checks it before it journals and broadcasts it."""
    command = f"wallet send --from op-{name} --to {destination} --amount-nanotos {value}"
    if state_init_b64:
        command += f" --state-init-boc {shlex.quote(state_init_b64)}"
    if body_b64:
        command += f" --body-boc {shlex.quote(body_b64)}"
    if bounce:
        command += " --bounce"
    output = host.tosctl(command + " --build-only", 90)
    lines = [line for line in output.splitlines() if line.startswith("{")]
    try:
        prepared = json.loads(lines[-1])
        if prepared.get("version") != "tosctl.wallet-prepared-send.v2":
            raise ValueError(prepared.get("version"))
        boc = base64.b64decode(prepared["message_boc_base64"], validate=True)
        # v2 reports the expiry it signed; it must be the one in the signed bytes.
        signed = ops.decode_signed_header(lib.parse_boc(boc))["valid_until"]
        if type(prepared.get("valid_until")) is not int or prepared["valid_until"] != signed:
            raise ValueError(
                f"valid_until {prepared.get('valid_until')!r} is not the signed {signed}"
            )
        return boc
    except (IndexError, ValueError, KeyError, TypeError) as exc:
        raise lib.OpsError(f"no prepared message from the host: {output[-400:]}") from exc


def operator_subwallet(operations: ops.Operations, operator: str) -> int:
    data = operations.wallet_data(operator)
    if data is None:
        raise lib.OpsError(f"{operator} is not an active wallet; its subwallet is unknown")
    return data[2]


def host_operation_params(
    operations,
    name,
    kind,
    operator,
    destination,
    value,
    state_init_b64=None,
    body_b64=None,
    bounce=False,
    extra=None,
) -> dict:
    state_init_hash = (
        lib.parse_boc(base64.b64decode(state_init_b64)).hash().hex() if state_init_b64 else None
    )
    body_hash = (
        lib.parse_boc(base64.b64decode(body_b64)).hash().hex() if body_b64 else EMPTY_BODY_HASH
    )
    params = {
        "kind": kind,
        "wallet": operator,
        "destination": destination,
        "value": value,
        "bounce": bounce,
        "body_hash": body_hash,
        "state_init_hash": state_init_hash,
        "name": name,
        # The operator wallet's subwallet, as both validators agree it is stored.
        "subwallet": operator_subwallet(operations, operator),
    }
    params.update(extra or {})

    return params


def host_operation(
    operations,
    host,
    name,
    op_id,
    kind,
    operator,
    destination,
    value,
    state_init_b64=None,
    body_b64=None,
    bounce=False,
    expect=None,
    prerequisites=None,
    extra=None,
) -> dict:
    params = host_operation_params(
        operations,
        name,
        kind,
        operator,
        destination,
        value,
        state_init_b64,
        body_b64,
        bounce,
        extra,
    )

    def balance_covers() -> None:
        if operations.balance(operator) < value + ops.FEE_ALLOWANCE_NANOTOS:
            raise lib.OpsError(f"op-{name} cannot pay {value / NANO:.9f} TOS and its fee")
        if prerequisites:
            prerequisites()

    return operations.run(
        op_id,
        params,
        lambda seqno: host_build(host, name, destination, value, state_init_b64, body_b64, bounce),
        lambda decoded: None,
        balance_covers,
        expect,
    )


def recorded_staking(ceremony: Path, name: str, tos_root) -> tuple[str, str, str]:
    """The pool, owner and operator `pool` recorded for NAME, checked to derive."""
    entry = read_pools(ceremony).get(name)
    if not entry or not all(entry.get(k) for k in ("pool", "owner", "operator")):
        raise lib.OpsError(
            f"{Path(ceremony) / POOLS_FILE} records no staking pool for {name}; "
            "run `pool` for it first"
        )
    pool, owner, operator = entry["pool"], entry["owner"], entry["operator"]
    expected = pool_address(single_nominator_code(tos_root), owner, operator)
    if pool != expected:
        raise lib.OpsError(
            f"{POOLS_FILE} records {name}'s pool as {pool}, but its owner and operator derive {expected}"
        )
    return pool, owner, operator


def role_holder(operations: ops.Operations, pool: str) -> str:
    """The wallet holding the pool's validator role now, as get_roles answers on both
    validators. After change-validator (a seat moved to a new host) it is not the
    operator pools.json records, which only derives the pool address. Every step
    that serves or checks the validator role reads it here, never from
    validator-changes.jsonl, which a crash can leave without its last change."""
    return pool_roles_both(operations, pool)[1]


def seat_validator(
    operations: ops.Operations, ceremony: Path, name: str, pool: str, owner: str, recorded: str
) -> str:
    """The wallet a principal step requires in the pool's validator role: the recorded
    operator, or the wallet a recorded change-validator moved it to (a seat moved to a
    new host). A change the ceremony did not record keeps the recorded operator, so
    verify_pool refuses the pool instead of funding a role nobody approved."""
    holder = role_holder(operations, pool)
    if holder not in (recorded, owner) and holder in lib.change_wallets(Path(ceremony), name, pool):
        return holder
    return recorded


GENESIS_RECORDS_FILE = "genesis-records.json"
GENESIS_SET_FILE = "genesis-set.json"
# The standby pools among the registered ones (owner ruling 2026-12-01).
STANDBY_SET_FILE = "standby-set.json"


def _validator_ids(ceremony: Path, name: str) -> set[str]:
    path = Path(ceremony) / name
    if not path.is_file():
        raise lib.OpsError(f"{path} is missing; the coordinator's manifest step writes it")
    records = json.loads(path.read_text())
    if not isinstance(records, list) or not all(isinstance(r, dict) for r in records):
        raise lib.OpsError(f"{path} is not a list of operator records")
    return {str(r.get("validator_id", "")).lower() for r in records}


def joined_validator_ids(ceremony: Path) -> set[str]:
    """The seats registered after genesis (joined-records.json, written by
    tos-coordinator.py join); empty when none joined."""
    if not (Path(ceremony) / lib.JOINED_RECORDS_FILE).exists():
        return set()
    return _validator_ids(ceremony, lib.JOINED_RECORDS_FILE)


def registered_validator_ids(ceremony: Path) -> set[str]:
    """Every registered validator id: genesis-records.json, the genesis set included,
    and the seats that joined after genesis."""
    return _validator_ids(ceremony, GENESIS_RECORDS_FILE) | joined_validator_ids(ceremony)


# Equal weights finalize with at least 2/3 of them online: of 2 validators both must
# be, 3 are the fewest that go on with one offline.
JOIN_MIN_VALIDATORS = 3


# A joined seat's principal is started and signed only this long before the next election
# opens. A signed message stays valid for 300 s, so none signed in time runs too late.
JOIN_MARGIN_SECONDS = 900
JOIN_SIGNING_MARGIN_SECONDS = 600


def next_election(operations: ops.Operations, state: dict) -> dict:
    """When the Elector may open the next election and when that one closes, and the
    length of the gap between two elections. It opens elections_start_before seconds
    before the newest elected set ends; before any election, before the genesis set
    ends."""

    def read(node):
        c = lib.Slice(operations.config_cell(node, 15))
        elected_for, start_before, end_before = (c.bits(32) for _ in range(3))
        current = lib.Slice(operations.config_cell(node, 34))
        current.bits(8 + 32)  # the constructor and utime_since
        return elected_for, start_before, end_before, current.bits(32)

    elected_for, start_before, end_before, ends = operations.both(read)
    newest = max([*state["past"], state["open"]["election_id"] if state["open"] else 0])
    if newest:
        ends = newest + elected_for
    return {
        "opens": ends - start_before,
        "closes": ends - end_before,
        "gap": elected_for - start_before + end_before,
    }


def seat_unit(args: argparse.Namespace) -> int:
    """What a pool's balance above its storage reserve must cover to stake one unit."""
    e = lib.load_profile(getattr(args, "profile", lib.PROFILE_PATH))["elections"]
    return int(e["stake_tos"]) * NANO


def holds_a_principal(
    operations: ops.Operations, pool: str, unit: int, by: int | None = None
) -> bool:
    """Whether the pool has a stake of `unit` nanotos: in its balance, as the Elector's
    credit, in the open election, or frozen. With `by`, a frozen stake counts only if
    it is released by then, so that the pool can stake it again in that election."""
    if operations.balance(pool) - POOL_STORAGE_NANOTOS >= unit:
        return True
    holdings = _elector_holdings(operations, pool)
    if holdings["credit_nanotos"] >= unit:
        return True
    if any(
        f["stake_nanotos"] >= unit and (by is None or f["unfreeze_at"] <= by)
        for f in holdings["frozen"]
    ):
        return True
    election = elector_state(operations)["open"] if by is None else None
    return bool(election) and election["participants"].get(pool.split(":")[1], 0) >= unit


def seats_that_can_stand(
    args: argparse.Namespace,
    operations: ops.Operations,
    unit: int,
    closes: int,
    returning=(),
    sending: str | None = None,
    own: str | None = None,
) -> int:
    """The registered seats that can stand in the election that closes at `closes`: the
    pool is deployed, the seat is not vacated or being vacated and no unpromoted
    standby. A seat whose principal was sent must also have a unit to stake by then: not one that was taken back, nor one whose only unit is still frozen. A seat whose key
    is held here and whose first principal failed, or settled as something that is not
    its principal, is not counted. A seat named in
    `returning` counts while its own return-principal could send what it lacks now; the
    caller has checked that itself for `sending`, the account whose return this is.
    `own` is the account whose first principal the caller is about to send: a request
    of it that is already out is the caller's own, and holds back only other seats."""
    ceremony = Path(args.ceremony)
    leaving = {
        i
        for i, e in latest_states(ceremony, VACANCIES_FILE).items()
        if e.get("state") != "cancelled"
    }
    waiting = standby_validator_ids(ceremony) - promoted_validator_ids(ceremony)
    names = {
        str(e.get("pool", "")).split(":")[-1].lower(): n for n, e in read_pools(ceremony).items()
    }
    owners = {n: e.get("owner") for n, e in read_pools(ceremony).items()}
    kinds = {n: e.get("owner_kind") for n, e in read_pools(ceremony).items()}
    journal = operations.journal
    step_state = step_states(args, operations)
    count = 0
    for account in sorted(registered_validator_ids(ceremony) - leaving - waiting):
        pool = f"-1:{account}"
        if operations.state(pool) != "active":
            continue
        if account in names:
            name = names[account]
            if (
                kinds[name] == ops.OWNER_KIND_OFFLINE
                and owner_identity_unestablished(ceremony, name) is not None
            ):
                # Its owner's address does not follow from the identity file as it is.
                continue
            offline = kinds[name] == ops.OWNER_KIND_OFFLINE
            sent = ops.state_of(journal.record(journal.newest(f"principal-{name}")))
            if not offline:
                # A seat whose key is held here: its first principal failed, and only
                # a person starts another attempt; or a settled record of that name
                # is not its principal (step_states). Neither is a unit to stake.
                if sent == "failed":
                    continue
                try:
                    step_state(name, "principal")
                except ops.OperationRefused:
                    continue
            if sent != "settled":
                # Its first principal is still to come: a returning group must name it.
                if returning and name not in returning:
                    continue
                if seat_owner_kind(
                    ceremony, name
                ) == ops.OWNER_KIND_OFFLINE and not offline_principal_to_come(
                    args, operations, name, own=account == own
                ):
                    continue
            elif account != sending and any(
                record.get("kind") == "withdraw" and ops.state_of(record) in ops.UNFINISHED_STATES
                for record in journal.for_wallet(owners[name])
            ):
                # A stake may be on its way out, though the pool still shows it.
                continue
            elif (
                account != sending
                and not holds_a_principal(operations, pool, unit, closes)
                and not (
                    name in returning
                    and can_return_its_principal(args, operations, name, returning)
                )
            ):
                continue
            elif returning:
                # Without a deployed wallet that can pay for it the stake stays in the pool.
                staker = role_holder(operations, pool)
                if (
                    operations.state(staker) != "active"
                    or operations.balance(staker) < STAKE_ORDER_NANOTOS
                ):
                    continue
        count += 1
    return count


def offline_request_may_be_out(ceremony: Path, record: dict | None) -> bool:
    """Whether a planned order of an offline owner may have a request in the owner's
    hands that the journal does not know: the directory of its next request holds
    something, left by a run that stopped before its journal line. A record that
    cannot be read as such an order counts as one that may."""
    if not record or record.get("signer") != ops.OFFLINE_SIGNER or record.get("state") != "planned":
        return False
    orders = owner_orders.OwnerOrders(ceremony)
    try:
        return orders.holds_something(orders.next_generation(record["id"])[1])
    except lib.OpsError:
        return True


def other_funded_seats(
    operations: ops.Operations, ceremony: Path, account: str, unit: int
) -> set[str]:
    """The registered seats besides `account` that were given a principal, or may have
    been, or that hold one however it came there (`fund` pays a pool directly): they can
    stand again, whether or not they can in the next election. A vacancy
    that is not complete has not yet taken the seat's validator role."""
    journal = operations.journal
    funded = set()
    for name, entry in read_pools(ceremony).items():
        other = str(entry.get("pool", "")).split(":")[-1].lower()
        if not other or other == account:
            continue
        sent = journal.record(journal.newest(f"principal-{name}"))
        if (
            ops.state_of(sent) not in (None, *ops.UNSENT_STATES)
            or offline_request_may_be_out(ceremony, sent)
            or holds_a_principal(operations, f"-1:{other}", unit)
        ):
            funded.add(other)
    return funded - vacated_validator_ids(ceremony)


# What a request of the owner's tool is valid for when --valid-for is not given.
OFFLINE_REQUEST_SECONDS = 1800


def offline_deposit_until(
    args: argparse.Namespace, operations: ops.Operations, pool: str
) -> int | None:
    """Until when a deposit that the pool's offline owner signs can still run: the
    deadline of the request that is out, else that of one prepared now. None for an
    owner whose key is held here: its message lives for the signing margin at most."""
    entry = next((e for e in read_pools(Path(args.ceremony)).values() if e.get("pool") == pool), {})
    if entry.get("owner_kind") != ops.OWNER_KIND_OFFLINE:
        return None
    out = [
        record["deadline"]
        for record in operations.journal.all()
        if record
        and record.get("wallet") == entry.get("owner")
        and record.get("destination") == pool
        and record.get("order") == "deposit"
        and record.get("state") in owner_orders.OPEN_STATES
    ]
    valid_for = getattr(args, "valid_for", None) or OFFLINE_REQUEST_SECONDS
    # The tool sets the deadline a little later, from the time the chain shows it then.
    return max(out) if out else int(operations.clock()) + int(valid_for) + 60


def ends_before_it_opens(until: int, opens: int, left: int) -> None:
    """Refuse a deposit's request that can still run when the next election opens."""
    if until > opens:
        raise WaitingForSeats(
            f"the owner's request could still run {until - opens} s into the next election, "
            f"which may open in {left} s: the whole group stands in the same one. Give a shorter "
            "--valid-for, or run this command again after that election closes"
        )


def deposit_may_be_handed_out(
    args: argparse.Namespace,
    operations: ops.Operations,
    seat: SeatOwner,
    plan: dict,
    step: str,
    deadline: int,
) -> None:
    """Whether the owner gets an unsigned deposit: the deadline that the tool gave it
    comes before the next election may open. joined_seat_may_be_funded asked that with
    an estimate, before the tool ran; in an open election it decides again itself."""
    ceremony, pool = Path(args.ceremony), plan["destination"]
    account = pool.split(":")[1].lower()
    joined = account in joined_validator_ids(ceremony)
    returns = RETURN_INTENT.match(str(plan.get("intent")))
    group = returns.group(1).split(",") if returns else []
    if not joined and not group:
        return
    state = elector_state(operations)
    election = state["open"]
    is_open = election is not None and not election["finished"]
    others = set(election["participants"]) - {account} if is_open else set()
    if not joined and len(group) <= 1 and not others:
        if not other_funded_seats(operations, ceremony, account, seat_unit(args)):
            return  # the only validator, as in joined_seat_may_be_funded
    if is_open:
        second = step == f"{SECOND_PRINCIPAL_STEP}-{seat.name}"
        if second or group:
            joined_seat_may_be_funded(
                args, operations, pool, second=second, signing=True, returning=group
            )
            return
        raise WaitingForSeats(
            f"election {election['election_id']} is open until {election['elect_close']}: the "
            "request is not handed out for signing, because a first unit goes out between "
            "elections. Run this command again after it closes"
        )
    opens = next_election(operations, state)["opens"]
    ends_before_it_opens(deadline, opens, opens - int(operations.clock()))


def joined_seat_may_be_funded(
    args: argparse.Namespace,
    operations: ops.Operations,
    pool: str,
    second=False,
    signing=False,
    returning=(),
) -> None:
    """Whether a unit of principal may go now to a seat that joined after genesis.

    A pool can stake from the moment it holds the principal, so this is the last
    point where the size of the next validator set is still ours to decide.

    The first unit: the seats that can stand, the team's included, must make a set that
    survives one validator offline, and no election may be open or about to open, so
    that the whole group stands in the same one. `signing` is the check right before
    the message is signed or sent again; it allows a smaller margin, so a run that
    passed the first check is not left with an unsigned plan. The second unit: only
    while the seat has its first, in the pool or with the Elector, and into an open
    election only when two others already stand in it. Of the pools registered at genesis only a
    returning one is concerned, and not while it is the only seat."""
    ceremony = Path(args.ceremony)
    account = pool.split(":")[1].lower()
    joined = account in joined_validator_ids(ceremony)
    if not joined and not returning:
        return
    unit = seat_unit(args)
    state = elector_state(operations)
    election = state["open"]
    is_open = election is not None and not election["finished"]

    def wait_for_margin() -> None:
        """Both units leave time for the whole group's transfers before it opens."""
        upcoming = next_election(operations, state)
        left = upcoming["opens"] - int(operations.clock())
        margin = (
            min(JOIN_SIGNING_MARGIN_SECONDS, upcoming["gap"] // 8)
            if signing
            else min(JOIN_MARGIN_SECONDS, upcoming["gap"] // 4)
        )
        if left < margin:
            raise WaitingForSeats(
                f"the next election may open in {max(left, 0)} s, too soon for the whole group's "
                "principals to arrive. Run this command again after that election closes"
            )
        until = offline_deposit_until(args, operations, pool)
        if until is not None:
            ends_before_it_opens(until, upcoming["opens"], left)

    if second:
        name = next(n for n, e in read_pools(ceremony).items() if e.get("pool") == pool)
        sent = operations.journal.record(operations.journal.newest(f"principal-{name}"))
        if ops.state_of(sent) != "settled" or not holds_a_principal(operations, pool, unit):
            raise WaitingForSeats(
                f"neither {pool} nor the Elector for it holds its first unit: the second "
                "unit of a seat that joined after genesis is added to the first"
            )
        others = set(election["participants"]) - {account} if is_open else set()
        if is_open and len(others) < JOIN_MIN_VALIDATORS - 1:
            raise WaitingForSeats(
                f"election {election['election_id']} is open until {election['elect_close']} "
                f"with {len(others)} other seats: with this one it could elect 2 validators. "
                "Run this command again after it closes"
            )
        if not is_open:
            wait_for_margin()
        return
    upcoming = next_election(operations, state)
    count = seats_that_can_stand(
        args,
        operations,
        unit,
        upcoming["closes"],
        returning,
        sending=account if returning else None,
        own=None if returning else account,
    )
    others = set(election["participants"]) - {account} if is_open else set()
    alone = len(returning) <= 1 and not others
    if not joined and alone and not other_funded_seats(operations, ceremony, account, unit):
        return  # the only validator: nobody else's election can end with two
    if count < JOIN_MIN_VALIDATORS:
        raise WaitingForSeats(
            f"{count} seats can stand in the next election, the team's included: with "
            f"fewer than {JOIN_MIN_VALIDATORS} equal validators one offline stops the chain. Run "
            "onboard for the other seats of the group (return-principal: name them all with "
            "--group), then run this command again"
        )
    if is_open:
        raise WaitingForSeats(
            f"election {election['election_id']} is open until {election['elect_close']}: the "
            "principal goes out between elections, so the whole group stands in the same one. "
            "Run this command again after it closes"
        )
    wait_for_margin()


def standby_validator_ids(ceremony: Path) -> set[str]:
    """The registered standby pools (standby-set.json, which the manifest always
    writes, empty when there are none). Refuses a ceremony without the file: a
    missing file would make every standby pool look like a seat."""
    if not (Path(ceremony) / STANDBY_SET_FILE).is_file():
        raise lib.OpsError(
            f"{STANDBY_SET_FILE} is missing from the ceremony directory: the manifest "
            "writes it (an empty list when there are no standby seats), and without it a "
            "standby pool would be treated as a seat"
        )
    return _validator_ids(ceremony, STANDBY_SET_FILE)


def standby_order(ceremony: Path) -> list[str]:
    """The standby pools' validator ids in standby-set.json's order (standby #1 first)."""
    standby_validator_ids(ceremony)
    records = json.loads((Path(ceremony) / STANDBY_SET_FILE).read_text())
    return [str(r.get("validator_id", "")).lower() for r in records]


# Append-only JSON lines. vacancies.jsonl and promotions.jsonl hold an intent and
# then a complete (or cancelled) record per entry, written by vacate and promote;
# standby-skips.jsonl a standby passed over (skip-standby); exceptions.jsonl an
# excused election of a seat (excuse), which vacate respects.
PROMOTIONS_FILE = "promotions.jsonl"
VACANCIES_FILE = "vacancies.jsonl"
STANDBY_SKIPS_FILE = "standby-skips.jsonl"
EXCEPTIONS_FILE = "exceptions.jsonl"
# One line per onboarding over SSH that finished (custody checked, election task
# enabled), written last by onboard().
ONBOARD_COMPLETE_FILE = "onboard-complete.jsonl"
EXCEPTION_CODE = re.compile(r"^X[1-6]$")


def _jsonl(ceremony: Path, name: str) -> list[dict]:
    path = Path(ceremony) / name
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def _append_jsonl(ceremony: Path, name: str, entry: dict) -> None:
    path = Path(ceremony) / name
    lib.check_entry(path, lib.APPENDED_FILE)
    fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW, 0o644)
    with os.fdopen(fd, "a") as out:
        out.write(json.dumps(entry, sort_keys=True) + "\n")


def latest_states(ceremony: Path, name: str) -> dict[str, dict]:
    """validator id -> its newest record in an intent/complete jsonl file."""
    out: dict[str, dict] = {}
    for entry in _jsonl(ceremony, name):
        out[str(entry["validator_id"]).lower()] = entry
    return out


def promoted_validator_ids(ceremony: Path) -> set[str]:
    """Standby pools whose promotion is complete (funded): seats from then on."""
    return {
        i
        for i, e in latest_states(ceremony, PROMOTIONS_FILE).items()
        if e.get("state") == "complete"
    }


def vacated_validator_ids(ceremony: Path) -> set[str]:
    """Seat pools whose vacancy is complete (verified on chain)."""
    return {
        i
        for i, e in latest_states(ceremony, VACANCIES_FILE).items()
        if e.get("state") == "complete"
    }


def skipped_validator_ids(ceremony: Path) -> set[str]:
    """Standby pools passed over (standby-skips.jsonl)."""
    return {str(e["validator_id"]).lower() for e in _jsonl(ceremony, STANDBY_SKIPS_FILE)}


def standby_queue(ceremony: Path) -> list[str]:
    """The standby pools still waiting, in standby-set.json order: not promoted (or
    being promoted) and not skipped. The first is standby #1."""
    taken = set(latest_states(ceremony, PROMOTIONS_FILE)) | skipped_validator_ids(ceremony)
    return [i for i in standby_order(ceremony) if i not in taken]


def excused(ceremony: Path, name: str, election_id: int | None) -> dict | None:
    """The recorded X-exception of seat NAME for that election, if any."""
    for entry in _jsonl(ceremony, EXCEPTIONS_FILE):
        if entry.get("name") == name and entry.get("election_id") == election_id:
            return entry
    return None


def genesis_staking_account(ceremony: Path, pool: str) -> str:
    """'team' for a pool of the genesis set (genesis-set.json), 'standby' for a
    standby pool (standby-set.json) not yet promoted, 'external' for any other pool
    genesis-records.json registers, a promoted standby pool included (a seat in
    every respect from its promotion on); refuses any other pool."""
    account = pool.split(":")[1].lower()
    registered = registered_validator_ids(ceremony)
    genesis_set = _validator_ids(ceremony, GENESIS_SET_FILE)
    standby = standby_validator_ids(ceremony)
    if not genesis_set <= registered or not standby <= registered:
        raise lib.OpsError(
            f"{GENESIS_SET_FILE} or {STANDBY_SET_FILE} names validators "
            f"{GENESIS_RECORDS_FILE} does not register"
        )
    if account not in registered:
        raise lib.OpsError(
            f"the pool {pool} is not a validator id in the genesis records, nor of a seat that "
            "joined after genesis (tos-coordinator.py join)"
        )
    if account in genesis_set:
        return "team"
    if account in standby and account not in promoted_validator_ids(ceremony):
        return "standby"
    return "external"


def standby_pool_unfunded(operations: ops.Operations, pool: str, profile: dict) -> None:
    """An unpromoted standby pool holds no principal: at most its deployment credit.
    More means someone funded it; withdraw it with the owner key."""
    balance = operations.balance(pool)
    cap = lib.standby_pool_cap_nanotos(profile)
    if balance > cap:
        raise lib.OpsError(
            f"the standby pool {pool} holds {balance / NANO:.9f} TOS, more than its deployment "
            f"credit {cap / NANO:.9f}: an unpromoted standby holds no principal; withdraw it "
            "with the owner (withdraw --all) before anything else"
        )


def offline_owner_pool(
    args: argparse.Namespace, global_id: int, name: str, ceremony: Path, operator: str
) -> dict:
    """pool --quantum-owner ADDRESS --owner-wallet NAME: record seat NAME with an
    offline owner, a workchain-0 wallet that exists already. No key is made or
    looked for and nothing is written beside the public records.

    Checked before anything is written: the address is in workchain 0 and is the
    one in the owner wallet's identity file, which names this network, exactly one
    pool, the seat, and the operator given here (check_owner_wallet); no other seat
    names the owner or the owner wallet; the seat has no owner key held here; its
    wallets can be recorded (wallets_recordable); and, once the genesis records
    exist, the pool is no standby pool (offline_owner_allowed)."""
    owner_text, wallet = getattr(args, "quantum_owner", None), getattr(args, "owner_wallet", None)
    if not (owner_text and wallet):
        raise lib.OpsError("--quantum-owner and --owner-wallet go together")
    owner = check_raw_address(owner_text)
    if not owner.startswith("0:"):
        raise lib.OpsError(f"the offline owner {owner} is not in workchain 0")
    wallets = {f"op-{name}": operator, f"pool-owner-{name}": owner}
    previous = previous_wallets(args)
    # One step under the records lock: every check, then the seat's record with its
    # marker, then its wallets. A second registration, or a plain `pool` for the
    # seat, waits and then reads what this one wrote. An interruption leaves either
    # nothing or the marker, which already keeps any owner key from the seat; the
    # same command run again writes what is missing.
    with lib.wallet_records_lock(ceremony):
        pools = read_pools(ceremony)
        paths = pool_owner_paths(ceremony, name)
        recorded = pools.get(name)
        if any(path.exists() for path in paths.values()) or (
            recorded and "owner_kind" not in recorded
        ):
            raise lib.OpsError(
                f"{name} is recorded with an owner key held on this machine; who signs for a "
                "seat's owner never changes"
            )
        check_owner_wallet(
            ceremony, name, owner, operator, wallet, global_id, getattr(args, "profile", None)
        )
        pool = pool_address(single_nominator_code(args.tos_root), owner, operator)
        # At the door: the owner's tool derives this address from the identity's keys.
        if not getattr(args, "owner_tosctl", None):
            raise lib.OpsError(
                "recording an offline owner needs the owner's tool, which derives the "
                "wallet's address from its identity: --owner-tosctl PATH"
            )
        files = owner_wallet_paths(ceremony, wallet)
        proposed = {
            "owner_kind": ops.OWNER_KIND_OFFLINE,
            "owner": owner,
            "operator": operator,
            "pool": pool,
            "owner_wallet": wallet,
        }
        derived = owner_address_is_derived(
            ceremony,
            name,
            owner_orders.Tool(Path(args.owner_tosctl), files["identity"], files["config"]),
            # A seat that is being recorded is held to a first payment's terms
            # unless the journal holds that payment to the address proposed here.
            first_funding=ops.first_payment_is_due(
                ceremony, owner_seat_record(ceremony, name, proposed)
            ),
            profile=getattr(args, "profile", None),
            record=proposed,
        )
        offline_owner_allowed(ceremony, name, pool, "recording it", registering=True)
        one_owner_wallet_per_seat(pools, name, owner, wallet)
        owner_is_reserved_for_no_other(ceremony, name, owner)
        operator_is_no_wallet_of_ours(ceremony, name, operator)
        # The epochs that the ceremony records count without being named again.
        epochs = [*previous, *(recorded_history(ceremony) or [])]
        wallets_recordable(ceremony, wallets, epochs)
        # The first write, and it refuses an owner or owner wallet another seat names.
        record_pool(
            ceremony,
            name,
            pool,
            owner,
            operator,
            owner_kind=ops.OWNER_KIND_OFFLINE,
            owner_wallet=wallet,
        )
        record_fresh_wallets(ceremony, wallets, previous)
        # Last: only a seat that is recorded has an established owner.
        record_owner_identity(ceremony, derived)
    result = {
        "name": name,
        "validator_id": pool.split(":")[1],
        "pool": pool,
        "owner": owner,
        "operator": operator,
        "owner_kind": ops.OWNER_KIND_OFFLINE,
        "owner_wallet": wallet,
    }
    print(json.dumps(result, indent=2))
    return result


def stake_pool(args: argparse.Namespace, global_id: int) -> dict:
    """Before genesis: the offline owner and the pool that will be NAME's validator id."""
    name = args.name
    if not SAFE_NAME.match(name):
        raise lib.OpsError(f"not a node name: {name!r}")
    ceremony = lib.private_dir(Path(args.ceremony))
    operator = (
        check_raw_address(args.operator)
        if ":" in args.operator
        else raw_from_friendly(args.operator)
    )
    if not operator.startswith("-1:"):
        raise lib.OpsError(f"the operator wallet {operator} is not in the masterchain")
    if getattr(args, "quantum_owner", None) or getattr(args, "owner_wallet", None):
        return offline_owner_pool(args, global_id, name, ceremony, operator)
    previous = previous_wallets(args)
    # One step under the records lock, as the registration of an offline owner is:
    # the checks are made with the lock held, so neither command writes between the
    # other's checks and its records. A seat marked or reserved for an offline
    # owner gets nothing from this command, not even its operator's wallet record.
    with lib.wallet_records_lock(ceremony):
        coordinator_key_only(ceremony, name, f"pool without --quantum-owner for {name}")
        owner_reservation_is_this_key(ceremony, name)
        # Before the first record: a refused registration reserves no operator wallet.
        if owner_key_would_be_new(ceremony, name):
            refuse_new_main_network_owner_key(ceremony, name, global_id)
        record_fresh_wallets(ceremony, {f"op-{name}": operator}, previous)
        owner = ensure_pool_owner(args, name, global_id, previous)
        pool = pool_address(single_nominator_code(args.tos_root), owner, operator)
        record_pool(ceremony, name, pool, owner, operator)
    result = {
        "name": name,
        "validator_id": pool.split(":")[1],
        "pool": pool,
        "owner": owner,
        "operator": operator,
    }
    print(json.dumps(result, indent=2))
    return result


def pool_holds_a_stake(operations, pool: str, stake_nanotos: int) -> None:
    """The pool holds a stake above its storage reserve, read on both validators.

    Staged funding (owner decision 68): onboarding sends one stake; the second unit
    follows election 1 (second-unit), so a pool never holds two before then."""
    available = operations.balance(pool) - POOL_STORAGE_NANOTOS
    if available < stake_nanotos:
        raise lib.OpsError(
            f"the pool holds {available / NANO:.9f} TOS above its reserve, less than a stake "
            f"of {stake_nanotos / NANO:.9f}"
        )


def staking_readiness(operations, host, pool: str, stake_nanotos: int) -> None:
    """Ready to stand: the pool holds a stake and the node signs for the pool."""
    pool_holds_a_stake(operations, pool, stake_nanotos)
    check_custody(host, pool)


# The steps a seat's onboarding journals as STEP-NAME, in the commands that run
# them: onboard (either form), promote and second-unit.
ONBOARDING_STEP_NAMES = (
    "fund-op",
    "fund-owner",
    "activate-owner",
    "deploy-pool",
    "principal",
    "fund-promote",
    "fund-second",
    "principal2",
)


def onboarding_step_plans(ceremony: Path, profile: dict, name: str, step: str) -> list[dict]:
    """What STEP-NAME is for seat NAME as it is recorded now: who pays whom how
    much, as the step's own command would journal it (fund, owner_transfer,
    host_operation, offline_owner_order). More than one plan where the step has
    more than one form: a pool is deployed from its team host's operator wallet or
    by its owner. Empty for a step the seat does not have.

    It is what a settled record under that name is compared with before anything
    is done on its account (Operations.settled_as); the amounts are the seat's own
    (lib.pool_amounts): a pool that began as a standby was funded without a
    principal and got a seat's principal at its promotion."""
    if step not in ONBOARDING_STEP_NAMES:
        raise lib.OpsError(f"{step}-{name} is no step of a seat's onboarding")
    ceremony = Path(ceremony)
    entry = read_pools(ceremony).get(name) or {}
    if not all(entry.get(k) for k in ("pool", "owner", "operator")):
        raise lib.OpsError(f"{ceremony / POOLS_FILE} records no staking pool for {name}")
    pool, owner, operator = entry["pool"], entry["owner"], entry["operator"]
    offline = seat_owner_kind(ceremony, name) == ops.OWNER_KIND_OFFLINE
    account = pool.split(":")[1].lower()
    began_as_standby = account in standby_validator_ids(ceremony)
    team = genesis_staking_account(ceremony, pool) == "team"
    amounts = lib.pool_amounts(profile, team, began_as_standby)
    seat_principal = lib.pool_amounts(profile, team)["principal"]

    def from_bootstrap(to: str, value: int) -> dict:
        return {"kind": "fund", "wallet": BOOTSTRAP_WALLET, "destination": to, "value": value}

    def from_owner(kind: str, order: str, value: int) -> dict:
        if not offline:
            return {"kind": kind, "wallet": owner, "destination": pool, "value": value}
        return {
            "kind": owner_orders.ORDERS[order][1],
            "wallet": owner,
            "destination": pool,
            "value": value,
            "name": name,
            "signer": ops.OFFLINE_SIGNER,
            "owner_wallet": entry.get("owner_wallet"),
            "order": order,
            "order_args": {"pool": name, "amount_nanotos": value},
        }

    def to_owner(value: int) -> list[dict]:
        """The bootstrap wallet's payment or, for an offline owner, the money another
        wallet brought there (observe_owner_funding)."""
        seen = [owner_funded_plan(owner, value)] if offline else []
        return [from_bootstrap(owner, value), *seen]

    if step == "fund-op":
        return [from_bootstrap(operator, amounts["operator_funding"])]
    if step == "fund-owner":
        return to_owner(amounts["owner_funding"])
    if step == "fund-promote":
        return [from_bootstrap(owner, seat_principal)] if began_as_standby else []
    if step == "fund-second":
        return to_owner(amounts["second_unit"])
    if step == "activate-owner":
        # An offline owner's wallet deploys itself with its first order.
        if offline:
            return []
        return [{"kind": "activate-owner", "wallet": owner, "destination": owner, "value": 0}]
    if step == "deploy-pool":
        from_host = {
            "kind": "deploy-pool",
            "wallet": operator,
            "destination": pool,
            "value": amounts["deploy"],
            "owner": owner,
        }
        return [from_host, from_owner(OWNER_DEPLOY_KIND, "deploy-pool", amounts["deploy"])]
    if step == "principal":
        return [from_owner("principal", "deposit", seat_principal)]
    return [from_owner("principal", "deposit", amounts["second_unit"])]


def step_states(args: argparse.Namespace, operations: ops.Operations, profile: dict | None = None):
    """state(name, step): the state of the newest attempt of NAME's onboarding step
    (None without a record), for whoever decides something by it.

    "settled" is answered only for a record that is the step its name says
    (onboarding_step_plans, Operations.settled_as); a settled record under that
    name that is anything else is a refusal that names it and what differs. The
    profile is read once, and only when a settled record has to be compared."""
    ceremony = Path(args.ceremony)
    known = {"profile": profile}

    def state(name: str, step: str) -> str | None:
        label = f"{step}-{name}"
        journal = operations.journal
        found = ops.state_of(journal.record(journal.newest(label)))
        if found == "settled":
            if known["profile"] is None:
                known["profile"] = lib.load_profile(getattr(args, "profile", lib.PROFILE_PATH))
            plans = onboarding_step_plans(ceremony, known["profile"], name, step)
            operations.settled_as(label, plans)
        return found

    return state


def onboarding_state(
    args: argparse.Namespace,
    operations: ops.Operations,
    name: str,
    step: str,
    profile: dict | None = None,
) -> str | None:
    """step_states for one question."""
    return step_states(args, operations, profile)(name, step)


def journal_steps(
    args: argparse.Namespace, operations: ops.Operations, name: str, profile: dict | None = None
):
    """(step, settled, require) for one validator's onboarding."""
    state = step_states(args, operations, profile)
    suffix = f"-{name}"

    def step(text: str) -> None:
        print(f"== {name}: {text}", flush=True)

    def settled(step: str) -> bool:
        """Whether a step's newest attempt is settled (a retried step is its
        successor) and is that step (step_states)."""
        if not step.endswith(suffix):
            raise lib.OpsError(f"{step} is not a step of {name}")
        return state(name, step[: -len(suffix)]) == "settled"

    def require(op_id: str) -> None:
        if not settled(op_id):
            raise lib.OpsError(f"operation {op_id} is not settled")

    return step, settled, require


# The bootstrap wallet's payments of a seat's onboarding: step -> who is paid, which
# of the pool's amounts (lib.pool_amounts), and the label the wallet is recorded by.
ONBOARDING_FUNDINGS = {
    "fund-op": ("operator", "operator_funding", "op"),
    "fund-owner": ("owner", "owner_funding", "pool-owner"),
    "fund-second": ("owner", "second_unit", "pool-owner"),
}


def onboarding_funding(
    step: str, name: str, amounts: dict, operator: str | None = None, owner: str | None = None
) -> tuple[str, str, int, str]:
    """(operation, destination, nanotos, label) of one of NAME's onboarding
    fundings: the one place that names them, for the command that sends it
    (fund_from_bootstrap) and for whoever asks whether that command would."""
    role, amount, label = ONBOARDING_FUNDINGS[step]
    to = operator if role == "operator" else owner
    if to is None:
        raise lib.OpsError(f"{step}-{name} pays the {role}, which was not given")
    return f"{step}-{name}", to, amounts[amount], f"{label}-{name}"


def fund_from_bootstrap(
    args: argparse.Namespace,
    operations: ops.Operations,
    global_id: int,
    steps,
    op_id: str,
    to: str,
    nanotos: int,
    label: str,
) -> None:
    step, settled, _ = steps
    if not settled(op_id):
        step(f"{op_id}: {nanotos / NANO:.9f} TOS from the bootstrap wallet")
    fund(
        argparse.Namespace(
            ceremony=args.ceremony,
            tos_root=args.tos_root,
            fift=args.fift,
            to=to,
            amount=nanotos_text(nanotos),
            label=label,
            op_id=op_id,
            dry_run=False,
        ),
        operations,
        global_id,
    )


def owner_funded_plan(owner: str, value: int) -> dict:
    """What a record of observe_owner_funding says of who holds how much. It names the
    owner as its own wallet: no message was sent by anything here."""
    return {
        "kind": ops.OWNER_FUNDED_KIND,
        "wallet": owner,
        "destination": owner,
        "value": value,
    }


def owner_funded_elsewhere(args: argparse.Namespace, operations: ops.Operations, step: str) -> bool:
    """Whether this funding of an offline owner is not the bootstrap wallet's: asked for
    with --owner-funded, or recorded so by an earlier run.

    A payment of the bootstrap wallet that is recorded and not settled is never
    passed over in silence: with --owner-funded it is refused, so that the owner is
    not paid from two wallets."""
    asked = bool(getattr(args, "owner_funded", False))
    record = operations.journal.record(operations.journal.newest(step))
    if record is None:
        return asked
    if record.get("kind") == ops.OWNER_FUNDED_KIND:
        return True
    if asked and ops.state_of(record) != "settled":
        raise lib.OpsError(
            f"--owner-funded: {record['id']} is recorded as the bootstrap wallet's payment and "
            f"is {ops.state_of(record)}: finish that payment without --owner-funded; nothing "
            "was signed or sent"
        )
    return False


def step_is_second_unit(op_id: str, name: str) -> bool:
    return ops.ATTEMPT.match(op_id).group("step") == f"{SECOND_FUND_STEP}-{name}"


def observe_owner_funding(
    operations: ops.Operations, name: str, owner: str, op_id: str, value: int, steps
) -> None:
    """A funding of NAME's offline owner that another wallet paid (--owner-funded):
    recorded as settled once both validators show that the owner holds the amount.
    Nothing is signed or sent.

    The owner's address must be established as for a payment from here, and the line
    names the check that counted: after this step the owner is a wallet that was paid
    (ops.first_payment). The owner's newest transaction is the evidence. Later steps
    spend only what the owner then holds, so money that leaves it meanwhile stops them."""
    step = steps[0]
    if operations.settled_as(op_id, [owner_funded_plan(owner, value)]) is not None:
        return
    with operations.journal.lock(owner):
        operations.check_network()
        check = operations.offline_owner_guard({"destination": owner}, "recorded")
        if check is None:
            raise lib.OpsError(f"{owner} is not the recorded offline owner of {name}")
        # Again under the lock: another run may have recorded a payment meanwhile.
        seen = operations.journal.record(operations.journal.newest(op_id))
        if seen is not None:
            if operations.settled_as(op_id, [owner_funded_plan(owner, value)]) is not None:
                return
            raise lib.OpsError(
                f"{seen['id']} is {seen.get('kind')} and {ops.state_of(seen)} by now; run this "
                "command again. Nothing was recorded"
            )
        operations.journal.appendable(op_id)
        head, balance = operations.holdings(owner)
        needed = value
        if step_is_second_unit(op_id, name):
            # The deposit alone: the owner also keeps what a withdrawal costs (owner_keeps).
            needed += OWNER_MESSAGE_NANOTOS + 2 * (ops.FEE_ALLOWANCE_NANOTOS // 10)
        if balance < needed:
            # An owner that is active pays for running its code and for storage out of
            # what arrives: the exact difference would leave it short again.
            missing = needed - balance + ops.FEE_ALLOWANCE_NANOTOS // 10
            # A payment that is under way from another wallet recorded here comes first.
            for record in operations.journal.all():
                if (
                    record
                    and record.get("destination") == owner
                    and record.get("state") in ops.UNFINISHED_STATES
                ):
                    raise lib.OpsError(
                        f"--owner-funded: operation {record['id']} of {record.get('wallet')} pays "
                        f"{owner} and is unfinished ({record['state']}): finish it first, by its "
                        "own command. Pay nothing more now; nothing was recorded for this step"
                    )
            raise lib.OpsError(
                f"--owner-funded: {name}'s owner {owner} holds {balance / NANO:.9f} TOS, less "
                f"than the {nanotos_text(needed)} of {op_id}: {nanotos_text(missing)} TOS "
                "are missing, with the fees of the payment's arrival. First find out what became of any payment that the funding wallet "
                "already signed for it: one under way is not paid again. Then pay what is missing "
                "by the owner's identity file and run this command again. Nothing was recorded "
                "for this step"
            )
        if head is None:
            raise lib.OpsError(
                f"--owner-funded: {name}'s owner {owner} holds the {nanotos_text(needed)} TOS of "
                f"{op_id}, but no transaction of it is seen yet: pay nothing more, run this "
                "command again. Nothing was recorded for this step"
            )
        entry = dict(owner_funded_plan(owner, value), name=name, state="settled")
        entry[ops.OWNER_IDENTITY_CHECK_FIELD] = check
        entry["evidence"] = {
            "wallet_tx": head["hash"],
            "wallet_tx_lt": head["lt"],
            "observed_nanotos": balance,
        }
        operations.journal.append(op_id, entry)
    step(f"{op_id}: the owner holds {balance / NANO:.9f} TOS, paid by another wallet")


def fund_recorded_offline_owner(
    args: argparse.Namespace,
    operations: ops.Operations,
    global_id: int,
    name: str,
    steps,
    funding: tuple[str, str, int, str],
) -> None:
    """One funding of an offline owner (onboarding_funding): seen on chain when another
    wallet pays it, otherwise paid by the bootstrap wallet."""
    op_id, owner, value, _ = funding
    if owner_funded_elsewhere(args, operations, op_id):
        observe_owner_funding(operations, name, owner, op_id, value, steps)
    else:
        fund_from_bootstrap(args, operations, global_id, steps, *funding)


def fund_and_activate_owner(
    args: argparse.Namespace,
    operations: ops.Operations,
    global_id: int,
    name: str,
    owner: str,
    previous: list,
    amounts: dict,
    steps,
) -> int:
    """fund-owner- (principal, reserve and the pool deployment from the bootstrap
    wallet) and activate-owner-.

    The pool's owner holds the stake principal and is the only role that can take
    it out. Its key was made here before genesis and never leaves this machine;
    the operator wallet on the host is only the pool's validator role. Returns
    the principal."""
    step, settled, require = steps
    ceremony = Path(args.ceremony)
    # An offline owner wallet deploys itself with its first order: it has no
    # activation step, and no key is made for it here.
    owner_operation(ceremony, name, f"activate-owner-{name}")
    if ensure_pool_owner(args, name, global_id, previous) != owner:
        raise lib.OpsError(f"the pool owner key of {name} is not the recorded owner {owner}")
    step(f"pool owner {owner} (key offline in the ceremony's secret/)")
    principal = amounts["principal"]
    fund_from_bootstrap(
        args,
        operations,
        global_id,
        steps,
        *onboarding_funding("fund-owner", name, amounts, owner=owner),
    )
    init_boc = pool_owner_paths(ceremony, name)["init"].read_bytes()
    if not settled(f"activate-owner-{name}"):
        step("activate the pool owner wallet")
    operations.run(
        f"activate-owner-{name}",
        owner_op_params(ceremony, name, owner),
        lambda seqno: init_boc,
        lambda decoded: None,
        lambda: require(f"fund-owner-{name}"),
    )
    return principal


def fund_offline_owner(
    args: argparse.Namespace,
    operations: ops.Operations,
    global_id: int,
    name: str,
    owner: str,
    previous: list,
    amounts: dict,
    steps,
) -> int:
    """fund-owner- for a seat whose owner signs on an offline machine: the same
    amount as for an owner key held here, to the owner wallet that the seat's public
    files name, from the bootstrap wallet or, with --owner-funded, from another one.

    No key is made and nothing is activated: the wallet deploys itself with its
    first order. Returns the principal."""
    step, settled, _ = steps
    ceremony = Path(args.ceremony)
    seat = seat_owner(ceremony, name)
    if seat.kind != ops.OWNER_KIND_OFFLINE or seat.address != owner:
        raise lib.OpsError(
            f"the offline owner of {name} is {seat.address} ({seat.kind}), not the recorded "
            f"owner {owner}; nothing was funded"
        )
    if ops.first_payment_is_due(ceremony, owner_seat_record(ceremony, name)):
        # Before the bootstrap wallet signs: the tool derives the address from the
        # identity file as it is now, whatever an earlier run established.
        establish_owner_identity(args, seat)
    else:
        # Paid already: asked again only for another file or another tool.
        owner_identity_is_current(args, seat)
    # As for a key held here: an address an earlier epoch used is not funded.
    record_fresh_wallets(ceremony, {f"pool-owner-{name}": owner}, previous)
    step(f"pool owner {owner} (signs on an offline machine; no key of it is here)")
    fund_recorded_offline_owner(
        args,
        operations,
        global_id,
        name,
        steps,
        onboarding_funding("fund-owner", name, amounts, owner=owner),
    )
    return amounts["principal"]


def fund_owner(
    args: argparse.Namespace,
    operations: ops.Operations,
    global_id: int,
    name: str,
    owner: str,
    previous: list,
    amounts: dict,
    steps,
    kind: str,
) -> int:
    """fund-owner- and, for an owner key held here, activate-owner-. Returns the
    principal."""
    fund = fund_offline_owner if kind == ops.OWNER_KIND_OFFLINE else fund_and_activate_owner
    return fund(args, operations, global_id, name, owner, previous, amounts, steps)


# The two parts of a seat's onboarding: `onboard` gives the pool its first unit of
# principal, `second-unit` its second.
FIRST_UNIT, SECOND_UNIT = "first", "second"


class OnboardingStanding(NamedTuple):
    """What the onboarding of a seat with an offline owner would do next, and
    whether it would do it now."""

    # The operation that is next, None when no step of this part is left; the
    # owner's order it is, None for a step the bootstrap wallet signs; its amount.
    step: str | None
    order: str | None
    value: int
    # Why the command refuses that step now.
    refusal: lib.OpsError | None
    # Why it cannot be said, without acting, that the step would go on now.
    held_back: str | None

    @property
    def proceeds(self) -> bool:
        return self.step is not None and self.refusal is None and self.held_back is None


def owner_holds(operations: ops.Operations, owner: str, value: int, what: str) -> None:
    """The owner must hold a deposit of `value` and its fee."""
    balance = operations.balance(owner)
    if balance < value + ops.FEE_ALLOWANCE_NANOTOS // 10:
        raise lib.OpsError(
            f"the pool owner holds {balance / NANO:.9f} TOS, less than {what} and its fee"
        )


def offline_onboarding_standing(
    args: argparse.Namespace,
    operations: ops.Operations,
    name: str,
    unit: str = FIRST_UNIT,
    profile: dict | None = None,
) -> OnboardingStanding:
    """The one answer to "would the onboarding of NAME go on now, with which step,
    and if not, why", for a seat with an offline owner: `onboard` (either form) for
    the first unit, `second-unit` for the second. The command acts on it for every
    order of the owner; whoever asks about the seat for another seat's sake only
    reads it (seats_that_can_stand).

    The steps, in the command's order: fund-op-, fund-owner-, deploy-pool- and
    principal- for the first unit, fund-second- and principal2- for the second.
    Every step the command passes on its way must be journaled with exactly the
    parameters or the plan the command would give it now (onboarding_funding,
    onboarding_order): a step that is journaled otherwise is a refusal, settled or
    not, as it is for the command. The first step that is not settled is `step`,
    and the answer is for that step alone.

    It asks the owner's tool for nothing, asks no host for anything and runs no
    other program; it reads the journal, the request directories, the seat's
    records and the chain, under the journal lock. It writes no journal line, no
    record and no request. Taking the lock creates the journal's directory and its
    empty lock file when a ceremony has none yet, as the first step of every
    command does, and nothing else.

    What cannot be known that way is answered as "not now" (`held_back`): what
    became of a request that is out; every step of the first unit while the
    ceremony records no earlier epochs (recorded_history; the main network has none),
    because the command
    checks the seat's wallets against them on every run and is told them only on
    its command line; and whether a team host that deployed the pool itself is
    ready for the principal. The command's own run holds the lock, has
    done the steps before and knows what it is about to prepare or send: its check
    (offline_onboarding_check) goes by `step`, `value` and `refusal` alone.

    Not part of it: whether the seat's group can stand and whether the next
    election leaves the time (joined_seat_may_be_funded), which the command checks
    beside it; and what belongs to one run's command line and not to the seat (the
    owner's tool and its options, the form of onboard, the earlier ceremonies)."""
    if unit not in (FIRST_UNIT, SECOND_UNIT):
        raise lib.OpsError(f"not a part of a seat's onboarding: {unit!r}")
    ceremony, journal = Path(args.ceremony), operations.journal
    step = order = None
    value = 0

    def answer(refusal=None, held_back=None) -> OnboardingStanding:
        return OnboardingStanding(step, order, value, refusal, held_back)

    def settled(op_id: str) -> bool:
        return ops.state_of(journal.record(journal.newest(op_id))) == "settled"

    try:
        if not SAFE_NAME.match(name):
            raise lib.OpsError(f"not a node name: {name!r}")
        with journal.reading(name):
            seat = seat_owner(ceremony, name)
            pool, owner, operator = recorded_staking(ceremony, name, args.tos_root)
            if seat.kind != ops.OWNER_KIND_OFFLINE:
                raise lib.OpsError(
                    f"{name}'s owner key is held on this machine: its onboarding is signed "
                    "here and has no standing of an offline owner"
                )
            # A seat's two units and no promotion: a standby has no offline owner.
            offline_owner_allowed(ceremony, name, pool, "its onboarding")
            team = genesis_staking_account(ceremony, pool) == "team"
            if profile is None:
                profile = lib.load_profile(getattr(args, "profile", lib.PROFILE_PATH))
            amounts = lib.pool_amounts(profile, team, False)
            orders = owner_orders.OwnerOrders(ceremony)
            # No key held here pays the owner or the pool, and the owner is asked
            # for nothing, unless the owner's tool derived the owner's address
            # from the identity file as it is now, on a first payment's terms
            # while that payment is due. The command asks the tool where that
            # does not hold; the tool is not asked here, so every step is "not
            # now". The record of the tool's answers is one the command appends
            # to.
            lib.check_entry(ceremony / ops.OWNER_IDENTITY_CHECKS_FILE, lib.APPENDED_FILE)
            unchecked = ops.owner_identity_unestablished(ceremony, name)
            if unchecked is not None:
                unchecked += (
                    f"; only {name}'s own command asks the owner's tool (--owner-tosctl), "
                    "which may establish it"
                )

            def funding(which: str) -> bool:
                """Whether this funding is the step that is next. A funding that is
                journaled with other parameters, or whose turn it is and which the
                bootstrap wallet would not sign now, is a refusal: the command runs
                every funding again, settled or not, and refuses with it."""
                nonlocal step, order, value
                step, to, value, label = onboarding_funding(
                    which, name, amounts, operator=operator, owner=owner
                )
                order = None
                seen = journal.record(journal.newest(step))
                if seen is not None and seen.get("kind") == ops.OWNER_FUNDED_KIND:
                    # Another wallet paid it: a settled record of this very step, or a refusal.
                    plans = onboarding_step_plans(ceremony, profile, name, which)
                    if operations.settled_as(step, plans) is None:
                        raise lib.OpsError(
                            f"{seen['id']} is {ops.state_of(seen)}: a payment by another wallet "
                            "is recorded only as settled"
                        )
                    return False
                bootstrap_may_pay(ceremony, to)
                bootstrap_not_swept(operations)
                if not operations.would_sign(step, bootstrap_fund_plan(to, value, label)):
                    return False
                if not (ceremony / "main-wallet.addr").is_file():
                    # Read when the message is signed, after everything else.
                    raise lib.OpsError(
                        f"{ceremony / 'main-wallet.addr'} is missing: the bootstrap wallet's "
                        "message cannot be signed"
                    )
                balance = operations.balance(BOOTSTRAP_WALLET)
                if balance < value + ops.FEE_ALLOWANCE_NANOTOS:
                    raise lib.OpsError(f"the bootstrap wallet holds {balance / NANO:.9f} TOS")
                return True

            def owners_order(which: str) -> PoolOrder:
                """This order of the owner, journaled with no other plan than the one
                the command would run it with now."""
                nonlocal step, order, value
                wanted = onboarding_order(which, name, pool, amounts[ONBOARDING_AMOUNTS[which]])
                step, order, value = wanted.step, wanted.order, wanted.value
                orders.planned_as(step, wanted.plan(seat))
                return wanted

            def from_the_owner() -> OnboardingStanding:
                return answer(held_back=unchecked or orders.standing(step, owner))

            if unit == SECOND_UNIT:
                if not settled(f"principal-{name}"):
                    raise lib.OpsError(f"operation principal-{name} is not settled")
                if pool.split(":")[1].lower() in vacated_validator_ids(ceremony):
                    raise lib.OpsError(
                        f"{name} was vacated: its principal is withdrawn, not topped up"
                    )
                if not settled(f"{SECOND_FUND_STEP}-{name}") and not first_election_final(
                    elector_state(operations)
                ):
                    step, value = f"{SECOND_FUND_STEP}-{name}", amounts["second_unit"]
                    raise lib.OpsError(
                        "election 1's result is not final yet: the second unit is funded "
                        "only after it"
                    )
                if funding(SECOND_FUND_STEP):
                    # Its destination is the owner: the bootstrap wallet's own
                    # guard has refused it where the address is not established.
                    return answer()
                owners_order(SECOND_PRINCIPAL_STEP)
                if not settled(step):
                    validator = seat_validator(operations, ceremony, name, pool, owner, operator)
                    verify_pool_both(operations, args.tos_root, pool, owner, operator, validator)
                    owner_keeps(operations, owner, value)
                    return from_the_owner()
                step, order, value = None, None, 0
                return answer()

            # Every run of the command checks the seat's two wallets against the
            # earlier epochs before anything else: one that an earlier epoch used,
            # or that this epoch records under another identity, is refused.
            # Without recorded epochs the check cannot be made here, and every
            # step is "not now".
            # What the command locks and may write for that is checked as its
            # writers check it.
            lib.check_entry(lib.wallet_records_lock_path(ceremony), lib.LOCK_FILE)
            history_writable(ceremony)
            for path in lib.record_paths(ceremony / lib.WALLETS_FILE):
                lib.check_entry(path, lib.RECORD_FILE)
            history = recorded_history(ceremony)
            labels = {f"op-{name}": operator, f"pool-owner-{name}": owner}
            wallets_recordable(ceremony, labels, history or [])
            if history is None and operations.global_id != lib.MAINNET_GLOBAL_ID:
                # The main network is never reset: no earlier epoch of it exists.
                unchecked = unchecked or (
                    f"this ceremony records no earlier epochs ({HISTORY_FILE}): whether one "
                    f"of them used a wallet of {name} is told only to its own onboarding "
                    "(--previous-ceremony), which records them"
                )
            for which in ("fund-op", "fund-owner"):
                if funding(which):
                    return answer(held_back=unchecked)
            step, order, value = f"deploy-pool-{name}", "deploy-pool", amounts["deploy"]
            earlier = journal.record(journal.newest(step))
            from_its_host = earlier is not None and earlier.get("kind") != OWNER_DEPLOY_KIND
            if from_its_host and not settled(step):
                raise lib.OpsError(
                    f"{journal.newest(step)} is a deployment from the operator wallet on "
                    f"{name}'s team host that is {ops.state_of(earlier)}: only a run of "
                    "onboard on that host says how it goes on"
                )
            if not from_its_host:
                # A host only its operator touches: the form of onboard in which the
                # owner deploys the pool, with that form's own condition for the team's.
                if team:
                    team_operator_run_factors(profile)
            if earlier is None and operations.state(pool) == "active":
                # Deployed already, and by no operation here: no order is needed.
                verify_pool_both(operations, args.tos_root, pool, owner, operator)
            elif not from_its_host:
                owners_order("deploy-pool")
                if not settled(step):
                    owner_keeps(
                        operations,
                        owner,
                        value + amounts["principal"] + ops.FEE_ALLOWANCE_NANOTOS // 10,
                    )
                    return from_the_owner()
            owners_order("principal")
            if settled(step):
                step, order, value = None, None, 0
                return answer()
            verify_pool_both(operations, args.tos_root, pool, owner, operator)
            owner_holds(operations, owner, value, "the principal")
            if from_its_host:
                return answer(
                    held_back=unchecked
                    or f"{name}'s pool was deployed from its team host: whether that "
                    "host is ready for the principal is seen only by a run of onboard on it"
                )
            return from_the_owner()
    except lib.OpsError as exc:
        return answer(refusal=exc)


def offline_principal_to_come(
    args: argparse.Namespace, operations: ops.Operations, name: str, own: bool = False
) -> bool:
    """Whether the first principal of a seat with an offline owner can be counted
    on before it has settled: only while the seat's own onboarding, run now, would
    ask the owner for exactly that deposit (offline_onboarding_standing). With `own`
    the asking run is that onboarding: what only holds back those who ask for
    another seat's sake is its own business (offline_onboarding_check)."""
    standing = offline_onboarding_standing(args, operations, name)
    if own:
        return standing.refusal is None and standing.step == f"principal-{name}"
    return standing.proceeds and standing.step == f"principal-{name}"


def offline_onboarding_check(
    args: argparse.Namespace,
    operations: ops.Operations,
    name: str,
    unit: str,
    step: str,
    value: int,
    profile: dict | None,
) -> None:
    """The check of a run of NAME's onboarding, before a request of the owner's
    order `step` is prepared and before its signed order is sent: the onboarding's
    standing, asked now, must name this step and this amount and refuse nothing.
    What holds the step back for those who only ask is this run's own business: the
    owner's orders decide under the same lock what is prepared and what is sent."""
    now = offline_onboarding_standing(args, operations, name, unit, profile)
    if now.step != step:
        if now.step is not None:
            # A step before this one is still to be done.
            raise lib.OpsError(f"operation {now.step} is not settled")
        if now.refusal is not None:
            raise now.refusal
        raise lib.OpsError(
            f"{step} is not what {name}'s onboarding would do now; run this command again"
        )
    if now.refusal is not None:
        raise now.refusal
    if now.value != value:
        raise lib.OpsError(
            f"{step} would move {now.value} nanotos now, not the {value} of this run; run "
            "this command again"
        )


def send_principal(
    args: argparse.Namespace,
    operations: ops.Operations,
    global_id: int,
    name: str,
    pool: str,
    owner: str,
    operator: str,
    principal: int,
    steps,
    validator: str | None = None,
    operation: str | None = None,
    profile: dict | None = None,
) -> None:
    """principal-: the owner sends the stake principal to the verified pool. The
    pool's validator role must be `operator`, unless `validator` names another
    (seat_validator: a promotion serves a seat that may have moved).

    For a seat with an offline owner the owner's tool carries the deposit out, as
    part of the command `operation`, while the onboarding's standing names this
    step and refuses nothing (offline_onboarding_check)."""
    step, settled, require = steps
    offline = seat_owner_kind(Path(args.ceremony), name) == ops.OWNER_KIND_OFFLINE

    def principal_prerequisites() -> None:
        require(f"fund-owner-{name}")
        require(f"activate-owner-{name}")
        verify_pool_both(operations, args.tos_root, pool, owner, operator, validator)
        joined_seat_may_be_funded(args, operations, pool, signing=True)
        balance = operations.balance(owner)
        if balance < principal + ops.FEE_ALLOWANCE_NANOTOS // 10:
            raise lib.OpsError(
                f"the pool owner holds {balance / NANO:.9f} TOS, less than the principal and its fee"
            )

    def offline_prerequisites() -> None:
        if validator is not None:
            raise lib.OpsError(
                f"principal-{name} of an offline owner goes to the pool of its recorded "
                f"operator, not to one whose validator role is {validator}"
            )
        offline_onboarding_check(
            args, operations, name, FIRST_UNIT, f"principal-{name}", principal, profile
        )
        joined_seat_may_be_funded(args, operations, pool, signing=True)

    if not settled(f"principal-{name}"):
        joined_seat_may_be_funded(args, operations, pool)
        step(f"the pool owner sends the principal, {principal // NANO} TOS, to the pool")
    if offline:
        onboarding_order("principal", name, pool, principal).run(
            args, operations, operation or f"principal-{name}", offline_prerequisites
        )
    else:
        owner_transfer(
            args,
            operations,
            global_id,
            name,
            f"principal-{name}",
            "principal",
            pool,
            principal,
            None,
            principal_prerequisites,
        )
    record_pool(Path(args.ceremony), name, principal_sent=True)


def onboard(
    args: argparse.Namespace, operations: ops.Operations, global_id: int, profile: dict
) -> None:
    """A team-operated host, over SSH: the coordinator runs the host-side steps too."""
    name = args.name
    if not SAFE_NAME.match(name):
        raise lib.OpsError(f"not a node name: {name!r}")
    ceremony = Path(args.ceremony)
    # For an offline owner, first of all: what became of a request that is out.
    owner_kind = offline_owner_look(
        args, operations, name, "onboard", [f"deploy-pool-{name}", f"principal-{name}"]
    )
    before_an_offline_owner_is_funded(args, name, owner_kind)
    previous = previous_wallets(args)
    if owner_kind == ops.OWNER_KIND_OFFLINE:
        previous = seat_history(ceremony, previous)
    elections = profile["elections"]
    pool, owner, operator = recorded_staking(ceremony, name, args.tos_root)
    role = genesis_staking_account(ceremony, pool)
    if pool.split(":")[1].lower() in joined_validator_ids(ceremony):
        raise lib.OpsError(
            f"{name} joined after genesis: onboard it with --no-host, so no election task "
            "starts before its whole group has its principals"
        )
    amounts = lib.pool_amounts(profile, role == "team", role == "standby")
    host = Host(args.host, args.ssh_key)
    scripts = vh.names(host).scripts
    steps = journal_steps(args, operations, name, profile)
    step, settled, require = steps

    step("operator tool")
    last = (
        host.run(f"{scripts}/init-operator.sh --name {shlex.quote(name)}").strip().splitlines()[-1]
    )
    on_host = raw_from_friendly(last.split()[1])
    # The pool, and with it the genesis validator id, derives from the operator
    # wallet recorded before genesis; a host with another wallet cannot stake for it.
    if on_host != operator:
        raise lib.OpsError(
            f"the host's op-{name} is {on_host}, not the recorded operator wallet {operator} "
            "the pool was derived from"
        )
    step(f"operator wallet {operator}, staking pool {pool}")
    record_fresh_wallets(ceremony, {f"op-{name}": operator}, previous)
    if role == "team":
        # Before any value moves: a tosctl that rejects the team's max factor would
        # stake this pool with a capped one and cut the team's weight.
        step(f"the host's tosctl accepts max factor {amounts['max_factor']}")
        vh.check_tosctl_max_factor(host, amounts["max_factor"], amounts["stake"] // NANO)
    # Also before any value moves: the election task's command for this pool, checked
    # against what enable-elections.sh accepts, so a stake/role mismatch can never
    # leave a funded and deployed pool without its election task.
    vh.check_onboard_permission(host, name, args)
    enable_command = enable_elections_command(name, role, amounts, profile)
    operations.check_network()

    fund_from_bootstrap(
        args,
        operations,
        global_id,
        steps,
        *onboarding_funding("fund-op", name, amounts, operator=operator),
    )
    if operations.state(operator) != "active":
        # No value moves: the wallet deploys itself from its own credit.
        step("activate the operator wallet")
        host.tosctl(f"wallet activate --name op-{name}", 150)
        operations.both(lambda node: Chain(node.url, node.rpc).wait_active(operator))

    principal = fund_owner(
        args, operations, global_id, name, owner, previous, amounts, steps, owner_kind
    )

    pool_init_b64 = base64.b64encode(
        lib.serialize_boc(pool_state_init(single_nominator_code(args.tos_root), owner, operator))
    ).decode()

    def pool_deployed(operations_, record, delivery, evidence):
        return pool_deployment_outcome(operations_, args.tos_root, pool, owner, operator, evidence)

    if not settled(f"deploy-pool-{name}"):
        step(f"deploy the pool {pool} with {elections['pool_deploy_tos']} TOS")
    host_operation(
        operations,
        host,
        name,
        f"deploy-pool-{name}",
        "deploy-pool",
        operator,
        pool,
        amounts["deploy"],
        state_init_b64=pool_init_b64,
        expect=pool_deployed,
        extra={"owner": owner},
    )
    pending = configure_pool(host, name, pool, owner, step)

    if role == "standby":
        # No principal until promotion: the election task stays idle.
        step("readiness: the standby pool holds no principal, the node bound to the pool")
        standby_pool_unfunded(operations, pool, profile)
        check_custody(host, pool)
    else:
        send_principal(
            args,
            operations,
            global_id,
            name,
            pool,
            owner,
            operator,
            principal,
            steps,
            operation="onboard",
            profile=profile,
        )
        step(f"readiness: a {role} stake in the pool, the node bound to the pool")
        staking_readiness(operations, host, pool, amounts["stake"])

    step(
        f"election task, a fixed stake of {amounts['stake'] // NANO} TOS, "
        f"max factor {amounts['max_factor']}"
    )
    created = vh.finish_binding(host, name, pool, owner, step, pending)
    enable_command += vh.activation_option(host, name, args, created)
    print(host.run(enable_command), end="")
    # Written only now: custody checked and the election task enabled. A standby
    # onboarded over SSH is ready for promotion only with this record.
    _append_jsonl(
        ceremony,
        ONBOARD_COMPLETE_FILE,
        {"name": name, "pool": pool, "operator": operator, "role": role, "utc": int(time.time())},
    )
    step("done")


def enable_elections_command(name: str, role: str, amounts: dict, profile: dict) -> str:
    """The host's enable-elections.sh command for a pool, refused here (before any
    funding) unless enable-elections.sh would accept that stake for that role: every
    pool stakes a seat's unit; a standby pool's task runs with --standby (it needs the
    lite server) and stays idle until promotion funds the pool."""
    e = profile["elections"]
    stake = amounts["stake"] // NANO
    unit = int(e["stake_tos"])
    scripts = host_naming.for_kind(lib.network_kind(profile)).scripts
    base = f"{scripts}/enable-elections.sh --name {shlex.quote(name)}"
    if role == "standby":
        if stake != unit or amounts["principal"] != 0:
            raise lib.OpsError(
                f"{name} is a standby pool: it gets no principal and its task stakes a seat's "
                f"unit {unit} once promoted, not {stake} TOS"
            )
        return f"{base} --standby --max-factor {amounts['max_factor']}"
    if stake < unit:
        raise lib.OpsError(
            f"{name} is a {role} pool but its stake {stake} TOS is below elections.stake_tos "
            f"{unit}: enable-elections.sh would refuse it"
        )
    return f"{base} --stake-tos {stake} --max-factor {amounts['max_factor']}"


# ---------------------------------------------------------------- onboard, operator-run host

# The pool deployment of an operator-run host: the owner, not the operator wallet,
# sends the pool's StateInit, so every value movement of onboarding is signed and
# journaled here and the operator has nothing to do until it is complete.
OWNER_DEPLOY_KIND = "owner-deploy-pool"
POOL_DEPLOY_KINDS = ("deploy-pool", OWNER_DEPLOY_KIND)
# What onboard --no-host exits with when its own steps are done and the
# operator's are not visible on chain yet: not a failure, not done either.
WAITING_EXIT = 3


class WaitingForSeats(lib.OpsError):
    """A joined seat's principal waits for its group or for an election to close."""


class WaitingForOperator(lib.OpsError):
    """The coordinator's steps are complete; the operator's are not on chain yet."""


def onboard_mode(args: argparse.Namespace) -> str:
    """'no-host' or 'ssh': exactly one of --no-host and --host with --ssh-key."""
    host, key = getattr(args, "host", None), getattr(args, "ssh_key", None)
    if getattr(args, "no_host", False):
        if host or key:
            raise lib.OpsError("--no-host takes no --host or --ssh-key: nothing logs in")
        return "no-host"
    if getattr(args, "team_operator_run", False):
        raise lib.OpsError("--team-operator-run goes with --no-host: nothing logs in")
    if not (host and key):
        raise lib.OpsError(
            "onboard needs --host and --ssh-key (a team-operated host) or --no-host "
            "(a host only its operator touches)"
        )
    return "ssh"


def operator_command(
    name: str, pool: str, owner: str, standby: bool = False, kind: str = lib.KIND_TESTNET
) -> str:
    scripts = host_naming.for_kind(kind).scripts
    return (
        f"sudo python3 {scripts}/tos-operator.py onboard --name {name} "
        f"--pool={pool} --owner={owner}" + (" --standby" if standby else "")
    )


def owner_deploys_pool(
    args: argparse.Namespace,
    operations: ops.Operations,
    global_id: int,
    name: str,
    pool: str,
    owner: str,
    operator: str,
    deploy_nanotos: int,
    principal: int,
    steps,
    owner_kind: str = ops.OWNER_KIND_COORDINATOR,
    profile: dict | None = None,
) -> None:
    """deploy-pool-: the owner sends the pool's StateInit with `deploy_nanotos`.

    The pool's address is the hash of that StateInit (the pinned code and the two
    roles), so whoever sends it creates exactly this pool; the contract accepts an
    empty-body message from any sender. Skipped when the step was already settled
    by the operator wallet (a host onboarded over SSH). When the newest attempt is
    a failed operator-wallet deployment, the owner's deployment is its successor
    attempt, naming it as predecessor; any other operator-wallet attempt refuses.

    An offline owner deploys the pool by an order of its own tool, while the
    onboarding's standing names this step and refuses nothing
    (offline_onboarding_check); it does not take over a failed operator-wallet
    deployment."""
    step, settled, require = steps
    op_id = f"deploy-pool-{name}"
    offline = owner_kind == ops.OWNER_KIND_OFFLINE
    journal = operations.journal
    earlier = journal.record(journal.newest(op_id))
    replaces = None
    if earlier is not None and earlier.get("kind") != OWNER_DEPLOY_KIND:
        state = ops.state_of(earlier)
        if state == "settled" and settled(op_id):
            # Taken as done, as the deployment of this pool from its team host.
            return
        if state == "failed" and offline:
            raise lib.OpsError(
                f"{earlier['id']} is an operator-wallet deployment that failed, and {name}'s "
                "owner signs offline: its order does not succeed an attempt of another "
                f"wallet. Start another attempt of it with `retry --step {op_id} --reason "
                "TEXT` and finish it with `onboard --host --ssh-key` on its team host"
            )
        if state != "failed":
            how = (
                "it was never signed: finish it with `onboard --host --ssh-key` on the team "
                "host it was started for"
                if state == "planned"
                else "run `tos-elections.py reconcile`, then `record --id "
                f"{earlier['id']} --settled --hint TX` or `--failed FORM`, or `resubmit --id "
                f"{earlier['id']}`"
            )
            raise lib.OpsError(
                f"{earlier['id']} is an operator-wallet deployment that is {state}; {how}; "
                "then run onboard --no-host again"
            )
        replaces = earlier["id"]
    code = single_nominator_code(args.tos_root)
    state_init = pool_state_init(code, owner, operator)
    if pool_address(code, owner, operator) != pool:
        raise lib.OpsError(f"{pool} is not the pool of owner {owner} and validator {operator}")

    if (earlier is None or replaces) and operations.state(pool) == "active":
        # Deployed already, and not by an operation here: nothing of ours moved.
        # Its code and roles must be the expected ones; nothing more is sent.
        verify_pool_both(operations, args.tos_root, pool, owner, operator)
        step(f"the pool {pool} is already deployed with the pinned code and roles")
        return

    def prerequisites() -> None:
        require(f"activate-owner-{name}")
        if operations.state(owner) != "active":
            raise lib.OpsError(f"the pool owner {owner} is not active on both validators")
        # The owner pays the deployment and still the principal, both fees and a
        # withdrawal message afterwards.
        owner_keeps(operations, owner, deploy_nanotos + principal + ops.FEE_ALLOWANCE_NANOTOS // 10)

    def offline_prerequisites() -> None:
        # The wallet deploys itself with this order: it has no activation step and
        # is not active before.
        offline_onboarding_check(args, operations, name, FIRST_UNIT, op_id, deploy_nanotos, profile)

    def deployed(operations_, record, delivery, evidence):
        return pool_deployment_outcome(operations_, args.tos_root, pool, owner, operator, evidence)

    def succeed_failed_attempt(params: dict) -> None:
        # The failed operator-wallet attempt cannot run again without the host;
        # the owner's deployment becomes the step's next attempt.
        if replaces is None:
            return
        successor = operations.successor_with(
            op_id,
            params,
            f"{replaces} (operator wallet) failed; the owner deploys the pool of an "
            "operator-run host",
            from_kinds=("deploy-pool",),
        )
        step(f"{successor['id']} succeeds the failed {replaces}")

    if not settled(op_id):
        step(f"the pool owner deploys the pool {pool} with {deploy_nanotos / NANO:.9f} TOS")
    if offline:
        # The tool makes the pool's StateInit from the owner's identity file; the
        # pool it states is compared with this one before the owner sees a request.
        onboarding_order("deploy-pool", name, pool, deploy_nanotos).run(
            args, operations, "onboard --no-host", offline_prerequisites
        )
        return
    with tempfile.TemporaryDirectory(prefix="pool-init-") as work:
        init = Path(work) / "pool-state-init.boc"
        init.write_bytes(lib.serialize_boc(state_init))
        owner_transfer(
            args,
            operations,
            global_id,
            name,
            op_id,
            OWNER_DEPLOY_KIND,
            pool,
            deploy_nanotos,
            None,
            prerequisites,
            {"owner": owner, "operator": operator},
            expect=deployed,
            bounce=False,
            init=init,
            before_run=succeed_failed_attempt,
        )


def team_operator_run_factors(profile: dict) -> None:
    """The team pool is onboarded without access to its host only while its own
    stake factor equals an external pool's: the host runs tos-operator.py
    onboard, which stakes with an external pool's factor."""
    own = lib.tosctl_max_factor(profile)
    external = lib.tosctl_max_factor(profile, "external_max_factor")
    if own != external:
        raise lib.OpsError(
            f"--team-operator-run needs elections.max_factor ({own}) to equal "
            f"elections.external_max_factor ({external}): the host-side step sets the "
            "election task to an external pool's factor"
        )


def onboard_external(
    args: argparse.Namespace, operations: ops.Operations, global_id: int, profile: dict
) -> dict:
    """A host only its operator touches (onboard --no-host). Nothing here opens SSH.

    The coordinator's own steps, each a journaled operation: fund-op-,
    fund-owner-, activate-owner-, deploy-pool- (from the owner) and principal-.
    Then the operator's outcome is checked from chain state on both validators
    only: the pool still has the pinned code and the two roles and holds a
    stake, and the operator wallet is active with fee money. Raises
    WaitingForOperator, naming the operator's command, until it is."""
    name = args.name
    if not SAFE_NAME.match(name):
        raise lib.OpsError(f"not a node name: {name!r}")
    ceremony = Path(args.ceremony)
    # For an offline owner, first of all: what became of a request that is out.
    owner_kind = offline_owner_look(
        args, operations, name, "onboard --no-host", [f"deploy-pool-{name}", f"principal-{name}"]
    )
    before_an_offline_owner_is_funded(args, name, owner_kind)
    previous = previous_wallets(args)
    if owner_kind == ops.OWNER_KIND_OFFLINE:
        previous = seat_history(ceremony, previous)
    elections = profile["elections"]
    pool, owner, operator = recorded_staking(ceremony, name, args.tos_root)
    role = genesis_staking_account(ceremony, pool)
    team = role == "team"
    team_operator_run = getattr(args, "team_operator_run", False)
    if team and not team_operator_run:
        raise lib.OpsError(
            f"{name}'s pool {pool} is in the genesis set: the team pool runs on a team host "
            "and is onboarded with --host and --ssh-key, not by tos-operator.py onboard "
            "(--team-operator-run, when no coordinator may log in to that host)"
        )
    if team_operator_run and not team:
        raise lib.OpsError(
            f"--team-operator-run is for the team pool only: {name}'s pool {pool} is not in "
            "the genesis set, so plain --no-host onboards it"
        )
    if team:
        team_operator_run_factors(profile)
    amounts = lib.pool_amounts(profile, team=team, standby=role == "standby")
    steps = journal_steps(args, operations, name, profile)
    step = steps[0]
    step(f"operator wallet {operator}, staking pool {pool} (operator-run host, no access)")
    record_fresh_wallets(ceremony, {f"op-{name}": operator}, previous)
    operations.check_network()

    fund_from_bootstrap(
        args,
        operations,
        global_id,
        steps,
        *onboarding_funding("fund-op", name, amounts, operator=operator),
    )
    principal = fund_owner(
        args, operations, global_id, name, owner, previous, amounts, steps, owner_kind
    )
    owner_deploys_pool(
        args,
        operations,
        global_id,
        name,
        pool,
        owner,
        operator,
        amounts["deploy"],
        principal,
        steps,
        owner_kind,
        profile,
    )
    if role == "standby":
        step("readiness on chain: the pool's code and roles, and no principal (standby)")
        verify_pool_both(operations, args.tos_root, pool, owner, operator)
        standby_pool_unfunded(operations, pool, profile)
    else:
        send_principal(
            args,
            operations,
            global_id,
            name,
            pool,
            owner,
            operator,
            principal,
            steps,
            operation="onboard --no-host",
            profile=profile,
        )
        step("readiness on chain: the pool's code, roles and its first stake")
        verify_pool_both(operations, args.tos_root, pool, owner, operator)
        pool_holds_a_stake(operations, pool, amounts["stake"])

    step("the operator's steps, read on chain")
    state = operations.state(operator)
    if state != "active":
        raise WaitingForOperator(
            f"{name}: every coordinator step is settled; the operator wallet {operator} is "
            f"{state}. Hand off to the operator, who runs on their own host:\n"
            f"  {operator_command(name, pool, owner, role == 'standby', lib.network_kind(profile))}\n"
            "then run this command again to check the result on chain"
        )
    balance = operations.balance(operator)
    floor = int(elections["stake_order_nanotos"]) + ops.FEE_ALLOWANCE_NANOTOS
    if balance < floor:
        raise lib.OpsError(
            f"the operator wallet {operator} holds {balance / NANO:.9f} TOS, less than a stake "
            f"order and its fee ({floor / NANO:.9f}); top it up from the owner (top-up)"
        )
    result = {
        "name": name,
        "pool": pool,
        "owner": owner,
        "operator": operator,
        "operator_state": state,
        "operator_nanotos": balance,
        "pool_nanotos": operations.balance(pool),
        "coordinator_steps": "settled",
        "operator_wallet": "active with fee money (read on chain)",
        "host_binding_and_election_task": "UNVERIFIED",
        "next": (
            "the node's binding to the pool and the election task are on the operator's "
            "host and are not visible on chain yet; they are verified only when the pool's "
            "stake appears in the Elector at the next election (then ConfigParam 34, "
            "sweep prerequisites)"
        ),
    }
    print(json.dumps(result, indent=2))
    step(
        "coordinator steps settled and the operator wallet is active; the host's binding and "
        "election task stay UNVERIFIED until the pool's stake appears in the Elector"
    )
    return result


# ---------------------------------------------------------------- staged funding, registry

SECOND_FUND_STEP = "fund-second"
SECOND_PRINCIPAL_STEP = "principal2"


def decode_open_election(shared, data: lib.Cell) -> dict | None:
    """The Elector's open election (elector-code.fc pack_elect: elect_at, elect_close,
    min_stake, total_stake, members keyed by the account that sent the stake,
    failed, finished), or None when there is none."""
    s = lib.Slice(data)
    if not s.bits(1):
        return None
    e = lib.Slice(s.take_ref())
    elect_at, elect_close = e.bits(32), e.bits(32)
    shared.coins(e)
    total = shared.coins(e)
    members = shared.read_dict(e, 256)
    failed, finished = bool(e.bits(1)), bool(e.bits(1))
    if not e.end():
        raise lib.OpsError("trailing data in the Elector's open election")
    return {
        "election_id": elect_at,
        "elect_close": elect_close,
        "total_stake_nanotos": total,
        "participants": {f"{k:064x}": shared.coins(v) for k, v in members.items()},
        "failed": failed,
        "finished": finished,
    }


def elector_state(operations: ops.Operations) -> dict:
    """The open election and the past election ids, as both validators serve them."""
    shared = network_check()

    def read(node):
        info = node.account(ELECTOR)
        try:
            data = lib.parse_boc(base64.b64decode(info.get("data") or "", validate=True))
        except (ValueError, lib.OpsError) as exc:
            raise ops.Unknown(f"{node.url}: Elector data unavailable: {exc}") from exc
        return {
            "open": decode_open_election(shared, data),
            "past": sorted(p["election_id"] for p in shared.decode_elector(data)["past"]),
        }

    return operations.both(read)


def first_election_final(state: dict) -> bool:
    """Election 1's result is final: the Elector finished its open election, or has
    recorded a past election (the result installed)."""
    return bool(state["past"]) or bool(state["open"] and state["open"]["finished"])


def second_unit(
    args: argparse.Namespace, operations: ops.Operations, global_id: int, profile: dict
) -> dict:
    """Staged funding (owner decision 68): the second unit of NAME's pool, only after
    election 1's result is final. fund-second-NAME (bootstrap wallet to the owner),
    then principal2-NAME (the owner to the verified pool)."""
    name = args.name
    if not SAFE_NAME.match(name):
        raise lib.OpsError(f"not a node name: {name!r}")
    # For an offline owner, first of all: what became of a request that is out.
    owner_kind = offline_owner_look(
        args, operations, name, "second-unit", [f"{SECOND_PRINCIPAL_STEP}-{name}"]
    )
    pool, owner, operator = recorded_staking(Path(args.ceremony), name, args.tos_root)
    role = genesis_staking_account(Path(args.ceremony), pool)
    amounts = lib.pool_amounts(profile, role == "team", role == "standby")
    steps = journal_steps(args, operations, name, profile)
    step, settled, require = steps
    second = amounts["second_unit"]
    if role == "standby":
        raise lib.OpsError(
            f"{name} is an unpromoted standby pool: it holds no principal and gets no second "
            "unit; promote it first (tos-elections.py promote), then it is a seat"
        )
    if pool.split(":")[1].lower() in vacated_validator_ids(Path(args.ceremony)):
        raise lib.OpsError(f"{name} was vacated: its principal is withdrawn, not topped up")
    operations.check_network()
    require(f"principal-{name}")
    if not settled(f"{SECOND_FUND_STEP}-{name}"):
        state = elector_state(operations)
        if not first_election_final(state):
            raise lib.OpsError(
                "election 1's result is not final yet (the Elector's open election is not "
                "finished and no past election is recorded): the second unit is funded "
                "only after it, so no owner can field a second pool in election 1"
            )
    if not settled(f"{SECOND_PRINCIPAL_STEP}-{name}"):
        joined_seat_may_be_funded(args, operations, pool, second=True)
    if owner_kind == ops.OWNER_KIND_OFFLINE:
        # The bootstrap wallet pays the owner again. Its keys may have changed
        # since the first payment; its address may not.
        if not settled(f"{SECOND_FUND_STEP}-{name}"):
            establish_owner_identity(args, seat_owner(Path(args.ceremony), name))
        else:
            owner_identity_is_current(args, seat_owner(Path(args.ceremony), name))
    funding = onboarding_funding(SECOND_FUND_STEP, name, amounts, owner=owner)
    if owner_kind == ops.OWNER_KIND_OFFLINE:
        fund_recorded_offline_owner(args, operations, global_id, name, steps, funding)
    else:
        fund_from_bootstrap(args, operations, global_id, steps, *funding)

    def prerequisites() -> None:
        require(f"{SECOND_FUND_STEP}-{name}")
        joined_seat_may_be_funded(args, operations, pool, second=True, signing=True)
        verify_pool_both(
            operations,
            args.tos_root,
            pool,
            owner,
            operator,
            seat_validator(operations, Path(args.ceremony), name, pool, owner, operator),
        )
        balance = operations.balance(owner)
        if balance < second + ops.FEE_ALLOWANCE_NANOTOS // 10:
            raise lib.OpsError(
                f"the pool owner holds {balance / NANO:.9f} TOS, less than the second unit "
                "and its fee"
            )

    def offline_prerequisites() -> None:
        offline_onboarding_check(
            args,
            operations,
            name,
            SECOND_UNIT,
            f"{SECOND_PRINCIPAL_STEP}-{name}",
            second,
            profile,
        )
        joined_seat_may_be_funded(args, operations, pool, second=True, signing=True)

    if not settled(f"{SECOND_PRINCIPAL_STEP}-{name}"):
        step(f"the pool owner sends the second unit, {second // NANO} TOS, to the pool")
    if owner_kind == ops.OWNER_KIND_OFFLINE:
        onboarding_order(SECOND_PRINCIPAL_STEP, name, pool, second).run(
            args, operations, "second-unit", offline_prerequisites
        )
    else:
        owner_transfer(
            args,
            operations,
            global_id,
            name,
            f"{SECOND_PRINCIPAL_STEP}-{name}",
            "principal",
            pool,
            second,
            None,
            prerequisites,
        )
    result = {
        "name": name,
        "pool": pool,
        "second_unit_nanotos": second,
        "pool_nanotos": operations.balance(pool),
    }
    print(json.dumps(result, indent=2))
    return result


def reserved_second_unit(args: argparse.Namespace, operations: ops.Operations, name: str) -> int:
    """The second unit that waits in the owner's wallet for second-unit, in nanotos.
    It is released by a second principal that is that step (step_states), or by the
    seat's complete vacancy when no such deposit is out: none is prepared after it."""
    journal = operations.journal
    state = step_states(args, operations)
    deposited = state(name, SECOND_PRINCIPAL_STEP)
    if deposited in (None, *ops.UNSENT_STATES):
        pool = read_pools(Path(args.ceremony)).get(name, {}).get("pool", "")
        if pool.split(":")[-1].lower() in vacated_validator_ids(Path(args.ceremony)):
            return 0
    funded = journal.record(journal.newest(f"{SECOND_FUND_STEP}-{name}"))
    # A signed funding may have arrived before the journal knows it.
    unsent = state(name, SECOND_FUND_STEP) in (None, "planned", "failed")
    return 0 if unsent or deposited == "settled" else funded["value"]


# A payout that takes longer leaves the pool with a unit too much, not a loss: the owner
# withdraws it.
PAYOUT_ARRIVAL_BLOCKS = 5  # the Elector and the pool are both in the masterchain


def same_principal(missing: int, value: int) -> bool:
    """Whether a return of `value` still fits what the pool lacks. Storage fees move
    that a little; a released stake or its reward moves it more."""
    return missing > 0 and abs(missing - value) <= NANO // 2


def next_return(journal: ops.Journal, name: str) -> tuple[str, dict | None]:
    """The operation that return-principal uses for NAME now: its open return, or the
    first id without a record."""
    n = 1
    while True:
        op_id = f"return-{name}-{n}"
        existing = journal.record(journal.newest(op_id))
        if existing is None or (
            existing["kind"] == "principal"
            and existing["state"] not in ("settled", "failed", owner_orders.CLOSED_MANUAL)
        ):
            return op_id, existing
        n += 1


def can_return_its_principal(
    args: argparse.Namespace, operations: ops.Operations, name: str, group: list[str]
) -> bool:
    """Whether NAME's own return-principal for this group would send its pool a stake now:
    its own checks pass, the pool lacks principal (not one the Elector still has), the
    owner can pay all of it, and the owner's gate is clear but for a planned return of that
    amount. One that is signed and has not arrived may never arrive: it does not count
    before it has settled, or was closed and is planned again."""
    try:
        pool, owner = pool_to_refill(args, operations, name)
    except lib.OpsError:
        return False
    if seat_owner_kind(Path(args.ceremony), name) == ops.OWNER_KIND_OFFLINE:
        # No message of an offline owner is signed here, and its command is the
        # only judge of what it would do: the answer is the command's own.
        return offline_return_standing(args, operations, name, group).proceeds
    missing = principal_missing(args, operations, name, pool)
    if not missing:
        return False
    op_id, existing = next_return(operations.journal, name)
    value = existing["value"] if existing else missing
    if existing:
        same_group = return_group(existing) == sorted(group)
        planned = existing["state"] == "planned"
        if not planned or not same_group or not same_principal(missing, value):
            return False
    try:
        operations.gate(owner, existing["id"] if existing else op_id)
        owner_keeps(operations, owner, value + reserved_second_unit(args, operations, name))
    except lib.OpsError:
        return False
    return True


def principal_due(args: argparse.Namespace, operations: ops.Operations, name: str, pool: str):
    """What NAME's pool must hold itself, above its reserve, in nanotos: a stake for each
    unit of principal it was given, less those the Elector has (in an election that is
    not decided yet, frozen, or as credit)."""
    # A unit counts as given only by a principal that is that step: a settled
    # record of that name that is anything else is a refusal, not a unit.
    state = step_states(args, operations)
    given = [state(name, step) == "settled" for step in ("principal", SECOND_PRINCIPAL_STEP)]
    unit = seat_unit(args)
    held = _elector_holdings(operations, pool)
    away = held["credit_nanotos"] // unit
    away += sum(1 for f in held["frozen"] if f["stake_nanotos"] >= unit)
    election = elector_state(operations)["open"]
    if election and not election["finished"]:
        away += election["participants"].get(pool.split(":")[1].lower(), 0) >= unit
    return max(sum(given) - away, 0) * unit


def due_and_liquid(
    args: argparse.Namespace, operations: ops.Operations, name: str, pool: str, choose
) -> tuple[int, int]:
    """What the pool must hold and what it does hold. A stake may move between the pool
    and the Elector while they are read, so the Elector is read on both sides of the
    balance and `choose` (min or max) takes the answer that errs on the safe side."""
    before = principal_due(args, operations, name, pool)
    liquid = operations.balance(pool) - POOL_STORAGE_NANOTOS
    return choose(before, principal_due(args, operations, name, pool)), liquid


def principal_missing(
    args: argparse.Namespace, operations: ops.Operations, name: str, pool: str
) -> int:
    """What the pool lacks of that, and 1 TOS for fees; 0 when it has it or none is due:
    a storage reserve alone is not a principal."""
    due, liquid = due_and_liquid(args, operations, name, pool, min)
    return due - liquid + NANO if due and liquid < due else 0


def keeps_its_principal(
    args: argparse.Namespace, operations: ops.Operations, name: str, pool: str, amount: int
) -> None:
    """A withdrawal of an amount takes rewards. One that would leave a pool that has its
    next stakes without them is refused: the seat would miss an election unnoticed."""
    due, liquid = due_and_liquid(args, operations, name, pool, max)
    # The pool pays its storage debt from the balance as the message arrives.
    spare = max(liquid - due - (NANO if due else 0), 0)
    if amount > spare:
        raise lib.OpsError(
            f"{pool} needs {due // NANO} TOS for its next stakes and 1 TOS for storage: at most "
            f"{spare / NANO:.9f} TOS are rewards. To take the principal out, use --all"
        )


def same_gap(
    args: argparse.Namespace,
    operations: ops.Operations,
    name: str,
    pool: str,
    value: int,
    abandon: str,
) -> None:
    """Refuse a return of `value` when the pool lacks another amount now. `abandon`
    names the command that closes a plan that was never signed."""
    missing = principal_missing(args, operations, name, pool)
    if not same_principal(missing, value):
        raise lib.OpsError(
            f"{pool} lacks {missing / NANO:.9f} TOS of its principal, not "
            f"{value / NANO:.9f}: close this plan if it was never signed "
            f"({abandon}) and run again"
        )


def return_prerequisites(
    args: argparse.Namespace,
    operations: ops.Operations,
    name: str,
    value: int,
    group: list[str],
    signing: bool,
    abandon: str = "record --abandoned",
) -> None:
    """What must hold before a principal goes back, checked before the plan, right
    before signing and before the message is sent again. `abandon` names the
    command that closes a plan that was never signed."""
    pool, owner = pool_to_refill(args, operations, name)

    def still_missing() -> None:
        same_gap(args, operations, name, pool, value, abandon)

    still_missing()
    owner_keeps(operations, owner, value + reserved_second_unit(args, operations, name))
    if signing:
        # A payout of the Elector on its way to the pool is in neither: let it arrive.
        operations.wait_blocks(PAYOUT_ARRIVAL_BLOCKS)
    joined_seat_may_be_funded(args, operations, pool, signing=signing, returning=group)
    still_missing()  # the group's reads take a while, too


def pool_to_refill(
    args: argparse.Namespace, operations: ops.Operations, name: str
) -> tuple[str, str]:
    """NAME's pool and its owner, or a refusal: the key of the recorded owner is here, the
    seat may hold a principal, and the pool on the chain has the recorded roles."""
    ceremony = Path(args.ceremony)
    pool, owner, operator = recorded_staking(ceremony, name, args.tos_root)
    kind = owner_operation(ceremony, name, "return-principal")
    # An offline owner's public files stand where a key held here is looked for:
    # seat_owner checks them, and no key of that owner is ever expected.
    signer = seat_owner(ceremony, name).address
    if signer != owner:
        raise lib.OpsError(f"the pool's recorded owner {owner} is not {signer}")
    if kind == ops.OWNER_KIND_COORDINATOR:
        key = pool_owner_paths(ceremony, name)["key"]
        if not key.is_file():
            raise lib.OpsError(f"{key} is missing: only the pool's owner returns its principal")
    account = pool.split(":")[1].lower()
    if account in standby_validator_ids(ceremony) - promoted_validator_ids(ceremony):
        raise lib.OpsError(f"{name} is an unpromoted standby pool: it holds no principal")
    vacancy = latest_states(ceremony, VACANCIES_FILE).get(account)
    if vacancy and vacancy.get("state") != "cancelled":
        raise lib.OpsError(f"{name} is vacated or being vacated: its principal stays out")
    operations.check_network()
    verify_pool_both(
        operations,
        args.tos_root,
        pool,
        owner,
        operator,
        seat_validator(operations, ceremony, name, pool, owner, operator),
    )
    return pool, owner


def return_principal(args: argparse.Namespace, operations: ops.Operations, global_id: int) -> dict:
    """The principal NAME's pool was given and does not have any more (it was
    withdrawn), from the owner back into the pool: operation return-NAME-N. The pool's
    own holdings give the amount, so a pool that has its principal gets nothing. A pool
    can stake from then on, so the rules of the first principal hold: a seat only, and
    for a seat that joined after genesis a whole group (--group names the other seats
    whose principal goes out in the same gap)."""
    name = args.name
    ceremony = Path(args.ceremony)
    if not SAFE_NAME.match(name):
        raise lib.OpsError(f"not a node name: {name!r}")
    kind = offline_owner_look(args, operations, name, "return-principal", [])
    if kind == ops.OWNER_KIND_OFFLINE:
        return offline_return_principal(args, operations)
    pool, owner, _ = recorded_staking(ceremony, name, args.tos_root)
    pools = read_pools(ceremony)
    group = sorted({name, *(args.group or [])})
    unknown = [n for n in group if n not in pools]
    if unknown:
        raise lib.OpsError(f"{ceremony / POOLS_FILE} records no pool for {', '.join(unknown)}")
    journal = operations.journal
    if onboarding_state(args, operations, name, "principal") != "settled":
        raise lib.OpsError(f"{name} never had its first principal: onboard sends it")
    op_id, existing = next_return(journal, name)
    if existing is None:
        value = principal_missing(args, operations, name, pool)
        if not value:
            print(f"{name}: the pool and the Elector hold its principal; nothing to return")
            return {"name": name, "pool": pool, "nanotos": 0}
    else:
        value = existing["value"]
        if args.group and group != existing["group"]:
            raise lib.OpsError(
                f"{existing['id']} is open with the group {', '.join(existing['group'])}: finish "
                "it, or close it if it was never signed (record --abandoned)"
            )
        group = existing["group"]

    def prerequisites(signing=True) -> None:
        return_prerequisites(args, operations, name, value, group, signing)

    if args.dry_run:
        prerequisites(signing=False)
        print(f"dry run: {op_id}: {value / NANO:.9f} TOS back to {pool}; nothing signed")
        return {"dry_run": True}
    if existing is None:
        # Refuse before the record exists: an open plan fences the owner's other operations.
        with journal.lock(owner):
            operations.gate(owner, op_id)
        prerequisites(signing=False)
    record = owner_transfer(
        args,
        operations,
        global_id,
        name,
        op_id,
        "principal",
        pool,
        value,
        None,
        prerequisites,
        {"group": group, **plan_head(operations, owner, existing)},
    )
    result = {
        "id": record["id"],
        "name": name,
        "pool": pool,
        "nanotos": value,
        "owner_tx": record["evidence"]["wallet_tx"],
        "pool_tx": record["evidence"]["destination_tx"],
        "pool_nanotos": operations.balance(pool),
    }
    print(json.dumps(result, indent=2))
    return result


def waits_for_its_principal(
    operations: ops.Operations,
    ceremony: Path,
    account: str,
    seat_stake: int,
    by: int | None = None,
) -> bool:
    """A joined seat whose principal waits for its group, or was taken back, has
    nothing to stake: it is not a vacancy. With `by`, a stake that is frozen beyond
    that election's close is none that it could have staked there."""
    return account in joined_validator_ids(ceremony) and not holds_a_principal(
        operations, f"-1:{account}", seat_stake, by
    )


def waits_for_its_second_unit(
    args: argparse.Namespace, operations: ops.Operations, name: str | None, account: str
) -> bool:
    """A seat whose second unit has not reached its pool cannot stake while its first
    is with the Elector, frozen in a past election or waiting as a credit: that is the
    coordinator's delay, never a vacancy. A pool whose first stake never went in is a
    seat without a stake."""
    if name is None:
        return False
    try:
        if onboarding_state(args, operations, name, SECOND_PRINCIPAL_STEP) == "settled":
            return False
    except ops.OperationRefused:
        pass  # Another operation under that name: the unit was not supplied by it.
    holdings = _elector_holdings(operations, f"-1:{account}")
    return bool(holdings["frozen"]) or holdings["credit_nanotos"] > 0


def participants(args: argparse.Namespace, operations: ops.Operations, clock=time.time) -> dict:
    """Every participant of the open election against the seat registry
    (genesis-records.json: the team pool, every seated external pool, every promoted
    standby pool; standby-set.json: the standby pools, promotions.jsonl: the promoted
    ones, vacancies.jsonl: the vacated seats).

    Flags a pool that is not registered, a seat pool staking below a seat's unit, an
    unpromoted standby pool with any stake, and an unpromoted standby pool holding
    more than its deployment credit (someone funded it: withdraw it with the owner
    key). Lists the seats without a stake (`seats_without_stake`: run at
    elections.vacancy_check_before_close_seconds before elect_close, each is vacated
    and standby #1 promoted) and the next standby in order (`next_standby`)."""
    ceremony = Path(args.ceremony)
    registered = registered_validator_ids(ceremony)
    genesis_set = _validator_ids(ceremony, GENESIS_SET_FILE)
    standby = standby_validator_ids(ceremony) - promoted_validator_ids(ceremony)
    vacated = vacated_validator_ids(ceremony)
    profile = lib.load_profile(getattr(args, "profile", lib.PROFILE_PATH))
    seat_stake = int(profile["elections"]["stake_tos"]) * NANO
    cap = lib.standby_pool_cap_nanotos(profile)
    pools = read_pools(ceremony)
    names = {str(e.get("pool", "")).split(":")[-1].lower(): n for n, e in pools.items()}
    state = elector_state(operations)
    election = state["open"]
    if election is None:
        raise lib.OpsError("no election is open in the Elector")
    rows = []
    for account, stake in sorted(election["participants"].items()):
        seat = account in registered and account not in standby
        rows.append(
            {
                "pool": f"-1:{account}",
                "name": names.get(account),
                "stake_nanotos": stake,
                "registered": account in registered,
                "standby": account in standby,
                "seat_below_its_stake": seat and stake < seat_stake,
            }
        )
    funded = []
    # A standby whose promotion has begun is funded on purpose.
    for account in sorted(standby - set(latest_states(ceremony, PROMOTIONS_FILE))):
        balance = operations.balance(f"-1:{account}")
        if balance > cap:
            funded.append(
                {"pool": f"-1:{account}", "name": names.get(account), "balance_nanotos": balance}
            )
    flagged = [
        r["pool"] for r in rows if not r["registered"] or r["standby"] or r["seat_below_its_stake"]
    ] + [entry["pool"] for entry in funded]
    staking = set(election["participants"])
    seats = registered - standby - vacated - genesis_set
    unfunded = {
        i for i in seats - staking if waits_for_its_principal(operations, ceremony, i, seat_stake)
    }
    absent = seats - staking - unfunded
    waiting = {i for i in absent if waits_for_its_second_unit(args, operations, names.get(i), i)}
    # Its first unit is frozen and the other one was taken back.
    taken_back = {
        i
        for i in absent - waiting
        if waits_for_its_principal(operations, ceremony, i, seat_stake, election["elect_close"])
    }
    unfunded |= taken_back
    absent -= taken_back
    excused_now = {
        i for i in absent - waiting if excused(ceremony, names.get(i), election["election_id"])
    }
    order = standby_queue(ceremony)
    result = {
        "election_id": election["election_id"],
        "elect_close": election["elect_close"],
        "seconds_to_close": election["elect_close"] - int(clock()),
        "finished": election["finished"],
        "participants": rows,
        "registered_not_participating": sorted(
            names.get(i) or f"-1:{i}" for i in (registered - standby) - staking
        ),
        "seats_without_stake": sorted(
            names.get(i) or f"-1:{i}" for i in absent - waiting - excused_now
        ),
        "seats_excused": sorted(names.get(i) or f"-1:{i}" for i in excused_now),
        "seats_waiting_for_principal": sorted(names.get(i) or f"-1:{i}" for i in unfunded),
        "seats_waiting_for_second_unit": sorted(names.get(i) or f"-1:{i}" for i in waiting),
        "team_without_stake": sorted(names.get(i) or f"-1:{i}" for i in genesis_set - staking),
        "next_standby": (names.get(order[0]) or f"-1:{order[0]}") if order else None,
        "unpromoted_standby_holding_principal": funded,
        "flagged": flagged,
        "status": "FLAG" if flagged else "OK",
    }
    print(json.dumps(result, indent=2))
    return result


# ---------------------------------------------------------------- vacancy and promotion

PROMOTE_FUND_STEP = "fund-promote"
RECOVER_MESSAGE_NANOTOS = 1_200_000_000  # pays the Elector's recover-stake round trip


# The RECOVER_STAKE query id. recover-stake.fif uses the current time; a fixed one
# keeps the body, and so the operation's parameters, the same across a resumed
# attempt (the Elector only echoes it back).
RECOVER_QUERY_ID = 1


def recover_stake_body(args: argparse.Namespace, work: Path) -> Path:
    """A RECOVER_STAKE body (op 0x47657424, query id), as recover-stake.fif builds it
    but with a fixed query id. The owner sends it to the pool once it holds the
    pool's validator role (vacate)."""
    body = work / "recover-query.boc"
    bits = format(0x47657424, "032b") + format(RECOVER_QUERY_ID, "064b")
    body.write_bytes(lib.serialize_boc(lib.cell_from_bits(bits)))
    return body


def _latest_step(journal: ops.Journal, prefix: str) -> str | None:
    """The last of prefix-1, prefix-2, ... that the journal knows."""
    latest = 0
    while journal.attempts(f"{prefix}-{latest + 1}"):
        latest += 1
    return f"{prefix}-{latest}" if latest else None


def _next_op_id(operations: ops.Operations, prefix: str) -> str:
    """The step to run for prefix-1, prefix-2, ...: the latest step while its newest
    attempt is not settled (Operations.run continues an open attempt, refuses a
    failed one until a person authorizes `retry --step`, and then runs that
    attempt), and the next number only once the latest has settled."""
    journal = operations.journal
    step = _latest_step(journal, prefix)
    if step is None:
        return f"{prefix}-1"
    if ops.state_of(journal.record(journal.newest(step))) == "settled" or recovery_given_up(
        journal, step
    ):
        return f"{prefix}-{int(step.rpartition('-')[2]) + 1}"
    return step


def _unsettled(operations: ops.Operations, step: str) -> bool:
    """Whether the step has an attempt that is not settled (open, or failed and
    waiting for an authorized retry): vacate continues it before anything new."""
    journal = operations.journal
    return (
        bool(journal.attempts(step))
        and ops.state_of(journal.record(journal.newest(step))) != "settled"
        and not recovery_given_up(journal, step)
    )


def recovery_given_up(journal: ops.Journal, step: str) -> bool:
    """A RECOVER_STAKE that was planned, never signed, and closed by record --abandoned:
    nothing waits for it. Whether another is due, the Elector says."""
    op_id = journal.newest(step)
    record = journal.record(op_id)
    return (
        ops.state_of(record) == "failed"
        and record.get("kind") == "recover-stake"
        and all(line["state"] in ("planned", "failed") for line in journal.lines(op_id))
        and not record.get("boc")
    )


def elector_credit_of(data: lib.Cell, account: str, shared) -> int:
    """The Elector's credit for `account` (elector-code.fc: unfrozen stakes and bonuses
    move from the past election to `credits`, which RECOVER_STAKE pays out). The data
    starts with the open election (Maybe ^Cell), then credits (HashmapE 256 Grams)."""
    s = lib.Slice(data)
    if s.bits(1):
        s.take_ref()
    credits = shared.read_dict(s, 256)
    value = credits.get(int(account, 16))
    return shared.coins(value) if value is not None else 0


def pool_staked_in(operations: ops.Operations, account: str, election_id: int) -> bool | None:
    """Whether the pool has a stake in election `election_id`, on both validators:
    from the open election while it is that one, else from its recorded result (an
    elected stake is frozen there). None while neither shows that election."""
    shared = network_check()

    def read(node):
        info = node.account(ELECTOR)
        data = lib.parse_boc(base64.b64decode(info.get("data") or "", validate=True))
        open_election = decode_open_election(shared, data)
        if open_election is not None and open_election["election_id"] == election_id:
            return account in open_election["participants"]
        for past in shared.decode_elector(data)["past"]:
            if past["election_id"] == election_id:
                return any(m["id"] == account for m in past["members"])
        return None

    return operations.both(read)


def pool_staked_after(operations: ops.Operations, account: str, election_id: int) -> int | None:
    """A later election than `election_id` in which the pool has a stake, on both
    validators: the open one or one whose stakes are still frozen. None without one."""
    shared = network_check()

    def read(node):
        info = node.account(ELECTOR)
        data = lib.parse_boc(base64.b64decode(info.get("data") or "", validate=True))
        later = []
        open_election = decode_open_election(shared, data)
        if open_election is not None and account in open_election["participants"]:
            later.append(open_election["election_id"])
        for past in shared.decode_elector(data)["past"]:
            if any(m["id"] == account and m["stake"] > 0 for m in past["members"]):
                later.append(past["election_id"])
        return max((e for e in later if e > election_id), default=None)

    return operations.both(read)


def _elector_holdings(operations: ops.Operations, pool: str) -> dict:
    """What the Elector still holds for the pool, from one state of it on both
    validators: its stake in the open election, the frozen units of past elections
    and the credit that unfrozen ones became."""
    shared = network_check()
    account = pool.split(":")[1].lower()

    def read(node):
        info = node.account(ELECTOR)
        data = lib.parse_boc(base64.b64decode(info.get("data") or "", validate=True))
        frozen = []
        for past in shared.decode_elector(data)["past"]:
            for member in past["members"]:
                if member["id"] == account and member["stake"] > 0:
                    frozen.append(
                        {
                            "election_id": past["election_id"],
                            "stake_nanotos": member["stake"],
                            "unfreeze_at": past["unfreeze_at"],
                        }
                    )
        now_open = decode_open_election(shared, data)
        return {
            "frozen": frozen,
            "credit_nanotos": elector_credit_of(data, account, shared),
            "open_nanotos": now_open["participants"].get(account, 0) if now_open else 0,
        }

    return operations.both(read)


# The owner's orders that `vacate` itself names; an operation id that a person chose
# for something else may begin like them.
VACANCY_ORDERS = {"take": "change-operator", "back": "change-operator", "withdraw": "withdraw"}
VACANCY_ORDER = re.compile(r"vacate-(take|back|withdraw)-.+-\d+(\.attempt-\d+)?\Z")


def open_vacancy_orders(journal: ops.Journal, name: str) -> list[str]:
    """The steps of NAME's vacancy whose order its offline owner may still have."""
    return sorted(
        {
            ops.ATTEMPT.match(record["id"]).group("step")
            for record in journal.all()
            if record
            and record.get("name") == name
            and record.get("signer") == ops.OFFLINE_SIGNER
            and VACANCY_ORDER.match(record["id"])
            and record.get("order") == VACANCY_ORDERS[VACANCY_ORDER.match(record["id"]).group(1)]
            and record.get("state") in ops.UNFINISHED_STATES
        }
    )


def recovery_was_refused(journal: ops.Journal, name: str) -> bool:
    """Whether the Elector had nothing to give at the seat's last settled recovery: it
    turns a released stake into a credit later than the clock here may say."""
    last, k = None, 1
    while journal.attempts(f"vacate-recover-{name}-{k}"):
        record = journal.record(journal.newest(f"vacate-recover-{name}-{k}"))
        last = record if ops.state_of(record) == "settled" else last
        k += 1
    return ((last or {}).get("evidence") or {}).get("answer") == ops.NOTHING_TO_RECOVER


def owner_has_no_other_order(journal: ops.Journal, owner: str) -> None:
    """Before a vacancy is recorded: an unfinished order of the owner would keep the
    vacancy's own orders waiting, and the vacancy would refuse that order's command.
    Called with the journal lock held, which the record of the vacancy is written under."""
    for record in journal.all():
        if (
            record
            and record.get("wallet") == owner
            and record.get("state") in ops.UNFINISHED_STATES
        ):
            raise lib.OpsError(
                f"operation {record['id']} of the owner {owner} is unfinished "
                f"({record.get('state')}): finish it first, by running its own command "
                "again; no vacancy was recorded"
            )


def takeover_may_be_sent_again(
    args: argparse.Namespace, operations: ops.Operations, record: dict
) -> None:
    """A signed takeover of a vacancy (vacate-validator-NAME-ELECTION) is sent again only
    while vacate would still send it: no exception, and no stake in a later election."""
    name, pool = record["name"], record["destination"]
    election = int(record["id"].removeprefix(f"vacate-validator-{name}-").split(".")[0])
    later = pool_staked_after(operations, pool.split(":")[1].lower(), election)
    if excused(Path(args.ceremony), name, election) is not None or later is not None:
        raise lib.OpsError(
            f"{name} keeps its seat (a recorded exception, or a stake in a later election): "
            f"{record['id']} is not sent again, and expires"
        )


def recovery_may_be_sent_again(operations: ops.Operations, record: dict) -> None:
    """What held when a RECOVER_STAKE was signed must hold when it is sent again: its
    wallet has the pool's validator role, and the Elector has something to give."""
    pool = record["destination"]
    if pool_roles_both(operations, pool)[1] != record["wallet"]:
        raise lib.OpsError(f"{record['wallet']} does not hold {pool}'s validator role any more")
    held, now = _elector_holdings(operations, pool), int(operations.clock())
    if not held["credit_nanotos"] and not any(u["unfreeze_at"] <= now for u in held["frozen"]):
        raise lib.OpsError(
            f"the Elector has nothing to give back to {pool} any more: the message is not sent "
            "again, and expires"
        )


def fee_wallet_recovers(
    args: argparse.Namespace,
    operations: ops.Operations,
    global_id: int,
    name: str,
    op_id: str,
    pool: str,
    fee: str,
    body: Path,
    prerequisites,
    due=lambda: None,
) -> dict:
    """RECOVER_STAKE to the pool of a vacated seat with an offline owner, signed with
    the fee wallet's key: it holds the pool's validator role. The stake returns to the
    pool, which pays out to its owner alone."""
    paths = fee_wallet_paths(Path(args.ceremony))

    def sign(seqno: int) -> bytes:
        return sign_wallet_v3(
            args,
            global_id,
            paths["key"],
            paths["addr"].read_bytes(),
            pool,
            FEE_WALLET_SUBWALLET,
            seqno,
            nanotos_text(RECOVER_MESSAGE_NANOTOS),
            bounce=True,
            body=body,
        )

    params = {
        "kind": "recover-stake",
        "wallet": fee,
        "destination": pool,
        "value": RECOVER_MESSAGE_NANOTOS,
        "bounce": True,
        "body_hash": lib.parse_boc(body.read_bytes()).hash().hex(),
        "state_init_hash": None,
        "name": name,
        "subwallet": FEE_WALLET_SUBWALLET,
    }

    # Refused before the record exists too: a plan refused after it stays open and
    # keeps every other payment of the fee wallet out. `due` is asked both times: another
    # run may have recovered since this one read the Elector, or since the plan.
    def may_be_signed() -> None:
        due()
        prerequisites()

    return operations.run(
        op_id,
        params,
        sign,
        lambda decoded: None,
        may_be_signed,
        before_plan=may_be_signed,
    )


def vacate(
    args: argparse.Namespace, operations: ops.Operations, global_id: int, clock=time.time
) -> dict:
    """Vacate seat NAME, a registered seat (external or promoted) without a stake in
    the open election, and take its principal back with the owner key. Rerun it
    until nothing is left:

    1. intent: recorded in vacancies.jsonl, refused if the seat has a stake in the
       open election or a recorded X-exception for it (excuse).
    2. vacate-validator-NAME: the owner takes the pool's validator role itself, so
       the departed operator's election task can never stake again. Once that is
       read on chain, the intent's election is read again: still no stake from the
       pool -> complete (promote needs it); a stake that landed in the gap -> the
       validator role goes back to the operator (vacate-restore-NAME) and the
       vacancy is cancelled.
    3. vacate-withdraw-NAME-k: the owner withdraws the pool's free principal.
    4. Each frozen unit once unfrozen, and any credit the Elector holds for the
       pool: vacate-recover-NAME-k (RECOVER_STAKE from the owner, now the validator
       role), then a withdrawal. Done only when the Elector holds nothing for the
       pool and the pool holds no principal.

    For a seat with an offline owner the fee wallet takes the validator role and sends
    the recoveries; the role changes and the withdrawals are orders of the owner's own
    tool, each over several runs of this command (onboard's offline form)."""
    name = args.name
    if not SAFE_NAME.match(name):
        raise lib.OpsError(f"not a node name: {name!r}")
    ceremony = Path(args.ceremony)
    # For an offline owner, first of all: what became of a request that is out.
    offline = (
        offline_owner_look(
            args,
            operations,
            name,
            "vacate",
            open_vacancy_orders(operations.journal, name),
            hand_over=False,
        )
        == ops.OWNER_KIND_OFFLINE
    )
    pool, owner, _ = recorded_staking(ceremony, name, args.tos_root)
    account = pool.split(":")[1].lower()
    role = genesis_staking_account(ceremony, pool)
    if role == "team":
        raise lib.OpsError(f"{name} is the team pool: it is never vacated")
    if role == "standby":
        raise lib.OpsError(f"{name} is an unpromoted standby pool: it holds no seat")
    operations.check_network()
    # Who takes the validator role. Only a masterchain wallet can ask the Elector
    # for a stake: an offline owner lives in workchain 0, so the fee wallet does it.
    # That role can stake and recover, never take money out of the pool.
    taker = owner
    if offline:
        # Before anything is recorded: every step to come needs the tool and the identity.
        seat = seat_owner(ceremony, name)
        owner_tool(args, seat)
        owner_identity_is_current(args, seat)
        taker = ensure_fee_wallet(args, global_id)
        fee_wallet_is_active(operations, ceremony, taker)
    state = elector_state(operations)
    election = state["open"]
    record = latest_states(ceremony, VACANCIES_FILE).get(account)
    if record is None or record.get("state") in ("cancelled", "lapsed"):
        lapsed = record if record and record["state"] == "lapsed" else None
        if election is None or election["finished"]:
            raise lib.OpsError(
                "no election is open: a vacancy is decided at the check in an election window"
            )
        exception = excused(ceremony, name, election["election_id"])
        if exception is not None:
            raise lib.OpsError(
                f"{name} has the recorded exception {exception['exception']} for election "
                f"{election['election_id']}: it keeps its seat"
            )
        if account in election["participants"]:
            raise lib.OpsError(
                f"{name} has a stake in the open election {election['election_id']}: not vacant"
            )
        profile = lib.load_profile(getattr(args, "profile", lib.PROFILE_PATH))
        seat_stake = int(profile["elections"]["stake_tos"]) * NANO
        if waits_for_its_principal(
            operations, ceremony, account, seat_stake, election["elect_close"]
        ) or waits_for_its_second_unit(args, operations, name, account):
            raise lib.OpsError(
                f"{name} waits for principal that the coordinator has not supplied: it cannot "
                "stake, and that is no vacancy (participants lists it). A seat that is absent "
                "once it has its principal (onboard, second-unit) is one"
            )
        record = {
            "name": name,
            "validator_id": account,
            "pool": pool,
            "election_id": election["election_id"],
            "state": "intent",
            "utc": int(clock()),
            "reason": getattr(args, "reason", None) or "no stake at the vacancy check",
        }
        if lapsed and lapsed.get("displaced"):
            record["displaced"] = lapsed["displaced"]
        with operations.journal.lock(owner):
            if offline:
                owner_has_no_other_order(operations.journal, owner)
            _append_jsonl(ceremony, VACANCIES_FILE, record)
        print(f"== {name}: vacancy intent (recorded in {VACANCIES_FILE})")
    done = []
    with tempfile.TemporaryDirectory(prefix="vacate-") as work:
        work = Path(work)

        def change_to(op_id: str, validator: str, previous: str) -> None:
            def prerequisites() -> None:
                owner_role_check(operations, args.tos_root, pool, owner)
                needed = (
                    owner_orders.CHANGE_ATTACH_NANOTOS + ops.FEE_ALLOWANCE_NANOTOS // 10
                    if offline
                    else CHANGE_MESSAGE_NANOTOS
                )
                if operations.balance(owner) < needed:
                    raise lib.OpsError("the owner wallet cannot pay for the change message")

            if offline:
                offline_owner_order(
                    args,
                    operations,
                    name,
                    "vacate",
                    op_id,
                    "change-operator",
                    {"pool": name, "new_operator": validator},
                    pool,
                    prerequisites,
                    intent=f"replaces {previous}",
                )
                done.append(op_id)
                return
            owner_transfer(
                args,
                operations,
                global_id,
                name,
                op_id,
                "change-validator",
                pool,
                CHANGE_MESSAGE_NANOTOS,
                change_validator_body(args, validator, work),
                prerequisites,
                {"validator": validator, "previous": previous},
                validator_changed,
            )
            done.append(op_id)

        if record["state"] == "intent":
            # One role change and one restore per intent (keyed by its election); a
            # retry of the same intent reuses them, a later intent gets its own.
            intent = record["election_id"]
            # An offline owner's tool takes names of up to 64 characters, and a retry
            # adds to the name: the longest node name must leave room for that.
            restore_step = f"{'vacate-back' if offline else 'vacate-restore'}-{name}-{intent}"

            def cancelled() -> dict:
                _append_jsonl(
                    ceremony, VACANCIES_FILE, dict(record, state="cancelled", utc=int(clock()))
                )
                result = {"name": name, "pool": pool, "state": "cancelled", "sent": done}
                print(json.dumps(result, indent=2))
                return result

            take_step = f"{'vacate-take' if offline else 'vacate-validator'}-{name}-{intent}"

            def known_previous() -> str | None:
                """The wallet this intent took the role from, by its own change in the
                journal, else the one that an intent which lapsed before it had taken
                it from."""
                taken = operations.journal.record(operations.journal.newest(take_step))
                if taken is not None and taken.get("previous"):
                    return taken["previous"]
                replaced = REPLACES_INTENT.match(str((taken or {}).get("intent")))
                return replaced.group(1) if replaced else record.get("displaced")

            def taken_from() -> str:
                """known_previous, or the wallet that holds the role now."""
                holder = role_holder(operations, pool)
                previous = known_previous()
                if previous:
                    return previous
                if holder == taker:
                    raise lib.OpsError(
                        f"{pool}'s validator role is {taker}'s already, but no {take_step} records "
                        "which wallet it was taken from; restore it with change-validator"
                    )
                return holder

            def give_back() -> dict:
                """The role goes back to the wallet it was taken from, and the vacancy
                ends only when both validators show it there."""
                previous = taken_from()
                change_to(restore_step, previous, taker)
                holder = role_holder(operations, pool)
                if holder != previous:
                    raise lib.OpsError(
                        f"{pool}'s validator role is {holder}'s, not {previous}'s again yet: "
                        "the vacancy is not cancelled; rerun, or restore the role by hand "
                        "(change-validator)"
                    )
                return cancelled()

            if operations.journal.attempts(restore_step):
                # A restore was decided for this intent (the seat staked after all);
                # the run that decided it may have died before recording `cancelled`.
                # Finish it (owner_transfer continues an open attempt and reports a
                # settled one) and record the outcome; never take the seat over.
                return give_back()
            holder = role_holder(operations, pool)
            if holder != taker:
                # An offline takeover can take longer than an election: a seat that
                # staked in a later one is not taken over on the strength of this one.
                later = pool_staked_after(operations, account, intent)
                exception = excused(ceremony, name, intent)
                if later is not None or exception is not None:
                    taken = operations.journal.record(operations.journal.newest(take_step))
                    if ops.state_of(taken) not in ops.UNFINISHED_STATES:
                        return cancelled()
                    if offline:
                        way = "do not sign it; once it has expired, give it up (owner-abandon)"
                    elif ops.state_of(taken) == "planned":
                        way = f"give it up (record --id {taken['id']} --abandoned)"
                    else:
                        way = "run reconcile, then record what became of it"
                    keeps = (
                        f"a stake in the later election {later}"
                        if later is not None
                        else f"the recorded exception {exception['exception']} for election {intent}"
                    )
                    raise lib.OpsError(
                        f"{name} has {keeps}, and {taken['id']} is "
                        f"unfinished ({ops.state_of(taken)}): it is not sent here; {way}, then "
                        "run this command again"
                    )
                change_to(take_step, taker, holder)
            if pool_roles_both(operations, pool)[1] != taker:
                raise lib.OpsError(f"{pool}'s validator role is not {taker}'s yet; rerun")
            if excused(ceremony, name, intent) is not None:
                # Recorded while the takeover was on its way: the seat keeps its seat.
                return give_back()
            staked = pool_staked_in(operations, account, intent)
            if pool_staked_after(operations, account, intent) is not None:
                staked = True
            if staked is None:
                current = elector_state(operations)["open"]
                if current is not None and current["election_id"] != intent:
                    # The intent's election produced no result (it failed): nothing
                    # to verify against. The role stays with its taker; the next
                    # election's check decides afresh, and knows whose the role was.
                    with lib.wallet_records_lock(ceremony):  # as for a complete one
                        exempt = excused(ceremony, name, intent) is not None
                        if not exempt:
                            record = dict(record, state="lapsed", utc=int(clock()))
                            record["displaced"] = known_previous()
                            _append_jsonl(ceremony, VACANCIES_FILE, record)
                    if exempt:
                        return give_back()
                    raise lib.OpsError(
                        f"election {intent} has no result (it failed): the vacancy of {name} "
                        f"lapsed, its validator role stays with {taker}. Run participants "
                        f"and vacate again at election {current['election_id']}'s check"
                    )
                raise lib.OpsError(
                    f"election {intent} is neither open nor recorded on both validators yet; "
                    "rerun once it is (or once the next election opens)"
                )
            if staked:
                # The seat staked after all: it keeps its seat and its validator role.
                return give_back()
            # One step with excuse(): an exception recorded while the chain was read counts.
            with lib.wallet_records_lock(ceremony):
                exempt = excused(ceremony, name, intent) is not None
                if not exempt:
                    record = dict(record, state="complete", utc=int(clock()))
                    _append_jsonl(ceremony, VACANCIES_FILE, record)
            if exempt:
                return give_back()
            print(f"== {name}: vacancy complete (validator role is {taker}'s, no stake)")
        free = operations.balance(pool) - POOL_STORAGE_NANOTOS
        withdraw_step = _next_op_id(operations, f"vacate-withdraw-{name}")
        # The fee wallet's recovery is no order of the owner, whose fence does not see
        # it: an unfinished one is finished before the owner withdraws again.
        recovering = offline and _unsettled(
            operations, _next_op_id(operations, f"vacate-recover-{name}")
        )
        if (free > NANO or _unsettled(operations, withdraw_step)) and not recovering:
            op_id = withdraw_step

            def withdraw_prerequisites() -> None:
                owner_role_check(operations, args.tos_root, pool, owner)
                needed = (
                    owner_orders.WITHDRAW_ATTACH_NANOTOS + ops.FEE_ALLOWANCE_NANOTOS // 10
                    if offline
                    else OWNER_MESSAGE_NANOTOS
                )
                if operations.balance(owner) < needed:
                    raise lib.OpsError("the owner wallet cannot pay for the withdrawal")

            if offline:
                offline_owner_order(
                    args,
                    operations,
                    name,
                    "vacate",
                    op_id,
                    "withdraw",
                    {"pool": name, "amount_nanotos": WITHDRAW_ALL_NANOTOS},
                    pool,
                    withdraw_prerequisites,
                    intent="all",
                )
            else:
                owner_transfer(
                    args,
                    operations,
                    global_id,
                    name,
                    op_id,
                    "withdraw",
                    pool,
                    OWNER_MESSAGE_NANOTOS,
                    withdraw_body(args, WITHDRAW_ALL_TOS, work),
                    withdraw_prerequisites,
                    {"amount_tos": WITHDRAW_ALL_TOS, "requested_nanotos": None},
                )
            done.append(op_id)
        holdings = _elector_holdings(operations, pool)
        frozen = holdings["frozen"]
        now = int(clock())
        recover_step = _next_op_id(operations, f"vacate-recover-{name}")

        def recoverable(held: dict) -> bool:
            # Once refused, only a credit that the Elector shows is worth another message.
            return held["credit_nanotos"] > 0 or (
                any(u["unfreeze_at"] <= now for u in held["frozen"])
                and not recovery_was_refused(operations.journal, name)
            )

        def still_due() -> None:
            if not recoverable(_elector_holdings(operations, pool)):
                raise lib.OpsError(
                    f"the Elector has nothing to give back to {pool} any more: another run "
                    f"recovered it. Nothing was signed. If {recover_step} is planned, give it up "
                    f"(record --id {recover_step} --abandoned), then run this command again"
                )

        if recoverable(holdings) or _unsettled(operations, recover_step):
            op_id = recover_step

            def recover_prerequisites() -> None:
                if pool_roles_both(operations, pool)[1] != taker:
                    raise lib.OpsError(f"{taker} does not hold the validator role yet")
                fee = ops.FEE_ALLOWANCE_NANOTOS if offline else 0
                if operations.balance(taker) < RECOVER_MESSAGE_NANOTOS + fee:
                    raise lib.OpsError(f"{taker} cannot pay for the recovery")

            body = recover_stake_body(args, work)
            if offline:
                fee_wallet_recovers(
                    args,
                    operations,
                    global_id,
                    name,
                    op_id,
                    pool,
                    taker,
                    body,
                    recover_prerequisites,
                    still_due,
                )
            else:
                owner_transfer(
                    args,
                    operations,
                    global_id,
                    name,
                    op_id,
                    "recover-stake",
                    pool,
                    RECOVER_MESSAGE_NANOTOS,
                    body,
                    recover_prerequisites,
                )
            done.append(op_id)
    empty = not frozen and not holdings["open_nanotos"] and holdings["credit_nanotos"] == 0
    if offline and empty and not done:
        # Before this is called finished: a payout of a recovery that another run sent may
        # be on its way, and is then in neither account. Let it arrive.
        operations.wait_blocks(PAYOUT_ARRIVAL_BLOCKS)
        holdings = _elector_holdings(operations, pool)
        frozen = holdings["frozen"]
    pool_nanotos = operations.balance(pool)
    open_stake = holdings["open_nanotos"]
    finished = (
        not frozen
        and not open_stake
        and holdings["credit_nanotos"] == 0
        and pool_nanotos - POOL_STORAGE_NANOTOS <= NANO
        and not done
    )
    result = {
        "name": name,
        "pool": pool,
        "state": "complete",
        "sent": done,
        "pool_nanotos": pool_nanotos,
        "open_stake_nanotos": open_stake,
        "frozen_units": frozen,
        "elector_credit_nanotos": holdings["credit_nanotos"],
        "principal_recovered": finished,
        "next": (
            "nothing left in the Elector or the pool"
            if finished
            else "rerun vacate: after each frozen unit's unfreeze_at (recover), and after "
            "each recovery settles (withdraw)"
        ),
    }
    print(json.dumps(result, indent=2))
    return result


# A standby is alive for promotion only with a synced standby-probe row this recent:
# two of the six daily sample times.
STANDBY_READY_PROBE_SECONDS = 8 * 3600


def latest_synced_probe(path: Path, name: str) -> int | None:
    """The newest standby-probe time (epoch seconds) at which NAME's lite server was
    synced, from tos-coordinator.py standby-probe's JSON lines."""
    newest = None
    for line in Path(path).read_text().splitlines():
        if not line.strip():
            continue
        for row in json.loads(line).get("rows", []):
            if row.get("node") != name or row.get("status") != "synced":
                continue
            when = time.strptime(str(row.get("probed_utc")), "%Y-%m-%dT%H:%M:%SZ")
            moment = int(calendar.timegm(when))
            newest = moment if newest is None else max(newest, moment)
    return newest


def standby_ready(
    args: argparse.Namespace,
    operations: ops.Operations,
    name: str,
    operator: str,
    clock=time.time,
) -> None:
    """A standby that can take a seat now: its onboarding operations settled, its
    operator wallet active on chain, its node alive (a standby-probe row, --probes
    FILE, showing its lite server synced within STANDBY_READY_PROBE_SECONDS), and its
    election task bound to the pool. The last is on the host: for a team host
    onboarded over SSH the coordinator enabled it itself (deploy-pool-NAME is the
    host's deployment); otherwise the operator's onboarding summary (--summary FILE,
    tos-operator.py onboard --standby --out) must name this standby, its pool and
    operator wallet, and an active election unit. A standby that is not ready is
    passed over with skip-standby."""
    journal = operations.journal
    probes = getattr(args, "probes", None)
    if not probes:
        raise lib.OpsError(
            f"standby {name}: give the standby-probe samples with --probes FILE (the node "
            "must be alive to take a seat)"
        )
    synced = latest_synced_probe(Path(probes), name)
    if synced is None or int(clock()) - synced > STANDBY_READY_PROBE_SECONDS:
        raise lib.OpsError(
            f"standby {name} is not ready: no synced standby-probe row in the last "
            f"{STANDBY_READY_PROBE_SECONDS // 3600} h (skip-standby --name {name} --reason "
            "not-ready passes it over)"
        )
    state = step_states(args, operations)
    for step in ("fund-op", "fund-owner", "activate-owner", "deploy-pool"):
        if state(name, step) != "settled":
            raise lib.OpsError(
                f"standby {name} is not ready: {step}-{name} is not settled (skip-standby "
                f"--name {name} --reason not-ready passes it over)"
            )
    if operations.state(operator) != "active":
        raise lib.OpsError(
            f"standby {name} is not ready: its operator wallet {operator} is not active"
        )
    deployment = journal.record(journal.newest(f"deploy-pool-{name}"))
    if deployment.get("kind") == "deploy-pool":
        # Onboarded over SSH: the deployment settles before the pool is configured,
        # custody checked and the election task enabled, so only onboard()'s own
        # completion record shows all of that happened.
        pool = read_pools(Path(args.ceremony))[name]["pool"]
        done = [
            e
            for e in _jsonl(Path(args.ceremony), ONBOARD_COMPLETE_FILE)
            if e.get("name") == name and e.get("pool") == pool
        ]
        if not done:
            raise lib.OpsError(
                f"standby {name} is not ready: its onboarding over SSH did not complete "
                f"(no {ONBOARD_COMPLETE_FILE} record); rerun onboard, or skip-standby"
            )
        return
    path = getattr(args, "summary", None)
    if not path:
        raise lib.OpsError(
            f"standby {name}: give its onboarding summary with --summary FILE (or pass it "
            "over with skip-standby)"
        )
    summary = json.loads(Path(path).read_text())
    pool = read_pools(Path(args.ceremony))[name]["pool"]
    wanted = {
        "name": name,
        "pool": pool,
        "operator_wallet": operator,
        "standby": True,
        "elections_unit": "active",
    }
    wrong = sorted(k for k, v in wanted.items() if summary.get(k) != v)
    if wrong:
        raise lib.OpsError(
            f"standby {name}'s onboarding summary does not show it ready: {wrong} differ"
        )


def skip_standby(args: argparse.Namespace, clock=time.time) -> dict:
    """Pass standby NAME over (standby-skips.jsonl, with --reason): the next one in
    order becomes standby #1. Only an unpromoted standby with no promotion begun."""
    name = args.name
    if not SAFE_NAME.match(name or ""):
        raise lib.OpsError(f"not a node name: {name!r}")
    reason = (getattr(args, "reason", None) or "").strip()
    if not reason:
        raise lib.OpsError("skip-standby needs --reason (for example not-ready)")
    ceremony = Path(args.ceremony)
    pool = (read_pools(ceremony).get(name) or {}).get("pool")
    if not pool:
        raise lib.OpsError(f"{ceremony / POOLS_FILE} records no pool for {name}")
    account = str(pool).split(":")[-1].lower()
    if genesis_staking_account(ceremony, pool) != "standby":
        raise lib.OpsError(f"{name} is not an unpromoted standby")
    if account in latest_states(ceremony, PROMOTIONS_FILE):
        raise lib.OpsError(f"{name}'s promotion has begun; finish it with promote")
    if account in skipped_validator_ids(ceremony):
        raise lib.OpsError(f"{name} is already passed over")
    entry = {"name": name, "validator_id": account, "reason": reason, "utc": int(clock())}
    _append_jsonl(ceremony, STANDBY_SKIPS_FILE, entry)
    print(json.dumps(entry, indent=2))
    return entry


def excuse(args: argparse.Namespace, clock=time.time) -> dict:
    """Record that seat NAME's missing stake in election ELECTION_ID falls under an
    exception of the reward rules (X1-X6, for example a team-caused failure): vacate
    then refuses that seat for that election."""
    name = args.name
    if not SAFE_NAME.match(name or ""):
        raise lib.OpsError(f"not a node name: {name!r}")
    if not EXCEPTION_CODE.match(args.exception or ""):
        raise lib.OpsError("--exception must be one of X1 to X6")
    reason = (args.reason or "").strip()
    if not reason:
        raise lib.OpsError("excuse needs --reason")
    ceremony = Path(args.ceremony)
    if name not in read_pools(ceremony):
        raise lib.OpsError(f"{ceremony / POOLS_FILE} records no pool for {name}")
    entry = {
        "name": name,
        "election_id": int(args.election_id),
        "exception": args.exception,
        "reason": reason,
        "utc": int(clock()),
    }
    account = str(read_pools(ceremony)[name].get("pool")).split(":")[-1].lower()
    with lib.wallet_records_lock(ceremony):
        vacancy = latest_states(ceremony, VACANCIES_FILE).get(account) or {}
        if vacancy.get("state") == "complete" and vacancy["election_id"] == entry["election_id"]:
            raise lib.OpsError(
                f"{name}'s vacancy for election {entry['election_id']} is complete: an exception "
                "no longer keeps its seat, and none was recorded"
            )
        _append_jsonl(ceremony, EXCEPTIONS_FILE, entry)
    print(json.dumps(entry, indent=2))
    return entry


def promote(
    args: argparse.Namespace,
    operations: ops.Operations,
    global_id: int,
    profile: dict,
    clock=time.time,
) -> dict:
    """Promote standby NAME into the seat vacated by --vacated SEAT: fund-promote-NAME
    (the bootstrap wallet sends pool_tos to its owner), then principal-NAME (the owner
    sends it to the pool). Its idle election task (a seat's stake, tick every 40 s)
    then stakes in the open election. From here on NAME is a seat: second-unit on the
    seat schedule and the seat's checks.

    Refused, before anything is written, unless: SEAT's vacancy is complete and, read
    on chain now, SEAT's pool has the owner as its validator role and no stake in the
    open election; NAME is standby #1 (standby-set.json order, less promoted and
    skipped ones) and ready (standby_ready); its pool still holds no principal; and
    the open election closes at least elections.promotion_min_seconds_before_close
    from now (the stake must land with margin). Writes an intent to promotions.jsonl,
    funds, then writes complete: only then is NAME a seat."""
    name, seat = args.name, args.vacated
    for value in (name, seat):
        if not SAFE_NAME.match(value or ""):
            raise lib.OpsError(f"not a node name: {value!r}")
    ceremony = Path(args.ceremony)
    # Neither side of a promotion has an offline owner: the standby's owner sends
    # its principal with a key held here, and the vacated seat's owner holds its
    # pool's validator role.
    for seat_name in (name, seat):
        owner_operation(ceremony, seat_name, "promote")
    pool, owner, operator = recorded_staking(ceremony, name, args.tos_root)
    account = pool.split(":")[1].lower()
    seat_record = read_pools(ceremony).get(seat) or {}
    if not seat_record.get("pool"):
        raise lib.OpsError(f"{ceremony / POOLS_FILE} records no pool for {seat}")
    seat_pool = str(seat_record["pool"])
    seat_account = seat_pool.split(":")[-1].lower()
    promotions = latest_states(ceremony, PROMOTIONS_FILE)
    mine = promotions.get(account)
    if mine is not None and mine["vacated"] != seat:
        raise lib.OpsError(f"{name} was promoted into {mine['vacated']}, not {seat}")
    if mine is not None and mine.get("state") in ("complete", "cancelled"):
        state = mine["state"]
        print(json.dumps({"name": name, "vacated": seat, "state": state}, indent=2))
        return {"name": name, "vacated": seat, "state": state}
    if getattr(args, "cancel", False):
        # A stuck intent: the standby is passed over (it stays out of the queue) and
        # the seat is free for the next standby. Refused once the pool is funded.
        if mine is None:
            raise lib.OpsError(f"{name} has no promotion intent to cancel")
        journal = operations.journal
        if ops.state_of(journal.record(journal.newest(f"principal-{name}"))) is not None:
            raise lib.OpsError(
                f"principal-{name} was already started: finish the promotion with promote"
            )
        entry = dict(mine, state="cancelled", utc=int(clock()))
        _append_jsonl(ceremony, PROMOTIONS_FILE, entry)
        print(json.dumps(entry, indent=2))
        return entry
    if mine is None:
        if seat_account not in vacated_validator_ids(ceremony):
            raise lib.OpsError(
                f"{seat}'s vacancy is not complete: run vacate --name {seat} until it is"
            )
        taken = [e for e in promotions.values() if e.get("state") != "cancelled"]
        if any(e["vacated"] == seat for e in taken):
            raise lib.OpsError(f"{seat}'s place already went to another standby")
        if genesis_staking_account(ceremony, pool) != "standby":
            raise lib.OpsError(f"{name} is not an unpromoted standby pool")
        queue = standby_queue(ceremony)
        if not queue or queue[0] != account:
            names = {
                str(e.get("pool", "")).split(":")[-1].lower(): n
                for n, e in read_pools(ceremony).items()
            }
            first = names.get(queue[0], queue[0]) if queue else None
            raise lib.OpsError(f"{name} is not standby #1: the next standby is {first}")
        operations.check_network()
        election = elector_state(operations)["open"]
        if election is None or election["finished"]:
            raise lib.OpsError("no election is open: promote within an election window")
        margin = int(profile["elections"]["promotion_min_seconds_before_close"])
        left = election["elect_close"] - int(clock())
        if left < margin:
            raise lib.OpsError(
                f"election {election['election_id']} closes in {left} s, less than "
                f"elections.promotion_min_seconds_before_close {margin}: promote in the next "
                "window"
            )
        # The vacancy, again on chain now: the departed operator cannot stake.
        if pool_roles_both(operations, seat_pool)[1] != seat_record.get("owner"):
            raise lib.OpsError(f"{seat}'s validator role is not its owner: not vacated")
        if seat_account in election["participants"]:
            raise lib.OpsError(f"{seat} has a stake in election {election['election_id']}")
        # Readiness is the host that holds the role now: after a recorded move, the
        # new wallet and its summary, never the deployment wallet's old host.
        standby_ready(
            args,
            operations,
            name,
            seat_validator(operations, ceremony, name, pool, owner, operator),
            clock,
        )
        standby_pool_unfunded(operations, pool, profile)
        mine = {
            "name": name,
            "validator_id": account,
            "vacated": seat,
            "election_id": election["election_id"],
            "state": "intent",
            "utc": int(clock()),
        }
        _append_jsonl(ceremony, PROMOTIONS_FILE, mine)
    amounts = lib.pool_amounts(profile, team=False)
    steps = journal_steps(args, operations, name, profile)
    step, settled, require = steps
    require(f"fund-owner-{name}")
    require(f"activate-owner-{name}")
    principal = amounts["principal"]
    fund_from_bootstrap(
        args,
        operations,
        global_id,
        steps,
        f"{PROMOTE_FUND_STEP}-{name}",
        owner,
        principal,
        f"pool-owner-{name}",
    )
    # send_principal requires fund-owner- and activate-owner-, both settled at onboarding.
    send_principal(
        args,
        operations,
        global_id,
        name,
        pool,
        owner,
        operator,
        principal,
        steps,
        seat_validator(operations, ceremony, name, pool, owner, operator),
    )
    _append_jsonl(ceremony, PROMOTIONS_FILE, dict(mine, state="complete", utc=int(clock())))
    result = {
        "name": name,
        "state": "complete",
        "vacated": seat,
        "pool": pool,
        "principal_nanotos": principal,
        "pool_nanotos": operations.balance(pool),
        "next": (
            f"the election task stakes {amounts['stake'] // NANO} TOS within about a minute; "
            "confirm with participants, then run second-unit once this election's result is "
            "final, as for every seat"
        ),
    }
    print(json.dumps(result, indent=2))
    return result


# ---------------------------------------------------------------- withdraw

ELECTOR = "-1:" + "3" * 64
SAFE_NAME = re.compile(r"^[A-Za-z0-9_-]+$")


# ---------------------------------------------------------------- load

# The post-quantum high-volume wallet (crypto/smartcont/pq-highload-wallet-code.fc) has
# no external handler: a relayer sends it the signed request in an internal message whose
# value pays the compute, and gets the remainder back. The relayers here are ordinary
# wallet-v3 accounts on the basechain, each with its own key and seqno, so several
# requests are in flight at once. By default every transfer in a batch is skipped by the
# action phase (full compute, no message); with --transfers deliver they go back to the
# relayers, so the value recirculates. Either way only fees are consumed.

HIGHLOAD_CONTEXT = b"TOS-PQ-HIGHLOAD-v1"
HIGHLOAD_MAX_ACTIONS = 254
HIGHLOAD_SUBWALLET = 0x10AD
HIGHLOAD_QUERY_ID_LIMIT = 1 << 23
MLDSA44_SIGNATURE_BYTES = 2420
# The wallet's own historical profile (code comment): 79,546 base + 2,708 per action, the
# starting estimate. A full 254-action batch used 840,000-842,000 gas on a loopback
# network at tos 703c2a5cb; the driver replaces the estimate with the chain's figure.
HIGHLOAD_BASE_GAS = 79_546
HIGHLOAD_GAS_PER_ACTION = 2_708
# The wallet's value quote (get_required_value): compute fee for base + per action +
# reserve gas, plus one forwarding lump.
QUOTE_BASE_GAS = 87_600
QUOTE_GAS_PER_ACTION = 3_300
QUOTE_EXTRA_GAS = 60_000
# A transfer worth more than any balance: the action phase skips it (+2 is forced), so
# the batch costs its full compute gas but creates no message.
SKIP_TRANSFER_NANOTOS = 1 << 100
# A collator delivers at most 10 messages per sender per block and defers the rest to the
# dispatch queue, which it drains slowly (about 20 per block on a loopback network).
# Delivered transfers above this rate build a backlog that outlives the test.
MAX_DELIVERED_PER_SECOND = 40
# A node admits at most 30 external messages per 10 s from one lite-server client, and its
# JSON-RPC server is one such client: each --send-rpc endpoint carries at most this many.
# The JSON-RPC server also admits only 600 requests per 10 s from one address.
ENDPOINT_EXTERNALS = 28
ENDPOINT_WINDOW = 10.0
# ConfigParam 23: a basechain block's gas soft limit and hard limit.
BLOCK_GAS_SOFT_LIMIT = 10_000_000
BLOCK_GAS_HARD_LIMIT = 20_000_000
RELAYER_SUBWALLET_BASE = 0x10AD0000
# A wallet-v3 external carries at most four messages.
SUBMISSIONS_PER_EXTERNAL = 4
EXTERNAL_TTL = 60
# A request is dated a little in the past, so a node whose clock lags still accepts it.
CREATED_AT_SLACK = 20
MAX_HEAD_AGE = 60
POLL_SECONDS = 0.5
# Relayer seqno reads per second across all relayers in flight: more relayers are
# each polled less often, so the poll traffic stays the same as --relayers grows.
SEQNO_POLLS_PER_SECOND = 4
# A relayer's external lands in a block a few seconds after it is sent: its first
# seqno read waits this long, later reads follow at seqno_poll_interval.
FIRST_SEQNO_POLL = 2.0
# Execution is read from the wallet's own transaction list, one page per scan (more
# only to catch up), instead of one getter call per batch.
SUBMIT_OP = 0x50514857
VERIFY_SCAN_SECONDS = 3.0
WALLET_PAGE_LIMIT = 100
WALLET_PAGES_PER_SCAN = 4
# A query id the scans have not seen this long before its EXECUTION_GRACE ends is
# asked of the wallet's processed? getter, one call per id.
VERIFY_FALLBACK_SECONDS = 15
# Every JSON-RPC call of one load run shares this budget per endpoint: a third of
# the node's per-address limit, which the coordinator's monitor and samplers
# behind the same tunnel also draw on.
DEFAULT_RPC_BUDGET = "200/10"
# A safety check stops the run when a node has not answered for this long.
UNANSWERED_STOP_SECONDS = 30.0
# Each pass of the send loop's reads (a safety check, a verification, a relayer
# poll), budget waits and retry sleeps included, ends within this long, so no
# pass holds back the next safety check by more than that.
SAFETY_PASS_SECONDS = 10.0
VERIFY_PASS_SECONDS = 5.0
POLL_PASS_SECONDS = 5.0
LOAD_READ_ERRORS = (lib.OpsError, OSError, KeyError, ValueError)
# How long an accepted batch may wait in the queue before it counts as refused.
EXECUTION_GRACE = 60
STATE_FILE = "load-state.json"

LOAD_FIFT = r"""
"TosUtil.fif" include
// ( B i -- B' )  The i-th 127-byte chunk of B.
{ 127 * B| nip dup Blen 127 min B| drop } : chunk
variable chain-bytes
variable chain-cell
// ( B -- c )  The canonical byte chain: 127 bytes per non-final cell, one continuation each.
{ chain-bytes !
  chain-bytes @ Blen 126 + 127 / 1-
  dup chain-bytes @ swap chunk <b swap B, b> chain-cell !
  { 1- dup chain-bytes @ swap chunk <b swap B, chain-cell @ ref, b> chain-cell ! } over times
  drop chain-cell @
} : byte-chain
variable node
variable at
variable msgs
// ( n -- outlist )  n send actions (mode 1), cycling through the message cells in `msgs`.
{ <b b> node ! 0 at !
  { <b node @ ref, 0x0ec3c86d 32 u, 1 8 u, msgs @ at @ msg-count mod [] ref, b> node !
    at @ 1+ at ! } swap times
  node @
} : out-list
// ( qid created -- request )
{ <b gid 32 i, hl Addr, subwallet 32 u, rot 23 u, swap 64 u, wallet-timeout 22 u,
  action-count out-list ref, b>
} : request
// ( qid -- submission )
{ dup (.) "req-" swap $+ ".boc" $+ file>B B>boc
  swap (.) "sig-" swap $+ ".bin" $+ file>B
  <b 2420 32 u, swap byte-chain ref, b>
  <b 0x50514857 32 u, 0 64 u, rot ref, swap ref, b>
} : submission
// ( submission value -- message )  Bounceable, so a refused submission returns its value.
{ <b b{01} s, 1 1 u, b{000} s, hl Addr, swap Tomi, b{0} s, 0 104 u, b{0} s, b{1} s,
  swap ref, b>
} : to-wallet
"""


def next_query_id(query_id: int) -> int:
    """The id after `query_id`: ids whose low ten bits are 1023 do not exist, and the
    space wraps at 2^23 (an id is remembered for at most two wallet timeouts)."""
    if not 0 <= query_id < HIGHLOAD_QUERY_ID_LIMIT:
        raise lib.OpsError(f"query id out of range: {query_id}")
    query_id += 1
    if query_id & 1023 == 1023:
        query_id += 1
    return 0 if query_id >= HIGHLOAD_QUERY_ID_LIMIT else query_id


def batch_gas(actions: int) -> int:
    """The wallet's gas for one batch of `actions` transfers, from its own profile."""
    if not 1 <= actions <= HIGHLOAD_MAX_ACTIONS:
        raise lib.OpsError(f"a batch has 1..{HIGHLOAD_MAX_ACTIONS} transfers, not {actions}")
    return HIGHLOAD_BASE_GAS + HIGHLOAD_GAS_PER_ACTION * actions


def batch_rate(target_gas_per_block: int, gas_per_batch: int, block_interval: float) -> float:
    """Batches per second that put `target_gas_per_block` gas into each basechain block."""
    if target_gas_per_block <= 0 or gas_per_batch <= 0 or block_interval <= 0:
        raise lib.OpsError("target gas, gas per batch and block interval must be positive")
    if target_gas_per_block > BLOCK_GAS_HARD_LIMIT:
        raise lib.OpsError(
            f"{target_gas_per_block} gas per block is above the hard limit {BLOCK_GAS_HARD_LIMIT}"
        )
    return target_gas_per_block / gas_per_batch / block_interval


def price_and_lump(required_one: int, required_two: int) -> tuple[float, float]:
    """Nanotos per gas and the forwarding lump, from the wallet's quotes for 1 and 2
    transfers: they differ by exactly QUOTE_GAS_PER_ACTION gas."""
    price = (required_two - required_one) / QUOTE_GAS_PER_ACTION
    if price <= 0:
        raise lib.OpsError(f"the wallet quotes {required_one} and {required_two}")
    lump = required_one - price * (QUOTE_BASE_GAS + QUOTE_GAS_PER_ACTION + QUOTE_EXTRA_GAS)
    return price, max(lump, 0.0)


def gas_from_transaction(tx: dict, price: float, lump: float) -> int | None:
    """Gas one batch used: the relayer's value minus the refund the wallet sent first,
    less the refund's forwarding lump, at the gas price. None for anything that is not
    an executed submission."""
    in_msg = tx.get("in_msg") or {}
    out = tx.get("out_msgs") or []
    compute = tx.get("compute") or {}
    if in_msg.get("kind") != "internal" or not out or not compute.get("success"):
        return None
    refund = min(out, key=lambda m: int(m["created_lt"]))
    spent = int(in_msg["value"]) - int(refund["value"]) - lump
    if spent <= 0:
        return None
    return round(spent / price)


def transaction_cursor(tx: dict) -> tuple[int, int, str] | None:
    """(lt, previous lt, previous hash in base64) of one getTransactions entry, from
    its transaction BOC; None when the entry carries no readable transaction."""
    try:
        cells, root = lib.parse_boc_cells(base64.b64decode(tx["data"]), exotic=True)
        s = lib.Slice(cells[root])
        if s.bits(4) != 0b0111:
            return None
        s.bits(256)  # account
        lt = s.bits(64)
        prev_hash = s.bytes(32)
        prev_lt = s.bits(64)
    except (lib.OpsError, KeyError, TypeError, ValueError, IndexError):
        return None
    return lt, prev_lt, base64.b64encode(prev_hash).decode()


def executed_request_hash(tx: dict) -> str | None:
    """The hash (hex) of the signed request one wallet transaction executed: an
    internal submission whose compute and action phases both succeeded, which is
    when the wallet records its query id. None for anything else (a refused or
    bounced submission, a deposit, an unreadable entry)."""
    in_msg = tx.get("in_msg") or {}
    compute = tx.get("compute") or {}
    action = tx.get("action") or {}
    if in_msg.get("kind") != "internal" or in_msg.get("bounced"):
        return None
    if compute.get("success") is not True or action.get("success") is not True:
        return None
    try:
        cells, root = lib.parse_boc_cells(base64.b64decode(tx["data"]), exotic=True)
        messages = cells[root].refs[0]
        if not lib.Slice(messages).bits(1):
            return None
        for body in messages.refs[0].refs:
            s = lib.Slice(body)
            if body.bits >= 96 and len(body.refs) == 2 and s.bits(32) == SUBMIT_OP:
                return body.refs[0].hash().hex()
    except (lib.OpsError, KeyError, TypeError, ValueError, IndexError):
        return None
    return None


def wallet_scan_limit(rate: float) -> int:
    """Transactions per getTransactions page: twice what the wallet executes between
    two scans at `rate` batches/s, plus a margin, within the node's page limit."""
    if rate <= 0:
        raise lib.OpsError("the rate must be positive")
    return max(16, min(WALLET_PAGE_LIMIT, math.ceil(rate * VERIFY_SCAN_SECONDS * 2) + 8))


def submission_value(required_nanotos: int) -> int:
    """What a relayer attaches to a submission: the wallet's own quote plus a margin.
    The wallet sends whatever compute does not use back to the relayer."""
    if required_nanotos <= 0:
        raise lib.OpsError(f"the wallet quotes {required_nanotos} for a batch")
    return required_nanotos + required_nanotos // 5 + NANO // 100


def parse_tos(value: str, what: str) -> int:
    """A positive TOS amount given on the command line, in nanotos."""
    if not re.fullmatch(r"[0-9]+(\.[0-9]{1,9})?", str(value)):
        raise lib.OpsError(f"{what} must be a positive number of TOS: {value!r}")
    whole, _, frac = str(value).partition(".")
    nanotos = int(whole) * NANO + int((frac + "0" * 9)[:9])
    if nanotos <= 0:
        raise lib.OpsError(f"{what} must be positive: {value!r}")
    return nanotos


def fift_address(address: str) -> str:
    """A raw address as the two Fift literals `wc 0x<hex>`."""
    workchain, account = check_raw_address(address).split(":")
    return f"{int(workchain)} 0x{account}"


def address_from_file(path: Path) -> str:
    """The raw address in a Fift .addr file (32-byte account, 4-byte signed workchain)."""
    data = path.read_bytes()
    if len(data) != 36:
        raise lib.OpsError(f"{path} is not a 36-byte address file")
    return f"{int.from_bytes(data[32:], 'big', signed=True)}:{data[:32].hex()}"


def request_program(
    global_id: int,
    wallet: str,
    recipients: list[str],
    actions: int,
    transfer_nanotos: int,
    timeout: int,
    requests: list[tuple[int, int]],
) -> str:
    """Fift that writes req-<qid>.boc for each (query id, created at) and prints
    `REQ <qid> <hash hex>`, the hash the wallet's key signs."""
    batch_gas(actions)
    if not recipients:
        raise lib.OpsError("a batch needs at least one recipient")
    if transfer_nanotos < 0:
        raise lib.OpsError("a transfer cannot be negative")
    lines = [
        f"{int(global_id)} constant gid",
        f"{fift_address(wallet)} 2constant hl",
        f"{HIGHLOAD_SUBWALLET} constant subwallet",
        f"{int(timeout)} constant wallet-timeout",
        f"{int(actions)} constant action-count",
        f"{len(recipients)} constant msg-count",
    ]
    lines.append(LOAD_FIFT)
    messages = [
        f"<b b{{010000}} s, {fift_address(r)} Addr, {int(transfer_nanotos)} Tomi, b{{0}} s, "
        "0 104 u, b{00} s, b>"
        for r in recipients
    ]
    lines.append(" ".join(messages) + f" {len(recipients)} tuple msgs !")
    for query_id, created_at in requests:
        if not 0 <= query_id < HIGHLOAD_QUERY_ID_LIMIT or query_id & 1023 == 1023:
            raise lib.OpsError(f"not a usable query id: {query_id}")
        lines.append(
            f'{query_id} {int(created_at)} request dup hashB ."REQ {query_id} " Bx. cr '
            f'2 boc+>B "req-{query_id}.boc" B>file'
        )
    return "\n".join(lines) + "\n"


def external_body(
    relayer_base: str,
    relayer: str,
    relayer_subwallet: int,
    seqno: int,
    valid_until: int,
    submissions: list[tuple[int, int]],
    out_name: str,
) -> str:
    """Fift that wraps signed requests (query id, attached value) into one external
    message to a wallet-v3 relayer and writes it to `out_name`. It runs after the
    header from `externals_program`."""
    if not 1 <= len(submissions) <= SUBMISSIONS_PER_EXTERNAL:
        raise lib.OpsError(f"an external carries 1..{SUBMISSIONS_PER_EXTERNAL} submissions")
    if not re.fullmatch(r"[a-z0-9-]+", relayer_base) or not re.fullmatch(r"[a-z0-9.-]+", out_name):
        raise lib.OpsError("unexpected file name")
    lines = [
        f"<b gid 32 i, {int(relayer_subwallet)} 32 u, {int(valid_until)} 32 u, {int(seqno)} 32 u,"
    ]
    for query_id, value in submissions:
        if value <= 0:
            raise lib.OpsError("a submission must carry value")
        lines.append(f"  3 8 u, {int(query_id)} submission {int(value)} to-wallet ref,")
    lines += [
        "b>",
        f'dup hashu "{relayer_base}.pk" load-keypair nip ed25519_sign_uint',
        f"<b b{{1000100}} s, {fift_address(relayer)} addr, 0 Tomi, b{{00}} s, swap B, swap <s s, b>",
        f'2 boc+>B "{out_name}" B>file',
    ]
    return "\n".join(lines) + "\n"


def externals_program(global_id: int, wallet: str, bodies: list[str]) -> str:
    """One Fift run that builds every external of a round."""
    header = [
        f"{int(global_id)} constant gid",
        f"{fift_address(wallet)} 2constant hl",
        f"{HIGHLOAD_SUBWALLET} constant subwallet",
        "0 constant wallet-timeout 1 constant action-count 0 constant msg-count",
        LOAD_FIFT,
    ]
    return "\n".join(header) + "\n" + "".join(bodies)


def parse_request_hashes(text: str) -> dict[int, str]:
    hashes = {}
    for match in re.finditer(r"^REQ (\d+) ([0-9A-Fa-f]{64})\s*$", text, re.MULTILINE):
        hashes[int(match.group(1))] = match.group(2).lower()
    return hashes


def head_age(chain: Chain) -> int:
    """Seconds since the node's masterchain head was generated."""
    last = chain.rpc(chain.url, "getMasterchainInfo")["last"]
    header = chain.rpc(
        chain.url,
        "getBlockHeader",
        workchain=lib.MASTERCHAIN,
        shard=str(lib.MASTERCHAIN_SHARD),
        seqno=int(last["seqno"]),
    )
    return int(time.time()) - int(header["gen_utime"])


def basechain_heads(chain: Chain) -> dict[str, int]:
    """Every basechain shard's top block seqno, as the masterchain head names them."""
    last = chain.rpc(chain.url, "getMasterchainInfo")["last"]
    shards = chain.rpc(chain.url, "shards", seqno=int(last["seqno"]))["shards"]
    return {str(s["shard"]): int(s["seqno"]) for s in shards if int(s["workchain"]) == 0}


def block_interval(before: dict[str, int], after: dict[str, int], seconds: float) -> float:
    """Mean seconds per basechain block in each shard over a window.

    Load splits and merges shards, which renames them; a child's seqno continues from its
    parent's, so without a shard present on both sides the highest seqno still counts the
    blocks of one shard chain."""
    steps = [after[s] - before[s] for s in after if s in before and after[s] > before[s]]
    if not steps and before and after and max(after.values()) > max(before.values()):
        steps = [max(after.values()) - max(before.values())]
    if not steps or seconds <= 0:
        raise lib.OpsError("no basechain block was produced while measuring")
    return seconds * len(steps) / sum(steps)


def seqno_poll_interval(relayers: int) -> float:
    """Seconds between seqno polls of the relayers in flight: POLL_SECONDS for a few
    relayers, longer for many, so at most SEQNO_POLLS_PER_SECOND reads go out per second."""
    if relayers <= 0:
        raise lib.OpsError("the poll interval needs at least one relayer")
    return max(POLL_SECONDS, relayers / SEQNO_POLLS_PER_SECOND)


def load_rpc(args: argparse.Namespace, rpc=lib.rpc, clock=None, sleep=None):
    """The load command's JSON-RPC call: every call to an endpoint waits for room in
    one shared --rpc-budget, a read refused for now is retried (sends never are),
    and every attempt's outcome is recorded per endpoint. Under a read_deadline no
    attempt starts after it, admitted or not, and the transport's own timeout is
    the time left. The call carries the budget (`.budget`) and the record
    (`.health`)."""
    requests, seconds = lib.parse_request_budget(getattr(args, "rpc_budget", DEFAULT_RPC_BUDGET))
    health = lib.EndpointHealth(clock)
    budget = lib.RequestBudget(requests, seconds, clock, sleep)
    transport = lib.health_tracked(lib.deadline_bounded(rpc, clock), health)
    call = lib.retrying_transient_reads(lib.budgeted(transport, budget), sleep=sleep, clock=clock)
    call.budget, call.health = budget, health
    return call


def pack_size(rate: float) -> int:
    """Batches per external message: one at low rates (each goes out at once), up to four
    as the rate rises, so the external message count stays near two per second."""
    if rate <= 0:
        raise lib.OpsError("the rate must be positive")
    return max(1, min(SUBMISSIONS_PER_EXTERNAL, math.ceil(rate / 2)))


class SendWindow:
    """At most `limit` sends in any `window` seconds."""

    def __init__(self, limit: int = ENDPOINT_EXTERNALS, window: float = ENDPOINT_WINDOW):
        if limit <= 0 or window <= 0:
            raise lib.OpsError("a send window needs a positive limit and length")
        self.limit = limit
        self.window = window
        self.sent: list[float] = []

    def allow(self, now: float) -> bool:
        self.sent = [t for t in self.sent if t > now - self.window]
        return len(self.sent) < self.limit

    def record(self, now: float) -> None:
        self.sent.append(now)


class Relayer:
    def __init__(self, index: int, address: str):
        self.index = index
        self.base = f"relayer-{index}"
        self.subwallet = RELAYER_SUBWALLET_BASE + index
        self.address = address
        self.seqno = 0
        self.inflight: dict | None = None
        self.route: Chain | None = None
        self.retries = 0


class LoadDriver:
    """Keys, deployment and the send loop. All signing material lives in `state`."""

    def __init__(self, args: argparse.Namespace, chain: Chain, global_id: int, operations=None):
        self.args = args
        self.chain = chain
        self.operations = operations
        self.global_id = global_id
        self.state = Path(args.state)
        self.tos_root = Path(args.tos_root)
        # The wallet code is compiled into the build: <build>/crypto/fift and
        # <build>/crypto/smartcont/auto/pq-highload-wallet-code.fif.
        build = Path(args.fift).resolve().parent.parent
        self.wallet_code = build / "crypto" / "smartcont" / "auto" / "pq-highload-wallet-code.fif"
        self.include = ":".join(
            str(p)
            for p in (
                self.tos_root / "crypto" / "fift" / "lib",
                self.tos_root / "crypto" / "smartcont",
                build / "crypto" / "smartcont",
            )
        )
        self.actions = int(args.actions_per_batch)
        batch_gas(self.actions)
        self.transfer = (
            int(args.transfer_nanotos) if args.transfers == "deliver" else SKIP_TRANSFER_NANOTOS
        )
        self.measured_gas: int | None = None
        self.stop = False
        self.value = 0
        self.counts = {"batches_sent": 0, "batches_accepted": 0, "batches_failed": 0}
        self.counts.update(externals_sent=0, externals_failed=0, verified=0, refused=0)
        self.counts.update(externals_throttled=0, unconfirmed=0)
        self.topped_up = 0
        self.refill_error: str | None = None
        self.endpoints = [
            (Chain(url, chain.rpc), SendWindow()) for url in (args.send_rpc or [chain.url])
        ]
        self.previous: list[dict[str, str]] = []
        self.qualification = None
        self.load_lock_fd = None
        if getattr(args, "qualify_load", False):
            from load_qualification import Qualification

            self.qualification = Qualification(
                self.state,
                parse_tos(args.funding_ceiling, "--funding-ceiling"),
                parse_tos(args.fee_stop, "--fee-stop"),
                identity={
                    "global_id": global_id,
                    "genesis_root": args.expected_genesis_root,
                    "genesis_file": args.expected_genesis_file,
                },
            )
        else:
            from load_qualification import ordinary_state_lock

            self.load_lock_fd = ordinary_state_lock(self.state)
        try:
            self.saved = self.load_state()
        except BaseException:
            self.close()
            raise

    def close(self):
        if getattr(self, "native_observer", None) is not None:
            self.native_observer.finish()
            self.native_observer = None
        if self.qualification and not self.qualification.closed:
            self.qualification.abort()
        if self.load_lock_fd is not None:
            os.close(self.load_lock_fd)
            self.load_lock_fd = None

    # -- files

    def load_state(self) -> dict:
        path = self.state / STATE_FILE
        if path.is_file():
            return json.loads(path.read_text())
        return {"next_query_id": 0}

    def save_state(self) -> None:
        path = self.state / STATE_FILE
        if getattr(self, "qualification", None):
            from load_qualification import atomic_json

            atomic_json(path, self.saved)
            return
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.saved, indent=2) + "\n")
        os.chmod(tmp, 0o600)
        tmp.replace(path)

    def fift(self, program: str, cwd: Path) -> str:
        script = cwd / f"prog-{os.getpid()}-{time.monotonic_ns()}.fif"
        script.write_text(program)
        try:
            result = subprocess.run(
                [self.args.fift, "-I", self.include, "-s", str(script)],
                cwd=cwd,
                capture_output=True,
                text=True,
                timeout=120,
            )
        finally:
            script.unlink()
        if result.returncode != 0:
            raise lib.OpsError(f"fift failed: {(result.stdout + result.stderr)[-800:]}")
        return result.stdout

    def gid_file(self) -> Path:
        path = self.state / "gid.fif"
        path.write_text(f"{self.global_id} constant tos-global-id\n")
        return path

    def ensure_keys(self, relayers: int) -> tuple[str, list[Relayer]]:
        """Create the wallet key, the wallet state and the relayer wallets once."""
        lib.private_dir(self.state)
        key = self.state / "highload.key"
        if not key.is_file():
            lib.run([self.args.key_tool, "keygen", str(key)], timeout=30)
        os.chmod(key, 0o600)
        if not (self.state / "highload.addr").is_file():
            if not self.wallet_code.is_file():
                raise lib.OpsError(f"{self.wallet_code} is missing; --fift must be a build's")
            public = lib.run([self.args.key_tool, "public", str(key)], timeout=30).stdout.strip()
            pub = bytes.fromhex(public)
            if len(pub) != lib.PQ_PUBLIC_KEY_BYTES:
                raise lib.OpsError(f"the key tool printed {len(pub)} public key bytes")
            (self.state / "highload.pub").write_bytes(pub)
            script = self.tos_root / "crypto" / "smartcont" / "new-pq-highload-wallet.fif"
            result = subprocess.run(
                [
                    self.args.fift,
                    "-I",
                    self.include,
                    "-s",
                    str(script),
                    str(HIGHLOAD_SUBWALLET),
                    str(self.args.wallet_timeout),
                    "highload.pub",
                    "highload",
                ],
                cwd=self.state,
                capture_output=True,
                text=True,
                timeout=60,
            )
            if result.returncode != 0 or not (self.state / "highload.addr").is_file():
                raise lib.OpsError(f"wallet state: {(result.stdout + result.stderr)[-600:]}")
            self.saved["wallet_timeout"] = int(self.args.wallet_timeout)
            self.save_state()
        # Every request repeats the timeout the wallet was created with.
        self.timeout = int(self.saved.get("wallet_timeout", self.args.wallet_timeout))
        wallet = address_from_file(self.state / "highload.addr")
        gid = self.gid_file()
        out = []
        for index in range(relayers):
            relayer_base = f"relayer-{index}"
            if not (self.state / f"{relayer_base}.addr").is_file():
                self.check_native_admission()
                result = subprocess.run(
                    [
                        self.args.fift,
                        "-I",
                        self.include,
                        "-L",
                        str(gid),
                        "-s",
                        str(self.tos_root / "crypto" / "smartcont" / "new-wallet-v3.fif"),
                        "0",
                        str(RELAYER_SUBWALLET_BASE + index),
                        relayer_base,
                    ],
                    cwd=self.state,
                    capture_output=True,
                    text=True,
                    timeout=60,
                )
                if result.returncode != 0:
                    raise lib.OpsError(f"relayer {index}: {result.stdout[-400:]}")
            os.chmod(self.state / f"{relayer_base}.pk", 0o600)
            out.append(Relayer(index, address_from_file(self.state / f"{relayer_base}.addr")))
        # A --state directory carried over a reset would reuse every key in it.
        # Labels carry the high-load wallet's address, so a second --state
        # directory in the same epoch records its own wallets beside the first.
        tag = f"load-{wallet.split(':')[1][:8]}"
        wallets = {f"{tag}/highload": wallet}
        wallets.update({f"{tag}/{r.base}": r.address for r in out})
        record_fresh_wallets(Path(self.args.ceremony), wallets, self.previous)
        return wallet, out

    # -- deployment

    def funding_owner(self) -> tuple[str, str]:
        """(name, address) of the pool owner whose reserve and withdrawn rewards fund
        the load; the bootstrap wallet never does."""
        name = self.args.funding_owner
        owner_operation(Path(self.args.ceremony), name, "load funding")
        owner = seat_owner(Path(self.args.ceremony), name).address
        recorded = read_pools(Path(self.args.ceremony)).get(name, {}).get("owner")
        if recorded != owner:
            raise lib.OpsError(f"{name} is not a recorded pool owner ({recorded} != {owner})")
        return name, owner

    def fund_from_owner(self, to: str, nanotos: int, label: str, init: Path | None) -> None:
        name, owner = self.funding_owner()

        def prerequisites() -> None:
            owner_keeps(self.operations, owner, nanotos)
            if getattr(self, "qualification", None):
                if self.stop or self.qualification.halted:
                    raise lib.OpsError("qualified admission stopped")
                floor = parse_tos(self.args.owner_floor, "--owner-floor")
                if self.operations.balance(owner) - nanotos - ops.FEE_ALLOWANCE_NANOTOS < floor:
                    raise lib.OpsError("qualified owner reserve would be crossed")
                self.qualification.native_healthy()

        if getattr(self, "qualification", None):
            self.qualification.reserve_funding(nanotos, label)
        try:
            self._fund_from_owner_reserved(to, nanotos, label, init, name, prerequisites)
            if getattr(self, "qualification", None):
                self.qualification.funding_settled()
        except BaseException:
            if getattr(self, "qualification", None):
                self.qualification.uncertain_funding()
                self.stop = True
            raise

    def _fund_from_owner_reserved(self, to, nanotos, label, init, name, prerequisites):
        owner_transfer(
            self.args,
            self.operations,
            self.global_id,
            name,
            # A top-up is a new transfer each time it is asked for.
            f"load-{label}-{time.strftime('%Y%m%dt%H%M%S', time.gmtime())}",
            "owner-fund",
            to,
            nanotos,
            None,
            prerequisites,
            {"label": label, "purpose": "load"},
            bounce=False,
            init=init,
            admission_guard=(
                self.check_native_admission
                if getattr(self, "qualification", None) and self.qualification.native is not None
                else None
            ),
        )

    def deploy(self, wallet: str, relayers: list[Relayer]) -> None:
        target = parse_tos(self.args.deploy_amount, "--deploy-amount")
        state, balance = self.chain.account(wallet)
        if state != "active":
            print(f"deploy the wallet {wallet} with {target / NANO:.3f} TOS", flush=True)
            self.fund_from_owner(wallet, target, "load-wallet", self.state / "highload.init.boc")
            self.chain.wait_active(wallet)
        elif balance < target // 2:
            print(f"top up the wallet {wallet} to {target / NANO:.3f} TOS", flush=True)
            self.fund_from_owner(wallet, target - balance, "load-wallet-top-up", None)
        relayer_amount = parse_tos(self.args.relayer_amount, "--relayer-amount")
        for relayer in relayers:
            state, balance = self.chain.account(relayer.address)
            if balance < relayer_amount // 2:
                print(f"fund relayer {relayer.index} {relayer.address}", flush=True)
                self.fund_from_owner(
                    relayer.address, relayer_amount - balance, f"load-relayer-{relayer.index}", None
                )
                state = self.chain.account(relayer.address)[0]
            if state != "active":
                print(f"activate relayer {relayer.index}", flush=True)
                payload = (self.state / f"{relayer.base}-query.boc").read_bytes()
                self.check_native_admission()
                self.chain.send_boc(payload)
                self.chain.wait_active(relayer.address)
        for relayer in relayers:
            relayer.seqno = self.chain.seqno(relayer.address)

    # -- batches

    def take_query_ids(self, count: int) -> list[int]:
        ids = []
        query_id = int(self.saved["next_query_id"])
        for _ in range(count):
            ids.append(query_id)
            query_id = next_query_id(query_id)
        self.saved["next_query_id"] = query_id
        self.save_state()
        return ids

    def build(
        self, work: Path, wallet: str, recipients: list[str], plan: list[tuple[Relayer, int]]
    ) -> list[tuple[Relayer, list[int], Path]]:
        """Build, sign and wrap: for each (relayer, batches) one external message."""
        if getattr(self, "qualification", None):
            self.qualification.native_healthy()
        total = sum(n for _, n in plan)
        ids = self.take_query_ids(total)
        created = int(time.time()) - CREATED_AT_SLACK
        hashes = parse_request_hashes(
            self.fift(
                request_program(
                    self.global_id,
                    wallet,
                    recipients,
                    self.actions,
                    self.transfer,
                    self.timeout,
                    [(q, created) for q in ids],
                ),
                work,
            )
        )
        if set(hashes) != set(ids):
            raise lib.OpsError("fift did not build every request")
        self.request_hashes = hashes
        context = HIGHLOAD_CONTEXT.hex()
        key = str(self.state / "highload.key")

        def sign(query_id: int) -> None:
            if getattr(self, "qualification", None):
                self.qualification.native_healthy()
            out = lib.run(
                [self.args.key_tool, "sign", key, hashes[query_id], context], timeout=30
            ).stdout.strip()
            signature = bytes.fromhex(out)
            if len(signature) != MLDSA44_SIGNATURE_BYTES:
                raise lib.OpsError(f"the key tool printed a {len(signature)}-byte signature")
            (work / f"sig-{query_id}.bin").write_bytes(signature)

        with ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(sign, ids))
        value = self.value
        bodies = []
        externals = []
        at = 0
        valid_until = int(time.time()) + EXTERNAL_TTL
        for relayer, count in plan:
            mine = ids[at : at + count]
            at += count
            name = f"ext-{relayer.index}-{relayer.seqno}-{mine[0]}.boc"
            bodies.append(
                external_body(
                    relayer.base,
                    relayer.address,
                    relayer.subwallet,
                    relayer.seqno,
                    valid_until,
                    [(q, value) for q in mine],
                    name,
                )
            )
            externals.append((relayer, mine, work / name))
        self.fift(externals_program(self.global_id, wallet, bodies), work)
        for _, _, path in externals:
            if not path.is_file():
                raise lib.OpsError(f"fift did not write {path.name}")
        return externals

    def links(self, work: Path) -> None:
        """The relayer keys, visible to Fift in the work directory."""
        for path in self.state.glob("relayer-*.pk"):
            target = work / path.name
            if not target.exists():
                target.symlink_to(path)

    # -- safety

    # Monotonic seconds for the unanswered-node window; a test replaces it.
    clock = staticmethod(time.monotonic)

    def unanswered_stop(self) -> float:
        return float(getattr(self.args, "unanswered_stop", None) or UNANSWERED_STOP_SECONDS)

    def endpoint_health(self):
        """The per-endpoint answer record of the load call (lib.EndpointHealth), if any."""
        return getattr(getattr(getattr(self, "chain", None), "rpc", None), "health", None)

    def unanswered(
        self, key: str, exc: BaseException, since: float, url: str | None = None
    ) -> str | None:
        """Record that `key` did not answer a read begun at `since`. A stop reason once
        it has answered nothing for --unanswered-stop seconds, None before that. The
        window starts at the endpoint's first failed attempt wherever it happened (a
        verification or poll read included), not at this read. A read skipped for
        its pass deadline while the endpoint is answering is no failure."""
        health = self.endpoint_health()
        failing = health.failing_since(url) if health is not None and url else None
        if isinstance(exc, lib.ReadDeadline) and failing is None:
            print(f"load: {key} not read this pass ({exc})", flush=True)
            return None
        if failing is not None:
            since = min(since, failing)
        table = self.__dict__.setdefault("unanswered_since", {})
        first = table[key] = min(table.get(key, since), since)
        silent = self.clock() - first
        if silent >= self.unanswered_stop():
            return f"{key} did not answer for {silent:.0f} s: {exc}"
        print(f"load: {key} did not answer ({str(exc)[:200]}); still running", flush=True)
        return None

    def answered(self, key: str) -> None:
        self.__dict__.setdefault("unanswered_since", {}).pop(key, None)

    def balances(self, wallet: str, relayers: list[Relayer]) -> dict[str, int]:
        out = {"wallet": self.chain.account(wallet)[1]}
        for relayer in relayers:
            out[relayer.base] = self.chain.account(relayer.address)[1]
        return out

    def refill(self, relayers: list[Relayer], done: threading.Event) -> None:
        """Top relayers back up from the funding owner, off the send loop: the relayers
        pay for every batch (value for compute, import and forwarding fees)."""
        amount = parse_tos(self.args.relayer_amount, "--relayer-amount")
        while not done.wait(5):
            if getattr(self, "qualification", None) and (self.stop or self.qualification.halted):
                return
            for relayer in relayers:
                if done.is_set() or (
                    getattr(self, "qualification", None)
                    and (self.stop or self.qualification.halted)
                ):
                    return
                # A balance read the node refuses for now (after its own retries) is
                # tried again next round, until the node has been silent for
                # --unanswered-stop; any other read error and any funding error
                # stop the run at once.
                key = "the relayer balance reads"
                started = self.clock()
                try:
                    balance = self.chain.account(relayer.address)[1]
                except (lib.OpsError, OSError) as exc:
                    if not lib.transient_read_error(exc):
                        self.refill_error = f"refilling relayer {relayer.index}: {exc}"
                        return
                    reason = self.unanswered(key, exc, started, getattr(self.chain, "url", None))
                    if reason:
                        self.refill_error = f"refilling relayer {relayer.index}: {reason}"
                        return
                    break
                except (KeyError, ValueError) as exc:
                    self.refill_error = f"refilling relayer {relayer.index}: {exc}"
                    return
                self.answered(key)
                try:
                    if done.is_set() or (
                        getattr(self, "qualification", None)
                        and (self.stop or self.qualification.halted)
                    ):
                        return
                    if balance < amount // 3:
                        self.fund_from_owner(
                            relayer.address,
                            amount - balance,
                            f"load-refill-{relayer.index}",
                            None,
                        )
                        self.topped_up += amount - balance
                        by = self.__dict__.setdefault("topped_up_by", {})
                        by[relayer.address] = by.get(relayer.address, 0) + amount - balance
                except (lib.OpsError, OSError, KeyError, ValueError) as exc:
                    self.refill_error = f"refilling relayer {relayer.index}: {exc}"
                    return

    def check_safety(
        self, wallet: str, relayers: list[Relayer], strict: bool = False
    ) -> str | None:
        """A reason to stop, or None. A node that fails a read is a reason only once it
        has answered nothing for --unanswered-stop seconds (each read already retries
        a refusal for now); `strict`, before the run starts, refuses on any failure.

        Every read of one check, budget waits and retries included, fits one bounded
        pass, so the loop comes back to its other work. A pass reads the stalest
        observation first, so one cut short is resumed where it stopped, and any
        required observation (a head, a balance, the qualified genesis and fee
        check) left unread for --unanswered-stop seconds is itself a reason."""
        if self.refill_error:
            return self.refill_error
        with lib.read_deadline(None if strict else self.clock() + SAFETY_PASS_SECONDS):
            return self.safety_reads(wallet, relayers, strict)

    def safety_checks(self, wallet: str, relayers: list[Relayer]) -> list:
        """The required observations, in their natural order: (name, endpoint,
        read, fail_closed). A read returns a stop reason or None; a fail_closed one
        stops on any error it raises once its read was attempted."""
        checks: list = []
        if self.qualified_running():
            # One observation per source: a pass cut short keeps the genesis
            # answers it has, and the next pass reads the sources it did not reach.
            for source in self.qualified_genesis_urls():
                checks.append(
                    (
                        f"{source} (qualified genesis)",
                        source,
                        functools.partial(self.check_url_genesis, source),
                        True,
                    )
                )
        for url in [self.chain.url] + list(self.args.watch_rpc or []):
            checks.append((url, url, functools.partial(self.head_check, url), False))
        floor = parse_tos(self.args.wallet_floor, "--wallet-floor")
        relayer_floor = parse_tos(self.args.relayer_floor, "--relayer-floor")
        owner_floor = parse_tos(self.args.owner_floor, "--owner-floor")
        _, owner = self.funding_owner()
        url = self.chain.url
        checks.append(
            (
                f"{url} (wallet balance)",
                url,
                functools.partial(self.floor_check, wallet, floor, "the wallet balance"),
                False,
            )
        )
        for relayer in relayers:
            checks.append(
                (
                    f"{url} (relayer {relayer.index} balance)",
                    url,
                    functools.partial(
                        self.floor_check,
                        relayer.address,
                        relayer_floor,
                        f"relayer {relayer.index} balance",
                    ),
                    False,
                )
            )
        checks.append(
            (
                f"{url} (funding owner balance)",
                url,
                functools.partial(
                    self.floor_check, owner, owner_floor, "the funding owner's balance"
                ),
                False,
            )
        )
        return checks

    def qualified_running(self) -> bool:
        return bool(getattr(self, "qualification", None)) and hasattr(
            self, "qualification_start_balances"
        )

    def qualified_fee_check(self, wallet: str, relayers: list[Relayer]) -> str | None:
        """The observed fee stop, from the latest balance observation of the wallet
        and of each relayer (each one's own read, bounded in age by the safety
        check), with each relayer's top-ups as they stood when its balance was
        read. None until every one of them has been read once."""
        latest = self.__dict__.setdefault("balance_reads", {})
        addresses = [wallet] + [relayer.address for relayer in relayers]
        if any(address not in latest for address in addresses):
            return None
        held = sum(latest[address][0] for address in addresses)
        topped = sum(latest[address][1] for address in addresses)
        spent = sum(self.qualification_start_balances.values()) + topped - held
        if self.qualification.observe_fees(spent):
            return "qualified observed fee stop reached (in-flight costs may still settle)"
        return None

    def head_check(self, url: str) -> str | None:
        age = head_age(Chain(url, self.chain.rpc))
        if age > MAX_HEAD_AGE:
            return f"{url} masterchain head is {age} s old"
        return None

    def floor_check(self, address: str, floor: int, what: str) -> str | None:
        balance = self.chain.account(address)[1]
        topped = self.__dict__.setdefault("topped_up_by", {}).get(address, 0)
        self.__dict__.setdefault("balance_reads", {})[address] = (balance, topped)
        if balance < floor:
            return f"{what} {balance / NANO:.3f} TOS is below the floor"
        return None

    def safety_reads(self, wallet: str, relayers: list[Relayer], strict: bool) -> str | None:
        checks = self.safety_checks(wallet, relayers)
        # seen: when each observation last completed (its age bounds the run);
        # tried: when its read last ended, answered or not (it orders the reads).
        seen = self.__dict__.setdefault("safety_seen", {})
        tried = self.__dict__.setdefault("safety_tried", {})
        begun = self.clock()
        for name, *_ in checks:
            seen.setdefault(name, begun)
            tried.setdefault(name, begun)
        # Least recently tried first (ties in natural order): reads a pass cut short
        # did not start go first next pass, and a failing read goes to the back
        # instead of taking every pass from the others.
        order = checks if strict else sorted(checks, key=lambda check: tried[check[0]])
        for name, url, read, fail_closed in order:
            started = self.clock()
            try:
                reason = read()
            except LOAD_READ_ERRORS as exc:
                if not isinstance(exc, lib.ReadDeadline):
                    tried[name] = self.clock()
                if strict:
                    return f"{url} did not answer: {exc}"
                if fail_closed:
                    if not isinstance(exc, lib.ReadDeadline):
                        return str(exc)
                    print(f"load: {name} not read this pass ({exc})", flush=True)
                    break
                reason = self.unanswered(name, exc, started, url)
                if reason:
                    return reason
                if isinstance(exc, lib.ReadDeadline):
                    break  # the pass is over: the reads left go first next pass
                continue
            self.answered(name)
            seen[name] = tried[name] = self.clock()
            if reason:
                return reason
        if strict:
            return None
        if self.qualified_running():
            reason = self.qualified_fee_check(wallet, relayers)
            if reason:
                return reason
        now, stop = self.clock(), self.unanswered_stop()
        for name, *_ in checks:
            unread = now - seen[name]
            if unread >= stop:
                return f"{name} has not been read for {unread:.0f} s"
        return None

    # -- run

    def required_value(self, wallet: str, actions: int | None = None) -> int:
        result = self.chain.rpc(
            self.chain.url,
            "runGetMethod",
            address=wallet,
            method="get_required_value",
            stack=[["num", str(actions or self.actions)]],
        )
        if result.get("exit_code") != 0:
            raise lib.OpsError(f"get_required_value failed: {result}")
        return int(result["stack"][0][1], 0)

    def processed(self, wallet: str, query_id: int) -> bool:
        return self.processed_on(self.chain.url, wallet, query_id)

    def processed_on(self, url: str, wallet: str, query_id: int) -> bool:
        result = self.chain.rpc(
            url,
            "runGetMethod",
            address=wallet,
            method="processed?",
            stack=[["num", str(query_id)], ["num", "0"]],
        )
        if result.get("exit_code") != 0:
            raise lib.OpsError(f"processed? failed: {result}")
        return int(result["stack"][0][1], 0) != 0

    def measure_gas(self, wallet: str) -> int | None:
        """Median gas of the wallet's recent executed batches, from the chain."""
        price, lump = price_and_lump(self.required_value(wallet, 1), self.required_value(wallet, 2))
        txs = self.chain.transactions(wallet, 20)
        gas = sorted(g for g in (gas_from_transaction(t, price, lump) for t in txs) if g)
        return gas[len(gas) // 2] if gas else None

    def gas_per_batch(self) -> int:
        return self.measured_gas or batch_gas(self.actions)

    def dry_run(self) -> Path:
        wallet, relayers = self.ensure_keys(1)
        relayer = relayers[0]
        try:
            if self.chain.account(relayer.address)[0] == "active":
                relayer.seqno = self.chain.seqno(relayer.address)
        except (lib.OpsError, OSError) as exc:
            print(f"cannot read relayer 0 ({exc}); signing with seqno 0")
        stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
        work = lib.private_dir(self.state / f"dry-run-{stamp}")
        self.links(work)
        self.value = submission_value(self.chain_required_or_estimate(wallet))
        [(_, ids, path)] = self.build(work, wallet, [relayer.address], [(relayer, 1)])
        size = path.stat().st_size
        report = {
            "wallet": wallet,
            "relayer": relayer.address,
            "relayer_seqno": relayer.seqno,
            "query_ids": ids,
            "actions": self.actions,
            "transfers_mode": self.args.transfers,
            "transfer_nanotos": self.transfer,
            "submission_value_nanotos": self.value,
            "estimated_gas": batch_gas(self.actions),
            "external_bytes": size,
            "external": path.name,
        }
        lib.write_new_json(work / "dry-run.json", report, 0o600)
        print(json.dumps(report, indent=2))
        print(f"dry run: one batch signed and kept in {work}, nothing broadcast")
        return work

    def chain_required_or_estimate(self, wallet: str) -> int:
        try:
            if self.chain.account(wallet)[0] == "active":
                return self.required_value(wallet)
        except (lib.OpsError, OSError):
            pass
        # Not deployed yet: the gas price from ConfigParam 21 is not read here, so use a
        # generous fixed quote (10 nanotos per gas).
        return 10 * (batch_gas(self.actions) + 60_000)

    def rate(self) -> tuple[float, float | None]:
        if self.args.batches_per_second:
            return float(self.args.batches_per_second), None
        before = basechain_heads(self.chain)
        start = time.monotonic()
        time.sleep(self.args.measure_seconds)
        interval = block_interval(before, basechain_heads(self.chain), time.monotonic() - start)
        return batch_rate(
            int(self.args.target_gas_per_block), batch_gas(self.actions), interval
        ), interval

    def run(self) -> dict:
        relayer_count = int(self.args.relayers)
        if not 1 <= relayer_count <= 64:
            raise lib.OpsError("--relayers must be 1..64")
        self.previous = previous_wallets(self.args)
        if getattr(self, "qualification", None):
            self.check_qualified_genesis()
        if self.args.dry_run:
            self.dry_run()
            return {}
        if getattr(self.args, "native_finality", False):
            self.start_native_from_existing_wallet()
        wallet, relayers = self.ensure_keys(relayer_count)
        self.deploy(wallet, relayers)
        recipients = [r.address for r in relayers]
        self.value = submission_value(self.required_value(wallet))
        rate, interval = self.rate()
        delivered = rate * self.actions
        if self.args.transfers == "deliver" and delivered > MAX_DELIVERED_PER_SECOND:
            raise lib.OpsError(
                f"{delivered:.0f} delivered transfers/s would build a dispatch-queue backlog "
                f"(over {MAX_DELIVERED_PER_SECOND}/s); use --transfers skip or fewer actions"
            )
        reason = self.check_safety(wallet, relayers, strict=True)
        if reason:
            raise lib.OpsError(f"not starting: {reason}")
        self.scan_rate = rate
        if not getattr(self, "qualification", None):
            # Scans read only what the wallet executes from here on.
            latest = self.chain.transactions(wallet, 1)
            cursor = transaction_cursor(latest[0]) if latest else None
            if latest and cursor is None:
                raise lib.OpsError("not starting: the wallet's last transaction is unreadable")
            self.wallet_seen_lt = cursor[0] if cursor else 0
        start_balances = self.balances(wallet, relayers)
        self.qualification_start_balances = start_balances
        print(
            f"load: {rate:.2f} batches/s of {self.actions} transfers "
            f"(~{rate * batch_gas(self.actions):,.0f} gas/s"
            + (f", block interval {interval:.3f} s" if interval else "")
            + f"), {len(relayers)} relayers, {self.args.duration} s",
            flush=True,
        )
        work = Path(tempfile.mkdtemp(prefix="load-", dir=self.state))
        self.links(work)
        started = time.time()
        started_monotonic = time.monotonic()
        if getattr(self, "native_observer", None) is not None and (
            getattr(self.args, "native_slo_population", None) == "fixed-stage"
        ):
            started_monotonic = self.native_observer.begin_stage(self.args.duration)
        stop_reason = "duration reached"
        old_handler = signal.signal(signal.SIGINT, self.on_sigint)
        refill_done = threading.Event()
        refiller = threading.Thread(target=self.refill, args=(relayers, refill_done), daemon=True)
        refiller.start()
        pool = ThreadPoolExecutor(max_workers=max(8, len(relayers)))
        tokens = 0.0
        last = time.monotonic()
        next_log = last + 1
        next_safety = last + 5
        next_poll = last
        pending_checks: list[tuple[float, int]] = []
        log_prev = dict(self.counts)
        try:
            while not self.stop:
                if self.qualification and self.qualification.halted:
                    self.stop = True
                    break
                now = time.monotonic()
                elapsed = (
                    time.monotonic() - started_monotonic
                    if getattr(self, "qualification", None)
                    else time.time() - started
                )
                if elapsed >= self.args.duration:
                    break
                tokens = min(tokens + rate * (now - last), rate * 2 + SUBMISSIONS_PER_EXTERNAL)
                last = now
                if now >= next_poll:
                    next_poll = now + POLL_SECONDS
                    self.poll_relayers(relayers, pending_checks, pool.map)
                free = [r for r in relayers if not r.inflight]
                plan = []
                routes = []
                pack = pack_size(rate)
                for relayer in free:
                    if tokens < pack:
                        break
                    route = next((e for e in self.endpoints if e[1].allow(now)), None)
                    if route is None:
                        break
                    route[1].record(now)
                    plan.append((relayer, pack))
                    routes.append(route[0])
                    tokens -= pack
                if plan:
                    externals = self.build(work, wallet, recipients, plan)
                    results = list(pool.map(self.send, externals, routes))
                    for (relayer, ids, path), error, route in zip(externals, results, routes):
                        if not isinstance(error, AdmissionClosed):
                            self.counts["externals_sent"] += 1
                            self.counts["batches_sent"] += len(ids)
                        path.unlink(missing_ok=True)
                        for q in ids:
                            (work / f"req-{q}.boc").unlink(missing_ok=True)
                            (work / f"sig-{q}.bin").unlink(missing_ok=True)
                        if isinstance(error, AdmissionClosed):
                            continue
                        if error:
                            self.fail(relayer, len(ids), error)
                            seqno = self.try_seqno(relayer)
                            if seqno is not None:
                                relayer.seqno = seqno
                        else:
                            relayer.route = route
                            sent_at = time.time()
                            relayer.inflight = {
                                "seqno": relayer.seqno,
                                "ids": ids,
                                "expires": sent_at + EXTERNAL_TTL + 5,
                                "poll_at": sent_at + FIRST_SEQNO_POLL,
                            }
                            if not getattr(self, "qualification", None):
                                self.watch(ids)
                self.verify(wallet, pending_checks)
                if self.measured_gas is None and self.counts["verified"] >= 8:
                    rate = self.remeasure(wallet, rate, interval)
                if now >= next_safety:
                    next_safety = now + 5
                    reason = self.check_safety(wallet, relayers)
                    if reason:
                        stop_reason = f"safety stop: {reason}"
                        print(f"load: {stop_reason}", flush=True)
                        break
                if now >= next_log:
                    next_log = now + 1
                    delta = {k: self.counts[k] - log_prev[k] for k in self.counts}
                    log_prev = dict(self.counts)
                    print(
                        f"{time.strftime('%H:%M:%S', time.gmtime())} "
                        f"sent {delta['batches_sent']} accepted {delta['batches_accepted']} "
                        f"failed {delta['batches_failed']} | totals sent "
                        f"{self.counts['batches_sent']} accepted {self.counts['batches_accepted']} "
                        f"failed {self.counts['batches_failed']} executed {self.counts['verified']} "
                        f"refused {self.counts['refused']} in flight "
                        f"{sum(1 for r in relayers if r.inflight)}",
                        flush=True,
                    )
                time.sleep(0.05)
            offering_seconds_monotonic = time.monotonic() - started_monotonic
            if self.stop:
                stop_reason = "interrupted"
            if getattr(self, "qualification", None):
                self.qualification.halt("end_of_offering")
            # Let what is in flight land or expire, then check the last ones.
            deadline = time.time() + EXTERNAL_TTL + 10
            while any(r.inflight for r in relayers) and time.time() < deadline:
                self.poll_relayers(relayers, pending_checks, map)
                time.sleep(POLL_SECONDS)
            deadline = time.time() + EXECUTION_GRACE + 5
            while pending_checks and time.time() < deadline:
                self.verify(wallet, pending_checks)
                time.sleep(1)
            for item in pending_checks:
                self.counts["unconfirmed"] += len(item[1])
        finally:
            signal.signal(signal.SIGINT, old_handler)
            if getattr(self, "qualification", None):
                self.stop = True
                self.qualification.halt("exception_or_final_cleanup")
            try:
                self.stop_refiller(refiller, refill_done)
            finally:
                pool.shutdown(wait=True)
                shutil.rmtree(work, ignore_errors=True)
        ended = time.time()
        end_balances = self.balances(wallet, relayers)
        spent = sum(start_balances.values()) + self.topped_up - sum(end_balances.values())
        accepted = self.counts["batches_accepted"]
        summary = {
            "started": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(started)),
            "ended": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ended)),
            "seconds": round(ended - started, 1),
            "stop_reason": stop_reason,
            "wallet": wallet,
            "relayers": len(relayers),
            "actions_per_batch": self.actions,
            "transfers_mode": self.args.transfers,
            "transfer_nanotos": self.transfer,
            "target_batches_per_second": round(rate, 3),
            "measured_block_interval": interval,
            "target_gas_per_block": self.args.target_gas_per_block,
            **self.counts,
            "transfers": accepted * self.actions,
            "transfers_delivered": accepted * self.actions
            if self.args.transfers == "deliver"
            else 0,
            "relayer_top_ups_tos": round(self.topped_up / NANO, 6),
            "gas_per_batch": self.gas_per_batch(),
            "gas_per_batch_measured": bool(self.measured_gas),
            "estimated_gas": accepted * self.gas_per_batch(),
            "estimated_gas_per_second": round(
                accepted * self.gas_per_batch() / max(ended - started, 1)
            ),
            "balances_start_nanotos": start_balances,
            "balances_end_nanotos": end_balances,
            "fees_spent_tos": round(spent / NANO, 6),
        }
        stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime(started))
        if getattr(self, "qualification", None):
            if getattr(self, "native_observer", None) is not None:
                self.native_observer.finish()
                self.native_observer = None
            summary["qualification"] = self.qualification.finish()
            summary["offering_seconds_monotonic"] = offering_seconds_monotonic
        lib.write_new_json(self.state / f"summary-{stamp}.json", summary, 0o600)
        print(json.dumps(summary, indent=2))
        return summary

    def remeasure(self, wallet: str, rate: float, interval: float | None) -> float:
        """Replace the profile estimate with the chain's figure; at a gas target, rescale."""
        try:
            gas = self.measure_gas(wallet)
        except (lib.OpsError, OSError, KeyError, ValueError) as exc:
            print(f"load: cannot measure gas yet: {exc}", flush=True)
            gas = None
        if gas is None:
            self.measured_gas = 0  # tried; keep the estimate
            return rate
        self.measured_gas = gas
        if interval and self.args.target_gas_per_block:
            rate = batch_rate(int(self.args.target_gas_per_block), gas, interval)
            self.scan_rate = rate
        print(f"load: measured {gas:,} gas per batch; rate {rate:.2f} batches/s", flush=True)
        return rate

    def on_sigint(self, _signum, _frame) -> None:
        print("load: interrupted, stopping after the messages in flight", flush=True)
        self.stop = True
        if getattr(self, "qualification", None):
            self.qualification.halt("signal_stop")

    def try_seqno(self, relayer: Relayer) -> int | None:
        """The relayer's seqno, read where it was sent: the reads spread over the
        endpoints, each of which admits 600 requests per 10 s from one address."""
        try:
            return (relayer.route or self.chain).seqno(relayer.address)
        except (lib.OpsError, OSError, KeyError, ValueError):
            return None

    def send(
        self, external: tuple[Relayer, list[int], Path], route: Chain
    ) -> str | AdmissionClosed | None:
        try:
            if getattr(self, "qualification", None):
                self.check_send_genesis(route)
                offer_started = time.monotonic()
                if getattr(self.qualification, "native", None) is not None:
                    try:
                        payload = self.qualification.offer(
                            external[1],
                            external[2],
                            {q: self.request_hashes[q] for q in external[1]},
                        )
                    except AdmissionClosed as exc:
                        return exc
                else:
                    payload = self.qualification.offer(external[1], external[2])
                offer_returned = time.monotonic()
            else:
                payload = external[2].read_bytes()
            self.check_native_admission()
            send_started = time.monotonic()
            returned = False
            try:
                route.send_boc(payload)
                returned = True
            finally:
                send_finished = time.monotonic()
                if getattr(self, "qualification", None):
                    # Persist only after the original single HTTP attempt. This
                    # diagnoses local admission/dispatch versus ingress delay;
                    # a returned call is not acceptance or native execution.
                    with self.qualification.guard:
                        self.qualification.event(
                            "broadcast_timing",
                            query_ids=external[1],
                            relayer=getattr(external[0], "address", None),
                            offer_call_started_monotonic_seconds=offer_started,
                            offer_call_returned_monotonic_seconds=offer_returned,
                            send_call_started_monotonic_seconds=send_started,
                            send_call_finished_monotonic_seconds=send_finished,
                            outcome="returned" if returned else "raised",
                        )
        except (lib.OpsError, OSError, ValueError) as exc:
            if getattr(self, "qualification", None):
                self.stop = True
                self.qualification.halt("send_uncertainty_or_refusal")
            return str(exc)
        return None

    def check_native_admission(self):
        qualification = getattr(self, "qualification", None)
        if qualification is not None and qualification.native is not None:
            qualification.native_healthy()
            if self.stop or qualification.halted:
                raise lib.OpsError("qualified native admission stopped")

    def fail(self, relayer: Relayer, batches: int, error: str) -> None:
        self.counts["batches_failed"] += batches
        self.counts["externals_failed"] += 1
        if getattr(self, "qualification", None):
            self.stop = True
            self.qualification.halt("send_or_expiry_failure")
        if "rate limit" in error:
            # The node's admission window, not this relayer: not a retry.
            self.counts["externals_throttled"] += 1
            return
        relayer.retries += 1
        print(f"relayer {relayer.index}: {error[:200]}", flush=True)
        if relayer.retries > self.args.max_retries:
            raise lib.OpsError(
                f"relayer {relayer.index} failed {relayer.retries} times in a row: {error[:200]}"
            )

    def settle(self, relayer: Relayer, seqno: int | None, checks: list) -> None:
        flight = relayer.inflight
        if flight is None:
            return
        if seqno is not None and seqno > flight["seqno"]:
            relayer.seqno = seqno
            relayer.inflight = None
            relayer.retries = 0
            self.counts["batches_accepted"] += len(flight["ids"])
            if getattr(self, "qualification", None):
                self.qualification.accept(flight["ids"])
            accepted = time.time()
            # Qualified latency measures actual observations, without an artificial
            # post-acceptance hold. Pending queries retain the bounded retry grace.
            first_check = accepted if getattr(self, "qualification", None) else accepted + 3
            checks.append((first_check, flight["ids"], accepted + EXECUTION_GRACE))
        elif time.time() > flight["expires"]:
            relayer.inflight = None
            if seqno is not None:
                relayer.seqno = seqno
            self.unwatch(flight["ids"])
            self.fail(relayer, len(flight["ids"]), "the external message expired unprocessed")

    def poll_relayers(self, relayers: list[Relayer], checks: list, mapper=map) -> int:
        """Read the seqno of each relayer in flight whose read is due, and settle it.
        The first read waits FIRST_SEQNO_POLL after the send, later ones follow at
        seqno_poll_interval of the relayers in flight. Returns the reads made."""
        now = time.time()
        busy = [r for r in relayers if r.inflight]
        due = [r for r in busy if now >= r.inflight.get("poll_at", 0)]
        if not due:
            return 0
        again = seqno_poll_interval(len(busy))
        pass_end = self.clock() + POLL_PASS_SECONDS

        def read(relayer: Relayer) -> int | None:
            # The pool's threads each bound their read by the same pass deadline.
            with lib.read_deadline(pass_end):
                return self.try_seqno(relayer)

        for relayer, seqno in zip(due, list(mapper(read, due))):
            self.settle(relayer, seqno, checks)
            if relayer.inflight:
                relayer.inflight["poll_at"] = time.time() + again
        return len(due)

    def watch(self, ids: list[int]) -> None:
        """Expect `ids` in the wallet's transactions, by the hash of their signed request."""
        hashes = self.__dict__.setdefault("watched_hashes", {})
        by_id = self.__dict__.setdefault("watched_ids", {})
        for query_id in ids:
            request_hash = self.request_hashes[query_id]
            hashes[request_hash] = query_id
            by_id[query_id] = request_hash

    def unwatch(self, ids: list[int]) -> None:
        hashes = self.__dict__.setdefault("watched_hashes", {})
        by_id = self.__dict__.setdefault("watched_ids", {})
        executed = self.__dict__.setdefault("executed_ids", set())
        for query_id in ids:
            hashes.pop(by_id.pop(query_id, None), None)
            executed.discard(query_id)

    def scan_wallet(self, wallet: str) -> int:
        """Mark every watched query id the wallet executed since the last scan: newest
        page first, back by previous lt until the last lt already seen, at most
        WALLET_PAGES_PER_SCAN pages (an id a scan misses is left to the getter).
        Returns the calls made."""
        hashes = self.__dict__.setdefault("watched_hashes", {})
        by_id = self.__dict__.setdefault("watched_ids", {})
        executed = self.__dict__.setdefault("executed_ids", set())
        seen = getattr(self, "wallet_seen_lt", None)
        limit = wallet_scan_limit(getattr(self, "scan_rate", 1.0))
        newest = None
        cursor: tuple[int, str] | None = None
        calls = 0
        for _ in range(WALLET_PAGES_PER_SCAN):
            params = {} if cursor is None else {"lt": str(cursor[0]), "hash": cursor[1]}
            calls += 1
            page = self.chain.rpc(
                self.chain.url, "getTransactions", address=wallet, limit=limit, **params
            )
            if not isinstance(page, list):
                raise lib.OpsError(f"getTransactions answered {str(page)[:200]}")
            cursor, reached = None, False
            for tx in page:
                position = transaction_cursor(tx) if isinstance(tx, dict) else None
                if position is None:
                    raise lib.OpsError("getTransactions answered an unreadable transaction")
                lt, prev_lt, prev_hash = position
                newest = lt if newest is None else max(newest, lt)
                if seen is not None and lt <= seen:
                    reached = True
                    break
                query_id = hashes.pop(executed_request_hash(tx) or "", None)
                if query_id is not None:
                    by_id.pop(query_id, None)
                    executed.add(query_id)
                cursor = (prev_lt, prev_hash) if prev_lt else None
            if reached or seen is None or len(page) < limit or cursor is None:
                break
        if newest is not None:
            self.wallet_seen_lt = max(seen or 0, newest)
        return calls

    def verify(self, wallet: str, checks: list) -> None:
        """Whether the wallet executed accepted batches, from its transaction list: one
        scan every VERIFY_SCAN_SECONDS, whatever the number of batches. A full shard
        carries inbound messages over to later blocks, so an id not seen yet waits
        until EXECUTION_GRACE after its acceptance; from VERIFY_FALLBACK_SECONDS before
        that, the wallet's processed? getter is asked for it, and an id the wallet
        still has not recorded when the grace ends is refused."""
        now = time.time()
        # One bounded pass: every read shares one deadline (budget waits and retry
        # sleeps included); what does not fit waits for the next pass, after the
        # loop's safety check has had its turn.
        pass_end = self.clock() + VERIFY_PASS_SECONDS
        with lib.read_deadline(pass_end):
            if getattr(self, "qualification", None):
                self.verify_qualified(wallet, checks, now)
            else:
                self.verify_pass(wallet, checks, now)

    def verify_pass(self, wallet: str, checks: list, now: float) -> None:
        """The scan and the getter fallback, in turn first: when a pass ends before
        the one that went second could start a read, it goes first next pass, so
        neither can take every pass from the other."""
        first = getattr(self, "verify_first", "scan")
        phases = {
            "scan": lambda: self.scan_phase(wallet, checks, now),
            "getters": lambda: self.getter_phase(wallet, checks, now),
        }
        second = "getters" if first == "scan" else "scan"
        phases[first]()
        skipped = phases[second]()
        self.verify_first = second if skipped else "scan"

    def scan_phase(self, wallet: str, checks: list, now: float) -> bool:
        """One scan when due; True when it was due but not started for the deadline."""
        if not checks or now < getattr(self, "next_wallet_scan", 0):
            return False
        self.next_wallet_scan = now + VERIFY_SCAN_SECONDS
        try:
            self.scan_wallet(wallet)
        except lib.ReadDeadline as exc:
            self.next_wallet_scan = 0
            print(f"load: the wallet's transactions not read this pass ({exc})", flush=True)
            return True
        except LOAD_READ_ERRORS as exc:
            print(f"load: cannot read the wallet's transactions yet: {exc}", flush=True)
        return False

    def getter_phase(self, wallet: str, checks: list, now: float) -> bool:
        """Count the ids scans saw; ask the getter for those unseen near their grace.
        True when a getter read was due but not started for the deadline."""
        executed = self.__dict__.setdefault("executed_ids", set())
        skipped = False
        for item in [c for c in checks if c[0] <= now]:
            checks.remove(item)
            unseen = []
            for query_id in item[1]:
                if query_id in executed:
                    executed.discard(query_id)
                    self.counts["verified"] += 1
                else:
                    unseen.append(query_id)
            if not unseen:
                continue
            if now < item[2] - VERIFY_FALLBACK_SECONDS:
                checks.append((now + VERIFY_SCAN_SECONDS, unseen, item[2]))
                continue
            waiting, untried = [], []
            for query_id in unseen:
                try:
                    done = self.processed(wallet, query_id)
                except lib.ReadDeadline:
                    # Not started for the pass deadline: due again next pass.
                    untried.append(query_id)
                    continue
                except (lib.OpsError, OSError):
                    done = None
                if done:
                    self.counts["verified"] += 1
                    self.unwatch([query_id])
                elif done is False and now >= item[2]:
                    self.counts["refused"] += 1
                    self.unwatch([query_id])
                else:
                    waiting.append(query_id)
            if untried:
                skipped = True
                checks.append((now, untried, item[2]))
            if waiting:
                checks.append((now + 3, waiting, item[2]))
        return skipped

    def qualified_genesis_urls(self) -> list[str]:
        """Every source a qualified run reads or sends through, each once."""
        urls = [
            self.chain.url,
            self.args.confirm_rpc,
            *(self.args.watch_rpc or []),
            *(self.args.send_rpc or []),
        ]
        return list(dict.fromkeys(url for url in urls if url))

    def check_url_genesis(self, url: str) -> None:
        from load_qualification import check_genesis

        check_genesis(
            self.chain.rpc(url, "getMasterchainInfo"),
            self.args.expected_genesis_root,
            self.args.expected_genesis_file,
        )

    def check_qualified_genesis(self):
        for url in self.qualified_genesis_urls():
            self.check_url_genesis(url)

    def check_send_genesis(self, route):
        from load_qualification import check_genesis

        check_genesis(
            route.rpc(route.url, "getMasterchainInfo"),
            self.args.expected_genesis_root,
            self.args.expected_genesis_file,
        )

    def stop_refiller(self, refiller, done):
        if getattr(self, "qualification", None):
            self.stop = True
            self.qualification.halt("refiller_cleanup")
        done.set()
        refiller.join(timeout=120)
        if getattr(self, "qualification", None) and refiller.is_alive():
            self.qualification.uncertain_funding()
            raise lib.OpsError("funding thread still active; original run remains unfinished")

    def verify_qualified(self, wallet, checks, now):
        """Each due id from native finality, or from processed? on --rpc then on
        --confirm-rpc. An id whose read the pass deadline did not let start stays
        pending, due again next pass, whatever its grace: only a read made can make
        it unconfirmed."""
        # Ids whose --rpc answer was already processed: a pass cut short before the
        # confirmation keeps it, and the next pass asks only --confirm-rpc. The
        # wallet keeps a processed id recorded, so the answer stays true.
        first = self.__dict__.setdefault("qualified_first_source", set())
        untried = []
        for item in [c for c in checks if c[0] <= now]:
            checks.remove(item)
            remaining = []
            for query in item[1]:
                try:
                    if self.qualification.native is not None:
                        done = self.qualification.native.finalized(query)
                    else:
                        if query not in first and self.processed(wallet, query):
                            first.add(query)
                        done = query in first and self.processed_on(
                            self.args.confirm_rpc, wallet, query
                        )
                except lib.ReadDeadline:
                    untried.append((query, item[2]))
                    continue
                except (lib.OpsError, OSError):
                    done = None
                if done:
                    first.discard(query)
                    self.counts["verified"] += 1
                    self.qualification.terminal(query, True)
                elif now < item[2]:
                    remaining.append(query)
                else:
                    first.discard(query)
                    self.counts["unconfirmed"] += 1
                    self.qualification.terminal(query, False)
                    self.stop = True
            if remaining:
                checks.append((now + 3, remaining, item[2]))
        # Untried ids lead the next pass, in their order, so later ids cannot keep
        # taking the pass from them.
        checks[:0] = [(now, [query], grace) for query, grace in untried]

    def native_admission(self):
        """The native collector's admission to the load call's request budget: every
        history-page attempt waits for room on its endpoint, up to the capture's own
        deadline. None without a budget (a call that is not load_rpc's)."""
        budget = getattr(getattr(getattr(self, "chain", None), "rpc", None), "budget", None)
        if budget is None:
            return None

        def admit(url: str, deadline: float) -> bool:
            try:
                with lib.read_deadline(deadline):
                    budget.take(url)
            except lib.ReadDeadline:
                return False
            return True

        return admit

    def start_native_observer(self, wallet):
        from load_finality_collector import NativeCollector
        from load_native_observer import NativeObserver

        interval, max_captures = native_capture_policy(
            self.args.duration, getattr(self.args, "native_poll_seconds", None)
        )

        def record(kind, **fields):
            with self.qualification.guard:
                self.qualification.event(kind, **fields)

        # The ConfigParam 8 version the captured proofs must carry: the network
        # profile's, the same source as the global id.
        profile = lib.load_profile(getattr(self.args, "profile", lib.PROFILE_PATH))
        global_version = lib.profile_genesis_consensus(profile)[0]
        collector = NativeCollector(
            verifier=self.args.native_verifier,
            verifier_sha256=self.args.native_verifier_sha256,
            anchor=self.args.native_anchor,
            anchor_sha256=self.args.native_anchor_sha256,
            liteserver=self.args.native_liteserver,
            rpc=self.args.rpc,
            confirm_rpc=self.args.confirm_rpc,
            directory=self.qualification.run / "native-captures",
            wallet=wallet,
            code_hash=self.args.native_wallet_code_hash,
            global_id=self.global_id,
            global_version=global_version,
            subwallet_id=HIGHLOAD_SUBWALLET,
            max_captures=max_captures,
            admit=self.native_admission(),
        )
        self.native_observer = NativeObserver(
            collector,
            record,
            self.qualification.halt,
            interval=interval,
            slo_population=getattr(self.args, "native_slo_population", None) or "completion-prefix",
            cutoff_policy=getattr(self.args, "native_cutoff_policy", None) or "fail",
        )
        self.native_observer.bootstrap()
        self.qualification.attach_native(self.native_observer)
        self.native_observer.start()

    def start_native_from_existing_wallet(self):
        # Native mode verifies a deployed wallet before any relayer activation
        # carrier can be signed. New highload setup belongs to preparation.
        for name in ("highload.key", "highload.addr"):
            if not (self.state / name).is_file():
                raise lib.OpsError("native mode requires an existing deployed highload wallet")
        self.start_native_observer(address_from_file(self.state / "highload.addr"))


def native_capture_policy(duration, interval=None):
    interval = 2 if interval is None else interval
    if (
        type(interval) not in (int, float)
        or not math.isfinite(interval)
        or not 0.1 <= interval <= 10
        or type(duration) not in (int, float)
        or not math.isfinite(duration)
        or duration <= 0
    ):
        raise lib.OpsError("native poll interval must be 0.1..10 seconds with finite duration")
    # Include setup/drain margin. Refuse an unsupported horizon before signing;
    # silently clamping the count would exhaust acquisition during a long run.
    if duration > (1000000 - 100) * interval - 600:
        raise lib.OpsError("native poll interval exceeds capture-count budget for duration")
    count = math.ceil((duration + 600) / interval) + 100
    if count > 1000000:
        raise lib.OpsError("native capture-count budget exceeded")
    return interval, count


def run_load(args, chain, global_id, operations=None):
    driver = LoadDriver(args, chain, global_id, operations)
    try:
        result = driver.run()
        if driver.qualification:
            evidence = result.get("qualification", {})
            valid = (
                result.get("stop_reason") == "duration reached"
                and evidence.get("all_queries_observed_executed") is True
                and evidence.get("safe_to_start_new_run") is True
                and result.get("offering_seconds_monotonic", 0) >= args.duration
                and all(
                    result.get(name, 0) == 0
                    for name in ("batches_failed", "refused", "unconfirmed")
                )
            )
            if getattr(args, "native_finality", False):
                native = evidence.get("native_finality", {})
                valid = valid and native.get("latency_criteria_pass") is True
            if not valid:
                raise lib.OpsError(
                    "qualified run did not meet its declared execution window; inspect retained evidence"
                )
        return result
    finally:
        driver.close()


def check_load_args(args: argparse.Namespace) -> None:
    native_fields = (
        "native_verifier",
        "native_verifier_sha256",
        "native_anchor",
        "native_anchor_sha256",
        "native_liteserver",
        "native_wallet_code_hash",
    )
    if getattr(args, "native_finality", False):
        native_capture_policy(args.duration, getattr(args, "native_poll_seconds", None))
        if getattr(args, "native_cutoff_policy", None) == "not-offered" and (
            getattr(args, "native_slo_population", None) != "fixed-stage"
        ):
            raise lib.OpsError("not-offered cutoff requires fixed-stage native population")
        if (
            not getattr(args, "qualify_load", False)
            or args.transfers != "skip"
            or args.actions_per_batch != 254
        ):
            raise lib.OpsError("native finality requires qualified skip profile with 254 actions")
        if not all(getattr(args, field, None) for field in native_fields):
            raise lib.OpsError("native finality requires explicit helper, anchor and wallet pins")
        for field in ("native_verifier_sha256", "native_anchor_sha256", "native_wallet_code_hash"):
            if not re.fullmatch(r"[0-9a-f]{64}", getattr(args, field)):
                raise lib.OpsError("invalid native SHA256/code pin")
    elif (
        any(getattr(args, field, None) for field in native_fields)
        or getattr(args, "native_poll_seconds", None) is not None
        or getattr(args, "native_slo_population", None) is not None
        or getattr(args, "native_cutoff_policy", None) is not None
    ):
        raise lib.OpsError("native options require --native-finality")
    if getattr(args, "qualify_load", False):
        if not getattr(args, "confirm_rpc", None) or args.confirm_rpc == args.rpc:
            raise lib.OpsError("qualified load requires a distinct confirmation RPC")
        for field in ("expected_genesis_root", "expected_genesis_file"):
            if not re.fullmatch(r"[0-9a-f]{64}", getattr(args, field, "") or ""):
                raise lib.OpsError(
                    "qualified load requires explicit full genesis root and file hashes"
                )
        if args.dry_run:
            raise lib.OpsError("qualified dry-run signs: use separate unsigned preparation")
        for field in ("funding_ceiling", "fee_stop"):
            if not getattr(args, field, None) or parse_tos(getattr(args, field), field) <= 0:
                raise lib.OpsError("qualified load requires positive funding and fee ceilings")
    if not args.dry_run and not (args.target_gas_per_block or args.batches_per_second):
        raise lib.OpsError("give --target-gas-per-block or --batches-per-second")
    if not args.dry_run and not args.funding_owner:
        raise lib.OpsError(
            "give --funding-owner NAME: load is funded from a pool owner, never the bootstrap wallet"
        )
    if args.batches_per_second is not None and args.batches_per_second <= 0:
        raise lib.OpsError("--batches-per-second must be positive")
    if args.duration <= 0 or args.max_retries < 0:
        raise lib.OpsError("--duration must be positive and --max-retries not negative")
    if not 1 <= args.wallet_timeout <= 4194303:
        raise lib.OpsError("--wallet-timeout must be 1..4194303 s")
    if args.transfer_nanotos < 0:
        raise lib.OpsError("--transfer-nanotos cannot be negative")
    lib.parse_request_budget(getattr(args, "rpc_budget", DEFAULT_RPC_BUDGET))
    unanswered = getattr(args, "unanswered_stop", UNANSWERED_STOP_SECONDS)
    if not (isinstance(unanswered, (int, float)) and 0 < unanswered < float("inf")):
        raise lib.OpsError("--unanswered-stop must be a positive number of seconds")
    relayer_target = parse_tos(getattr(args, "relayer_amount", "50"), "--relayer-amount")
    relayer_floor = parse_tos(getattr(args, "relayer_floor", "2"), "--relayer-floor")
    if relayer_target // 3 <= relayer_floor:
        raise lib.OpsError(
            "relayer refill threshold (--relayer-amount / 3) must exceed --relayer-floor"
        )
    batch_gas(args.actions_per_batch)


# ---------------------------------------------------------------- main


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--profile", type=Path, default=lib.PROFILE_PATH)
    sub = parser.add_subparsers(dest="command", required=True)
    common = argparse.ArgumentParser(add_help=False)
    for flag in ("--ceremony", "--tos-root", "--fift", "--rpc"):
        common.add_argument(flag, required=True)
    common.add_argument(
        "--confirm-rpc",
        help="a second validator's JSON-RPC; value-moving steps read both and need them to agree",
    )
    p_fund = sub.add_parser("fund", parents=[common])
    p_fund.add_argument("--id", dest="op_id", help="operation id (default: the label)")
    p_fund.add_argument("--to", required=True)
    p_fund.add_argument("--amount", required=True)
    p_fund.add_argument("--label", required=True)
    p_fund.add_argument("--dry-run", action="store_true")
    p_sweep = sub.add_parser("sweep", parents=[common])
    p_sweep.add_argument("--id", default=SWEEP_ID, help="the sweep's operation id")
    p_sweep.add_argument("--dry-run", action="store_true")
    p_sweep.add_argument(
        "--exclude",
        action="append",
        default=[],
        metavar="NAME",
        help="an external validator that was funded and never stood (repeat for each); "
        "recorded in the journal with --reason",
    )
    p_sweep.add_argument("--reason", help="why --exclude's validators are excluded")
    p_sweep.add_argument(
        "--test-ended",
        action="store_true",
        help="the test is over: sweep although standby pools were never promoted",
    )
    p_top_up = sub.add_parser("top-up", parents=[common])
    p_top_up.add_argument("--name", required=True)
    p_top_up.add_argument("--id", required=True, help="the top-up's operation id")
    p_top_up.add_argument("--new", action="store_true", help="create the operation --id")
    p_top_up.add_argument("--amount", required=True)
    p_top_up.add_argument("--dry-run", action="store_true")
    p_owner_fund = sub.add_parser("owner-fund", parents=[common])
    p_owner_fund.add_argument("--name", required=True)
    p_owner_fund.add_argument("--id", required=True, help="the transfer's operation id")
    p_owner_fund.add_argument("--new", action="store_true", help="create the operation --id")
    p_owner_fund.add_argument(
        "--to",
        help="a workchain-0 address or the bootstrap wallet; for a seat with an offline "
        "owner, any active account of workchain 0 or of the masterchain",
    )
    p_owner_fund.add_argument(
        "--to-wallet",
        metavar="WALLET",
        help="for a seat with an offline owner: another wallet of the owner's kind, active "
        "or not, by its public identity file (a recorded owner wallet's name, or the "
        "absolute path of the file)",
    )
    p_owner_fund.add_argument(
        "--to-fee-wallet",
        action="store_true",
        help="for a seat with an offline owner: the fee wallet, up to its cap",
    )
    p_owner_fund.add_argument("--amount", required=True)
    p_owner_fund.add_argument("--purpose", required=True, help="a label for the journal record")
    p_owner_fund.add_argument("--dry-run", action="store_true")
    p_owner_fund.add_argument(
        "--previous-ceremony",
        action="append",
        metavar="DIR",
        help="with --to-fee-wallet, when the fee wallet is made: an earlier epoch's "
        "ceremony, whose wallets must not come back (repeat)",
    )
    owner_tool_arguments(p_owner_fund)
    p_fee_wallet = sub.add_parser("fee-wallet", parents=[common])
    p_fee_wallet.add_argument(
        "--activate",
        action="store_true",
        help="give the fee wallet its first money from the bootstrap wallet and activate it",
    )
    p_fee_wallet.add_argument("--amount", help="with --activate: the first money, in TOS")
    p_fee_wallet.add_argument("--previous-ceremony", action="append", metavar="DIR")
    p_second = sub.add_parser("second-unit", parents=[common])
    p_second.add_argument("--name", required=True)
    owner_tool_arguments(p_second)
    owner_funded_argument(p_second)
    p_return = sub.add_parser("return-principal", parents=[common])
    p_return.add_argument("--name", required=True)
    p_return.add_argument(
        "--group",
        action="append",
        metavar="NAME",
        help="another seat whose withdrawn principal goes back in the same gap (repeat)",
    )
    p_return.add_argument("--dry-run", action="store_true")
    owner_tool_arguments(p_return)
    sub.add_parser("participants", parents=[common])
    p_vacate = sub.add_parser("vacate", parents=[common])
    p_vacate.add_argument("--name", required=True, help="the seat without a stake")
    p_vacate.add_argument("--reason", help="recorded in vacancies.jsonl")
    owner_tool_arguments(p_vacate)
    p_promote = sub.add_parser("promote", parents=[common])
    p_promote.add_argument("--name", required=True, help="standby #1's node name")
    p_promote.add_argument("--vacated", required=True, help="the vacated seat's node name")
    p_promote.add_argument(
        "--summary", help="the standby's onboarding summary (tos-operator.py onboard --out)"
    )
    p_promote.add_argument(
        "--probes", help="tos-coordinator.py standby-probe's samples (JSON lines)"
    )
    p_promote.add_argument(
        "--cancel",
        action="store_true",
        help="cancel a stuck promotion intent before its principal is sent",
    )
    p_skip = sub.add_parser("skip-standby", parents=[common])
    p_skip.add_argument("--name", required=True)
    p_skip.add_argument("--reason", required=True, help="for example not-ready")
    p_excuse = sub.add_parser("excuse", parents=[common])
    p_excuse.add_argument("--name", required=True, help="the seat")
    p_excuse.add_argument("--election-id", required=True, type=int)
    p_excuse.add_argument("--exception", required=True, help="X1 to X6")
    p_excuse.add_argument("--reason", required=True)
    p_pool = sub.add_parser("pool")
    for flag in ("--name", "--operator", "--ceremony", "--tos-root", "--fift"):
        p_pool.add_argument(flag, required=True)
    p_pool.add_argument("--previous-ceremony", action="append", default=[])
    p_pool.add_argument(
        "--quantum-owner",
        metavar="ADDRESS",
        help="record NAME with an offline owner instead of making an owner key here: the "
        "workchain-0 address of a wallet whose keys stay on its owner's offline machine "
        "(a seat's pool, not a standby's; with --owner-wallet)",
    )
    p_pool.add_argument(
        "--owner-wallet",
        metavar="NAME",
        help=f"with --quantum-owner: the directory {OWNER_WALLETS_DIR}/NAME of the ceremony, "
        f"which holds that wallet's public {OWNER_IDENTITY_FILE} and {OWNER_CONFIG_FILE}",
    )
    p_pool.add_argument(
        "--owner-tosctl",
        metavar="PATH",
        help="with --quantum-owner: the owner wallet's own command-line tool, which derives "
        "the wallet's address from its identity file (check-identity)",
    )
    p_onboard = sub.add_parser("onboard", parents=[common])
    p_onboard.add_argument(
        "--reenable-elections",
        action="store_true",
        help="explicitly resume bidding for an existing disabled binding, including interrupted setup",
    )
    p_onboard.add_argument("--name", required=True)
    p_onboard.add_argument("--host", help="a team-operated host, onboarded over SSH")
    p_onboard.add_argument("--ssh-key")
    p_onboard.add_argument(
        "--no-host",
        action="store_true",
        help="an operator-run host: only the coordinator's steps, checked on chain; no SSH",
    )
    p_onboard.add_argument(
        "--team-operator-run",
        action="store_true",
        help="with --no-host: take the team pool (in the genesis set) too, for a team host no "
        "coordinator may log in to; tos-operator.py onboard is run on that host",
    )
    p_onboard.add_argument("--previous-ceremony", action="append", default=[])
    owner_tool_arguments(p_onboard)
    owner_funded_argument(p_onboard)
    p_withdraw = sub.add_parser("withdraw", parents=[common])
    p_withdraw.add_argument("--name", required=True)
    p_withdraw.add_argument("--id", required=True, help="the withdrawal's operation id")
    p_withdraw.add_argument("--new", action="store_true", help="create the operation --id")
    how_much = p_withdraw.add_mutually_exclusive_group(required=True)
    how_much.add_argument("--amount")
    how_much.add_argument("--all", action="store_true")
    p_withdraw.add_argument("--dry-run", action="store_true")
    owner_tool_arguments(p_withdraw)
    p_change = sub.add_parser("change-validator", parents=[common])
    p_change.add_argument("--name", required=True)
    p_change.add_argument("--id", required=True, help="the change's operation id")
    p_change.add_argument("--new", action="store_true", help="create the operation --id")
    p_change.add_argument("--to", required=True, help="the new validator wallet (masterchain)")
    p_change.add_argument("--dry-run", action="store_true")
    owner_tool_arguments(p_change)
    p_reconcile = sub.add_parser("reconcile", parents=[common])
    p_reconcile.add_argument("--wallet", action="append", default=[])
    p_record = sub.add_parser("record", parents=[common])
    p_record.add_argument("--id", required=True)
    outcome = p_record.add_mutually_exclusive_group(required=True)
    outcome.add_argument("--settled", action="store_true")
    outcome.add_argument(
        "--checkpoint", action="store_true", help="Verify the bootstrap closed prefix"
    )
    outcome.add_argument("--failed", choices=("a", "b", "c", "d"))
    outcome.add_argument(
        "--abandoned",
        action="store_true",
        help="Close a verified unsigned planned fund or owner-fund",
    )
    p_record.add_argument(
        "--dry-run",
        action="store_true",
        help="Verify abandonment or a bootstrap checkpoint without recording",
    )
    p_record.add_argument("--hint", help="the wallet or destination transaction hash (hex)")
    p_record.add_argument(
        "--block-boc",
        type=Path,
        help="a sweep's burn block file (lite-client getblock -D), verified by its file hash",
    )
    p_resubmit = sub.add_parser("resubmit", parents=[common])
    p_resubmit.add_argument("--id", required=True)
    p_retry = sub.add_parser("retry", parents=[common])
    p_retry.add_argument("--step", required=True, help="the step id (attempt 1's operation id)")
    p_retry.add_argument("--reason", required=True)
    p_baseline = sub.add_parser("baseline", parents=[common])
    p_baseline.add_argument("--wallet", required=True)
    p_baseline.add_argument("--reason", required=True)
    p_idle = sub.add_parser("owner-idle")
    p_seen = sub.add_parser("owner-seen")
    p_close = sub.add_parser("owner-close")
    p_abandon = sub.add_parser("owner-abandon")
    for p_owner in (p_idle, p_seen, p_close, p_abandon):
        p_owner.add_argument("--ceremony", required=True)
    p_abandon.add_argument("--id", required=True)
    p_abandon.add_argument("--decided-by", required=True, help="who gives the operation up")
    p_abandon.add_argument("--reason", required=True)
    for p_owner in (p_idle, p_seen):
        p_owner.add_argument(
            "--owner-wallet", required=True, metavar="WALLET", help="the owner wallet's name"
        )
    p_seen.add_argument("--reason", required=True)
    p_close.add_argument("--owner-tosctl", required=True, help="the owner wallet's own tool")
    p_close.add_argument("--owner-tosctl-config", help="that tool's general configuration file")
    p_close.add_argument("--id", required=True)
    judged = p_close.add_mutually_exclusive_group(required=True)
    judged.add_argument("--executed", action="store_true")
    judged.add_argument("--not-executed", action="store_true")
    p_close.add_argument("--tx", help="with --executed: the wallet's transaction (hex)")
    p_close.add_argument("--lt", type=int, help="with --executed: its logical time")
    p_close.add_argument("--checked-from", help="with --not-executed: the first transaction read")
    p_close.add_argument(
        "--checked-to", help="with --not-executed: the last one, which changed the authority"
    )
    p_close.add_argument("--checked-count", type=int, help="with --not-executed: how many")
    p_close.add_argument("--source", required=True, help="where the history was read")
    p_close.add_argument("--decided-by", required=True, help="the owner who judged")
    p_close.add_argument("--reason", required=True)
    p_load = sub.add_parser("load", parents=[common])
    p_load.add_argument("--previous-ceremony", action="append", default=[])
    p_load.add_argument("--key-tool", "--signer", dest="key_tool", required=True)
    p_load.add_argument("--state", required=True)
    p_load.add_argument("--deploy-amount", default="50")
    p_load.add_argument("--relayers", type=int, default=16)
    p_load.add_argument("--relayer-amount", default="50")
    rate = p_load.add_mutually_exclusive_group()
    rate.add_argument("--target-gas-per-block", type=int)
    rate.add_argument("--batches-per-second", type=float)
    p_load.add_argument("--actions-per-batch", type=int, default=HIGHLOAD_MAX_ACTIONS)
    p_load.add_argument("--transfers", choices=("skip", "deliver"), default="skip")
    p_load.add_argument("--transfer-nanotos", type=int, default=50_000)
    p_load.add_argument("--duration", type=int, default=300)
    p_load.add_argument("--wallet-timeout", type=int, default=3600)
    p_load.add_argument("--measure-seconds", type=float, default=15)
    p_load.add_argument("--max-retries", type=int, default=5)
    p_load.add_argument("--wallet-floor", default="5")
    p_load.add_argument("--relayer-floor", default="2")
    p_load.add_argument("--funding-owner", help="the pool owner NAME that funds the load")
    p_load.add_argument("--owner-floor", default="100")
    p_load.add_argument("--watch-rpc", action="append")
    p_load.add_argument("--send-rpc", action="append")
    p_load.add_argument(
        "--rpc-budget",
        default=DEFAULT_RPC_BUDGET,
        metavar="REQUESTS/SECONDS",
        help="JSON-RPC calls this run makes to each endpoint, at most (default "
        f"{DEFAULT_RPC_BUDGET}, a third of the node's per-address limit); calls wait for room",
    )
    p_load.add_argument(
        "--unanswered-stop",
        type=float,
        default=UNANSWERED_STOP_SECONDS,
        metavar="SECONDS",
        help="stop when a node has answered no safety read for this long "
        f"(default {UNANSWERED_STOP_SECONDS:g})",
    )
    p_load.add_argument("--dry-run", action="store_true")
    p_load.add_argument("--qualify-load", action="store_true")
    p_load.add_argument("--native-finality", action="store_true")
    p_load.add_argument(
        "--native-poll-seconds",
        type=float,
        help="native capture start spacing (0.1..10 seconds, default 2); slow captures never overlap",
    )
    p_load.add_argument(
        "--native-slo-population",
        choices=("completion-prefix", "fixed-stage"),
        help="explicit percentile admission policy; default completion-prefix",
    )
    p_load.add_argument(
        "--native-cutoff-policy",
        choices=("fail", "not-offered"),
        help="explicit pre-admission cutoff policy; default fail",
    )
    p_load.add_argument("--native-verifier")
    p_load.add_argument("--native-verifier-sha256")
    p_load.add_argument("--native-anchor")
    p_load.add_argument("--native-anchor-sha256")
    p_load.add_argument("--native-liteserver")
    p_load.add_argument("--native-wallet-code-hash")
    p_load.add_argument("--expected-genesis-root")
    p_load.add_argument("--expected-genesis-file")
    p_load.add_argument("--funding-ceiling", help="hard cumulative owner funding limit in TOS")
    p_load.add_argument(
        "--fee-stop", help="observed net fee stop in TOS; excludes still-in-flight costs"
    )
    args = parser.parse_args(lib.cli_argv(argv))
    try:
        profile = lib.load_profile(args.profile)
        global_id = lib.confirmed_global_id(profile)
        if args.command == "pool":
            stake_pool(args, global_id)
            return 0
        # An offline owner's own commands: the journal and, for owner-close, one
        # look by the owner's tool. No node is read.
        if args.command == "owner-idle":
            return owner_idle(args)
        if args.command == "owner-seen":
            owner_seen(args)
            return 0
        if args.command == "owner-close":
            owner_close(args)
            return 0
        if args.command == "owner-abandon":
            owner_abandon(args)
            return 0
        # Only load shares one request budget per endpoint; every other command
        # keeps the plain call.
        rpc = load_rpc(args) if args.command == "load" else lib.rpc
        chain = Chain(args.rpc, rpc)
        if args.command == "load" and args.dry_run:
            check_load_args(args)
            os.umask(0o077)
            run_load(args, chain, global_id)
        else:
            operations = (
                operations_for(args, global_id, rpc)
                if args.command == "load"
                else operations_for(args, global_id)
            )
            if args.command == "fund":
                fund(args, operations, global_id)
            elif args.command == "load":
                check_load_args(args)
                os.umask(0o077)
                run_load(args, chain, global_id, operations)
            elif args.command == "withdraw":
                withdraw(args, operations, global_id)
            elif args.command == "change-validator":
                change_validator(args, operations, global_id)
            elif args.command == "sweep":
                sweep(args, operations, global_id)
            elif args.command == "top-up":
                top_up(args, operations, global_id)
            elif args.command == "owner-fund":
                owner_fund(args, operations, global_id)
            elif args.command == "fee-wallet":
                fee_wallet(args, operations, global_id)
            elif args.command == "second-unit":
                second_unit(args, operations, global_id, profile)
            elif args.command == "return-principal":
                return_principal(args, operations, global_id)
            elif args.command == "vacate":
                vacate(args, operations, global_id)
            elif args.command == "promote":
                promote(args, operations, global_id, profile)
            elif args.command == "skip-standby":
                skip_standby(args)
            elif args.command == "excuse":
                excuse(args)
            elif args.command == "participants":
                if participants(args, operations)["status"] != "OK":
                    return 1
            elif args.command in ("reconcile", "record", "resubmit", "baseline", "retry"):
                manual(args, operations)
            elif onboard_mode(args) == "no-host":
                onboard_external(args, operations, global_id, profile)
            else:
                onboard(args, operations, global_id, profile)
    except WaitingForOperator as exc:
        print(f"tos-elections: waiting for the operator: {exc}", file=sys.stderr)
        return WAITING_EXIT
    except owner_orders.OwnerWaiting as exc:
        # What the owner has to do was printed where the request was handed over.
        print(f"tos-elections: waiting for the owner: {exc}", file=sys.stderr)
        return WAITING_EXIT
    except WaitingForSeats as exc:
        print(f"tos-elections: the principal waits: {exc}", file=sys.stderr)
        return WAITING_EXIT
    except (lib.OpsError, OSError, KeyError, ValueError, subprocess.SubprocessError) as exc:
        print(f"tos-elections: {exc}", file=sys.stderr)
        return 1
    return 0


def expect_for(args: argparse.Namespace, record: dict):
    """The kind-specific settlement extra for a record, as onboard would pass it."""
    kind = record["kind"]
    if kind in POOL_DEPLOY_KINDS:

        def deployed(operations, rec, delivery, evidence):
            # The operator wallet sends a host-built deployment; the owner sends
            # the deployment of an operator-run host and records the operator.
            operator = rec["operator"] if rec["kind"] == OWNER_DEPLOY_KIND else rec["wallet"]
            return pool_deployment_outcome(
                operations, args.tos_root, rec["destination"], rec["owner"], operator, evidence
            )

        return deployed
    if kind == "change-validator":
        return validator_changed
    return None


def manual(args: argparse.Namespace, operations: ops.Operations) -> None:
    """reconcile (read only), record, resubmit and baseline: a person resolves open operations."""
    journal = operations.journal
    if args.command == "reconcile":
        wallets = args.wallet or sorted(
            {r["wallet"] for r in journal.all() if r} | {BOOTSTRAP_WALLET}
        )
        print(json.dumps(operations.reconcile(wallets), indent=2))
        return
    if args.command == "baseline":
        print(json.dumps(operations.set_baseline(check_raw_address(args.wallet), args.reason)))
        return
    if args.command == "retry":
        ceremony = Path(operations.ceremony)
        newest = journal.record(journal.newest(args.step))
        if offline_owner_record(ceremony, newest) is not None:
            # An offline owner's order: the new attempt takes over its plan and
            # nothing of a request, and gets a name of its own.
            successor = owner_orders.OwnerOrders(ceremony).retry(args.step, args.reason)
        else:
            successor = operations.retry(args.step, args.reason)
        print(json.dumps({k: successor.get(k) for k in ("id", "state", "predecessor", "reason")}))
        return
    if (
        args.command == "record"
        and getattr(args, "dry_run", False)
        and not getattr(args, "abandoned", False)
        and not getattr(args, "checkpoint", False)
    ):
        raise lib.OpsError("record --dry-run requires --abandoned or --checkpoint")
    if args.command == "record" and getattr(args, "checkpoint", False):
        print(json.dumps(operations.record_checkpoint(args.id, dry_run=args.dry_run), indent=2))
        return
    if args.command == "record" and getattr(args, "abandoned", False):
        if offline_owner_record(Path(operations.ceremony), journal.record(args.id)) is not None:
            print(
                f"tos-elections: {args.id} is an offline owner's order: one that is planned "
                "and whose every request is proven expired is given up with `owner-abandon "
                f"--id {args.id} --decided-by NAME --reason TEXT`",
                file=sys.stderr,
            )
        result = operations.record_abandoned(args.id, dry_run=getattr(args, "dry_run", False))
        print(json.dumps(result, indent=2))
        return
    record = journal.record(args.id)
    if record is None:
        raise lib.OpsError(f"no operation {args.id}")
    expect = expect_for(args, record) if record["kind"] in POOL_DEPLOY_KINDS else None
    block_boc = getattr(args, "block_boc", None)
    if block_boc is not None:
        if record["kind"] != "sweep":
            raise lib.OpsError("--block-boc verifies a sweep's burn; this is not a sweep")
        expect = ops.burn_expect(Path(block_boc).read_bytes())
    if args.command == "resubmit":
        prerequisites = None
        if record["kind"] == "sweep":

            def prerequisites():
                sweep_prerequisites(
                    argparse.Namespace(**dict(vars(args), id=record["id"])), operations
                )

        if record["kind"] == "fund":

            def prerequisites():
                refuse_joined_pool(Path(args.ceremony), record["destination"])

        if record["id"].startswith(f"vacate-validator-{record.get('name')}-"):

            def prerequisites():
                takeover_may_be_sent_again(args, operations, record)

        if record["kind"] == "recover-stake":

            def prerequisites():
                recovery_may_be_sent_again(operations, record)

        if record["kind"] == "owner-fund":

            def prerequisites():
                bootstrap_still_funds(operations, record["destination"])
                owner_keeps(
                    operations,
                    record["wallet"],
                    record["value"] + reserved_second_unit(args, operations, record["name"]),
                )

        if record["kind"] in ("principal", "withdraw"):
            entry = read_pools(Path(args.ceremony)).get(record.get("name"), {})

            def prerequisites():
                if record["kind"] == "principal" and "group" in record:
                    return_prerequisites(
                        args, operations, record["name"], record["value"], record["group"], True
                    )
                elif record["kind"] == "principal":
                    joined_seat_may_be_funded(
                        args,
                        operations,
                        record["destination"],
                        second=record["id"].startswith(f"{SECOND_PRINCIPAL_STEP}-"),
                        signing=True,
                    )
                    verify_pool_both(
                        operations,
                        args.tos_root,
                        record["destination"],
                        entry.get("owner"),
                        entry.get("operator"),
                        seat_validator(
                            operations,
                            Path(args.ceremony),
                            record.get("name") or "",
                            record["destination"],
                            entry.get("owner"),
                            entry.get("operator"),
                        ),
                    )
                    if (
                        operations.balance(record["wallet"])
                        < record["value"] + ops.FEE_ALLOWANCE_NANOTOS // 10
                    ):
                        raise lib.OpsError("the wallet cannot pay the message any more")
                else:
                    withdrawal_preflight(
                        operations,
                        args.tos_root,
                        record["destination"],
                        record["wallet"],
                        record["requested_nanotos"],
                    )
                    if record["requested_nanotos"] is not None:
                        keeps_its_principal(
                            args,
                            operations,
                            record["name"],
                            record["destination"],
                            record["requested_nanotos"],
                        )

        result = operations.resubmit(args.id, prerequisites, expect)
    elif args.settled:
        if not args.hint:
            raise lib.OpsError("--settled needs --hint TXHASH")
        result = operations.record_settled(args.id, args.hint, expect)
    else:
        result = operations.record_failed(args.id, args.failed, args.hint, expect)
    print(json.dumps({k: result.get(k) for k in ("id", "state", "evidence")}, indent=2))


if __name__ == "__main__":
    sys.exit(main())
