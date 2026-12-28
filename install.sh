#!/usr/bin/env bash
{
# Keep the closing brace as the last byte so a partial pipe cannot run this group.
set -eu
if [[ $# == 0 ]]; then set -- install; fi
if [[ ($1 != install && $1 != update && $1 != preview)
    || ($# != 1 && ($# != 3 || $2 != --with || $3 != goblins-design)) ]]; then
    echo 'Usage: bash install.sh install|update|preview [--with goblins-design]' >&2
    exit 2
fi
# When curl owns stdin, read choices only from the terminal. A preview asks nothing.
if [[ $1 != preview && ! -t 0 && -z ${BASH_EXECUTION_STRING:-} ]]; then
    if ! { exec </dev/tty; } 2>/dev/null; then
        echo 'Run this command in an interactive terminal.' >&2
        exit 1
    fi
fi
stop() { echo "$1 (Nothing installed)." >&2; exit 1; }

system=$(uname -s 2>/dev/null || true)
temporary=''
# A shell under Rosetta says x86_64, so ask the processor too.
if [[ $system == Darwin
    && ($(uname -m) == arm64 || $(sysctl -n hw.optional.arm64 2>/dev/null || true) == 1) ]]; then
    # A Mac brings no Python. This one needs no password, and install.py puts it in place after the yes.
    version=3.13.18
    build=20261215
    checksum=d48c41b0e03bb060c3a87e18b00e4b1947671fb0286fa6c9066e1637f40c82c8
    size=22986874
    address="https://github.com/astral-sh/python-build-standalone/releases/download/$build/cpython-$version%2B$build-aarch64-apple-darwin-install_only_stripped.tar.gz"
    place=$HOME/.goblins-python
    if [[ -L $place || (-e $place && ! -f $place/goblins-python.txt) ]]; then
        stop "$place is not from Goblins - rename it and run the command again"
    fi
    python=$place/bin/python3
    installed=$(cat "$place/goblins-python.txt" 2>/dev/null || true)
    if [[ $installed != "$version $checksum" ]] || ! "$python" -I -B -c pass 2>/dev/null; then
        temporary=$(mktemp -d "${TMPDIR:-/tmp}/goblins-python.XXXXXX")
        trap 'rm -rf "$temporary"' EXIT
        # Without this, the bash of a Mac skips the line above after Ctrl+C.
        trap 'exit 130' INT
        echo "Downloading Python $version for Goblins (23 MB) into a temporary folder."
        code=0
        # Skip the personal curl settings because they can turn off certificate checks.
        status=$(curl -q -fsL --proto '=https' --proto-redir '=https' \
            --connect-timeout 30 --speed-limit 1 --speed-time 30 --max-filesize "$size" \
            --write-out '%{http_code}' --output "$temporary/python.tar.gz" "$address") || code=$?
        if [[ $status != [45]* ]]; then
            case $code in
                0) ;;
                5 | 6 | 7 | 18 | 28 | 52 | 55 | 56)
                    stop 'The connection to GitHub failed - check your internet connection and run the command again' ;;
                35 | 51 | 60 | 77)
                    stop 'The secure connection to GitHub failed - check the date and time on this computer or try another network, then run the command again' ;;
            esac
        fi
        if [[ $code != 0 || $status != 200 ]]; then
            stop 'Python download failed - wait a few minutes and run the command again'
        fi
        found=$(shasum -a 256 <"$temporary/python.tar.gz" 2>/dev/null \
            || openssl dgst -sha256 -r <"$temporary/python.tar.gz" 2>/dev/null || true)
        if [[ ${found%% *} != "$checksum" ]]; then
            stop 'Python SHA-256 verification failed - run the command again'
        fi
        if ! tar -xzf "$temporary/python.tar.gz" -C "$temporary" 2>/dev/null \
            || ! echo "$version $checksum" 2>/dev/null >"$temporary/python/goblins-python.txt"; then
            stop 'Cannot unpack Python - check disk space and retry'
        fi
        python=$temporary/python/bin/python3
        if ! "$python" -I -B -c pass 2>/dev/null; then
            stop "Python $version does not start on this Mac - it needs macOS 11 or newer"
        fi
    fi
else
    for python in python3 python; do
        # Without Apple's tools this one only opens a window that offers them.
        if [[ $system == Darwin && $(command -v "$python") == /usr/bin/python3 ]] \
            && ! xcode-select -p >/dev/null 2>&1; then
            python=''
            continue
        fi
        if command -v "$python" >/dev/null && "$python" -I -B -c 'import sys; sys.exit(sys.version_info < (3, 10))' 2>/dev/null; then
            break
        fi
        python=''
    done
fi
if [[ -z $python ]]; then
    echo 'Install Python 3.10+ from https://www.python.org/downloads/ and reopen your terminal.' >&2
    exit 1
fi

program=$(cat <<'PY'
import hashlib
import io
import subprocess
import sys
import tempfile
from pathlib import Path
from zipfile import BadZipFile, ZipFile, ZIP_STORED

release = 'goblins-0.10.0'
url = 'https://github.com/fpresta0607/goblins-t3/releases/download/v0.10.0/' + release + '.zip'
# SHA-256 of the sorted, NUL-separated ZIP member names, including the release folder.
layout = '007179dbb1248210cb70105cf740eef4dde2b93ac3ce33db1c5acdc7c4f73ff9'

offline = 'The connection to GitHub failed - check your internet connection and run the command again (Nothing installed).'
insecure = 'The secure connection to GitHub failed - check the date and time on this computer or try another network, then run the command again (Nothing installed).'
missing = 'This Goblins release was not found on GitHub - copy the current command from https://github.com/fpresta0607/goblins-t3 (Nothing installed).'
failed = 'Goblins download failed - wait a few minutes and run the command again (Nothing installed).'
oversized = 'Unexpected release size - get a fresh copy from GitHub (Nothing installed).'

# Only this download step differs between install.sh and install.ps1.
def download(address, limit):
    # Python from python.org has no certificates on a new Mac, but curl does.
    # Skip the personal curl settings because they can turn off certificate checks.
    command = [
        'curl', '-q', '-fsL', '--proto', '=https', '--proto-redir', '=https',
        '--connect-timeout', '30', '--speed-limit', '1', '--speed-time', '30',
        '--write-out', '%{http_code}', address,
    ]
    try:
        with subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE) as curl:
            # curl adds the three-digit HTTP status after the content.
            output = curl.stdout.read(limit + 4)
            if len(output) > limit + 3:
                curl.kill()
                sys.exit(oversized)
    except OSError:
        sys.exit('Goblins needs curl to download - install curl and run the command again (Nothing installed).')
    data, status = output[:-3], output[-3:]
    if status >= b'400':
        sys.exit(missing if status == b'404' else failed)
    # No proxy, host or connection, a partial file, a timeout, or no reply, sending or receiving.
    if curl.returncode in (5, 6, 7, 18, 28, 52, 55, 56):
        sys.exit(offline)
    # A failed handshake, an untrusted certificate (51 before curl 7.62) or no certificate file.
    if curl.returncode in (35, 51, 60, 77):
        sys.exit(insecure)
    if curl.returncode or status != b'200':
        sys.exit(failed)
    return data

# Every step below is identical in install.sh and install.ps1.
try:
    checksum = download(url + '.sha256', 256)
    data = download(url, 64 * 1024 * 1024)
except KeyboardInterrupt:
    sys.exit('Goblins download stopped - run the command again when you are ready (Nothing installed).')
if checksum != f'{hashlib.sha256(data).hexdigest()}  {release}.zip\n'.encode():
    sys.exit('Goblins SHA-256 verification failed - get a fresh copy from GitHub (Nothing installed).')
with tempfile.TemporaryDirectory() as folder:
    try:
        with ZipFile(io.BytesIO(data)) as archive:
            names = sorted(entry.orig_filename.encode() for entry in archive.infolist())
            if hashlib.sha256(b'\0'.join(names)).hexdigest() != layout or any(
                entry.orig_filename != entry.filename
                or entry.external_attr >> 16 != 0o100644 or entry.compress_type != ZIP_STORED
                for entry in archive.infolist()
            ):
                sys.exit('Unexpected Goblins ZIP layout - get a fresh copy from GitHub (Nothing installed).')
            archive.extractall(folder)
    except (BadZipFile, OSError, ValueError):
        sys.exit('Cannot extract Goblins - check disk space and retry (Nothing installed).')
    args = ['install', '--preview'] if sys.argv[1] == 'preview' else [sys.argv[1]]
    result = subprocess.run(
        [sys.executable, '-I', '-B', 'install.py', *args, *sys.argv[2:]],
        cwd=Path(folder) / release, check=False,
    )
    sys.exit(result.returncode)
PY
)
if [[ -z $temporary ]]; then exec "$python" -I -B -c "$program" "$@"; fi
# Stay until the end, because the Python that runs lies in the temporary folder.
"$python" -I -B -c "$program" "$@"
# Without this, bash would go on reading commands from the terminal.
exit
}