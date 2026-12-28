& {
# Keep the closing brace as the last byte. The whole download must parse before execution.
function Stop-GoblinsInstall($exitCode) {
    $global:LASTEXITCODE = $exitCode
    # Fail the calling pipeline without closing the terminal or printing a second error.
    throw [System.Management.Automation.PipelineStoppedException]::new()
}

$actions = Get-Variable -Name args -Scope 1 -ValueOnly
$GoblinsAction = if ($actions.Count) { $actions[0] } else { 'install' }
$GoblinsOptions = @()
if ($actions.Count -gt 1) { $GoblinsOptions = @($actions[1..($actions.Count - 1)]) }
if ($GoblinsAction -cnotin 'install', 'update', 'preview' -or ($GoblinsOptions.Count -and (
    $GoblinsOptions.Count -ne 2 -or $GoblinsOptions[0] -cne '--with' -or $GoblinsOptions[1] -cne 'goblins-design'))) {
    [Console]::Error.WriteLine('Use install.ps1 with install, update or preview, optionally followed by --with goblins-design.')
    Stop-GoblinsInstall 2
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
    [Console]::Error.WriteLine('Install Python 3.10+ from https://www.python.org/downloads/ and reopen your terminal.')
    Stop-GoblinsInstall 1
}

$program = @'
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
from http.client import HTTPException
from ssl import SSLError
from urllib.error import HTTPError
from urllib.request import urlopen

def download(address, limit):
    try:
        with urlopen(address, timeout=30) as response:
            if getattr(response, 'status', None) == 206:
                raise HTTPException('Partial content')
            data = response.read(limit + 1)
            if len(data) > limit:
                sys.exit(oversized)
            length = getattr(response, 'headers', {}).get('Content-Length')
            if length is not None and len(data) != int(length):
                sys.exit(offline)
    except HTTPError as error:
        error.close()
        sys.exit(missing if error.code == 404 else failed)
    except OSError as error:
        is_insecure = isinstance(error, SSLError) or isinstance(getattr(error, 'reason', None), SSLError)
        sys.exit(insecure if is_insecure else offline)
    except (HTTPException, ValueError):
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
'@
& $python -I -B -c $program $GoblinsAction @GoblinsOptions
if ($LASTEXITCODE -ne 0) { Stop-GoblinsInstall $LASTEXITCODE }
}