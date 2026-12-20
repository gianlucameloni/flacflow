cask "flacflow-desktop" do
  version "0.206.0"
  sha256 "ca10f341658ed689f4be41956e16269fcfa1700b8d7299ece9865415ad2818a2"

  url "https://github.com/gianlucameloni/flacflow/releases/download/v#{version}/FlacFlow-macos-arm64.dmg"
  name "FlacFlow"
  desc "Prepare and export purchased FLAC albums"
  homepage "https://github.com/gianlucameloni/flacflow"

  depends_on arch: :arm64
  depends_on macos: :sequoia

  app "FlacFlow.app"
end
