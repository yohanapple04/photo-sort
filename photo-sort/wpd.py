"""윈도우 기본 기능(WPD)으로 USB 에 꽂은 폰을 읽고, 폰 안에서 파일을 옮긴다. 따로 설치할 것이 없다.
COM 함수를 번호로 직접 부른다. 번호와 식별자는 mingw-w64 의 portabledeviceapi.h / portabledevicetypes.h / portabledevice.h 와 맞췄다.
파일을 지우는 함수(IPortableDeviceContent::Delete)는 부르지 않는다."""
import ctypes as C, datetime, re, struct, uuid
from ctypes import byref, c_uint16, c_uint32, c_uint64, c_void_p, c_wchar_p

FUNC = getattr(C, "WINFUNCTYPE", C.CFUNCTYPE)   # 맥에서는 가짜 장치로 시험할 때만 쓴다


class GUID(C.Structure): _fields_ = [("b", C.c_ubyte * 16)]
class KEY(C.Structure): _fields_ = [("g", GUID), ("pid", c_uint32)]
class PROPVARIANT(C.Structure): _fields_ = [("vt", c_uint16), ("r", c_uint16 * 3), ("v", c_uint64), ("w", c_uint64)]


def guid(s): return GUID((C.c_ubyte * 16)(*uuid.UUID(s).bytes_le))
def key(s, pid): return KEY(guid(s), pid)


OBJ, CLI = "ef6b490d-5cd8-437a-affc-da8b60ee4a3c", "204d9f0c-2292-4080-9f42-40664e70f859"
PARENT, NAME, FORMAT, SIZE, FILENAME, CREATED, MODIFIED, TYPE = (key(OBJ, n) for n in (3, 4, 6, 11, 12, 18, 19, 7))
FOLDER, FUNCTIONAL = "27e2e392-a111-48e0-ab0c-e17705a05f85", "99ed0160-17ff-4c44-9d98-1d7a6f941921"
PROPS_ONLY = "30010000-ae6c-4804-98ba-c57b46965fe7"
DEFAULT, THUMB = key("e81e79be-34f0-41bf-b53f-f1a06ae87842", 0), key("c7c407ba-98fa-46b5-9960-23fec124cfde", 0)
CLS = dict(manager=("0af10cec-2ecd-4b92-9581-34f6ae0637f3", "a1567595-4c2f-4574-a6fa-ecef917b9a40"),
           device=("728a21c5-3d9e-48d7-9810-864848f0f404", "625e2df8-6392-4cf0-9ad1-3cfa5f17775c"),
           values=("0c15d503-d017-47ce-9016-7b3f978721cc", "6848f6f2-3155-4f86-b6f5-263eeeab3143"),
           keys=("de2d022d-2480-43be-97f0-d1fa2cf98f4f", "dada2357-e0ad-492e-98db-dd61c53ba353"),
           variants=("08a99e2f-6d6d-4b80-af5a-baf2bcbe4cb9", "89b2e422-4f1b-4316-bcef-a44afea83eb3"))


class WpdError(OSError):
    def __init__(self, hr, what): self.hr = hr & 0xffffffff; super().__init__(f"{what} 실패 0x{self.hr:08X}")


class Com:
    """COM 물건 하나. call(번호, 자료형들, 값들)"""
    def __init__(self, p): self.p = p
    def raw(self, i, types, *a):
        table = C.cast(C.cast(self.p, C.POINTER(c_void_p))[0], C.POINTER(c_void_p))
        return FUNC(C.c_int32, c_void_p, *types)(table[i])(self.p, *a)
    def call(self, i, types, *a, what=""):
        hr = self.raw(i, types, *a)
        if hr < 0: raise WpdError(hr, what or f"함수 {i}")
        return hr
    def get(self, i, types=(), *a, what=""):
        out = c_void_p(); self.call(i, (*types, c_void_p), *a, byref(out), what=what); return Com(out)
    def __del__(self):
        if self.p: self.raw(2, ())


def new(kind):
    c, i = map(guid, CLS[kind]); out = c_void_p()
    f = C.windll.ole32.CoCreateInstance; f.argtypes = [c_void_p, c_void_p, c_uint32, c_void_p, c_void_p]; f.restype = C.c_int32
    hr = f(byref(c), None, 1, byref(i), byref(out))
    if hr < 0: raise WpdError(hr, "윈도우 휴대기기 기능 열기(윈도우 N 버전이면 '미디어 기능 팩' 필요)")
    return Com(out)


def take(p):
    """윈도우가 할당한 글자를 읽고 돌려준다."""
    if not p.value: return ""
    s = C.wstring_at(p.value); free(p); return s


def free(p):
    f = C.windll.ole32.CoTaskMemFree; f.argtypes = [c_void_p]; f.restype = None; f(p)


def start():
    f = C.windll.ole32.CoInitializeEx; f.argtypes = [c_void_p, c_uint32]; f.restype = C.c_int32; f(None, 0)


def text_of(v, k):
    p = c_void_p(); return take(p) if v.raw(8, (c_void_p, c_void_p), byref(k), byref(p)) >= 0 else ""


def date_of(v, k):
    x = PROPVARIANT()
    if v.raw(6, (c_void_p, c_void_p), byref(k), byref(x)) < 0: return 0
    if x.vt == 7: return (datetime.datetime(1899, 12, 30) + datetime.timedelta(days=struct.unpack("d", struct.pack("Q", x.v))[0])).timestamp()
    if x.vt == 31:
        s = take(c_void_p(x.v)); m = re.match(r"(\d{4})\D?(\d\d)\D?(\d\d)\D(\d\d)\D?(\d\d)\D?(\d\d)", s)
        return datetime.datetime(*map(int, m.groups())).timestamp() if m else 0
    return 0


def devices():
    m = new("manager"); m.raw(4, ()); n = c_uint32(0)
    m.call(3, (c_void_p, c_void_p), None, byref(n), what="기기 찾기")
    if not n.value: return []
    a = (c_void_p * n.value)(); m.call(3, (c_void_p, c_void_p), a, byref(n), what="기기 찾기")
    out = []
    for p in a[:n.value]:
        i = take(c_void_p(p)); label = []
        for f in (5, 7):   # 이름, 제조사
            k, b = c_uint32(256), C.create_unicode_buffer(256)
            label.append(b.value if m.raw(f, (c_wchar_p, c_void_p, c_void_p), i, b, byref(k)) >= 0 else "")
        out.append((i, *label))
    return out


class Device:
    def __init__(self, dev_id):
        v = new("values")
        v.call(7, (c_void_p, c_wchar_p), byref(key(CLI, 2)), "PhotoSort")
        for pid, n in ((3, 1), (4, 0), (5, 0), (8, 0x20000)): v.call(9, (c_void_p, c_uint32), byref(key(CLI, pid)), n)
        self.dev = new("device"); self.dev.call(3, (c_wchar_p, c_void_p), dev_id, v.p, what="폰 열기")
        self.content = self.dev.get(5); self.props = self.content.get(4); self.res = self.content.get(5)
        self.keys = new("keys")
        for k in (NAME, FILENAME, SIZE, CREATED, MODIFIED, TYPE): self.keys.call(5, (c_void_p,), byref(k))

    def info(self, oid):
        v = self.props.get(5, (c_wchar_p, c_void_p), oid, self.keys.p, what="정보 읽기"); n, g = c_uint64(0), GUID()
        v.raw(14, (c_void_p, c_void_p), byref(SIZE), byref(n)); v.raw(28, (c_void_p, c_void_p), byref(TYPE), byref(g))
        kind = str(uuid.UUID(bytes_le=bytes(g.b)))
        return {"oid": oid, "name": text_of(v, FILENAME) or text_of(v, NAME), "size": n.value, "t": date_of(v, CREATED) or date_of(v, MODIFIED), "dir": kind in (FOLDER, FUNCTIONAL)}

    def ids(self, parent):
        e = self.content.get(3, (c_uint32, c_wchar_p, c_void_p), 0, parent, None, what="폴더 열기")
        while True:
            a, n = (c_void_p * 64)(), c_uint32(0)
            hr = e.call(3, (c_uint32, c_void_p, c_void_p), 64, a, byref(n), what="목록 읽기")
            for p in a[:n.value]: yield take(c_void_p(p))
            if hr != 0 or not n.value: return

    def children(self, parent): return [self.info(i) for i in self.ids(parent)]

    def read(self, oid, thumb=False):
        size, s = c_uint32(0), c_void_p()
        self.res.call(5, (c_wchar_p, c_void_p, c_uint32, c_void_p, c_void_p), oid, byref(THUMB if thumb else DEFAULT), 0, byref(size), byref(s), what="사진 읽기")
        st, k, out = Com(s), max(size.value, 262144), []
        buf, n = C.create_string_buffer(k), c_uint32(0)
        while True:
            st.call(3, (c_void_p, c_uint32, c_void_p), buf, k, byref(n), what="사진 읽기")
            if not n.value: return b"".join(out)
            out.append(buf.raw[:n.value])

    def mkdir(self, parent, name):
        v = new("values")
        for k, s in ((PARENT, parent), (NAME, name), (FILENAME, name)): v.call(7, (c_void_p, c_wchar_p), byref(k), s)
        v.call(27, (c_void_p, c_void_p), byref(TYPE), byref(guid(FOLDER))); v.call(27, (c_void_p, c_void_p), byref(FORMAT), byref(guid(PROPS_ONLY)))
        p = c_void_p(); self.content.call(6, (c_void_p, c_void_p), v.p, byref(p), what="폴더 만들기"); return take(p)

    def move(self, oids, dest):
        """폰 안에서 자리만 옮긴다(복사하고 지우는 방식이 아니다). 지원하지 않는 폰이면 WpdError."""
        c, keep = new("variants"), []
        for o in oids:
            b = C.create_unicode_buffer(o); keep.append(b); c.call(5, (c_void_p,), byref(PROPVARIANT(vt=31, v=C.addressof(b))))   # VT_LPWSTR, Add 가 복사해 간다
        r = c_void_p(); hr = self.content.raw(11, (c_void_p, c_wchar_p, c_void_p), c.p, dest, byref(r))
        if r.value: Com(r)
        if hr < 0: raise WpdError(hr, "폰 안에서 옮기기")
