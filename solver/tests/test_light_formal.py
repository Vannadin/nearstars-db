# 가벼운 격자 정식 2·3단계 시험 — 3단계: 기록 경로의 정식 적재기 거절(S3-A), 등급 세기·선언 안 된 등급 거절(S3-B); 2단계: 읽기가 환경을 안 읽음(R2), 기록 적재기의 이름 거절(R3), 136–204 GPa 페이드·바닥·오름 검사(R5), git 이 index 를 안 씀(R6), k 거절(R7), phase_zones(R8), 기록에 read 없음(R10), 기저층·지각이 표 보기 위(R11), side 사건 걸러내기(R12); 변이마다 항등 사본 먼저
"""Light grid → formal, step 2 (registration ea-kernel-fix pc/ea-kernel/formal/step2-registration.md), the engine-side
lines: R2, R3, R5, R6, R7, R8, R10, R11, R12. R1 and R4 (the six block-6 grids against lg_read f3854e70 and lg_solve_side
175eb84f) run in the artifacts tool step2_read_identity.py, because the grids and the old read live outside the repo.
Every mutant is preceded by its identity copy (tests/_mutants.variant). No solve."""
import ast
import copy
import dataclasses
import json
import inspect
import math
import re
import os
import shutil
import subprocess
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import yaml

from solver import context, light_contract, light_read as L
from solver import material_registry as mr
from solver import member as mb
from solver import material_assemblage as ma
from solver import phase_zones as pz
from solver import read_view as rv
from solver import result
from solver import run_oracle as ro
from solver import solve as sv
from solver import stepper as st
from solver.tests._mutants import variant
from solver.tests.test_read_view import FakeRegistry, _body

HEAVY = os.environ.get("NEARSTARS_HEAVY") == "1"

ROOT = Path(__file__).resolve().parents[2]
ENV = {"LG_V_LIMIT": "1", "LG_MIN_FRAG": "2", "LG_FIELD_CHECK": "0", "LG_FROZEN_FILL": "status4-compare"}


def _grid_arrays(nT=8, nP=9):
    """A two-field toy grid on (ln P, T): key 0 below a ln-P column, key 1 above; s and V smooth and monotone."""
    x = np.linspace(math.log(1e5), math.log(2.0e11), nP)
    T = np.linspace(300.0, 3000.0, nT)
    X, TT = np.meshgrid(x, T)
    key = (X > x[nP // 2] - 1e-9).astype(int)
    s = 3000.0 * np.log(TT) - 2.0 * X + 30.0 * key
    V = 3.0e-4 * np.exp(-0.02 * (X - x[0])) * (1.0 + 2.0e-5 * TT) * (1.0 - 0.01 * key)
    return x, T, key, np.zeros_like(key), s, V


def _grid(**kw):
    x, T, key, status, s, V = _grid_arrays()
    return L.GridRead(x, T, key, status, s, V, band_mode="bilin-sall", labels={0: "lo", 1: "hi"}, **kw)


def _centres(g):
    xc, tc = 0.5 * (g.x[:-1] + g.x[1:]), 0.5 * (g.T[:-1] + g.T[1:])
    return [(math.exp(float(a)), float(b)) for b in tc for a in xc]


def _read_all(g):
    out = []
    for p, t in _centres(g):
        try:
            out.append(repr(sorted(g.state(p, t).items())))
        except L.ReadRefusal as e:
            out.append(("refused", e.kind))
    return out


# ── R2: the environment cannot reach the read ───────────────────────────────────────────────────────────────────
class R2NoEnvironment(unittest.TestCase):
    @staticmethod
    def env_reads(source: str) -> list:
        hits = []
        for node in ast.walk(ast.parse(source)):
            if isinstance(node, ast.Attribute) and node.attr in ("environ", "getenv", "environb"):
                hits.append(node.lineno)
        return hits

    def test_no_environment_read_in_the_read_or_the_contract(self):
        for m in ("light_read.py", "light_contract.py"):
            with self.subTest(module=m):
                self.assertEqual(self.env_reads((ROOT / "solver" / m).read_text(encoding="utf-8")), [])

    def test_planted_environment_read_is_caught(self):
        self.assertEqual(self.env_reads("import os\nx = os.environ.get('LG_FIELD_CHECK')\n"), [2])

    def test_the_read_is_the_same_with_the_switches_set(self):
        base = _read_all(_grid(field_check=9, frozen_fill="held"))
        with mock.patch.dict(os.environ, ENV):
            self.assertEqual(_read_all(_grid(field_check=9, frozen_fill="held")), base)

    def test_mutant_reading_the_environment_leaks_and_is_seen(self):
        old = '''    fc_ = ("9" if band_mode == "bilin-sall" else "0") if field_check is None else str(field_check); self._fchk = {}'''
        new = '''    fc_ = os.environ.get("LG_FIELD_CHECK", "") or (("9" if band_mode == "bilin-sall" else "0") if field_check is None else str(field_check)); self._fchk = {}'''
        with mock.patch.object(L.GridRead, "__init__", variant(L.GridRead.__init__)), mock.patch.dict(os.environ, ENV):
            self.assertTrue(_grid(field_check=9, frozen_fill="held").field_check)        # identity: no leak
        with mock.patch.object(L.GridRead, "__init__", variant(L.GridRead.__init__, old, new)), \
                mock.patch.dict(os.environ, ENV):
            self.assertFalse(_grid(field_check=9, frozen_fill="held").field_check)       # the mutant leaks ...
        src = (ROOT / "solver" / "light_read.py").read_text(encoding="utf-8")
        self.assertTrue(self.env_reads(src.replace("    " + old, "    " + new)))                         # ... and R2's scan sees it


# ── R3: the record loader refuses by name ───────────────────────────────────────────────────────────────────────
ADOPTED = {"band_mode": "bilin-sall", "field_check": 9, "frozen_fill": "held", "v_limit": False, "min_frag": 0}


class _R3Base(unittest.TestCase):
    """R3Loader's toy root and loader (no tests of its own; S3-A reuses it)."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        (self.root / "solver").mkdir()
        shutil.copy(ROOT / "solver" / "light_read.py", self.root / "solver" / "light_read.py")
        self.gd = self.root / "grids" / "toy"
        self.gd.mkdir(parents=True)
        x, T, key, status, s, V = _grid_arrays()
        np.savez(self.gd / "grid.npz", lnP=x, T=T, key=key, status=status, s=s, V=V)
        (self.gd / "grid.json").write_text(json.dumps({"keys": [{"label": "lo"}, {"label": "hi"}]}))
        self.write_opts(ADOPTED)
        self.files = ["solver/light_read.py", "grids/toy/grid.json", "grids/toy/grid.npz", "grids/toy/read-options.json"]
        self.ok = mock.patch.object(light_contract, "check", return_value=[])    # the toy is not lg-grid-1 (R1's tool runs it)
        self.ok.start()
        self.addCleanup(self.ok.stop)

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def write_opts(self, opts):
        (self.gd / "read-options.json").write_text(json.dumps(opts))

    def load(self, files=None):
        files = files or self.files
        return rv.load(files, rv.stamp_of(files, self.root), self.root)

    def refused(self, files=None):
        with self.assertRaises(rv.ReadUnavailable) as c:
            self.load(files)
        return c.exception.reason


class R3Loader(_R3Base):
    def test_adopted_read_loads_and_equals_load_grid(self):
        g = self.load()
        ref = L.load_grid(str(self.gd), band_mode="bilin-sall", field_check=9, frozen_fill="held")
        self.assertEqual(_read_all(g), _read_all(ref))

    def test_files_are_found_by_name_in_any_order(self):
        g = self.load([self.files[0]] + list(reversed(self.files[1:])))
        self.assertEqual(_read_all(g), _read_all(self.load()))

    def test_missing_and_unknown_files_refuse(self):
        self.assertEqual(self.refused(self.files[:-1]), "read_files")
        (self.gd / "extra.json").write_text("{}")
        self.assertEqual(self.refused(self.files + ["grids/toy/extra.json"]), "read_files")

    def test_unlisted_halo_refuses(self):
        np.savez(self.gd / "halo.npz", iT=[0], iP=[0], key=[0], status=[2], s=[np.nan], V=[np.nan])
        self.assertEqual(self.refused(), "unlisted_halo")

    def test_contract_rule_refuses_by_rule(self):
        with mock.patch.object(light_contract, "check", return_value=[("F1", "grid.npz missing")]):
            with self.assertRaises(rv.ReadUnavailable) as c:
                self.load()
        self.assertEqual(c.exception.reason, "grid_contract")
        self.assertIn("F1", c.exception.detail)

    def test_every_option_off_the_adopted_read_refuses(self):
        offs = [("band_mode", "ratq-sall"), ("band_mode", "bilin-sal"), ("field_check", 1), ("field_check", "9"),
                ("frozen_fill", "status4-compare"), ("v_limit", True), ("min_frag", 2)]
        for k, v in offs:
            with self.subTest(option=k, value=v):
                self.write_opts({**ADOPTED, k: v})
                self.assertEqual(self.refused(), "read_options")

    def test_unknown_missing_side_and_no_deleg_options_refuse(self):
        for opts in ({**ADOPTED, "side": 1}, {**ADOPTED, "no_deleg": 1}, {**ADOPTED, "colour": 1},
                     {k: v for k, v in ADOPTED.items() if k != "min_frag"}):
            with self.subTest(opts=sorted(opts)):
                self.write_opts(opts)
                self.assertEqual(self.refused(), "read_options")

    def test_stamp_names_the_options_and_the_code(self):
        stamp = rv.stamp_of(self.files, self.root)
        (self.gd / "read-options.json").write_text(json.dumps(ADOPTED, indent=1))
        with self.assertRaises(rv.ReadUnavailable) as c:
            rv.load(self.files, stamp, self.root)
        self.assertEqual(c.exception.reason, "stale_stamp")
        self.write_opts(ADOPTED)
        with (self.root / "solver" / "light_read.py").open("a") as f:
            f.write("\n")
        with self.assertRaises(rv.ReadUnavailable) as c:
            rv.load(self.files, stamp, self.root)
        self.assertEqual(c.exception.reason, "stale_stamp")


# ── R5: floor and fade ──────────────────────────────────────────────────────────────────────────────────────────
PD = 136e9


class FakeRead:
    """A read with grid axes for the rise check: ρ rises with P; a plant on one T row makes the zone's blend fall."""
    def __init__(self, flat_row=None):
        self.x = np.log(np.geomspace(1e5, 204e9, 41))
        self.T = np.linspace(1000.0, 4000.0, 7)
        self.flat_row, self.calls = flat_row, 0
        self.folds = []

    def state(self, p, t, field=None, pin=None):
        self.calls += 1
        rho = 4000.0 + 1e-8 * p + 0.01 * t
        if self.flat_row is not None and abs(t - self.T[self.flat_row]) < 1e-9 and 165e9 <= p <= 175e9:
            rho = 1e5                     # a spike at the zone's midpoint read (170 GPa): the blend then falls to 204 GPa
        return {"rho": rho, "dtdp": 1e-8 + 1e-21 * p, "c_p": 1200.0 + 1e-9 * p, "alpha": 2e-5, "K_T": 5e11,
                "field": "lo", "grade": "field"}

    def events(self, t_index=2):
        return ()


class FakeHandOver:
    material_id = "silicate_prem_zeng2016"

    def rho(self, p):
        return 5000.0 + 5e-9 * p

    def thermal(self, p, t):
        return (2e-8, 1300.0, 0.01), None


def _rview(read=None):
    return rv.ReadView(read or FakeRead(), 0.0, "r_x", "s", handover=FakeHandOver(), p_dataset=PD)


def _expected(p, t):
    d, h = FakeRead().state(p, t), FakeHandOver()
    w = ma._smoothstep((p - PD) / (0.5 * PD))
    dt_h, cp_h, _ = h.thermal(p, t)[0]
    return (1.0 / ((1 - w) / d["rho"] + w / h.rho(p)), (1 - w) * d["dtdp"] + w * dt_h, (1 - w) * d["c_p"] + w * cp_h)


class R5FloorAndFade(unittest.TestCase):
    LATTICE = [(p, t) for p in np.linspace(137e9, 203e9, 20) for t in (1100.0, 1700.0, 2300.0, 2900.0, 3500.0)]

    def check_fade(self, view):
        for p, t in self.LATTICE:
            d = view.props(float(p), t)
            want = _expected(float(p), t)
            for got, w_ in zip((d["rho"], d["dtdp"], d["c_p"]), want):
                self.assertLessEqual(abs(got - w_), 1e-15 * abs(w_), (p, t))

    def test_fade_forms(self):
        self.check_fade(_rview())

    def test_at_the_dataset_top_the_read_alone_and_above_the_end_the_handover_alone(self):
        rd = FakeRead()
        v = _rview(rd)
        self.assertEqual(v.props(PD, 1500.0)["rho"], FakeRead().state(PD, 1500.0)["rho"])
        n = rd.calls
        d = v.props(250e9, 1500.0)
        self.assertEqual(rd.calls, n)                                            # the read is not called above 204 GPa
        self.assertEqual((d["rho"], d["dtdp"], d["c_p"]), (FakeHandOver().rho(250e9), 2e-8, 1300.0))

    def test_floor_is_the_read_at_its_first_node(self):
        g = _grid(field_check=9, frozen_fill="held")
        v = rv.ReadView(g, 0.0, "r_x", "s")
        p0 = math.exp(float(g.x[0]))
        for t in (400.0, 900.0, 1500.0, 2200.0, 2900.0):
            for p in (1e3, 5e4):
                a, b = v.props(p, t), v.props(p0, t)
                self.assertTrue(a["p_clamped"])
                self.assertEqual((a["rho"], a["dtdp"]), (b["rho"], b["dtdp"]))

    def test_rise_check_refuses_by_the_tables_name(self):
        v = _rview(FakeRead(flat_row=2))
        got = v.props(160e9, float(FakeRead().T[2]) + 1.0)
        self.assertIsInstance(got, st.Stop)
        self.assertEqual(got.record.refusal, "input.material_out_of_data")
        self.assertIn("does not rise", got.record.why)
        self.assertNotIsInstance(_rview().props(160e9, float(FakeRead().T[2]) + 1.0), st.Stop)

    def test_no_handover_refuses_above_the_dataset_top(self):
        """r2 H1 on 4c973aab: a record declaring p_dataset with no usable hand-over is never served unblended above it
        (that would be option (b)); it refuses by the table's name and text."""
        self.check_no_handover(rv.ReadView._props)

    def check_no_handover(self, props):
        with mock.patch.object(rv.ReadView, "_props", props):
            v = rv.ReadView(FakeRead(), 0.0, "r_x", "s", p_dataset=PD)
            self.assertNotIsInstance(v.props(PD, 1500.0), st.Stop)
            for p in (137e9, 170e9, 204e9):
                got = v.props(p, 1500.0)
                self.assertIsInstance(got, st.Stop, p)
                self.assertEqual(got.record.refusal, "input.material_out_of_data")
                self.assertIn("the taper to the hand-over is not built yet", got.record.why)

    def test_no_handover_mutant_serves_unblended_and_is_red(self):
        self.check_no_handover(variant(rv.ReadView._props))
        mut = variant(rv.ReadView._props, "    if self.handover is None and self.p_dataset is not None and p > self.p_dataset:\n",
                      "    if False:\n")
        with self.assertRaises(AssertionError):
            self.check_no_handover(mut)

    def test_mutants(self):
        ident = variant(rv.ReadView._fade)
        with mock.patch.object(rv.ReadView, "_fade", ident):
            self.check_fade(_rview())
        lin = variant(rv.ReadView._fade, "    rho = 1.0 / ((1.0 - w) / d[\"rho\"] + w / rho_h)\n",
                      "    rho = (1.0 - w) * d[\"rho\"] + w * rho_h\n")
        with mock.patch.object(rv.ReadView, "_fade", lin), self.assertRaises(AssertionError):
            self.check_fade(_rview())
        props_id = variant(rv.ReadView._props)
        with mock.patch.object(rv.ReadView, "_props", props_id):
            self.check_fade(_rview())
        unbl = variant(rv.ReadView._props, "    if self.handover is not None and p > self.p_dataset and not isinstance(d, st.Stop):\n",
                       "    if False:\n")
        with mock.patch.object(rv.ReadView, "_props", unbl), self.assertRaises(AssertionError):
            self.check_fade(_rview())
        norise = variant(rv.ReadView._props, "        why = self._rise_check(t)\n", "        why = None\n")
        with mock.patch.object(rv.ReadView, "_props", norise):
            self.assertNotIsInstance(_rview(FakeRead(flat_row=2)).props(160e9, float(FakeRead().T[2]) + 1.0), st.Stop)


# ── R13: a read view's solve_id binds what its answer reads (r2 H1 on bdae5bcd) ─────────────────────────────────
class _HO:
    def __init__(self, rho0):
        self.material_id, self.record = "silicate_prem_zeng2016", {"id": "silicate_prem_zeng2016", "rho0": rho0}


def _rec(p_dataset=136e9, handover="silicate_prem_zeng2016", table_sha="a" * 64):
    return {"id": "r_x", "assemblage": {"p_dataset": p_dataset, "handover": handover, "file": "r_x.json.gz",
                                        "sha256": table_sha}}


def _mb(fn=None, **kw):
    ho = kw.pop("ho", _HO(5000.0))
    v = rv.ReadView(FakeRead(), 0.0, "r_x", "s", handover=ho, p_dataset=kw.get("p_dataset", 136e9), record=_rec(**kw))
    return (fn or sv._material_bytes)({"mantle": v})


REC_LINE = '                h.update(json.dumps(result.plain(v.record), sort_keys=True, separators=(",", ":")).encode())\n'
HO_LINE = ('                h.update(json.dumps(result.plain(v.handover.record), sort_keys=True, separators=(",", ":"))'
           '.encode())\n')


class R13ReadViewSolveId(unittest.TestCase):
    PARTS = {"handover record": {"ho": _HO(9000.0)}, "p_dataset": {"p_dataset": 100e9},
             "handover id": {"handover": "other_handover"}, "table record (c), (f)": {"table_sha": "b" * 64}}

    def test_each_part_moves_the_material_bytes(self):
        base = _mb()
        self.assertEqual(_mb(), base)                                              # deterministic
        for name, kw in self.PARTS.items():
            with self.subTest(part=name):
                self.assertNotEqual(_mb(**kw), base)

    def test_mutant_per_part(self):
        ident = variant(sv._material_bytes)
        for name, kw in self.PARTS.items():
            self.assertNotEqual(_mb(ident, **kw), _mb(ident), name)
        no_rec = variant(sv._material_bytes, REC_LINE, "                pass\n")
        for name in ("p_dataset", "handover id", "table record (c), (f)"):
            self.assertEqual(_mb(no_rec, **self.PARTS[name]), _mb(no_rec), name)    # the record part unbound: red
        no_ho = variant(sv._material_bytes, HO_LINE, "                pass\n")
        self.assertEqual(_mb(no_ho, **self.PARTS["handover record"]), _mb(no_ho))      # the hand-over part unbound: red


# ── R6: N1, no git call on the solve path writes .git/index ─────────────────────────────────────────────────────
def _git(repo, *a, **kw):
    return subprocess.run(["git", "-C", str(repo), *a], capture_output=True, text=True, check=True, **kw).stdout


class R6GitReadOnly(unittest.TestCase):
    CASES = ("clean", "touch", "edit", "staged", "staged_reverted", "untracked", "deleted")

    def make(self, case):
        d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, d, True)
        _git(d, "init", "-q", "-b", "main")
        for f in ("engine/a.yaml", "engine/b.json", "solver/x.py", "solver/y.py"):
            (d / f).parent.mkdir(exist_ok=True)
            (d / f).write_text(f"{f}\n")
        _git(d, "add", ".")
        _git(d, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "i")
        t0 = os.stat(d / "engine/a.yaml").st_mtime
        later = t0 + 5.0
        if case == "touch":
            for f in ("engine/a.yaml", "solver/x.py"):
                os.utime(d / f, (later, later))
        elif case == "edit":
            (d / "engine/a.yaml").write_text("changed\n")
            (d / "solver/x.py").write_text("changed = 1\n")
        elif case == "staged":
            (d / "engine/a.yaml").write_text("staged\n")
            (d / "solver/x.py").write_text("staged = 1\n")
            _git(d, "add", "engine/a.yaml", "solver/x.py")
        elif case == "staged_reverted":
            (d / "engine/a.yaml").write_text("staged\n")
            _git(d, "add", "engine/a.yaml")
            (d / "engine/a.yaml").write_text("engine/a.yaml\n")
            os.utime(d / "engine/a.yaml", (later, later))
        elif case == "untracked":
            (d / "engine/new.yaml").write_text("n\n")
            (d / "solver/z.py").write_text("z = 1\n")
        elif case == "deleted":
            os.remove(d / "engine/b.json")
            os.remove(d / "solver/y.py")
        return d

    @staticmethod
    def sites(d):
        from solver import context, legacy_materials as lm, run_oracle as ro
        mb = variant(lm.material_bytes, "    repo = os.path.dirname(_ENGINE)\n", f"    repo = {str(d)!r}\n")
        cb = variant(context.solver_code_bytes, "    repo = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))\n",
                     f"    repo = {str(d)!r}\n")
        return {"material_bytes": mb, "solver_code_bytes": cb, "engine_unchanged": lambda: ro._engine_unchanged(d),
                "tree_dirty": lambda: context.tree_dirty(d)}

    @staticmethod
    def old(d):
        """Today's commands (before the fix), for the same verdicts."""
        import hashlib
        from solver import legacy_materials as lm
        h = hashlib.sha256()
        for line in sorted(_git(d, "ls-files", "-s", "--", "engine").splitlines()):
            meta, path = line.split("\t", 1)
            if lm._counts(path):
                h.update(f"{path} {meta.split()[1]}\n".encode())
        for path in sorted(p for p in _git(d, "diff", "--name-only", "--", "engine").split() if lm._counts(p)):
            full = d / path
            h.update(f"dirty {path} ".encode() + hashlib.sha256(full.read_bytes() if full.is_file() else b"<deleted>").digest())
        h.update(lm._switch_bytes())
        engine_same = subprocess.run(["git", "-C", str(d), "diff", "--quiet", "HEAD", "--", "engine"]).returncode == 0
        dirty = bool(_git(d, "status", "--porcelain", "--", "solver", "engine"))
        return {"material_bytes": h.digest(), "engine_unchanged": engine_same, "tree_dirty": dirty}

    def test_no_site_writes_the_index_and_verdicts_match(self):
        for case in self.CASES:
            with self.subTest(case=case):
                d = self.make(case)
                ref_dir = self.make(case)
                idx = (d / ".git" / "index").read_bytes()
                new = {k: f() for k, f in self.sites(d).items()}
                self.assertEqual((d / ".git" / "index").read_bytes(), idx, "a site rewrote .git/index")
                old = self.old(ref_dir)
                self.assertEqual(new["material_bytes"], old["material_bytes"])
                self.assertEqual(new["tree_dirty"], old["tree_dirty"])
                if case == "staged_reverted":                                   # §1.4's one named difference
                    self.assertEqual((old["engine_unchanged"], new["engine_unchanged"]), (True, False))
                else:
                    self.assertEqual(new["engine_unchanged"], old["engine_unchanged"])

    def test_solver_code_bytes_matches_the_old_dirty_set(self):
        from solver import context
        for case in self.CASES:
            with self.subTest(case=case):
                d, ref = self.make(case), self.make(case)
                old = variant(context.solver_code_bytes,
                              "    repo = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))\n",
                              f"    repo = {str(ref)!r}\n",
                              more=[('    changed = set(git("ls-files", "-m").split()) | set(git("ls-files", "--others",',
                                     '    changed = set(git("diff", "--name-only", "--relative").split()) | set(git("ls-files", "--others",')])
                self.assertEqual(self.sites(d)["solver_code_bytes"](), old())

    def test_mutant_with_the_old_diff_rewrites_the_index(self):
        from solver import legacy_materials as lm
        d = self.make("touch")
        idx = (d / ".git" / "index").read_bytes()
        variant(lm.material_bytes, "    repo = os.path.dirname(_ENGINE)\n", f"    repo = {str(d)!r}\n")()   # identity
        self.assertEqual((d / ".git" / "index").read_bytes(), idx)
        mut = variant(lm.material_bytes, "    repo = os.path.dirname(_ENGINE)\n", f"    repo = {str(d)!r}\n",
                      more=[('"ls-files", "-m", "--", "engine"', '"diff", "--name-only", "--", "engine"')])
        mut()
        self.assertNotEqual((d / ".git" / "index").read_bytes(), idx)


# ── R7: a read takes the density factor k (item 3 B4k; was «no k before step 6») ──────────────────────────────────────────────────────────
class R7DensityFactor(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        (self.tmp / "reads").mkdir()
        (self.tmp / "reads" / "loader.py").write_text(
            "# 시험용 읽기 적재기\nimport json\n\ndef load_read(paths):\n    with open(paths[0]) as f:\n"
            "        return json.load(f)\n")
        (self.tmp / "reads" / "data.json").write_text('{"ok": 1}\n')
        files = ["reads/loader.py", "reads/data.json"]
        self.reg = FakeRegistry({"assemblage": {"read": {"files": files, "stamp": rv.stamp_of(files, self.tmp)},
                                                "melt_variant": "peridotitic"}})

    def call(self, fn=None, **kw):
        fn = fn or sv._assemblage_view
        with mock.patch.object(sv, "REPO_ROOT", self.tmp):
            return fn(_body(), _body().layers[1], "r_x", 0.0, self.reg, **kw)

    def test_k_serves_a_read_view_at_k(self):
        """Item 3 B4k (plan note 3 §1): R7's refusal is gone; k ≠ 1.0, or k as the closure axis, builds a ReadView."""
        v, fail = self.call(density_factor=1.02)
        self.assertIsNone(fail)
        self.assertEqual((type(v), v.density_factor), (rv.ReadView, 1.02))
        v, fail = self.call(k_axis=True)
        self.assertIsNone(fail)
        self.assertEqual((type(v), v.density_factor), (rv.ReadView, 1.0))
        self.assertEqual(self.call()[0].density_factor, 1.0)


# ── R8: phase_zones reads a ReadView ────────────────────────────────────────────────────────────────────────────
class R8PhaseZones(unittest.TestCase):
    def test_read_view_is_an_assemblage_with_the_reads_labels(self):
        g = _grid(field_check=9, frozen_fill="held")
        v = rv.ReadView(g, 0.0, "r_x", "s")
        self.assertTrue(pz._assemblage_family(v))
        self.assertTrue(pz._has_read(v))
        p, t = _centres(g)[0]
        self.assertEqual(pz._read(v, "r_x", p, t), g.state(p, t)["field"])
        self.assertEqual(v.read_retried, {})                                     # no pass counter moved
        vn = rv.ReadView(FakeRead(), 0.0, "r_x", "s", p_dataset=PD)              # no hand-over: the view refuses above
        self.assertEqual(pz._read(vn, "r_x", 150e9, 1500.0), "stop:refused")
        self.assertEqual(pz._read(vn, "r_x", PD, 1500.0), "lo")
        mut = variant(pz._assemblage_family, " or rv.is_read_view(view)", "")
        self.assertFalse(mut(v))


# ── R10: which records carry a read ─────────────────────────────────────────────────────────────────────────────
def without_read(text: str) -> str:
    """A shipped record's text without the read block it names, for the tests that plant their own."""
    out, n = re.subn(r"^  read:\n(?:    .*\n)+", "", text, flags=re.M)
    if n != 1:
        raise AssertionError(f"the record names {n} reads, not one")
    return out


def records_with_read(mdir) -> list:
    from solver import yamlio
    out = []
    for f in sorted(Path(mdir).glob("*.yaml")):
        doc = yamlio.parse(f.read_text(encoding="utf-8"))
        if isinstance(doc, dict) and "id" in doc and isinstance(doc.get("assemblage"), dict) \
                and "read" in doc["assemblage"]:                                 # a record (schema.yaml has no id)
            out.append(f.name)
    return out


class R10RecordReads(unittest.TestCase):
    def test_the_three_silicate_records_name_a_read(self):
        self.assertEqual(records_with_read(ROOT / "solver" / "materials"),
                         [f"silicate_slb_{r}.yaml" for r in ("default_bse", "earth_dmm_wh2005", "mars_khan2022")])

    def test_a_planted_read_is_caught(self):
        d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, d, True)
        src = ROOT / "solver" / "materials" / "silicate_slb_default_bse.yaml"
        text = without_read(src.read_text(encoding="utf-8"))
        self.assertIn("\nassemblage:\n", text)
        (d / src.name).write_text(text)
        self.assertEqual(records_with_read(d), [])
        (d / src.name).write_text(text.replace("\nassemblage:\n", "\nassemblage:\n  read: {files: [x.py], stamp: s}\n", 1))
        self.assertEqual(records_with_read(d), [src.name])


# ── R11: a basal layer and a crust card over a read-served layer read its table view ───────────────────────────
class R11OverTableView(unittest.TestCase):
    def test_table_view_of_builds_the_records_table_view(self):
        seen = {}

        def fake(body, layer, rid, p_stop, registry, density_factor=1.0, k_axis=False, table_only=False):
            seen.update(rid=rid, table_only=table_only, k=density_factor, layer=layer.id)
            return "TABLE", None
        rd = rv.ReadView(FakeRead(), 3.0, "silicate_slb_default_bse", "s")
        with mock.patch.object(sv, "_assemblage_view", fake):
            self.assertEqual(sv._table_view_of(_body(), "mantle", rd, None), ("TABLE", None))
        self.assertEqual(seen, {"rid": "silicate_slb_default_bse", "table_only": True, "k": 1.0, "layer": "mantle"})

    def test_basal_and_crust_branches_route_a_read_view_to_the_table(self):
        src = Path(sv.__file__).read_text(encoding="utf-8")
        for fn in ("_basal_view", "_crust_record_view"):
            body = src[src.index(f"def {fn}("):]
            body = body[:body.index("\ndef ", 1)]
            with self.subTest(fn=fn):
                self.assertIn("rv.is_read_view(", body)
                self.assertIn("_table_view_of(", body)
                self.assertIn("over_table_view", body)

    def test_the_answer_names_the_limit(self):
        src = Path(sv.__file__).read_text(encoding="utf-8")
        self.assertIn('"crust_over_table_view" if v_.__class__.__name__ == "CrustView" else "basal_over_table_view"', src)


# ── R12: the read's side events leave the run's events and are counted ────────────────────────────────────────
def lid_result(**k):
    from solver import lid
    return lid.LidResult(1.0, (0.0,) * 6, 1.0, 0.0, 1.0, 1.0, (), (), {}, **k)


class R12SideEvents(unittest.TestCase):
    def res(self):
        return st.Result(1.0, (0.0,) * 6, st.Stop("end"), events=(("lgside:c3", 1.0, ()), ("phase:x", 2.0, ()),
                                                                     ("lgside:r7", 3.0, ())))

    def test_side_events_dropped_and_counted(self):
        v = rv.ReadView(FakeRead(), 0.0, "r_x", "s")
        out = sv._drop_side_events(v, self.res())
        self.assertEqual([e[0] for e in out.events], ["phase:x"])
        self.assertEqual(v.side_events_landed, 2)
        self.assertEqual(v.counts()["side_events_landed"], 2)
        self.assertEqual(sv._drop_side_events(object(), self.res()).events, self.res().events)   # not a read view

    def test_mutant_without_the_filter_keeps_them(self):
        v = rv.ReadView(FakeRead(), 0.0, "r_x", "s")
        self.assertEqual([e[0] for e in variant(sv._drop_side_events)(v, self.res()).events], ["phase:x"])
        mut = variant(sv._drop_side_events, "    keep = tuple(e for e in evs if not str(e[0]).startswith(SIDE_PREFIX))",
                      "    keep = tuple(evs)")
        self.assertIn("lgside:c3", [e[0] for e in mut(rv.ReadView(FakeRead(), 0.0, "r_x", "s"), self.res()).events])

    def test_side_events_are_not_curve_ends(self):
        """S1 at 23:34 (12-05): the formal route's read_counts listed 3 561 «curve ends» that were all lgside lines; the
        driver injected the same events outside the plan, so it listed none. Side lines are not curves (§4.8)."""
        g = _grid(field_check=9, frozen_fill="held")
        v = rv.ReadView(g, 0.0, "r_x", "s")
        evs = v.events()
        self.assertTrue(evs and all((e.tag or {}).get("side") for e in evs))
        pj = math.exp(float(g.x[len(g.x) // 2]))                            # the two-field boundary column: band cells
        far = (0.0, pj, 200.0, 200.0)                                       # T below the grid: every side g is None
        on = (0.0, pj, 1000.0, 1000.0)                                      # inside: the column line's g is 0, not None
        v.note_step(evs, 0.0, far, 1.0, on)
        self.assertEqual(v.curve_end_steps, [])
        mut = variant(rv.ReadView.note_step, "        if (ev.tag or {}).get(\"side\") or ", "        if ")
        v2 = rv.ReadView(g, 0.0, "r_x", "s")
        mut(v2, evs, 0.0, far, 1.0, on)
        self.assertTrue(v2.curve_end_steps)                                 # without the skip they are counted: red

    def test_the_lids_t_ad_set_takes_no_side_events(self):
        g = _grid(field_check=9, frozen_fill="held")
        v = rv.ReadView(g, 0.0, "r_x", "s")
        self.assertEqual(len(v.events(t_index=2, conductive=True)), 0)
        self.assertEqual(len(v.events()), len(g.events(2)))

    def test_the_lids_own_t_gets_the_lines(self):
        """Item 3's lid-edge registration: t_index 3 has the mantle's lines at y[3], and the frozen cells' edges with them."""
        g = _grid(field_check=9, frozen_fill="held")
        two, three = {e.name: e for e in g.events(2)}, {e.name: e for e in g.events(3)}
        self.assertTrue(two and set(two) <= set(three))
        self.assertEqual({e.component for e in three.values()}, {1, 3})
        j = len(g.x) // 2
        t, p = 0.5 * float(g.T[3] + g.T[4]), math.exp(float(g.x[j]))
        name = f"lgside:c{j}"
        self.assertEqual(two[name].g(0.0, (0.0, 1.5 * p, t, -1.0)), three[name].g(0.0, (0.0, 1.5 * p, -1.0, t)))
        g2 = _grid(field_check=9, frozen_fill="held")
        g2.status = g2.status.copy(); g2.status[:2, :] = 5                   # two cold rows held: every column line has an edge there
        cold = 0.5 * float(g2.T[0] + g2.T[1])
        want = {f"lgside:c{k}" for k in range(1, len(g2.x) - 1)}
        self.assertTrue(want <= {e.name for e in g2.events(3)})
        self.assertFalse(want <= {e.name for e in g2.events(2)})
        ev = next(e for e in g2.events(3) if e.name == "lgside:c1")
        self.assertLess(ev.g(0.0, (0.0, 0.5 * ev.tag["line"], -1.0, cold)), 0.0)

    def test_every_line_says_where_it_lies(self):
        """The view gives each grid line its plain value (Event.level): where the line is an edge, g is the state less that
        value. A curve gets none."""
        v = rv.ReadView(_grid(field_check=9, frozen_fill="held"), 0.0, "r_x", "s")
        for ti in (2, 3):
            seen = 0
            for e in v.events(t_index=ti):
                line = (e.tag or {}).get("side")
                self.assertEqual(e.level, e.tag["line"] if line else None, e.name)
                for p in np.exp(v.read.x[:-1]) * 1.01 if line else ():
                    for t in v.read.T[:-1] + 1.0:
                        y = (0.0, float(p), float(t), float(t))
                        g = e.g(0.0, y)
                        seen += g is not None
                        self.assertIn(g, (None, y[e.component] - e.level))
            self.assertGreater(seen, 0)

    def test_the_mantles_lines_are_marked(self):
        """Of several of the mantle's grid lines crossed in one step only those that can be the first are landed (Event.line);
        nothing else of the view is marked, and the lid marks its own (lid.near_lines)."""
        v = rv.ReadView(_grid(field_check=9, frozen_fill="held"), 0.0, "r_x", "s")
        marked = {ti: [bool((e.tag or {}).get("side")) == e.line for e in v.events(t_index=ti)] for ti in (2, 3)}
        self.assertTrue(marked[2] and all(marked[2]))
        self.assertTrue(marked[3] and not any(e.line for e in v.events(t_index=3)))
        plain = variant(rv.ReadView.events, ", line=t_index == 2)", ")")
        self.assertFalse(any(e.line for e in plain(v)))              # without the mark: red above

    def test_a_piece_keeps_the_lines_it_can_meet(self):
        from solver import lid
        evs = tuple(rv.ReadView(_grid(field_check=9, frozen_fill="held"), 0.0, "r_x", "s").events(t_index=3))
        other = st.Event("moho", lambda m, y: 1.0)
        ps, ts = (sorted(e.tag["line"] for e in evs if (e.component == 1) == c) for c in (True, False))
        self.assertTrue(len(ps) > 1 or len(ts) > 1)
        p0, t0, t1 = ps[0], ts[0] if ts else 0.0, ts[-1] if ts else 1.0
        got = lid.near_lines((*evs, other), p0, t0, t1)
        self.assertEqual(got[-1].name, "moho")
        self.assertEqual(sorted(e.tag["line"] for e in got[:-1] if e.component == 1), ps[1:])
        self.assertEqual(sorted(e.tag["line"] for e in got[:-1] if e.component == 3), ts[1:-1])
        self.assertEqual([e.name for e in lid.near_lines(got, p0, t1, t0)], [e.name for e in got])     # T may fall inward

    def test_the_lids_landed_lines_leave_its_events(self):
        v = rv.ReadView(FakeRead(), 0.0, "r_x", "s")
        got = lid_result(events=self.res().events, upper_events=self.res().events)
        out = sv._drop_side_events(v, sv._drop_side_events(v, got), "upper_events")
        self.assertEqual([[e[0] for e in x] for x in (out.events, out.upper_events)], [["phase:x"], ["phase:x"]])
        self.assertEqual(v.side_events_landed, 4)



# ── light-grid formal step 3 (frozen 54ac771a + note 1): S3-A the record route with the formal loader, S3-B grades ─────
GRADE_REC = "silicate_slb_default_bse"


class S3ARecordRoute(_R3Base):
    """S3-A: a copy of the shipped default_bse record whose `assemblage` gains the §1 read block, loaded by the real
    registry (material_registry.load over a temporary directory, development) and read through solve._assemblage_view
    with solver/light_read.py as the loader (REPO_ROOT patched to R3Loader's root, as SelectorEndToEnd does)."""

    def setUp(self):
        super().setUp()
        from solver import material_registry as mr
        from solver.tests.test_silicate_routes import copy_shipped
        self.mr = mr
        self.mdir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.mdir, True)
        copy_shipped(self.mdir)
        self.src = without_read((self.mdir / f"{GRADE_REC}.yaml").read_text(encoding="utf-8"))
        self.assertEqual(self.src.count("\nassemblage:\n"), 1)

    def plant(self, grades='[field, band, frozen]', files=None, stamp=None):
        files = files or self.files
        stamp = stamp or rv.stamp_of(files, self.root)
        g = "" if grades is None else f", grades: {grades}"
        block = f"\nassemblage:\n  read: {{files: [{', '.join(files)}], stamp: {stamp}{g}}}\n"
        (self.mdir / f"{GRADE_REC}.yaml").write_text(self.src.replace("\nassemblage:\n", block, 1), encoding="utf-8")
        return self.mr.load(self.mdir, allow_development=True, only=[GRADE_REC])

    def view(self, reg, av=None):
        with mock.patch.object(sv, "REPO_ROOT", self.root):
            return (av or sv._assemblage_view)(_body(), _body().layers[1], GRADE_REC, 0.0, reg)

    def registry(self, **kw):
        reg = self.plant(**kw)
        if not isinstance(reg, self.mr.Registry):            # registered: a refused copy is a STOP, not a smaller test
            self.fail(f"STOP (step 3 §3, r2 H6): the real registry refused the planted record: {reg}")
        return reg

    def test_1_fresh_gives_the_records_read_view(self):
        v, fail = self.view(self.registry())
        self.assertIsNone(fail)
        self.assertIsInstance(v, rv.ReadView)
        self.assertEqual(v.material_id, GRADE_REC)
        self.assertEqual(v.record["assemblage"]["read"]["grades"], ["field", "band", "frozen"])

    def test_1d_two_layers_of_one_record_have_the_same_read(self):
        """Item 3 note 20: the real builder loads the read once per layer. The two objects differ, solve._same_read knows them as one."""
        reg = self.registry()
        (a, fa), (b, fb) = self.view(reg), self.view(reg)
        self.assertEqual((fa, fb), (None, None))
        self.assertFalse(a.read == b.read)
        self.assertTrue(sv._same_read(a, b))

    def test_1b_the_x0_stamp_names_the_read(self):
        """Board 2-49: views_stamp of the real builder's read view carries the read's stamp behind the table's part, and
        one changed byte in a stamped file, declared anew, changes it; the table view of the same record has no such part."""
        def stamp(reg):
            v, fail = self.view(reg)
            self.assertIsNone(fail)
            return v, sv.views_stamp({"mantle": v})["mantle"]
        reg = self.registry()
        v, one = stamp(reg)
        tab, fail = sv._assemblage_view(_body(), _body().layers[1], GRADE_REC, 0.0, reg, table_only=True)
        self.assertIsNone(fail)
        two = sv.views_stamp({"mantle": tab})["mantle"]
        self.assertEqual(one.split("+values@")[0], two.split("+values@")[0])      # the same table
        self.assertTrue(one.endswith(f"+read@{v.stamp}"))
        self.assertNotIn("+read@", two)
        self.assertEqual(v.stamp, rv.stamp_of(self.files, self.root))
        with open(self.root / "solver" / "light_read.py", "a", encoding="utf-8") as f:
            f.write("# one more line\n")
        self.assertNotEqual(stamp(self.registry())[1], one)

    def test_1c_the_x0_stamp_sees_every_value_key_of_the_block(self):
        """Board 2-49 (64's form): each key a solve can read for a value moves the x₀ stamp, each named text or check key does not, and a
        key on no list does. The real builder's views; only the record's block is changed. `read` moves the read view's stamp alone."""
        reg = self.registry()
        v, fail = self.view(reg)
        self.assertIsNone(fail)
        tab, fail = sv._assemblage_view(_body(), _body().layers[1], GRADE_REC, 0.0, reg, table_only=True)
        self.assertIsNone(fail)
        plain = result.plain(v.record)

        def stamp(view, *path, value):
            rec = copy.deepcopy(plain)
            at = rec["assemblage"]
            for k in path[:-1]:
                at = at[k]
            at[path[-1]] = value
            with mock.patch.object(view, "record", rec):
                return sv.views_stamp({"m": view})["m"]
        for view, served in ((v, True), (tab, False)):
            base = sv.views_stamp({"m": view})["m"]
            self.assertEqual(stamp(view, "melt_variant", value=plain["assemblage"]["melt_variant"]), base)   # the plain copy itself
            for path, value in ((("melt_variant",), "chondritic"), (("p_dataset",), 1.0e11), (("dtdp", "read"), "other"),
                                (("dtdp", "field"), "other"), (("interpolation",), "other"), (("nobody_thought_of",), 1),
                                (("dtdp", "nobody_thought_of"), 1)):
                with self.subTest(served=served, moves=path):
                    self.assertNotEqual(stamp(view, *path, value=value), base)
            for path in [(k,) for k in sv.STAMP_LEAVES_OUT[""]] + [("dtdp", k) for k in sv.STAMP_LEAVES_OUT["dtdp"]]:
                with self.subTest(served=served, stays=path):
                    self.assertEqual(stamp(view, *path, value=["another text"]), base)
            with self.subTest(served=served, grades=True):
                self.assertEqual(stamp(view, "read", "grades", value=["field"]) != base, served)

    def test_1a_schema_refuses_bad_grades_by_name(self):
        for grades in ("[field, delegated]", "[field, bnad]", "[]", None):
            with self.subTest(grades=grades):
                got = self.plant(grades=grades)
                self.assertIsInstance(got, self.mr.LoadStop, got)
                self.assertIn("grades", json.dumps(dict(got.evidence), default=str), got)

    def test_1a_red_control_without_the_values_rule(self):
        """The 30e68825 list branch (no `values:` rule) loads the two bad lists, so 1a's first rows turn red."""
        old = ('        if "values" in spec:                    # light-grid formal step 3 §1 (r2 H1): each item one of '
               'the listed values\n'
               '            bad = [x for x in v if x not in spec["values"]]\n'
               '            if bad:\n'
               '                raise _Stop("material.bad_shape", file=file, path=path,\n'
               '                            expected=f"a list of {list(spec[\'values\'])}", got=repr(bad)[:60])\n')
        with mock.patch.object(self.mr, "_check", variant(self.mr._check)):
            self.assertIsInstance(self.plant(grades="[field, delegated]"), self.mr.LoadStop)   # identity copy
        with mock.patch.object(self.mr, "_check", variant(self.mr._check, old, "")):
            for grades in ("[field, delegated]", "[field, bnad]"):
                self.assertIsInstance(self.plant(grades=grades), self.mr.Registry, grades)

    def stale(self, edit):
        reg = self.registry()                               # stamped now, then one file edited
        edit()
        v, fail = self.view(reg)
        return v, fail

    def test_2_each_stale_or_missing_file_refuses_by_name(self):
        cases = {
            "grid.npz byte": (lambda: self.flip(self.gd / "grid.npz"), "stale_stamp"),
            "read-options.json byte": (lambda: self.flip(self.gd / "read-options.json"), "stale_stamp"),
            "light_read.py byte": (lambda: self.flip(self.root / "solver" / "light_read.py"), "stale_stamp"),
            "listed file removed": (lambda: (self.gd / "grid.json").unlink(), "missing_file"),
        }
        for name, (edit, reason) in cases.items():
            with self.subTest(case=name):
                self.addCleanup(shutil.rmtree, self.root, True)     # the fresh root of each case below
                self.setUp()
                v, fail = self.stale(edit)
                self.assertEqual((v, fail[0], fail[1][0], fail[1][1]), (None, "read_unavailable", GRADE_REC, reason))
        self.addCleanup(shutil.rmtree, self.root, True)
        self.setUp()                                         # off the adopted read, under its own new stamp
        self.write_opts({**L.ADOPTED, "field_check": 0})
        v, fail = self.view(self.registry())
        self.assertEqual((v, fail[0], fail[1][1]), (None, "read_unavailable", "read_options"))

    @staticmethod
    def flip(path):
        b = bytearray(path.read_bytes())
        b[len(b) // 2] ^= 0x01
        path.write_bytes(bytes(b))

    def test_2_control_the_fallback_mutant_serves_a_table(self):
        """SelectorEndToEnd's N4 fall-back mutant: on the stale grid it returns a table view, so S3-A 2 turns red."""
        mut = variant(sv._assemblage_view, '            return None, ("read_unavailable", (rid, e.reason, e.detail))\n',
                      "            rd_decl = None\n",
                      more=[("        return rv.ReadView(read, p_stop, rid, rd_decl[\"stamp\"], handover=ho,\n",
                             "        if rd_decl is not None:\n"
                             "            return rv.ReadView(read, p_stop, rid, rd_decl[\"stamp\"], handover=ho,\n")])
        reg = self.registry()
        self.flip(self.gd / "grid.npz")
        with mock.patch("solver.kview.view", return_value="TABLE_VIEW"):
            v, fail = self.view(reg, av=mut)
        self.assertEqual((v, fail), ("TABLE_VIEW", None))

    def test_3_the_solve_refusal_names_the_reason(self):
        layer = _body().layers[1]
        ref = sv._view_refusal(_body(), layer, ("read_unavailable", (GRADE_REC, "stale_stamp", "declared a, files b")))
        self.assertEqual((ref.id, dict(ref.evidence)["reason"]), ("input.material_read_unavailable", "stale_stamp"))


class GradedRead(FakeRead):
    """FakeRead with a chosen grade per (p, t); `grade=None` drops the key."""

    def __init__(self, grade_of):
        super().__init__()
        self.grade_of = grade_of

    def state(self, p, t, field=None, pin=None):
        d = super().state(p, t, field, pin)
        g = self.grade_of(p, t)
        if g is None:
            d.pop("grade")
        else:
            d["grade"] = g
        return d


def _grades_rec(grades):
    return {"assemblage": {"read": {"files": ["x.py"], "stamp": "s", "grades": list(grades)}}}


class S3BGrades(unittest.TestCase):
    """S3-B (owner 12-07): a read of a grade the record does not declare is refused «grade_undeclared», plain and in the
    fade, and a grade-less read is default-denied; the hand-over alone is counted, not checked; no record, no check."""

    def view(self, grade_of, grades=("field",), record=True):
        return rv.ReadView(GradedRead(grade_of), 0.0, "r_x", "s", handover=FakeHandOver(), p_dataset=PD,
                           record=_grades_rec(grades) if record else None)

    def refused(self, d):
        return isinstance(d, st.Stop) and d.record["kind"] == "grade_undeclared"

    def test_plain_band_read_refused_and_field_served(self):
        v = self.view(lambda p, t: "band" if p > 50e9 else "field")
        self.assertTrue(self.refused(v.props(60e9, 2000.0)))
        self.assertTrue(v.props(60e9, 2000.0).record["retryable"])          # rule (i), owner 12-07
        d = v.props(10e9, 2000.0)
        self.assertNotIsInstance(d, st.Stop)
        self.assertEqual(v.counts()["grades"], {"field": 1})
        self.assertEqual(v.counts()["read_retried"], {"grade_undeclared": 2})

    def test_fade_reads_are_checked_by_the_reads_grade(self):
        v = self.view(lambda p, t: "band")
        self.assertTrue(self.refused(v.props(170e9, 2000.0)))
        v = self.view(lambda p, t: "field")
        self.assertNotIsInstance(v.props(170e9, 2000.0), st.Stop)
        self.assertEqual(v.counts()["grades"], {"field": 1, "fade": 1})

    def test_handover_alone_is_counted_not_checked(self):
        v = self.view(lambda p, t: "band")
        d = v.props(210e9, 2000.0)
        self.assertNotIsInstance(d, st.Stop)
        self.assertEqual(v.counts()["grades"], {"handover": 1})

    def test_a_grade_less_read_is_denied(self):
        v = self.view(lambda p, t: None)
        self.assertTrue(self.refused(v.props(10e9, 2000.0)))

    def test_no_record_no_check(self):
        v = self.view(lambda p, t: "band", record=False)
        self.assertNotIsInstance(v.props(10e9, 2000.0), st.Stop)
        self.assertEqual(v.counts()["grades"], {"band": 1})
        v = self.view(lambda p, t: None, record=False)
        self.assertNotIsInstance(v.props(10e9, 2000.0), st.Stop)
        self.assertEqual(v.counts()["grades"], {"ungraded": 1})

    def test_control_without_the_check_serves_the_band_read(self):
        with mock.patch.object(rv.ReadView, "_declared_grades", lambda self: None):
            for p in (60e9, 170e9):
                v = self.view(lambda p_, t: "band")
                self.assertNotIsInstance(v.props(p, 2000.0), st.Stop, p)

    def pinned_view(self, grade, grades=("field",)):
        r = GradedRead(lambda p, t: grade)
        r.folds = [{"zone": "z", "curve": "c", "walk_t_served_up": [1000.0, 4000.0]}]
        return rv.ReadView(r, 0.0, "r_x", "s", handover=FakeHandOver(), p_dataset=PD, record=_grades_rec(grades))

    def test_a_pinned_read_is_checked_and_counted_once(self):
        """The T-jump hook's direct pinned_state reads are served under the record too: checked, counted once; the
        props → _pinned path does not count them twice (code note 1)."""
        v = self.pinned_view("band")
        with self.assertRaises(rv.ReadRefusal) as cm:
            v.pinned_state(10e9, 2000.0, "lo", ("z", "c", "up"))
        self.assertEqual(cm.exception.kind, "grade_undeclared")
        self.assertEqual((v.pinned_reads, v.grades), (0, {}), "a refused pinned read is not counted served (r2 n2)")
        v = self.pinned_view("field")
        v.pinned_state(10e9, 2000.0, "lo", ("z", "c", "up"))
        self.assertEqual(v.counts()["grades"], {"field": 1})
        v = self.pinned_view("field")                    # through props: the pin replaces the plain read
        v.pins["c"] = ("lo", "lo", 9.9e9, 1e9, True, "z")
        self.assertNotIsInstance(v.props(10e9, 2000.0), st.Stop)
        self.assertEqual(v.counts()["grades"], {"field": 1})

    def test_a_pinned_stop_passes_through_ungraded(self):
        """r2 n4: a Stop from the read is not a served read. pinned_state returns it as it came, with no
        grade_undeclared and no grade counted; props' own guard (`not isinstance(d, st.Stop)`) is the model."""
        class StopRead(GradedRead):
            def state(self, p, t, field=None, pin=None):
                return st.Stop("read_refusal", {"kind": "extent", "p": p, "t": t})
        r = StopRead(lambda p, t: "field")
        r.folds = [{"zone": "z", "curve": "c", "walk_t_served_up": [1000.0, 4000.0]}]
        v = rv.ReadView(r, 0.0, "r_x", "s", handover=FakeHandOver(), p_dataset=PD, record=_grades_rec(("field",)))
        got = v.pinned_state(10e9, 2000.0, "lo", ("z", "c", "up"))
        self.assertIsInstance(got, st.Stop)
        self.assertEqual(got.kind, "read_refusal")
        self.assertEqual(v.grades, {})
        mut = variant(rv.ReadView.pinned_state, "    if not isinstance(got, st.Stop):", "    if True:")  # red control
        v = rv.ReadView(r, 0.0, "r_x", "s", handover=FakeHandOver(), p_dataset=PD, record=_grades_rec(("field",)))
        with self.assertRaises(rv.ReadRefusal) as cm:
            mut(v, 10e9, 2000.0, "lo", ("z", "c", "up"))
        self.assertEqual(cm.exception.kind, "grade_undeclared")

    def test_control_count_before_check_counts_a_refused_read(self):
        """r2 n2's red control: the order before the fix (count, then check) counts a grade-refused pinned read."""
        mut = variant(rv.ReadView.pinned_state, "    self._grade(got)", "    pass",      # variant dedents the method
                      more=[("    return got", "    self._grade(got)\n    return got")])
        same = variant(rv.ReadView.pinned_state)                 # the identity copy first: refuses, counts nothing
        v = self.pinned_view("band")
        with self.assertRaises(rv.ReadRefusal):
            same(v, 10e9, 2000.0, "lo", ("z", "c", "up"))
        self.assertEqual(v.pinned_reads, 0)
        v = self.pinned_view("band")
        with self.assertRaises(rv.ReadRefusal):
            mut(v, 10e9, 2000.0, "lo", ("z", "c", "up"))
        self.assertEqual(v.pinned_reads, 1)

    def test_with_counts_carries_the_grades_to_the_answer(self):
        """r2 H1: the counts reach the pass's PassOut and its Stop through with_counts, which solve's read_counts note
        reads (`acc.read_counts.get("grades", {})`); summed over the pass's ReadViews."""
        import types
        from solver import solve as solve_mod
        a, b = self.view(lambda p, t: "field"), self.view(lambda p, t: "field")
        a.props(10e9, 2000.0)
        b.props(10e9, 2000.0)
        b.props(170e9, 2000.0)
        out = rv.with_counts(types.SimpleNamespace(), {"x": a, "y": b, "z": object()})
        self.assertEqual(out.read_counts["grades"], {"field": 3, "fade": 1})
        stop = rv.with_counts(st.Stop("refused", None, {"k": 1}), {"x": a})
        self.assertEqual((stop.state["k"], stop.state["grades"]), (1, {"field": 1}))
        self.assertIn('acc.read_counts.get("grades", {})', inspect.getsource(solve_mod),
                      "solve's note reads the key with_counts writes")

    def test_control_with_counts_without_the_grades_line(self):
        import types
        mut = variant(rv.with_counts, """        for k, n in v.grades.items():           # light-grid formal step 3 §2: the Answer's read_counts note (r2 H1)
            tot["grades"][k] = tot["grades"].get(k, 0) + n
""", "")
        a = self.view(lambda p, t: "field")
        a.props(10e9, 2000.0)
        same = variant(rv.with_counts)                           # the identity copy first: carries the grades
        self.assertEqual(same(types.SimpleNamespace(), {"x": a}).read_counts["grades"], {"field": 1})
        self.assertEqual(mut(types.SimpleNamespace(), {"x": a}).read_counts["grades"], {}, "red without the line")

    def test_control_without_the_pinned_check_serves_band(self):
        with mock.patch.object(rv.ReadView, "_declared_grades", lambda self: None):
            v = self.pinned_view("band")
            v.pinned_state(10e9, 2000.0, "lo", ("z", "c", "up"))

    # the trial stage (rule (i)), in OffPathExtent's pattern; adaptive mode (r2 n3 on ed. 2)
    A, W = 1.0, 3.0

    def run_with(self, band_above):
        from solver.tests.test_read_view import FixtureRead

        class Graded(FixtureRead):
            def state(self, p, t, field=None, pin=None):
                d = super().state(p, t, field, pin)
                return {**d, "grade": "band" if (band_above is not None and p > band_above) else "field"}
        view = rv.ReadView(Graded([]), 0.0, "fixture_read", record=_grades_rec(("field",)))

        def f(x, y):
            got = view.state(y[1], 1600.0)
            if isinstance(got, st.Stop):
                return got
            return (0.0, self.A * math.sin(self.W * x), 0.0, 0.0, 0.0, 0.0)
        opt = st.Options(rtol=1e-8, floors=(1.0, 1e-9, 1.0, 1.0, 1.0, 1.0), h0=3.0, h_min=1e-12, h_max=50.0,
                         max_steps=100000, event_tol=1e-12, event_rewalks=32, event_min_progress=1e-9)
        return st.run(f, 0.0, (1.0, 0.0, 1.0, 1.0, 0.0, 0.0), 4.0, opt), view

    def test_a_trial_stage_in_a_band_cell_retries(self):
        pmax = 2 * self.A / self.W
        r0, _ = self.run_with(None)
        r1, v1 = self.run_with(1.5 * pmax)
        self.assertEqual(r1.stop.kind, "end")
        self.assertLessEqual(abs(r1.y[1] - r0.y[1]), 10 * 1e-8 * max(abs(r0.y[1]), 1e-9))
        self.assertGreaterEqual(v1.read_retried.get("grade_undeclared", 0), 1)
        self.assertGreaterEqual(r1.counters.refused_stage, 1)

    def test_the_accepted_path_in_a_band_cell_refuses_by_name(self):
        r, v = self.run_with(0.5 * 2 * self.A / self.W)
        self.assertNotEqual(r.stop.kind, "end")
        self.assertIn("grade_undeclared", repr(r.stop))

    def test_rule_ii_mutant_stops_the_probe_only_run(self):
        with mock.patch.object(rv, "RETRYABLE", rv.RETRYABLE - {"grade_undeclared"}):
            r, _v = self.run_with(1.5 * 2 * self.A / self.W)
        self.assertEqual(r.stop.kind, "refused")
        self.assertIn("'kind': 'grade_undeclared'", repr(r.stop))


# ── item 3 B4 (post-freeze note 1): typed refusals and the owner's 11-26 fallback ───────────────────────────────────
class _StubRead:
    """A read refusing every call with one kind (the bad-value control: no grid plant reaches those raises cleanly)."""
    folds = []

    def __init__(self, kind):
        self.kind = kind

    def state(self, p, t, field=None, pin=None):
        raise L.ReadRefusal(self.kind, f"stub {self.kind}")

    def events(self, t_index=2):
        return ()


class _StubTable:
    material_id = "stub_table"

    def __init__(self):
        self.calls = 0

    def state(self, p, t, guess_rho=None):
        self.calls += 1
        return (4000.0, 1.0e-8, ())


class B4Fallback(_R3Base):
    """Item 3 B4 on the real record route: the toy grid with one cell planted «corner not ok» (status 3, no frozen
    node anywhere, so the delegate branch cannot take it) read through solve._assemblage_view on a copy of the shipped
    default_bse record (S3-A's plant): the cell and the grid's outside read the record's table view, graded
    «fallback»; accepted nodes alone mark the intervals; any other kind keeps its Stop."""

    CELL = (3, 4)                                            # (T index, ln-P index): an interior cell of the 8 × 9 toy

    def setUp(self):
        super().setUp()
        from solver import material_registry as mr
        from solver.tests.test_silicate_routes import copy_shipped
        self.mr = mr
        self.mdir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.mdir, True)
        copy_shipped(self.mdir)
        self.src = without_read((self.mdir / f"{GRADE_REC}.yaml").read_text(encoding="utf-8"))

    def plant_status(self, code):
        z = dict(np.load(self.gd / "grid.npz"))
        z["status"] = z["status"].copy()
        z["status"][self.CELL] = code
        np.savez(self.gd / "grid.npz", **z)

    def view(self, zones=""):
        stamp = rv.stamp_of(self.files, self.root)
        block = (f"\nassemblage:\n  read: {{files: [{', '.join(self.files)}], stamp: {stamp}, "
                 f"grades: [field, band, frozen]{zones}}}\n")
        (self.mdir / f"{GRADE_REC}.yaml").write_text(self.src.replace("\nassemblage:\n", block, 1), encoding="utf-8")
        reg = self.mr.load(self.mdir, allow_development=True, only=[GRADE_REC])
        self.assertIsInstance(reg, self.mr.Registry, reg)
        with mock.patch.object(sv, "REPO_ROOT", self.root):
            v, fail = sv._assemblage_view(_body(), _body().layers[1], GRADE_REC, 0.0, reg)
            self.assertIsNone(fail)
            tv, fail = sv._table_view_of(_body(), _body().layers[1].id, v, reg)
            self.assertIsNone(fail)
        return v, tv

    def centre(self, v):
        g = v.read._read
        i, j = self.CELL
        return (math.exp(0.5 * (float(g.x[j]) + float(g.x[j + 1]))), 0.5 * (float(g.T[i]) + float(g.T[i + 1])))

    def test_bad_grid_value_refuses_by_name(self):
        """Item 3 B4 (L1 (c), pre-existing defect): a served node with V ≤ 0 was a bare ValueError out of the load; it is
        the record's named refusal `read_unavailable` / `grid_values` through the real _assemblage_view."""
        z = dict(np.load(self.gd / "grid.npz"))
        z["V"] = z["V"].copy()
        z["V"][self.CELL] = -abs(z["V"][self.CELL])
        np.savez(self.gd / "grid.npz", **z)
        stamp = rv.stamp_of(self.files, self.root)
        block = (f"\nassemblage:\n  read: {{files: [{', '.join(self.files)}], stamp: {stamp}, "
                 f"grades: [field, band, frozen]}}\n")
        (self.mdir / f"{GRADE_REC}.yaml").write_text(self.src.replace("\nassemblage:\n", block, 1), encoding="utf-8")
        reg = self.mr.load(self.mdir, allow_development=True, only=[GRADE_REC])
        with mock.patch.object(sv, "REPO_ROOT", self.root):
            v, fail = sv._assemblage_view(_body(), _body().layers[1], GRADE_REC, 0.0, reg)
        self.assertEqual((v, fail[0], fail[1][1]), (None, "read_unavailable", "grid_values"))

    def test_identity_unplanted_reads_no_fallback(self):
        v, _ = self.view()
        d = v.props(*self.centre(v))
        self.assertNotIsInstance(d, st.Stop)
        self.assertNotEqual(d.get("grade"), "fallback")
        self.assertNotIn("fallback", v.grades)
        self.assertEqual(v.counts()["fallback_intervals"], [])

    def test_unserved_cell_reads_the_records_table_view(self):
        self.plant_status(3)
        v, tv = self.view()
        p, t = self.centre(v)
        with self.assertRaises(Exception) as c:                  # the read's own kind at the planted cell (the
            v.read._read.state(p, t)                            # loaded module's ReadRefusal, not L's class)
        self.assertEqual(type(c.exception).__name__, "ReadRefusal")
        self.assertEqual(c.exception.kind, "unserved")
        d = v.props(p, t)
        self.assertEqual((d["grade"], d["fallback_kind"]), ("fallback", "unserved"))
        ref = tv.state(p, t)
        self.assertEqual((d["rho"], d["dtdp"]), (float(ref[0]), float(ref[1])))
        self.assertEqual(v.grades.get("fallback"), 1)

    def test_extent_reads_the_records_table_view(self):
        v, tv = self.view()
        p = 120.0e9                                             # above the toy's T top (3000 K) and below the solidus
        self.assertEqual(v.melt_phi(p, 3500.0)[0], 0.0)         # (item 3 note 14: melted, it would be the liquid alone)
        d = v.props(p, 3500.0)
        self.assertEqual((d["grade"], d["fallback_kind"]), ("fallback", "extent"))
        self.assertEqual(d["rho"], float(tv.state(p, 3500.0)[0]))

    def test_no_fallback_source_keeps_the_refusal(self):
        self.plant_status(3)
        v, _ = self.view()
        v.fallback = None
        got = v.props(*self.centre(v))
        self.assertIsInstance(got, st.Stop)
        self.assertEqual((got.kind, got.record["kind"]), ("read_refusal", "unserved"))

    def test_other_kinds_keep_their_stop(self):
        for kind in sorted(rv.KINDS - rv.FALLBACK):
            with self.subTest(kind=kind):
                tab = _StubTable()
                v = rv.ReadView(_StubRead(kind), 0.0, "stub", fallback=lambda tab=tab: tab)
                got = v.props(1.0e9, 1500.0)
                self.assertIsInstance(got, st.Stop)
                self.assertEqual((got.kind, got.record["kind"], tab.calls), ("read_refusal", kind, 0))
        self.assertEqual(rv.FALLBACK, frozenset({"extent", "unserved"}))

    def test_mutant_serving_invalid_state_is_red(self):
        tab = _StubTable()
        with mock.patch.object(rv, "FALLBACK", rv.FALLBACK):     # identity copy
            v = rv.ReadView(_StubRead("invalid_state"), 0.0, "stub", fallback=lambda: tab)
            self.assertIsInstance(v.props(1.0e9, 1500.0), st.Stop)
        with mock.patch.object(rv, "FALLBACK", rv.FALLBACK | {"invalid_state"}):
            v = rv.ReadView(_StubRead("invalid_state"), 0.0, "stub", fallback=lambda: tab)
            self.assertEqual(v.props(1.0e9, 1500.0)["grade"], "fallback")

    def test_table_views_own_stop_passes_through(self):
        class _Refusing(_StubTable):
            def state(self, p, t, guess_rho=None):
                return st.Stop("material", {"why": "table refuses"})
        v = rv.ReadView(_StubRead("extent"), 0.0, "stub", fallback=_Refusing)
        got = v.props(1.0e9, 1500.0)
        self.assertEqual((got.kind, got.record), ("material", {"why": "table refuses"}))

    def test_intervals_come_from_accepted_steps_only(self):
        """Ed. 2 (64 HOLD on c2283ca9): a fallback read marks the accepted step whose P span holds it; a read outside
        every accepted step's span (a rejected trial) marks nothing; a step with no fallback read closes the run."""
        self.plant_status(3)
        v, _ = self.view()
        p, t = self.centre(v)
        y = lambda p_, t_: (0.0, p_, t_, t_, 0.0, 0.0)
        ok = (1.0e8, 500.0)
        v.props(p, t)                                            # a trial read, then a step that does not span it
        v.note_step((), 0.0, y(*ok), 0.5, y(ok[0] * 1.5, ok[1]))
        self.assertEqual(v.counts()["fallback_intervals"], [])
        v.props(p, t)
        v.note_step((), 0.5, y(ok[0] * 1.5, ok[1]), 1.0, y(p, t))   # spans the read: opens a run
        v.props(p * 1.01, t)
        v.note_step((), 1.0, y(p, t), 2.0, y(p * 1.01, t))       # extends it
        v.note_step((), 2.0, y(p * 1.01, t), 3.0, y(p * 1.02, t))   # no fallback read: closes it
        self.assertEqual(v.counts()["fallback_intervals"], [[ok[0] * 1.5, p * 1.01, {"unserved": 2}]])
        v.reset_pass()
        self.assertEqual(v.counts()["fallback_intervals"], [])

    def test_stage_read_off_the_nodes_is_marked(self):
        """The gap ed. 1 had: a fallback read at a stage point between two accepted nodes (neither node's (P, T)) is
        marked; ed. 1's (P, T)-key match (the mutant below) leaves it unmarked."""
        self.plant_status(3)
        v, _ = self.view()
        p, t = self.centre(v)
        y = lambda p_, t_: (0.0, p_, t_, t_, 0.0, 0.0)
        v.props(p, t)                                            # the stage read, inside the step, off both nodes
        v.note_step((), 0.0, y(p * 0.999, t - 0.1), 1.0, y(p * 1.001, t + 0.1))
        self.assertEqual(v.counts()["fallback_intervals"], [[p * 0.999, p * 1.001, {"unserved": 1}]])

        def keyed(self_, y0, y1):                                # ed. 1's rule: marked only at a node's own read
            hit = any(q == y1[1] for q, _ in self_._fb_pending)
            self_._fb_pending = []
            if not hit:
                self_._fb_open = None
        v.reset_pass()
        with mock.patch.object(rv.ReadView, "_note_fallback", keyed):
            v.props(p, t)
            v.note_step((), 0.0, y(p * 0.999, t - 0.1), 1.0, y(p * 1.001, t + 0.1))
        self.assertEqual(v.counts()["fallback_intervals"], [])     # the mutant misses it: the test sees the gap

    def test_read_after_the_last_accepted_step_is_marked(self):
        """64 HOLD on 59c54fc0: a fallback read after the pass's last accepted step (solve._inward's F end density,
        `views[layers[0].id].state(y[1], y[2], None)`) enters the answer; with_counts marks it at its own P. Mutant: no
        pass-end flush (59c54fc0) leaves no interval."""
        self.plant_status(3)
        v, _ = self.view()
        p, t = self.centre(v)
        far = (0.0, 1.0e8, 500.0, 500.0, 0.0, 0.0)
        v.note_step((), 0.0, far, 1.0, (0.0, 1.1e8, 500.0, 500.0, 0.0, 0.0))   # the last accepted step, far away
        self.assertIsInstance(v.state(p, t, None), tuple)                       # the end read: served by the fallback
        out = rv.with_counts(st.Stop("x", {}), {"mantle": v})
        self.assertEqual(out.state["fallback_intervals"], {GRADE_REC: [[p, p, {"unserved": 1}]]})
        v.reset_pass()
        with mock.patch.object(rv.ReadView, "end_pass", lambda self_: None):
            v.note_step((), 0.0, far, 1.0, (0.0, 1.1e8, 500.0, 500.0, 0.0, 0.0))
            v.state(p, t, None)
            out = rv.with_counts(st.Stop("x", {}), {"mantle": v})
        self.assertEqual(out.state["fallback_intervals"], {})                    # the mutant misses it

    def test_with_counts_names_the_record(self):
        self.plant_status(3)
        v, _ = self.view()
        p, t = self.centre(v)
        v.props(p, t)
        v.note_step((), 0.0, (0.0, 1.0e8, 500.0, 500.0, 0.0, 0.0), 1.0, (0.0, p, t, t, 0.0, 0.0))
        out = rv.with_counts(st.Stop("x", {}), {"mantle": v})
        self.assertEqual(out.state["fallback_intervals"], {GRADE_REC: [[1.0e8, p, {"unserved": 1}]]})


class LidFloorOnALightRead(B4Fallback):
    """Lid registration, post-freeze note 3 (55 H1 on 504b7db4): a lid colder than its record's first T row is read at that
    row through a light read too. The read itself names no table; the floor is that of the record's fallback table."""

    def lid_pass(self, v, t_s):
        """One pass of the 860 km rock on the records tables, its lid, declared 60 km thick, read through the light view `v`."""
        from solver import context
        from solver.tests import test_solver_lithosphere as tl
        opt = context.Options(sensitivity_dt=0.0, silicate_records=True)
        b = tl.body(tl.ColdTop.rock(t_s, {"id": "lithosphere", "role": "lid", "material": "silicate", "thermal": "conductive",
                                          "extent": {"depth_from_surface": {"value": 60.0, **tl.DECL}}}))
        vs = dict(sv._views(b, 8.62e5, sv.registry_for(b, opt), True))
        vs["lithosphere"] = v
        return sv.inward(b, vs, 8.62e5, opt, want_graze=False)

    def test_the_floor_is_the_records_and_the_table_is_built_once(self):
        from solver import lid
        v, _tv = self.view()
        built, real = [], v.fallback
        v.fallback = lambda: built.append(1) or real()
        self.assertEqual([lid.t_floor(v) for _ in range(3)], [200.0] * 3)
        self.assertEqual(len(built), 1)
        self.assertEqual(v.counts()["fallback_intervals"], [])           # looking the floor up is no read
        v2, _tv = self.view()
        v2.fallback = None
        self.assertIsNone(lid.t_floor(v2))

    def test_a_cold_lid_answers_with_its_note_and_is_refused_without_the_floor(self):
        from solver import lid
        v, tv = self.view()
        self.assertIsInstance(v.state(1.0e8, 100.0), st.Stop)            # the record itself still has nothing at 100 K
        for t_s in (100.0, 199.0):
            out = self.lid_pass(self.view()[0], t_s)
            self.assertIsInstance(out, sv.PassOut, out)
            (c,) = out.lids["lithosphere"]["cold_top"]
            self.assertEqual((c["t_floor_k"], c["t_top_k"]), (200.0, t_s))
            self.assertGreater(c["density_low_by_at_most"], 0.0)
        self.assertEqual(self.lid_pass(self.view()[0], 200.0).lids["lithosphere"]["cold_top"], ())
        f, y = lid._lid_rhs(v, 0.0, 100.0), (8.6e5, 1.0e8, 1400.0, 100.0, 0.0, 0.0)
        rho = 1.0 / (f(8.9e21, y)[0] * 4.0 * math.pi * y[0] ** 2)
        self.assertAlmostEqual(rho / v.state(1.0e8, 200.0)[0], 1.0, delta=1e-12)
        with mock.patch.object(lid, "_table_view", lambda view: None):   # the defect: no floor found through a light read
            self.assertIsInstance(self.lid_pass(self.view()[0], 100.0), st.Stop)


class ColumnOnALightRead(B4Fallback):
    """Lid registration, post-freeze note 5: a reference column on a light read puts back the view's whole per-pass state, and
    what it read below the record's own grade is stated under its own name (64's and 55's HOLDs of 12-23)."""
    for _n in [n for n in dir(B4Fallback) if n.startswith("test_")]:     # B4Fallback's own lines run once, there
        locals()[_n] = None
    del _n

    P_START = 5.0e9

    def column(self, v):
        from solver import reference_column as rc, rhs
        return rc.plain("mantle", v, 0.0, 1500.0, 5.972e24, rhs.PassOptions())

    def used(self):
        """A view in the middle of a pass: every counter and list holds something, and a run is open."""
        self.plant_status(3)
        v, _tv = self.view()
        p, t = self.centre(v)[0], self.centre(v)[1]
        v.props(p, t)
        y = (1.0, p, t, t, 0.0, 0.0)
        v.note_step((), 0.0, y, 1.0, (1.0, 1.01 * p, t, t, 0.0, 0.0))
        self.assertIsNotNone(v._fb_open)
        v._fb_pending.append((p, "kept"))
        v._lg_pending, v._la_pending = [(p, "lower")], [(p, "low_accuracy")]
        for name in ("lower_grade_intervals", "low_accuracy_intervals"):
            getattr(v, name).append([p, 2.0 * p, {"kept": 1}])
        v._lg_open, v._la_open = v.lower_grade_intervals[-1], v.low_accuracy_intervals[-1]
        v.read_retried, v.curve_end_steps, v.pins = {"kept": 1}, [("kept", p)], {}
        v.pinned_reads = v.pinned_continued = v.side_events_landed = 7
        return v

    def check_state(self, walk):
        import copy
        v = self.used()
        probe = types.SimpleNamespace()
        rv.ReadView.reset_pass(probe)                                    # not from pass_state: a mutant shortens that
        names = [n for n in vars(probe) if n != "hold"]                   # item 3 note 16: the hold is an object of its own
        before = {k: copy.deepcopy(getattr(v, k)) for k in names}
        hold, inside = v.hold, {k: copy.copy(x) for k, x in vars(v.hold).items()}
        walk(self.column(v))
        self.assertIs(v.hold, hold)
        self.assertEqual(vars(v.hold), inside)
        self.assertEqual({k: getattr(v, k) for k in names}, before)
        for open_, runs in (("_fb_open", "fallback_intervals"), ("_lg_open", "lower_grade_intervals"),
                            ("_la_open", "low_accuracy_intervals")):
            self.assertIs(getattr(v, open_), getattr(v, runs)[-1])        # an open run is still the list's own element

    def test_a_walk_leaves_the_views_state_as_it_was(self):
        for walk in (lambda c: c.start(self.P_START), lambda c: c.disclosed(self.P_START)):
            self.check_state(walk)
        real = rv.ReadView.pass_state()
        for name in ("_fb_pending", "fallback_intervals", "_lg_open", "_la_pending"):      # a name left out is seen
            with mock.patch.object(rv.ReadView, "pass_state", lambda *a, name=name: tuple(n for n in real if n != name)), \
                    self.assertRaises(AssertionError):
                self.check_state(lambda c: c.start(self.P_START))

    def test_pass_state_is_whatever_reset_pass_sets(self):
        class More(rv.ReadView):
            def reset_pass(self):
                super().reset_pass() if isinstance(self, rv.ReadView) else rv.ReadView.reset_pass(self)
                self.new_counter = 0
        self.assertIn("new_counter", More.pass_state())
        self.assertIn("_la_open", rv.ReadView.pass_state())

    def test_a_walk_changes_nothing_outside_the_named_state_but_caches(self):
        """64: a counter that somebody makes outside reset_pass is seen here."""
        import copy
        self.plant_status(3)
        v = self.view()[0]
        caches = {"_fallback_view", "_rise_rows", "_s1_plan"}
        mine = set(rv.ReadView.pass_state())
        plain = lambda: {k: copy.copy(x) if isinstance(x, (dict, list, set)) else x
                         for k, x in vars(v).items() if k not in mine | caches}
        c = self.column(v)
        before = plain()
        c.start(self.P_START), c.disclosed(self.P_START)
        after = plain()
        self.assertEqual(sorted(after), sorted(before))
        self.assertEqual([k for k in before if after[k] is not before[k] and after[k] != before[k]], [])

    def test_a_walk_that_stops_gives_no_counts(self):
        v, _tv = self.view()
        c, real = self.column(v), v.state
        with mock.patch.object(v, "state", lambda p, t, g=None: real(p, t, g) if p < 2.0e9 else st.Stop("planted", {})):
            got = c.disclosed(self.P_START)
        self.assertEqual(sorted(got), ["p", "p_start", "walk_stopped"])
        self.assertLess(got["p"], self.P_START)

    def test_the_columns_fallback_reads_are_stated_whatever_was_walked_before(self):
        self.plant_status(3)                                             # the 1500 K column passes this cell
        v, _tv = self.view()
        first, again = self.column(v), self.column(v)
        want = first.disclosed(self.P_START)
        self.assertTrue(want["fallback_intervals"], want)
        self.assertTrue(all(b <= self.P_START * (1.0 + 1e-9) for _a, b, _n in want["fallback_intervals"]))
        inside = first.disclosed(5.0e8)["fallback_intervals"]              # a layer's start inside the cell
        self.assertAlmostEqual(inside[-1][1] / 5.0e8, 1.0, delta=1e-9)     # the walk ends there, not a step deeper
        self.assertGreater(want["fallback_intervals"][-1][1], 8.0e8)
        path, checks = list(first.path), list(first.checks)
        first.disclosed(self.P_START)
        self.assertEqual((first.path, first.checks, first.full_runs, first.restarts), (path, checks, 0, 0))
        for p in (1.0e9, 7.0e9, self.P_START):                           # restarts and longer runs first
            again.start(p)
        self.assertEqual(again.disclosed(self.P_START), want)
        self.assertEqual(again.disclosed(self.P_START), want)
        self.assertEqual(v.counts()["fallback_intervals"], [])

    def test_the_answer_carries_them_and_no_step_is_marked_for_them(self):
        """The 860 km rock, its lid on the light view: solved, the note holds the column's counts by the lid's id."""
        from solver import context
        from solver.tests import test_solver_lithosphere as tl
        self.plant_status(3)
        opt = context.Options(sensitivity_dt=0.0)                         # the mantle on the legacy read: this is about the lid's
        b, real, light = tl.body(tl.ColdTop.rock(250.0, potential_temperature=1500.0)), sv._views, self.view()[0]

        def views(*a, **k):
            got = real(*a, **k)
            return {**got, "lithosphere": light} if isinstance(got, dict) else got
        with mock.patch.object(sv, "_views", views):
            a = sv.solve(b, opt)[0]
        self.assertEqual(type(a).__name__, "Answer", getattr(a, "text", ""))
        f = next(n for n in a.notes if n.kind == "read_counts").fields
        self.assertEqual(list(f["columns"]), ["lithosphere"])
        lid_ = next(b_ for b_ in a.boundaries if b_.name == "mantle/lithosphere")
        ranges = f["columns"]["lithosphere"]["fallback_intervals"]
        self.assertTrue(ranges and 2.0e7 < ranges[0][0] < 5.0e7, ranges)
        self.assertLessEqual(ranges[-1][1], lid_.p * (1.0 + 1e-9))
        self.assertNotEqual(f["columns"]["lithosphere"]["grades"], f["grades"])


class _OkRead:
    """A read serving one fixed state everywhere (B4k's ρ sites)."""
    folds = []
    T = (1000.0, 3000.0)
    x = (math.log(1.0e9), math.log(1.0e13))

    def state(self, p, t, field=None, pin=None):
        return {"rho": 4100.0 + 1.0e-9 * p, "dtdp": 1.5e-8, "c_p": 1200.0, "alpha": 2e-5, "K_T": 2e11,
                "field": "f", "grade": "field"}

    def events(self, t_index=2):
        return ()


class _StubHandOver:
    material_id = "stub_handover"

    def rho(self, p):
        return 5200.0 + 1.0e-9 * p

    def thermal(self, p, t):
        return (2.0e-8, 1250.0, None), None


class B4kDensityFactor(unittest.TestCase):
    """Item 3 B4k (light-grid plan note 3 §1): ReadView's `density_factor`. The site list (grep at the code commit): ρ
    leaves the view only through `props` (state, density and served_state read it; every branch returns through it:
    plain, fallback, hand-over alone, fade). A ReadView appends no note with an absolute ρ scale, and no module reads its
    ρ past props (coexist.side_rho reads an AssemblageView only). `_rise_check` compares the k = 1 fade's ρ along P, a
    sign test k does not change: left unscaled. One site, so one mutant; plus the fresh-view cache line and its mutant."""

    PD = 1.0e11

    def views(self, read, k, fallback=None):
        mk = lambda k_: rv.ReadView(read, 0.0, "r_x", handover=_StubHandOver(), p_dataset=self.PD, fallback=fallback,
                                    density_factor=k_)
        return mk(1.0), mk(k)

    def branches(self, k=1.03):
        out = {}
        v1, vk = self.views(_OkRead(), k)
        for name, p in (("plain", 2.0e10), ("fade", 1.2e11), ("handover", 1.6e11)):
            out[name] = (v1.props(p, 2000.0), vk.props(p, 2000.0))
        v1, vk = self.views(_StubRead("unserved"), k, fallback=_StubTable)
        out["fallback"] = (v1.props(2.0e10, 2000.0), vk.props(2.0e10, 2000.0))
        return out

    def test_every_branch_scales_rho_by_k_and_not_dtdp(self):
        for name, (a, b) in self.branches().items():
            with self.subTest(branch=name):
                self.assertEqual(b["rho"], 1.03 * a["rho"])
                self.assertEqual({k: v for k, v in b.items() if k != "rho"}, {k: v for k, v in a.items() if k != "rho"})
        v1, vk = self.views(_OkRead(), 1.03)
        self.assertEqual(vk.state(2.0e10, 2000.0)[0], 1.03 * v1.state(2.0e10, 2000.0)[0])
        self.assertEqual(vk.density(2.0e10, 2000.0), 1.03 * v1.density(2.0e10, 2000.0))
        self.assertEqual(vk.state(2.0e10, 2000.0)[1], v1.state(2.0e10, 2000.0)[1])

    def test_k1_is_identical_to_no_field(self):
        v0 = rv.ReadView(_OkRead(), 0.0, "r_x", handover=_StubHandOver(), p_dataset=self.PD)
        v1, _ = self.views(_OkRead(), 1.0)
        for p in (2.0e10, 1.2e11, 1.6e11):
            self.assertEqual(v0.props(p, 2000.0), v1.props(p, 2000.0))

    def test_mutant_unscaled_props_is_red(self):
        with mock.patch.object(rv.ReadView, "props", rv.ReadView._props):
            got = self.branches()
        self.assertTrue(all(b["rho"] == a["rho"] for a, b in got.values()))   # the mutant hands out k = 1 ρ: the
                                                                              # first test's equality fails under it

    def test_fresh_carries_no_cache_and_its_own_k(self):
        _, v = self.views(_OkRead(), 1.0)
        v._s1_plan = ("cached",)
        v.props(2.0e10, 2000.0)
        v.pins["c"] = "f"
        f = v.fresh(1.05)
        self.assertEqual((f.density_factor, getattr(f, "_s1_plan", None), f.pins, f.grades), (1.05, None, {}, {}))
        v.pins.clear()
        self.assertEqual(f.props(2.0e10, 2000.0)["rho"], 1.05 * v.props(2.0e10, 2000.0)["rho"])
        import copy

        def shallow(self_, density_factor=1.0):                  # the mutant: a shallow copy keeps the parent's cache
            c = copy.copy(self_)
            c.density_factor = density_factor
            return c
        with mock.patch.object(rv.ReadView, "fresh", shallow):
            self.assertEqual(getattr(v.fresh(1.05), "_s1_plan", None), ("cached",))

    def test_solve_id_moves_with_k_only_off_1(self):
        v0 = rv.ReadView(_OkRead(), 0.0, "r_x")
        ids = [sv._material_bytes({"mantle": rv.ReadView(_OkRead(), 0.0, "r_x", density_factor=k)}) for k in (1.0, 1.02)]
        self.assertEqual(ids[0], sv._material_bytes({"mantle": v0}))
        self.assertNotEqual(ids[0], ids[1])


class B4LowAccuracy(B4Fallback):
    """Item 3 B4, note 2 §7 (directing 12-21): a served read inside a zone the record's read block declares is marked in
    low_accuracy_intervals by the same accepted-step span rule, and its value is unchanged. Through the real record
    route (schema, solve._assemblage_view); no zone list leaves nothing."""

    def zoned(self, lo=1.0, hi=1.0, why="block 6 rows"):
        v0, _ = self.view()
        p, t = self.centre(v0)
        z = f", low_accuracy_zones: [{{p: [{p * lo / 1.01!r}, {p * hi * 1.01!r}], t: [{t - 1!r}, {t + 1!r}], why: {why}}}]"
        v, _ = self.view(z)
        return v0, v, p, t

    @staticmethod
    def y(p, t):
        return (0.0, p, t, t, 0.0, 0.0)

    def test_zone_read_is_marked_and_value_unchanged(self):
        v0, v, p, t = self.zoned()
        self.assertEqual(v.props(p, t), v0.props(p, t))
        v.note_step((), 0.0, self.y(p * 0.999, t), 1.0, self.y(p * 1.001, t))
        self.assertEqual(v.counts()["low_accuracy_intervals"], [[p * 0.999, p * 1.001, {"low_accuracy": 1}]])
        self.assertEqual(v.counts()["fallback_intervals"], [])

    def test_read_outside_the_zone_is_not_marked(self):
        _, v, p, t = self.zoned()
        v.props(p, t + 50.0)                                    # outside the zone's T box
        v.note_step((), 0.0, self.y(p * 0.999, t + 50.0), 1.0, self.y(p * 1.001, t + 50.0))
        self.assertEqual(v.counts()["low_accuracy_intervals"], [])

    def test_no_zone_list_marks_nothing(self):
        v, _ = self.view()
        p, t = self.centre(v)
        v.props(p, t)
        v.note_step((), 0.0, self.y(p * 0.999, t), 1.0, self.y(p * 1.001, t))
        self.assertEqual((v.low_accuracy, v.counts()["low_accuracy_intervals"]), ((), []))

    def test_mutant_ignoring_the_zone_list_is_red(self):
        _, v, p, t = self.zoned()
        with mock.patch.object(rv.ReadView, "_low_accuracy", lambda self_, p_, t_: None):
            v.props(p, t)
            v.note_step((), 0.0, self.y(p * 0.999, t), 1.0, self.y(p * 1.001, t))
        self.assertEqual(v.counts()["low_accuracy_intervals"], [])   # the mutant misses the mark this test asserts above

    def test_with_counts_and_schema_need_why(self):
        _, v, p, t = self.zoned()
        v.props(p, t)
        v.note_step((), 0.0, self.y(1.0e8, t), 1.0, self.y(p, t))
        out = rv.with_counts(st.Stop("x", {}), {"mantle": v})
        self.assertEqual(out.state["low_accuracy_intervals"], {GRADE_REC: [[1.0e8, p, {"low_accuracy": 1}]]})
        stamp = rv.stamp_of(self.files, self.root)
        block = (f"\nassemblage:\n  read: {{files: [{', '.join(self.files)}], stamp: {stamp}, "
                 f"grades: [field, band, frozen], low_accuracy_zones: [{{p: [0, 1.0e8], t: [2090, 3000]}}]}}\n")
        (self.mdir / f"{GRADE_REC}.yaml").write_text(self.src.replace("\nassemblage:\n", block, 1), encoding="utf-8")
        reg = self.mr.load(self.mdir, allow_development=True, only=[GRADE_REC])
        self.assertNotIsInstance(reg, self.mr.Registry)          # a zone with no `why` refuses at load


# ── item 3 post-freeze note 4 §2–§3: K's lower grade on the read (contract lg-grid-2) ─────────────────────────────
def _held_grid(lower=None, cell=(3, 4)):
    """The toy grid with the cell's (T+1, ·) corners held (status 5, ea's arrays) and the rest ok, under frozen_fill
    «held»: the cell reads «frozen»"""
    x, T, key, status, s, V = _grid_arrays()
    status = status.copy()
    i, j = cell
    status[i + 1, j] = status[i + 1, j + 1] = L.HELD
    one = np.ones_like(s)
    return L.GridRead(x, T, key, status, s, V, band_mode="bilin-sall", labels={0: "lo", 1: "hi"}, field_check=9,
                      frozen_fill="held", node_dtdp=1.0e-8 * one,
                      node_props={"c_p": 1000.0 * one, "alpha": 3.0e-5 * one, "K_T": 1.0e11 * one},
                      node_eq={"eq_dtdp": 1.0e-8 * one, "eq_c_p": 1000.0 * one, "eq_alpha": 3.0e-5 * one,
                               "eq_K_T": 1.0e11 * one}, lower_grade=lower)


class N4LowerGrid(unittest.TestCase):
    """Note 4 §3 on GridRead: precedence frozen > lower > band > field; the mark is independent of the count key"""
    CELL = (3, 1)                                           # a field cell of the toy (key 0 on both P columns)

    def at(self, g, cell):
        i, j = cell
        return math.exp(0.5 * (float(g.x[j]) + float(g.x[j + 1]))), 0.5 * (float(g.T[i]) + float(g.T[i + 1]))

    def lower(self, at=None, code=1):
        x, T, key, status, s, V = _grid_arrays()
        lg = np.zeros_like(status, dtype=np.int8)
        if at is not None:
            lg[at] = code
        return lg

    def test_marked_corner_reads_lower_with_unchanged_values(self):
        g0, g1 = _grid(field_check=9, frozen_fill="held"), _grid(field_check=9, frozen_fill="held", lower_grade=self.lower((3, 2)))
        p, t = self.at(g0, self.CELL)
        d0, d1 = g0.state(p, t), g1.state(p, t)
        self.assertEqual(d0["grade"], "field")
        self.assertEqual((d1["grade"], d1["field"], d1["grade_base"], d1["field_base"], d1["lower_grade"]),
                         ("lower", L.LOWER_FIELD, "field", d0["field"], True))
        self.assertEqual({k: d1[k] for k in d0 if k not in ("grade", "field")}, {k: d0[k] for k in d0 if k not in ("grade", "field")})
        self.assertEqual((g1.counts["field"], g1.counts["lower"]), (0, 1))

    def test_code_2_corner_marks_as_1(self):
        g = _grid(field_check=9, frozen_fill="held", lower_grade=self.lower((4, 1), code=2))
        p, t = self.at(g, self.CELL)
        self.assertEqual((g.state(p, t)["grade"], g.state(p, t)["lower_grade"]), ("lower", True))

    def test_band_cell_reads_lower(self):
        g0 = _grid(field_check=9, frozen_fill="held")
        cell = next((i, j) for i in range(7) for j in range(8)
                    if g0.state(*self.at(g0, (i, j)))["grade"] == "band")
        g = _grid(field_check=9, frozen_fill="held", lower_grade=self.lower(cell))
        d = g.state(*self.at(g, cell))
        self.assertEqual((d["grade"], d["grade_base"], g.counts["band"], g.counts["lower"]), ("lower", "band", 0, 1))

    def test_zeroed_mark_reads_field_unmarked(self):
        g = _grid(field_check=9, frozen_fill="held", lower_grade=self.lower())
        d = g.state(*self.at(g, self.CELL))
        self.assertEqual((d["grade"], "lower_grade" in d, g.counts.get("lower", 0)), ("field", False, 0))

    def test_mark_off_the_cell_reads_field(self):
        g = _grid(field_check=9, frozen_fill="held", lower_grade=self.lower((6, 7)))
        self.assertEqual(g.state(*self.at(g, self.CELL))["grade"], "field")

    def test_mixed_cell_counts_frozen_and_is_marked(self):
        cell = (3, 4)
        g0, g1 = _held_grid(cell=cell), _held_grid(lower=self.lower((3, 4)), cell=cell)
        p, t = self.at(g0, cell)
        d0, d1 = g0.state(p, t), g1.state(p, t)
        self.assertEqual((d0["grade"], "lower_grade" in d0), ("frozen", False))
        self.assertEqual((d1["grade"], d1["lower_grade"], d1["field"]), ("frozen", True, d0["field"]))
        self.assertEqual((g1.counts["frozen"], g1.counts.get("lower", 0)), (1, 0))

    def test_mutant_dropping_the_mark_is_red(self):
        g = _grid(field_check=9, frozen_fill="held", lower_grade=self.lower((3, 2)))
        with mock.patch.object(L.GridRead, "state", lambda self_, p, t, *a, **k: self_._state(p, t, *a, **k)):
            d = g.state(*self.at(g, self.CELL))
        self.assertEqual(d["grade"], "field")                # the mutant serves «field», which the first test refutes


class N4LowerRoute(B4Fallback):
    """Note 4 §2–§3 through the real record route (copied shipped default_bse, solve._assemblage_view): a K-graded corner
    reads «lower», counted under that key, checked against the record's declared grades by its own grade, and marked in
    lower_grade_intervals by the fallback rule; an lg-grid-1 grid is refused by type"""

    def plant_lower(self, at, code=1):
        z = dict(np.load(self.gd / "grid.npz"))
        lg = np.zeros_like(z["status"], dtype=np.int8)
        lg[at] = code
        z["lower_grade"] = lg
        np.savez(self.gd / "grid.npz", **z)

    @staticmethod
    def y(p, t):
        return (0.0, p, t, t, 0.0, 0.0)

    def test_marked_read_counted_lower_and_marked(self):
        v0, _ = self.view()
        p, t = self.centre(v0)
        d0 = v0.props(p, t)
        self.plant_lower(self.CELL)
        v, _ = self.view()
        d = v.props(p, t)
        self.assertEqual((d["grade"], d["rho"], d["dtdp"]), ("lower", d0["rho"], d0["dtdp"]))
        v.note_step((), 0.0, self.y(p * 0.999, t), 1.0, self.y(p * 1.001, t))
        self.assertEqual(v.counts()["lower_grade_intervals"], [[p * 0.999, p * 1.001, {"lower": 1}]])
        self.assertEqual((v.grades.get("lower"), v.grades.get(d0["grade"], 0)), (1, 0))
        out = rv.with_counts(st.Stop("x", {}), {"mantle": v})
        self.assertEqual(out.state["lower_grade_intervals"], {GRADE_REC: [[p * 0.999, p * 1.001, {"lower": 1}]]})

    def test_pass_end_flush_marks_a_pending_read(self):
        self.plant_lower(self.CELL)
        v, _ = self.view()
        p, t = self.centre(v)
        v.props(p, t)
        v.end_pass()
        self.assertEqual(v.counts()["lower_grade_intervals"], [[p, p, {"lower": 1}]])

    def test_undeclared_base_grade_still_refuses(self):
        self.plant_lower(self.CELL)
        v, _ = self.view()
        p, t = self.centre(v)
        v.record["assemblage"]["read"]["grades"] = ["band", "frozen"]     # the read's own grade (field) undeclared
        d = v.props(p, t)
        self.assertIsInstance(d, st.Stop)
        self.assertEqual((d.kind, d.record["kind"]), ("read_refusal", "grade_undeclared"))

    def test_unmarked_grid_marks_nothing(self):
        v, _ = self.view()
        p, t = self.centre(v)
        self.assertNotEqual(v.props(p, t)["grade"], "lower")
        v.note_step((), 0.0, self.y(p * 0.999, t), 1.0, self.y(p * 1.001, t))
        v.end_pass()
        self.assertEqual(v.counts()["lower_grade_intervals"], [])

    def test_mutant_read_dropping_the_mark_is_red(self):
        self.plant_lower(self.CELL)
        v, _ = self.view()
        p, t = self.centre(v)
        gr = type(v.read._read)                              # the record's loader module (a copy under the test root)
        with mock.patch.object(gr, "state", lambda self_, p_, t_, *a, **k: self_._state(p_, t_, *a, **k)):
            self.assertNotEqual(v.props(p, t)["grade"], "lower")
        v.note_step((), 0.0, self.y(p * 0.999, t), 1.0, self.y(p * 1.001, t))
        self.assertEqual(v.counts()["lower_grade_intervals"], [])   # the mutant misses what the first test asserts

    def test_lg_grid_1_is_refused_by_type(self):
        (self.gd / "grid.json").write_text(json.dumps({"contract": "lg-grid-1", "keys": [{"label": "lo"}, {"label": "hi"}]}))
        with self.assertRaises(rv.ReadUnavailable) as c:
            self.load()
        self.assertEqual((c.exception.reason, c.exception.detail), ("grid_contract", "contract lg-grid-1: K grade not carried"))
        (self.gd / "grid.json").write_text(json.dumps({"contract": "lg-grid-2", "keys": [{"label": "lo"}, {"label": "hi"}]}))
        self.assertIsNotNone(self.load())

    def test_lower_read_is_declared_by_its_base_grade(self):
        """64 H1 on 4187812ee: a «lower» read is checked by grade_base, so a band-based lower read under a declaration
        without band refuses, and a field-based one under [field, frozen] is served and counted «lower» (the real
        view's _grade on hand-made read dicts; the toy grid has no band cell on this route)"""
        v, _ = self.view()
        v.record["assemblage"]["read"]["grades"] = ["field", "frozen"]
        with self.assertRaises(rv.ReadRefusal) as c:
            v._grade({"grade": "lower", "grade_base": "band", "field": L.LOWER_FIELD})
        self.assertEqual(c.exception.kind, "grade_undeclared")
        n = v.grades.get("lower", 0)
        v._grade({"grade": "lower", "grade_base": "field", "field": L.LOWER_FIELD})
        self.assertEqual(v.grades.get("lower", 0), n + 1)

    def test_lower_read_is_pinned_by_its_base_field(self):
        """64 H2 on 4187812ee: inside a pin window a marked read whose base field is the jump's old field is re-read
        pinned, although its own field reads «lower:…»; a read on another field is left alone (the real view's _pinned
        with a hand-set pin and pinned_state stubbed: the toy route sets no T-jump pin)"""
        v, _ = self.view()
        v.pins = {"c": ("F_old", "F_new", 1.0e9, 0.1e9, True, "z")}
        marked = {"grade": "lower", "grade_base": "field", "field": L.LOWER_FIELD, "field_base": "F_old"}
        other = {"grade": "lower", "grade_base": "field", "field": L.LOWER_FIELD, "field_base": "F_other"}
        with mock.patch.object(v, "pinned_state", return_value="PINNED") as ps:
            self.assertEqual(v._pinned(1.1e9, 1500.0, marked), "PINNED")
            self.assertIs(v._pinned(1.1e9, 1500.0, other), other)
        self.assertEqual(ps.call_args.args[2], "F_new")


class N4ContractL1(unittest.TestCase):
    """Note 4 §2 on the engine copy (light_contract.lower_rule; the artifacts copy is lg_contract 8ef34f92): planted
    breaks each name L1; the identity passes"""

    def base(self):
        x, T, key, status, s, V = _grid_arrays()
        status = status.copy()
        status[0:2, 2] = 5
        src = np.full(status.shape, -1, dtype=np.int16)
        src[0:2, 2] = 3
        lg = np.zeros(status.shape, dtype=np.int8)
        lg[3, 2] = 1
        lg[0:2, 2] = 2
        A = {"lnP": x, "T": T, "status": status, "held_src_iT": src, "lower_grade": lg}
        cells = sorted([float(math.exp(x[ip])), float(T[it])] for it, ip in zip(*np.nonzero(lg)))
        return A, {"contract": "lg-grid-2", "lower_grade": {"count": len(cells), "cells": cells}}

    def rules(self, A, j):
        bad = []
        light_contract.lower_rule(A, j, lambda r, m: bad.append((r, m)))
        return bad

    def test_contract_names(self):
        self.assertEqual((light_contract.CONTRACT, light_contract.CONTRACTS), ("lg-grid-2", ("lg-grid-1", "lg-grid-2")))

    def test_identity_passes(self):
        self.assertEqual(self.rules(*self.base()), [])

    def test_plants(self):
        def plant(f):
            A, j = self.base()
            A = {k: (v.copy() if hasattr(v, "copy") else v) for k, v in A.items()}
            f(A, j)
            return [r for r, _ in self.rules(A, j)]
        self.assertEqual(plant(lambda A, j: A.pop("lower_grade")), ["L1"])
        self.assertIn("L1", plant(lambda A, j: A["lower_grade"].__setitem__((5, 5), 1) or A["status"].__setitem__((5, 5), 3)))
        self.assertIn("L1", plant(lambda A, j: A["held_src_iT"].__setitem__((0, 2), 6)))          # source not a 1
        self.assertIn("L1", plant(lambda A, j: A["lower_grade"].__setitem__((6, 6), 3)))          # code outside {0, 1, 2}
        self.assertIn("L1", plant(lambda A, j: j["lower_grade"]["cells"].pop()))
        self.assertIn("L1", plant(lambda A, j: j["lower_grade"].__setitem__("count", 9)))


# ── item 3 note 14: the shipped melt rule on the light read ─────────────────────────────────────────────────────
VAR = "peridotitic"


def _lm():
    from solver import legacy_materials
    return legacy_materials


def _t_phi(p, phi):
    """The T at which the table view's φ is `phi` at P (φ is linear between the two curves)."""
    sol, liq = _lm().eos.silicate_solidus(p, VAR), _lm().eos.silicate_liquidus(p, VAR)
    return sol + phi * (liq - sol)


class N14Melt(B4Fallback):
    """T1, T2's liquid-alone point, T3 (planted fault), T4 and T6 at points, on the record route with the toy grid; the
    hot body itself needs the production grids and runs outside the gate (note 14 §4)."""
    for _n in [n for n in dir(B4Fallback) if n.startswith("test_")]:     # B4Fallback's own lines run once, there
        locals()[_n] = None
    del _n

    P = 2.0e9

    def solid(self, v, p, t):
        return v.read._read.state(p, t)

    def by_hand(self, v, p, t, k=1.0):
        d = self.solid(v, p, t)
        rho, g, _ = _lm().silicate_melt_mix(p, t, VAR, d["rho"], d["dtdp"], d["c_p"])
        return k * rho, g

    def check_mix(self, props=None):
        v, tv = self.view()
        with mock.patch.object(rv.ReadView, "props", props or rv.ReadView.props):
            for phi in (0.05, 0.4, 0.95):
                t = _t_phi(self.P, phi)
                d = v.props(self.P, t)
                self.assertEqual((d["rho"], d["dtdp"]), self.by_hand(v, self.P, t))
                self.assertAlmostEqual(d["phi"], phi, 9)
            self.assertEqual(v.grades["melt"], 3)
            w = v.fresh(1.02)                                     # T6: k on the ρ that holds the melt
            d = w.props(self.P, t)
            self.assertEqual((d["rho"], d["dtdp"]), self.by_hand(v, self.P, t, 1.02))

    def test_no_melt_is_the_reads_solid_bit_for_bit(self):
        v, _ = self.view()
        n = 0
        for p, t in _centres(v.read._read):
            if v.melt_phi(p, t)[0] > 0.0:
                continue
            d, s = v.props(p, t), self.solid(v, p, t)
            self.assertEqual((d["rho"], d["dtdp"], d["c_p"]), (s["rho"], s["dtdp"], s["c_p"]))
            n += 1
        self.assertGreater(n, 20)
        self.assertFalse({"melt", "liquid"} & set(v.grades))

    def test_partial_melt_is_the_table_views_functions_on_the_reads_solid(self):
        self.check_mix()

    def test_planted_fault_a_read_that_drops_its_melt_is_red(self):
        """T3 and the double mix: φ forced to 0, and the mix applied to its own result."""
        self.check_mix(variant(rv.ReadView.props))
        for old, new in (("d = self._melted(p, t)", "d = self._props(p, t)"),
                         ("d = self._melted(p, t)", "d = self._melted(p, t)\n    d = {**d, 'rho': 1.0 / ((1.0 - d['phi']) / "
                          "d['rho'] + d['phi'] / 2900.0)}")):
            with self.assertRaises((AssertionError, KeyError)):
                self.check_mix(variant(rv.ReadView.props, old, new))

    def test_mutant_k_before_the_mix_is_red(self):
        """§3.2's order: k on the solid's ρ, the melt mixed in after it."""
        solid = rv.ReadView._props

        def k_first(view, p, t):
            with mock.patch.object(rv.ReadView, "_props",
                                   lambda s, *a: {**solid(s, *a), "rho": s.density_factor * solid(s, *a)["rho"]}):
                return view._melted(p, t)
        with self.assertRaises(AssertionError):
            self.check_mix(k_first)

    def check_clamp(self, phi=None, melted=None):
        v, tv = self.view()
        with mock.patch.object(rv.ReadView, "melt_phi", phi or rv.ReadView.melt_phi), \
                mock.patch.object(rv.ReadView, "_melted", melted or rv.ReadView._melted):
            for p_stop, p in ((0.0, 0.0), (0.0, -1.0e6), (5.0e7, 1.0e6), (5.0e7, 0.0)):
                v.p_stop = tv.p_stop = p_stop
                d, ref = v.props(p, 2150.0), tv.state(p, 2150.0)
                self.assertNotIsInstance(d, st.Stop)
                self.assertEqual((d["grade"], d["rho"], d["dtdp"]), ("liquid", ref[0], ref[1]), (p_stop, p))

    def test_the_melt_terms_read_the_table_views_clamped_pressure(self):
        self.check_clamp(variant(rv.ReadView.melt_phi), variant(rv.ReadView._melted))
        clamp = "pe = max(p, self.p_stop) if p > 0.0 else max(1.0e5, self.p_stop)"
        for phi, melted in ((variant(rv.ReadView.melt_phi, "lm.silicate_melt_phi(pe,", "lm.silicate_melt_phi(p,"), None),
                            (variant(rv.ReadView.melt_phi, clamp, "pe = p"), None),
                            (None, variant(rv.ReadView._melted, "lm.silicate_melt_mix(pe,", "lm.silicate_melt_mix(p,"))):
            with self.assertRaises((AssertionError, KeyError, ValueError, ZeroDivisionError, _lm().eos.PhaseGap)):
                self.check_clamp(phi, melted)

    def check_gap(self, melted=None):
        v, tv = self.view()
        gap = mock.Mock(side_effect=_lm().eos.PhaseGap("silicate", 5.0e7, "planted"))
        with mock.patch.object(_lm(), "silicate_melt_mix", gap), \
                mock.patch.object(rv.ReadView, "_melted", melted or rv.ReadView._melted):
            for p, t in ((5.0e7, 2150.0), (self.P, _t_phi(self.P, 0.5))):
                d, ref = v.props(p, t), tv.state(p, t)
                self.assertIsInstance(ref, st.Stop)
                self.assertIsInstance(d, st.Stop)
                self.assertEqual((d.kind, d.record.refusal, d.record.why), (ref.kind, ref.record.refusal, ref.record.why))
                self.assertIn("planted", d.record.why)

    def test_the_liquids_own_refusal_is_the_table_views(self):
        self.check_gap(variant(rv.ReadView._melted))
        with self.assertRaises(_lm().eos.PhaseGap):
            self.check_gap(variant(rv.ReadView._melted, "except lm.eos.PhaseGap as e:", "except ZeroDivisionError as e:"))

    def check_hand_on(self, inward):
        """Earth's crust, lid and mantle on one light read, the lid pass and the segment planted: the mantle's segment
        gets the monitor that walked the lid's reference column, reading T, y[3]."""
        from solver import events as ev
        from solver import from_v1
        b = from_v1.load_v1("engine/bodies/earth.yaml", silicate_records=True)
        b = b[0] if isinstance(b, tuple) else b
        v, _ = self.view()
        made, seen, Reached = [], [], type("Reached", (Exception,), {})

        def lid_pass(*a, monitor, **k):
            made.append(monitor())
            return types.SimpleNamespace(m=0.9 * a[1], y=(0.9 * a[2], 1.0e9, 1600.0, 1600.0, 0.0, 0.0), path=(),
                                         events=(), graze=None, moho=(a[1], (a[2], 0.0, 1600.0, 1600.0, 0.0, 0.0)),
                                         upper_path=(), upper_events=(), band_grazes=(), counters={},
                                         discarded=None, ended=None, monitor=made[-1], capped=False, curve_accepted=0,
                                         base=None, below=None, cold_top=())

        def segment(view, M, m, y, end, rs, opt, mon=None, *a):
            seen.append((view, mon))
            raise Reached
        with mock.patch.object(sv.lid, "lid_pass", lid_pass), mock.patch.object(sv, "_segment", segment), \
                self.assertRaises(Reached):
            inward(b, {l.id: v for l in b.layers}, b.closure.lo, context.Options(silicate_records=True))
        (view, mon), = seen
        self.assertIs(view, v)
        self.assertIsInstance(made[0], ev.GrazeMonitor)
        self.assertIs(mon, made[0])
        self.assertEqual(mon.t_index, 3)

    def test_the_mantle_continues_the_lids_graze_monitor(self):
        self.check_hand_on(variant(sv._inward))
        with self.assertRaises(AssertionError):
            self.check_hand_on(variant(sv._inward, "graze_mon = lid_mon\n", "pass\n"))

    def check_liquid(self, melted=None):
        v, tv = self.view()
        p, t = 5.0e7, 2150.0
        with mock.patch.object(rv.ReadView, "_melted", melted or rv.ReadView._melted), \
                mock.patch.object(rv.ReadView, "_props", side_effect=AssertionError("the grid was called")):
            d = v.props(p, t)
        ref = tv.state(p, t)
        self.assertEqual((d["rho"], d["dtdp"]), (ref[0], ref[1]))
        self.assertEqual((d["grade"], v.grades), ("liquid", {"liquid": 1}))
        t = _lm().eos.silicate_liquidus(p, VAR) - 0.01           # just below φ = 1 the grid is called and mixed
        with mock.patch.object(rv.ReadView, "_props", autospec=True, side_effect=rv.ReadView._props) as m:
            d = v.props(p, t)
        self.assertEqual(m.call_count, 1)
        self.assertEqual((d["rho"], d["dtdp"]), self.by_hand(v, p, t))

    def test_liquid_alone_never_reads_the_grid(self):
        self.check_liquid()
        self.check_liquid(variant(rv.ReadView._melted))
        with self.assertRaises(AssertionError):
            self.check_liquid(variant(rv.ReadView._melted, "if phi < 1.0:", "if True:"))

    def check_fallback(self, melted=None):
        self.plant_status(3)
        v, tv = self.view()
        p, t = self.centre(v)[0], 1800.0
        self.assertTrue(0.0 < v.melt_phi(p, t)[0] < 1.0)
        with mock.patch.object(rv.ReadView, "_melted", melted or rv.ReadView._melted):
            d = v.props(p, t)
        self.assertNotIsInstance(d, st.Stop)
        ref = tv.state(p, t)
        self.assertEqual((d["grade"], d["rho"], d["dtdp"]), ("fallback", float(ref[0]), float(ref[1])))
        self.assertNotIn("melt", v.grades)

    def test_a_fallback_answer_is_not_mixed_again(self):
        self.check_fallback()

    def test_mutant_mixing_a_fallback_is_red(self):
        with self.assertRaises((AssertionError, KeyError)):
            self.check_fallback(variant(rv.ReadView._melted, ' or solid.get("grade") in ("fallback", "delegated")', ""))

    def test_the_adopted_read_attaches_no_delegate(self):
        v, _ = self.view()
        self.assertEqual(type(v.read._read).__name__, "GridRead")
        self.assertEqual(L.ADOPTED["frozen_fill"], "held")
        self.assertNotIn("with_delegate", inspect.getsource(L.load_read) + inspect.getsource(sv._assemblage_view))

    def test_a_read_without_a_melt_variant_is_refused_at_load(self):
        self.src = self.src.replace("  melt_variant: peridotitic\n", "", 1)
        real = self.mr.load
        rec = real(self.mdir, allow_development=True, only=[GRADE_REC]).get(GRADE_REC)
        asm = {k: x for k, x in dict(rec["assemblage"]).items() if k != "melt_variant"}
        asm["read"] = {"files": self.files, "stamp": rv.stamp_of(self.files, self.root), "grades": ["field", "band", "frozen"]}
        with mock.patch.object(sv, "REPO_ROOT", self.root):
            v, fail = sv._assemblage_view(_body(), _body().layers[1], "r_x", 0.0, FakeRegistry({"assemblage": asm}))
        self.assertEqual((v, fail[0], fail[1][1]), (None, "read_unavailable", "melt_variant_missing"))

    def test_the_label_says_liquid_only_where_no_field_was_read(self):
        v, _ = self.view()
        self.assertEqual(pz._read(v, GRADE_REC, 5.0e7, 2150.0), "liquid")
        t = _t_phi(self.P, 0.5)
        self.assertEqual(pz._read(v, GRADE_REC, self.P, t), self.solid(v, self.P, t)["field"])
        self.assertEqual(v.grades, {})                              # no pass counter moved

    def check_events(self, fn):
        from solver import events as ev
        v, tv = self.view()
        want = {e.name for e in ev.seam_events_of_curves(tv) + ev.onset_events(tv)}
        self.assertIn("onset:고상선", want)
        with mock.patch.object(rv.ReadView, "events", fn):
            got = {e.name: e for e in v.events(t_index=2)}          # a segment, and a lid's reference column (_plan)
            self.assertLessEqual(want, set(got))
            self.assertLessEqual(want, {e.name for e in sv._plan(v)[0]})
            sol = _lm().eos.silicate_solidus(self.P, VAR)
            self.assertAlmostEqual(got["onset:고상선"].g(0.0, (1.0, self.P, sol + 7.0, sol - 50.0)), 7.0, 9)       # T_ad
            own = {e.name for e in v.events(t_index=3)}             # the lid's own T: the seams, no onset (it steps no T_ad)
            self.assertEqual(want - own, {"onset:고상선"})
            self.assertFalse(want & {e.name for e in v.events(t_index=2, conductive=True)})     # not twice in the lid
            far, on = (1.0, 6.0e11, 1800.0, 1800.0), (1.0, self.P, 1800.0, 1800.0)
            v.note_step([got["onset:고상선"]], 0.0, far, 1.0, on)
            self.assertEqual(v.curve_end_steps, [])

    def test_onset_and_seams_join_the_reads_events(self):
        self.check_events(variant(rv.ReadView.events))
        with self.assertRaises(AssertionError):
            self.check_events(variant(rv.ReadView.events, "if self.melt_variant is not None and not conductive:", "if False:"))
        with self.assertRaises(AssertionError):
            self.check_events(variant(rv.ReadView.events, "if self.melt_variant is not None and not conductive:",
                                      "if self.melt_variant is not None:"))
        with self.assertRaises(AssertionError):                     # an onset left in the lid's own set
            self.check_events(variant(rv.ReadView.events, "self.p_stop) if t_index == 2 else [])", "self.p_stop))"))

    def test_the_graze_monitor_sees_a_near_miss_in_the_mantle_and_on_the_lids_column(self):
        from solver import events as ev
        v, tv = self.view()
        self.assertEqual((v.name, list(v.onset_curve_names)), (GRADE_REC, list(tv.onset_curve_names)))
        w = sv._lid_wiring(v)["monitor"]()
        self.assertIs(w.mat, v)
        self.assertIsNone(sv._lid_wiring(v, want_graze=False)["monitor"])
        for which, mon in (("mantle", ev.GrazeMonitor(v, 0.0)), ("column", w)):
            for i, off in enumerate((-9.0, -0.5, -9.0)):             # T − T_sol comes within 0.5 K and turns back
                p = self.P + 1.0e6 * i
                t = _lm().eos.silicate_solidus(p, VAR) + off
                mon(float(i), (1.0, p, t, t, 0.0, 0.0))              # a column's nodes carry T_ad in both
            self.assertIsNotNone(mon.best, which)
            self.assertAlmostEqual(mon.best.g, -0.5, 9)

    def test_typed_notes_are_the_table_views_melt_notes(self):
        v, tv = self.view()
        phases = {"silicate_melt_window", "silicate_melt_curve_grade"}
        seen = set()
        for p, t in ((self.P, _t_phi(self.P, 0.5)), (5.0e7, 2150.0), (150.0e9, _t_phi(150.0e9, 0.5)),
                     (210.0e9, _t_phi(210.0e9, 1.5))):
            if isinstance(tv.state(p, t), st.Stop):               # 150 GPa: too hot for the table's solid, which refuses
                tv.notes[:] = [_lm().window_seam_note(GRADE_REC, p, t, VAR)]     # before its note: the note's own function
            pick = lambda ns: {(n.phase, n.text) for n in ns if type(n).__name__ == "DeclaredNote" and
                               (n.phase in phases or n.text == ma.LIQUID_ALONE_NOTE)}
            got = pick(v.typed_notes(p, t))
            self.assertEqual(len(got), len(v.typed_notes(p, t)))
            self.assertEqual(got, pick(tv.notes), (p, t))
            seen |= {x for x, _ in got}
        self.assertEqual(seen, phases | {ma.PHASE_ID})


class N14MeltAndHandOver(unittest.TestCase):
    """T5: the mix comes after the hand-over fade and also where the hand-over alone is read (the table view's order)."""

    def view(self, read=None):
        return rv.ReadView(read or FakeRead(), 0.0, "r_x", "s", handover=FakeHandOver(), p_dataset=PD,
                           record={"assemblage": {"melt_variant": VAR}})

    def check(self, melted):
        with mock.patch.object(rv.ReadView, "_melted", melted):
            for p, w1 in ((170.0e9, False), (250.0e9, True)):
                t = _t_phi(p, 0.5) if not w1 else _t_phi(p, 0.5)
                rd = FakeRead()
                rd.T = np.linspace(1000.0, 9000.0, 17)
                d = self.view(rd).props(p, t)
                h = FakeHandOver()
                solid = (h.rho(p), 2e-8, 1300.0) if w1 else _expected(p, t)
                want = _lm().silicate_melt_mix(p, t, VAR, *solid)
                self.assertLessEqual(abs(d["rho"] / want[0] - 1.0), 1e-14)
                self.assertLessEqual(abs(d["dtdp"] / want[1] - 1.0), 1e-14)

    def test_the_mix_follows_the_fade_and_the_hand_over(self):
        self.check(rv.ReadView._melted)
        self.check(variant(rv.ReadView._melted))
        with self.assertRaises(AssertionError):                    # a rule that skips the hand-over's part
            self.check(variant(rv.ReadView._melted, "if phi <= 0.0:", "if phi <= 0.0 or p > self.p_dataset:"))

    def test_a_solid_without_c_p_refuses_by_name(self):
        rd = FakeRead()
        real = rd.state
        rd.state = lambda p, t, field=None, pin=None: {**real(p, t), "c_p": None}
        v = rv.ReadView(rd, 0.0, "r_x", "s", record={"assemblage": {"melt_variant": VAR}})
        got = v.props(2.0e9, _t_phi(2.0e9, 0.4))
        self.assertIsInstance(got, st.Stop)
        self.assertIn("no c_P", got.record.why)
        self.assertNotIsInstance(v.props(2.0e9, 1500.0), st.Stop)

    def test_a_view_without_a_record_serves_the_solid(self):
        v = rv.ReadView(FakeRead(), 0.0, "r_x", "s")
        self.assertEqual(v.props(2.0e9, 2500.0)["rho"], FakeRead().state(2.0e9, 2500.0)["rho"])
        self.assertEqual((v.onset_curves(2.0e9, 2500.0), v.typed_notes(2.0e9, 2500.0)), ([], ()))


@unittest.skipUnless(HEAVY, "NEARSTARS_HEAVY=1 (PC job)")
class LastDigits(unittest.TestCase):
    """The outcome of a shipped body does not turn on the last digits of a declared number. Until the stepper followed a grid line
    through its gaps, a hot state on the light read answered or refused (solve.event_undefined) by them: Earth at 2083 K
    answered on the Mac and refused on the PC. LINE is a guard against another path, not a line of precision: near 2083 K, with
    the gaps followed or not, the last digits scatter nmoi by 5e-7 and the centre's pressure by 1.4e-4 (audit 64); the lines are 6
    and 4 times that."""
    HOT = (0.0, 1e-12, 1e-10, 1e-9, -1e-9, 1e-8, 1e-4)
    SHIPPED = (0.0, 1e-12, -1e-9, 1e-4)
    LINE = {"radius": 1e-6, "nmoi": 3e-6, "core_pressure": 5e-4}

    @classmethod
    def setUpClass(cls):
        cls.reg = mr.load()
        cls.opt = context.Options(sensitivity_dt=0.0, materials="registry", silicate_records=True)
        cls.bodies = {}

    def body(self, stem, t_pot, m=0.0, t_s=0.0):
        """The body at a potential temperature; `m` (relative) and `t_s` (K, for a body that declares one) shift its mass and its
        surface temperature."""
        if stem not in self.bodies:
            b = ro.load_body(f"engine/bodies/{stem}.yaml", self.reg, True)
            got = mb.member_of(b, self.opt.materials, self.reg, True, self.opt.x0_strict)
            self.bodies[stem] = b if got is None else got[0]
        b = self.bodies[stem]
        s = b.surface
        return dataclasses.replace(b, surface=dataclasses.replace(s, t_pot=t_pot, m=s.m * (1.0 + m), t_s=s.t_s + t_s if t_s else s.t_s))

    def solve(self, body):
        return sv.solve(body, self.opt, registry=self.reg)[0]

    def together(self, stem, bodies):
        out = [self.solve(b) for b in bodies]
        self.assertEqual([getattr(o, "id", type(o).__name__) for o in out], ["Answer"] * len(out), stem)
        for key, line in self.LINE.items():
            v = [next(q.point for q in o.quantities if q.key == key) for o in out]
            self.assertLess(max(v) / min(v) - 1.0, line, (stem, key, v))

    def test_hot_states(self):
        for stem, t in (("earth", 2083.0), ("venus", 2200.0), ("pandora", 2200.0)):
            with self.subTest(body=stem):
                self.together(stem, [self.body(stem, t + d) for d in self.HOT])

    def test_shipped_states(self):
        for stem in ("earth", "mars", "venus", "pandora"):
            with self.subTest(body=stem):
                t = self.body(stem, 1.0) and self.bodies[stem].surface.t_pot
                self.together(stem, [self.body(stem, t + d) for d in self.SHIPPED])

    def test_mass_and_surface_temperature(self):
        t = self.body("earth", 1.0) and self.bodies["earth"].surface.t_pot
        shifts = [{}] + [{k: s * d} for k in ("m", "t_s") for d in (1e-12, 1e-8) for s in (1.0, -1.0)]
        self.together("earth", [self.body("earth", t, **kw) for kw in shifts])

    def test_without_the_lines_value_hot_states_refuse(self):
        """Control: the lines' plain value taken from the landing, Venus and Pandora at 2200 K refuse at one shift at least;
        so a green above is the mend's. Which shifts refuse depends on the last digits, so on the machine. A line found by
        the stepper's look (_passed_unseen, board 2-66) has no value at the step's end; it keeps its level, since it was found
        through it and the landing starts from it."""
        real = st._land

        def land(f, ev, x, y, k1, s_hi, out_hi, *a, **kw):
            if ev.g(x + s_hi, out_hi[0]) is not None:
                ev = dataclasses.replace(ev, level=None)
            return real(f, ev, x, y, k1, s_hi, out_hi, *a, **kw)
        with mock.patch.object(st, "_land", land):
            for stem in ("venus", "pandora"):
                got = [getattr(self.solve(self.body(stem, 2200.0 + d)), "id", "Answer") for d in self.SHIPPED]
                print(f"{stem} without the line's value: refused at {got.count('solve.event_undefined')} of {len(got)} shifts", flush=True)
                self.assertIn("solve.event_undefined", got, stem)


@unittest.skipUnless(HEAVY, "NEARSTARS_HEAVY=1 (PC job)")
class UnseenEdges(unittest.TestCase):
    """Board 2-66: a step that goes round the corner of a cell passes an edge whose line has no value at one end of the step.
    Earth at 2083 K goes round the corner of c477 and r90 near 15.1 GPa: until the stepper looked at such lines, a pass landed on
    both or on neither by its last digits, and F took one of two values 1.67e-7 apart. In the lid at 1600 K three lines were
    passed the same way. The passes are taken at fixed radii, so no root search is between the read and the test."""
    CORNER = {"lgside:c477", "lgside:r90"}
    RADII = {2083.0: 6496714.045, 1600.0: 6373940.775}

    @classmethod
    def setUpClass(cls):
        reg = mr.load()
        cls.opt = context.Options(sensitivity_dt=0.0, materials="registry", silicate_records=True)
        b = ro.load_body("engine/bodies/earth.yaml", reg, True)
        got = mb.member_of(b, cls.opt.materials, reg, True, cls.opt.x0_strict)
        cls.earth, cls.reg, cls.kits = b if got is None else got[0], reg, {}

    def at(self, t):
        """(body, views) as the solve at `t` hands them to its first pass."""
        if t not in self.kits:
            class Got(Exception):
                pass

            def first(body, views, x, opt, want_graze=True):
                self.kits[t] = body, views, x
                raise Got
            s = self.earth.surface
            with mock.patch.object(sv, "inward", first), self.assertRaises(Got):
                sv.solve(dataclasses.replace(self.earth, surface=dataclasses.replace(s, t_pot=t)), self.opt, registry=self.reg)
        return self.kits[t][:2]

    def one(self, t, x):
        body, views = self.at(t)
        sv._COLUMNS.set({})
        out = sv.inward(body, sv._views_at(body, views, x), x, self.opt, want_graze=False)
        self.assertNotIsInstance(out, st.Stop)
        return out, views

    def unseen(self, out, views):
        """The lines with an edge that a step of the pass goes over, by layer."""
        got = {}
        for layer, v in views.items():
            if getattr(v, "hold", None) is None:
                continue
            lines = st._lines(v.events(t_index=3 if layer == "lithosphere" else 2))
            path = list(out.profiles.get(layer, ()))
            for (xa, ya, da), (xb, yb, db) in zip(path, path[1:]):
                for c, _levels, evs in lines if xa != xb else ():
                    lo, hi = sorted((ya[c], yb[c]))
                    for ev in evs:
                        if lo * (1 + 1e-9) < ev.level < hi * (1 - 1e-9) and st._edge_on(ev, xa, ya, da, xb, yb, db):
                            got.setdefault(layer, set()).add(ev.name)
        return got

    @staticmethod
    def blind():
        """The stepper as it was: no look at a line without a value at an end."""
        return mock.patch.object(st, "_passed_unseen", lambda *a: {})

    def test_the_corner_is_seen_at_every_radius(self):
        xs = [self.RADII[2083.0] + 0.4 * k for k in range(-4, 5)]
        out = [self.one(2083.0, x) for x in xs]
        self.assertEqual([self.unseen(*o) for o in out], [{}] * len(xs))
        with self.blind():
            old = [self.unseen(*self.one(2083.0, x)).get("mantle", set()) for x in xs]
        print("radii at which the corner is passed unseen without the look:", sum(self.CORNER <= o for o in old), "of", len(xs), flush=True)
        self.assertTrue(any(self.CORNER <= o for o in old), old)

    def test_the_lid(self):
        self.assertEqual(self.unseen(*self.one(1600.0, self.RADII[1600.0])), {})
        with self.blind():
            self.assertTrue(self.unseen(*self.one(1600.0, self.RADII[1600.0])).get("lithosphere"))

    def test_the_look_overlooks_no_edge(self):
        """Every passed line without a value sent to the landing, whatever the step's cubic says: the same pass, to the last bit."""
        for t, x in self.RADII.items():
            want = self.one(t, x)[0]
            with mock.patch.object(st, "_edge_on", lambda *a: True):
                got = self.one(t, x)[0]
            self.assertEqual((got.F, got.y, got.profiles), (want.F, want.y, want.profiles), t)
            self.assertGreater(got.counters["rewalks"], want.counters["rewalks"])
            with mock.patch.object(st, "_edge_on", lambda *a: False):      # control: a look that sees nothing is told apart
                self.assertNotEqual(self.one(t, x)[0].profiles, want.profiles, t)

    def scatter(self, t):
        """Fifteen temperatures within 1e-6 K of t, solved whole: (spread of central pressure, states whose first closing pass
        did not close and that answered only after the solve was made again with finer steps)."""
        s, v, again, real = self.earth.surface, [], 0, sv.inward
        for d in (-1e-6, -8e-7, -6e-7, -4e-7, -2e-7, -1e-7, -1e-8, 0.0, 3e-10, 1e-7, 2e-7, 4e-7, 6e-7, 8e-7, 1e-6):
            closing = []

            def watched(body, views, x, opt, want_graze=True):
                closing.append(1) if want_graze else None
                return real(body, views, x, opt, want_graze)
            with mock.patch.object(sv, "inward", watched):
                o = sv.solve(dataclasses.replace(self.earth, surface=dataclasses.replace(s, t_pot=t + d)), self.opt, registry=self.reg)[0]
            self.assertEqual(getattr(o, "id", type(o).__name__), "Answer", d)
            v.append(next(q.point for q in o.quantities if q.key == "core_pressure"))
            again += len(closing) > 1
        print(f"{t} K: spread {max(v) / min(v) - 1.0:.1e}, made again {again} of 15", flush=True)
        return max(v) / min(v) - 1.0, again

    def test_2083_no_longer_scatters(self):
        """Mac, 12-25: 1.4e-6 with the look, 1.76e-4 without. The line leaves room for one step whose error the integrator
        misjudges (board 2-68), which alone moved a neighbour at 2060 K by 1.4e-5."""
        self.assertLess(self.scatter(2083.0)[0], 3e-5)

    def test_1927_closes_at_the_first_try(self):
        """Mac, 12-25: 5.2e-6 with the look and none made again; 4.8e-5 and 12 of 15 without."""
        spread, again = self.scatter(1927.0)
        self.assertLess(spread, 3e-5)
        self.assertEqual(again, 0)


class ShippedReads(unittest.TestCase):
    """The committed grids under solver/materials/reads/ (derived/files.yaml 12-light-reads, whose check this is)."""
    def named(self):
        out = {}
        for y in sorted((ROOT / "solver" / "materials").glob("*.yaml")):
            rd = ((yaml.safe_load(y.read_text(encoding="utf-8")) or {}).get("assemblage") or {}).get("read")
            if rd and y.name != "schema.yaml":                 # the schema's `read` is the block's shape, not a read
                out[y.stem] = rd
        return out

    def test_every_named_read_loads(self):
        """rv.load is the solve's own way in: the declared stamp over every byte, the grid contract, the adopted options."""
        for rid, rd in self.named().items():
            with self.subTest(rid):
                self.assertEqual(type(rv.load(rd["files"], rd["stamp"], ROOT)).__name__, "GridRead")   # the loader's own class

    def test_every_committed_file_is_named_by_one_record(self):
        named = sorted(f for rd in self.named().values() for f in rd["files"] if not f.endswith(".py"))
        here = sorted(p.relative_to(ROOT).as_posix() for p in (ROOT / "solver" / "materials" / "reads").rglob("*")
                      if p.is_file())
        self.assertTrue(here)
        self.assertEqual(named, here)


if __name__ == "__main__":
    unittest.main()
