import AppKit
import Foundation
import CoreText

let args = ProcessInfo.processInfo.arguments
guard args.count >= 2, let data = args[1].data(using: .utf8),
      let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else {
    fputs("json\n", stderr); exit(1)
}
let artist = (obj["artist"] as? String ?? "").uppercased()
let title = (obj["title"] as? String ?? "").uppercased()
let dest = obj["dest"] as? String ?? ""
let size = obj["size"] as? Int ?? 1400
let bg = obj["bg"] as? [Int] ?? [22, 22, 24]
let ink = obj["ink"] as? [Int] ?? [196, 164, 106]
let textRGB = obj["text"] as? [Int] ?? [232, 224, 196]
let motif = obj["motif"] as? Int ?? 0
let noiseSeed = obj["noise"] as? Int ?? 1
let variant = abs(obj["variant"] as? Int ?? 0) % 4
let fontPath = obj["font"] as? String ?? ""
let S = CGFloat(size)

// Misma tabla que portadas.py: (cx, cy, escala). digest[6] % 4
let variantes: [(CGFloat, CGFloat, CGFloat)] = [
    (0.62, 0.46, 1.00),
    (0.50, 0.44, 0.92),
    (0.68, 0.40, 1.08),
    (0.56, 0.38, 0.84),
]
let vv = variantes[variant]
let cx = S * vv.0
let cy = S * vv.1
let sc = vv.2
let ox = S * 0.62
let oy = S * 0.46

func col(_ rgb: [Int], a: CGFloat = 1) -> NSColor {
    NSColor(srgbRed: CGFloat(rgb[0]) / 255, green: CGFloat(rgb[1]) / 255, blue: CGFloat(rgb[2]) / 255, alpha: a)
}
func yTop(_ y: CGFloat) -> CGFloat { S - y }
func xf(_ x: CGFloat, _ y: CGFloat) -> CGPoint {
    CGPoint(x: cx + (x - ox) * sc, y: cy + (y - oy) * sc)
}
func rs(_ r: CGFloat) -> CGFloat { r * sc }
func sw(_ div: CGFloat, floor: CGFloat = 2) -> CGFloat { max(floor, S * sc / div) }
// Ángulos de PIL (grados, sentido horario, y hacia abajo) → Core Graphics.
func pilRad(_ deg: CGFloat) -> CGFloat { -deg * .pi / 180 }

guard let rep = NSBitmapImageRep(
    bitmapDataPlanes: nil, pixelsWide: size, pixelsHigh: size,
    bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true, isPlanar: false,
    colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0
) else { fputs("bitmap\n", stderr); exit(2) }
guard let nsctx = NSGraphicsContext(bitmapImageRep: rep) else { fputs("ctx\n", stderr); exit(2) }
NSGraphicsContext.current = nsctx
let g = nsctx.cgContext
g.setFillColor(col(bg).cgColor)
g.fill(CGRect(x: 0, y: 0, width: S, height: S))

let inkC = col(ink).cgColor
let bgC = col(bg).cgColor
let inkDim = col(ink.map { max(0, Int(Double($0) * 0.55)) }).cgColor

func strokeCircle(cx: CGFloat, cyTop: CGFloat, r: CGFloat, w: CGFloat) {
    g.setStrokeColor(inkC); g.setLineWidth(w)
    g.strokeEllipse(in: CGRect(x: cx - r, y: yTop(cyTop) - r, width: r * 2, height: r * 2))
}
func fillCircle(cx: CGFloat, cyTop: CGFloat, r: CGFloat, color: CGColor = inkC) {
    g.setFillColor(color)
    g.fillEllipse(in: CGRect(x: cx - r, y: yTop(cyTop) - r, width: r * 2, height: r * 2))
}
func strokeEllipseYD(_ x0: CGFloat, _ y0: CGFloat, _ x1: CGFloat, _ y1: CGFloat, w: CGFloat) {
    g.setStrokeColor(inkC); g.setLineWidth(w)
    g.strokeEllipse(in: CGRect(x: x0, y: S - y1, width: x1 - x0, height: y1 - y0))
}
func fillEllipseYD(_ x0: CGFloat, _ y0: CGFloat, _ x1: CGFloat, _ y1: CGFloat, color: CGColor) {
    g.setFillColor(color)
    g.fillEllipse(in: CGRect(x: x0, y: S - y1, width: x1 - x0, height: y1 - y0))
}
func lineYD(_ pts: [CGPoint], w: CGFloat) {
    guard pts.count >= 2 else { return }
    g.setStrokeColor(inkC); g.setLineWidth(w); g.setLineCap(.round); g.setLineJoin(.round)
    g.move(to: CGPoint(x: pts[0].x, y: yTop(pts[0].y)))
    for p in pts.dropFirst() { g.addLine(to: CGPoint(x: p.x, y: yTop(p.y))) }
    g.strokePath()
}
func polyYD(_ pts: [CGPoint], w: CGFloat? = nil, fill: CGColor? = nil) {
    guard let first = pts.first else { return }
    if fill != nil || w != nil {
        g.move(to: CGPoint(x: first.x, y: yTop(first.y)))
        for p in pts.dropFirst() { g.addLine(to: CGPoint(x: p.x, y: yTop(p.y))) }
        g.closePath()
        if let fill { g.setFillColor(fill); g.fillPath() }
        if let w {
            g.setStrokeColor(inkC); g.setLineWidth(w); g.setLineJoin(.miter)
            g.move(to: CGPoint(x: first.x, y: yTop(first.y)))
            for p in pts.dropFirst() { g.addLine(to: CGPoint(x: p.x, y: yTop(p.y))) }
            g.closePath()
            g.strokePath()
        }
    }
}
func arcPIL(cx: CGFloat, cyTop: CGFloat, r: CGFloat, start: CGFloat, end: CGFloat, w: CGFloat) {
    g.setStrokeColor(inkC); g.setLineWidth(w); g.setLineCap(.butt)
    g.addArc(center: CGPoint(x: cx, y: yTop(cyTop)), radius: r,
             startAngle: pilRad(start), endAngle: pilRad(end), clockwise: true)
    g.strokePath()
}
func pieslicePIL(cx: CGFloat, cyTop: CGFloat, r: CGFloat, start: CGFloat, end: CGFloat) {
    let c = CGPoint(x: cx, y: yTop(cyTop))
    g.setFillColor(inkC)
    g.move(to: c)
    g.addArc(center: c, radius: r, startAngle: pilRad(start), endAngle: pilRad(end), clockwise: true)
    g.closePath()
    g.fillPath()
}

switch motif {
case 0:
    fillCircle(cx: cx, cyTop: cy, r: rs(S * 0.22))
    strokeCircle(cx: cx, cyTop: cy, r: rs(S * 0.22) * 1.28, w: max(3, sw(200, floor: 3)))
case 1:
    let r = rs(S * 0.28)
    strokeCircle(cx: cx, cyTop: cy, r: r, w: sw(90, floor: 6))
    for k in [0.22, 0.38, 0.52, 0.66, 0.80] as [CGFloat] {
        strokeCircle(cx: cx, cyTop: cy, r: r * k, w: max(2, sw(280)))
    }
    fillCircle(cx: cx, cyTop: cy, r: r * 0.14)
case 2:
    let r = rs(S * 0.18)
    let off = rs(S * 0.11)
    let offy = rs(S * 0.02)
    strokeCircle(cx: cx - off, cyTop: cy, r: r, w: sw(90, floor: 6))
    strokeCircle(cx: cx + off, cyTop: cy + offy, r: r, w: sw(90, floor: 6))
case 3:
    let r = rs(S * 0.26)
    // Motivo original: se mantiene la aproximación previa de ángulos.
    g.setStrokeColor(inkC); g.setLineWidth(max(8, sw(70, floor: 8))); g.setLineCap(.round)
    g.addArc(center: CGPoint(x: cx, y: yTop(cy)), radius: r,
             startAngle: 40 * .pi / 180, endAngle: 300 * .pi / 180, clockwise: false)
    g.strokePath()
    fillCircle(cx: cx + r, cyTop: cy, r: max(6, sw(70, floor: 6)))
case 4:
    let a = xf(S * 0.35, S * 0.15), b = xf(S * 0.95, S * 0.72)
    let c = xf(S * 0.42, S * 0.10), d = xf(S * 0.98, S * 0.64)
    lineYD([a, b], w: max(10, sw(55, floor: 10)))
    lineYD([c, d], w: max(3, sw(140, floor: 3)))
case 5:
    let sunP = xf(S * 0.62, S * 0.42)
    fillCircle(cx: sunP.x, cyTop: sunP.y, r: rs(S * 0.16))
    let yH = S * 0.52
    let e1a = xf(-S * 0.1, yH), e1b = xf(S * 0.7, S * 1.15)
    let e2a = xf(S * 0.4, yH * 0.98), e2b = xf(S * 1.2, S * 1.2)
    fillEllipseYD(e1a.x, e1a.y, e1b.x, e1b.y, color: inkDim)
    fillEllipseYD(e2a.x, e2a.y, e2b.x, e2b.y, color: inkDim)
case 6:
    let r = rs(S * 0.30)
    strokeCircle(cx: cx, cyTop: cy, r: r, w: max(5, sw(100, floor: 5)))
    strokeCircle(cx: cx, cyTop: cy, r: r * 0.86, w: max(2, sw(220)))
    fillCircle(cx: cx + r * 0.72, cyTop: cy + r * 0.28, r: max(8, sw(70, floor: 8)))
case 7:
    let p = xf(S * 0.58, S * 0.40)
    fillCircle(cx: p.x, cyTop: p.y, r: rs(S * 0.20))
    let a = xf(S * 0.08, S * 0.35), b = xf(S * 1.05, S * 1.35)
    let boxCX = (a.x + b.x) / 2, boxCY = (a.y + b.y) / 2
    let rad = (abs(b.x - a.x) + abs(b.y - a.y)) / 4
    g.setStrokeColor(inkC); g.setLineWidth(max(6, sw(80, floor: 6)))
    g.addArc(center: CGPoint(x: boxCX, y: yTop(boxCY)), radius: rad,
             startAngle: 200 * .pi / 180, endAngle: 340 * .pi / 180, clockwise: false)
    g.strokePath()
case 8:
    let r = rs(S * 0.22)
    fillCircle(cx: cx, cyTop: cy, r: r)
    fillCircle(cx: cx + rs(S * 0.10), cyTop: cy - rs(S * 0.04), r: r * 0.92, color: bgC)
    strokeCircle(cx: cx, cyTop: cy, r: r * 1.32, w: max(3, sw(200, floor: 3)))
case 9:
    let nodes: [(CGFloat, CGFloat)] = [
        (-0.16, -0.10), (-0.04, -0.16), (0.10, -0.08),
        (0.18, 0.04), (0.06, 0.12), (-0.10, 0.08),
        (0.00, -0.02), (0.14, -0.18),
    ]
    let pts = nodes.map { CGPoint(x: cx + rs(S * $0.0), y: cy + rs(S * $0.1)) }
    let edges = [(0, 1), (1, 2), (2, 3), (3, 4), (4, 5), (5, 0), (1, 6), (6, 3), (2, 7)]
    for e in edges { lineYD([pts[e.0], pts[e.1]], w: max(2, sw(220))) }
    for p in pts { fillCircle(cx: p.x, cyTop: p.y, r: max(5, sw(90, floor: 5))) }
case 10:
    let nPts = 48
    for i in 0..<5 {
        var pts: [CGPoint] = []
        for k in 0...nPts {
            let t = CGFloat(k) / CGFloat(nPts)
            let x = S * (0.38 + 0.50 * t)
            let y = S * 0.46 + CGFloat(i - 2) * S * 0.055 + sin(t * .pi * 2.2 + CGFloat(i) * 0.7) * S * 0.028
            pts.append(xf(x, y))
        }
        lineYD(pts, w: max(3, sw(160, floor: 3)))
    }
case 11:
    let r = rs(S * 0.13)
    fillCircle(cx: cx, cyTop: cy, r: r)
    for i in 0..<8 {
        let ang = (-90.0 + Double(i) * 45.0 + 8.0) * .pi / 180.0
        let inner = r * 1.28, outer = r * 1.72
        let cang = CGFloat(cos(ang)), sang = CGFloat(sin(ang))
        lineYD([
            CGPoint(x: cx + inner * cang, y: cy + inner * sang),
            CGPoint(x: cx + outer * cang, y: cy + outer * sang),
        ], w: max(5, sw(110, floor: 5)))
    }
case 12:
    let cell = rs(S * 0.11)
    let kinds = ["sq", "fc", "ci", "fs", "ci", "fc", "ci", "sq", "fs"]
    for (n, kind) in kinds.enumerated() {
        let i = n % 3, j = n / 3
        let x = cx + CGFloat(i - 1) * cell
        let y = cy + CGFloat(j - 1) * cell
        let half = cell * 0.36
        if kind == "ci" {
            strokeCircle(cx: x, cyTop: y, r: half, w: max(3, sw(160, floor: 3)))
        } else if kind == "fc" {
            fillCircle(cx: x, cyTop: y, r: half)
        } else if kind == "sq" {
            g.setStrokeColor(inkC); g.setLineWidth(max(3, sw(160, floor: 3)))
            g.stroke(CGRect(x: x - half, y: yTop(y + half), width: half * 2, height: half * 2))
        } else {
            g.setFillColor(inkC)
            g.fill(CGRect(x: x - half, y: yTop(y + half), width: half * 2, height: half * 2))
        }
    }
case 13:
    func diamond(_ r: CGFloat, w: CGFloat) {
        polyYD([
            CGPoint(x: cx, y: cy - r), CGPoint(x: cx + r, y: cy),
            CGPoint(x: cx, y: cy + r), CGPoint(x: cx - r, y: cy),
        ], w: w)
    }
    for item in [(0.26, 70.0), (0.19, 110.0), (0.12, 150.0), (0.06, 180.0)] as [(CGFloat, CGFloat)] {
        diamond(rs(S * item.0), w: max(3, sw(item.1, floor: 3)))
    }
    let half = rs(S * 0.155)
    g.setStrokeColor(inkC); g.setLineWidth(max(2, sw(200)))
    g.stroke(CGRect(x: cx - half, y: yTop(cy + half), width: half * 2, height: half * 2))
case 14:
    let cell = rs(S * 0.13)
    let x0 = cx - 1.5 * cell, y0 = cy - cell
    for j in 0..<2 {
        for i in 0..<3 {
            let x = x0 + CGFloat(i) * cell
            let y = y0 + CGFloat(j) * cell
            if (i + j) % 2 == 0 {
                pieslicePIL(cx: x, cyTop: y, r: cell, start: 0, end: 90)
            } else {
                pieslicePIL(cx: x + cell, cyTop: y + cell, r: cell, start: 180, end: 270)
            }
        }
    }
case 15:
    let n = 13
    let barW = max(4, rs(S * 0.016))
    let gap = max(3, rs(S * 0.012))
    let total = CGFloat(n) * barW + CGFloat(n - 1) * gap
    let x0 = cx - total / 2
    for i in 0..<n {
        let h = max(8, (0.06 + 0.28 * abs(sin(CGFloat(i) * 0.70 + 0.4))) * S * sc)
        let x = x0 + CGFloat(i) * (barW + gap)
        g.setFillColor(inkC)
        g.fill(CGRect(x: x, y: yTop(cy + h / 2), width: barW, height: h))
    }
case 16:
    strokeEllipseYD(cx - rs(S * 0.28), cy - rs(S * 0.14), cx + rs(S * 0.28), cy + rs(S * 0.14), w: max(3, sw(160, floor: 3)))
    strokeEllipseYD(cx - rs(S * 0.16), cy - rs(S * 0.24), cx + rs(S * 0.16), cy + rs(S * 0.24), w: max(3, sw(160, floor: 3)))
    strokeEllipseYD(cx - rs(S * 0.22), cy - rs(S * 0.10), cx + rs(S * 0.22), cy + rs(S * 0.10), w: max(2, sw(220)))
    fillCircle(cx: cx, cyTop: cy, r: max(6, sw(80, floor: 6)))
    fillCircle(cx: cx + rs(S * 0.28), cyTop: cy, r: max(8, sw(70, floor: 8)))
case 17:
    let moon = rs(S * 0.07)
    fillCircle(cx: cx + rs(S * 0.12), cyTop: cy - rs(S * 0.16), r: moon)
    fillCircle(cx: cx + rs(S * 0.16), cyTop: cy - rs(S * 0.18), r: moon * 0.78, color: bgC)
    lineYD([
        CGPoint(x: cx - rs(S * 0.28), y: cy + rs(S * 0.20)),
        CGPoint(x: cx - rs(S * 0.08), y: cy - rs(S * 0.06)),
        CGPoint(x: cx + rs(S * 0.04), y: cy + rs(S * 0.10)),
        CGPoint(x: cx + rs(S * 0.16), y: cy - rs(S * 0.02)),
        CGPoint(x: cx + rs(S * 0.32), y: cy + rs(S * 0.20)),
    ], w: max(6, sw(90, floor: 6)))
case 18:
    let r = rs(S * 0.24)
    let h = r * 0.866
    polyYD([
        CGPoint(x: cx, y: cy - r),
        CGPoint(x: cx + h, y: cy + r / 2),
        CGPoint(x: cx - h, y: cy + r / 2),
    ], w: max(6, sw(90, floor: 6)))
    let r2 = r * 0.52, h2 = r2 * 0.866
    polyYD([
        CGPoint(x: cx, y: cy - r2),
        CGPoint(x: cx + h2, y: cy + r2 / 2),
        CGPoint(x: cx - h2, y: cy + r2 / 2),
    ], w: max(3, sw(160, floor: 3)))
    lineYD([CGPoint(x: cx, y: cy - r), CGPoint(x: cx, y: cy + r / 2)], w: max(2, sw(200)))
default:
    let base = cy + rs(S * 0.06)
    for item in [(0.12, 120.0), (0.18, 100.0), (0.24, 90.0), (0.30, 80.0)] as [(CGFloat, CGFloat)] {
        let r = rs(S * item.0)
        arcPIL(cx: cx, cyTop: base, r: r, start: 180, end: 0, w: max(5, sw(item.1, floor: 5)))
    }
}

var rng: UInt64 = UInt64(UInt(bitPattern: noiseSeed == 0 ? 1 : noiseSeed))
func rnd() -> UInt64 { rng = rng &* 6364136223846793005 &+ 1; return rng }
if let buf = rep.bitmapData {
    let bpr = rep.bytesPerRow
    let spp = max(3, rep.samplesPerPixel)
    for y in 0..<size {
        for x in 0..<size {
            let d = Int(rnd() % 45) - 22
            let i = y * bpr + x * spp
            for k in 0..<3 {
                let v = Int(buf[i + k]) + d
                buf[i + k] = UInt8(max(0, min(255, v)))
            }
        }
    }
}

func fontOf(_ sz: CGFloat) -> NSFont {
    if !fontPath.isEmpty {
        let url = URL(fileURLWithPath: fontPath) as CFURL
        var err: Unmanaged<CFError>?
        CTFontManagerRegisterFontsForURL(url, .process, &err)
        if let raw = CTFontManagerCreateFontDescriptorsFromURL(url),
           CFArrayGetCount(raw) > 0 {
            let desc = unsafeBitCast(CFArrayGetValueAtIndex(raw, 0), to: CTFontDescriptor.self)
            let ct = CTFontCreateWithFontDescriptor(desc, sz, nil)
            if let name = CTFontCopyPostScriptName(ct) as String?,
               let f = NSFont(name: name, size: sz) { return f }
        }
    }
    return NSFont(name: "Arial", size: sz) ?? NSFont.boldSystemFont(ofSize: sz)
}

func measure(_ s: String, _ f: NSFont, tracking: CGFloat) -> CGFloat {
    var w: CGFloat = 0
    for ch in s { w += (String(ch) as NSString).size(withAttributes: [.font: f]).width + tracking }
    if !s.isEmpty { w -= tracking }
    return w
}
func wrap(_ text: String, _ f: NSFont, _ maxW: CGFloat, tracking: CGFloat) -> [String] {
    let words = text.split(separator: " ", omittingEmptySubsequences: false).map(String.init)
    var lines: [String] = []
    var cur = ""
    for w in words {
        let trial = cur.isEmpty ? w : cur + " " + w
        if measure(trial, f, tracking: tracking) <= maxW { cur = trial }
        else { if !cur.isEmpty { lines.append(cur) }; cur = w }
    }
    if !cur.isEmpty { lines.append(cur) }
    return lines.isEmpty ? [text] : lines
}
func drawTracked(_ s: String, x: CGFloat, yTop: CGFloat, font: NSFont, color: NSColor, tracking: CGFloat) {
    var x0 = x
    let attrs: [NSAttributedString.Key: Any] = [.font: font, .foregroundColor: color]
    for ch in s {
        let t = String(ch) as NSString
        // AppKit y is bottom-origin
        t.draw(at: NSPoint(x: x0, y: S - yTop - font.ascender), withAttributes: attrs)
        x0 += t.size(withAttributes: attrs).width + tracking
    }
}

let margin = S * 0.05
let fTitleSz: CGFloat = title.count > 16 ? S * 0.10 : (title.count > 10 ? S * 0.125 : S * 0.15)
let fTitle = fontOf(fTitleSz)
let fArt = fontOf(max(18, S * 0.026))
let trackA = max(3, S * 0.004)
let trackT: CGFloat = title.count < 12 ? 2 : 1
let textC = col(textRGB)
if !artist.isEmpty {
    let aw = measure(artist, fArt, tracking: trackA)
    drawTracked(artist, x: S - margin - aw, yTop: S * 0.04, font: fArt, color: textC, tracking: trackA)
}
let lines = wrap(title, fTitle, S - margin * 2, tracking: trackT)
let lineH = fTitle.ascender - fTitle.descender + fTitleSz * 0.06
var y = S - margin - lineH * CGFloat(lines.count) + fTitleSz * 0.06
for line in lines {
    drawTracked(line, x: margin, yTop: y, font: fTitle, color: textC, tracking: trackT)
    y += lineH
}

nsctx.flushGraphics()
NSGraphicsContext.current = nil
let usePNG = dest.lowercased().hasSuffix(".png")
guard let tiff = rep.tiffRepresentation,
      let outRep = NSBitmapImageRep(data: tiff),
      let bytes = outRep.representation(using: usePNG ? .png : .jpeg, properties: [.compressionFactor: 0.93]) else {
    fputs("encode\n", stderr); exit(3)
}
do { try bytes.write(to: URL(fileURLWithPath: dest)) }
catch { fputs("write \(error)\n", stderr); exit(4) }
