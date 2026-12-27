#!/bin/bash
# Use the same Apple silicon build as install.sh in both shared jobs.
set -eu
cd "$RUNNER_TEMP"
archive=cpython-3.13.18+20261215-aarch64-apple-darwin-install_only_stripped.tar.gz
digest=d48c41b0e03bb060c3a87e18b00e4b1947671fb0286fa6c9066e1637f40c82c8
curl -q -fsSL --proto '=https' --proto-redir '=https' --max-time 120 -o "$archive" \
    "https://github.com/astral-sh/python-build-standalone/releases/download/20261215/$archive"
echo "$digest  $archive" | shasum -a 256 -c -
tar -xzf "$archive"
python/bin/python3 -I -B -c 'import sys; assert sys.version_info[:3] == (3, 13, 18)'
echo "$RUNNER_TEMP/python/bin" >> "$GITHUB_PATH"
