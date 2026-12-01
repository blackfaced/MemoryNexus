import AppKit
import SwiftUI

/// Captures only the pet and title areas. The rest of the window keeps its usual controls.
struct WindowDragArea: NSViewRepresentable {
    var onClick: (() -> Void)? = nil
    var clickHint:String? = nil

    func makeNSView(context: Context) -> DragSurface { DragSurface() }
    func updateNSView(_ view: DragSurface, context: Context) {
        view.onClick = onClick
        view.toolTip = clickHint ?? (onClick == nil ? "拖动小魔" : "拖动小魔，点一下展开")
    }

    final class DragSurface: NSView {
        var onClick: (() -> Void)?
        private var down: NSPoint?
        private var clickAtMouseDown: (() -> Void)?
        private var origin = NSPoint.zero
        private var dragged = false

        override var mouseDownCanMoveWindow: Bool { false }
        override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }
        override func resetCursorRects() { addCursorRect(bounds, cursor: .openHand) }

        override func mouseDown(with event: NSEvent) {
            guard let window else { return }
            clickAtMouseDown=event.clickCount==1 ? onClick : nil
            down = window.convertPoint(toScreen: event.locationInWindow)
            origin = window.frame.origin
            dragged = false
        }

        override func mouseDragged(with event: NSEvent) {
            guard let window, let down else { return }
            let point = window.convertPoint(toScreen: event.locationInWindow)
            let dx = point.x - down.x, dy = point.y - down.y
            guard dragged || hypot(dx, dy) >= 4 else { return }
            dragged = true
            NSCursor.closedHand.set()
            window.setFrameOrigin(NSPoint(x: origin.x + dx, y: origin.y + dy))
        }

        override func mouseUp(with event: NSEvent) {
            guard down != nil else { return }
            down = nil
            if dragged {
                dragged = false
                (window as? PetWindow)?.saveDraggedPosition()
                window?.invalidateCursorRects(for: self)
            } else if bounds.contains(convert(event.locationInWindow, from: nil)) {
                clickAtMouseDown?()
            }
            clickAtMouseDown=nil
        }
    }
}
