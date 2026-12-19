cask "flacflow-desktop" do
  version "0.197.0"
  sha256 "697f062b6e8693b51c2c1afd7ee92ed20fb5d41b98469d09a401db084cb318b3"

  url "https://github.com/gianlucameloni/flacflow/releases/download/v#{version}/FlacFlow-macos-arm64.dmg"
  name "FlacFlow"
  desc "Prepare and export purchased FLAC albums"
  homepage "https://github.com/gianlucameloni/flacflow"

  depends_on arch: :arm64
  depends_on macos: :sequoia

  app "FlacFlow.app"
end
