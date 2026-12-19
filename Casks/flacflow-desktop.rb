cask "flacflow-desktop" do
  version "0.197.1"
  sha256 "13a73f66a34c320d854d886bf6d783f8241b49a2db30b7e96d523dc383beb443"

  url "https://github.com/gianlucameloni/flacflow/releases/download/v#{version}/FlacFlow-macos-arm64.dmg"
  name "FlacFlow"
  desc "Prepare and export purchased FLAC albums"
  homepage "https://github.com/gianlucameloni/flacflow"

  depends_on arch: :arm64
  depends_on macos: :sequoia

  app "FlacFlow.app"
end
