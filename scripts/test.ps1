$ErrorActionPreference = "Stop"

$repository = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$safeHome = Join-Path $env:LOCALAPPDATA "Temp\opencode\LightColorTempFixer-podman-home"
$sshDirectory = Join-Path $safeHome ".ssh"
$knownHosts = Join-Path $sshDirectory "known_hosts"

New-Item -ItemType Directory -Force -Path $sshDirectory | Out-Null
if (-not (Test-Path $knownHosts)) {
    $sourceKnownHosts = Join-Path $env:USERPROFILE ".ssh\known_hosts"
    if (Test-Path $sourceKnownHosts) {
        Get-Content $sourceKnownHosts |
            Where-Object { $_ -match '^\S+\s+(ssh-|ecdsa-|sk-)' } |
            Set-Content -Encoding ascii $knownHosts
    }
}

# Podman's Windows SSH client parses all known_hosts entries. Use a filtered copy
# so unrelated malformed user entries cannot prevent Podman from starting.
$env:HOME = $safeHome
$env:USERPROFILE = $safeHome

$volume = "${repository}:/workspace"
podman volume create --ignore light-cct-rescale-test-venv | Out-Null
podman volume create --ignore light-cct-rescale-uv-cache | Out-Null
podman run --rm `
    --volume $volume `
    --volume light-cct-rescale-test-venv:/opt/test-venv `
    --volume light-cct-rescale-uv-cache:/opt/uv-cache `
    --workdir /workspace `
    --env UV_PROJECT_ENVIRONMENT=/opt/test-venv `
    --env UV_CACHE_DIR=/opt/uv-cache `
    python:3.14.2-slim `
    sh -lc "pip install --quiet uv==0.12.23 && uv sync --locked --no-install-project && uv run pytest -q"
if ($LASTEXITCODE -ne 0) {
    exit $LASTEXITCODE
}
