# 놀이터 v2 서버 — 페이지를 내주고, 풀이를 자식 프로세스(자기 세션·pgid)로 하나씩 돌리며, 멈춤은 그 pgid 만 죽인다
"""python3 server.py [--port 8766] [--open]. Endpoints: GET / (page), GET /api/bodies, GET /api/status,
POST /api/solve {"body": kind, "inputs": {...}}, POST /api/stop. One solve at a time; the worker is run_one.py in its
own session, so stop = killpg of that child's own group (TERM, then KILL after 3 s)."""
import argparse
import json
import os
import signal
import subprocess
import sys
import tempfile
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent.parent          # worktree root (solver/, engine/)
sys.path.insert(0, str(HERE))
sys.path[1:1] = [str(ROOT), str(ROOT / "engine")]   # 편집기용 solver 표·천체 읽기 (풀이는 자식 프로세스)
os.chdir(ROOT)
import bodies  # noqa: E402

VOCAB = None                               # solver 의 선택지 표 (main 에서 한 번 읽음)

LOCK = threading.Lock()
JOB = {"state": "idle"}                    # idle | running | done | stopped
LIVE = {}                                  # 실시간 보기: 일꾼의 .live 파일을 이어 읽은 상태 (머리·마지막 패스·패스별 x/R/F)
HISTORY = []                               # 최근 풀이 6개 (비교용): {n, spec, result}
SCRATCH = Path(tempfile.mkdtemp(prefix="pg2-"))


def _env():
    env = dict(os.environ)
    env.update(PYTHONPATH=f"{ROOT}:{ROOT / 'engine'}", PYTHONDONTWRITEBYTECODE="1", OMP_NUM_THREADS="1")
    env.setdefault("NEARSTARS_ARTIFACTS", str(Path.home() / "Desktop/NearStars-artifacts"))
    env.setdefault("NEARSTARS_EXTERNAL", str(Path.home() / "Desktop/NearStars-external"))
    return env


def _watch(proc, out, n):
    proc.wait()
    with LOCK:
        if JOB.get("n") != n or JOB["state"] == "stopped":
            return
        try:
            JOB["result"] = json.loads(out.read_text())
        except Exception as e:
            JOB["result"] = {"type": "error", "text": f"worker exited {proc.returncode} without a result ({e})"}
        JOB["state"] = "done"
        JOB["ended"] = time.time()
        HISTORY.append({"n": n, "spec": JOB["spec"], "result": JOB["result"]})
        del HISTORY[:-6]


def submit(spec):
    with LOCK:
        if JOB["state"] == "running":
            return 409, {"error": "a solve is already running; stop it first"}
        n = JOB.get("n", 0) + 1
        sp, out = SCRATCH / f"spec{n}.json", SCRATCH / f"out{n}.json"
        sp.write_text(json.dumps(spec))
        proc = subprocess.Popen([sys.executable, str(HERE / "run_one.py"), str(sp), str(out)], cwd=ROOT, env=_env(),
                                start_new_session=True)
        JOB.clear()
        JOB.update(state="running", n=n, spec=spec, started=time.time(), pid=proc.pid, proc=proc)
        LIVE.clear()
        LIVE.update(path=Path(str(out) + ".live"), off=0, layers=None, last=None, trail=[], n=n)
    threading.Thread(target=_watch, args=(proc, out, n), daemon=True).start()
    return 200, {"ok": True, "n": n}


def stop():
    with LOCK:
        if JOB["state"] != "running":
            return 200, {"ok": False, "why": "nothing running"}
        proc = JOB["proc"]
        JOB["state"] = "stopped"
        JOB["ended"] = time.time()
    pgid = proc.pid                       # start_new_session: the child leads its own group
    try:
        os.killpg(pgid, signal.SIGTERM)
        try:
            proc.wait(3)
        except subprocess.TimeoutExpired:
            os.killpg(pgid, signal.SIGKILL)
            proc.wait()
    except ProcessLookupError:
        pass
    return 200, {"ok": True, "killed_pgid": pgid}


def _read_live():
    p = LIVE.get("path")
    if not p or not p.exists():
        return
    with open(p, "rb") as fh:
        fh.seek(LIVE["off"])
        raw = fh.read()
    cut = raw.rfind(b"\n") + 1
    LIVE["off"] += cut
    for line in raw[:cut].decode("utf-8").splitlines():
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        if "layers" in rec and "pass" not in rec:
            LIVE["layers"] = rec["layers"]
        elif "pass" in rec:
            LIVE["trail"].append({k: rec.get(k) for k in ("pass", "x", "R", "F", "stop")})
            if "profiles" in rec:
                LIVE["last"] = rec


def status():
    with LOCK:
        d = {k: v for k, v in JOB.items() if k != "proc"}
        if LIVE:
            try:
                _read_live()
            except OSError:
                pass
            d["live"] = {"layers": LIVE.get("layers"), "last": LIVE.get("last"), "trail": LIVE.get("trail", [])[-400:],
                         "passes": len(LIVE.get("trail", []))}
    if "started" in d:
        d["elapsed_s"] = (d.get("ended") or time.time()) - d["started"]
    return d


#: static files of the page (uPlot) and the chart sample: a fixed list, no path from the request reaches the disk
SAMPLE_FILES = {
    "/vendor/uplot/uPlot.iife.min.js": ("vendor/uplot/uPlot.iife.min.js", "text/javascript; charset=utf-8"),
    "/vendor/uplot/uPlot.min.css": ("vendor/uplot/uPlot.min.css", "text/css; charset=utf-8"),
    "/samples/earth.json": ("samples/earth.json", "application/json"),
    "/samples/water.json": ("samples/water.json", "application/json"),
}


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, obj, ctype="application/json"):
        b = obj if isinstance(obj, bytes) else json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        if self.path in ("/", "/index.html"):
            return self._send(200, (HERE / "index.html").read_bytes(), "text/html; charset=utf-8")
        if self.path == "/sample":                 # 도표 견본 (채택 전, 따로 지울 수 있음)
            return self._send(200, (HERE / "chart_sample.html").read_bytes(), "text/html; charset=utf-8")
        if self.path in SAMPLE_FILES:
            f, ctype = SAMPLE_FILES[self.path]
            return self._send(200, (HERE / f).read_bytes(), ctype)
        if self.path == "/api/bodies":
            return self._send(200, {"bulk_starts": bodies.BULK_STARTS, "bulk_missing": bodies.BULK_MISSING,
                                    "presets": bodies.PRESETS, "quick": bodies.QUICK, "options": bodies.OPTIONS,
                                    "not_offered": bodies.NOT_OFFERED, "vocab": VOCAB})
        if self.path == "/api/history":
            with LOCK:
                return self._send(200, list(HISTORY))
        if self.path == "/api/status":
            return self._send(200, status())
        self._send(404, {"error": "not found"})

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        data = json.loads(self.rfile.read(n) or b"{}")
        if self.path == "/api/describe":          # 편집기 채우기: 미리 정한 천체 + 빠른 칸을 solver 가 읽는 값으로
            try:
                return self._send(200, bodies.describe(bodies.preset(data["preset"], data.get("quick", {}))))
            except Exception as e:
                return self._send(400, {"error": f"{type(e).__name__}: {e}"})
        if self.path == "/api/precheck":           # 닫힘 후보별로 solver 의 풀이 전 단계만 (적분 없음)
            try:
                return self._send(200, {k: bodies.precheck(v) for k, v in data["specs"].items()})
            except Exception as e:
                return self._send(400, {"error": f"{type(e).__name__}: {e}"})
        if self.path == "/api/bulk_start":         # 전체 조성 시작값 (solver 시험 픽스처)
            try:
                return self._send(200, bodies.bulk_start(data["start"]))
            except Exception as e:
                return self._send(400, {"error": f"{type(e).__name__}: {e}"})
        if self.path == "/api/bulk_preview":       # solver 의 partition 계획 + validate 결과 (풀이 없음)
            try:
                return self._send(200, bodies.bulk_preview(data))
            except Exception as e:
                return self._send(400, {"error": f"{type(e).__name__}: {e}"})
        if self.path == "/api/solve":
            if data.get("mode") == "bulk":
                return self._send(*submit({"mode": "bulk", "bulk": data.get("bulk"), "options": data.get("options"),
                                              "meta": data.get("meta")}))
            if data.get("preset") not in bodies.PRESETS:
                return self._send(400, {"error": f"preset not offered: {data.get('preset')}"})
            return self._send(*submit({k: data.get(k) for k in ("preset", "quick", "layers", "body", "options", "meta", "core_t")}))
        if self.path == "/api/stop":
            return self._send(*stop())
        self._send(404, {"error": "not found"})


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8766)
    ap.add_argument("--open", action="store_true")
    a = ap.parse_args()
    global VOCAB
    VOCAB = bodies.vocab()
    srv = ThreadingHTTPServer(("127.0.0.1", a.port), H)
    url = f"http://127.0.0.1:{a.port}/"
    print(f"playground v2 at {url}", flush=True)
    def _bye(*_):                          # 서버가 끝나면 돌던 풀이(자기 pgid)도 함께 끝낸다
        stop()
        os._exit(0)
    signal.signal(signal.SIGTERM, _bye)
    signal.signal(signal.SIGHUP, _bye)
    if a.open:
        webbrowser.open(url)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        stop()


if __name__ == "__main__":
    main()
