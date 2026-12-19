# J 계층 단계 시험 — 게이트의 계층 단계 목록이 env_tiers.yaml 과 같은지(독립 읽기)·단위 판정 ran=1·skipped=0·심은 변이가 빨강인지
"""J (artifacts c8-joblist pc/J/registration.frozen.md fb60fcd9).

A4: the step list scripts/gate_tiers.py gives is compared with env_tiers.yaml read here on its own (no use of the builder),
and check.sh is checked to emit its tier steps from that list inside the full lane. N5: a builder that drops an id is red.
A2 / N3: `gate_tiers.py unit` is OK only for ran 1 · skipped 0; a test that skips (its tier env absent) is red. N2: an id
that resolves to no test is red, not skipped. N1/N4: the preflight lines. Runs in ~2 s; no solve.

    python3 scripts/test_gate_tiers.py
"""
import io
import contextlib
import re
import subprocess
import sys
import tempfile
import textwrap
from pathlib import Path
from unittest import mock

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import gate_tiers  # noqa: E402

CHECK_SH = ROOT / "scripts" / "check.sh"


def _yaml_ids():
    """{(tier, id): env} for slow and heavy, read straight from env_tiers.yaml (A4's independent side)."""
    doc = yaml.safe_load((ROOT / "solver" / "tests" / "env_tiers.yaml").read_text(encoding="utf-8"))["tiers"]
    return {(t, i): {k: str(v) for k, v in doc[t]["env"].items()} for t in ("slow", "heavy") for i in doc[t]["tests"]}


def _helper_lines(builder_steps=None):
    """The `steps` output as check.sh reads it: [(tier, id, env dict)]."""
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        if builder_steps is None:
            gate_tiers.main(["steps"])
        else:
            with mock.patch.object(gate_tiers, "steps", builder_steps):
                gate_tiers.main(["steps"])
    got = []
    for line in out.getvalue().splitlines():
        tier, tid, env = line.split("\t")
        got.append((tier, tid, dict(kv.split("=", 1) for kv in env.split())))
    return got


def _diff(got):
    want = _yaml_ids()
    have = {(t, i): e for t, i, e in got}
    return sorted(set(want) - set(have)), sorted(set(have) - set(want)), \
        sorted(k for k in set(want) & set(have) if want[k] != have[k])


def test_a4_steps_equal_the_yaml():
    missing, extra, env_off = _diff(_helper_lines())
    assert (missing, extra, env_off) == ([], [], []), (missing, extra, env_off)
    assert len(_helper_lines()) == len(_yaml_ids()) - len(gate_tiers.TIER_OUTSIDE)


def test_a4_check_sh_emits_the_list_in_the_full_lane():
    src = CHECK_SH.read_text(encoding="utf-8")
    i = src.index('if [ "$lane" = "full" ]; then')
    j = src.index("\nfi   # lane", i)
    full = src[i:j]
    assert "python3 scripts/gate_tiers.py steps" in full
    assert re.search(r'step "test_tier \$_tt \$_tid" env \$_tenv (\w+=1 )+python3 scripts/gate_tiers\.py unit "\$_tid"', full)
    assert '"${GATE_TIERS:-}" = "none"' in full


THREAD_VARS = ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "VECLIB_MAXIMUM_THREADS")


def _tier_step_line(src):
    return next(l for l in src.splitlines() if 'step "test_tier $_tt $_tid"' in l)


def _caps(line):
    head = line.split("python3 scripts/gate_tiers.py", 1)[0]
    return {v for v in THREAD_VARS if re.search(rf"(^|\s){v}=1(\s|$)", head)}


def test_j3_tier_step_runs_one_blas_thread():
    """J-3 A4: each test_tier step sets the three thread variables to 1 before python starts."""
    assert _caps(_tier_step_line(CHECK_SH.read_text(encoding="utf-8"))) == set(THREAD_VARS)


def test_j3_n_a_line_dropping_one_variable_is_red():
    """J-3 A4 mutant: the same line with any one variable dropped fails the check above."""
    line = _tier_step_line(CHECK_SH.read_text(encoding="utf-8"))
    for v in THREAD_VARS:
        assert _caps(line.replace(f"{v}=1 ", "")) != set(THREAD_VARS), v


def test_n5_a_builder_dropping_an_id_is_red():
    real = gate_tiers.steps()
    dropped = real[0][1]
    missing, extra, _ = _diff(_helper_lines(lambda: real[1:]))
    assert missing == [(real[0][0], dropped)] and extra == [], (missing, extra)


def test_n5_a_builder_dropping_the_tier_env_is_red():
    real = gate_tiers.steps()
    _, _, env_off = _diff(_helper_lines(lambda: [(t, i, {}) for t, i, _ in real]))
    assert len(env_off) == len(real), env_off


def _unit(tmp, body, tid, env=None):
    (tmp / "jtier_probe.py").write_text(textwrap.dedent(body), encoding="utf-8")
    import os
    e = dict(os.environ, PYTHONPATH=str(tmp), **(env or {}))
    p = subprocess.run([sys.executable, str(ROOT / "scripts" / "gate_tiers.py"), "unit", tid],
                       capture_output=True, text=True, env=e, cwd=tmp)
    return p.returncode, p.stdout + p.stderr


PROBE = """
    import os, unittest
    class T(unittest.TestCase):
        @unittest.skipUnless(os.environ.get("NS_SLOW_TESTS"), "slow tier")
        def test_gated(self):
            pass
        def test_bad(self):
            self.fail("planted")
"""


def test_a2_ran_one_skipped_zero_is_ok():
    with tempfile.TemporaryDirectory() as td:
        rc, out = _unit(Path(td), PROBE, "jtier_probe.T.test_gated", {"NS_SLOW_TESTS": "1"})
    assert rc == 0 and "ran 1 · skipped 0" in out, out


def test_n3_a_unit_without_its_tier_env_is_red():
    import os
    env = {k: v for k, v in os.environ.items() if k != "NS_SLOW_TESTS"}
    with tempfile.TemporaryDirectory() as td, mock.patch.dict(os.environ, env, clear=True):
        rc, out = _unit(Path(td), PROBE, "jtier_probe.T.test_gated")
    assert rc == 1 and "skipped 1" in out and "[FAIL] tier unit" in out, out


def test_a2_a_failing_unit_is_red():
    with tempfile.TemporaryDirectory() as td:
        rc, out = _unit(Path(td), PROBE, "jtier_probe.T.test_bad")
    assert rc == 1, out


def test_n2_an_unresolvable_id_is_red_not_skipped():
    with tempfile.TemporaryDirectory() as td:
        rc, out = _unit(Path(td), PROBE, "jtier_probe.T.test_no_such_test")
    assert rc == 1, out


def test_n4_preflight_states_heavy_every_landing_and_outside_ids():
    assert "heavy: RUN — every landing" in gate_tiers.preflight({})
    lines = gate_tiers.preflight({"a.b.c": "owner question X"})
    assert "tier outside the gate: a.b.c (owner question X)" in lines
    assert ("slow", "a.b.c") not in {(t, i) for t, i, _ in gate_tiers.steps(outside={"a.b.c": "x"})}


if __name__ == "__main__":
    fails = 0
    for name, fn in sorted((n, f) for n, f in globals().items() if n.startswith("test_") and callable(f)):
        try:
            fn()
            print(f"ok   {name}")
        except Exception as e:  # noqa: BLE001
            fails += 1
            print(f"FAIL {name}: {e!r}"[:600])
    print(f"{'FAILED' if fails else 'OK'}: {fails} failing")
    sys.exit(1 if fails else 0)
