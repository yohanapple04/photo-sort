"""윈도우 시험. 만들어 낸 그림만 쓴다. flow: 분류→모음 그림→답→결과 화면 / edge: 브라우저로 iCloud 로그인 화면 / com: 윈도우 휴대기기 기능 / move: 그 기능으로 실제 드라이브의 사진 옮기기·되돌리기.
쓰는 법: python test_windows.py flow|edge|com|move   (flow 와 edge 는 맥에서도 돈다)"""
import ctypes as C, json, os, pathlib, platform, subprocess, sys, tempfile, time, urllib.error, urllib.request
for s in (sys.stdout, sys.stderr): s.reconfigure(encoding="utf8", errors="replace")
APP = pathlib.Path(os.environ.get("PHOTOSORT_APP") or pathlib.Path(__file__).resolve().parent.parent / "photo-sort"); sys.path.insert(0, str(APP))
# 한국어 윈도우 콘솔처럼 cp949 로 시작한다. run.py 가 스스로 글자를 바로잡아야 통과한다
ENV = {k: v for k, v in os.environ.items() if k != "PYTHONUTF8"} | {"PYTHONIOENCODING": "cp949"}


def run(*a, ok=True):
    r = subprocess.run([sys.executable, str(APP / "run.py"), *a], capture_output=True, env=ENV); out = (r.stdout + r.stderr).decode("utf8")
    print(f"$ run.py {' '.join(a)}\n{out}", flush=True); assert (r.returncode == 0) == ok, r.returncode; return out


def flow():
    from PIL import Image, ImageDraw
    w = pathlib.Path(os.environ.get("PHOTOSORT_HOME") or pathlib.Path.home() / "PhotoSort"); (w / "thumbs").mkdir(parents=True, exist_ok=True)
    assert not (w / "made.json").exists(), "실제 작업 폴더에서는 돌리지 않는다"
    rows = []
    def add(im, t, **k):
        i = len(rows); f = f"thumbs/{i:06d}.jpg"; im.save(w / f, quality=90)
        rows.append({"id": f"내장|DCIM/Camera|한글 {i}.jpg", "file": f, "size": 1000, "shot": False, "t": t, **k})
    def scene(n):
        im = Image.effect_noise((12, 9), 90 + n).resize((480, 360), 3).convert("RGB"); d = ImageDraw.Draw(im)
        d.ellipse((40 + 30 * n, 60, 200 + 30 * n, 260), fill=(20 * n, 200 - 15 * n, 90)); return im
    for n in range(8): add(scene(n), 1.76e9 + n * 9000)
    add(Image.open(w / rows[0]["file"]).copy(), rows[0]["t"] + 5)   # 거의 같은 사진
    add(Image.new("RGB", (360, 640), "white"), 1.76e9 - 9000, shot=True)
    (w / "list.json").write_text(json.dumps(rows, ensure_ascii=False), encoding="utf8"); (w / "source.json").write_text('{"from": "android"}', encoding="utf8")
    result = lambda: {m["id"]: m for m in json.loads((w / "result.json").read_text(encoding="utf8"))}
    assert "삭제 후보: 1장" in run("classify"); R = result(); assert len(R) == 10 and R[rows[9]["id"]]["album"] == "스크린샷"
    run("sheets"); run("sheets", "--all"); num = json.loads((w / "sheets.json").read_text(encoding="utf8"))
    assert len(num) == 9 and Image.open(w / "sheets/001.jpg").size == (1500, 1250)
    (w / "answers.json").write_text(json.dumps({"1": "음식·카페", "2": "미분류"}, ensure_ascii=False), encoding="utf8"); run("answers")
    assert result()[num["1"]]["album"] == "음식·카페"
    p = subprocess.Popen([sys.executable, str(APP / "run.py"), "show", "--no-open"], stdout=subprocess.PIPE, env=ENV)
    try:
        url = p.stdout.readline().decode("utf8").split(": ", 1)[1].strip()
        get = lambda u, **k: urllib.request.urlopen(urllib.request.Request(u, **k), timeout=60).read()
        assert "이대로 두기" in get(url).decode("utf8") and len(json.loads(get(url + "data"))["items"]) == 10 and get(url + "thumbs/000000.jpg")[:2] == b"\xff\xd8"
        for bad in (url.rsplit("/", 2)[0] + "/x/data", url + "list.json", url + "../result.json"):
            try: get(bad); raise AssertionError("막혀야 할 주소가 열림 " + bad)
            except urllib.error.HTTPError as e: assert e.code == 404
        r = json.loads(get(url + "undo", method="POST")); assert not r["ok"] and "되돌릴 것이 없습니다" in r["msg"], r
        (w / "made.json").write_text('{"from": "android", "rows": []}', encoding="utf8")
        assert json.loads(get(url + "keep", method="POST"))["ok"] and not (w / "made.json").exists() and list(w.glob("kept-*.json"))
    finally: p.terminate(); p.wait()
    print("분류→모음 그림→답→결과 화면 OK |", w)


def edge():
    """실제 코드로 브라우저를 열어 로그인 화면까지 간다. 로그인은 하지 않는다."""
    import src_icloud as S
    d = pathlib.Path(tempfile.mkdtemp()); seen = []; real = S.Cloud.close
    def close(c):
        p = c.ctx.pages[0]; seen.append((c.ctx.browser and c.ctx.browser.version, p.url, p.title(), [f.url[:60] for f in p.frames])); real(c)
    S.Cloud.close = close
    try: S.Cloud(d, wait=20); raise AssertionError("로그인 없이 통과함")
    except SystemExit as e: assert "로그인이 확인되지 않았습니다" in str(e), e
    print(seen); assert "icloud.com" in seen[0][1] and "iCloud" in seen[0][2], seen
    S.logout(d); assert not (d / "browser-profile").exists(), "로그인 폴더가 안 지워짐"
    print("브라우저 열기→iCloud 화면→로그인 폴더 지우기 OK")


def com():
    """진짜 윈도우 물건에 값을 넣고 읽어 함수 번호와 자료형이 맞는지 본다."""
    import wpd as W
    from ctypes import byref, c_uint32, c_uint64, c_void_p, c_wchar_p
    print(platform.platform(), platform.win32_edition(), platform.machine()); W.start()
    try: W.new("manager")
    except W.WpdError as e:   # 서버판 윈도우에는 이 기능이 빠져 있을 수 있다. 일반 윈도우면 실패다
        if "Server" not in platform.win32_edition() or e.hr != 0x80040154: raise
        print("::warning::이 서버판 윈도우에는 휴대기기 기능이 없어 com 시험을 못 했습니다"); return
    v = W.new("values"); g, h, n, u = W.guid(W.FOLDER), W.GUID(), c_uint32(), c_uint64()
    v.call(7, (c_void_p, c_wchar_p), byref(W.NAME), "정리_음식·카페"); assert W.text_of(v, W.NAME) == "정리_음식·카페" and W.text_of(v, W.FILENAME) == ""
    v.call(9, (c_void_p, c_uint32), byref(W.key(W.CLI, 3)), 77); v.call(10, (c_void_p, c_void_p), byref(W.key(W.CLI, 3)), byref(n)); assert n.value == 77
    v.call(13, (c_void_p, c_uint64), byref(W.SIZE), 5_000_000_000); v.call(14, (c_void_p, c_void_p), byref(W.SIZE), byref(u)); assert u.value == 5_000_000_000
    v.call(27, (c_void_p, c_void_p), byref(W.TYPE), byref(g)); v.call(28, (c_void_p, c_void_p), byref(W.TYPE), byref(h)); assert bytes(g.b) == bytes(h.b)
    x = W.PROPVARIANT(vt=7, v=W.struct.unpack("Q", W.struct.pack("d", 46357.5))[0]); v.call(5, (c_void_p, c_void_p), byref(W.CREATED), byref(x))
    assert W.date_of(v, W.CREATED) == W.datetime.datetime(2026, 12, 1, 12).timestamp(); v.call(3, (c_void_p,), byref(n)); assert n.value == 5
    k, y = W.new("keys"), W.KEY(); k.call(5, (c_void_p,), byref(W.NAME)); k.call(5, (c_void_p,), byref(W.SIZE)); k.call(3, (c_void_p,), byref(n)); assert n.value == 2
    k.call(4, (c_uint32, c_void_p), 1, byref(y)); assert (y.pid, bytes(y.g.b)) == (W.SIZE.pid, bytes(W.SIZE.g.b))
    c, z = W.new("variants"), W.PROPVARIANT(); b = C.create_unicode_buffer("o한글1"); c.call(5, (c_void_p,), byref(W.PROPVARIANT(vt=31, v=C.addressof(b)))); b.value = "지움"
    c.call(3, (c_void_p,), byref(n)); c.call(4, (c_uint32, c_void_p), 0, byref(z)); assert n.value == 1 and z.vt == 31 and W.take(c_void_p(z.v)) == "o한글1", "Add 가 글자를 복사해 가야 한다"
    W.new("device"); print("연결된 기기:", W.devices()); print("윈도우 휴대기기 기능 OK")


def move():
    """깃허브 윈도우의 빈 'Temp' 드라이브는 휴대기기로도 잡힌다. 그 안의 DCIM 을 폰으로 삼아 읽기→폴더 만들기→옮기기를 진짜로 한다. 폰(MTP)은 아니다.
    드라이브가 '옮기기'를 지원하지 않는다고 스스로 밝히면, 사진을 건드리지 않고 adb 로 넘어가는지를 본다."""
    import hashlib, src_android as S, wpd as W
    from PIL import Image
    from ctypes import byref, c_uint32, c_void_p
    assert os.environ.get("GITHUB_ACTIONS"), "빌린 윈도우에서만 돌린다"
    W.start(); end = time.time() + 40
    while not W.devices() and time.time() < end: time.sleep(2)
    if not W.devices(): print("::warning::이 기계에는 휴대기기로 잡히는 드라이브가 없어 옮기기 시험을 못 했습니다(통과 아님)"); return
    label = W.devices()[0][1]
    def name_of(r): b = C.create_unicode_buffer(261); C.windll.kernel32.GetVolumeInformationW(r, b, 261, None, None, None, None, 0); return b.value
    root = next(pathlib.Path(r) for r in (f"{c}:\\" for c in "DEFGH") if os.path.exists(r) and name_of(r) == label); assert not (root / "DCIM").exists()
    for f in ("Camera", "Screenshots"): (root / "DCIM" / f).mkdir(parents=True)
    for i in range(130):
        n = f"Camera/한글 '사진' ({i}).jpg" if i < 120 else f"Screenshots/Screenshot_20261201_1011{i - 100}.jpg"
        p = root / "DCIM" / n; Image.effect_noise((640, 480), 20 + i).convert("RGB").save(p); os.utime(p, (1.76e9 + i * 60,) * 2)
    (root / "DCIM/Camera/영상.mp4").write_bytes(b"video"); (root / "DCIM/Camera/깨짐.jpg").write_bytes(b"x")
    snap = lambda: {str(p.relative_to(root)): (hashlib.sha256(p.read_bytes()).hexdigest(), int(p.stat().st_mtime)) for p in (root / "DCIM").rglob("*") if p.is_file()}
    before = snap()
    k = W.Device(W.devices()[0][0]).dev.get(6).get(3); n, cmds = c_uint32(), []; k.call(3, (c_void_p,), byref(n))
    for i in range(n.value): y = W.KEY(); k.call(4, (c_uint32, c_void_p), i, byref(y)); cmds.append((bytes(y.g.b), y.pid))
    OM = bytes(W.guid("ef1e43dd-a9ed-4341-8bcc-186192aea089").b); can = (OM, 8) in cmds
    print("이 장치가 지원한다고 밝힌 파일 명령(2 폴더 만들기, 7 지우기, 8 옮기기, 9 복사):", sorted(p for g, p in cmds if g == OM)); assert (OM, 2) in cmds
    class ToAdb(Exception): pass
    def no_adb(*a): raise ToAdb
    S.Adb = no_adb; d = pathlib.Path(tempfile.mkdtemp()); (d / "thumbs").mkdir(); S.scan(d, 0)
    L = json.loads((d / "list.json").read_text(encoding="utf8")); assert len(L) == 130 and sum(m["shot"] for m in L) == 10, len(L)
    shots = [m["id"] for m in L if m["shot"]]; cam = [m["id"] for m in L if not m["shot"]]
    (d / "albums.json").write_text(json.dumps([{"name": "삭제 후보", "ids": cam[:70]}, {"name": "음식·카페", "ids": cam[70:100]}, {"name": "스크린샷", "ids": shots}]), encoding="utf8")
    try: S.apply(d)
    except ToAdb:
        assert not can, "옮기기를 지원하는 장치인데 실패했다"; assert snap() == before, "옮기지 못했는데 사진이 바뀜"
        assert (root / "DCIM/정리_삭제 후보").is_dir() and (d / "made.json").exists(); print("읽기·폴더 만들기 OK, 옮기기 미지원 장치 → 사진 그대로 두고 adb 로 넘어감 OK"); return
    now = snap(); count = lambda f: len(list((root / "DCIM" / f).glob("*.jpg")))
    assert (count("정리_삭제 후보"), count("정리_음식·카페"), count("정리_스크린샷"), count("Camera")) == (70, 30, 10, 21), now.keys()
    assert sorted(now.values()) == sorted(before.values()), "내용이나 날짜가 바뀜"
    S.undo(d); assert snap() == before, "되돌린 뒤가 처음과 다름"; print("윈도우 기본 기능으로 110장 옮기기→되돌리기 OK (내용·날짜 그대로)")


t = time.time(); {"flow": flow, "edge": edge, "com": com, "move": move}[sys.argv[1]](); print(f"{time.time() - t:.0f}초")
