cask "flacflow-desktop" do
  version "0.203.0"
  sha256 "abdbd12325e8fffe818981004ddda227340ff103b980744a6dbf554ff6ba98bf"

  url "https://github.com/gianlucameloni/flacflow/releases/download/v#{version}/FlacFlow-macos-arm64.dmg"
  name "FlacFlow"
  desc "Prepare and export purchased FLAC albums"
  homepage "https://github.com/gianlucameloni/flacflow"

  depends_on arch: :arm64
  depends_on macos: :sequoia

  app "FlacFlow.app"
end
