import Cocoa
import WebKit

final class Launcher: NSObject, NSApplicationDelegate, NSWindowDelegate, WKNavigationDelegate,
  WKUIDelegate
{
  lazy var playback = NowPlaying { [weak self] action in
    guard let self else { return }
    switch action {
    case .show(let path):
      NSApp.activate()
      self.window.deminiaturize(nil)
      self.window.makeKeyAndOrderFront(nil)
      if let path {
        self.web.callAsyncJavaScript("location.hash = path", arguments: ["path": path], in: nil, in: .defaultClient)
      }
    case .control(let command):
      self.web.callAsyncJavaScript(
        "document.querySelector('[data-testid=player-' + command + ']')?.click()",
        arguments: ["command": command.rawValue], in: nil, in: .defaultClient)
    }
  }
  let backend = Process()
  let pipe = Pipe()
  var buffer = Data()
  var origin: URL?
  var closing = false
  var signalSource: DispatchSourceSignal?
  let lights = NSView(frame: NSRect(x: 16, y: 745, width: 56, height: 14))
  let window = DesktopWindow(
    contentRect: NSRect(x: 0, y: 0, width: 1180, height: 780),
    styleMask: [.titled, .closable, .resizable, .miniaturizable, .fullSizeContentView],
    backing: .buffered, defer: false)
  var library: Library?
  var checking = false
  let diagnostics = Pipe()
  var errorOutput = Data()
  lazy var web: WKWebView = {
    let config = WKWebViewConfiguration()
    if let library {
      config.websiteDataStore = WKWebsiteDataStore(forIdentifier: library.storeID)
    } else {
      config.websiteDataStore = .nonPersistent()
    }
    return WKWebView(frame: .zero, configuration: config)
  }()

  func applicationDidFinishLaunching(_ note: Notification) {
    NSApp.activate(ignoringOtherApps: true)
    guard let startup = Startup.select() else {
      NSApp.terminate(nil)
      return
    }
    var options = ["--demo", "--port", "0"]
    if case .library(let folders) = startup {
      library = folders
      options = folders.arguments
    }
    let bar = NSMenu()
    let menu = NSMenu()
    bar.addItem(withTitle: "", action: nil, keyEquivalent: "").submenu = menu
    menu.addItem(playback.preference)
    menu.addItem(.separator())
    menu.addItem(
      withTitle: tr("Quit FlacFlow", "Esci da FlacFlow"),
      action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
    let edit = NSMenu(title: tr("Edit", "Modifica"))
    bar.addItem(withTitle: "", action: nil, keyEquivalent: "").submenu = edit
    for (name, action, key) in [
      (tr("Cut", "Taglia"), "cut:", "x"), (tr("Copy", "Copia"), "copy:", "c"),
      (tr("Paste", "Incolla"), "paste:", "v"),
      (tr("Select All", "Seleziona tutto"), "selectAll:", "a"),
    ] {
      edit.addItem(withTitle: name, action: NSSelectorFromString(action), keyEquivalent: key)
    }
    NSApp.mainMenu = bar
    window.delegate = self
    window.isReleasedWhenClosed = false
    window.title = library == nil ? "FlacFlow · Demo" : "FlacFlow"
    configureChrome()
    window.center()
    window.setFrameAutosaveName("FlacFlow")
    let label = NSTextField(labelWithString: tr("Opening FlacFlow…", "Apertura di FlacFlow…"))
    label.alignment = .center
    label.sizeToFit()
    label.setFrameOrigin(
      NSPoint(x: (window.frame.width - label.frame.width) / 2, y: window.frame.height / 2))
    window.contentView?.addSubview(label)
    window.makeKeyAndOrderFront(nil)
    NSApp.activate(ignoringOtherApps: true)
    web.navigationDelegate = self
    web.uiDelegate = self
    let root = Bundle.main.resourceURL!.appendingPathComponent("FlacFlow")
    backend.currentDirectoryURL = root
    backend.executableURL = root.appendingPathComponent("runtime/bin/python3.12")
    backend.arguments = ["-sP", "-m", "flacflow", "--no-browser"] + options
    var env = ProcessInfo.processInfo.environment.filter {
      ["HOME", "TMPDIR", "LANG", "USER", "LOGNAME"].contains($0.key)
    }
    env["PATH"] = root.path + "/audio/bin:/usr/bin:/bin:/usr/sbin:/sbin"
    env["PYTHONPATH"] = root.path + "/backend"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["FLACFLOW_STATIC"] = root.path + "/frontend/dist"
    env["FLACFLOW_SAMPLE_SCRIPT"] = root.path + "/scripts/make_samples.py"
    env["FLACFLOW_VERSION"] = Bundle.main.infoDictionary!["CFBundleShortVersionString"] as? String
    backend.environment = env
    backend.standardOutput = pipe
    backend.standardError = diagnostics
    diagnostics.fileHandleForReading.readabilityHandler = { handle in
      let data = handle.availableData
      if data.isEmpty {
        handle.readabilityHandler = nil
        return
      }
      DispatchQueue.main.async { self.errorOutput = (self.errorOutput + data).suffix(4096) }
    }
    pipe.fileHandleForReading.readabilityHandler = { handle in
      let data = handle.availableData
      if data.isEmpty {
        handle.readabilityHandler = nil
        return
      }
      DispatchQueue.main.async { self.receive(data) }
    }
    backend.terminationHandler = { task in
      DispatchQueue.main.async {
        if self.closing {
          NSApp.terminate(nil)
        } else {
          let detail = String(decoding: self.errorOutput, as: UTF8.self).split(separator: "\n").last
            .map(String.init)
          self.fail(
            detail ?? tr("Server stopped", "Server arrestato") + " (\(task.terminationStatus))")
        }
      }
    }
    do { try backend.run() } catch {
      fail(error.localizedDescription)
      return
    }
    signal(SIGTERM, SIG_IGN)
    signalSource = DispatchSource.makeSignalSource(signal: SIGTERM, queue: .main)
    signalSource?.setEventHandler { NSApp.terminate(nil) }
    signalSource?.resume()
    DispatchQueue.main.asyncAfter(deadline: .now() + 90) {
      if self.origin == nil && !self.closing {
        self.fail(tr("The local server did not respond.", "Il server locale non risponde."))
      }
    }
  }

  func receive(_ data: Data) {
    guard origin == nil && !closing else { return }
    buffer.append(data)
    while let index = buffer.firstIndex(of: 10) {
      let line = String(decoding: buffer[..<index], as: UTF8.self)
      buffer.removeSubrange(...index)
      guard line.hasPrefix("Open http://127.0.0.1:"),
        let url = URL(string: String(line.split(separator: " ")[1])), url.port != nil
      else { continue }
      origin = url
      if let library { UserDefaults.standard.set(library.paths, forKey: "folders") }
      let content = window.contentView!
      content.subviews.forEach { $0.removeFromSuperview() }
      web.frame = content.bounds
      web.autoresizingMask = [.width, .height]
      content.addSubview(web)
      content.addSubview(lights)
      web.load(URLRequest(url: url))
      break
    }
  }
  func webView(
    _ view: WKWebView, decidePolicyFor action: WKNavigationAction,
    decisionHandler: @escaping (WKNavigationActionPolicy) -> Void
  ) {
    if action.request.url?.scheme == "blob" {
      decisionHandler(.download)
      return
    }
    guard let url = action.request.url else {
      decisionHandler(.cancel)
      return
    }
    if url.scheme == "http" && url.host == "127.0.0.1" && url.port == origin?.port {
      decisionHandler(action.shouldPerformDownload ? .download : .allow)
    } else {
      decisionHandler(.cancel)
      if action.navigationType == .linkActivated && url.scheme == "https" {
        NSWorkspace.shared.open(url)
      }
    }
  }
  func webView(
    _ view: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!,
    withError error: Error
  ) {
    // WebKit also cancels a navigation when handing it off to the download delegate.
    guard !closing, (error as NSError).code != NSURLErrorCancelled, (error as NSError).code != 102
    else { return }
    if view.url == nil { fail(error.localizedDescription) }
  }
  func fail(_ reason: String) {
    let alert = NSAlert()
    alert.messageText = tr("Could not open FlacFlow", "Impossibile aprire FlacFlow")
    alert.informativeText = reason
    alert.runModal()
    closing = true
    if backend.isRunning { backend.terminate() } else { NSApp.terminate(nil) }
  }
  func stopServer() {
    closing = true
    web.stopLoading()
    backend.terminate()
  }
  func windowShouldClose(_ sender: NSWindow) -> Bool {
    NSApp.terminate(nil)
    return false
  }
  func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
    guard backend.isRunning else { return .terminateNow }
    guard !closing && !checking else { return .terminateCancel }
    guard let origin else {
      stopServer()
      return .terminateCancel
    }
    checking = true
    let request = URLRequest(
      url: origin.appending(path: "api/settings/busy"), cachePolicy: .reloadIgnoringLocalCacheData,
      timeoutInterval: 4)
    URLSession.shared.dataTask(with: request) { data, _, _ in
      let status = try? JSONDecoder().decode([String: Bool].self, from: data ?? Data())
      DispatchQueue.main.async {
        self.checking = false
        if status?["busy"] == false {
          self.stopServer()
          return
        }
        let alert = NSAlert()
        alert.messageText =
          status?["busy"] == true
          ? tr(
            "A job is running. Wait for it to finish before quitting.",
            "Operazione in corso. Attendi che finisca prima di uscire.")
          : tr(
            "Cannot check for active jobs. Quitting may interrupt writes.",
            "Impossibile verificare le operazioni in corso. Uscire può interrompere le scritture.")
        alert.addButton(withTitle: tr("Stay open", "Resta aperto"))
        if status == nil {
          alert.addButton(withTitle: tr("Quit anyway", "Esci comunque"))
        }
        if alert.runModal() == .alertSecondButtonReturn { self.stopServer() }
      }
    }.resume()
    return .terminateCancel
  }
}
let app = NSApplication.shared
let launcher = Launcher()
app.delegate = launcher
app.setActivationPolicy(.regular)
app.run()

final class DesktopWindow: NSWindow {
  var press: NSEvent?
  override func sendEvent(_ event: NSEvent) {
    if event.type == .leftMouseDown { press = event }
    if event.type == .leftMouseUp { press = nil }
    super.sendEvent(event)
  }
}

extension Launcher: WKScriptMessageHandler {
  func configureChrome() {
    window.titleVisibility = .hidden
    window.titlebarAppearsTransparent = true
    window.titlebarSeparatorStyle = .none
    window.collectionBehavior.insert(.fullScreenPrimary)
    window.contentMinSize = NSSize(width: 580, height: 440)
    let controller = web.configuration.userContentController
    let source = try! String(
      contentsOf: Bundle.main.url(forResource: "desktop", withExtension: "js")!, encoding: .utf8)
    let script = "const isDemo = " + (library == nil ? "true" : "false") + ";\n" + source
    playback.visibilityChanged = { [weak self] in self?.syncMenuPreference() }
    controller.add(self, contentWorld: .defaultClient, name: "chrome")
    controller.addUserScript(
      WKUserScript(
        source: script, injectionTime: .atDocumentEnd, forMainFrameOnly: true, in: .defaultClient))
    let actions: [(NSWindow.ButtonType, Selector)] = [
      (.closeButton, #selector(NSWindow.performClose(_:))),
      (.miniaturizeButton, #selector(NSWindow.performMiniaturize(_:))),
      (.zoomButton, #selector(NSWindow.toggleFullScreen(_:))),
    ]
    for (index, pair) in actions.enumerated() {
      window.standardWindowButton(pair.0)?.isHidden = true
      let button = NSWindow.standardWindowButton(pair.0, for: window.styleMask)!
      button.target = window
      button.action = pair.1
      button.setFrameOrigin(NSPoint(x: index * 20, y: 0))
      lights.addSubview(button)
    }
    lights.autoresizingMask = [.minYMargin, .maxXMargin]
  }
  private func syncMenuPreference() {
    web.callAsyncJavaScript(
      "document.documentElement.dataset.menuBarPlayback = visible",
      arguments: ["visible": playback.preference.state == .on ? "on" : "off"], in: nil, in: .defaultClient)
  }

  func userContentController(
    _ handler: WKUserContentController, didReceive message: WKScriptMessage
  ) {
    guard message.frameInfo.isMainFrame, let url = message.frameInfo.request.url,
      url.host == "127.0.0.1", url.port == origin?.port
    else { return }
    if message.body as? String == "readMenuBarPlayback" {
      syncMenuPreference()
    } else if let visible = (message.body as? [String: Bool])?["menuBarPlayback"] {
      playback.setVisible(visible)
    } else if let value = (message.body as? [String: String])?["nowPlaying"], let origin {
      playback.update(value, origin: origin)
    } else if let position = message.body as? [String: NSNumber], let x = position["x"],
      let y = position["y"]
    {
      lights.setFrameOrigin(NSPoint(x: x.doubleValue, y: web.bounds.height - y.doubleValue - 7))
    } else if message.body as? String == "drag", !window.styleMask.contains(.fullScreen),
      let event = window.press, NSEvent.pressedMouseButtons & 1 == 1
    {
      if event.clickCount == 2 { window.performZoom(nil) } else { window.performDrag(with: event) }
    }
  }
  func windowWillEnterFullScreen(_ notification: Notification) {
    lights.isHidden = true
    for type in [NSWindow.ButtonType.closeButton, .miniaturizeButton, .zoomButton] {
      window.standardWindowButton(type)?.isHidden = false
    }
    web.evaluateJavaScript("document.documentElement.dataset.fullscreen='yes'")
  }
  func windowDidExitFullScreen(_ notification: Notification) {
    for type in [NSWindow.ButtonType.closeButton, .miniaturizeButton, .zoomButton] {
      window.standardWindowButton(type)?.isHidden = true
    }
    lights.isHidden = false
    web.evaluateJavaScript("delete document.documentElement.dataset.fullscreen")
  }
}

extension Launcher: WKDownloadDelegate {
  func webView(
    _ view: WKWebView, runOpenPanelWith parameters: WKOpenPanelParameters,
    initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping ([URL]?) -> Void
  ) {
    let panel = NSOpenPanel()
    panel.allowsMultipleSelection = parameters.allowsMultipleSelection
    panel.canChooseDirectories = parameters.allowsDirectories
    panel.beginSheetModal(for: window) { result in
      completionHandler(result == .OK ? panel.urls : nil)
    }
  }
  func webView(
    _ view: WKWebView, navigationAction: WKNavigationAction, didBecome download: WKDownload
  ) {
    download.delegate = self
  }
  func webView(
    _ view: WKWebView, navigationResponse: WKNavigationResponse, didBecome download: WKDownload
  ) {
    download.delegate = self
  }
  func webView(
    _ view: WKWebView, decidePolicyFor response: WKNavigationResponse,
    decisionHandler: @escaping (WKNavigationResponsePolicy) -> Void
  ) {
    let disposition = (response.response as? HTTPURLResponse)?.value(
      forHTTPHeaderField: "Content-Disposition")
    decisionHandler(
      response.canShowMIMEType && disposition?.hasPrefix("attachment") != true ? .allow : .download)
  }
  func download(
    _ download: WKDownload, decideDestinationUsing response: URLResponse,
    suggestedFilename: String, completionHandler: @escaping (URL?) -> Void
  ) {
    let panel = NSSavePanel()
    panel.nameFieldStringValue = suggestedFilename
    panel.beginSheetModal(for: window) { result in
      completionHandler(result == .OK ? panel.url : nil)
    }
  }
}
