class Flacflow < Formula
  desc "Prepare and export purchased FLAC albums"
  homepage "https://github.com/gianlucameloni/flacflow"
  url "https://github.com/gianlucameloni/flacflow/releases/download/v0.167.0/flacflow.zip"
  version "0.167.0"
  sha256 "bce51f5393babd5f440299efd26d878bce36fb478237f8e7a3f7851192d28475"
  license "GPL-3.0-only"

  head do
    url "https://github.com/gianlucameloni/flacflow.git", branch: "main"
    depends_on "node@22" => :build
  end

  depends_on "ffmpeg"
  depends_on "flac"
  depends_on "lame"
  depends_on :macos
  depends_on "python@3.12"
  depends_on "uv"

  resource "webview" do
    url "https://codeload.github.com/webview/webview/tar.gz/refs/tags/0.12.0"
    sha256 "e2c8d0bed3fcd13e624074448b7d3b1d0b0d03546a15839f17ee0013f2cba1db"
  end

  allow_network_access! [:build, :test]

  def install
    if build.head?
      cd "frontend" do
        system "npm", "ci"
        system "npm", "run", "build"
      end
    end

    (libexec/"frontend").install "frontend/dist"
    (libexec/"backend").install "backend/flacflow", "backend/pyproject.toml", "backend/uv.lock"
    (libexec/"scripts").install "scripts/make_samples.py"

    if File.exist?("packaging/window/window.cc")
      (libexec/"desktop").mkpath
      resource("webview").stage do
        (libexec/"desktop").install "LICENSE" => "LICENSE.webview"
        system ENV.cxx, "-std=c++17", "-O2", "-I", "core/include",
               buildpath/"packaging/window/window.cc",
               "-o", libexec/"desktop/flacflow-window",
               "-framework", "WebKit"
      end
    end

    media_path = %w[ffmpeg flac lame].map { |name| formula_opt_bin(name) }.join(":")
    uv = formula_opt_bin("uv")/"uv"
    python = formula_opt_bin("python@3.12")/"python3.12"
    (bin/"flacflow").write <<~SH
      #!/bin/sh
      set -eu
      umask 077
      export PATH="#{media_path}:$PATH"
      export FLACFLOW_STATIC="#{libexec}/frontend/dist"
      export FLACFLOW_SAMPLE_SCRIPT="#{libexec}/scripts/make_samples.py"
      export FLACFLOW_WINDOW_HELPER="#{libexec}/desktop/flacflow-window"
      export FLACFLOW_VERSION="#{version}"
      ff_cache="${XDG_CACHE_HOME:-$HOME/Library/Caches}/FlacFlow"
      export UV_CACHE_DIR="$ff_cache/uv"
      export UV_PROJECT_ENVIRONMENT="$ff_cache/venvs/#{version}-$(uname -m)"
      exec "#{uv}" --no-python-downloads run --frozen --no-dev --project "#{libexec}/backend" \
        --python "#{python}" python -m flacflow "$@"
    SH
    chmod 0755, bin/"flacflow"
  end

  test do
    ENV["XDG_CACHE_HOME"] = testpath/"cache"
    assert_match "--demo", shell_output("#{bin}/flacflow --help")
    assert_match "FlacFlow", shell_output("#{bin}/flacflow --version")
    if (libexec/"desktop/flacflow-window").exist?
      assert_predicate libexec/"desktop/flacflow-window", :executable?
    end
  end
end
