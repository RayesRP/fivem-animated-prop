param(
    [switch]$Force,
    [string[]]$Targets
)

$ErrorActionPreference = 'Stop'
$src = $PSScriptRoot

if (-not $Targets -or $Targets.Count -eq 0) {
    $Targets = @(
        (Join-Path $HOME '.agents\skills\fivem-animated-prop'),
        (Join-Path $HOME '.claude\skills\fivem-animated-prop'),
        (Join-Path $HOME '.codex\skills\fivem-animated-prop')
    )
}

foreach ($target in $Targets) {
    $resolved = $target
    try { $resolved = (Resolve-Path -LiteralPath $target -ErrorAction Stop).Path } catch { }

    if ($resolved -eq (Resolve-Path -LiteralPath $src).Path) {
        Write-Output "skip (this is the source): $target"
        continue
    }

    if (Test-Path -LiteralPath $target) {
        if (-not $Force) {
            Write-Output "skip (exists, use -Force to overwrite): $target"
            continue
        }
        if (Test-Path -LiteralPath (Join-Path $target '.cwlibs')) {
            Write-Output "keeping existing .cwlibs in $target"
        }
        Get-ChildItem -LiteralPath $target -Force |
            Where-Object { $_.Name -notin @('.cwlibs') } |
            ForEach-Object { Remove-Item -LiteralPath $_.FullName -Recurse -Force }
    }

    New-Item -ItemType Directory -Force -Path $target | Out-Null

    Get-ChildItem -LiteralPath $src -Force |
        Where-Object { $_.Name -notin @('.git', '.github', 'install.ps1', 'install.sh') } |
        Where-Object { -not ($_.Name -eq '.cwlibs' -and (Test-Path -LiteralPath (Join-Path $target '.cwlibs'))) } |
        ForEach-Object { Copy-Item -LiteralPath $_.FullName -Destination $target -Recurse -Force }

    Write-Output "installed: $target"
}

Write-Output ''
Write-Output 'Codex has no skill loader. If ~/.codex/AGENTS.md does not already reference the skill, add:'
Write-Output '  When a task involves a FiveM or GTA V prop, Sollumz, YDR/YTYP/YCD or .blend files, read ~/.codex/skills/fivem-animated-prop/SKILL.md before acting.'
