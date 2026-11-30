// A small floating window that holds one library sample as a real file, to drag into Live (a web page can only offer
// a download promise, which Live refuses). Started by the server (dragpad.py), which writes the path of the selected
// sample to stdin, one a line. Closing the window, or the server going away, ends it.
//
//   dragpad <file>            show the window with this file ("-" : no window yet, wait for stdin)
//   stdin: "<path>" puts a file in the window; "DRAG\t<path>" starts a drag of it at the pointer (button held)
//          "SAVE\t<folder>\t<name>" shows the Mac's save dialog there and prints "SAVED\t<chosen path>" (empty: cancelled)
//   dragpad --check <file>    print the pasteboard types a drag of this file would carry, and exit (for the tests)
import AppKit

func item(_ url: URL) -> NSPasteboardItem {
    let it = NSPasteboardItem()
    it.setString(url.absoluteString, forType: .fileURL)
    return it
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
        let d = NSDraggingItem(pasteboardWriter: item(url))
        let at = convert(event.locationInWindow, from: nil)
        d.setDraggingFrame(NSRect(x: at.x - 20, y: at.y - 20, width: 40, height: 40), contents: NSWorkspace.shared.icon(forFile: url.path))
        beginDraggingSession(with: [d], event: event, source: self)
    }

    func draggingSession(_ session: NSDraggingSession, sourceOperationMaskFor context: NSDraggingContext) -> NSDragOperation { .copy }
}

// A drag started for the page: the page can't hand Live a file, so when a row is pulled it asks for the drag to start
// here instead ("DRAG <path>" on stdin), under the pointer, while the button is still down. A tiny clear window at the
// pointer is the drag's source; it goes away when the drag ends.
final class Carrier: NSView, NSDraggingSource {
    static var win: NSWindow?
    static var view: Carrier?

    // the app the drag was pulled from (the browser): a drop back onto it would open the file there, so over its
    // windows the drag offers nothing and a release there does nothing
    static var avoid: pid_t = 0

    static func ownerUnderPointer() -> pid_t? {
        let at = NSEvent.mouseLocation
        let top = NSScreen.screens.first?.frame.maxY ?? 0
        let p = CGPoint(x: at.x, y: top - at.y)
        let me = getpid()
        guard let list = CGWindowListCopyWindowInfo([.optionOnScreenOnly, .excludeDesktopElements], kCGNullWindowID) as? [[String: Any]] else { return nil }
        for w in list {  // front to back
            guard let pid = w[kCGWindowOwnerPID as String] as? pid_t, pid != me,
                  (w[kCGWindowLayer as String] as? Int ?? 0) == 0,
                  let b = w[kCGWindowBounds as String] as? [String: CGFloat],
                  CGRect(x: b["X"] ?? 0, y: b["Y"] ?? 0, width: b["Width"] ?? 0, height: b["Height"] ?? 0).contains(p) else { continue }
            return pid
        }
        return nil
    }

    static func start(_ url: URL) {
        guard NSEvent.pressedMouseButtons & 1 == 1, FileManager.default.fileExists(atPath: url.path) else { return }
        avoid = NSWorkspace.shared.frontmostApplication?.processIdentifier ?? 0
        let at = NSEvent.mouseLocation
        if win == nil {
            let w = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 48, height: 48), styleMask: [.borderless], backing: .buffered, defer: false)
            w.isOpaque = false
            w.backgroundColor = .clear
            w.hasShadow = false
            w.level = .popUpMenu
            w.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary]
            let v = Carrier(frame: NSRect(x: 0, y: 0, width: 48, height: 48))
            w.contentView = v
            win = w
            view = v
        }
        guard let w = win, let v = view else { return }
        w.setFrameOrigin(NSPoint(x: at.x - 24, y: at.y - 24))
        w.orderFrontRegardless()
        guard let ev = NSEvent.mouseEvent(with: .leftMouseDragged, location: NSPoint(x: 24, y: 24), modifierFlags: [],
                                          timestamp: ProcessInfo.processInfo.systemUptime, windowNumber: w.windowNumber,
                                          context: nil, eventNumber: 0, clickCount: 1, pressure: 1) else { w.orderOut(nil); return }
        let d = NSDraggingItem(pasteboardWriter: item(url))
        d.setDraggingFrame(NSRect(x: 4, y: 4, width: 40, height: 40), contents: NSWorkspace.shared.icon(forFile: url.path))
        v.beginDraggingSession(with: [d], event: ev, source: v)
        watchRelease()
    }

    // The press that began this drag went to the browser, so its release is delivered there too and the drag here may
    // never hear of it (Live showed the drop as possible, then nothing landed). So the button is watched, and when it
    // comes up a mouse-up is handed to this app where the pointer is, which ends the drag as a drop.
    static var watch: Timer?
    static func watchRelease() {
        watch?.invalidate()
        let t = Timer(timeInterval: 0.015, repeats: true) { timer in
            guard NSEvent.pressedMouseButtons & 1 == 0 else { return }
            timer.invalidate(); watch = nil
            let at = NSEvent.mouseLocation
            let top = NSScreen.screens.first?.frame.maxY ?? 0
            CGEvent(mouseEventSource: nil, mouseType: .leftMouseUp, mouseCursorPosition: CGPoint(x: at.x, y: top - at.y),
                    mouseButton: .left)?.postToPid(getpid())
            if let w = win, let up = NSEvent.mouseEvent(with: .leftMouseUp, location: w.convertPoint(fromScreen: at), modifierFlags: [],
                                                         timestamp: ProcessInfo.processInfo.systemUptime, windowNumber: w.windowNumber,
                                                         context: nil, eventNumber: 0, clickCount: 1, pressure: 0) {
                NSApp.postEvent(up, atStart: false)
            }
        }
        RunLoop.main.add(t, forMode: .common)  // (.common: it must tick while the drag is being tracked)
        watch = t
    }

    func draggingSession(_ session: NSDraggingSession, sourceOperationMaskFor context: NSDraggingContext) -> NSDragOperation {
        if context == .outsideApplication, Carrier.avoid != 0, Carrier.ownerUnderPointer() == Carrier.avoid { return [] }
        return .copy
    }
    func draggingSession(_ session: NSDraggingSession, endedAt screenPoint: NSPoint, operation: NSDragOperation) {
        Carrier.watch?.invalidate(); Carrier.watch = nil
        Carrier.win?.orderOut(nil)
    }
}

final class Closer: NSObject, NSWindowDelegate {
    func windowWillClose(_ notification: Notification) { NSApp.terminate(nil) }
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
let waiting = args.count < 2 || args[1] == "-"  // started for a drag: the window stays away until a file is put in it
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

Thread.detachNewThread {
    while let line = readLine() {
        let p = line.trimmingCharacters(in: .whitespacesAndNewlines)
        if p.isEmpty { continue }
        if p.hasPrefix("SAVE\t") {  // "SAVE <folder> <name>": the save dialog; answers "SAVED <path>" ("SAVED " if cancelled) on stdout
            let f = p.dropFirst(5).split(separator: "\t", maxSplits: 1, omittingEmptySubsequences: false).map(String.init)
            DispatchQueue.main.async {
                NSApp.activate(ignoringOtherApps: true)
                let sp = NSSavePanel()
                sp.message = "Save the Live set as"
                sp.directoryURL = URL(fileURLWithPath: f.first ?? NSHomeDirectory())
                sp.nameFieldStringValue = f.count > 1 ? f[1] : "Mashup.als"
                sp.canCreateDirectories = true
                let ok = sp.runModal() == .OK
                print("SAVED\t" + (ok ? (sp.url?.path ?? "") : ""))
                fflush(stdout)
            }
            continue
        }
        if p.hasPrefix("DRAG\t") {
            let f = String(p.dropFirst(5))
            DispatchQueue.main.async { pad.url = URL(fileURLWithPath: f); Carrier.start(URL(fileURLWithPath: f)) }
            continue
        }
        DispatchQueue.main.async { pad.url = URL(fileURLWithPath: p); win.orderFrontRegardless() }
    }
    DispatchQueue.main.async { NSApp.terminate(nil) }  // (the server went away)
}
app.run()
