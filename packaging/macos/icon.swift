import AppKit

let canvas = NSBitmapImageRep(
  bitmapDataPlanes: nil, pixelsWide: 1024, pixelsHigh: 1024,
  bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true, isPlanar: false, colorSpaceName: .deviceRGB,
  bytesPerRow: 0, bitsPerPixel: 0)!
NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: canvas)
NSGraphicsContext.current!.imageInterpolation = .high
NSImage(contentsOfFile: "logo.png")!.draw(in: NSRect(x: 100, y: 100, width: 824, height: 824))
try canvas.representation(using: .png, properties: [:])!.write(
  to: URL(fileURLWithPath: "padded.png"))
