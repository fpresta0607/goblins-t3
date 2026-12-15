#!/usr/bin/env bash
trap 'echo "Incomplete Goblins setup. Nothing installed." >&2' EXIT
{
set -eu
if [[ $# == 0 ]]; then set -- install; fi
if [[ $# != 1 || ($1 != install && $1 != update && $1 != preview) ]]; then
    echo 'Usage: bash install.sh install|update|preview' >&2
    exit 2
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
from http.client import HTTPException
from pathlib import Path
from urllib.request import urlopen
from zipfile import BadZipFile, ZipFile, ZIP_STORED

release = 'goblins-0.2.3'
url = 'https://github.com/fpresta0607/goblins-t3/releases/download/v0.2.3/' + release + '.zip'
# SHA-256 of the sorted, NUL-separated ZIP member names, including the release folder.
layout = '2daac19aab6718e2a1f59fdff35d2ad8ff23a352ed24efea3dd7a8eba8f376d8'

def download(address, limit):
    try:
        with urlopen(address, timeout=30) as response:
            data = response.read(limit + 1)
    except (HTTPException, OSError):
        sys.exit('Goblins download failed - check your connection and retry (Nothing installed).')
    if len(data) > limit:
        sys.exit('Unexpected release size - get a fresh copy from GitHub.')
    return data

checksum = download(url + '.sha256', 256).strip()
data = download(url, 64 * 1024 * 1024)
if checksum != f'{hashlib.sha256(data).hexdigest()}  {release}.zip'.encode():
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
        [sys.executable, '-I', '-B', 'install.py', *args],
        cwd=Path(folder) / release, check=False,
    )
    sys.exit(result.returncode)
PY
)
if [[ -t 0 || -n ${BASH_EXECUTION_STRING:-} ]]; then
    exec "$python" -I -B -c "$program" "$1"
fi
# curl owns stdin. Read choices from the user, never from the downloaded script.
exec "$python" -I -B -c "$program" "$1" </dev/tty
}
