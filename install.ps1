& {
# Keep the closing brace as the last byte. The whole download must parse before execution.
$actions = Get-Variable -Name args -Scope 1 -ValueOnly
$GoblinsAction = if ($actions.Count) { $actions[0] } else { 'install' }
if ($actions.Count -gt 1 -or $GoblinsAction -cnotin 'install', 'update') {
    throw 'Usage: install.ps1 install|update'
}

$python = $null
# Stay on PATH even when a launcher is missing. PowerShell can otherwise
# search registered applications and modules outside the selected environment.
foreach ($candidate in 'python', 'py', 'python3') {
    $command = $null
    foreach ($entry in $env:PATH.Split(';')) {
        $folder = $entry.Trim('"')
        if (-not [IO.Path]::IsPathRooted($folder)) { continue }
        foreach ($suffix in '.exe', '.bat', '.cmd') {
            $file = [IO.Path]::Combine($folder, $candidate + $suffix)
            if ([IO.File]::Exists($file)) {
                $command = $file
                break
            }
        }
        if ($command) { break }
    }
    if (-not $command) { continue }
    $options = @()
    if ($candidate -eq 'py') { $options = @('-3') }
    # A batch shim can truncate multiline arguments. Resolve the real executable
    # in one line and keep non-ASCII paths intact across PowerShell versions.
    $encodedPath = $null
    try {
        $encodedPath = & $command @options -I -B -c 'import base64, sys; sys.version_info >= (3, 10) and print(base64.b64encode(sys.executable.encode()).decode())' 2>$null
    } catch [System.Management.Automation.RemoteException], [System.Management.Automation.ApplicationFailedException] {
        continue
    }
    if ($LASTEXITCODE -ne 0 -or $encodedPath -isnot [string] -or -not $encodedPath) { continue }
    try {
        $path = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($encodedPath))
    } catch [FormatException] {
        continue
    }
    if ([IO.Path]::IsPathRooted($path) -and [IO.File]::Exists($path)) {
        $python = $path
        break
    }
}
if (-not $python) {
    throw 'Python 3.10+ is required. Install it from https://www.python.org/downloads/ and reopen your terminal.'
}

$program = @'
import hashlib
import io
import subprocess
import sys
import tempfile
from http.client import HTTPException
from pathlib import Path
from urllib.request import urlopen
from zipfile import BadZipFile, ZipFile, ZIP_STORED

release = 'goblins-0.2.0-dev'
url = 'https://github.com/fpresta0607/goblins-t3/releases/download/v0.2.0-dev/' + release + '.zip'
# SHA-256 of the sorted, NUL-separated ZIP member names, including the release folder.
layout = '03ff6b11149da525ac148199c9bd453dce84f5f3d0769c34295aac4e33032343'

def download(address, limit):
    try:
        with urlopen(address, timeout=30) as response:
            data = response.read(limit + 1)
    except (HTTPException, OSError) as error:
        sys.exit(f'Goblins download failed. Nothing installed ({type(error).__name__}). Check the release and connection.')
    if len(data) > limit:
        sys.exit('Unexpected release size.')
    return data

print(f'Downloading {release} from GitHub...', flush=True)
checksum = download(url + '.sha256', 256).strip()
data = download(url, 64 * 1024 * 1024)
if checksum != f'{hashlib.sha256(data).hexdigest()}  {release}.zip'.encode():
    sys.exit('Goblins SHA-256 verification failed. Nothing installed.')
with tempfile.TemporaryDirectory() as folder:
    try:
        with ZipFile(io.BytesIO(data)) as archive:
            names = sorted(entry.orig_filename.encode() for entry in archive.infolist())
            if hashlib.sha256(b'\0'.join(names)).hexdigest() != layout or any(
                entry.orig_filename != entry.filename
                or entry.external_attr >> 16 != 0o100644 or entry.compress_type != ZIP_STORED
                for entry in archive.infolist()
            ):
                sys.exit('Unexpected Goblins ZIP layout. Nothing installed.')
            archive.extractall(folder)
    except (BadZipFile, OSError, ValueError) as error:
        sys.exit(f'Nothing installed. Cannot extract Goblins ({type(error).__name__}).')
    print('Verified SHA-256 and release layout.', flush=True)
    result = subprocess.run(
        [sys.executable, '-I', '-B', 'install.py', sys.argv[1]],
        cwd=Path(folder) / release, check=False,
    )
    sys.exit(result.returncode)
'@
& $python -I -B -c $program $GoblinsAction
if ($LASTEXITCODE -ne 0) {
    throw 'Goblins setup stopped. Review the message above.'
}
}