cask "flacflow-desktop" do
  version "0.197.2"
  sha256 "786f1c884d43c5691eb25282f8759b85db27380e198aa2994b511e5883ef1f30"

  url "https://github.com/gianlucameloni/flacflow/releases/download/v#{version}/FlacFlow-macos-arm64.dmg"
  name "FlacFlow"
  desc "Prepare and export purchased FLAC albums"
  homepage "https://github.com/gianlucameloni/flacflow"

  depends_on arch: :arm64
  depends_on macos: :sequoia

  app "FlacFlow.app"
end
