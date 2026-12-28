// 맥 사진 앱: 미리보기 읽기 / 앨범 만들기 / 만든 앨범 되돌리기. 사진을 지우는 코드는 없다.
// 사용: open -n PhotoSort.app --args read <작업 폴더> <장수(0=전부)>
//       open -n PhotoSort.app --args make <작업 폴더>    albums.json [{name, ids}] → made.json
//       open -n PhotoSort.app --args undo <작업 폴더>    made.json 에 적힌 앨범만 없앤다
// 끝나면 작업 폴더의 status.txt 첫 줄이 done / denied / error 가 된다.
import AppKit
import Photos
import Vision

let A = CommandLine.arguments
guard A.count >= 3, ["read", "make", "undo"].contains(A[1]) else { print("read|make|undo <folder> [count]"); exit(2) }
let dir = URL(fileURLWithPath: A[2])
func file(_ n: String) -> URL { dir.appendingPathComponent(n) }
func status(_ s: String) { try? s.write(to: file("status.txt"), atomically: true, encoding: .utf8) }
func finish(_ s: String) -> Never { status(s); exit(0) }
func save(_ x: Any, _ n: String) throws { try JSONSerialization.data(withJSONObject: x).write(to: file(n), options: .atomic) }
func load(_ n: String) throws -> Any { try JSONSerialization.jsonObject(with: Data(contentsOf: file(n))) }
func total() -> Int { PHAsset.fetchAssets(with: nil).count }
func change(_ f: @escaping () -> Void) throws { try PHPhotoLibrary.shared().performChangesAndWait(f) }

func read() throws -> Never {
    let o = PHFetchOptions(); o.sortDescriptors = [NSSortDescriptor(key: "creationDate", ascending: false)]
    let all = PHAsset.fetchAssets(with: .image, options: o), limit = A.count > 3 ? Int(A[3]) ?? 0 : 0
    let n = limit > 0 ? min(limit, all.count) : all.count
    let assets = (0..<n).map { all.object(at: $0) }, lock = NSLock()
    var rows = [[String: Any]?](repeating: nil, count: n), finished = 0
    try FileManager.default.createDirectory(at: file("thumbs"), withIntermediateDirectories: true)
    DispatchQueue.concurrentPerform(iterations: 4) { w in
        for i in stride(from: w, to: n, by: 4) { autoreleasepool {
            let a = assets[i]; var c: CGImage?
            for mode in [PHImageRequestOptionsDeliveryMode.highQualityFormat, .fastFormat] where c == nil {   // 원본이 아이클라우드에만 있으면 작은 것이라도
                let r = PHImageRequestOptions()
                r.isSynchronous = true; r.isNetworkAccessAllowed = false; r.deliveryMode = mode; r.resizeMode = .fast
                PHImageManager.default().requestImage(for: a, targetSize: CGSize(width: 384, height: 384), contentMode: .aspectFit, options: r) { im, _ in c = im?.cgImage(forProposedRect: nil, context: nil, hints: nil) }
            }
            if let cg = c {
                let f = VNDetectFaceRectanglesRequest(); try? VNImageRequestHandler(cgImage: cg).perform([f])
                let name = String(format: "thumbs/%06d.jpg", i)
                try? NSBitmapImageRep(cgImage: cg).representation(using: .jpeg, properties: [.compressionFactor: 0.8])?.write(to: file(name))
                var m: [String: Any] = ["id": a.localIdentifier, "file": name, "t": a.creationDate?.timeIntervalSince1970 ?? 0,
                    "shot": a.mediaSubtypes.contains(.photoScreenshot), "fav": a.isFavorite,
                    "face": Double((f.results ?? []).map { $0.boundingBox.width * $0.boundingBox.height }.max() ?? 0),
                    "size": PHAssetResource.assetResources(for: a).reduce(0) { $0 + (($1.value(forKey: "fileSize") as? Int) ?? 0) }]
                if let l = a.location?.coordinate { m["lat"] = l.latitude; m["lon"] = l.longitude }
                lock.lock(); rows[i] = m; lock.unlock()
            }
            lock.lock(); finished += 1; if finished % 200 == 0 { status("reading \(finished)/\(n)") }; lock.unlock()
        } }
    }
    let got = rows.compactMap { $0 }
    try save(got, "list.json")
    finish("done\nread \(got.count) of \(n)")
}

func make() throws -> Never {
    let want = try load("albums.json") as! [[String: Any]], before = total()
    guard !FileManager.default.fileExists(atPath: file("made.json").path) else { finish("error\nmade.json already exists: undo first") }
    var made: [String: Any] = ["albums": [[String: Any]]()], list: [[String: Any]] = [], folder = "", bad: [String] = []
    try change { let r = PHCollectionListChangeRequest.creationRequestForCollectionList(withTitle: "사진 정리"); folder = r.placeholderForCreatedCollectionList.localIdentifier }
    made["folder"] = folder; try save(made, "made.json")
    for w in want {
        let name = w["name"] as! String, ids = w["ids"] as! [String]; var aid = ""
        let f = PHCollectionList.fetchCollectionLists(withLocalIdentifiers: [folder], options: nil).firstObject!
        try change {
            let r = PHAssetCollectionChangeRequest.creationRequestForAssetCollection(withTitle: name), p = r.placeholderForCreatedAssetCollection
            aid = p.localIdentifier; PHCollectionListChangeRequest(for: f)?.addChildCollections([p] as NSArray)
        }
        list.append(["name": name, "id": aid, "ids": ids]); made["albums"] = list; try save(made, "made.json")   // 중간에 멈춰도 되돌릴 수 있게 바로 적는다
        let col = PHAssetCollection.fetchAssetCollections(withLocalIdentifiers: [aid], options: nil).firstObject!
        for k in stride(from: 0, to: ids.count, by: 1000) {
            let part = PHAsset.fetchAssets(withLocalIdentifiers: Array(ids[k..<min(k + 1000, ids.count)]), options: nil)
            try change { PHAssetCollectionChangeRequest(for: col)?.addAssets(part) }
        }
        let n = PHAsset.fetchAssets(in: col, options: nil).count
        if n != ids.count { bad.append("\(name) \(n)/\(ids.count)") }
        status("making \(list.count)/\(want.count)")
    }
    finish("done\nalbums \(list.count)\nphotos \(before) -> \(total())\nmismatch \(bad)")
}

func undo() throws -> Never {
    let made = try load("made.json") as! [String: Any], before = total()
    var kept: [String] = [], gone: [PHAssetCollection] = []
    for m in made["albums"] as! [[String: Any]] {
        guard let c = PHAssetCollection.fetchAssetCollections(withLocalIdentifiers: [m["id"] as! String], options: nil).firstObject else { continue }
        let ours = Set(m["ids"] as! [String]); var extra = 0
        PHAsset.fetchAssets(in: c, options: nil).enumerateObjects { a, _, _ in if !ours.contains(a.localIdentifier) { extra += 1 } }
        if extra > 0 { kept.append("\(m["name"]!) (+\(extra))") } else { gone.append(c) }   // 본인이 사진을 더 넣은 앨범은 남긴다
    }
    // 앨범(묶음)만 없앤다. 안에 있던 사진은 보관함에 그대로 남는다.
    try change {
        PHAssetCollectionChangeRequest.deleteAssetCollections(gone as NSArray)
        if kept.isEmpty { PHCollectionListChangeRequest.deleteCollectionLists(PHCollectionList.fetchCollectionLists(withLocalIdentifiers: [made["folder"] as! String], options: nil)) }
    }
    try FileManager.default.moveItem(at: file("made.json"), to: file("undone-\(Int(Date().timeIntervalSince1970)).json"))
    finish("done\nremoved \(gone.count) albums\nphotos \(before) -> \(total())\nkept \(kept)")
}

let app = NSApplication.shared
app.setActivationPolicy(.regular)
DispatchQueue.main.async {
    app.activate(ignoringOtherApps: true)
    status("waiting for permission")
    PHPhotoLibrary.requestAuthorization(for: .readWrite) { s in
        guard s == .authorized || s == .limited else { finish("denied") }
        DispatchQueue.global().async {
            do { switch A[1] { case "read": try read(); case "make": try make(); default: try undo() } }
            catch { finish("error\n\(error)") }
        }
    }
}
app.run()
