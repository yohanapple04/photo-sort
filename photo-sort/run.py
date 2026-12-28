"""사진 정리. 순서: check → scan → classify → (sheets → answers) → apply → show. 언제든 undo.
사진을 지우는 기능은 없다. 모든 중간 파일은 홈 폴더의 PhotoSort 에만 생긴다."""
import argparse, collections, hashlib, json, os, pathlib, platform, shutil, subprocess, sys, time, urllib.error, urllib.request

HERE = pathlib.Path(__file__).resolve().parent
WORK = pathlib.Path(os.environ.get("PHOTOSORT_HOME") or pathlib.Path.home() / "PhotoSort")
HF = "https://huggingface.co/Xenova/siglip-base-patch16-224/resolve/4649052661e53c7000355844105f8a1792088239/"
MODELS = {"vision_model_quantized.onnx": ("onnx/", "ef14a954f3d57e1806666432bd9785004c1dc27100aa260eee0cb0f10a5de058"),
          "text_model_quantized.onnx": ("onnx/", "ad0329b1f35acc66d8953ff2559ce358da8eb0a7011794cf951523d63a4dbce2"),
          "tokenizer.json": ("", "4a17c975210be5ab4c36b47d8dae4eefb866dbfb1e676e394aad85dc30a3ae08")}
for s in (sys.stdout, sys.stderr): s.reconfigure(encoding="utf8", errors="replace")   # 윈도우 콘솔에서 한글이 깨져 멈추지 않게


def load(name, default=None):
    p = WORK / name
    return json.loads(p.read_text(encoding="utf8")) if p.exists() else default


def save(name, x):
    tmp = WORK / (name + ".tmp"); tmp.write_text(json.dumps(x, ensure_ascii=False), encoding="utf8"); os.replace(tmp, WORK / name)


def source(kind=None):
    kind = kind or (load("source.json") or {}).get("from") or sys.exit("먼저 scan 을 실행하세요")
    if kind == "mac": import src_mac as s
    elif kind == "iphone": import src_icloud as s
    else: import src_android as s
    return s


def fetch(url, part):
    """이어받는다. 중간에 끊기거나 명령이 멈춰도 받은 만큼은 남는다."""
    have = os.path.getsize(part) if os.path.exists(part) else 0
    try: r = urllib.request.urlopen(urllib.request.Request(url, headers={"Range": f"bytes={have}-"} if have else {}), timeout=60)
    except urllib.error.HTTPError as e:
        if e.code == 416: os.remove(part)   # 받다 만 파일이 이상하면 처음부터
        raise
    with r, open(part, "ab" if r.status == 206 else "wb") as w:
        total, shown = w.tell() + int(r.headers["Content-Length"]), time.time()
        while b := r.read(1 << 18):
            w.write(b)
            if time.time() - shown > 10: shown = time.time(); print(f"  {w.tell() / 1e6:.0f} / {total / 1e6:.0f}MB", flush=True)
        if w.tell() < total: raise OSError("받다가 끊김")


def check(a):
    for f, (sub, sha) in MODELS.items():
        p = HERE / "models" / f
        ok = lambda: p.exists() and hashlib.sha256(p.read_bytes()).hexdigest() == sha
        if ok(): continue
        print("분류 모델 내려받는 중:", f, flush=True)
        for n in range(7):   # 모델 사이트가 잠깐 멈추는 일이 있어 2분쯤 버틴다
            try:
                fetch(HF + sub + f, str(p) + ".part"); os.replace(str(p) + ".part", p)
                if ok(): break
            except OSError as e: print("  다시 시도:", e, flush=True); time.sleep(2 * 2 ** n)
        else: sys.exit(f"{f} 를 받지 못했습니다. 인터넷 연결을 확인하고 check 를 다시 실행하세요")
    import classify
    classify.session("vision_model_quantized.onnx")
    if platform.system() == "Darwin":   # 브라우저로 받은 파일에 붙는 표시 때문에 이 앱이 안 열리는 것을 막는다
        subprocess.run(["xattr", "-dr", "com.apple.quarantine", str(HERE / "mac")], capture_output=True)
    print("준비 완료:", platform.system(), platform.machine(), "| 작업 폴더", WORK, "| 남은 공간", shutil.disk_usage(pathlib.Path.home()).free // 10**9, "GB")


def scan(a):
    WORK.mkdir(exist_ok=True)
    if (WORK / "made.json").exists(): sys.exit("지난번 정리를 아직 결정하지 않았습니다. show 로 열어 [이대로 두기]나 [전부 되돌리기]를 먼저 누르세요")
    for f in ("list.json", "result.json", "features.npz", "sheets.json"): (WORK / f).unlink(missing_ok=True)
    for f in ("thumbs", "sheets"): shutil.rmtree(WORK / f, ignore_errors=True)   # 지난번 미리보기 사본만 비운다
    (WORK / "thumbs").mkdir()
    save("source.json", {"from": a.source})
    t = time.time(); source().scan(WORK, a.count)
    L = load("list.json"); print(f"{len(L)}장 읽음, {time.time() - t:.0f}초")


def summary(items):
    c = collections.Counter(m["album"] for m in items); T, N = "삭제 후보", "미분류"
    for k in [T] + [k for k, _ in c.most_common() if k not in (T, N)]:
        extra = f" (약 {sum(m.get('size', 0) for m in items if m['album'] == T) / 1e9:.2f}GB)" if k == T else ""
        print(f"  {k}: {c[k]}장{extra}")
    print(f"  그대로 두는 애매한 사진: {c[N]}장")


def classify_(a):
    import classify
    summary(classify.run(WORK)); print("애매한 사진을 클로드가 직접 보려면 sheets, 이대로면 apply")


def doubtful(m): return "group" not in m and not m.get("shot") and (m["album"] == "미분류" or m["score"] < .006)


def sheets(a):
    """사진을 번호 붙은 모음 그림으로 만든다. 클로드가 그림을 보고 번호: 앨범 으로 답한다."""
    from PIL import Image, ImageDraw, ImageFont
    items = [m for m in load("result.json") if (m["album"] != "삭제 후보" if a.all else doubtful(m))]
    shutil.rmtree(WORK / "sheets", ignore_errors=True); (WORK / "sheets").mkdir()
    font = ImageFont.load_default(26); C, R, S = 6, 5, 250
    for k in range(0, len(items), C * R):
        im = Image.new("RGB", (C * S, R * S), "white"); dr = ImageDraw.Draw(im)
        for j, m in enumerate(items[k:k + C * R]):
            t = Image.open(WORK / m["file"]).convert("RGB"); t.thumbnail((S - 6, S - 6)); x, y = j % C * S, j // C * S
            im.paste(t, (x + 3, y + 3)); dr.rectangle((x, y, x + 66, y + 32), fill="black"); dr.text((x + 5, y), str(k + j + 1), fill="white", font=font)
        im.save(WORK / "sheets" / f"{k // (C * R) + 1:03d}.jpg", quality=80)
    save("sheets.json", {str(i + 1): m["id"] for i, m in enumerate(items)})
    n = -(-len(items) // (C * R)); print(f"{len(items)}장 → 그림 {n}장: {WORK / 'sheets'} | 클로드가 보는 데 대략 {n * 2.6:.0f}천 토큰")


def answers(a):
    """answers.json {"번호": "앨범"} 을 결과에 반영한다."""
    ans, ids, items = load("answers.json") or {}, load("sheets.json") or {}, load("result.json")
    want = {ids[str(k)]: v for k, v in ans.items() if str(k) in ids}; n = 0
    if "삭제 후보" in want.values(): sys.exit("'삭제 후보'는 겹친 사진만 넣습니다. answers.json 에서 빼 주세요")
    for m in items:
        if m["id"] in want and m["album"] != "삭제 후보": n += m["album"] != want[m["id"]]; m["album"] = want[m["id"]]
    save("result.json", items); print(f"{len(want)}장 답 중 {n}장 바뀜"); summary(items)


def apply(a):
    if (WORK / "made.json").exists(): sys.exit("이미 적용돼 있습니다. 다시 하려면 undo 먼저")
    items = load("result.json") or sys.exit("먼저 classify 를 실행하세요")
    by = collections.defaultdict(list)
    for m in items: by[m["album"]].append(m["id"])
    by.pop("미분류", None)
    names = sorted(by, key=lambda k: (k != "삭제 후보", -len(by[k])))
    save("albums.json", [{"name": k, "ids": by[k]} for k in names])
    t = time.time(); source().apply(WORK); print(f"적용 완료, {time.time() - t:.0f}초. 이제 show")


def undo(a):
    if not (WORK / "made.json").exists():
        old = sorted(WORK.glob("kept-*.json")) or sys.exit("되돌릴 것이 없습니다")
        os.replace(old[-1], WORK / "made.json")   # '이대로 두기'를 누른 뒤에도 마지막 정리는 되돌릴 수 있다
    source((load("made.json") or {}).get("from")).undo(WORK); print("되돌리기 완료")


def show(a):
    import page; page.serve(WORK, load, a.no_open)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__); s = p.add_subparsers(dest="cmd", required=True)
    for n, f in dict(check=check, scan=scan, classify=classify_, sheets=sheets, answers=answers, apply=apply, undo=undo, show=show).items():
        q = s.add_parser(n); q.set_defaults(f=f)
        if n == "scan": q.add_argument("--from", dest="source", required=True, choices=["mac", "iphone", "android"]); q.add_argument("--count", type=int, default=1000, help="최근 몇 장 (0 = 전부)")
        if n == "sheets": q.add_argument("--all", action="store_true")
        if n == "show": q.add_argument("--no-open", action="store_true")
    a = p.parse_args(); a.f(a)
