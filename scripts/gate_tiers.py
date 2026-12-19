# 게이트 계층 단계 도우미 — env_tiers.yaml 의 느린·무거운 계층 시험을 시험 하나에 단계 하나로 내고(J), 한 단계를 돌려 ran=1·skipped=0 을 판정
"""J (artifacts c8-joblist pc/J/registration.frozen.md fb60fcd9, owner 12-18 «j 합침»): the slow and heavy tiers run
inside the full gate, one step per env_tiers.yaml id, under that tier's env (P1 of HEAVY-onctl rev 2; the gate's own env
— GATE_RUNNING, the paths — is inherited).

    python3 scripts/gate_tiers.py steps       → one line per step: <tier>\t<test id>\t<K=V K=V …>
    python3 scripts/gate_tiers.py preflight   → the preflight lines (tiers run, heavy rule, TIER_OUTSIDE ids)
    python3 scripts/gate_tiers.py unit ID     → runs one test id; rc 0 only when it ran exactly 1 test, OK, 0 skipped (A2)

TIER_OUTSIDE holds ids that are red at the base and have no owner-approved gate_expected_red.yaml row yet: they run
outside the gate as before and are named in the preflight (J §2 item 2). Each entry carries the source of its owner
question. Empty at J's landing."""
import sys
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
TIERS_YAML = ROOT / "solver" / "tests" / "env_tiers.yaml"
GATED = ("slow", "heavy")          # the order the steps are emitted in
TIER_OUTSIDE: dict = {}            # {test id: "owner question source"}


def steps(tiers_yaml=TIERS_YAML, outside=None):
    """[(tier, id, env dict)] for every slow and heavy id not in TIER_OUTSIDE, in env_tiers.yaml's order."""
    outside = TIER_OUTSIDE if outside is None else outside
    doc = yaml.safe_load(Path(tiers_yaml).read_text(encoding="utf-8"))["tiers"]
    out = []
    for tier in GATED:
        env = {k: str(v) for k, v in doc[tier]["env"].items()}
        for tid in doc[tier]["tests"]:
            if tid not in outside:
                out.append((tier, tid, env))
    return out


def preflight(outside=None):
    outside = TIER_OUTSIDE if outside is None else outside
    lines = ["tiers: slow heavy (J; GATE_TIERS=none is a dev-gate opt-out)", "heavy: RUN — every landing"]
    for tid, src in sorted(outside.items()):
        lines.append(f"tier outside the gate: {tid} ({src})")
    return lines


def unit(tid) -> int:
    """Run one test id; rc 0 only for exactly 1 test run, no failure or error, no skip (J A2)."""
    suite = unittest.defaultTestLoader.loadTestsFromName(tid)
    res = unittest.TextTestRunner(verbosity=2).run(suite)
    skipped = len(res.skipped)
    print(f"tier unit {tid}: ran {res.testsRun} · skipped {skipped} · failures {len(res.failures)} · "
          f"errors {len(res.errors)}")
    if res.testsRun != 1 or skipped:
        print(f"[FAIL] tier unit {tid}: expected ran 1 · skipped 0 (the tier env did not reach the test, or the id "
              "names more than one test)")
        return 1
    return 0 if res.wasSuccessful() else 1


def main(argv) -> int:
    if argv[:1] == ["steps"]:
        for tier, tid, env in steps():
            print(f"{tier}\t{tid}\t{' '.join(f'{k}={v}' for k, v in env.items())}")
        return 0
    if argv[:1] == ["preflight"]:
        print("\n".join(preflight()))
        return 0
    if len(argv) == 2 and argv[0] == "unit":
        sys.path.insert(0, str(ROOT))
        return unit(argv[1])
    print(__doc__)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
