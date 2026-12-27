# Builds the native Rust core and copies it into the Python package (src/bemtevi/resources/bin).
# Requires Rust (rustup) + MSVC build tools (Visual Studio Build Tools or Visual Studio).
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$crate = Join-Path $root "native\bemtevi-core"
$dest = Join-Path $root "src\bemtevi\resources\bin"
New-Item -ItemType Directory -Force -Path $dest | Out-Null

Push-Location $crate
try {
    cargo build --release --locked --bin bemtevi-core
    if ($LASTEXITCODE -ne 0) { throw "cargo build falhou" }
    cargo test --release --locked
    if ($LASTEXITCODE -ne 0) { throw "cargo test falhou" }
} finally {
    Pop-Location
}

$exe = Join-Path $crate "target\release\bemtevi-core.exe"
$target = Join-Path $dest "bemtevi-core.exe"
Copy-Item -Force $exe $target
$size = (Get-Item $target).Length
$hash = (Get-FileHash $target -Algorithm SHA256).Hash.ToLower()
Write-Host "OK: $target ($size bytes) sha256=$hash"
& $target version
