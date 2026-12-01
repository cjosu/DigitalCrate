// The native side of dragging samples into Live (a web page can only offer a dragged file as a download promise, which
// Live refuses). Started by the server (dragpad.py), driven by lines on stdin; it answers on stdout.
//
// Two ways to drag, both real native drag sources (the press lands on this app's own window, so the drag is smooth and
// Live sees it move):
//   - the grip: a tiny borderless window laid exactly over the grip at the left edge of the sample row under the pointer
//     (the page sends its place as the pointer enters a row). Pressing it and pulling drags the file.
//   - the drag window ("⇱ to Live"): a small floating window holding the selected sample, to drag from.
//
//   dragpad <file>            show the drag window with this file ("-" : no window yet, wait for stdin)
//   stdin:
//     "GRIP\t<seq>\t<x>\t<y>\t<w>\t<h>\t<dpr>\t<row>\t<path>"  lay the grip over this rectangle (screen CSS px, from the
//         top left of the main screen, as the page measures it; dpr: the page's devicePixelRatio) for this file and row;
//         answers "AT\t<seq>" once it is there
//     "HIDE\t<seq>"             take the grip away; answers "AT\t<seq>"
//     "<path>"                  put a file in the drag window and show it
//     "SAVE\t<folder>\t<name>"  the Mac's save dialog there; answers "SAVED\t<chosen path>" (empty: cancelled)
//   stdout, unasked: "CLICK\t<row>" (the grip was clicked, not dragged: the page selects the row)
//                    "DONE\t<row>\t<taken|refused>\t<app>" (a drag from the grip ended)
//                    "OUT" (the pointer left the grip, which went away)
//                    "CLOSED" (the drag window was closed)
//   stderr: "drag window: dropped on <app>, taken|refused" for every drag (from the grip or the window)
//   dragpad --check <file>    print the pasteboard types a drag of this file would carry, and exit (for the tests)
import AppKit

func item(_ url: URL) -> NSPasteboardItem {
    let it = NSPasteboardItem()
    it.setString(url.absoluteString, forType: .fileURL)
    return it
}

func say(_ s: String) {  // (main thread only)
    print(s)
    fflush(stdout)
}

// the app whose window is under the pointer (for the line about where a drag ended)
func ownerUnderPointer() -> String {
    let at = NSEvent.mouseLocation
    let top = NSScreen.screens.first?.frame.maxY ?? 0
    let p = CGPoint(x: at.x, y: top - at.y)
    let me = getpid()
    guard let list = CGWindowListCopyWindowInfo([.optionOnScreenOnly, .excludeDesktopElements], kCGNullWindowID) as? [[String: Any]] else { return "?" }
    for w in list {  // front to back
        guard let pid = w[kCGWindowOwnerPID as String] as? pid_t, pid != me,
              (w[kCGWindowLayer as String] as? Int ?? 0) == 0,
              let b = w[kCGWindowBounds as String] as? [String: CGFloat],
              CGRect(x: b["X"] ?? 0, y: b["Y"] ?? 0, width: b["Width"] ?? 0, height: b["Height"] ?? 0).contains(p) else { continue }
        return NSRunningApplication(processIdentifier: pid)?.localizedName ?? "?"
    }
    return "?"
}

func logDrop(_ operation: NSDragOperation) -> (String, Bool) {
    let over = ownerUnderPointer(), taken = !operation.isEmpty
    FileHandle.standardError.write("drag window: dropped on \(over), \(taken ? "taken" : "refused")\n".data(using: .utf8)!)
    return (over, taken)
}

func startDrag(_ view: NSView & NSDraggingSource, _ url: URL, _ event: NSEvent) {
    let d = NSDraggingItem(pasteboardWriter: item(url))
    let at = view.convert(event.locationInWindow, from: nil)
    d.setDraggingFrame(NSRect(x: at.x - 20, y: at.y - 20, width: 40, height: 40), contents: NSWorkspace.shared.icon(forFile: url.path))
    view.beginDraggingSession(with: [d], event: event, source: view)
}

final class Pad: NSView, NSDraggingSource {
    var url: URL? { didSet { needsDisplay = true } }

    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }  // one press drags, without a click to focus first
    override var mouseDownCanMoveWindow: Bool { false }

    override func draw(_ dirtyRect: NSRect) {
        NSColor(calibratedWhite: 0.11, alpha: 1).setFill()
        bounds.fill()
        guard let url = url else { return }
        let icon = NSWorkspace.shared.icon(forFile: url.path)
        icon.draw(in: NSRect(x: 10, y: (bounds.height - 40) / 2, width: 40, height: 40))
        let p = NSMutableParagraphStyle()
        p.lineBreakMode = .byTruncatingMiddle
        let name = url.deletingPathExtension().lastPathComponent as NSString
        name.draw(in: NSRect(x: 58, y: bounds.height / 2 - 1, width: bounds.width - 66, height: 18),
                  withAttributes: [.font: NSFont.systemFont(ofSize: 12, weight: .medium), .foregroundColor: NSColor.white, .paragraphStyle: p])
        ("drag into Live" as NSString).draw(in: NSRect(x: 58, y: bounds.height / 2 - 19, width: bounds.width - 66, height: 16),
                  withAttributes: [.font: NSFont.systemFont(ofSize: 11), .foregroundColor: NSColor(calibratedWhite: 0.6, alpha: 1)])
    }

    override func mouseDragged(with event: NSEvent) {
        guard let url = url, FileManager.default.fileExists(atPath: url.path) else { return }
        startDrag(self, url, event)
    }

    func draggingSession(_ session: NSDraggingSession, sourceOperationMaskFor context: NSDraggingContext) -> NSDragOperation { .copy }
    func draggingSession(_ session: NSDraggingSession, endedAt screenPoint: NSPoint, operation: NSDragOperation) { _ = logDrop(operation) }
}

// The grip: laid over the page's grip of the row under the pointer, drawn the same, so a press there is a press on a
// native window (a real drag source), not on the browser.
final class Grip: NSView, NSDraggingSource {
    static let view = Grip(frame: NSRect(x: 0, y: 0, width: 16, height: 40))
    static let panel: NSPanel = {
        let p = NSPanel(contentRect: NSRect(x: 0, y: 0, width: 16, height: 40), styleMask: [.borderless, .nonactivatingPanel],
                        backing: .buffered, defer: false)
        p.isOpaque = false
        p.backgroundColor = .clear
        p.hasShadow = false
        p.level = .floating
        p.hidesOnDeactivate = false
        p.isFloatingPanel = true
        p.becomesKeyOnlyIfNeeded = true
        p.ignoresMouseEvents = false  // (the whole rectangle takes the press, its clear corners too)
        p.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .transient, .ignoresCycle]
        p.contentView = view
        return p
    }()
    static var browser: pid_t = 0  // the app that last laid the grip (the browser): the grip shows only while it is in front

    var url: URL?
    var row = -1
    var down: NSPoint?
    var dragging = false
    var area: NSTrackingArea?

    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }
    override var mouseDownCanMoveWindow: Bool { false }

    override func updateTrackingAreas() {
        if let a = area { removeTrackingArea(a) }
        let a = NSTrackingArea(rect: bounds, options: [.mouseEnteredAndExited, .activeAlways, .cursorUpdate], owner: self, userInfo: nil)
        addTrackingArea(a)
        area = a
        super.updateTrackingAreas()
    }
    override func cursorUpdate(with event: NSEvent) { NSCursor.openHand.set() }
    override func mouseEntered(with event: NSEvent) { NSCursor.openHand.set() }  // (cursor updates reach only the app in front)
    // the pointer gone from the grip: it goes (the page lays it again when the pointer is back on a row)
    override func mouseExited(with event: NSEvent) {
        if !dragging && down == nil && Grip.panel.isVisible { Grip.hide(); say("OUT") }
    }

    override func draw(_ dirtyRect: NSRect) {
        let held = down != nil || dragging  // pressed: a stronger, darker fill and dots (as a pressed control)
        NSColor(calibratedRed: 0.878, green: 0.643, blue: 0.345, alpha: held ? 0.55 : 0.22).setFill()  // the page's accent
        NSBezierPath(roundedRect: bounds.insetBy(dx: 1, dy: 2), xRadius: 3, yRadius: 3).fill()
        (held ? NSColor(calibratedRed: 0.36, green: 0.22, blue: 0.08, alpha: 1)
              : NSColor(calibratedRed: 0.878, green: 0.643, blue: 0.345, alpha: 1)).setFill()  // two columns of three dots
        let r: CGFloat = 1.5, cx = bounds.midX, cy = bounds.midY
        for dx in [-2.5, 2.5] as [CGFloat] {
            for dy in [-5, 0, 5] as [CGFloat] {
                NSBezierPath(ovalIn: NSRect(x: cx + dx - r, y: cy + dy - r, width: 2 * r, height: 2 * r)).fill()
            }
        }
    }

    override func mouseDown(with event: NSEvent) {
        down = event.locationInWindow
        NSCursor.closedHand.set()  // the standard grabbing hand while held
        needsDisplay = true
    }
    override func mouseDragged(with event: NSEvent) {
        guard !dragging, let d = down, let url = url, FileManager.default.fileExists(atPath: url.path) else { return }
        let p = event.locationInWindow
        if hypot(p.x - d.x, p.y - d.y) < 3 { return }  // (a click, not yet a drag)
        dragging = true
        NSCursor.closedHand.set()
        startDrag(self, url, event)
    }
    override func mouseUp(with event: NSEvent) {
        if down != nil && !dragging { say("CLICK\t\(row)") }  // a click on the grip: the page selects the row, as a click there would
        down = nil
        NSCursor.openHand.set()
        needsDisplay = true
    }

    func draggingSession(_ session: NSDraggingSession, sourceOperationMaskFor context: NSDraggingContext) -> NSDragOperation { .copy }
    func draggingSession(_ session: NSDraggingSession, endedAt screenPoint: NSPoint, operation: NSDragOperation) {
        let (over, taken) = logDrop(operation)
        say("DONE\t\(row)\t\(taken ? "taken" : "refused")\t\(over)")
        dragging = false
        down = nil
        needsDisplay = true
        Grip.hide()  // until the pointer is on a row again
    }

    static func hide() {
        if !view.dragging { panel.orderOut(nil) }
    }

    // a rectangle in the page's screen CSS px (top left of the main screen, y down) -> AppKit points (y up)
    static func place(x: CGFloat, y: CGFloat, w: CGFloat, h: CGFloat, dpr: CGFloat) -> NSRect {
        let top = NSScreen.screens.first?.frame.maxY ?? 0
        let guess = NSPoint(x: x + w / 2, y: top - (y + h / 2))
        let scale = (NSScreen.screens.first { $0.frame.contains(guess) } ?? NSScreen.main)?.backingScaleFactor ?? 2
        let z = dpr > 0 ? dpr / scale : 1  // (1 unless the page is zoomed)
        return NSRect(x: x * z, y: top - (y + h) * z, width: w * z, height: h * z)
    }

    // a rectangle given from the pointer (x, y: the grip's top left minus the pointer, in the page's CSS px): placed
    // from where the pointer really is now. The page's own screen coordinates can't be trusted: Brave scrambles
    // screenX/screenY against fingerprinting, and a grip placed by them landed far below and to the right.
    static func fromPointer(x: CGFloat, y: CGFloat, w: CGFloat, h: CGFloat, dpr: CGFloat) -> NSRect {
        let at = NSEvent.mouseLocation  // (points, y up)
        let scale = (NSScreen.screens.first { $0.frame.contains(at) } ?? NSScreen.main)?.backingScaleFactor ?? 2
        let z = dpr > 0 ? dpr / scale : 1
        return NSRect(x: at.x + x * z, y: at.y - (y + h) * z, width: w * z, height: h * z)
    }

    static func lay(_ f: [String]) {
        guard f.count >= 9, let x = Double(f[2]), let y = Double(f[3]), let w = Double(f[4]), let h = Double(f[5]),
              let dpr = Double(f[6]), !view.dragging else { return }
        let front = NSWorkspace.shared.frontmostApplication?.processIdentifier ?? 0
        if front != getpid() { browser = front }
        view.url = URL(fileURLWithPath: f[8...].joined(separator: "\t"))
        view.row = Int(f[7]) ?? -1
        view.down = nil
        let r = f[0] == "GRIPAT" ? fromPointer(x: CGFloat(x), y: CGFloat(y), w: CGFloat(w), h: CGFloat(h), dpr: CGFloat(dpr))
                                 : place(x: CGFloat(x), y: CGFloat(y), w: CGFloat(w), h: CGFloat(h), dpr: CGFloat(dpr))
        panel.setFrame(r, display: false)
        view.frame = NSRect(origin: .zero, size: panel.frame.size)
        view.needsDisplay = true
        panel.orderFrontRegardless()
        panel.displayIfNeeded()
    }
}

final class Closer: NSObject, NSWindowDelegate {  // (the helper stays for the grip; the server stops sending the selection)
    func windowWillClose(_ notification: Notification) { say("CLOSED") }
}

let args = CommandLine.arguments
if args.count >= 3 && args[1] == "--check" {
    let pb = NSPasteboard(name: NSPasteboard.Name("digitalcrate.dragpad.check"))
    pb.clearContents()
    pb.writeObjects([item(URL(fileURLWithPath: args[2]))])
    let back = (pb.readObjects(forClasses: [NSURL.self], options: [.urlReadingFileURLsOnly: true]) as? [URL]) ?? []
    print((pb.types ?? []).map { $0.rawValue }.joined(separator: " "))
    print(back.first?.path ?? "")
    pb.releaseGlobally()
    exit(back.isEmpty ? 1 : 0)
}

let app = NSApplication.shared
app.setActivationPolicy(.accessory)  // no Dock icon, never takes the keyboard from the browser or Live
let win = NSPanel(contentRect: NSRect(x: 0, y: 0, width: 300, height: 60),
                  styleMask: [.titled, .closable, .utilityWindow, .nonactivatingPanel], backing: .buffered, defer: false)
win.title = "DigitalCrate"
win.level = .floating
win.hidesOnDeactivate = false
win.isFloatingPanel = true
win.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary]
let pad = Pad(frame: win.contentLayoutRect)
let waiting = args.count < 2 || args[1] == "-"  // started for the grip: the window stays away until a file is put in it
pad.url = waiting ? nil : URL(fileURLWithPath: args[1])
win.contentView = pad
let closer = Closer()
win.delegate = closer
if !win.setFrameUsingName("dragpad") {
    let s = NSScreen.main?.visibleFrame ?? NSRect(x: 0, y: 0, width: 1200, height: 800)
    win.setFrameOrigin(NSPoint(x: s.maxX - 320, y: s.minY + 40))
}
win.setFrameAutosaveName("dragpad")
if !waiting { win.orderFrontRegardless() }

// another app in front (not the browser that laid the grip, nor this one): the grip goes
NSWorkspace.shared.notificationCenter.addObserver(forName: NSWorkspace.didActivateApplicationNotification, object: nil, queue: .main) { n in
    let a = n.userInfo?[NSWorkspace.applicationUserInfoKey] as? NSRunningApplication
    if let pid = a?.processIdentifier, pid != Grip.browser, pid != getpid() { Grip.hide() }
}

Thread.detachNewThread {
    while let line = readLine() {
        let p = line.trimmingCharacters(in: .newlines)
        if p.trimmingCharacters(in: .whitespaces).isEmpty { continue }
        let f = p.split(separator: "\t", omittingEmptySubsequences: false).map(String.init)
        switch f[0] {
        case "GRIP", "GRIPAT":
            DispatchQueue.main.async { Grip.lay(f); say("AT\t\(f.count > 1 ? f[1] : "")") }
        case "HIDE":
            DispatchQueue.main.async { Grip.hide(); say("AT\t\(f.count > 1 ? f[1] : "")") }
        case "SAVE":  // "SAVE <folder> <name>": the save dialog; answers "SAVED <path>" ("SAVED " if cancelled) on stdout
            DispatchQueue.main.async {
                NSApp.activate(ignoringOtherApps: true)
                let sp = NSSavePanel()
                sp.message = "Save the Live set as"
                sp.directoryURL = URL(fileURLWithPath: f.count > 1 ? f[1] : NSHomeDirectory())
                sp.nameFieldStringValue = f.count > 2 ? f[2] : "Mashup.als"
                sp.canCreateDirectories = true
                let ok = sp.runModal() == .OK
                say("SAVED\t" + (ok ? (sp.url?.path ?? "") : ""))
            }
        default:
            let path = p.trimmingCharacters(in: .whitespaces)
            DispatchQueue.main.async { pad.url = URL(fileURLWithPath: path); win.orderFrontRegardless() }
        }
    }
    DispatchQueue.main.async { NSApp.terminate(nil) }  // (the server went away)
}
app.run()
