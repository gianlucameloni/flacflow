cask "flacflow-desktop" do
  version "0.201.0"
  sha256 "531975121ee13e668cc335233caa0bf6a74941f8583263015f87525330e20b9c"

  url "https://github.com/gianlucameloni/flacflow/releases/download/v#{version}/FlacFlow-macos-arm64.dmg"
  name "FlacFlow"
  desc "Prepare and export purchased FLAC albums"
  homepage "https://github.com/gianlucameloni/flacflow"

  depends_on arch: :arm64
  depends_on macos: :sequoia

  app "FlacFlow.app"
end
