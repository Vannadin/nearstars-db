# 라이브러리 형식 어댑터 — 설치된 SeaFreeze 를 고정(버전 · 트리 해시)으로 확인하고 상태를 SI 로 돌려준다 (phase-2 impl note 1 §6, P3)
"""The library-form adapter (rewrite/phase2-impl.frozen.md note 1 §6, owner db20e171 (b): call the pinned installed
library at runtime; no SeaFreeze code or derived tables in the repo).

Pin, checked at load for a record with a library-form phase (a mismatch makes that record unavailable, not the
registry):
- `library.version` equals the installed distribution's version (importlib.metadata);
- `library.sha256` equals `tree_sha256(name)`: sha256 over every file under the installed package directory except
  __pycache__, in sorted order of the POSIX relative path; per file the bytes fed are
  relpath (UTF-8) · b"\\0" · file bytes · b"\\0". The whole tree is hashed (all splines, used or not): the pin is the
  package. The PyPI sdist sha256 stays in the record as the cite; it is enforced at install time.

- `EVALUATOR_TREES`: the same sha256 of the two packages that do the evaluation, mlbspline and lbftd. They come in the
  SeaFreeze distribution itself, but outside the tree the record pins.

`SeaFreezePhase(submodel)` evaluates one SeaFreeze phase at (P [Pa], T [K]): ρ [kg/m³], α [1/K], c_P [J/kg/K],
K_T [Pa], and (dT/dP)_S = αT/(ρ c_P) [K/Pa]. SeaFreeze takes P in MPa and returns K in MPa; the conversion is here.
It does not go through SeaFreeze's getProp, which opens the phase's file anew at every state (most of a read's time): the
file is loaded once per process and evaluated by lbftd's public function, as getProp does inside, for G and c_P; the
first derivatives (ρ, S, α, K_T) are taken by scipy's BSpline on the same knots and coefficients (2-39). The test suite
holds G and c_P bit-identical to getProp (tests/test_material_library.py, SameBitsAsGetProp) and every output against
differences of G (tests/test_sf_derivs.py). A (P, T) outside the submodel's knot
box (seafreeze.phaselines.phase_range) is out of range before the spline is read: SeaFreeze silences its own
«outside the knot sequence» warning, so that warning is not relied on (68 N34).
"""
from __future__ import annotations

import functools
import hashlib
import importlib.metadata
import importlib.util
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType

#: 2-45 §2 (A): which submodels a record may name, per package, is data (solver/data/library_submodels.yaml), not code.
#: Directing's rule of 2026-10-11 stays there: VII_X_French is test-only, reached through `SeaFreezePhase(…,
#: test_only=True)`. RECORD_SUBMODELS are the record submodels on P and T alone; AXIS_SUBMODELS those whose spline has
#: further axes, each fixed by the record (`library.fixed`).
CATALOG_FILE = Path(__file__).resolve().parent / "data" / "library_submodels.yaml"


def _catalog() -> dict:
    from solver import yamlio
    return yamlio.load_data(CATALOG_FILE)["packages"]


_SF = _catalog()["SeaFreeze"]
RECORD_SUBMODELS = tuple(k for k, v in _SF["record"].items() if not v.get("axes"))
AXIS_SUBMODELS = tuple(k for k, v in _SF["record"].items() if v.get("axes"))
TEST_ONLY_SUBMODELS = tuple(_SF["test_only"])
PACKAGES = MappingProxyType({n: v["import"] for n, v in _catalog().items()})       # distribution name → import package
#: the packages of the same distribution that load and evaluate the splines, and their tree sha256 (SeaFreeze 1.1.0)
EVALUATOR_TREES = MappingProxyType({
    "mlbspline": "10ab7742874f5a94484f0d49c281f2463520f0a9ec18e24dae31aca79832e670",
    "lbftd": "8253fef1d7bf1f9456168307f5a38699242a27d19b88f0fe03b399db1a47b7c2"})
#: each submodel's coefficient file under the package's splines/ directory, and the further axes of the ones that have
SPLINE_FILES = MappingProxyType({k: tuple(v["file"]) for part in ("record", "test_only") for k, v in _SF[part].items()})
SPLINE_AXES = MappingProxyType({k: tuple((a["name"], a["unit"]) for a in v.get("axes", ()))
                                for part in ("record", "test_only") for k, v in _SF[part].items()})
#: the package's own name for each submodel (seafreeze.phases, its _SPLINE_MAP key); the id itself where none is given
PACKAGE_NAMES = MappingProxyType({k: v.get("package_name", k) for part in ("record", "test_only")
                                  for k, v in _SF[part].items()})
del _SF


@dataclass(frozen=True)
class PinStop:
    why: str


def tree_sha256(distribution: str) -> str | PinStop:
    """The installed package tree's sha256 (framing in the module docstring)."""
    pkg = PACKAGES.get(distribution)
    return PinStop(f"{distribution} is not installed") if pkg is None else _package_sha256(pkg, distribution)


def _package_sha256(pkg: str, named: str) -> str | PinStop:
    spec = importlib.util.find_spec(pkg)
    if spec is None or spec.origin is None:
        return PinStop(f"{named} is not installed")
    root = Path(spec.origin).parent
    h = hashlib.sha256()
    for f in sorted((p for p in root.rglob("*") if p.is_file() and "__pycache__" not in p.parts),
                    key=lambda p: p.relative_to(root).as_posix()):
        h.update(f.relative_to(root).as_posix().encode("utf-8"))
        h.update(b"\0")
        h.update(f.read_bytes())
        h.update(b"\0")
    return h.hexdigest()


def check_pin(library, tree_sha: str | PinStop | None = None) -> PinStop | None:
    """None when the installed library matches the record's pin; else why not. `tree_sha` may be passed in when the
    caller has computed it already (the registry does it once per load)."""
    name = library["name"]
    if name not in PACKAGES:
        return PinStop(f"library {name!r} has no adapter ({sorted(PACKAGES)})")
    if library["submodel"] not in RECORD_SUBMODELS + AXIS_SUBMODELS:
        return PinStop(f"submodel {library['submodel']!r} is not one a record may name "
                       f"{list(RECORD_SUBMODELS + AXIS_SUBMODELS)}")
    try:
        got = importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError:
        return PinStop(f"{name} is not installed")
    if got != library["version"]:
        return PinStop(f"{name} {got} installed, the record pins {library['version']}")
    sha = tree_sha256(name) if tree_sha is None else tree_sha
    if isinstance(sha, PinStop):
        return sha
    if sha != library["sha256"]:
        return PinStop(f"{name} tree sha256 {sha[:12]}… differs from the pinned {library['sha256'][:12]}…")
    for pkg, want in EVALUATOR_TREES.items():
        sha = _package_sha256(pkg, pkg)
        if sha != want:
            return sha if isinstance(sha, PinStop) else PinStop(
                f"{name}'s evaluator package {pkg}: tree sha256 {sha[:12]}… differs from the pinned {want[:12]}…")
    return None


def check_fixed(library) -> str | None:
    """2-45 §2 (A): None when `library.fixed` fixes exactly the submodel's further axes, each in its declared unit and
    inside its knot range (ends included); else why not, naming the axis (material.library_fixed)."""
    sub, fixed = library["submodel"], library.get("fixed")
    axes = SPLINE_AXES.get(sub)
    if axes is None:
        return None                                   # an unknown submodel is check_pin's to name
    if fixed is not None and not axes:
        return f"submodel {sub!r} is a P–T spline: `fixed` {sorted(fixed)} names no axis of it"
    fixed = dict(fixed or {})
    for name, unit in axes:
        if name not in fixed:
            return f"submodel {sub!r} has a further axis {name!r} ({unit}): fix it in library.fixed"
        got = fixed.pop(name)
        if got.get("unit") != unit:
            return f"axis {name!r} of {sub!r}: unit {got.get('unit')!r}, the spline's is {unit!r} (no conversion)"
    if fixed:
        return f"`fixed` {sorted(fixed)} names no axis of {sub!r} (axes {[a for a, _ in axes]})"
    for i, (name, _unit) in enumerate(axes):
        lo, hi = _raw_knot_ends(sub, 2 + i)
        v = float(library["fixed"][name]["value"])
        if not lo <= v <= hi:
            return f"axis {name!r} of {sub!r}: {v:g} lies outside the knots [{lo:g}, {hi:g}]"
    return None


def key(submodel: str, fixed=None):
    """The cache key of one evaluable spline: the submodel, with its fixed further axes in axis order."""
    axes = SPLINE_AXES.get(submodel, ())
    if not axes:
        return submodel
    return (submodel, tuple(float(fixed[a]["value"]) if isinstance(fixed[a], dict) or hasattr(fixed[a], "get")
                            else float(fixed[a]) for a, _u in axes))


def _raw(submodel: str) -> dict:
    """The submodel's file as loaded, read when asked (the caller caches: `_spline` per key)."""
    from mlbspline import load
    from seafreeze.seafreeze import defpath
    return load.loadSpline(str(Path(defpath, *SPLINE_FILES[submodel])), "sp")


@functools.lru_cache(maxsize=None)
def _solution(submodel: str, solvent_molar_mass: float) -> dict:
    """Slot 2-b: the file's full spline with MW = [solvent, solute] (kg/mol), as lbftd's solution derivatives ask."""
    import numpy as np
    sp = dict(_raw(submodel))
    mw = sp.get("MW")
    if mw is None or not np.isscalar(mw):
        raise ValueError(f"{submodel}: the file gives no scalar solute molar mass (MW {mw!r})")
    sp["MW"] = np.array([float(solvent_molar_mass), float(mw)])
    return sp


def _raw_knot_ends(submodel: str, axis: int) -> tuple:
    import numpy as np
    k = np.asarray(_raw(submodel)["knots"][axis], dtype=float)
    return float(k[0]), float(k[-1])


@functools.lru_cache(maxsize=None)
def _spline(k) -> dict:
    """The spline of a key, loaded once per process; the evaluation only reads it. A P–T submodel is the file's spline
    as loaded. A submodel with further axes is reduced to P and T at the fixed values: its coefficients contracted
    with each further axis's B-spline basis there (2-45 §2 (A); at (100 MPa, 300 K, 1 mol/kg) NaCl_aq_LP_2026's
    reduced G, c_P and ρ equal getProp's to 5e-15)."""
    if isinstance(k, str):
        return _raw(k)
    import numpy as np
    from scipy.interpolate import BSpline
    sub, vals = k
    sp = _raw(sub)
    c = np.asarray(sp["coefs"], dtype=float)
    for i in reversed(range(len(vals))):              # last axis first, so the earlier axes keep their place
        ax = 2 + i
        t = np.asarray(sp["knots"][ax], dtype=float)
        b = BSpline(t, np.eye(c.shape[ax]), int(np.asarray(sp["order"])[ax]) - 1, extrapolate=False)(vals[i])
        c = np.tensordot(c, b, axes=([ax], [0]))
    out = {k2: v for k2, v in sp.items() if k2 not in ("MW", "nu")}
    out.update(knots=[np.asarray(sp["knots"][0], dtype=float), np.asarray(sp["knots"][1], dtype=float)], coefs=c,
               order=np.asarray(sp["order"])[:2], number=np.asarray(sp["number"])[:2])
    return out


def box(k) -> tuple:
    """((P lo, P hi) MPa, (T lo, T hi) K): the key's spline's knot box (seafreeze.phaselines.phase_range's, for the
    P–T submodels)."""
    import numpy as np
    sp = _spline(k)
    return tuple((float(np.asarray(sp["knots"][i])[0]), float(np.asarray(sp["knots"][i])[-1])) for i in (0, 1))


#: the keys of mlbspline's loaded spline dict the first-derivative path relies on (2-39 §3); a test fails by name if
#: the package's loader changes shape
SPLINE_KEYS = ("knots", "coefs", "order", "dim")       # dim: the output's (1, scalar G)
#: 2-39 (registration-2-39.frozen.md): FITPACK's splev(der=1) is wrong in some knot spans on one machine (scipy 1.13.1,
#: arm64); der 0 and 2 are right there and scipy's BSpline is right on both. Every first derivative of G is taken by
#: BSpline on the same knots and coefficients; this guard compares the two once per submodel and names the machine.
DERIV_TOL = 1e-12
SPLEV_NOTE = "this machine's splev first derivative is off; first derivatives from BSpline"


def _axes(submodel: str):
    """Per axis (P [MPa], T [K]): (knots, degree, number of coefficients). Fails by key name on a changed loader."""
    import numpy as np
    sp = _spline(submodel)
    for k in SPLINE_KEYS:
        if k not in sp:
            raise KeyError(f"SeaFreeze spline dict for {submodel}: no key {k!r} (2-39 §3, the package changed shape)")
    c = np.asarray(sp["coefs"], dtype=float)
    if len(sp["knots"]) != 2 or c.ndim != 2 or int(sp["dim"]) != 1:
        raise ValueError(f"SeaFreeze spline {submodel}: not a scalar P–T spline (knots {len(sp['knots'])}, coefs "
                         f"{c.shape}, dim {sp['dim']})")
    return tuple((np.asarray(sp["knots"][i], dtype=float), int(sp["order"][i]) - 1, c.shape[i]) for i in (0, 1)), c


def _basis(axis, x, der: int):
    """B-spline basis values (or their der-th derivative) at x along one axis, by scipy's BSpline: [len(x), n]."""
    import numpy as np
    from scipy.interpolate import BSpline
    t, k, n = axis
    b = BSpline(t, np.eye(n), k, extrapolate=False)
    return np.atleast_2d((b.derivative(der) if der else b)(np.atleast_1d(np.asarray(x, dtype=float))))


def bspline_derivs(submodel: str, p_mpa, t, ders) -> dict:
    """G's partial derivatives {(i, j): ∂^(i+j)G/∂P^i∂T^j} on the grid p_mpa × t (MPa, K), by BSpline on the spline's
    own knots and coefficients: arrays [len(p)][len(t)]."""
    import numpy as np
    (ap, at_), c = _axes(submodel)
    out, bp, bt = {}, {}, {}
    for i, j in ders:
        bp.setdefault(i, _basis(ap, p_mpa, i))
        bt.setdefault(j, _basis(at_, t, j))
        cols = [c @ bt[j][b] for b in range(len(bt[j]))]   # per T one matrix–vector product, [n_P coefficients]
        out[(i, j)] = np.array([[float(bp[i][a] @ col) for col in cols] for a in range(len(bp[i]))])
        #   per element the same two dot products whatever the grid's shape: a grid read has the bits of single reads
        #   (test_liquid_join), which one BLAS product over the whole grid breaks
    return out


g_derivs = bspline_derivs       # the path `at` and `row` take; the guard compares splev with bspline_derivs itself


@functools.lru_cache(maxsize=None)
def splev_check(submodel: str) -> tuple:
    """2-39's guard: splev(der=1) (mlbspline's path) against BSpline, in each direction, at every knot span's ends and
    middle on the middle row of every knot span of the other axis. → the disagreements beyond DERIV_TOL, as
    (axis, P MPa, T K, relative); () when the machine's splev is right."""
    import numpy as np
    from mlbspline.eval import evalMultivarSpline
    (ap, at_), _c = _axes(submodel)
    sp, bad = _spline(submodel), []

    def spans(axis):
        u = np.unique(axis[0][axis[1]:len(axis[0]) - axis[1]])
        return u, 0.5 * (u[:-1] + u[1:])
    (pk, pm), (tk, tm) = spans(ap), spans(at_)
    for name, der, rows, cols in (("T", (0, 1), pm, np.unique(np.concatenate([tk, tm]))),
                                  ("P", (1, 0), np.unique(np.concatenate([pk, pm])), tm)):
        old = np.asarray(evalMultivarSpline(sp, [rows, cols], list(der), True), dtype=float)
        new = bspline_derivs(submodel, rows, cols, [der])[der]
        rel = np.abs(old - new) / max(float(np.abs(new).max()), 1e-300)       # of the derivative's scale on the grid
        for i, j in zip(*np.nonzero(rel > DERIV_TOL)):
            bad.append((name, float(rows[i]), float(cols[j]), float(rel[i, j])))
    return tuple(bad)


def derivative_note(submodel: str) -> str | None:
    """The guard's named note for this machine, or None (2-39 §3)."""
    return SPLEV_NOTE if splev_check(submodel) else None


def _first_derivs(submodel: str, p_mpa, t) -> tuple:
    """(ρ, S, α, K_T [MPa]) on the grid from BSpline's G_P, G_T, G_PT and G_PP, in lbftd's own formulas."""
    d = g_derivs(submodel, p_mpa, t, [(1, 0), (0, 1), (1, 1), (2, 0)])
    rho = 1e6 / d[(1, 0)]
    return rho, -d[(0, 1)], 1e-6 * d[(1, 1)] * rho, -d[(1, 0)] / d[(2, 0)]


class LibraryOutOfRange(Exception):
    """The library could not answer at (P, T): it raised, or returned a non-finite value (68 N28)."""


class LibraryPhase:
    """2-45 §2 (A): what every library-form phase gives, whatever its package. `at(p, t)` → ρ, α, c_P, K_T, dtdp, g, s
    in SI; `row(ps, ts)` the same on a grid; `box()` its (P MPa, T K) knot box; `derivative_note()` this machine's
    named note on the first-derivative path, or None. The view, the join, the events and solve ask this interface, never
    a package's class."""
    submodel: str

    def at(self, p: float, t: float) -> dict:
        raise NotImplementedError

    def row(self, ps, ts) -> dict:
        raise NotImplementedError

    def box(self) -> tuple:
        raise NotImplementedError

    def derivative_note(self) -> str | None:
        return None


class SeaFreezePhase(LibraryPhase):
    """One SeaFreeze phase at (P [Pa], T [K]), in SI. A submodel with further axes (2-45) answers at its fixed values."""

    PROPS = ("Cp", "G")       # what lbftd is asked for: der 0 and 2 only; the first derivatives are BSpline's (2-39)

    def __init__(self, submodel: str, test_only: bool = False, fixed=None):
        allowed = RECORD_SUBMODELS + AXIS_SUBMODELS + (TEST_ONLY_SUBMODELS if test_only else ())
        if submodel not in allowed:
            raise ValueError(f"submodel {submodel!r} not in {list(allowed)}")
        if SPLINE_AXES[submodel] or fixed is not None:
            why = check_fixed({"submodel": submodel, "fixed": fixed})
            if why is not None:
                raise ValueError(why)
        self.submodel = submodel
        self.key = key(submodel, fixed)

    def box(self) -> tuple:
        return box(self.key)

    def derivative_note(self) -> str | None:
        return derivative_note(self.key)

    def at(self, p: float, t: float) -> dict:
        import numpy as np
        from lbftd import evalGibbs                   # 68 N33: an ImportError is its own error, never «out of data»
        rp, rt = self.box()                           # 68 N34: the spline's knot box, checked before evaluation
        if not (rp[0] <= p / 1e6 <= rp[1] and rt[0] <= t <= rt[1]):
            raise LibraryOutOfRange(f"{self.submodel} at ({p:g} Pa, {t:g} K): outside the spline's knot box "
                                    f"P {rp} MPa × T {rt} K")
        pt = np.empty((1,), dtype=object)
        pt[0] = (p / 1e6, t)
        try:
            o = evalGibbs.evalSolutionGibbsScatter(_spline(self.key), pt, *self.PROPS, allowExtrapolations=False)

            def one(name):
                x = float(np.ravel(getattr(o, name))[0])
                if not np.isfinite(x):
                    raise ValueError(f"{name} is not finite")
                return x
            cp, gibbs = one("Cp"), one("G")
            rho, s, alpha, kt = (float(np.ravel(x)[0]) for x in _first_derivs(self.key, p / 1e6, t))   # 2-39
            if not all(np.isfinite(x) for x in (rho, s, alpha, kt)):
                raise ValueError("a first derivative is not finite")
            dtdp = alpha * t / (rho * cp)           # ρ or c_P of 0 on the box's edge: no state there, out of range
        except (ImportError, ModuleNotFoundError):
            raise
        except Exception as e:                      # 68 N28: whatever SeaFreeze raises becomes one named outcome
            raise LibraryOutOfRange(f"{self.submodel} at ({p:g} Pa, {t:g} K): {type(e).__name__}: {e}") from e
        return {"rho": rho, "alpha": alpha, "c_p": cp, "k_t": kt * 1e6, "dtdp": dtdp, "g": gibbs, "s": s}

    def chemical_potential(self, p: float, t: float, name: str, solvent_molar_mass: float) -> float:
        """Slot 2-b: one chemical potential of the solution (J/mol, by the library's own key) at (P [Pa], T [K]) and the record's fixed
        further axes, from the submodel's full spline (the reduced P–T spline has lost the composition derivative).
        lbftd takes the molar masses as [solvent, solute]; the file holds the solute's only, so the record's declared
        solvent molar mass goes first (as SeaFreeze's own loader does with its water constant)."""
        import numpy as np
        from lbftd import evalGibbs
        if isinstance(self.key, str):
            raise ValueError(f"{self.submodel}: a P–T spline has no composition axis, so no chemical potential {name!r}")
        rp, rt = self.box()
        if not (rp[0] <= p / 1e6 <= rp[1] and rt[0] <= t <= rt[1]):
            raise LibraryOutOfRange(f"{self.submodel} at ({p:g} Pa, {t:g} K): outside the spline's knot box "
                                    f"P {rp} MPa × T {rt} K")
        pt = np.empty((1,), dtype=object)
        pt[0] = (p / 1e6, t, *self.key[1])
        try:
            x = float(np.ravel(getattr(evalGibbs.evalSolutionGibbsScatter(_solution(self.submodel, solvent_molar_mass), pt, name,
                                                                           allowExtrapolations=False), name))[0])
        except AttributeError:
            raise
        except Exception as e:                      # as `at`: whatever SeaFreeze raises becomes one named outcome
            raise LibraryOutOfRange(f"{self.submodel} {name} at ({p:g} Pa, {t:g} K): {type(e).__name__}: {e}") from e
        if not np.isfinite(x):
            raise LibraryOutOfRange(f"{self.submodel} {name} at ({p:g} Pa, {t:g} K): not finite")
        return x

    def row(self, ps, ts) -> dict:
        """`at`'s properties but dtdp on the grid ps × ts in one evaluation, as arrays [i][j]: the same bits as reading
        each state (tests/test_liquid_join.py), in a hundredth of the time."""
        import numpy as np
        from lbftd import evalGibbs
        (rp, rt), pt = self.box(), np.empty((2,), dtype=object)
        pt[0], pt[1] = np.array([p / 1e6 for p in ps]), np.array(ts, dtype=float)
        if not (rp[0] <= pt[0].min() and pt[0].max() <= rp[1] and rt[0] <= pt[1].min() and pt[1].max() <= rt[1]):
            raise LibraryOutOfRange(f"{self.submodel}: a grid outside the spline's knot box P {rp} MPa × T {rt} K")
        o = evalGibbs.evalSolutionGibbsGrid(_spline(self.key), pt, *self.PROPS, allowExtrapolations=False)
        got = {k: np.asarray(getattr(o, n), dtype=float).reshape(len(ps), len(ts))
               for k, n in (("c_p", "Cp"), ("g", "G"))}
        got["rho"], got["s"], got["alpha"], got["k_t"] = _first_derivs(self.key, pt[0], pt[1])     # 2-39
        got["k_t"] = got["k_t"] * 1e6
        if not all(np.isfinite(v).all() for v in got.values()):
            raise LibraryOutOfRange(f"{self.submodel}: a state on the grid is not finite")
        return got


class SolventPhase(LibraryPhase):
    """Slot 2-b (registration-2b): a solution whose record declares `library.solvent`. Its states also carry the
    solvent's (water's) own surface per kilogram of solvent: g_w = μ_w/M_w, s_w = −∂μ_w/∂T / M_w, v_w = ∂μ_w/∂P / M_w.
    A solid of pure solvent meets the solution where its G equals g_w (`choice_g`, `solvent_gvs`), at the fixed composition."""
    DP_MPA, DT = 0.1, 0.01         # SeaFreeze's own Vw step (0.1 MPa); 0.01 K in T

    def __init__(self, inner, name: str, molar_mass: float):
        self.inner, self.name, self.molar_mass = inner, name, float(molar_mass)
        self.submodel, self.key = inner.submodel, getattr(inner, "key", None)

    def box(self) -> tuple:
        return self.inner.box()

    def derivative_note(self) -> str | None:
        return self.inner.derivative_note()

    def row(self, ps, ts) -> dict:
        return self.inner.row(ps, ts)

    def solvent(self, p: float, t: float) -> dict:
        n, m = self.name, self.molar_mass

        def mu(p_, t_):
            return self.inner.chemical_potential(p_, t_, n, m)
        d = self.DP_MPA * 1e6
        dmu_dp = (mu(p + d, t) - mu(p - d, t)) / (2.0 * self.DP_MPA)     # J/(mol·MPa) = cm³/mol
        dmu_dt = (mu(p, t + self.DT) - mu(p, t - self.DT)) / (2.0 * self.DT)
        return {"g_w": mu(p, t) / m, "s_w": -dmu_dt / m, "v_w": dmu_dp * 1e-6 / m}

    def at(self, p: float, t: float) -> dict:
        o = dict(self.inner.at(p, t))
        o.update(self.solvent(p, t))
        return o


def check_solvent(library, joined: bool = False) -> str | None:
    """Slot 2-b: None when `library.solvent` names a chemical potential the library returns at its box's middle, with a
    molar mass in kg/mol, on a phase that is not also joined; else why not (material.library_solvent)."""
    sv = library["solvent"]
    if joined:
        return "a solution that is also a joined phase: the solvent surface and the join's shift are not combined"
    mm = sv["molar_mass"]
    if mm.get("unit") != "kg/mol" or not float(mm["value"]) > 0.0:
        return f"solvent.molar_mass must be a positive value in kg/mol, got {mm.get('value')!r} {mm.get('unit')!r}"
    got = phase({k: v for k, v in library.items() if k != "solvent"})
    (p0, p1), (t0, t1) = got.box()
    name = sv["chemical_potential"]
    try:
        got.chemical_potential(0.5 * (p0 + p1) * 1e6, 0.5 * (t0 + t1), name, float(mm["value"]))
    except (AttributeError, ValueError, LibraryOutOfRange) as e:
        return f"solvent.chemical_potential {name!r}: the library does not return it ({type(e).__name__}: {e})"
    return None


def choice_g(state) -> float:
    """The G a phase is compared by against another (per kilogram of what freezes): a solution's solvent g_w, else g."""
    return state["g_w"] if "g_w" in state else state["g"]


def solvent_gvs(state) -> tuple:
    """(G, v, s) on the surface `choice_g` compares: the solvent's when the state carries it (all three or none)."""
    if "g_w" in state:
        if "v_w" not in state or "s_w" not in state:
            raise ValueError("a solution state carries g_w without v_w and s_w")
        return state["g_w"], state["v_w"], state["s_w"]
    return state["g"], 1.0 / state["rho"], state.get("s")      # the plain path never needed s (planted states omit it)


#: 2-45 §2 (A): one adapter per library package; the view builds a library-form phase through `phase`, never by class
ADAPTERS = MappingProxyType({"SeaFreeze": SeaFreezePhase})


def phase(library) -> LibraryPhase:
    """A record's `eos.library` block → its package's phase, at the block's fixed axes; a declared `solvent` (slot 2-b)
    wraps it so its states carry the solvent's own surface."""
    got = ADAPTERS[library["name"]](library["submodel"], fixed=library.get("fixed"))
    sv = library.get("solvent")
    if sv is None:
        return got
    mm = sv["molar_mass"]
    return SolventPhase(got, sv["chemical_potential"], mm["value"] if hasattr(mm, "get") else mm)

