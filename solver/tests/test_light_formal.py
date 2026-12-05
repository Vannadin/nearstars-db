# 가벼운 격자 정식 2단계 시험 — 읽기가 환경을 안 읽음(R2), 기록 적재기의 이름 거절(R3), 136–204 GPa 페이드·바닥·오름 검사(R5), git 이 index 를 안 씀(R6), k 거절(R7), phase_zones(R8), 기록에 read 없음(R10), 기저층·지각이 표 보기 위(R11), side 사건 걸러내기(R12); 변이마다 항등 사본 먼저
"""Light grid → formal, step 2 (registration ea-kernel-fix pc/ea-kernel/formal/step2-registration.md), the engine-side
lines: R2, R3, R5, R6, R7, R8, R10, R11, R12. R1 and R4 (the six block-6 grids against lg_read f3854e70 and lg_solve_side
175eb84f) run in the artifacts tool step2_read_identity.py, because the grids and the old read live outside the repo.
Every mutant is preceded by its identity copy (tests/_mutants.variant). No solve."""
import ast
import json
import math
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

from solver import light_contract, light_read as L
from solver import material_assemblage as ma
from solver import phase_zones as pz
from solver import read_view as rv
from solver import solve as sv
from solver import stepper as st
from solver.tests._mutants import variant
from solver.tests.test_read_view import FakeRegistry, _body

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


class R3Loader(unittest.TestCase):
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
        self.check_no_handover(rv.ReadView.props)

    def check_no_handover(self, props):
        with mock.patch.object(rv.ReadView, "props", props):
            v = rv.ReadView(FakeRead(), 0.0, "r_x", "s", p_dataset=PD)
            self.assertNotIsInstance(v.props(PD, 1500.0), st.Stop)
            for p in (137e9, 170e9, 204e9):
                got = v.props(p, 1500.0)
                self.assertIsInstance(got, st.Stop, p)
                self.assertEqual(got.record.refusal, "input.material_out_of_data")
                self.assertIn("the taper to the hand-over is not built yet", got.record.why)

    def test_no_handover_mutant_serves_unblended_and_is_red(self):
        self.check_no_handover(variant(rv.ReadView.props))
        mut = variant(rv.ReadView.props, "    if self.handover is None and self.p_dataset is not None and p > self.p_dataset:\n",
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
        props_id = variant(rv.ReadView.props)
        with mock.patch.object(rv.ReadView, "props", props_id):
            self.check_fade(_rview())
        unbl = variant(rv.ReadView.props, "    if self.handover is not None and p > self.p_dataset and not isinstance(d, st.Stop):\n",
                       "    if False:\n")
        with mock.patch.object(rv.ReadView, "props", unbl), self.assertRaises(AssertionError):
            self.check_fade(_rview())
        norise = variant(rv.ReadView.props, "        why = self._rise_check(t)\n", "        why = None\n")
        with mock.patch.object(rv.ReadView, "props", norise):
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


# ── R7: a read takes no density factor before step 6 ──────────────────────────────────────────────────────────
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
        self.reg = FakeRegistry({"assemblage": {"read": {"files": files, "stamp": rv.stamp_of(files, self.tmp)}}})

    def call(self, fn=None, **kw):
        fn = fn or sv._assemblage_view
        with mock.patch.object(sv, "REPO_ROOT", self.tmp):
            return fn(_body(), _body().layers[1], "r_x", 0.0, self.reg, **kw)

    def test_k_refuses_and_k1_serves(self):
        self.assertEqual(self.call(density_factor=1.02)[1][0], "read_density_factor")
        self.assertEqual(self.call(k_axis=True)[1][0], "read_density_factor")
        v, fail = self.call()
        self.assertIsNone(fail)
        self.assertIsInstance(v, rv.ReadView)

    def test_mutant_without_the_guard_serves_where_it_must_refuse(self):
        self.assertEqual(self.call(variant(sv._assemblage_view), k_axis=True)[1][0], "read_density_factor")
        mut = variant(sv._assemblage_view, "        if density_factor != 1.0 or k_axis:", "        if False:")
        v, fail = self.call(mut, k_axis=True)
        self.assertIsNone(fail)                                                  # it answers: the guard is the line
        self.assertIsInstance(v, rv.ReadView)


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


# ── R10: no record carries a read at this landing ───────────────────────────────────────────────────────────────
def records_with_read(mdir) -> list:
    from solver import yamlio
    out = []
    for f in sorted(Path(mdir).glob("*.yaml")):
        doc = yamlio.parse(f.read_text(encoding="utf-8"))
        if isinstance(doc, dict) and "id" in doc and isinstance(doc.get("assemblage"), dict) \
                and "read" in doc["assemblage"]:                                 # a record (schema.yaml has no id)
            out.append(f.name)
    return out


class R10NoRecordReads(unittest.TestCase):
    def test_no_shipped_record_names_a_read(self):
        self.assertEqual(records_with_read(ROOT / "solver" / "materials"), [])

    def test_a_planted_read_is_caught(self):
        d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, d, True)
        src = ROOT / "solver" / "materials" / "silicate_slb_default_bse.yaml"
        text = src.read_text(encoding="utf-8")
        self.assertIn("\nassemblage:\n", text)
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
        mut = variant(rv.ReadView.note_step, "        if (ev.tag or {}).get(\"side\"):\n            continue\n", "")
        v2 = rv.ReadView(g, 0.0, "r_x", "s")
        mut(v2, evs, 0.0, far, 1.0, on)
        self.assertTrue(v2.curve_end_steps)                                 # without the skip they are counted: red

    def test_the_lids_t_ad_set_takes_no_side_events(self):
        g = _grid(field_check=9, frozen_fill="held")
        v = rv.ReadView(g, 0.0, "r_x", "s")
        self.assertEqual(len(v.events(t_index=2, conductive=True)), 0)
        self.assertEqual(len(v.events(t_index=3)), 0)
        self.assertEqual(len(v.events()), len(g.events(2)))


if __name__ == "__main__":
    unittest.main()
