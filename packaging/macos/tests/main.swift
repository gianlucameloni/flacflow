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
print("Folder checks passed")
