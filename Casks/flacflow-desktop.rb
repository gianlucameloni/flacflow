cask "flacflow-desktop" do
  version "0.205.1"
  sha256 "749804aa1f0cb81a301630d6d7c8b72b727a5cb5f7560283916c253abcbb867c"

  url "https://github.com/gianlucameloni/flacflow/releases/download/v#{version}/FlacFlow-macos-arm64.dmg"
  name "FlacFlow"
  desc "Prepare and export purchased FLAC albums"
  homepage "https://github.com/gianlucameloni/flacflow"

  depends_on arch: :arm64
  depends_on macos: :sequoia

  app "FlacFlow.app"
end
