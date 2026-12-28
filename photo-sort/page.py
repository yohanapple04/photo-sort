"""결과 화면. 이 컴퓨터 안에서만 열리고(127.0.0.1), 주소에 든 임의의 열쇠가 있어야 누를 수 있다."""
import http.server, json, os, pathlib, secrets, shutil, subprocess, sys, threading, time, urllib.parse, webbrowser
HERE = pathlib.Path(__file__).parent


def serve(work, load, no_open=False):
    items = load("result.json") or sys.exit("먼저 classify 를 실행하세요")
    key, files = secrets.token_urlsafe(12), {m["file"] for m in items}
    keep = ("file", "album", "group", "keep", "size", "t")
    data = json.dumps({"from": load("source.json")["from"], "applied": (work / "made.json").exists(), "items": [{k: m[k] for k in keep if k in m} for m in items]}, ensure_ascii=False)

    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a): pass
        def out(self, code, body, kind="application/json; charset=utf-8"):
            b = body if isinstance(body, bytes) else body.encode("utf8")
            self.send_response(code); self.send_header("Content-Type", kind); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
        def do_GET(self):
            p = urllib.parse.unquote(self.path)
            if p == f"/{key}/": self.out(200, (HERE / "page.html").read_bytes(), "text/html; charset=utf-8")
            elif p == f"/{key}/data": self.out(200, data)
            elif p.startswith(f"/{key}/") and p[len(key) + 2:] in files: self.out(200, (work / p[len(key) + 2:]).read_bytes(), "image/jpeg")
            else: self.out(404, "{}")
        def do_POST(self):
            if self.path == f"/{key}/keep":
                if (work / "made.json").exists(): os.replace(work / "made.json", work / f"kept-{int(time.time())}.json")
                shutil.rmtree(work / "browser-profile", ignore_errors=True)   # 아이폰+윈도우: 로그인 정보가 든 브라우저 폴더
                self.out(200, '{"ok": true}'); print("이대로 두기 선택됨", flush=True)
            elif self.path == f"/{key}/undo":
                r = subprocess.run([sys.executable, str(HERE / "run.py"), "undo"], capture_output=True, text=True, encoding="utf8", errors="replace")
                self.out(200, json.dumps({"ok": r.returncode == 0, "msg": (r.stdout + r.stderr)[-600:]}, ensure_ascii=False)); print("되돌리기 선택됨:", r.stdout, r.stderr, flush=True)
                if r.returncode: return
            else: return self.out(404, "{}")
            threading.Timer(600, s.shutdown).start()   # 결정한 뒤에도 10분은 화면을 볼 수 있게 둔다
    s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H); url = f"http://127.0.0.1:{s.server_port}/{key}/"
    print("결과 화면:", url, flush=True)
    if not no_open: webbrowser.open(url)
    s.serve_forever()
