cask "flacflow-desktop" do
  version "0.210.2"
  sha256 "dc4163c2b1637d80bd33df0353662060236a5d6d66a861451d0dd65df8bf4f7f"

  url "https://github.com/gianlucameloni/flacflow/releases/download/v#{version}/FlacFlow-macos-arm64.dmg"
  name "FlacFlow"
  desc "Prepare and export purchased FLAC albums"
  homepage "https://github.com/gianlucameloni/flacflow"

  depends_on arch: :arm64
  depends_on macos: :sequoia

  app "FlacFlow.app"
end
