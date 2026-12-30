import Foundation
import Vision
import AppKit

// Usage: ocr <image.png>
// Output (一行一个文本块, 按视觉顺序从上到下、从左到右):
//   L<行号><TAB>text<TAB>x<TAB>y<TAB>w<TAB>h
// 同一行号表示这些文本块在同一视觉行（同一联系人行的多段文字会被合并）。
// 坐标是原图像素坐标，原点左上角。

guard CommandLine.arguments.count >= 2 else {
    fputs("usage: ocr <image.png>\n", stderr)
    exit(1)
}
let path = CommandLine.arguments[1]
guard let img = NSImage(contentsOfFile: path),
      let cg = img.cgImage(forProposedRect: nil, context: nil, hints: nil) else {
    fputs("cannot load image: \(path)\n", stderr)
    exit(1)
}

let W = CGFloat(cg.width)
let H = CGFloat(cg.height)

let req = VNRecognizeTextRequest { request, error in
    if let error = error {
        fputs("ocr error: \(error)\n", stderr)
        return
    }
    guard let obs = request.results as? [VNRecognizedTextObservation] else { return }

    struct Box { let t: String; let x: CGFloat; let y: CGFloat; let w: CGFloat; let h: CGFloat }
    var boxes: [Box] = []
    for o in obs {
        guard let c = o.topCandidates(1).first else { continue }
        let b = o.boundingBox
        boxes.append(Box(t: c.string,
                         x: b.origin.x * W,
                         y: (1.0 - b.origin.y - b.size.height) * H,
                         w: b.size.width * W,
                         h: b.size.height * H))
    }

    // 按垂直中心排序，然后贪心归组：与组内中心相差小于行高一半的算同一行
    boxes.sort { $0.y + $0.h / 2 < $1.y + $1.h / 2 }
    var rows: [[Box]] = []
    var rowCenter: [CGFloat] = []
    for b in boxes {
        let cy = b.y + b.h / 2
        if let last = rowCenter.last, abs(cy - last) < max(b.h * 0.6, 12) {
            rows[rows.count - 1].append(b)
            rowCenter[rowCenter.count - 1] = (last + cy) / 2
        } else {
            rows.append([b])
            rowCenter.append(cy)
        }
    }

    for (i, items) in rows.enumerated() {
        for b in items.sorted(by: { $0.x < $1.x }) {
            print(String(format: "L%d\t%@\t%.1f\t%.1f\t%.1f\t%.1f", i, b.t, b.x, b.y, b.w, b.h))
        }
    }
}
req.recognitionLevel = .accurate
req.recognitionLanguages = ["zh-Hans", "en-US"]
req.usesLanguageCorrection = true
req.minimumTextHeight = 0.005

let handler = VNImageRequestHandler(cgImage: cg, options: [:])
do {
    try handler.perform([req])
} catch {
    fputs("perform error: \(error)\n", stderr)
    exit(1)
}
