cask "flacflow-desktop" do
  version "0.204.0"
  sha256 "b38818a73dd2f3f85662682f4b777dd4f0cbc1e0b9a7fa2070fcccb6ccab4736"

  url "https://github.com/gianlucameloni/flacflow/releases/download/v#{version}/FlacFlow-macos-arm64.dmg"
  name "FlacFlow"
  desc "Prepare and export purchased FLAC albums"
  homepage "https://github.com/gianlucameloni/flacflow"

  depends_on arch: :arm64
  depends_on macos: :sequoia

  app "FlacFlow.app"
end
