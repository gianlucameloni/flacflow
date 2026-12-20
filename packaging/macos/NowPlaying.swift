import AppKit
import SwiftUI

struct Playback: Decodable {
  let title, album: String
  let artist, format: String?
  let albumId: Int?
  let library, cover, playing, previous, next: Bool
  let time, duration: Double

  var path: String? {
    guard let albumId, albumId > 0 else { return nil }
    return (library ? "/library/album/" : "/album/") + String(albumId)
  }

  func artwork(_ origin: URL) -> URL? {
    guard cover, let albumId, albumId > 0 else { return nil }
    let base = library ? "api/library/albums" : "api/albums"
    let url = origin.appending(path: "\(base)/\(albumId)/cover")
    return library ? url : url.appending(queryItems: [URLQueryItem(name: "size", value: "320")])
  }
}

enum Transport: String { case prev, toggle, next }
enum PlaybackAction { case control(Transport), show(String?) }

@MainActor
final class NowPlaying: NSObject, ObservableObject {
  @Published private(set) var track: Playback?
  private(set) var origin: URL?
  private(set) var item: NSStatusItem?
  private var started = false
  private let popover = NSPopover()
  private let defaults: UserDefaults
  private let hideKey = "hideNowPlaying"
  let send: (PlaybackAction) -> Void
  lazy var preference: NSMenuItem = {
    let option = NSMenuItem(
      title: tr("Show Now Playing in Menu Bar", "Mostra In riproduzione nella barra dei menu"),
      action: #selector(toggleVisibility), keyEquivalent: "")
    option.target = self
    option.state = defaults.bool(forKey: hideKey) ? .off : .on
    return option
  }()

  init(defaults: UserDefaults = .standard, send: @escaping (PlaybackAction) -> Void) {
    self.defaults = defaults
    self.send = send
    super.init()
    popover.behavior = .transient
  }

  var visibilityChanged: (() -> Void)?

  @objc func toggleVisibility() {
    setVisible(preference.state != .on)
  }

  func setVisible(_ visible: Bool) {
    preference.state = visible ? .on : .off
    defaults.set(!visible, forKey: hideKey)
    visibilityChanged?()
    refresh()
  }

  func update(_ value: String, origin: URL) {
    self.origin = origin
    track = value.utf8.count <= 65536 ? try? JSONDecoder().decode(Playback.self, from: Data(value.utf8)) : nil
    started = track.map { started || $0.playing } ?? false
    refresh()
  }

  private func refresh() {
    guard let track, preference.state == .on else {
      popover.close()
      if let item { NSStatusBar.system.removeStatusItem(item) }
      item = nil
      return
    }
    if item == nil {
      guard started else { return }
      item = NSStatusBar.system.statusItem(withLength: NSStatusItem.squareLength)
      item?.button?.target = self
      item?.button?.action = #selector(togglePopover)
    }
    let button = item?.button
    button?.image = NSImage(systemSymbolName: track.playing ? "waveform" : "pause.fill",
      accessibilityDescription: tr("Now playing", "In riproduzione"))
    button?.toolTip = [track.title, track.artist].compactMap { $0 }.joined(separator: " — ")
  }

  @objc private func togglePopover() {
    guard let button = item?.button else { return }
    if popover.isShown { popover.close(); return }
    popover.contentViewController = NSHostingController(rootView: PlaybackView(model: self))
    popover.show(relativeTo: button.bounds, of: button, preferredEdge: .minY)
    popover.contentViewController?.view.window?.makeKey()
  }

  func show(_ path: String?) {
    popover.close()
    send(.show(path))
  }
}

private struct PlaybackView: View {
  @ObservedObject var model: NowPlaying

  func control(_ command: Transport, _ symbol: String, _ label: String) -> some View {
    Button { model.send(.control(command)) } label: {
      Image(systemName: symbol).frame(width: 36, height: 32)
    }.buttonStyle(.plain).accessibilityLabel(label).help(label)
  }

  var body: some View {
    if let t = model.track, let origin = model.origin {
      VStack(spacing: 12) {
        HStack(spacing: 12) {
          AsyncImage(url: t.artwork(origin)) { image in
            image.resizable().scaledToFit()
          } placeholder: {
            Image(systemName: "music.note").font(.title).foregroundStyle(.secondary)
          }
          .frame(width: 68, height: 68).background(.quaternary).clipShape(RoundedRectangle(cornerRadius: 8))
          VStack(alignment: .leading, spacing: 3) {
            Text(t.title).font(.headline).help(t.title)
            if let artist = t.artist { Text(artist) }
            Text(t.album).foregroundStyle(.secondary)
            if let format = t.format { Text(format).font(.caption.monospaced()).foregroundStyle(.secondary) }
          }.lineLimit(1)
          Spacer(minLength: 0)
        }
        if t.duration > 0 {
          ProgressView(value: min(1, max(0, t.time / t.duration)))
            .accessibilityLabel(tr("Playback progress", "Avanzamento"))
        }
        HStack(spacing: 16) {
          control(.prev, "backward.end.fill", tr("Previous", "Precedente")).disabled(!t.previous)
          control(.toggle, t.playing ? "pause.circle.fill" : "play.circle.fill",
            t.playing ? tr("Pause", "Pausa") : tr("Play", "Riproduci")).font(.largeTitle)
          control(.next, "forward.end.fill", tr("Next", "Successiva")).disabled(!t.next)
        }.font(.title2)
        Divider()
        HStack {
          Button(tr("Show FlacFlow", "Mostra FlacFlow")) { model.show(nil) }
          Spacer()
          if let path = t.path {
            Button(tr("Open album", "Apri album")) { model.show(path) }
          }
        }.buttonStyle(.link)
      }.padding(16).frame(width: 320)
    }
  }
}
