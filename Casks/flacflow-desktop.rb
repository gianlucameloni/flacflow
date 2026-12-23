cask "flacflow-desktop" do
  version "0.215.2"
  sha256 "2fed1d7f3f96db2c7069f59bd8099b6d1f76c3c4b680f550966f27e5b1f49af7"

  url "https://github.com/gianlucameloni/flacflow/releases/download/v#{version}/FlacFlow-macos-arm64.dmg"
  name "FlacFlow"
  desc "Prepare and export purchased FLAC albums"
  homepage "https://github.com/gianlucameloni/flacflow"

  depends_on arch: :arm64
  depends_on macos: :sequoia

  app "FlacFlow.app"
end
