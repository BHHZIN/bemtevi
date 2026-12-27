# Builds the native Rust core and copies it into the Python package (src/bemtevi/resources/bin).
# Requires Rust (rustup) + MSVC build tools (Visual Studio Build Tools or Visual Studio).
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$crate = Join-Path $root "native\bemtevi-core"
$dest = Join-Path $root "src\bemtevi\resources\bin"
New-Item -ItemType Directory -Force -Path $dest | Out-Null

# Use Cargo's unit separator so a Windows profile or checkout may contain spaces.
# Rust embeds dependency paths in panic locations even in stripped binaries.
$previousFlags = $env:CARGO_ENCODED_RUSTFLAGS
$separator = [char]31
$flags = @()
if ($previousFlags) {
    $flags += $previousFlags -split $separator
} elseif ($env:RUSTFLAGS) {
    $flags += $env:RUSTFLAGS -split ' ' | Where-Object { $_ }
}
$cargoHome = if ($env:CARGO_HOME) { $env:CARGO_HOME } else { Join-Path $HOME ".cargo" }
$flags += "--remap-path-prefix=$HOME=/profile"
$flags += "--remap-path-prefix=$cargoHome=/cargo"
$flags += "--remap-path-prefix=$root=/bemtevi"
Push-Location $crate
try {
    $env:CARGO_ENCODED_RUSTFLAGS = $flags -join $separator
    cargo build --release --locked --bin bemtevi-core
    if ($LASTEXITCODE -ne 0) { throw "cargo build falhou" }
    cargo test --release --locked
    if ($LASTEXITCODE -ne 0) { throw "cargo test falhou" }
} finally {
    $env:CARGO_ENCODED_RUSTFLAGS = $previousFlags
    Pop-Location
}

$exe = Join-Path $crate "target\release\bemtevi-core.exe"
$target = Join-Path $dest "bemtevi-core.exe"
$binary = [System.Text.Encoding]::UTF8.GetString([System.IO.File]::ReadAllBytes($exe))
foreach ($prefix in @($HOME, $cargoHome, $root)) {
    if ($binary.IndexOf($prefix, [StringComparison]::OrdinalIgnoreCase) -ge 0) {
        throw "A local path is still embedded in the native executable."
    }
}
Copy-Item -Force $exe $target
$size = (Get-Item $target).Length
$hash = (Get-FileHash $target -Algorithm SHA256).Hash.ToLower()
Write-Host "OK: $target ($size bytes) sha256=$hash"
& $target version
