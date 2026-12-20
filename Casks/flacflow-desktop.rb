cask "flacflow-desktop" do
  version "0.202.0"
  sha256 "e0e6d200f28c72d8ba41cf327ffbdbe1b36e59d5d94b768970f41ed5dd72c4e8"

  url "https://github.com/gianlucameloni/flacflow/releases/download/v#{version}/FlacFlow-macos-arm64.dmg"
  name "FlacFlow"
  desc "Prepare and export purchased FLAC albums"
  homepage "https://github.com/gianlucameloni/flacflow"

  depends_on arch: :arm64
  depends_on macos: :sequoia

  app "FlacFlow.app"
end
