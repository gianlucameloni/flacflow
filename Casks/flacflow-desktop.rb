cask "flacflow-desktop" do
  version "0.207.0"
  sha256 "8448f004e62a0414c838b7f11b7f9d2f18ff71d5ba8ce6d789e772527b31664f"

  url "https://github.com/gianlucameloni/flacflow/releases/download/v#{version}/FlacFlow-macos-arm64.dmg"
  name "FlacFlow"
  desc "Prepare and export purchased FLAC albums"
  homepage "https://github.com/gianlucameloni/flacflow"

  depends_on arch: :arm64
  depends_on macos: :sequoia

  app "FlacFlow.app"
end
