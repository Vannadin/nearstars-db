# 점 진행 줄(점 시작·점 끝)만 쓰는 기록 전용 모듈 — 값·상태를 못 바꾸므로 떨어짐 집합·파생 도장·oracle 고정의 닫힘 밖(OUTPUT_ONLY)
"""Recording only: the «점 시작» / «점 끝» lines of parallel_points (closure-split design ac5e2e68 §2, pfn-1).

Everything here is checked by solver/tests/test_output_only.py (g1-g6): a leaf importing only os, sys and time; no try,
no raise, no return value; the label enters a line only by "".join of this module's constants and the label; sys.stdout
is looked up at call time. ES-f6 (d) post-freeze note 1: one write per line, then flush, cut under PIPE_BUF.
"""
import os
import sys
import time

#: POSIX PIPE_BUF is 512 bytes on macOS (4096 on Linux); a line is cut to fit under it with its newline
LINE_MAX_BYTES = 500
START_MARK = "점 시작"
END_MARK = "점 끝"
SEP = " — "
CUT_MARK = "…"
NEWLINE = "\n"


def say(line):
    """One write of at most LINE_MAX_BYTES (+ newline), then flush; only a job repr can make a line long."""
    b = "".join([line]).encode("utf-8")          # join first: an exact str, so no method of a str subclass runs
    text = "".join([line, NEWLINE])
    if len(b) > LINE_MAX_BYTES:
        text = "".join([b[:LINE_MAX_BYTES - 3].decode("utf-8", "ignore"), CUT_MARK, NEWLINE])
    sys.stdout.write(text)
    sys.stdout.flush()


def started(label):
    """«점 시작 — <label> · pid N · HH:MM:SS»; label is a str the caller built (repr of the job's first element)."""
    say("".join([START_MARK, SEP, label, f" · pid {os.getpid()} · {time.strftime('%H:%M:%S')}"]))


def ended(label, seconds):
    """«점 끝 — <label> · S.s s»; seconds is the caller's time.time() - t0."""
    say("".join([END_MARK, SEP, label, f" · {seconds:.1f} s"]))


def line_buffered():
    """ES-f6 (d1): each forked worker writes stdout line by line; the caller keeps today's handler around this call."""
    sys.stdout.reconfigure(line_buffering=True)
