"""안드로이드 + 윈도우: USB 로 연결한 폰의 DCIM 안에 '정리_음식·카페' 같은 폴더를 만들어 사진을 옮긴다.
길이 두 개다. ① 윈도우 기본 기능(WPD), 설치할 것 없음 → ② 폰이 '옮기기'를 지원하지 않으면 구글 adb.
지우거나 덮어쓰는 명령은 없다. 같은 이름이 있으면 건너뛴다. 옮기기 전에 기록부터 남겨 언제든 되돌린다."""
import datetime, io, json, os, pathlib, platform, re, shlex, shutil, subprocess, sys, time, urllib.request, zipfile

PHOTO, PRE = re.compile(r"\.(jpe?g|png|heic|heif|webp)$", re.I), "정리_"
STAMP = re.compile(r"(20\d\d)[-_]?([01]\d)[-_]?([0-3]\d)[-_ T]?([0-2]\d)[-_.]?([0-5]\d)[-_.]?([0-5]\d)")


class NoMove(Exception): pass


class Wpd:
    """폴더는 'DCIM/Camera' 처럼 저장소 안의 경로로 부른다."""
    name = "wpd"
    def __init__(self, d, wait=300):
        import wpd; self.w = wpd; wpd.start(); end, told, apple = time.time() + wait, 0, False
        while True:
            for i, label, maker in wpd.devices():
                if "apple" in (label + maker).lower(): apple = True; continue
                try:
                    dev = wpd.Device(i)
                    stores = {s["name"] or s["oid"]: s for s in dev.children("DEVICE")}
                    stores = {k: s for k, s in stores.items() if any(c["name"].upper() == "DCIM" for c in dev.children(s["oid"]))}
                except OSError: continue   # 잠겨 있거나 충전 전용이면 잠시 뒤 다시 본다
                if stores: self.dev, self.stores, self.dirs = dev, stores, {}; print("폰 연결됨:", label or maker); return
            if time.time() > end: sys.exit("폰의 사진 폴더가 보이지 않습니다. 데이터 전송이 되는 케이블인지, 폰 USB 설정이 '파일 전송'인지 확인하세요" + (" (아이폰은 --from iphone 으로 하세요)" if apple else ""))
            if not told: print("폰을 USB 로 연결하고 화면 잠금을 푼 뒤, 알림의 USB 설정에서 '파일 전송'을 골라 주세요. 기다립니다", flush=True); told = 1
            time.sleep(3)

    def folder(self, store, path, fresh=False):
        """경로 → 폴더 안의 것들. 한 번 읽은 것은 기억한다."""
        if (store, path) in self.dirs and not fresh: return self.dirs[store, path]
        if not path: oid = self.stores[store]["oid"]
        else:
            up, _, leaf = path.rpartition("/")
            oid = next((x["oid"] for x in self.folder(store, up)["items"] if x["name"] == leaf and x["dir"]), None)
            if not oid: return None
        self.dirs[store, path] = {"oid": oid, "items": self.dev.children(oid)}
        return self.dirs[store, path]

    def walk(self):
        for s in self.stores:
            todo = [next(x["name"] for x in self.folder(s, "")["items"] if x["name"].upper() == "DCIM")]
            while todo:
                p = todo.pop()
                for x in self.folder(s, p)["items"]:
                    if x["dir"]:
                        if not x["name"].startswith("."): todo.append(f"{p}/{x['name']}")
                    else: yield dict(x, store=s, folder=p)

    def read(self, x, thumb): return self.dev.read(x["oid"], thumb)

    def names(self, store, path):
        f = self.folder(store, path, True); return {x["name"] for x in f["items"]} if f else set()

    def move(self, store, src, dst, names):
        f = self.folder(store, dst)
        if not f:
            up, _, leaf = dst.rpartition("/"); self.dev.mkdir(self.folder(store, up)["oid"], leaf); self.folder(store, up, True); f = self.folder(store, dst)
        ids = {x["name"]: x["oid"] for x in self.folder(store, src, True)["items"] if not x["dir"]}
        L = [ids[n] for n in names if n in ids]
        for k in range(0, len(L), 50):
            try: self.dev.move(L[k:k + 50], f["oid"])
            except self.w.WpdError as e: raise NoMove(str(e))

    def finish(self): pass


class Adb:
    name = "adb"
    def __init__(self, d, wait=600):
        self.exe = shutil.which("adb") or str(d / "platform-tools" / ("adb.exe" if os.name == "nt" else "adb"))
        if not pathlib.Path(self.exe).exists():
            print("구글 공식 연결 도구(adb)를 받는 중", flush=True)
            u = f"https://dl.google.com/android/repository/platform-tools-latest-{ {'Windows': 'windows', 'Darwin': 'darwin'}.get(platform.system(), 'linux')}.zip"
            with urllib.request.urlopen(u, timeout=120) as r: zipfile.ZipFile(io.BytesIO(r.read())).extractall(d)
            os.chmod(self.exe, 0o755)
        end, told = time.time() + wait, ""
        while True:
            st = [l.split() for l in self.run("devices").decode("utf8", "replace").splitlines()[1:] if l.strip()]
            ok = [l[0] for l in st if l[1] == "device"]
            if len(ok) == 1: self.serial = ok[0]; break
            if len(ok) > 1: sys.exit("폰이 두 대 이상 연결돼 있습니다. 한 대만 남겨 주세요")
            say = "폰 화면에 뜬 'USB 디버깅을 허용하시겠습니까?'에서 [허용]을 눌러 주세요" if any("unauthorized" in l for l in st) else \
                "폰에서 USB 디버깅을 켜 주세요: 설정 → 휴대전화 정보 → 소프트웨어 정보 → '빌드번호' 7번 누르기 → 설정 → 개발자 옵션 → USB 디버깅"
            if say != told: print(say, flush=True); told = say
            if time.time() > end: sys.exit("폰이 연결되지 않았습니다")
            time.sleep(3)
        self.roots = {"내장": "/sdcard"}
        for s in self.sh("ls /storage").split():
            if re.fullmatch(r"[0-9A-F]{4}-[0-9A-F]{4}", s): self.roots[s] = "/storage/" + s

    def run(self, *a, data=None):
        return subprocess.run([self.exe, *a], input=data, capture_output=True).stdout

    def sh(self, script):
        """명령을 입력으로 넘긴다. 한글 이름이나 긴 목록도 안전하다."""
        out, end, _ = self.run("-s", self.serial, "shell", "sh", data=script.encode() + b"\necho __END__\nexit\n").decode("utf8", "replace").rpartition("__END__")
        if not end: sys.exit("폰 연결이 끊겼습니다. 다시 연결하고 잠금을 푼 뒤 다시 실행하세요. 옮기던 중이었다면 undo 로 전부 되돌릴 수 있습니다")   # 끊긴 것을 '빈 폴더'로 잘못 알면 안 된다
        return out

    def walk(self):
        for s, root in self.roots.items():
            out = self.sh(f"cd {root}/ && find DCIM -type f -exec stat -c '%Y|%s|%n' {{}} +")
            for l in out.replace("\r", "").splitlines():
                t, size, p = l.split("|", 2); folder, _, name = p.rpartition("/")
                if "/." not in p: yield {"name": name, "folder": folder, "store": s, "size": int(size), "t": float(t)}

    def read(self, x, thumb):
        if thumb: return b""
        raw = self.run("-s", self.serial, "exec-out", "cat " + shlex.quote(f"{self.roots[x['store']]}/{x['folder']}/{x['name']}"))
        if not raw: self.sh(":")   # 연결이 끊겼으면 여기서 멈춘다
        return raw

    def names(self, store, path):
        q = shlex.quote(f"{self.roots[store]}/{path}"); return set(self.sh(f"[ -d {q} ] && ls -1 {q}").replace("\r", "").splitlines())

    def move(self, store, src, dst, names):
        q, root = shlex.quote, self.roots[store]
        for k in range(0, len(names), 200):
            self.sh(f"cd {q(root)}/ && mkdir -p {q(dst)}\n" + "\n".join(f"[ -e {q(dst + '/' + n)} ] || mv {q(src + '/' + n)} {q(dst + '/' + n)}" for n in names[k:k + 200]))

    def finish(self):   # 갤러리가 바뀐 자리를 바로 알게 한다
        self.sh("content call --uri content://media --method scan_volume --arg external_primary </dev/null")


def picture(raw):
    from PIL import Image, ImageOps
    import pillow_heif; pillow_heif.register_heif_opener()
    im = Image.open(io.BytesIO(raw)); ex = im.getexif(); im.draft("RGB", (768, 768))
    info, g = {}, ex.get_ifd(0x8825)
    try: info["t"] = datetime.datetime.strptime(str(ex.get_ifd(0x8769).get(36867) or ex.get(306))[:19], "%Y:%m:%d %H:%M:%S").timestamp()
    except (ValueError, OSError): pass
    try:
        dms = lambda v: float(v[0]) + float(v[1]) / 60 + float(v[2]) / 3600
        la, lo = dms(g[2]) * (-1 if g[1] == "S" else 1), dms(g[4]) * (-1 if g[3] == "W" else 1)
        if la or lo: info["lat"], info["lon"] = la, lo
    except (KeyError, TypeError, ZeroDivisionError, IndexError, ValueError): pass
    return ImageOps.exif_transpose(im).convert("RGB"), info


def connect(d, prefer=None):
    if prefer != "adb" and os.name == "nt": return Wpd(d)
    return Adb(d)


def when(name, t):
    m = STAMP.search(name)
    try: return datetime.datetime(*map(int, m.groups())).timestamp() if m else t
    except (ValueError, OSError): return t


def scan(d, count):
    b = connect(d, os.environ.get("PHOTOSORT_ANDROID")); print("사진 목록을 읽는 중", flush=True)
    L = [dict(x, t=when(x["name"], x["t"])) for x in b.walk() if PHOTO.search(x["name"]) and not x["folder"].split("/")[-1].startswith(PRE)]
    L = sorted(L, key=lambda x: -x["t"])[:count or None]; rows, bad, t0 = [], 0, time.time()
    for i, x in enumerate(L):
        shot = x["name"].lower().startswith("screenshot") or "screenshot" in x["folder"].lower() or "스크린샷" in x["folder"]
        im = None
        for thumb in ((False,) if shot or x["name"].lower().endswith("png") else (True, False)):   # 글자 화면은 작은 미리보기로는 서로 구분이 안 된다
            try:
                raw = b.read(x, thumb)
                if raw: im, info = picture(raw)
                if im and (not thumb or min(im.size) >= 200): break
            except Exception: im = im if thumb else None
        if im is None: bad += 1; continue
        im.thumbnail((512, 512)); f = f"thumbs/{i:06d}.jpg"; im.save(d / f, quality=82)
        rows.append({"id": f"{x['store']}|{x['folder']}|{x['name']}", "file": f, "size": x["size"], "shot": shot, "t": x["t"], **info})
        if (i + 1) % 100 == 0: print(f"  {i + 1}/{len(L)}장, 남은 시간 약 {(time.time() - t0) / (i + 1) * (len(L) - i - 1) / 60:.0f}분", flush=True)
    if bad: print(f"열리지 않는 {bad}장은 건너뜁니다")
    (d / "list.json").write_text(json.dumps(rows, ensure_ascii=False), encoding="utf8")


def transfer(d, b, rows, back=False):
    """rows 를 옮기고, 폰의 폴더를 다시 읽어 실제로 옮겨졌는지 센다."""
    A, B = ("to", "from") if back else ("from", "to"); jobs = {}
    for r in rows: jobs.setdefault((r["store"], r[A], r[B]), []).append(r["name"])
    done = skipped = 0; first = True
    for (s, src, dst), names in jobs.items():
        have, there = b.names(s, src), b.names(s, dst)
        go = [n for n in names if n in have and n not in there]; skipped += len(names) - len(go)
        if not go: continue
        for part in ([go[:1], go[1:]] if first else [go]):   # 처음 한 장으로 되는지 확인하고 나머지를 옮긴다
            if not part: continue
            b.move(s, src, dst, part); have, there = b.names(s, src), b.names(s, dst)
            ok = sum(n in there and n not in have for n in part); done += ok
            if first and not ok: raise NoMove("옮기기를 시켰지만 자리가 그대로입니다")
            first = False; skipped += len(part) - ok
        print(f"  {dst}: {len(go)}장", flush=True)
    b.finish(); return done, skipped


def either(d, rows, prefer, back=False):
    b, named = connect(d, prefer), lambda b: [dict(r, store=same_store(b, r["store"])) for r in rows] if b.name == "adb" else rows
    try: return b, transfer(d, b, named(b), back)
    except NoMove as e:
        if b.name == "adb": sys.exit(f"폰 안에서 옮기지 못했습니다: {e}")
        print(f"이 폰은 기본 연결로 옮기기가 안 됩니다({e}). 다른 방법(adb)으로 이어서 합니다", flush=True)
        b = Adb(d); return b, transfer(d, b, named(b), back)


def same_store(b, name):
    """윈도우가 부르는 저장소 이름 → adb 이름. SD 카드가 없으면 내장뿐이다."""
    if name in b.roots or len(b.roots) == 1: return name if name in b.roots else "내장"
    return next(k for k in b.roots if k != "내장") if re.search(r"sd|외장|card", name, re.I) else "내장"


def apply(d):
    rows = []
    for w in json.loads((d / "albums.json").read_text(encoding="utf8")):
        for i in w["ids"]:
            s, f, n = i.split("|", 2); rows.append({"store": s, "from": f, "to": f"{f.split('/')[0]}/{PRE}{w['name']}", "name": n})
    names, uniq = set(), []
    for r in rows:   # 이름이 같은 다른 사진 둘을 한 폴더에 넣지 않는다
        k = (r["store"], r["to"], r["name"].lower())
        if k not in names: names.add(k); uniq.append(r)
    (d / "made.json").write_text(json.dumps({"from": "android", "rows": uniq}, ensure_ascii=False), encoding="utf8")   # 옮기기 전에 기록
    _, (ok, no) = either(d, uniq, os.environ.get("PHOTOSORT_ANDROID"))
    print(f"폰 안에서 {ok}장 옮김, 제자리에 둔 사진 {no + len(rows) - len(uniq)}장. 폰 갤러리의 앨범에서 '{PRE}…' 를 확인하세요")


def undo(d):
    rows = json.loads((d / "made.json").read_text(encoding="utf8"))["rows"]
    b, (ok, _) = either(d, rows, os.environ.get("PHOTOSORT_ANDROID"), back=True)
    left = 0
    for s, f in {(same_store(b, r["store"]) if b.name == "adb" else r["store"], r["to"]) for r in rows}:
        mine = {r["name"] for r in rows if r["to"] == f}; left += len(b.names(s, f) & mine)
    if left: sys.exit(f"{ok}장은 돌아갔고 {left}장이 남았습니다. 폰 연결을 확인하고 undo 를 다시 실행하세요")
    (d / "made.json").rename(d / f"undone-{int(time.time())}.json")
    print(f"{ok}장을 원래 폴더로 돌려놨습니다. 빈 '{PRE}…' 폴더는 갤러리에 보이지 않습니다")
