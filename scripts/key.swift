import CoreGraphics
import Foundation
let src = CGEventSource(stateID: .hidSystemState)!
let kc = Int32(CommandLine.arguments[1])!
for down in [true, false] {
    let e = CGEvent(keyboardEventSource: src, virtualKey: kc, keyDown: down)!
    e.post(tap: .cghidEventTap)
    usleep(50_000)
}
