// iPhone 镜像操控工具（配合系统「iPhone 镜像」窗口使用）
//   iph win                  找到镜像窗口，输出: <窗口id> <x> <y> <w> <h>
//   iph click X Y            点一下（点完把光标放回原处）
//   iph scroll DY X Y        滚动列表（DY 为负 = 看后面的联系人）
// 坐标是屏幕全局坐标（副屏在主屏上方/左侧时为负）。
// 镜像窗口只认系统真实鼠标事件，且必须是前台应用：事件只能走 HID，
// 做不到完全后台（postToPid 投递到进程会被忽略，已实测）。
// shortcut: 仅支持 iPhone 镜像窗口 348×766；换回安卓请用 adb。
import AppKit
import ApplicationServices
import CoreGraphics
import Foundation

let a = CommandLine.arguments
let src = CGEventSource(stateID: .hidSystemState)!
// 紧跟在用户真实输入之后的合成事件不会被系统压住
src.localEventsSuppressionInterval = 0
func post(_ e: CGEvent?) {
    guard let e = e else { fputs("event creation failed\n", stderr); exit(1) }
    e.post(tap: .cghidEventTap)
}
func mouse(_ t: CGEventType, _ p: CGPoint) {
    post(CGEvent(mouseEventSource: src, mouseType: t, mouseCursorPosition: p, mouseButton: .left))
}
func cursor() -> CGPoint { CGEvent(source: nil)!.location }
func restore(_ p: CGPoint) {
    CGWarpMouseCursorPosition(p)
    CGAssociateMouseAndMouseCursorPosition(1)
}
func pt(_ i: Int) -> CGPoint { CGPoint(x: Double(a[i])!, y: Double(a[i + 1])!) }
func isFront() -> Bool {
    (NSWorkspace.shared.frontmostApplication?.localizedName ?? "").contains("iPhone")
}
func ensureFront() {
    // 镜像窗口只接收前台应用的滚轮事件(实测: 其它 app 在前台时滚动被丢弃)
    if isFront() { return }
    if let m = NSWorkspace.shared.runningApplications.first(where: {
        ($0.bundleIdentifier ?? "").contains("ScreenContinuity") }) {
        m.activate(options: [])
        for _ in 0..<20 where !isFront() { usleep(15_000) }
        if !isFront() {
            AXUIElementSetAttributeValue(AXUIElementCreateApplication(m.processIdentifier),
                                         kAXFrontmostAttribute as CFString, kCFBooleanTrue)
            usleep(120_000)
        }
    }
    if !isFront() {   // 后台进程 activate 会被系统拒绝, 退回 osascript
        let t = Process()
        t.executableURL = URL(fileURLWithPath: "/usr/bin/osascript")
        t.arguments = ["-e", "tell application \"iPhone Mirroring\" to activate"]
        try? t.run(); t.waitUntilExit()
        for _ in 0..<20 where !isFront() { usleep(15_000) }
    }
    if !isFront() { fputs("warn: iPhone 镜像不在前台, 滚动可能无效\n", stderr) }
}

switch a.count > 1 ? a[1] : "" {
case "win":
    let list = CGWindowListCopyWindowInfo([.optionOnScreenOnly, .excludeDesktopElements],
                                          kCGNullWindowID) as? [[String: Any]] ?? []
    for w in list where (w["kCGWindowOwnerName"] as? String ?? "").hasPrefix("iPhone")
        && (w["kCGWindowLayer"] as? Int) == 0 {
        let b = w["kCGWindowBounds"] as? [String: Any] ?? [:]
        print(w["kCGWindowNumber"] ?? 0, b["X"] ?? 0, b["Y"] ?? 0, b["Width"] ?? 0, b["Height"] ?? 0)
    }
case "click":
    let p = cursor()
    mouse(.leftMouseDown, pt(2)); usleep(60_000); mouse(.leftMouseUp, pt(2))
    usleep(50_000)
    restore(p)
case "scroll":
    // 用法: iph scroll DY X Y [n]  DY=像素(负=看后面的联系人), n=连发事件数(默认1)
    // 单个离散滚轮事件无论 DY 多大 iPhone 镜像都只滚 ~1 行; 短时间连发 n 个才能滚 n 行。
    // shortcut: 带 phase 的触控板连续事件被 iPhone 镜像直接丢弃(已实测), 只能用连发近似
    let p = pt(3), c = cursor()
    let total = Int32(a[2])!
    let n = max(a.count > 5 ? (Int(a[5]) ?? 1) : 1, 1)
    // shortcut: 滚轮事件只发给光标真实所在窗口; 只发合成 mouseMoved 不生效, 必须 warp 真实光标 (已实测)
    ensureFront()
    CGWarpMouseCursorPosition(p); CGAssociateMouseAndMouseCursorPosition(1); usleep(80_000)
    mouse(.mouseMoved, p); usleep(30_000)
    for _ in 0..<n {
        let e = CGEvent(scrollWheelEvent2Source: src, units: .pixel, wheelCount: 1,
                        wheel1: total, wheel2: 0, wheel3: 0)
        e?.location = p
        post(e)
        usleep(25_000)
    }
    usleep(200_000)
    restore(c)
case "drag":
    let p1 = pt(2), p2 = pt(4), c0 = cursor()
    mouse(.mouseMoved, p1); usleep(40_000)
    mouse(.leftMouseDown, p1); usleep(80_000)
    for i in 1...20 {
        let t = Double(i) / 20
        mouse(.leftMouseDragged, CGPoint(x: p1.x + (p2.x - p1.x) * t, y: p1.y + (p2.y - p1.y) * t))
        usleep(22_000)
    }
    usleep(120_000)
    mouse(.leftMouseUp, p2)
    usleep(80_000)
    restore(c0)
default:
    print("usage: iph win | click X Y | scroll DY X Y | drag X1 Y1 X2 Y2"); exit(1)
}
