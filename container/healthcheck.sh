#!/bin/sh
# Container health probe (used by HEALTHCHECK / compose healthcheck).
exec python -c "import urllib.request as u; u.urlopen('http://127.0.0.1:8080/api/health', timeout=3)"
