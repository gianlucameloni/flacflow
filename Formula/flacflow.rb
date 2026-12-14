class Flacflow < Formula
  desc "Prepare and export purchased FLAC albums"
  homepage "https://github.com/gianlucameloni/flacflow"
  url "https://github.com/gianlucameloni/flacflow/releases/download/v0.127.0/flacflow.zip"
  version "0.127.0"
  sha256 "b5c4a3f2fa92a9e566ecf780b4dedda17af83039e48742ffdeecce2c9b41e660"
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
  end
end
