# 지각 3단계 x₀ 도구 — 역산 천체에서 지각(과 x₀ 선언)을 뺀 몸을 한 번 풀어 닫힘 값 x₀(화성 핵 S · 금성 핵 질량 분율)를 v1 블록으로 찍고, --check 로 선언된 x₀ 가 지금 트리에서 재현되는지(X0_LINE 안) 보는 도구
"""usage: python -m solver.crust_x0 BODY.yaml            → prints the crust_inversion_x0 v1 block (solve (i))
          python -m solver.crust_x0 --check BODY.yaml    → re-runs solve (i); rc 0 when the declared x₀ is reproduced, to X0_LINE
          … --route records …                            → the same for the record route's block crust_inversion_x0_records
                                                           (crust record-route D1-a): solve (i) with silicate_records on, and
                                                           the block carries the view stamp of that solve (solve.views_stamp);
                                                           --check also compares the stamp (a stale one is DIFFER, rc 1)

On the platform that declared x₀ (the block's source names it: «platform Darwin-arm64», platform.system()-
platform.machine()) --check gives OK (rc 0) for the same bits, MOVED (rc 0) with both values for a relative move r up to
X0_LINE = 1e-7, and DIFFER (rc 1) above it (crust-s5-prereg.frozen.md G6, r2 H1, as its post-freeze note 5 has it). On another platform (2-43, owner 12-14 «machine differences pass») it still solves and prints DRIFT with x₀'s relative move
r, rc 0, until a set bound B is passed (machine_verdict). The records route's view stamp is compared on every platform
before any solve. A source without a platform is refused, rc 2. The platform string does not capture numpy/BLAS
versions, so another machine of the same platform with a different BLAS can give MOVED or, above the line, DIFFER (rc 1).

Crust step 3 Part B (rewrite/layers/crust-s3-prereg.frozen.md). Solve (i) is the body as declared without its crust layer
and without crust_inversion_x0, closure as declared (Mars: core S; Venus: the core's mass fraction), default Options.
The seat writes the printed block into the body file once; from_v1 then fixes the core at x₀ and closes on the mantle's
density_factor (solve (ii)). This tool is the only place solve (i) runs: from_v1 stays a loader."""
import copy
import platform
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from types import MappingProxyType

import yaml

from solver import context, from_v1, result, solve as sv

CRUST_KEYS = ("crust_thickness_km", "crust_density", "crust_inversion_x0", "crust_inversion_x0_records")
X0_KEY = MappingProxyType({"legacy": "crust_inversion_x0", "records": "crust_inversion_x0_records"})   # by route
TREE = Path(__file__).resolve().parent.parent
PLATFORM_RE = re.compile(r"· platform (\S+)")


def this_platform() -> str:
    return f"{platform.system()}-{platform.machine()}"


# 2-43 (registration pc/2-43/registration.frozen.md b9a003bb, owner 12-14 «machine differences pass»): off the declaring
# platform x₀ is solved and its relative move r reported. B is provisional until a post-freeze note sets it from the
# value line (σ/2 of the tightest shipped quantity x₀ moves); while provisional, no r is red.
# Set by the 2-43 B note (artifacts c8-joblist pc/2-43/b-note.md): Mars's nmoi, σ ±0.00006 (Stähler+ 2021), σ/2 = 3e-5,
# over d nmoi / d ln x₀ = 0.01282 (records route, central difference h = 1e-5) gives 2.34e-3, rounded down. Venus's
# tightest (core_radius_fraction, Margot+ 2021) gives 0.23. The legacy route ships nothing and takes the same B.
# B bounds x₀'s move only, not the s-read guard's class pins (64 on 317c6c45).
B_X0 = 2e-3
B_X0_SET = True
# The declaring platform's own line (crust step 5 post-freeze note 5; board 2-102): a change of the search takes other trial
# values to the same root, and x₀ then moves in its last digits (Mars, legacy route: 3.2e-13). B never loosens it.
X0_LINE = 1e-7


def machine_verdict(declared: float, got: float, decl_plat: str, here: str, bound: float = None, bound_set: bool = None):
    """(rc, line) for a declared x₀ against this tree's solve (i), with r = |Δ|/|declared|. On the declaring platform: the
    same bits OK rc 0, r up to X0_LINE MOVED rc 0, anything else, a nan too, DIFFER rc 1 (G6 by its note 5). Elsewhere:
    DRIFT, rc 0, unless B is set and r > B (DIFFER rc 1). r is against the declared value, so moves cannot add up unseen."""
    bound = B_X0 if bound is None else bound
    bound_set = B_X0_SET if bound_set is None else bound_set
    r = abs(got - declared) / abs(declared) if declared else (0.0 if got == declared else float("inf"))
    if decl_plat == here:
        if declared == got:
            return 0, f"OK: declared x0 {declared!r} == solve (i) {got!r}"
        moved = r <= X0_LINE
        return (0 if moved else 1), (f"{'MOVED' if moved else 'DIFFER'}: declared x0 {declared!r} vs solve (i) {got!r} at "
                                     f"this tree: |Δ|/x0 = {r:.3e} · line {X0_LINE:g}")
    state = "set" if bound_set else "provisional"
    text = (f"declared x0 {declared!r} (platform {decl_plat}) vs solve (i) {got!r} here (platform {here}): "
            f"|Δ|/x0 = {r:.3e} · B {bound:g} ({state})")
    if r > bound:
        if bound_set:
            return 1, "DIFFER: " + text
        text += " · above provisional B"
    return 0, "DRIFT: " + text


def load_without_crust(doc: dict, where: str = "crust_x0"):
    """The v1 body document `doc` loaded through load_v1, as every body file is read, with its crust keys removed: the
    body's no-crust form (solve (i); also the fixture for tests whose subject is not the crust). Body or Refusal."""
    d = copy.deepcopy(doc)
    for k in CRUST_KEYS:
        d.get("inputs", {}).pop(k, None)
        d.get("units", {}).pop(k, None)
    with tempfile.TemporaryDirectory() as td:
        f = Path(td) / Path(where).name
        f.write_text(yaml.safe_dump(d, allow_unicode=True, sort_keys=False), encoding="utf-8")
        got = from_v1.load_v1(str(f))
    return got[0] if isinstance(got, tuple) else got


def load_file_without_crust(path) -> object:
    """load_without_crust on the v1 body file at `path` (its basename kept for the load's notes)."""
    return load_without_crust(yaml.safe_load(Path(path).read_text(encoding="utf-8")), Path(path).name)


def solve_i_options(route: str = "legacy"):
    """Solve (i)'s frozen Options: default, with silicate_records on for the record route (D1-a). One source for this
    tool and for R-mid's recompute (crust_x0_mid, note 4)."""
    return context.Options(silicate_records=route == "records")


def solve_i(doc: dict, where: str = "crust_x0", route: str = "legacy"):
    """(x0, Answer) of the body without its crust, or (None, the Refusal / NoAnswer); `route` «records» solves with
    silicate_records on (crust record-route D1-a). The crust-free body has no x₀ block, so the solve's x₀ route guard
    never applies to it."""
    body = load_without_crust(doc, where)
    if isinstance(body, result.Refusal):
        return None, body
    out = sv.solve(body, solve_i_options(route))
    ans, x = out if isinstance(out, tuple) else (out, None)
    if not isinstance(ans, result.Answer):
        return None, ans
    return float(x), ans


def views_of(doc: dict, where: str = "crust_x0"):
    """solve.views_stamp of the record-route views solve (i) reads (zero-solve: the views are built, nothing is solved),
    or the Refusal of the registry or of a view. Mars to the record, directing P2: a registry refusal is returned by
    name, as crust_x0_mid.key_terms does, never turned into registry=None (whose bare views on a record core refuse,
    and whose {} --check reported as a stale block)."""
    body = load_without_crust(doc, where)
    if isinstance(body, result.Refusal):
        return {}
    opt = solve_i_options("records")
    reg = sv.registry_for(body, opt)
    if isinstance(reg, result.Refusal):
        return reg
    views = sv._views(body, registry=reg, silicate=True)
    if isinstance(views, result.Refusal):
        return views
    return sv.views_stamp(views)


def block(x0: float, ans, route: str = "legacy", views=None) -> str:
    sid = next(q.provenance.solver.solve_id for q in ans.quantities)
    tree = subprocess.run(["git", "-C", str(TREE), "rev-parse", "--short", "HEAD"], capture_output=True, text=True).stdout.strip()
    opts = "Options default (crust step 3)" if route == "legacy" else "Options silicate_records on (crust record-route D1-a)"
    body = {"value": x0, "grade": "derived",
            "source": f"solver/crust_x0.py solve (i) solve_id {sid} · tree {tree} · {opts} · platform {this_platform()}",
            "counter_evidence_searched": "none: x0 is this body's own no-crust closure value, computed from its declarations"}
    if route == "records":
        body["views"] = dict(views or {})
    return yaml.safe_dump({X0_KEY[route]: body}, allow_unicode=True, sort_keys=False)


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    check = "--check" in argv
    if check:
        argv.remove("--check")
    route = "legacy"
    if "--route" in argv:
        i = argv.index("--route")
        route = argv[i + 1] if i + 1 < len(argv) else ""
        del argv[i:i + 2]
        if route not in X0_KEY:
            print(__doc__)
            return 2
    if len(argv) != 1:
        print(__doc__)
        return 2
    path = Path(argv[0])
    doc = yaml.safe_load(path.read_text(encoding="utf-8"))
    dv = None
    if check:                                   # the declaration and its platform are read before any solve
        declared = doc.get("inputs", {}).get(X0_KEY[route])
        dv = declared.get("value") if isinstance(declared, dict) else declared
        if dv is None:
            print(f"STOP: the body declares no {X0_KEY[route]}")
            return 1
        m = PLATFORM_RE.search(str(declared.get("source", "")) if isinstance(declared, dict) else "")
        if m is None:
            print("STOP: crust_inversion_x0's source names no platform; the check cannot tell which line holds "
                  "(re-declare with this tool)")
            return 2
        decl_plat = m.group(1)
    views = views_of(doc, str(path)) if route == "records" else None
    if isinstance(views, result.Refusal):      # P2: the cause by name, not a «stale» DIFFER or a block with no views
        print(f"STOP: the record-route views refused: {views.id} {dict(views.evidence)}"[:400])
        return 1
    if check and route == "records":           # the stamp first, zero-solve: a stale block is DIFFER before any solve
        dviews = declared.get("views") if isinstance(declared, dict) else None
        if dviews != views:
            print(f"DIFFER: declared views {dviews!r} vs this tree's {views!r} (the block is stale; reprint it)")
            return 1
    x0, ans = solve_i(doc, str(path), route)
    if x0 is None:
        print(f"STOP: solve (i) gave no Answer: {getattr(ans, 'id', type(ans).__name__)} {getattr(ans, 'text', '')}"[:400])
        return 1
    if not check:
        print(block(x0, ans, route, views), end="")
        return 0
    rc, line = machine_verdict(float(dv), x0, decl_plat, this_platform())
    print(line + (" · views equal" if route == "records" and rc == 0 else ""))
    return rc

if __name__ == "__main__":
    raise SystemExit(main())
