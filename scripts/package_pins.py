# 게이트 머리 검사 — 게이트 파이썬에 설치된 SeaFreeze·mlbspline·lbftd 트리를 기록의 고정값과 대조, 다르면 이름 대고 rc 1 (pkgpin 등록)
"""GATE_PY -I -B scripts/package_pins.py   (check.sh preflight; artifacts pc/pkgpin/registration)

The pins: SeaFreeze from solver/materials/h2o.yaml (the one distinct `eos.library.sha256` of the library-form phases)
and material_library.EVALUATOR_TREES (mlbspline, lbftd). The hash is material_library's own (tree_sha256,
_package_sha256); nothing is re-implemented. One line per package:
  package tree <name> <sha256> OK | NOT THE PIN <pins> | <why it could not be hashed>
rc 0 only when all three are OK and the pin set has exactly three names, each with one pin."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:          # -I drops PYTHONPATH and the script's dir is scripts/
    sys.path.insert(0, str(ROOT))


def pins(ml, h2o=None) -> dict:
    import yaml
    rec = h2o if h2o is not None else yaml.safe_load((ROOT / "solver/materials/h2o.yaml").read_text(encoding="utf-8"))
    out = {"SeaFreeze": {p["eos"]["library"]["sha256"] for p in rec["phases"] if p["eos"].get("form") == "library"}}
    out.update({k: {v} for k, v in ml.EVALUATOR_TREES.items()})
    return out


def check(ml, want: dict) -> tuple[int, list[str]]:
    lines, bad = [], 0
    for name, pin in want.items():
        got = ml.tree_sha256(name) if name == "SeaFreeze" else ml._package_sha256(name, name)
        if isinstance(got, ml.PinStop):
            bad += 1
            lines.append(f"package tree {name} {got.why}")
            continue
        ok = pin == {got}
        bad += not ok
        lines.append(f"package tree {name} {got} " + ("OK" if ok else "NOT THE PIN " + " ".join(sorted(pin))))
    return (1 if bad or len(want) != 3 else 0), lines


def main() -> int:
    from solver import material_library as ml
    rc, lines = check(ml, pins(ml))
    print("\n".join(lines))
    return rc


if __name__ == "__main__":
    sys.exit(main())
