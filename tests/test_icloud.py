"""로그인 없이 하는 시험: 가짜 iCloud(메모리)로 읽기→앨범→되돌리기 순서와 안전장치를 확인한다. 실제 iCloud 응답과 같은지는 실기로만 안다."""
import base64, json, pathlib, plistlib, sys, tempfile, io
R=pathlib.Path(__file__).resolve().parent; sys.path.insert(0,str(R.parent/"photo-sort"))
import src_icloud as S
from PIL import Image
N=450; DB={}; calls=[]; ASC=[False]; tmp=pathlib.Path(tempfile.mkdtemp()); b=tmp/"thumb.jpg"; Image.new("RGB",(300,200),"red").save(b)
f=lambda v:{"value":v}
for i in range(N):
    DB[f"M{i}"]={"recordName":f"M{i}","recordType":"CPLMaster","fields":{"itemType":f("com.apple.quicktime-movie" if i%50==7 else "public.heic"),"resOriginalRes":f({"size":1000+i}),"resJPEGThumbRes":f({"downloadURL":tmp.as_uri()+"/${f}"})}}
    DB[f"A{i}"]={"recordName":f"A{i}","recordType":"CPLAsset","recordChangeTag":"t","fields":{"masterRef":f({"recordName":f"M{i}"}),"assetDate":f((2_000_000_000-i*100)*1000),"assetSubtypeV2":f(3 if i==1 else 0),"isFavorite":f(int(i==2)),**({"locationEnc":f(base64.b64encode(plistlib.dumps({"lat":37.5,"lon":127.0})).decode())} if i==3 else {})}}
class Fake:
    def __init__(s,d,wait=0): (d/"browser-profile").mkdir(exist_ok=True)
    def close(s): pass
    def post(s,path,body):
        calls.append((path,body)); assert body["zoneID"]=={"zoneName":"PrimarySync"}
        if path=="/records/query":
            q={x["fieldName"]:x["fieldValue"]["value"] for x in body["query"]["filterBy"]}; al=q.get("parentId")
            A=[r for r in DB.values() if r["recordType"]=="CPLAsset" and (not al or f'{r["recordName"]}-IN-{al}' in DB)]
            A.sort(key=lambda r:r["fields"]["assetDate"]["value"],reverse=not ASC[0]); A=A[q["startRank"]:][:body["resultsLimit"]//2]
            return {"records":[x for a in A for x in (DB[a["fields"]["masterRef"]["value"]["recordName"]],a)]}
        if path=="/records/lookup": return {"records":[DB.get(x["recordName"],{"recordName":x["recordName"],"serverErrorCode":"NOT_FOUND"}) for x in body["records"]]}
        out=[]
        for o in body["operations"]:
            r=o["record"]
            if o["operationType"]=="create" and r["recordName"] in DB: out.append({"recordName":r["recordName"],"serverErrorCode":"SERVER_RECORD_CHANGED"}); continue
            DB.setdefault(r["recordName"],{"recordName":r["recordName"],"recordType":r["recordType"],"recordChangeTag":"t","fields":{}})["fields"].update(r["fields"]); out.append(DB[r["recordName"]])
        return {"records":out}
S.Cloud=Fake; photos=lambda:json.dumps({k:v for k,v in DB.items() if k[0] in "AM" and "-IN-" not in k and v["recordType"] in("CPLAsset","CPLMaster")}); before=photos()
for asc,count in ((False,120),(True,120),(False,0)):
    ASC[0]=asc; d=pathlib.Path(tempfile.mkdtemp()); (d/"thumbs").mkdir(); S.scan(d,count); L=json.load(open(d/"list.json"))
    assert len(L)==(count or N-9) and L[0]["id"]=="A0" and L[1]["shot"] and L[2]["fav"] and L[3]["lat"]==37.5 and all((d/m["file"]).exists() for m in L),(asc,count,len(L))
ids=[m["id"] for m in L]; json.dump([{"name":"삭제 후보","ids":ids[:230]},{"name":"동물","ids":ids[230:240]}],open(d/"albums.json","w")); S.apply(d)
made=json.load(open(d/"made.json"))["albums"]; assert len(S.members(Fake(d),made[0]["id"]))==230
DB[f'A400-IN-{made[1]["id"]}']={"recordName":"x","recordType":"CPLContainerRelation","fields":{}}   # 본인이 사진을 더 넣은 앨범
S.undo(d); assert DB[made[0]["id"]]["fields"]["isDeleted"]["value"]==1 and DB[made[1]["id"]]["fields"]["isDeleted"]["value"]==0 and not (d/"browser-profile").exists() and photos()==before
try: S.modify(Fake(d),[{"record":{"recordType":"CPLAsset"}}]); raise SystemExit("안전장치 실패")
except AssertionError: pass
print("아이폰+윈도우 흐름 OK (가짜 iCloud)")
