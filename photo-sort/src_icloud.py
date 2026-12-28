"""아이폰 + 윈도우: icloud.com 에서 미리보기를 읽고 앨범을 만든다. 윈도우용 iCloud 앱은 필요 없다.
로그인은 열린 창에서 사용자가 직접 한다. 이 코드는 비밀번호를 읽거나 저장하지 않는다. 로그인 상태(쿠키)만 정리하는 동안 남겼다가 지운다.
애플의 공식 통로가 아니라 icloud.com 사진 화면이 쓰는 것과 같은 요청을 보낸다. 애플이 바꾸면 고쳐야 한다."""
import base64, concurrent.futures as cf, json, plistlib, re, shutil, sys, time, urllib.request, uuid

SITE, ZONE = "https://www.icloud.com", {"zoneName": "PrimarySync"}
KEYS = ["masterRef", "assetDate", "isFavorite", "assetSubtypeV2", "locationEnc", "filenameEnc", "itemType", "resOriginalRes", "resJPEGThumbRes", "resJPEGMedRes", "recordName", "isDeleted", "isHidden"]
API = re.compile(r"(https://[^/]+/database/1/com\.apple\.photos\.cloud/production/private)/[^?]+\?(.+)")


class Cloud:
    def __init__(self, work, wait=900):
        from playwright.sync_api import sync_playwright
        self.pw, self.base, self.jar = sync_playwright().start(), None, work / "browser-profile" / "login.json"
        for ch in ("msedge", "chrome"):   # 윈도우에는 엣지가 늘 있다
            try: self.ctx = self.pw.chromium.launch_persistent_context(str(work / "browser-profile"), channel=ch, headless=False, no_viewport=True); break
            except Exception as e: err = e
        else: self.pw.stop(); sys.exit(f"엣지나 크롬을 열지 못했습니다: {err}")
        # 창을 닫으면 로그인이 풀려 단계마다 다시 물었다. 정리가 끝날 때까지만 이 컴퓨터에 남겨 두고, logout 이 폴더째 지운다
        if self.jar.exists(): self.ctx.add_cookies(json.loads(self.jar.read_text(encoding="utf8")))
        def seen(r):
            m = API.match(r.url)
            if m and not self.base: self.base, self.query = m[1], m[2]
        self.ctx.on("request", seen)
        page = self.ctx.pages[0] if self.ctx.pages else self.ctx.new_page()
        page.goto(SITE + "/photos/", wait_until="domcontentloaded", timeout=90000)
        print("열린 창에서 iCloud 에 로그인해 주세요. 앞 단계에서 이미 했으면 저절로 넘어갑니다. 사진 화면이 보일 때까지 기다립니다", flush=True)
        end = time.time() + wait
        while not self.base and time.time() < end:
            if not self.ctx.pages: self.pw.stop(); sys.exit("창이 닫혔습니다. 다시 실행해 주세요")
            self.ctx.pages[0].wait_for_timeout(500)
        if not self.base: self.close(); sys.exit("로그인이 확인되지 않았습니다. 사진 화면이 안 보이면 아이폰 설정 → 내 이름 → iCloud → '웹에서 iCloud 데이터 접근'이 켜져 있는지 확인하세요")
        print("로그인 확인", flush=True)

    def close(self):
        if self.base:
            self.jar.touch(0o600); self.jar.write_text(json.dumps(self.ctx.cookies()), encoding="utf8")
        self.ctx.close(); self.pw.stop()

    def post(self, path, body):
        """실패하면 쉬었다 다시 보낸다. 만드는 요청도 이름표(recordName)를 미리 정해 보내므로 두 번 가도 하나만 생긴다."""
        why = ""
        for n in range(6):
            try:
                r = self.ctx.request.post(f"{self.base}{path}?{self.query}", data=json.dumps(body), headers={"Content-Type": "text/plain", "Origin": SITE, "Referer": SITE + "/"}, timeout=60000)
                if r.ok: return r.json()
                why = f"{r.status} {r.text()[:300]}"
                if r.status in (401, 403, 421): break
            except Exception as e: why = str(e)[:300]
            time.sleep(2 ** n)
        sys.exit("iCloud 가 요청을 받지 않았습니다: " + why)


def modify(c, ops):
    # 안전장치: 사진 자체(CPLAsset·CPLMaster)를 바꾸는 요청은 보내지 못한다
    assert all(o["record"]["recordType"] in ("CPLAlbum", "CPLContainerRelation") for o in ops)
    out = c.post("/records/modify", {"operations": ops, "zoneID": ZONE, "atomic": False})["records"]
    return [r for r in out if r.get("serverErrorCode")]


def val(r, k): return (r.get("fields", {}).get(k) or {}).get("value")


def pages(c, kind, filters=(), start=0, keys=KEYS):
    """startRank 를 늘려 가며 한 쪽씩 읽는다."""
    seen = set()
    while True:
        f = [{"fieldName": "startRank", "comparator": "EQUALS", "fieldValue": {"type": "INT64", "value": start}},
             {"fieldName": "direction", "comparator": "EQUALS", "fieldValue": {"type": "STRING", "value": "ASCENDING"}}, *filters]
        R = c.post("/records/query", {"query": {"recordType": kind, "filterBy": f}, "resultsLimit": 200, "desiredKeys": keys, "zoneID": ZONE})["records"]
        assets = [r for r in R if r["recordType"] == "CPLAsset" and r["recordName"] not in seen]
        if not assets: return
        seen |= {r["recordName"] for r in assets}; start += len(assets)
        yield assets, {r["recordName"]: r for r in R if r["recordType"] == "CPLMaster"}


def row(a, masters):
    m = masters.get((val(a, "masterRef") or {}).get("recordName"))
    if not m or re.search(r"movie|mpeg|video|avi|3gp", (val(m, "itemType") or "").lower()): return None
    th = val(m, "resJPEGThumbRes") or val(a, "resJPEGThumbRes") or val(m, "resJPEGMedRes")
    if not th or not th.get("downloadURL"): return None
    x = {"id": a["recordName"], "t": (val(a, "assetDate") or 0) / 1000, "shot": val(a, "assetSubtypeV2") == 3, "fav": bool(val(a, "isFavorite")),
         "size": (val(m, "resOriginalRes") or {}).get("size", 0), "url": th["downloadURL"].replace("${f}", "thumb.jpg")}
    try:
        p = plistlib.loads(base64.b64decode(val(a, "locationEnc")))
        if p.get("lat") or p.get("lon"): x["lat"], x["lon"] = float(p["lat"]), float(p["lon"])
    except Exception: pass   # 위치가 없거나 다른 형식이면 위치 없이 간다
    return x


def fetch(job):
    x, p = job
    for n in range(4):
        try:
            with urllib.request.urlopen(x["url"], timeout=30) as r: p.write_bytes(r.read()); return x
        except OSError: time.sleep(1 + n)
    return None


ALL = "CPLAssetAndMasterByAssetDateWithoutHiddenOrDeleted"


def scan(d, count):
    c = Cloud(d); rows, lost, k = [], 0, 0
    try:
        date = lambda s: next((val(g[0][0], "assetDate") for g in pages(c, ALL, start=s)), None)
        a, b = date(0), date(300)
        newest_first = b is None or a >= b
        with cf.ThreadPoolExecutor(12) as ex:
            def take(xs):   # 미리보기 주소는 몇 시간이면 만료되니 읽자마자 받는다
                nonlocal lost, k
                jobs = [(x, d / "thumbs" / f"{k + i:06d}.jpg") for i, x in enumerate(xs)]; k += len(xs)
                for (x, p), ok in zip(jobs, ex.map(fetch, jobs)):
                    if ok: x.pop("url"); x["file"] = f"thumbs/{p.name}"; rows.append(x)
                    else: lost += 1
            if newest_first or not count:
                for A, M in pages(c, ALL):
                    take([x for x in (row(a, M) for a in A) if x]); print(f"  {len(rows)}장 읽음", flush=True)
                    if count and len(rows) >= count: break
            else:   # 오래된 순으로만 주면 목록을 끝까지 보고 최근 것만 받는다
                found = []
                for A, M in pages(c, ALL): found = sorted(found + [x for x in (row(a, M) for a in A) if x], key=lambda x: -x["t"])[:count]
                take(found)
    finally: c.close()
    rows.sort(key=lambda x: -x["t"])
    if lost: print(f"미리보기를 못 받은 {lost}장은 건너뜁니다")
    (d / "list.json").write_text(json.dumps(rows[:count or None], ensure_ascii=False), encoding="utf8")


def lookup(c, ids):
    """앨범 기록을 찾는다. 이미 없어진 것은 빠지고, 확인이 안 되면 멈춘다."""
    R = c.post("/records/lookup", {"records": [{"recordName": i} for i in ids], "zoneID": ZONE})["records"] if ids else []
    bad = [r for r in R if r.get("serverErrorCode") not in (None, "NOT_FOUND", "UNKNOWN_ITEM")]
    if bad: sys.exit(f"앨범 상태를 확인하지 못했습니다. 잠시 뒤 다시 실행하세요: {bad[0]}")
    return {r["recordName"]: r for r in R if r.get("recordType") == "CPLAlbum" and not val(r, "isDeleted")}


def members(c, album):
    f = [{"fieldName": "parentId", "comparator": "EQUALS", "fieldValue": {"type": "STRING", "value": album}}]
    return {r["recordName"] for A, _ in pages(c, "CPLContainerRelationLiveByAssetDate", f, keys=["masterRef", "itemId", "recordName"]) for r in A}


def apply(d):
    c, made = Cloud(d), {"from": "iphone", "albums": []}
    def note(): (d / "made.json").write_text(json.dumps(made, ensure_ascii=False), encoding="utf8")
    try:
        for w in json.loads((d / "albums.json").read_text(encoding="utf8")):
            aid = str(uuid.uuid4()).upper()
            made["albums"].append({"name": w["name"], "id": aid, "ids": w["ids"]}); note()   # 보내기 전에 적어 둬야 중간에 끊겨도 되돌릴 수 있다
            bad = modify(c, [{"operationType": "create", "record": {"recordName": aid, "recordType": "CPLAlbum", "fields": {
                "albumNameEnc": {"type": "ENCRYPTED_BYTES", "value": base64.b64encode(w["name"].encode()).decode()}, "albumType": {"type": "INT64", "value": 0},
                "isDeleted": {"type": "INT64", "value": 0}, "isExpunged": {"type": "INT64", "value": 0}, "position": {"type": "INT64", "value": int(time.time() * 1000)},
                "sortType": {"type": "INT64", "value": 1}, "sortAscending": {"type": "INT64", "value": 1}}}}])
            if bad and aid not in lookup(c, [aid]): sys.exit(f"앨범을 만들지 못했습니다: {bad[0]}")
            for k in range(0, len(w["ids"]), 100):
                bad = modify(c, [{"operationType": "create", "record": {"recordName": f"{i}-IN-{aid}", "recordType": "CPLContainerRelation", "fields": {
                    "itemId": {"type": "STRING", "value": i}, "containerId": {"type": "STRING", "value": aid}, "position": {"type": "INT64", "value": 1024 * (k + j + 1)}}}} for j, i in enumerate(w["ids"][k:k + 100])])
                if bad: print(f"  {w['name']}: {len(bad)}장 거절됨, 예: {bad[0].get('serverErrorCode')} {bad[0].get('reason', '')}")
            want = set(w["ids"])
            for n in range(6):   # 목록에 반영되기까지 몇 초 걸릴 수 있다
                got = members(c, aid)
                if got >= want: break
                time.sleep(3)
            print(f"  {w['name']}: {len(got & want)}/{len(want)}장 확인", flush=True)
    finally: c.close()


def undo(d):
    c, made, kept = Cloud(d), json.loads((d / "made.json").read_text(encoding="utf8")), []
    try:
        found = lookup(c, [a["id"] for a in made["albums"]])
        for a in made["albums"]:
            r = found.get(a["id"])
            if not r: continue
            if members(c, a["id"]) - set(a["ids"]): kept.append(a["name"]); continue   # 본인이 사진을 더 넣은 앨범은 남긴다
            bad = modify(c, [{"operationType": "update", "record": {"recordName": a["id"], "recordType": "CPLAlbum", "recordChangeTag": r["recordChangeTag"], "fields": {"isDeleted": {"type": "INT64", "value": 1}}}}])
            if bad: sys.exit(f"'{a['name']}' 앨범을 되돌리지 못했습니다: {bad[0]}")
    finally: c.close()
    (d / "made.json").rename(d / f"undone-{int(time.time())}.json")
    logout(d)
    print("만든 앨범만 없앴습니다. 사진은 그대로입니다." + (f" 사진을 더 넣으신 앨범은 남겼습니다: {', '.join(kept)}" if kept else ""))


def logout(d): shutil.rmtree(d / "browser-profile", ignore_errors=True)   # 로그인 정보가 든 브라우저 폴더(이 프로그램이 만든 것)
