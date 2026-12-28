"""미리보기를 앨범별로 나누고 겹친 사진·연사를 찾는다. 원본과 사진첩은 건드리지 않는다.
작업 폴더의 list.json 을 읽어 result.json 을 쓴다. 인터넷도 토큰도 쓰지 않는다."""
import os; os.environ.setdefault("OPENCV_LOG_LEVEL", "ERROR")   # cv2 를 부르기 전에
import collections, functools, json, math, pathlib, threading, time
from concurrent.futures import ThreadPoolExecutor

import cv2
import numpy as np
import onnxruntime as ort
from tokenizers import Tokenizer

HERE = pathlib.Path(__file__).parent
TRASH, NONE = "삭제 후보", "미분류"
PROMPTS = {
    "문서·영수증": ["a photo of a paper document", "a photo of a receipt", "a photo of a price tag", "a photo of a printed form", "a scanned document"],
    "음식·카페": ["a photo of food", "a photo of a meal on a table", "a photo of a coffee or drink in a cafe", "a photo of dessert", "a photo of a restaurant dish"],
    "인물": ["a selfie", "a photo of a person", "a portrait of a person", "a group photo of friends", "a photo of a couple",
           "a photo of people riding a motorcycle", "a photo of a person seen from behind", "a photo of a person wearing a helmet"],
    "동물": ["a photo of a cat", "a photo of a dog", "a photo of an animal"],
    "풍경": ["a landscape photo", "a photo of the sky", "a photo of the sea", "a photo of an empty street", "a night view of a city", "a photo of nature with trees", "a photo of a building"],
    "물건·공간": ["a photo of a room interior", "a photo of a desk with a computer", "a photo of an object", "a photo of a product", "a photo of furniture",
              "a photo of electronic devices", "a photo of a store interior", "a photo of a cardboard box", "a photo of clothes", "a photo of a vehicle"],
    "스크린샷": ["a screenshot of a phone app", "a screenshot of a social media profile", "a screenshot of a chat", "a screenshot of a website"],
    NONE: ["a graphic design image", "a meme with text", "a blurry photo", "a movie scene with subtitles", "a poster", "a video game screen", "an abstract texture"],
}


def session(name):
    o = ort.SessionOptions(); o.intra_op_num_threads = 6
    return ort.InferenceSession(str(HERE / "models" / name), o, providers=["CPUExecutionProvider"])


def read_image(p):
    im = cv2.imdecode(np.fromfile(p, np.uint8), cv2.IMREAD_COLOR)   # 윈도우 한글 경로에서도 열리게
    return im if im is not None else np.zeros((224, 224, 3), np.uint8)


def features(d, items):
    """사진마다 숫자 요약(특징)을 만든다. 오래 걸리는 부분이라 features.npz 에 남겨 두고 다시 쓴다."""
    ids, cache = np.array([m["id"] for m in items]), d / "features.npz"
    if cache.exists():
        z = np.load(cache)
        if np.array_equal(z["ids"], ids): return {k: z[k] for k in z.files}
    vi, local = session("vision_model_quantized.onnx"), threading.local()
    name = vi.get_inputs()[0].name

    def load(k):
        im = read_image(d / items[k]["file"]); g = cv2.cvtColor(im, cv2.COLOR_BGR2GRAY)
        x = (cv2.resize(im, (224, 224), interpolation=cv2.INTER_AREA)[..., ::-1] / 127.5 - 1).astype(np.float32).transpose(2, 0, 1)
        s = cv2.resize(im, (128, 128), interpolation=cv2.INTER_AREA)
        c = cv2.dct(cv2.resize(cv2.cvtColor(s, cv2.COLOR_BGR2GRAY), (32, 32), interpolation=cv2.INTER_AREA).astype(np.float32))[:8, :8].flatten()
        face = items[k].get("face")
        if face is None:   # 맥이 아니면 여기서 얼굴을 찾는다
            h, w = im.shape[:2]
            if not hasattr(local, "f"): local.f = cv2.FaceDetectorYN.create("onnx", np.fromfile(HERE / "models/face.onnx", np.uint8), np.zeros(0, np.uint8), (w, h), .7)
            local.f.setInputSize((w, h)); r = local.f.detect(im)[1]; face = 0 if r is None else float(max(b[2] * b[3] for b in r) / (w * h))
        return x, np.packbits(c > np.median(c[1:])), cv2.resize(s, (48, 48), interpolation=cv2.INTER_AREA), im.shape[1] / im.shape[0], cv2.Laplacian(g, cv2.CV_64F).var(), face
    out, t0 = [[] for _ in range(6)], time.time()
    with ThreadPoolExecutor(4) as ex:
        for k in range(0, len(items), 16):
            L = list(ex.map(load, range(k, min(k + 16, len(items)))))
            out[0].append(vi.run(["pooler_output"], {name: np.stack([x[0] for x in L])})[0])
            for j in range(1, 6): out[j] += [x[j] for x in L]
            n = k + len(L)
            if n % 800 == 0: print(f"  분석 {n}/{len(items)}장, 남은 시간 약 {(time.time() - t0) / n * (len(items) - n) / 60:.0f}분", flush=True)
    V = np.concatenate(out[0]); V /= np.linalg.norm(V, axis=1, keepdims=True)
    F = dict(ids=ids, V=V, hash=np.stack(out[1]).view(np.uint64)[:, 0], tiny=np.stack(out[2]), ratio=np.array(out[3]), sharp=np.array(out[4]), face=np.array(out[5], float))
    np.savez(cache, **F)
    return F


def scores(V, prompts):
    tx, tk = session("text_model_quantized.onnx"), Tokenizer.from_file(str(HERE / "models/tokenizer.json"))
    pairs = [(c, t) for c, v in prompts.items() for t in v]
    ids = np.ones((len(pairs), 64), np.int64)
    for i, (_, t) in enumerate(pairs):
        e = tk.encode(t).ids[:64]; ids[i, :len(e)] = e
    T = tx.run(["pooler_output"], {tx.get_inputs()[0].name: ids})[0]
    S = V @ (T / np.linalg.norm(T, axis=1, keepdims=True)).T
    return np.stack([S[:, [j for j, (n, _) in enumerate(pairs) if n == c]].max(1) for c in prompts], 1)


def km(a, b):
    return math.hypot((a[0] - b[0]) * 111, (a[1] - b[1]) * 111 * math.cos(math.radians(b[0])))


def homes(items):
    """생활권(약 30km 칸). 여기서 멀면 여행으로 본다."""
    cell, weeks = collections.defaultdict(list), set()
    for m in items:
        if "lat" in m:
            day = int((m["t"] + 32400) // 86400); weeks.add(day // 7)
            cell[(round(m["lat"] / .3), round(m["lon"] / .3))].append((m["lat"], m["lon"], day))
    # 기간이 길면 '서로 다른 주 5번 이상' 간 곳(일주일 여행은 빠진다), 짧으면 '6일 이상' 찍힌 곳
    ok = (lambda v: len({x[2] // 7 for x in v}) >= 5) if len(weeks) >= 10 else (lambda v: len({x[2] for x in v}) >= 6)
    return [tuple(np.median(np.array(v)[:, :2], 0)) for v in cell.values() if ok(v)]


def duplicates(d, items, F, strict):
    """겹침(거의 같은 사진)과 연사(이어 찍은 비슷한 사진)를 찾아 group/kind/keep 을 적는다. strict: 글자가 중요한 이미지"""
    n, V, H, ratio, sharp = len(items), F["V"], F["hash"], F["ratio"], F["sharp"]
    t = np.array([m["t"] for m in items])

    @functools.lru_cache(3000)
    def small(i): return cv2.resize(read_image(d / items[i]["file"]), (128, 128), interpolation=cv2.INTER_AREA)[10:].astype(np.int16)
    C = F["tiny"].reshape(n, -1)
    mean, std = C.mean(1), C.std(1) + 1e-6
    def norm(k): return (C[k].astype(np.float32) - mean[k, None]) / std[k, None]
    root = list(range(n))
    def find(i):
        while root[i] != i: i = root[i]
        return i
    for a in range(n - 1):
        # 지문이 비슷한 것만 추린 다음 자세히 비교한다(5만 장도 몇 초)
        ham = np.bitwise_count(H[a + 1:] ^ H[a]); pre = np.where(ham <= 12)[0]
        if not len(pre): continue
        near = np.abs(t[a + 1 + pre] - t[a]) <= 300
        pre, near = pre[near | (ham[pre] <= 3)], near[near | (ham[pre] <= 3)]
        if not len(pre): continue
        cor = norm(a + 1 + pre) @ norm(np.array([a]))[0] / C.shape[1]
        ok = (np.abs(ratio[a + 1 + pre] - ratio[a]) <= .03) & ((near & (cor >= .9)) | ((ham[pre] <= 3) & (cor >= .985)))
        for b in pre[ok] + a + 1:
            ra, rb = find(a), find(int(b))
            if ra == rb: continue
            if strict[a] or strict[b]:   # 스크린샷은 시계 줄 말고 어느 구역도 달라지지 않아야 같은 것
                if cv2.blur(np.abs(small(a) - small(int(b))).max(2).astype(np.float32), (6, 6)).max() >= 12: continue
            root[rb] = ra
    dup = collections.defaultdict(list)
    for i in range(n): dup[find(i)].append(i)
    # 연사: 2분 안에 이어 찍었고 내용이 비슷한 사진이 3장 이상
    runs, cur = [], []
    for i in sorted((i for i in range(n) if not strict[i]), key=lambda i: t[i]):
        if cur and t[i] - t[cur[-1]] <= 120 and V[i] @ V[cur[-1]] >= .9 and V[i] @ V[cur[0]] >= .84: cur.append(i)
        else: runs.append(cur); cur = [i]
    runs = [r for r in runs + [cur] if len(r) >= 3]
    gid, used = 0, set()
    def mark(g, best, kind):
        nonlocal gid
        for i in g: items[i].update(group=gid, kind=kind, keep=bool(i in best or items[i].get("fav")), sim=round(max(float(V[i] @ V[j]) for j in best), 3))
        used.update(g); gid += 1
    for r in runs:
        k = 1 if len(r) <= 5 else 2 if len(r) <= 12 else 3
        mark(r, {int(max(p, key=lambda i: sharp[i])) for p in np.array_split(r, k)}, "연사")   # 앞·중간·끝에서 가장 선명한 1장씩
    for g in dup.values():
        g = [i for i in g if i not in used]
        if len(g) > 1: mark(g, {max(g, key=lambda i: (bool(items[i].get("fav")), sharp[i]))}, "겹침")
    return runs


def run(d):
    d = pathlib.Path(d); t0 = time.time()
    items = json.loads((d / "list.json").read_text(encoding="utf8"))
    for m in items:
        for k in ("group", "kind", "keep", "sim"): m.pop(k, None)
    # custom.json: {"add": {"커피": ["a photo of coffee"]}, "remove": ["풍경"]}  앨범을 더하거나 뺀다
    c = d / "custom.json"; c = json.loads(c.read_text(encoding="utf8")) if c.exists() else {}
    prompts = {**PROMPTS, **c.get("add", {})}; cats = list(prompts); drop = set(c.get("remove", []))
    F = features(d, items); cls = scores(F["V"], prompts)
    ix = {k: cats.index(k) for k in PROMPTS}
    shot = np.array([bool(m.get("shot")) for m in items])
    runs = duplicates(d, items, F, shot | np.isin(cls.argmax(1), [ix[k] for k in ("문서·영수증", "스크린샷", NONE)]))
    hs = homes(items); face = F["face"].copy()
    for r in runs: cls[r] = cls[r].mean(0); face[r] = np.median(face[r])   # 이어 찍은 사진은 같은 앨범으로
    P, L = ix["인물"], ix["풍경"]
    for i, m in enumerate(items):
        o = np.argsort(-cls[i]); c = cats[o[0]]; m["score"] = round(float(cls[i][o[0]] - cls[i][o[1]]), 4)
        if c in ("풍경", "물건·공간", NONE) and face[i] >= .015: c = "인물"
        elif c == "풍경" and cls[i][L] - cls[i][P] < .012: c = "인물" if cls[i][P] - cls[i][L] > -.004 else NONE
        elif m["score"] < .003 and c != "물건·공간": c = NONE
        if c not in ("문서·영수증", "스크린샷") and "lat" in m and hs and min(km((m["lat"], m["lon"]), h) for h in hs) > 60: c = "여행"
        if m.get("shot"): c = "스크린샷"
        m["album"] = NONE if c in drop else c
        if "group" in m and not m["keep"]: m["album"] = TRASH
    (d / "result.json").write_text(json.dumps(items, ensure_ascii=False), encoding="utf8")
    print(f"{len(items)}장 분류 {time.time() - t0:.0f}초")
    return items
