import AppKit
import CryptoKit

func tr(_ english: String, _ italian: String) -> String {
  Locale.preferredLanguages.first?.hasPrefix("it") == true ? italian : english
}

struct Library {
  let source: URL
  let output: URL

  var paths: [String] { [source.path, output.path] }

  // An old workspace, its relative source paths and scheduled jobs must never
  // be silently redirected at a different pair of folders.
  var key: String {
    SHA256.hash(data: Data(paths.joined(separator: "\0").utf8))
      .map { String(format: "%02x", $0) }.joined()
  }
  var storeID: UUID {
    let parts = [0..<8, 8..<12, 12..<16, 16..<20, 20..<32]
    return UUID(
      uuidString: parts.map { String(key.dropFirst($0.lowerBound).prefix($0.count)) }.joined(
        separator: "-"))!
  }
  var config: URL {
    return URL.applicationSupportDirectory.appending(path: "FlacFlow/Desktop/\(key)")
  }
  var arguments: [String] {
    ["--source", source.path, "--export", output.path, "--config", config.path]
  }

  var usable: Bool {
    let fm = FileManager.default
    for url in [source, output] {
      var dir: ObjCBool = false
      guard fm.fileExists(atPath: url.path, isDirectory: &dir), dir.boolValue,
        fm.isReadableFile(atPath: url.path)
      else { return false }
    }
    let folders = [
      source, output, URL.applicationSupportDirectory.appending(path: "FlacFlow"),
      Bundle.main.bundleURL,
    ]
    .map {
      $0.resolvingSymlinksInPath().standardizedFileURL.path.lowercased().trimmingCharacters(
        in: CharacterSet(charactersIn: "/")) + "/"
    }
    return !folders.contains("/") && fm.isWritableFile(atPath: output.path)
      && !folders.enumerated().contains { index, path in
        folders.enumerated().contains { i, other in i != index && path.hasPrefix(other) }
      }
  }

  static func choose(_ prompt: String) -> URL? {
    let panel = NSOpenPanel()
    panel.message = prompt
    panel.canChooseDirectories = true
    panel.canChooseFiles = false
    panel.canCreateDirectories = true
    guard panel.runModal() == .OK else { return nil }
    return panel.url?.resolvingSymlinksInPath()
  }
}

enum Startup {
  case demo
  case library(Library)

  static func select() -> Startup? {
    if CommandLine.arguments.contains("--demo") { return .demo }
    var previous: Library?
    if let paths = UserDefaults.standard.stringArray(forKey: "folders"), paths.count == 2 {
      previous = Library(
        source: URL(fileURLWithPath: paths[0]), output: URL(fileURLWithPath: paths[1]))
    }
    while true {
      let alert = NSAlert()
      alert.messageText = tr("Open FlacFlow", "Apri FlacFlow")
      let usable = previous?.usable == true
      var detail = ""
      if let previous {
        detail = tr("Purchases", "Acquisti") + " · " + previous.source.path + "\n"
        detail += tr("Exports", "Esportazioni") + " · " + previous.output.path + "\n\n"
      }
      let hint =
        previous != nil && !usable
        ? tr(
          "Check folder access and connect any missing drives. Choose separate folders for purchases and exports.",
          "Controlla i permessi e collega i dischi mancanti. Scegli cartelle separate per acquisti ed esportazioni."
        )
        : tr(
          "Each pair of folders has its own workspace and settings. The demo discards all sample data on exit.",
          "Ogni coppia di cartelle ha un proprio spazio di lavoro e impostazioni separate. La demo elimina i dati di prova all’uscita."
        )
      alert.informativeText = detail + hint
      if usable { alert.addButton(withTitle: tr("Open library", "Apri libreria")) }
      alert.addButton(withTitle: tr("Choose folders…", "Scegli cartelle…"))
      alert.addButton(withTitle: tr("Try demo", "Prova la demo"))
      alert.addButton(withTitle: tr("Quit", "Esci")).keyEquivalent = "\u{1b}"
      let choice =
        alert.runModal().rawValue - NSApplication.ModalResponse.alertFirstButtonReturn.rawValue
      if usable && choice == 0, let library = previous { return .library(library) }
      switch choice - (usable ? 1 : 0) {
      case 0:
        guard
          let source = Library.choose(
            tr("Choose your purchases folder", "Scegli la cartella degli acquisti")),
          let output = Library.choose(
            tr(
              "Choose a separate export folder", "Scegli una cartella separata per le esportazioni")
          )
        else { continue }
        previous = Library(source: source, output: output)
      case 1: return .demo
      default: return nil
      }
    }
  }
}
