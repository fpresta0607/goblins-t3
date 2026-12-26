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
for python in python3 python; do
    if command -v "$python" >/dev/null && "$python" -I -B -c 'import sys; sys.exit(sys.version_info < (3, 10))' 2>/dev/null; then
        break
    fi
    python=''
done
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

release = 'goblins-0.8.0'
url = 'https://github.com/fpresta0607/goblins-t3/releases/download/v0.8.0/' + release + '.zip'
# SHA-256 of the sorted, NUL-separated ZIP member names, including the release folder.
layout = '73f30398e0ab9c4a2fd5678e350ac3a426c14c4b7f7298a29da9bf7f6b8d7d8f'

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
exec "$python" -I -B -c "$program" "$@"
}