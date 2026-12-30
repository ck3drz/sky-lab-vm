param(
    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]]$CliArgs
)

$ErrorActionPreference = "Stop"

try {
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
} catch {
}

$RepoRoot = Split-Path -Parent $PSScriptRoot
$InstallRoot = Join-Path $env:LOCALAPPDATA "sky-lab-vm"
$ToolsDir = Join-Path $InstallRoot "tools"
$CacheDir = Join-Path $InstallRoot "cache"
$ScriptsDir = Join-Path $InstallRoot "scripts"
$PythonDir = Join-Path $ToolsDir "python"
$OpenSshDir = Join-Path $ToolsDir "openssh"
$QemuDir = Join-Path $ToolsDir "qemu"
$PythonExe = Join-Path $PythonDir "python.exe"

$PythonZipUrl = "https://www.python.org/ftp/python/3.12.10/python-3.12.10-embed-amd64.zip"
$OpenSshZipUrl = "https://github.com/PowerShell/Win32-OpenSSH/releases/download/10.4.0.0p1-Preview/OpenSSH-Win64.zip"
$QemuZipUrl = "https://github.com/ck3drz/sky-lab-vm/releases/download/qemu-20261218/qemu-win64-portable.zip"
$QemuZipSha256 = "90ae04e79de30cf6d3237bc019298a5a4fe0d8876c879f722f35631f1eb7624f"
$QemuInstallerUrl = "https://qemu.weilnetz.de/w64/qemu-w64-setup-20261218.exe"

function Download-File {
    param(
        [Parameter(Mandatory = $true)][string]$Url,
        [Parameter(Mandatory = $true)][string]$Dest,
        [Parameter(Mandatory = $true)][string]$Label
    )
    if (Test-Path -LiteralPath $Dest) {
        return
    }
    New-Item -ItemType Directory -Force -Path (Split-Path -Parent $Dest) | Out-Null
    $part = "$Dest.part"
    Write-Host "[sky-lab] Downloading $Label ..."
    $curl = Get-Command curl.exe -ErrorAction SilentlyContinue
    if ($curl) {
        & curl.exe -L --fail --retry 3 --progress-bar -o $part $Url
        if ($LASTEXITCODE -ne 0) {
            Remove-Item -LiteralPath $part -ErrorAction SilentlyContinue
            throw "Failed to download $Label ($Url)"
        }
    } else {
        try {
            Invoke-WebRequest -UseBasicParsing -Uri $Url -OutFile $part
        } catch {
            Remove-Item -LiteralPath $part -ErrorAction SilentlyContinue
            throw "Failed to download $Label ($Url): $($_.Exception.Message)"
        }
    }
    Move-Item -LiteralPath $part -Destination $Dest -Force
}

function Expand-ZipTo {
    param(
        [Parameter(Mandatory = $true)][string]$Zip,
        [Parameter(Mandatory = $true)][string]$Dest
    )
    New-Item -ItemType Directory -Force -Path $Dest | Out-Null
    Expand-Archive -LiteralPath $Zip -DestinationPath $Dest -Force
}

function Find-OpenSshDir {
    $dirs = @()
    $cmd = Get-Command ssh.exe -ErrorAction SilentlyContinue
    if ($cmd) {
        $dirs += (Split-Path -Parent $cmd.Source)
    }
    if ($env:SystemRoot) {
        $dirs += (Join-Path $env:SystemRoot "System32\OpenSSH")
    }
    $dirs += $OpenSshDir
    if (Test-Path -LiteralPath $OpenSshDir) {
        $found = Get-ChildItem -LiteralPath $OpenSshDir -Recurse -Filter ssh.exe -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($found) {
            $dirs += $found.DirectoryName
        }
    }
    foreach ($dir in $dirs) {
        if (-not $dir) { continue }
        $ssh = Join-Path $dir "ssh.exe"
        $keygen = Join-Path $dir "ssh-keygen.exe"
        if ((Test-Path -LiteralPath $ssh) -and (Test-Path -LiteralPath $keygen)) {
            return $dir
        }
    }
    return $null
}

function Find-QemuDir {
    $dirs = @()
    $cmd = Get-Command qemu-system-x86_64.exe -ErrorAction SilentlyContinue
    if ($cmd) {
        $dirs += (Split-Path -Parent $cmd.Source)
    }
    $dirs += $QemuDir
    if ($env:ProgramFiles) {
        $dirs += (Join-Path $env:ProgramFiles "qemu")
    }
    if (${env:ProgramFiles(x86)}) {
        $dirs += (Join-Path ${env:ProgramFiles(x86)} "qemu")
    }
    if ($env:LOCALAPPDATA) {
        $dirs += (Join-Path $env:LOCALAPPDATA "Programs\qemu")
    }
    $dirs += (Join-Path $env:USERPROFILE "scoop\apps\qemu\current")
    foreach ($dir in $dirs) {
        if (-not $dir) { continue }
        $exe = Join-Path $dir "qemu-system-x86_64.exe"
        $img = Join-Path $dir "qemu-img.exe"
        if ((Test-Path -LiteralPath $exe) -and (Test-Path -LiteralPath $img)) {
            return $dir
        }
    }
    return $null
}

Write-Host "[sky-lab] Preparing portable tools in $InstallRoot"

if (-not (Test-Path -LiteralPath $PythonExe)) {
    $pyZip = Join-Path $CacheDir "python-3.12.10-embed-amd64.zip"
    Download-File -Url $PythonZipUrl -Dest $pyZip -Label "portable Python 3.12 (11 MB)"
    if (Test-Path -LiteralPath $PythonDir) {
        Remove-Item -LiteralPath $PythonDir -Recurse -Force
    }
    Expand-ZipTo -Zip $pyZip -Dest $PythonDir
}
if (-not (Test-Path -LiteralPath $PythonExe)) {
    throw "Portable Python was not extracted to $PythonExe"
}
& $PythonExe -c "import ssl, ctypes, http.server, urllib.request" 2>$null
if ($LASTEXITCODE -ne 0) {
    throw "Portable Python cannot import required modules"
}

$sshDir = Find-OpenSshDir
if (-not $sshDir) {
    Write-Host "[sky-lab] OpenSSH Client not found; downloading portable OpenSSH ..."
    $sshZip = Join-Path $CacheDir "OpenSSH-Win64.zip"
    Download-File -Url $OpenSshZipUrl -Dest $sshZip -Label "portable OpenSSH"
    $tmp = Join-Path $CacheDir "openssh-extract"
    if (Test-Path -LiteralPath $tmp) {
        Remove-Item -LiteralPath $tmp -Recurse -Force
    }
    Expand-ZipTo -Zip $sshZip -Dest $tmp
    $foundSsh = Get-ChildItem -LiteralPath $tmp -Recurse -Filter ssh.exe -ErrorAction SilentlyContinue | Select-Object -First 1
    if (-not $foundSsh) {
        throw "Portable OpenSSH archive did not contain ssh.exe"
    }
    if (Test-Path -LiteralPath $OpenSshDir) {
        Remove-Item -LiteralPath $OpenSshDir -Recurse -Force
    }
    New-Item -ItemType Directory -Force -Path $OpenSshDir | Out-Null
    Copy-Item -Path (Join-Path $foundSsh.DirectoryName "*") -Destination $OpenSshDir -Recurse -Force
    Remove-Item -LiteralPath $tmp -Recurse -Force -ErrorAction SilentlyContinue
    $sshDir = $OpenSshDir
}
if (-not (Test-Path -LiteralPath (Join-Path $sshDir "ssh.exe"))) {
    throw "ssh.exe not found in $sshDir"
}

$qemuDirFound = Find-QemuDir
if (-not $qemuDirFound) {
    $qemuZip = Join-Path $CacheDir "qemu-win64-portable.zip"
    try {
        Download-File -Url $QemuZipUrl -Dest $qemuZip -Label "portable QEMU for Windows (~66 MB)"
        if ($QemuZipSha256) {
            $actual = (Get-FileHash -LiteralPath $qemuZip -Algorithm SHA256).Hash.ToLower()
            if ($actual -ne $QemuZipSha256.ToLower()) {
                Remove-Item -LiteralPath $qemuZip -Force -ErrorAction SilentlyContinue
                throw "QEMU archive checksum mismatch: $actual"
            }
        }
        if (Test-Path -LiteralPath $QemuDir) {
            Remove-Item -LiteralPath $QemuDir -Recurse -Force
        }
        Expand-ZipTo -Zip $qemuZip -Dest $QemuDir
        if (-not (Test-Path -LiteralPath (Join-Path $QemuDir "qemu-system-x86_64.exe"))) {
            throw "QEMU portable archive did not contain qemu-system-x86_64.exe"
        }
        $qemuDirFound = $QemuDir
    } catch {
        Write-Host "[sky-lab] Portable QEMU download failed: $($_.Exception.Message)"
        Write-Host "[sky-lab] Falling back to the official QEMU installer (requires administrator/UAC) ..."
        $installer = Join-Path $CacheDir "qemu-w64-setup-20261218.exe"
        Download-File -Url $QemuInstallerUrl -Dest $installer -Label "QEMU installer (~190 MB)"
        Start-Process -FilePath $installer -ArgumentList "/S" -Verb RunAs -Wait
        $qemuDirFound = Find-QemuDir
        if (-not $qemuDirFound) {
            throw "QEMU was not found after installation. Install QEMU manually or set QEMU_BIN."
        }
    }
}

$env:SKY_LAB_TOOLS = $ToolsDir
$env:PYTHONUTF8 = "1"
$env:PATH = "$PythonDir;$sshDir;$qemuDirFound;$env:PATH"
$env:QEMU_BIN = Join-Path $qemuDirFound "qemu-system-x86_64.exe"
$env:QEMU_IMG = Join-Path $qemuDirFound "qemu-img.exe"
$env:SKY_LAB_SSH = Join-Path $sshDir "ssh.exe"
$env:SKY_LAB_SSH_KEYGEN = Join-Path $sshDir "ssh-keygen.exe"

New-Item -ItemType Directory -Force -Path $ScriptsDir | Out-Null
Copy-Item -LiteralPath (Join-Path $RepoRoot "scripts\vm_use.py") -Destination (Join-Path $ScriptsDir "vm_use.py") -Force
Copy-Item -LiteralPath (Join-Path $RepoRoot "scripts\install.py") -Destination (Join-Path $ScriptsDir "install.py") -Force
$skillRoot = Join-Path (Join-Path $InstallRoot "skills") "vm-use"
New-Item -ItemType Directory -Force -Path $skillRoot | Out-Null
Copy-Item -LiteralPath (Join-Path $RepoRoot "skills\vm-use\SKILL.md") -Destination (Join-Path $skillRoot "SKILL.md") -Force

$launcher = @"
@echo off
setlocal
set "SKY_LAB_TOOLS=$ToolsDir"
set "QEMU_BIN=$($env:QEMU_BIN)"
set "QEMU_IMG=$($env:QEMU_IMG)"
set "SKY_LAB_SSH=$($env:SKY_LAB_SSH)"
set "SKY_LAB_SSH_KEYGEN=$($env:SKY_LAB_SSH_KEYGEN)"
set "PATH=$PythonDir;$sshDir;$qemuDirFound;%PATH%"
"$PythonExe" "$ScriptsDir\vm_use.py" %*
"@
Set-Content -LiteralPath (Join-Path $InstallRoot "sky-lab.cmd") -Value $launcher -Encoding ASCII

$vmScript = Join-Path $ScriptsDir "vm_use.py"
$installScript = Join-Path $ScriptsDir "install.py"

if (@($CliArgs).Count -eq 0) {
    Write-Host "[sky-lab] First run: installing the VM (this may take a few minutes) ..."
    & $PythonExe $vmScript setup
    if ($LASTEXITCODE -ne 0) {
        throw "VM setup failed with exit code $LASTEXITCODE"
    }
    & $PythonExe $installScript
    if ($LASTEXITCODE -ne 0) {
        throw "Skill installation failed with exit code $LASTEXITCODE"
    }
    Write-Host ""
    Write-Host "[sky-lab] Done. VM and skill are ready."
    Write-Host "Use: $(Join-Path $InstallRoot 'sky-lab.cmd') status"
    Write-Host "Restart Multitool to load the vm-use skill."
    exit 0
}

& $PythonExe $vmScript @CliArgs
exit $LASTEXITCODE
