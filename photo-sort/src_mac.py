"""아이폰 + 맥: 맥 사진 앱에 앨범을 만든다. iCloud 사진이 켜져 있으면 아이폰에도 나타난다."""
import json, os, pathlib, subprocess, sys
APP = pathlib.Path(__file__).parent / "mac/PhotoSort.app"


def call(d, cmd, *more):
    st = d / "status.txt"; st.unlink(missing_ok=True)
    print("'사진 정리' 앱이 사진 접근을 물으면 [전체 접근 허용]을 눌러 주세요", flush=True)
    r = subprocess.run(["open", "-n", "-W", str(APP), "--args", cmd, str(d), *map(str, more)], capture_output=True, text=True)
    s = st.read_text(encoding="utf8") if st.exists() else "앱이 열리지 않음 " + r.stderr
    if s.startswith("denied"): sys.exit("사진 접근이 거부됐습니다. 시스템 설정 → 개인정보 보호 및 보안 → 사진 → '사진 정리'를 전체 접근으로 바꾸고 다시 실행하세요")
    if not s.startswith("done"): sys.exit("맥 앱 오류: " + s)
    print(s[5:])


def scan(d, count): call(d, "read", count)


def apply(d):
    call(d, "make")
    m = json.loads((d / "made.json").read_text(encoding="utf8")); m["from"] = "mac"
    (d / "made.json").write_text(json.dumps(m, ensure_ascii=False), encoding="utf8")


def undo(d):
    print("맥이 '앨범을 삭제하도록 허용하겠습니까?'라고 물으면 [삭제]를 눌러 주세요. 앨범만 없어지고 사진은 그대로입니다", flush=True)
    call(d, "undo")
