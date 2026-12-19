cask "flacflow-desktop" do
  version "0.198.0"
  sha256 "97225c32284c3c9406922cc8903affb7d4aba5a647daeb75ffe96f7a29d1324b"

  url "https://github.com/gianlucameloni/flacflow/releases/download/v#{version}/FlacFlow-macos-arm64.dmg"
  name "FlacFlow"
  desc "Prepare and export purchased FLAC albums"
  homepage "https://github.com/gianlucameloni/flacflow"

  depends_on arch: :arm64
  depends_on macos: :sequoia

  app "FlacFlow.app"
end
