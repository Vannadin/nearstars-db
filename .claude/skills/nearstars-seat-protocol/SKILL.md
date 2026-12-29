---
name: nearstars-seat-protocol
description: >-
  How the NearStars engine seats (directing, work, parallel, audit, remote PC) hand work to each
  other: prereg → audit clear → freeze, git-blob hashes, post-freeze notes, the gate, pushes and
  killing jobs. Use when drafting or auditing a registration, freezing or appending to a prereg,
  citing a hash, running or reading the gate, pushing engine/prototype, or messaging another seat.
---

# NearStars seat protocol

Engine work on `engine/*` branches is split across seats. The owner talks to the directing seat
only. Everything that changes a frozen fact goes through one loop.

## The loop

1. **Prereg first.** Before code or a measurement, the work seat drafts a registration in the
   artifacts tree (`~/Desktop/NearStars-artifacts/<date>-*/`, or `pc/<item>/` for the PC) with its
   acceptance lines, a negative control, and for derived values the machine-read fields
   `grade` / `source` / `counter_evidence_searched`. Post-result registrations are allowed if labelled.
2. **Audit clears a blob, not a file.** The audit seat hashes the draft (`git hash-object -w`),
   reads that blob, and sends one message: HOLD *or* clear `<blob>`. Clear messages always cc the
   directing seat.
   - **One audit seat per stream, full scope (owner 2026-10-13).** The two audit seats exist to run two
     streams in parallel, not to split one item. Audit 68 takes the solver/engine stream (the work
     seat's code, EVC/compare tools, PC rounds); audit2 r2 takes the materials stream (the parallel
     seat's tables, records, declarations). Each clears its items alone, mechanics and reading both.
     Both read the same item only when it spans the two streams (e.g. a registration that binds both).
     Stream assignment as of 2026-12-11: 68 = the c8 work seat's stream, r2 = the ea work seat's
     stream; both read only PC send texts and freezes that gate a landing (owner 2026-12-11, token cost). Directing never defaults to a joint clear.
   - **Second reading only where it has caught things (owner 2026-10-29, «그렇게 해»).** The other audit
     seat reads once, in full, only (a) a prereg whose rules decide a pass/fail and (b) a final reading
     that feeds an owner decision (e.g. the S0 final, a rebuild acceptance). Its HOLDs block; later revs
     are re-read by the stream's own seat alone. Record notes, freeze checks, appends and small diffs get
     the stream's seat only. Directing settles its rulings before a draft goes to audit, and the drafting
     seat adds nothing after a clear unless a HOLD asks for it (additions go to the next note).
   - **One full pass per blob, every finding in one message.** The seat reads the blob through once
     and sends all findings at once (blocking and non-blocking); a fix's re-check covers the delta and
     what it touches. Directing dispatches PC test runs only after the reading clear. Owner 2026-10-13
     («왕복 횟수만 줄여도 좋을거같아»), after a day of HOLD loops.
3. **The drafting seat freezes; directing verifies and pushes.** On a clear, the seat that wrote the
   draft runs `tools/freeze.py` (directing may run it instead, e.g. for a PC draft). Directing checks the
   Frozen/Appended line and the blobs, then pushes. `freeze.py` does the hash check, the copy or
   append, the Frozen/Appended line, and a commit of only that file in one step:
   ```
   python3 ~/Desktop/NearStars-artifacts/tools/freeze.py freeze --src DRAFT --dest prereg-x.md \
     --blob CLEAR --seat "<role> <addr>" --label "C150 registration" --source "audit <addr> clear blob"
   python3 ~/Desktop/NearStars-artifacts/tools/freeze.py append --src NOTE --dest prereg-x.md \
     --blob CLEAR --dest-blob CURRENT --seat ... --label "C150 post-freeze note 1" --source 'remote-PC `pc/c150/note-1.md`'
   ```
   Frozen bodies never change. Corrections are new notes that name what they void and why.
4. **Code lands after the gate.** Seats send `branch + tip`. Only the directing seat pushes
   `engine/prototype` (fast-forward, no main, no PR), after a gate whose only red is the expected
   one (`scripts/gate_expected_red.yaml`) and an audit clear. A new red or a HOLD goes to the owner.
   Before that push, directing also runs the comparator's kind test against the tip's solver
   (`cd <artifacts>/rewrite/oracle && NEARSTARS_SOLVER_DIR=<tip>/solver python3 -B -m unittest
   test_compare.TNote15.test_solver_kinds_are_known`); a Note kind the comparator does not know
   waits for a comparator note. The same test runs beside the compile guard on artifacts pushes.

## Landing order (J, owner 12-18 «j 합침»; registration pc/J/registration.frozen.md, note 1)

One place for what runs between a landing tip and the push. Each step names its evidence in the landing note.

1. **Fail-fast smoke** (≤ 10 min, before the gate). The cheapest tier unit that reaches each changed module and body
   path, under its tier env (the Gotchas rule of 11-13). This is not a duplicate of the gate: its job is to stop a 3 h
   gate that would die at minute 5.
   - **Before the gate, run `derived/check.py --all` at the landing tip, not at the base** (note 2, 2-43 landing 12-19:
     stale crust cards cost a 310 min gate with a new red). A RED whose files.yaml recipe says «rebuild … in the same
     landing» is rebuilt and restamped first, in the landing branch. The gate starts only when every RED left is on
     the expected list.
   - A new gate_step_inputs entry declares its plain closure (engine/*.py, solver/*.py) up front. One that defers its
     globs to «the first hooked gate» is a known red at that gate; if you defer, name the red in the landing registration.
   - **Pin-style static sweep** (note 3, 2-38 landing 12-20: three gates for one landing). Before the gate, run alone
     every test that pins what the diff can move: by-name registries (a new refusal id → `test_node_additive`), AST or
     hash pins of reviewed functions (`test_crust_rmid.X0Readers`: re-review, then re-pin), tree and blob pins. A new
     module or test file also adds its reads to every gate_step_inputs entry that will import it.
   - **The launcher is a copy of the last landed gate's `gate.sh`** with only the tree and output changed. Never build a
     venv for a gate (an outside install needs the owner's word, and a venv inside the tree gets scanned by tests).
     Launch the moment the pre-steps end.
   - **Every test that reads the solver's source runs before a tip is reported or cleared** (note 4, melt landing
     12-23: two gates for one landing, 4 h 47 min lost). A function pin (`test_crust_rmid.X0Readers`) and a by-name
     range grade (`test_range_flag`) were both outside the «affected» set the seat ran. On a code tip run every
     `solver/tests/test_*.py` once before the audit, not a hand-picked subset; the audit seat names any file it did not
     see run.
   - **«None of mine runs» is checked by working folder,** not by process name (`lsof -a -d cwd -c python` against your
     worktree, or `ps` with the cwd column). A name pattern misses children started by a pool or a shell wrapper.
   - **After an account switch, read every seat's pane** (`tmux capture-pane -p -t <session> | tail`). A seat can sit
     at an account dialog with Exit as the default and never read its inbox (12-23: both audit seats, 2 h 15 min). A
     key press in that dialog is the owner's choice.
   - **The run of every solver test file with the gate's read hook ends before a tip is called final and before a
     gate text is sent** (note 5, stack landing 12-24: the gate was launched at 114 of 131 files, the run then found
     an input that `gate_step_inputs.yaml` did not declare, and the gate was stopped and sent again). A measuring
     block may carry that run itself; no tip is called final from it before the list is whole and read by the audit.
   - **A stop order for a gate names every process group it opened.** `scripts/check.sh` runs in a session of its
     own, so SIGTERM to the chain's group leaves it and its pythons (12-24: seven). Stop the chain's group, then the
     rest by pid, checked by working folder.
   - **A tool that compares two gates line by line masks clock fields** (`start HH:MM:SS`, `wall N s`), with a control
     that a changed trigger name or rc in such a line is still seen. A printed «NOT THE SAME» is not waved through on
     a side reading: mend the tool, rerun it on both gates' own logs, and cite both verdicts and the cause.
   - **The directing seat counts what runs before it grants a run** (12-24: two grants made seven, then eight heavy
     processes against the Mac's six). Count by working folder across all seats, and say in the grant how many
     processes it covers.
   - **A commit that changes a file under `engine/` runs `derived/check.py --moved 7-fall-sets` and
     `--moved 8d-silicate-slb` before its short tests** (note 6, thermal stream 12-30: a cache added to
     `engine/process_state.py`, a file the stored fall sets pin at run time, made the solver refuse its own tables;
     the seat's short tests held no solver test and only the full run found it). A «runtime-blob … moved» line means
     a stored table will refuse the tree: move the change out of that file or plan a rebuild; «code … moved» alone
     is a restamp at the landing.
   - **A registration that changes a file under `engine/` names the three steps every such landing brings:** the
     crust cards made again and compared leaf by leaf (only ids may move), the oracle's `ORACLE_ENGINE_DIGEST` and
     `ORACLE_ENGINE_TREE` declared again in a commit of their own after G4 is byte-equal at the landing tip, and
     every stamp restamped only after that entry's own check passed. Left out, they surface as reds in the full run
     (12-30: nine in `test_run_oracle`, three STALE cards, eleven stamps).
   - **A test that holds a refusal says so in its name,** and is not counted as a run to the end (2-83: an
     end-to-end line passed from 10-03 on a body refused while its file was read; behind it sat a second refusal
     nobody had seen). A count of «bodies run to their age» lists only runs that reached it.
2. **Full gate** (`scripts/check.sh`). It now includes the slow and heavy tiers: one `test_tier slow <id>` / `test_tier heavy <id>`
   step per env_tiers.yaml id, under gate env ∪ paths env ∪ that tier's env, in the pool.
   - The preflight prints the tiers, «heavy: RUN — every landing», and any TIER_OUTSIDE ids. A TIER_OUTSIDE id is a
     red at the base that has no owner-approved gate_expected_red row yet; it is run outside the gate and its result
     is named in the note.
   - There is no separate static, slow or heavy run before the gate any more. `GATE_TIERS=none` is for dev gates only;
     a landing gate never sets it.
   - **Read the result line by line.** Compare the gate's `[FAIL]` lines (digits stripped, `[PASS]`-prefixed lines
     dropped) with the last landed gate's, `gate_step_inputs — … not declared` drift lines included. A set-diff of
     failing step names hides new lines inside a step that was already red (note 3: 75 drift lines).
3. **derived/check.py --all** at the landing tip.
4. **Audit clear** of the landing note (its «Tiers and gate» section cites the gate's tier step lines).
5. **Push** by directing, after re-reading the landing registration's own acceptance list (Gotchas).

Unchanged: the per-commit rule «Any commit that touches solver/*.py or env_tiers.yaml runs the whole static tier and the
slow tier on the Mac before it goes to audit» (2-24 landing note) is a pre-audit check on each commit, not a landing step.

## Question the line first (owner 2026-11-20)

Order of work: question the requirement, delete, simplify, shorten the cycle, automate — in that order.

- **Every proxy number carries its derivation.** A pass line that is not the value line itself (5 Pa, 1 Pa, a collapse width, a tolerance) states in one line how it follows from the value line (σ/10 of the shipped quantity) and who set it. A number without that line is a question, not a rule.
- **Audit also judges the line.** Each CLEAR or HOLD carries one line on whether the criterion is tighter or looser than the value line needs, with the factor where known. Changing a frozen line stays an owner decision.
- **Delete list before a big PC run.** Before a whole-record run is dispatched, directing gives the owner what this stage could drop.
- **Ask «must this exist» before speeding it up.** No tool polishing while the design is still moving.

## Messages

- Seat-to-seat and PC messages are English; result · evidence · next. Long content lives in a file;
  the message carries path + blob. Answer every question; send no bare "received".
- Hash at the edition boundary, once. Quote only hashes you computed yourself at that moment.
- Cite text by a unique phrase anchor (`git grep -c` = 1), not a line number.
- When a seat is waiting on another, check nobody idles: hand out anything without a dependency.

## Gotchas (each one happened)

- Python's `csv` writer emits CRLF on every OS. Write with `lineterminator='\n'`; cite the blob after commit. `freeze.py` refuses CRLF sources.
- A number relayed from another seat's message is not evidence. Re-read it from the origin blob and carry the unrounded value with its source.
- A hash check and the write it guards must be one command; a file reverted between them once got a wrong Frozen line.
- Counting only the side you looked at: before stating a total, name what was not checked (paths, nets, conditions).
- A new required input or state key breaks callers outside the diff (hand-written fixtures, key-set fingerprints). Grep for every caller.
- Stop jobs only by your own pgid (`kill -TERM -<pgid>`, or SIGSTOP/SIGCONT to pause), then confirm with `pgrep '[p]attern'`. `pkill -f` once killed another seat's run.
- Long jobs: detach (`setsid` / double fork, or `nohup … & disown`), redirect `> file 2>&1`, never pipe into `tail`. Resumed sessions kill task-bound children after ~13 min.
- Report what the commit holds, not what you meant to do: an edit can fail silently (unread-file refusal). Check `git show <commit>` before saying «wired» or «fixed». 2026-10-03: a validator was reported wired that wasn't.
- Before a push, re-read the landing registration's own acceptance list yourself (e.g. «owner report sent before the landing commit»). An audit clear's «not blocking» is not a substitute. 2026-10-03: the switch was pushed before its owner report.
- Noise-level differences are not findings. Precision is already well past need; speed wins.
- Fix the class, not the instance: when one site is wrong, find every site on the same code path.
- Before a PC block, smoke-run on the Mac the cheapest tier unit (`env_tiers.yaml` heavy/slow) that reaches each changed module and body path, under its tier env; list every other tier unit by name as «not run before dispatch» with its cost. A discover without the tier env skips them silently. 2026-11-13: S1/S2's `run_oracle` crash passed a Mac discover with «skipped=16» and went red in the PC's tiers stage, 11 h in.
- A clear names, for each test it relies on, whether it drives the real object or a double, and for each «not reached / not affected» the run that shows it; a clear resting on an unrun inference says so in its first line (owner 2026-11-13).
- A new test file lands in the same commit as its `scripts/check.sh` step and `gate_step_inputs.yaml` entry, with a `check_unwired_tests` run showing the pinned set unchanged. 2026-12-13: range-flag's own test was never wired; both gates were stopped minutes in, and the dry pass did not run the static steps.
