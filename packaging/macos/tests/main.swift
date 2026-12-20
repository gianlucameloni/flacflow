import AppKit
import WebKit

let base = FileManager.default.temporaryDirectory.appending(path: UUID().uuidString)
let src = base.appending(path: "source")
let output = base.appending(path: "export")
try FileManager.default.createDirectory(at: src, withIntermediateDirectories: true)
defer { try? FileManager.default.removeItem(at: base) }
try FileManager.default.createDirectory(at: output, withIntermediateDirectories: true)
let chosen = Library(source: src, output: output)
precondition(chosen.usable)
precondition(!Library(source: src, output: base).usable)
precondition(!Library(source: src, output: src).usable)
precondition(!Library(source: src, output: base.appending(path: "missing")).usable)
precondition(chosen.config != Library(source: output, output: src).config)
precondition(chosen.storeID != Library(source: output, output: src).storeID)
precondition(chosen.storeID == Library(source: src, output: output).storeID)
let reference = base.appending(path: "Reference 音楽")
try FileManager.default.createDirectory(at: reference, withIntermediateDirectories: true)
let comparison = Library(source: src, output: output, reference: reference)
precondition(comparison.usable && comparison.storeID == chosen.storeID)
precondition(comparison.config == chosen.config)
precondition(Library.saved(chosen.paths)?.arguments == chosen.arguments)
precondition(
  Library.saved(comparison.paths)?.arguments == chosen.arguments + ["--reference", reference.path])
precondition(!Library(source: src, output: output, reference: src).usable)
precondition(!Library(source: src, output: output, reference: base).usable)
precondition(
  !Library(source: src, output: output, reference: base.appending(path: "missing")).usable)
print("Folder checks passed")

let sample = #"{ "title":"Test", "album":"Demo", "albumId":12, "playing":true, "library":true, "cover":true, "previous":false, "next":true, "time":5, "duration":42 }"#
let origin = URL(string: "http://127.0.0.1:4567")!
let song = try JSONDecoder().decode(Playback.self, from: Data(sample.utf8))
precondition(song.path == "/library/album/12")
precondition(song.artwork(origin)?.absoluteString == "http://127.0.0.1:4567/api/library/albums/12/cover")
let local = sample.replacingOccurrences(of: #""library":true"#, with: #""library":false"#)
let purchase = try JSONDecoder().decode(Playback.self, from: Data(local.utf8))
precondition(purchase.path == "/album/12")
precondition(purchase.artwork(origin)?.absoluteString == "http://127.0.0.1:4567/api/albums/12/cover?size=320")
print("Playback routes passed")

MainActor.assumeIsolated {
  let suite = UUID().uuidString
  let defaults = UserDefaults(suiteName: suite)!
  defer { defaults.removePersistentDomain(forName: suite) }
  let playback = NowPlaying(defaults: defaults) { _ in }
  var updates = 0
  playback.visibilityChanged = { updates += 1 }
  precondition(playback.preference.state == .on)
  playback.setVisible(false)
  precondition(playback.preference.state == .off && updates == 1)
  let reopened = NowPlaying(defaults: defaults) { _ in }
  precondition(reopened.preference.state == .off)
  playback.toggleVisibility()
  precondition(playback.preference.state == .on && updates == 2)
  precondition(!defaults.bool(forKey: "hideNowPlaying"))
  print("Menu bar preference checks passed")
}
