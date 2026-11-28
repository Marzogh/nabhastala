"""Native macOS window for the running local almanac."""

import shutil
from pathlib import PurePosixPath
from urllib.parse import unquote, urlsplit
from urllib.request import urlopen

from AppKit import (
    NSApplication, NSApplicationActivationPolicyRegular, NSBackingStoreBuffered,
    NSEvent, NSEventTypeApplicationDefined, NSMakePoint,
    NSMenu, NSMenuItem, NSModalResponseOK, NSMakeRect, NSSavePanel, NSWindow,
    NSWindowStyleMaskClosable, NSWindowStyleMaskMiniaturizable,
    NSWindowStyleMaskResizable, NSWindowStyleMaskTitled, NSWorkspace,
)
from Foundation import NSObject, NSURL, NSURLRequest
from WebKit import (
    WKNavigationActionPolicyAllow, WKNavigationActionPolicyCancel, WKWebView,
)


class _WindowDelegate(NSObject):
    def windowWillClose_(self, notification):
        app = NSApplication.sharedApplication()
        app.stop_(None)
        # Wake the application loop so it can return even for a programmatic close.
        event = NSEvent.otherEventWithType_location_modifierFlags_timestamp_windowNumber_context_subtype_data1_data2_(
            NSEventTypeApplicationDefined, NSMakePoint(0, 0), 0, 0, 0, None, 0, 0, 0,
        )
        app.postEvent_atStart_(event, True)

    def quit_(self, sender):
        self.window.close()

    def webView_decidePolicyForNavigationAction_decisionHandler_(self, webview, action, decide):
        url = action.request().URL()
        target = url.absoluteString()
        parsed = urlsplit(target)
        if parsed.netloc != self.origin and parsed.scheme in {"http", "https", "mailto"}:
            decide(WKNavigationActionPolicyCancel)
            NSWorkspace.sharedWorkspace().openURL_(url)
            return
        if parsed.netloc == self.origin and parsed.path.endswith((".csv", ".csv.gz", ".zip")):
            decide(WKNavigationActionPolicyCancel)
            panel = NSSavePanel.savePanel()
            panel.setNameFieldStringValue_(unquote(PurePosixPath(parsed.path).name))
            if panel.runModal() == NSModalResponseOK:
                with urlopen(target) as response, open(panel.URL().path(), "wb") as output:
                    shutil.copyfileobj(response, output)
            return
        if action.targetFrame() is None:
            decide(WKNavigationActionPolicyCancel)
            webview.loadRequest_(action.request())
            return
        decide(WKNavigationActionPolicyAllow)


def open_window(url: str) -> None:
    app = NSApplication.sharedApplication()
    app.setActivationPolicy_(NSApplicationActivationPolicyRegular)
    frame = NSMakeRect(0, 0, 1200, 820)
    window = NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
        frame,
        NSWindowStyleMaskTitled | NSWindowStyleMaskClosable |
        NSWindowStyleMaskMiniaturizable | NSWindowStyleMaskResizable,
        NSBackingStoreBuffered,
        False,
    )
    window.setTitle_("Nabhastala")
    webview = WKWebView.alloc().initWithFrame_(frame)
    webview.setAllowsBackForwardNavigationGestures_(True)
    window.setContentView_(webview)
    delegate = _WindowDelegate.alloc().init()
    delegate.origin = urlsplit(url).netloc
    delegate.window = window
    window.setDelegate_(delegate)
    webview.setNavigationDelegate_(delegate)

    menu = NSMenu.alloc().init()
    app_item = NSMenuItem.alloc().init()
    menu.addItem_(app_item)
    app_menu = NSMenu.alloc().init()
    app_item.setSubmenu_(app_menu)
    for label, action, key, target in (
        ("Close Window", "performClose:", "w", window),
        ("Quit Nabhastala", "quit:", "q", delegate),
    ):
        item = app_menu.addItemWithTitle_action_keyEquivalent_(label, action, key)
        item.setTarget_(target)
    app.setMainMenu_(menu)
    webview.loadRequest_(NSURLRequest.requestWithURL_(NSURL.URLWithString_(url)))
    window.center()
    window.makeKeyAndOrderFront_(None)
    app.activateIgnoringOtherApps_(True)
    app.run()
