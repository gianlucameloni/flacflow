cask "flacflow-desktop" do
  version "0.205.0"
  sha256 "8ce3bf7c2f4f65522ead4106ce814f7b81922d128da00ee263df36938cd30327"

  url "https://github.com/gianlucameloni/flacflow/releases/download/v#{version}/FlacFlow-macos-arm64.dmg"
  name "FlacFlow"
  desc "Prepare and export purchased FLAC albums"
  homepage "https://github.com/gianlucameloni/flacflow"

  depends_on arch: :arm64
  depends_on macos: :sequoia

  app "FlacFlow.app"
end
