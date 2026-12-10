# 독립 점 여러 개를 프로세스 풀로 풀어 돌려주는 엔진 공용 도우미 (structure-grid 덧붙임 44)
"""Solve independent points in a process pool and return the results in input order.

`solve_points(fn, jobs, pool)` calls ``fn(*job)`` for each job, after `process_state.reset()` — the same
rule in a worker and in this process, so the answer does not depend on which points a process solved
before. Workers are forked (the solver closure is inherited, not pickled); ``fn`` must return something
picklable. With one job or ``pool <= 1`` everything runs here under the same rule.
"""
from __future__ import annotations

import os
import sys
import time

import process_state

_FN = None


#: POSIX PIPE_BUF is 512 bytes on macOS (4096 on Linux); a line is cut to fit under it with its newline
LINE_MAX_BYTES = 500


def _say(line):
    """ES-f6 (d) post-freeze note 1: one write per line, then flush. Under PYTHONUNBUFFERED (check.sh's pool steps) print()
    writes the text and its newline in two calls, so two forked workers could interleave inside a line (gate run 3 at
    22e1c5a4). One write(2) of at most PIPE_BUF bytes to a pipe is atomic, so the line is cut to LINE_MAX_BYTES first
    (only a job repr can make it long)."""
    b = line.encode("utf-8")
    if len(b) > LINE_MAX_BYTES:
        line = b[:LINE_MAX_BYTES - 3].decode("utf-8", "ignore") + "…"
    sys.stdout.write(line + "\n")
    sys.stdout.flush()


def _one(job):
    """ES-f6 (d1): a start and an end line per job, flushed — output only, no value or decision reads them."""
    process_state.reset()
    t0 = time.time()
    _say(f"점 시작 — {job[0]!r} · pid {os.getpid()} · {time.strftime('%H:%M:%S')}")
    try:
        return _FN(*job)
    finally:
        _say(f"점 끝 — {job[0]!r} · {time.time() - t0:.1f} s")


def _line_buffered():
    """ES-f6 (d1): each forked worker writes stdout line by line (block buffering hid a 5.7 h point until exit)."""
    try:
        sys.stdout.reconfigure(line_buffering=True)
    except (AttributeError, ValueError):
        pass


def solve_points(fn, jobs, pool: int):
    global _FN
    _FN = fn
    jobs = list(jobs)
    if len(jobs) <= 1 or pool <= 1:
        return [_one(j) for j in jobs]
    import multiprocessing as mp
    with mp.get_context("fork").Pool(min(pool, len(jobs)), initializer=_line_buffered) as p:
        return p.map(_one, jobs, chunksize=1)
