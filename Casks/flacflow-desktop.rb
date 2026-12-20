cask "flacflow-desktop" do
  version "0.200.0"
  sha256 "0f00efa3fe69042e0f254dcbd83ed99b48693ea8b2dd549db6cbfe5b9eeb0f05"

  url "https://github.com/gianlucameloni/flacflow/releases/download/v#{version}/FlacFlow-macos-arm64.dmg"
  name "FlacFlow"
  desc "Prepare and export purchased FLAC albums"
  homepage "https://github.com/gianlucameloni/flacflow"

  depends_on arch: :arm64
  depends_on macos: :sequoia

  app "FlacFlow.app"
end
