import AppKit
import CryptoKit
import SwiftUI

func tr(_ english: String, _ italian: String) -> String {
  Locale.preferredLanguages.first?.hasPrefix("it") == true ? italian : english
}

struct Library {
  let source: URL
  let output: URL

  var reference: URL? = nil
  var paths: [String] { [source.path, output.path] + (reference.map { [$0.path] } ?? []) }

  static func saved(_ paths: [String]) -> Library? {
    guard (2...3).contains(paths.count), paths.allSatisfy({ $0.hasPrefix("/") }) else { return nil }
    return Library(
      source: URL(fileURLWithPath: paths[0]), output: URL(fileURLWithPath: paths[1]),
      reference: paths.count == 3 ? URL(fileURLWithPath: paths[2]) : nil)
  }

  // An old workspace, its relative source paths and scheduled jobs must never
  // be silently redirected at a different pair of folders.
  var key: String {
    SHA256.hash(data: Data(paths.prefix(2).joined(separator: "\0").utf8))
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
      + (reference.map { ["--reference", $0.path] } ?? [])
  }

  var usable: Bool {
    let fm = FileManager.default
    let selected = [source, output, reference].compactMap { $0 }
    for url in selected {
      var dir: ObjCBool = false
      guard fm.fileExists(atPath: url.path, isDirectory: &dir), dir.boolValue,
        fm.isReadableFile(atPath: url.path), fm.isExecutableFile(atPath: url.path)
      else { return false }
    }
    let folders =
      (selected + [
        URL.applicationSupportDirectory.appending(path: "FlacFlow"),
        Bundle.main.bundleURL,
      ])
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
    let previous = Library.saved(UserDefaults.standard.stringArray(forKey: "folders") ?? [])
    let window = NSWindow(
      contentRect: .zero, styleMask: [.titled], backing: .buffered, defer: false)
    window.title = "FlacFlow"
    var selection: Startup?
    let view = NSHostingView(
      rootView: FolderSetup(
        source: previous?.source, output: previous?.output, reference: previous?.reference
      ) { result in
        selection = result
        NSApp.stopModal()
      })
    window.contentView = view
    window.setContentSize(view.fittingSize)
    window.center()
    NSApp.runModal(for: window)
    window.orderOut(nil)
    return selection
  }
}

struct FolderSetup: View {
  @State var source: URL?
  @State var output: URL?
  @State var reference: URL?
  let finish: (Startup?) -> Void

  private var library: Library? {
    guard let source, let output else { return nil }
    return Library(source: source, output: output, reference: reference)
  }

  var body: some View {
    let ready = library?.usable == true
    VStack(alignment: .leading, spacing: 16) {
      HStack(spacing: 12) {
        Image(nsImage: NSApp.applicationIconImage).resizable().frame(width: 48, height: 48)
        VStack(alignment: .leading, spacing: 4) {
          Text(tr("Choose your folders", "Scegli le cartelle")).font(.title.bold())
          Text(
            tr(
              "Purchases and Exports together identify your workspace and settings.",
              "Acquisti ed Esportazioni identificano lo spazio di lavoro e le sue impostazioni."
            )
          )
          .foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
        }
      }
      GroupBox {
        VStack(spacing: 12) {
          row(
            $source, "tray.and.arrow.down", tr("Purchases", "Acquisti"),
            tr("The albums you want to process.", "Gli album da elaborare."))
          Divider()
          row(
            $output, "square.and.arrow.up", tr("Exports", "Esportazioni"),
            tr("Where FlacFlow writes the finished files.", "Dove FlacFlow salva i file esportati.")
          )
          Divider()
          row(
            $reference, "books.vertical", tr("Reference", "Riferimento"),
            tr(
              "An existing library for read-only comparisons.",
              "Una libreria da confrontare in sola lettura."), optional: true)
        }.padding(12)
      }
      Group {
        if library != nil && !ready {
          Label(
            tr(
              "Check that folders are separate and accessible and that you can write to Exports.",
              "Verifica che le cartelle siano separate e accessibili e che tu possa scrivere in Esportazioni."
            ), systemImage: "exclamationmark.triangle"
          )
          .foregroundStyle(.orange)
        } else {
          Text(
            tr(
              "The demo discards its sample files when you quit.",
              "La demo elimina i file di prova all’uscita.")
          ).foregroundStyle(.secondary)
        }
      }.frame(height: 34, alignment: .leading)
      HStack {
        Button(tr("Try demo", "Prova la demo")) { finish(.demo) }
        Spacer()
        Button(tr("Quit", "Esci")) { finish(nil) }.keyboardShortcut(.cancelAction)
        Button(tr("Continue", "Continua")) {
          if let library, library.usable { finish(.library(library)) }
        }.keyboardShortcut(.defaultAction).disabled(!ready)
      }.controlSize(.large)
    }.padding(24).frame(width: 620)
  }

  private func row(
    _ folder: Binding<URL?>, _ icon: String, _ title: String, _ hint: String, optional: Bool = false
  ) -> some View {
    HStack(alignment: .top, spacing: 10) {
      Image(systemName: icon).foregroundStyle(Color.accentColor).font(.title2).frame(width: 24)
      VStack(alignment: .leading, spacing: 5) {
        HStack {
          Text(title).font(.headline)
          Text(optional ? tr("Optional", "Facoltativa") : tr("Required", "Obbligatoria"))
            .font(.caption).foregroundStyle(.secondary)
          Spacer()
          if optional && folder.wrappedValue != nil {
            Button(tr("Remove", "Rimuovi")) { folder.wrappedValue = nil }.buttonStyle(.link)
          }
          Button(folder.wrappedValue == nil ? tr("Choose…", "Scegli…") : tr("Change…", "Cambia…")) {
            if let url = Library.choose(title) { folder.wrappedValue = url }
          }.accessibilityLabel(tr("Choose folder for ", "Scegli cartella per ") + title)
        }
        Text(hint).foregroundStyle(.secondary)
        let path = folder.wrappedValue?.path
        Text(path ?? tr("No folder selected", "Nessuna cartella selezionata"))
          .font(.system(.callout, design: .monospaced)).lineLimit(1).truncationMode(.middle)
          .foregroundStyle(path == nil ? Color.secondary : Color.primary)
          .textSelection(.enabled).help(path ?? hint)
      }
    }
  }
}
