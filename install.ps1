# Installs or updates Neon Ash on Windows, then starts it. In PowerShell:
#
#   irm https://raw.githubusercontent.com/dtrail/Neon-Ash/main/install.ps1 | iex
#
# Gets Python if it is missing, puts the game into your user folder (neon-ash) and an icon on the desktop.
# Your save is in neon-ash-save next to it, this script never touches it.

function Install-NeonAsh {
    $source = 'https://github.com/dtrail/Neon-Ash/archive/refs/heads/main.zip'
    $dir = Join-Path $HOME 'neon-ash'
    $new = "$dir.new"

    function Find-Python {  # -> full path of a Python 3.9 or newer; the stub of the Microsoft Store does not count
        foreach ($try in @(@('py', '-3'), @('python'), @('python3'))) {
            if (-not (Get-Command $try[0] -ErrorAction SilentlyContinue)) { continue }
            $more = @($try | Select-Object -Skip 1)
            try { $path = & $try[0] @more -c 'import sys; print(sys.executable if sys.version_info >= (3, 9) else str())' } catch { continue }
            if ($path) { return "$path".Trim() }
        }
    }

    $python = Find-Python
    if (-not $python) {
        if (-not (Get-Command winget -ErrorAction SilentlyContinue)) {
            Write-Host 'Python is missing. Install it from https://www.python.org/downloads/ (tick "Add python.exe to PATH") and start this again.'
            return
        }
        Write-Host 'Installing Python ...'
        winget install -e --id Python.Python.3.13 --scope user --accept-source-agreements --accept-package-agreements
        $env:Path = [Environment]::GetEnvironmentVariable('Path', 'Machine') + ';' + [Environment]::GetEnvironmentVariable('Path', 'User')
        $python = Find-Python
        if (-not $python) { Write-Host 'Python is installed. Please close this window, open a new one and start this again.'; return }
    }

    if ((Test-Path $dir) -and -not (Test-Path "$dir\start.py")) { Write-Host "$dir exists and is not Neon Ash. Please rename it and start this again."; return }
    Write-Host 'Downloading Neon Ash ...'
    $ProgressPreference = 'SilentlyContinue'  # the progress bar makes the download many times slower
    if (Test-Path $new) { Remove-Item $new -Recurse -Force }
    New-Item $new -ItemType Directory | Out-Null
    Invoke-WebRequest $source -OutFile "$new\game.zip" -UseBasicParsing -ErrorAction Stop
    Expand-Archive "$new\game.zip" $new -ErrorAction Stop
    $fresh = Get-ChildItem $new -Directory | Select-Object -First 1
    if (-not $fresh -or -not (Test-Path "$($fresh.FullName)\start.py")) { Write-Host 'The download is incomplete, nothing was changed.'; return }
    # which version this is, for "start.py --update"
    try { & $python -c 'import sys, zipfile; print(zipfile.ZipFile(sys.argv[1]).comment.decode())' "$new\game.zip" | Set-Content "$($fresh.FullName)\.version" -Encoding ascii } catch { }
    if (Test-Path $dir) {  # the version before stays in neon-ash.old
        & $python "$dir\start.py" --stop | Out-Null
        Start-Sleep 1
        if (Test-Path "$dir.old") { Remove-Item "$dir.old" -Recurse -Force }
        Move-Item $dir "$dir.old" -ErrorAction Stop
    }
    Move-Item $fresh.FullName $dir -ErrorAction Stop
    Remove-Item $new -Recurse -Force

    $link = (New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path ([Environment]::GetFolderPath('Desktop')) 'Neon Ash.lnk'))
    $link.TargetPath = $python
    $link.Arguments = "`"$dir\start.py`""
    $link.WorkingDirectory = $dir
    $link.Save()
    Write-Host "`nReady. Start it any time with the icon `"Neon Ash`" on your desktop."
    & $python "$dir\start.py"
}

Install-NeonAsh
