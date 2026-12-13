#!/usr/bin/env bash
# 풀 무게 예산(GATE_POOL_BUDGET) 시험 — check.sh 의 풀 함수 본문을 그대로 뽑아, 무게 표가 있는 가짜 단계들이 겹친 무게 합을 예산 안에 두는지·모르는 단계가 표의 최대 무게를 받는지·예산이 없으면 [POOL-W] 없이 개수만 보는지 묻는다
set -u
here=$(cd "$(dirname "$0")" && pwd)
src=${GATE_CHECK_SH:-$here/check.sh}          # 변형 시험이 다른 check.sh 를 넘길 수 있다
fn() { awk -v n="$1" '$0 ~ "^"n"\\(\\) \\{" {f=1} f{print} f&&/^}/{exit}' "$src"; }
body=""
for f in _measure _cost_fields _gate_bound _pool_drain _pool_alive _tree_leaves _pool_reap_live _pool_barrier _pool_weight _pool_wsum _pool_launch; do
  b=$(fn "$f"); [ -n "$b" ] || { echo "  [FAIL] check.sh 에서 $f 를 못 찾음"; exit 1; }
  body="$body
$b"
done
fmt=$(grep -m1 '^_GNU_TIME_FMT=' "$src"); [ -n "$fmt" ] || { echo "  [FAIL] _GNU_TIME_FMT 없음"; exit 1; }
py=${GATE_PY:-python3}
work=$(mktemp -d); trap 'rm -rf "$work"' EXIT
printf 'test_a\t3\ntest_b\t3\ntest_c\t2\n' > "$work/weights.tsv"
# 단계 하나: 시작·끝 시각(ns)과 자기 무게를 spans 파일에 적고 잔다
cat > "$work/stepper.py" <<'PY'
import os, sys, time
w, out = sys.argv[1], sys.argv[2]
t0 = time.time_ns(); time.sleep(1.2); t1 = time.time_ns()
with open(out, "a") as f:
    f.write(f"{t0} {t1} {w}\n")
PY
scenario() {   # scenario <이름> <예산 또는 빈칸>
  local tag=$1 budget=$2
  cat > "$work/run-$tag.sh" <<RUN
set -u
$fmt
_GATE_OS=\$(uname -s); _GATE_PERF=""; TMPDIR="$work"
unset \$(compgen -v GATE_POOL_)   # the gate exports GATE_POOL_BUDGET / _WEIGHTS: a scenario sets only its own (PC T2 red)
GATE_POOL=6; GATE_BARRIER_MAX=60; GATE_REAP_GRACE=10
$( [ -n "$budget" ] && echo "GATE_POOL_BUDGET=$budget; GATE_POOL_WEIGHTS=$work/weights.tsv" )
_pool_dir=\$(mktemp -d "$work/gate-pool.XXXXXX"); _pool_seq=0; _pool_launched=0; _pool_drained=0; _pool_names=""
_gate_max_s=0; _gate_max_name=""; fail=0
$body
for s in test_a:3 test_b:3 test_c:2 test_unknown:3 test_d1:1 test_d2:1 test_d3:1; do
  _pool_launch "\${s%%:*}" "$py" "$work/stepper.py" "\${s#*:}" "$work/spans-$tag.txt"
done
_pool_barrier; _pool_drain
echo "RESULT fail=\$fail launched=\$_pool_launched drained=\$_pool_drained"
RUN
  bash "$work/run-$tag.sh" > "$work/out-$tag.txt" 2>&1
}
peak() {   # 겹친 무게 합의 최댓값 (spans 파일의 시작·끝 사건을 시간순으로 훑음; 무게 표 없는 예산 없음 판은 개수)
  "$py" - "$1" <<'PY'
import sys
ev = []
for line in open(sys.argv[1]):
    t0, t1, w = line.split()
    ev += [(int(t0), 1, int(w)), (int(t1), 0, -int(w))]
cur = best = 0
for _t, _k, d in sorted(ev):
    cur += d
    best = max(best, cur)
print(best)
PY
}
scenario budget 5
scenario unset ""
# 55 H1 plant: a non-integer weight («2.5») must not switch the budget off — that row reads as unknown (the max, 3)
printf 'test_a\t2.5\ntest_b\t3\ntest_c\t2\n' > "$work/weights.tsv"
scenario frac 5
fails=0
check() { if eval "$2"; then echo "  [PASS] $1"; else echo "  [FAIL] $1"; fails=$((fails+1)); fi; }
ob=$(cat "$work/out-budget.txt"); ou=$(cat "$work/out-unset.txt")
pb=$(peak "$work/spans-budget.txt")
pu_n=$("$py" - "$work/spans-unset.txt" <<'PY'
import sys
ev = []
for line in open(sys.argv[1]):
    t0, t1, _w = line.split()
    ev += [(int(t0), 1, 1), (int(t1), 0, -1)]
cur = best = 0
for _t, _k, d in sorted(ev):
    cur += d; best = max(best, cur)
print(best)
PY
)
check "예산 5: 일곱 단계 모두 띄우고 거둠, fail=0" 'printf "%s\n" "$ob" | grep -qF "RESULT fail=0 launched=7 drained=7"'
check "예산 5: 실제로 겹친 무게 합의 최댓값($pb) ≤ 5" '[ "$pb" -le 5 ]'
check "예산 5: 로그의 [POOL-W] running 이 모두 ≤ 5" '[ -z "$(printf "%s\n" "$ob" | sed -n "s/.*running \([0-9]*\) of budget.*/\1/p" | awk "\$1 > 5")" ] && [ "$(printf "%s\n" "$ob" | grep -c "\[POOL-W\]")" = 7 ]'
check "모르는 단계는 표의 최대 무게 3" 'printf "%s\n" "$ob" | grep -qF "[POOL-W] test_unknown — w 3 "'
check "표에 있는 단계는 제 무게 (test_c w 2)" 'printf "%s\n" "$ob" | grep -qF "[POOL-W] test_c — w 2 "'
check "예산 없음: [POOL-W] 줄이 없음" '! printf "%s\n" "$ou" | grep -qF "[POOL-W]"'
check "예산 없음: 개수 상한 6 까지 겹침(무게를 안 봄; 최댓값 $pu_n)" '[ "$pu_n" -eq 6 ]'
check "예산 없음: 일곱 단계 모두, fail=0" 'printf "%s\n" "$ou" | grep -qF "RESULT fail=0 launched=7 drained=7"'
of=$(cat "$work/out-frac.txt"); pf=$(peak "$work/spans-frac.txt")
check "무게 «2.5»: 겹친 무게 합 최댓값($pf) ≤ 5, 예산이 꺼지지 않음" '[ "$pf" -le 5 ]'
check "무게 «2.5»: 그 단계는 최대 무게 3, running 은 모두 숫자" 'printf "%s\n" "$of" | grep -qF "[POOL-W] test_a — w 3 " && [ "$(printf "%s\n" "$of" | grep -c "running [0-9][0-9]* of budget")" = 7 ]'
[ "$fails" -eq 0 ] || { printf '%s\n' "$ob" | sed 's/^/    budget| /'; printf '%s\n' "$ou" | sed 's/^/    unset| /'; }
[ "$fails" -eq 0 ] && echo "  test_gate_pool_budget — 모두 통과" || echo "  test_gate_pool_budget — 실패 $fails"
exit "$fails"
