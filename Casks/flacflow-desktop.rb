cask "flacflow-desktop" do
  version "0.196.0"
  sha256 "fcbb91620ae6874a889e91892383903e2afd2821563d7c99cf5e3812d70132e3"

  url "https://github.com/gianlucameloni/flacflow/releases/download/v#{version}/FlacFlow-macos-arm64.dmg"
  name "FlacFlow"
  desc "Prepare and export purchased FLAC albums"
  homepage "https://github.com/gianlucameloni/flacflow"

  depends_on arch: :arm64
  depends_on macos: :sequoia

  app "FlacFlow.app"
end
