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
