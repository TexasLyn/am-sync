import AppKit
import WebKit

// Isolated, user-operated login. No JS injection or access to browser profiles.
final class Login: NSObject, NSWindowDelegate, WKNavigationDelegate, WKHTTPCookieStoreObserver {
    var window: NSWindow!
    let config = WKWebViewConfiguration()
    var view: WKWebView!
    var finished = false
    func start() {
        config.websiteDataStore = .nonPersistent()
        view = WKWebView(frame: .zero, configuration: config)
        view.navigationDelegate = self
        window = NSWindow(contentRect: NSMakeRect(0,0,1100,760),
                          styleMask:[.titled,.closable,.resizable],backing:.buffered,defer:false)
        window.title = "am-sync  ·  https://music.163.com  ·  请点击登录并扫码"
        window.contentView = view
        window.delegate = self
        window.center()
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps:true)
        config.websiteDataStore.httpCookieStore.add(self)
        view.load(URLRequest(url: URL(string:"https://music.163.com/")!))
    }
    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        if action.targetFrame?.isMainFrame == true {
            guard let url = action.request.url, url.scheme=="https", url.host=="music.163.com" else {
                decisionHandler(.cancel)
                return
            }
        }
        decisionHandler(.allow)
    }
    func cookiesDidChange(in store: WKHTTPCookieStore) {
        store.getAllCookies { cookies in
            guard !self.finished else {return}
            let selected = cookies.filter {
                ["music.163.com",".music.163.com"].contains($0.domain)
                && ["MUSIC_U","__csrf","NMTID"].contains($0.name)
                && $0.path == "/" && !$0.value.isEmpty
            }
            guard selected.contains(where: {$0.name=="MUSIC_U"}) else {return}
            self.finished = true
            var data = "# Netscape HTTP Cookie File\n"
            for c in selected {
                guard !c.value.contains(where: {$0.isWhitespace}) else {exit(2)}
                let until = Int(c.expiresDate?.timeIntervalSince1970 ?? 0)
                data += "music.163.com\tFALSE\t/\tTRUE\t\(until)\t\(c.name)\t\(c.value)\n"
            }
            let dest = URL(fileURLWithPath:CommandLine.arguments[1])
            do {
                try Data(data.utf8).write(to:dest,options:.withoutOverwriting)
                try FileManager.default.setAttributes([.posixPermissions:0o600],ofItemAtPath:dest.path)
            } catch {exit(3)}
            exit(0)
        }
    }
    func windowWillClose(_ notification:Notification){exit(1)}
}
guard CommandLine.arguments.count == 2 else {exit(2)}
let app=NSApplication.shared
app.setActivationPolicy(.regular)
let login=Login()
login.start()
app.run()
