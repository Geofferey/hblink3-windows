<#
.SYNOPSIS
    Set up and launch the HBlink3 server on Windows.

.DESCRIPTION
    Runs bridge.py, the conference-bridge router, from the project's virtualenv.
    With -Standalone it runs hblink.py, the protocol core, which needs no rules
    file.

    The virtualenv is managed for you. On the first run the script creates venv\
    with Python 3.12 or newer and installs requirements.txt. On later runs it
    reinstalls the requirements only when requirements.txt has changed, e.g.
    after a git pull.

    Relative -Config and -Rules paths are resolved from the current directory.
    When they are omitted, hblink.cfg and rules.py in the HBlink3 directory are
    used.

    Press Ctrl+C to stop. HBlink3 de-registers from every system before exiting.
    The script exits with HBlink3's own exit code.

.PARAMETER Config
    Configuration file. Default: hblink.cfg in the HBlink3 directory.

.PARAMETER Rules
    Rules file for bridge.py. Default: rules.py in the HBlink3 directory.
    Not used with -Standalone.

.PARAMETER LogLevel
    Overrides LOG_LEVEL from the configuration file.

.PARAMETER Standalone
    Run hblink.py instead of bridge.py.

.PARAMETER SetupOnly
    Create or update the virtualenv, then exit without starting HBlink3.

.PARAMETER Python
    Python used to create the virtualenv. Default: the newest Python 3.12+ found
    through the py launcher, or python on the PATH.

.EXAMPLE
    .\hblink.ps1

.EXAMPLE
    .\hblink.ps1 -Config C:\hblink3\site.cfg -Rules C:\hblink3\site_rules.py -LogLevel INFO

.EXAMPLE
    .\hblink.ps1 -Standalone

.EXAMPLE
    .\hblink.ps1 -SetupOnly

.NOTES
    If PowerShell refuses to run scripts on this machine, launch it with:
        powershell -ExecutionPolicy Bypass -File .\hblink.ps1
#>
[CmdletBinding()]
param(
    [string]$Config,
    [string]$Rules,
    [ValidateSet('DEBUG', 'INFO', 'WARNING', 'ERROR', 'CRITICAL')]
    [string]$LogLevel,
    [switch]$Standalone,
    [switch]$SetupOnly,
    [string]$Python
)

$ErrorActionPreference = 'Stop'
$Root = $PSScriptRoot
$Venv = Join-Path $Root 'venv'
$VenvPython = Join-Path $Venv 'Scripts\python.exe'
$Requirements = Join-Path $Root 'requirements.txt'
# Hash of the requirements.txt last installed into the venv.
$Stamp = Join-Path $Venv 'hblink-requirements.sha256'
$MinVersion = [version]'3.12'

function Stop-Launch([string]$Message) {
    Write-Host "hblink.ps1: $Message" -ForegroundColor Red
    exit 1
}

# The version of a Python interpreter (command plus any leading arguments, such
# as py -3.13), or $null if it can't be run. This also screens out the Microsoft
# Store "python" alias, which prints nothing useful.
function Get-PythonVersion([string[]]$Command) {
    $exe = $Command[0]
    $pre = @($Command | Select-Object -Skip 1)
    try {
        # No quotes inside the snippet: Windows PowerShell 5.1 strips embedded
        # double quotes from native arguments. chr(46) is '.'.
        $out = & $exe @pre -c 'import sys; print(sys.version_info.major, sys.version_info.minor, sep=chr(46))' 2>$null
    } catch {
        return $null
    }
    if ($LASTEXITCODE -ne 0 -or -not ($out -match '^\d+\.\d+$')) {
        return $null
    }
    return [version]$out
}

# A Python 3.12+ to build the venv with: -Python if given, else the newest one
# the py launcher knows about, else python on the PATH.
function Find-BasePython {
    if ($Python) {
        $v = Get-PythonVersion @($Python)
        if (-not $v) { Stop-Launch "can't run the Python given with -Python: $Python" }
        if ($v -lt $MinVersion) { Stop-Launch "-Python is Python $v; HBlink3 on Windows needs $MinVersion or newer." }
        return , @($Python)
    }
    $candidates = @()
    if (Get-Command py -ErrorAction SilentlyContinue) {
        # 'py --list' prints lines such as " -V:3.14 *  Python 3.14.2" or " -3.13-64 *".
        foreach ($line in (& py --list 2>$null)) {
            if ($line -match '^\s*-(?:V:)?(\d+\.\d+)(-64|-32)?\b') {
                $candidates += , @('py', "-$($Matches[1])$($Matches[2])")
            }
        }
        $candidates += , @('py', '-3')
    }
    $candidates += , @('python')
    $best = $null
    $bestVersion = $null
    foreach ($c in $candidates) {
        $v = Get-PythonVersion $c
        if ($v -and $v -ge $MinVersion -and (-not $bestVersion -or $v -gt $bestVersion)) {
            $best = $c
            $bestVersion = $v
        }
    }
    if (-not $best) {
        Stop-Launch ("no Python $MinVersion or newer found. Install it from https://www.python.org/downloads/ " +
                     "(or with 'winget install Python.Python.3.13'), then run this script again.")
    }
    Write-Host "Using Python $bestVersion ($($best -join ' '))"
    return , $best
}

# Create the venv if it's missing, and install requirements.txt into it if the
# venv has never had it or the file has changed since.
function Initialize-Venv {
    if (Test-Path -LiteralPath $VenvPython -PathType Leaf) {
        $v = Get-PythonVersion @($VenvPython)
        if (-not $v) {
            Stop-Launch ("the virtualenv at $Venv no longer runs (was its Python uninstalled?). " +
                         "Delete the venv folder and run this script again to rebuild it.")
        }
        if ($v -lt $MinVersion) {
            Stop-Launch ("the virtualenv at $Venv uses Python $v; HBlink3 on Windows needs $MinVersion or newer. " +
                         "Delete the venv folder and run this script again to rebuild it.")
        }
    } else {
        $base = Find-BasePython
        Write-Host "Creating virtualenv in $Venv ..."
        $exe = $base[0]
        $pre = @($base | Select-Object -Skip 1)
        & $exe @pre -m venv $Venv
        if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $VenvPython -PathType Leaf)) {
            Stop-Launch 'creating the virtualenv failed (see the output above).'
        }
    }

    $hash = (Get-FileHash -LiteralPath $Requirements -Algorithm SHA256).Hash
    $installed = $null
    if (Test-Path -LiteralPath $Stamp -PathType Leaf) {
        $installed = (Get-Content -LiteralPath $Stamp -Raw).Trim()
    }
    if ($installed -ne $hash) {
        Write-Host 'Installing HBlink3 requirements ...'
        & $VenvPython -m pip install --disable-pip-version-check -r $Requirements
        if ($LASTEXITCODE -ne 0) {
            Stop-Launch 'installing the requirements failed (see the output above). Fix the problem and run this script again.'
        }
        Set-Content -LiteralPath $Stamp -Value $hash -Encoding Ascii
    }
}

# Resolve a path from the caller's current directory, or fall back to a default
# file in the HBlink3 directory. Python changes to the HBlink3 directory before
# opening these files, so a relative path must be made absolute here.
function Resolve-HBFile([string]$Path, [string]$Default, [string]$Sample) {
    if ($Path) {
        $full = [System.IO.Path]::GetFullPath((Join-Path (Get-Location).ProviderPath $Path))
    } else {
        $full = Join-Path $Root $Default
    }
    if (-not (Test-Path -LiteralPath $full -PathType Leaf)) {
        $hint = ''
        if (-not $Path -and $Sample) {
            $hint = " Create it from the sample: Copy-Item $Sample $Default"
        }
        Stop-Launch "file not found: $full.$hint"
    }
    return $full
}

Initialize-Venv
if ($SetupOnly) {
    Write-Host "Virtualenv is ready: $Venv"
    exit 0
}

$pyArgs = @()
if ($Standalone) {
    $program = 'hblink.py'
    if ($Rules) {
        Stop-Launch '-Rules is not used with -Standalone (hblink.py has no rules file).'
    }
    $pyArgs += '-c', (Resolve-HBFile $Config 'hblink.cfg' 'hblink-SAMPLE.cfg')
} else {
    $program = 'bridge.py'
    $pyArgs += '-c', (Resolve-HBFile $Config 'hblink.cfg' 'hblink-SAMPLE.cfg')
    $pyArgs += '-r', (Resolve-HBFile $Rules 'rules.py' 'rules_SAMPLE.py')
}
if ($LogLevel) {
    $pyArgs += '-l', $LogLevel
}

Write-Host "Starting HBlink3 ($program). Press Ctrl+C to stop."
Push-Location $Root
try {
    & $VenvPython (Join-Path $Root $program) @pyArgs
    $code = $LASTEXITCODE
} finally {
    Pop-Location
}
exit $code
