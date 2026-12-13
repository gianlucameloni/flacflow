#!/bin/sh
# Terminal entry point for Finder and the Linux desktop launcher.
root=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd) || exit 1
PATH="$PATH:$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin"
export PATH

while :; do
    printf '\nFlacFlow\nEnter = open your library    D = try the demo    Q = quit\n> '
    IFS= read -r selection || exit 0
    case $selection in
        '') break ;;
        d|D) set -- --demo --port 0 "$@"; break ;;
        q|Q) exit 0 ;;
    esac
done

if command -v uv >/dev/null 2>&1; then
    sh "$root/flacflow.sh" "$@"
    status=$?
else
    printf 'FlacFlow could not find uv. Install uv and reopen this launcher.\n' >&2
    status=1
fi
case $status in
    0|130|143) exit "$status" ;;
esac
printf '\nSee README.md in the extracted FlacFlow folder for setup instructions.\nPress Enter to close. ' >&2
IFS= read -r selection
exit "$status"
