#!/usr/bin/env python3
"""빅분기 실기 실습 현황판 · 실행 서버 (내 컴퓨터 전용)

현황판(web/)을 내 컴퓨터에서 열어 주고, 「실행」을 누르면 코드를 진짜 파이썬으로 돌려 결과를 돌려준다.
- 표준 라이브러리만 쓴다. 판다스 등은 venv/ 안의 파이썬이 쓴다.
- 주소에 붙는 열쇠(state/token.txt)가 맞아야 하고, 집 안 네트워크 주소에서 온 요청만 받는다.
- 코드는 임시 폴더에서 60초 제한으로 돌린다. 맥에서는 인터넷과 폴더 밖 쓰기를 막은 격리 상태로 돌린다.
"""
import hmac
import http.server
import ipaddress
import json
import os
import platform
import re
import secrets
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse

HERE = os.path.dirname(os.path.realpath(__file__))
WEB = os.path.join(HERE, "web")
STATE = os.path.join(HERE, "state")
RUNS = os.path.join(STATE, "runs")
PORT = int(os.environ.get("BDA_PORT", "8765"))
BIND = os.environ.get("BDA_BIND", "0.0.0.0")
PY = os.environ.get("BDA_PYTHON") or os.path.join(HERE, "venv", "bin", "python")
ALLOW_UNSANDBOXED = os.environ.get("BDA_ALLOW_UNSANDBOXED") == "1"
TIME_LIMIT = 60            # 실제 시험의 실행 제한과 같다
MAX_OUT = 200_000          # 화면에 돌려주는 출력의 최대 크기(바이트)
MAX_BODY = 300_000
COOKIE = "bda_k"
CGNAT = ipaddress.ip_network("100.64.0.0/10")     # 테일스케일 같은 사설 연결이 쓰는 대역
PID_RE = re.compile(r"^[0-9]-[0-9]{2}$")
TYPES = {".html": "text/html; charset=utf-8", ".json": "application/json; charset=utf-8", ".csv": "text/csv; charset=utf-8"}

run_lock = threading.Lock()
progress_lock = threading.Lock()
info = {"python": "", "packages": {}, "sandbox": "none"}
problems = {}


def load_token():
    os.makedirs(STATE, exist_ok=True)
    path = os.path.join(STATE, "token.txt")
    if not os.path.exists(path):
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(secrets.token_urlsafe(18))
    return open(path).read().strip()


def client_allowed(addr):
    try:
        ip = ipaddress.ip_address(addr.split("%")[0])
    except ValueError:
        return False
    if getattr(ip, "ipv4_mapped", None):
        ip = ip.ipv4_mapped
    return ip.is_loopback or ip.is_private or ip.is_link_local or (ip.version == 4 and ip in CGNAT)


# ---------- 격리(맥 전용) ----------
def sb_quote(path):
    return '"' + path.replace("\\", "\\\\").replace('"', '\\"') + '"'


def sandbox_profile(level, run_dir, base_prefix):
    home = os.path.realpath(os.path.expanduser("~"))
    lines = ["(version 1)", "(allow default)", "(deny network*)", "(deny file-write*)",
             "(allow file-write* (subpath %s) (literal \"/dev/null\") (literal \"/dev/dtracehelper\"))" % sb_quote(os.path.realpath(run_dir))]
    if level == "strict":      # 내 홈 폴더의 다른 파일은 읽지도 못하게 한다
        lines += ["(deny file-read* (subpath %s))" % sb_quote(home),
                  "(allow file-read-metadata (subpath %s))" % sb_quote(home),
                  "(allow file-read* (subpath %s) (subpath %s))" % (sb_quote(HERE), sb_quote(os.path.realpath(base_prefix)))]
    return "\n".join(lines)


def wrap(cmd, run_dir):
    level = info["sandbox"]
    if level in ("strict", "basic"):
        return ["/usr/bin/sandbox-exec", "-p", sandbox_profile(level, run_dir, info["base_prefix"])] + cmd
    return cmd


SELF_TEST = r'''
import os, socket, sys
import numpy, pandas, scipy.stats, sklearn.ensemble, statsmodels.formula.api
pandas.DataFrame({"pred": [1]}).to_csv("result.csv", index=False)
net = "open"
try:
    socket.create_connection(("1.1.1.1", 53), timeout=1.5).close()
except Exception:
    net = "blocked"
out = "open"
try:
    open(os.path.join(sys.argv[1], ".bda_write_probe"), "w").close()
    os.remove(os.path.join(sys.argv[1], ".bda_write_probe"))
except Exception:
    out = "blocked"
print("SELFTEST", net, out)
'''


def pick_sandbox():
    """맥에서는 격리가 실제로 되는지 돌려 보고 정한다. 다른 운영체제에서는 격리가 없다."""
    if platform.system() != "Darwin" or not os.path.exists("/usr/bin/sandbox-exec"):
        return "none"
    for level in ("strict", "basic"):
        tmp = tempfile.mkdtemp(prefix="selftest-", dir=RUNS)
        try:
            info["sandbox"] = level
            with open(os.path.join(tmp, "main.py"), "w") as f:
                f.write(SELF_TEST)
            r = subprocess.run(wrap([PY, "-I", "-B", "-X", "utf8", "main.py", STATE], tmp), cwd=tmp, env=child_env(tmp),
                               capture_output=True, text=True, timeout=120)
            if r.returncode == 0 and "SELFTEST blocked blocked" in r.stdout and os.path.exists(os.path.join(tmp, "result.csv")):
                return level
            print("[격리 시험 %s 실패] %s %s" % (level, r.stdout.strip()[-300:], r.stderr.strip()[-600:]), flush=True)
        except Exception as e:      # noqa: BLE001
            print("[격리 시험 %s 오류] %r" % (level, e), flush=True)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    return "none"


def child_env(run_dir):
    return {"PATH": "/usr/bin:/bin", "HOME": run_dir, "TMPDIR": run_dir, "LANG": "en_US.UTF-8", "PYTHONDONTWRITEBYTECODE": "1",
            "MPLBACKEND": "Agg", "MPLCONFIGDIR": run_dir, "JOBLIB_TEMP_FOLDER": run_dir, "OMP_NUM_THREADS": "4"}


# ---------- 코드 실행 ----------
def execute(cmd, cwd, env, limit):
    """출력을 MAX_OUT까지만 모으고, 제한 시간을 넘기면 프로세스 묶음째 멈춘다."""
    proc = subprocess.Popen(cmd, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            start_new_session=True)
    state = {"timed_out": False}

    def kill():
        state["timed_out"] = True
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except OSError:
            pass

    timer = threading.Timer(limit, kill)
    timer.start()
    chunks, size, cut = [], 0, False
    try:
        while True:
            chunk = proc.stdout.read1(65536)
            if not chunk:
                break
            if size < MAX_OUT:
                chunks.append(chunk[:MAX_OUT - size])
                size += len(chunks[-1])
                cut = cut or len(chunk) > len(chunks[-1])
            else:
                cut = True
        proc.wait()
    finally:
        timer.cancel()
        try:
            os.killpg(proc.pid, signal.SIGKILL)      # 남은 자식 프로세스 정리
        except OSError:
            pass
    return b"".join(chunks).decode("utf-8", "ignore" if cut else "replace"), proc.returncode, state["timed_out"], cut


def run_code(code, pid, submit):
    if info["sandbox"] == "none" and not ALLOW_UNSANDBOXED:
        return {"error": "격리 환경을 만들지 못해 실행을 막아 두었습니다. 설치 기록(state/server.log)을 확인하세요."}
    if not run_lock.acquire(blocking=False):
        return {"error": "다른 코드가 실행 중입니다. 끝난 뒤 다시 눌러 주세요."}
    run_dir = tempfile.mkdtemp(prefix="run-", dir=RUNS)
    try:
        os.makedirs(os.path.join(run_dir, "data"))
        for name in os.listdir(os.path.join(WEB, "data")):
            if name.endswith(".csv") and not name.endswith("_answer.csv"):       # 정답 파일은 실행 폴더에 두지 않는다
                shutil.copy(os.path.join(WEB, "data", name), os.path.join(run_dir, "data", name))
        with open(os.path.join(run_dir, "main.py"), "w", encoding="utf-8") as f:
            f.write(code)
        t0 = time.time()
        out, rc, timed_out, cut = execute(wrap([PY, "-I", "-B", "-X", "utf8", "-u", "main.py"], run_dir), run_dir, child_env(run_dir), TIME_LIMIT)
        seconds = round(time.time() - t0, 1)
        for prefix in {run_dir + os.sep, os.path.realpath(run_dir) + os.sep}:    # 오류 문구에 내 컴퓨터 경로가 드러나지 않게
            out = out.replace(prefix, "")
        made = sorted(n for n in os.listdir(run_dir) if n not in ("main.py", "data") and not n.startswith("."))[:10]
        res = {"output": out, "exit_code": rc, "timed_out": timed_out, "truncated": cut, "seconds": seconds, "limit": TIME_LIMIT, "files": made}
        p = problems.get(pid)
        if submit and p and p.get("kind") == 2 and not timed_out:
            res["grade"] = grade(run_dir, p)
        return res
    finally:
        shutil.rmtree(run_dir, ignore_errors=True)
        run_lock.release()


def grade(run_dir, p):
    ans = os.path.join(WEB, "data", os.path.basename(p["answer_file"]))
    try:
        r = subprocess.run([PY, "-I", "-X", "utf8", os.path.join(HERE, "grade.py"), run_dir, ans, p["target"], p["metric_key"], str(p["n_test"])],
                           capture_output=True, text=True, timeout=60, env={"PATH": "/usr/bin:/bin", "HOME": run_dir})
        return json.loads(r.stdout.strip().splitlines()[-1])
    except Exception as e:      # noqa: BLE001
        return {"error": "채점하지 못했습니다: %s" % type(e).__name__}


# ---------- 진도 저장 ----------
def progress_path():
    return os.path.join(STATE, "progress.json")


def read_progress():
    try:
        with open(progress_path(), encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_progress(pid, rec):
    with progress_lock:
        data = read_progress()
        old = data.get(pid) or {}
        if (rec.get("t") or 0) >= (old.get("t") or 0):
            data[pid] = rec
            tmp = progress_path() + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False)
            os.replace(tmp, progress_path())
        return data[pid]


# ---------- HTTP ----------
class Handler(http.server.BaseHTTPRequestHandler):
    server_version = "bda-runner"
    sys_version = ""
    timeout = 30
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):      # 주소의 열쇠와 코드 내용은 기록하지 않는다
        sys.stderr.write("%s %s %s\n" % (time.strftime("%m-%d %H:%M:%S"), self.command, urllib.parse.urlsplit(self.path).path))

    def send(self, code, body=b"", ctype="application/json; charset=utf-8", headers=()):
        if isinstance(body, (dict, list)):
            body = json.dumps(body, ensure_ascii=False).encode("utf-8")
        elif isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        for k, v in headers:
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def cookie_ok(self):
        for part in (self.headers.get("Cookie") or "").split(";"):
            k, _, v = part.strip().partition("=")
            if k == COOKIE and hmac.compare_digest(v, self.server.token):
                return True
        return False

    def gate(self):
        if not client_allowed(self.client_address[0]):
            self.send(403, "집 안 네트워크에서만 열 수 있습니다.", "text/plain; charset=utf-8")
            return False
        return True

    def do_GET(self):
        if not self.gate():
            return
        url = urllib.parse.urlsplit(self.path)
        if not self.cookie_ok():
            key = urllib.parse.parse_qs(url.query).get("k", [""])[0]
            if url.path == "/" and key and hmac.compare_digest(key, self.server.token):
                cookie = "%s=%s; Max-Age=31536000; Path=/; HttpOnly; SameSite=Lax" % (COOKIE, self.server.token)
                self.send(302, b"", headers=[("Location", "/"), ("Set-Cookie", cookie)])
            else:
                self.send(403, "열쇠가 붙은 주소로 한 번 열어야 합니다. 설치할 때 나온 주소(…/?k=…)를 쓰세요.", "text/plain; charset=utf-8")
            return
        path = url.path
        if path == "/api/ping":
            self.send(200, {"ok": True, "runner": True, "python": info["python"], "packages": info["packages"], "sandbox": info["sandbox"], "limit": TIME_LIMIT})
        elif path == "/api/progress":
            self.send(200, {"rec": read_progress()})
        else:
            rel = "index.html" if path == "/" else path.lstrip("/")
            full = os.path.realpath(os.path.join(WEB, rel))
            ext = os.path.splitext(full)[1]
            if not full.startswith(WEB + os.sep) or ext not in TYPES or not os.path.isfile(full):
                self.send(404, "없는 주소입니다.", "text/plain; charset=utf-8")
                return
            with open(full, "rb") as f:
                self.send(200, f.read(), TYPES[ext])

    do_HEAD = do_GET

    def do_POST(self):
        if not self.gate():
            return
        # 쿠키 + 전용 머리말 + 같은 출처 확인: 다른 사이트가 몰래 실행을 시킬 수 없게 한다
        origin = self.headers.get("Origin")
        same = origin is None or urllib.parse.urlsplit(origin).netloc == (self.headers.get("Host") or "")
        if not self.cookie_ok() or self.headers.get("X-BDA") != "1" or not same:
            self.send(403, {"error": "허용되지 않은 요청입니다."})
            return
        try:
            n = int(self.headers.get("Content-Length") or "0")
            if n <= 0 or n > MAX_BODY:
                raise ValueError
            body = json.loads(self.rfile.read(n).decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            self.send(400, {"error": "요청이 너무 크거나 형식이 잘못되었습니다."})
            return
        path = urllib.parse.urlsplit(self.path).path
        if path == "/api/run" and isinstance(body.get("code"), str):
            self.send(200, run_code(body["code"], str(body.get("pid") or ""), bool(body.get("submit"))))
        elif path == "/api/progress" and PID_RE.match(str(body.get("id") or "")) and isinstance(body.get("data"), dict):
            self.send(200, {"data": save_progress(body["id"], body["data"])})
        else:
            self.send(404, {"error": "없는 주소입니다."})


class Server(http.server.ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def main():
    token = load_token()
    shutil.rmtree(RUNS, ignore_errors=True)
    os.makedirs(RUNS, exist_ok=True)
    if not os.path.exists(PY):
        sys.exit("파이썬 실행 환경이 없습니다: %s (install.sh를 먼저 실행하세요)" % PY)
    probe = ("import json,sys,importlib.metadata as m\nv={}\n"
             "for n in ['pandas','numpy','scikit-learn','scipy','statsmodels','lightgbm','xgboost']:\n"
             "    try: v[n]=m.version(n)\n    except Exception: pass\n"
             "print(json.dumps({'python':sys.version.split()[0],'packages':v,'base':sys.base_prefix}))")
    got = json.loads(subprocess.run([PY, "-I", "-c", probe], capture_output=True, text=True, timeout=120).stdout)
    info.update(python=got["python"], packages=got["packages"], base_prefix=got["base"])
    info["sandbox"] = pick_sandbox()
    with open(os.path.join(WEB, "problems.json"), encoding="utf-8") as f:
        for p in json.load(f)["problems"]:
            problems[p["id"]] = p
    httpd = Server((BIND, PORT), Handler)
    httpd.token = token
    print("실행 서버 시작: 포트 %d · 파이썬 %s · 격리 %s · 문제 %d개" % (PORT, info["python"], info["sandbox"], len(problems)), flush=True)
    if info["sandbox"] == "none" and not ALLOW_UNSANDBOXED:
        print("격리 환경을 만들지 못했습니다. 화면은 열리지만 코드 실행은 막아 둡니다.", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
