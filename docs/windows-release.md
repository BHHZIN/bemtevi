# Install and validate Bemtevi

RC16.3 is the unsigned Windows x64 preview. [Download it from GitHub Releases](https://github.com/BHHZIN/bemtevi/releases/tag/v0.24.0rc16.post3) or follow the [source instructions](../README.md#try-it-without-an-api-key).

## Verify the download

Download the executable and SHA256SUMS.txt from the same release. Open PowerShell in the download directory.

```powershell
$file = 'bemtevi-0.24.0rc16.post3-windows-x64.exe'
$actual = (Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash
$expected = Get-Content -LiteralPath .\SHA256SUMS.txt | Where-Object {
    $_ -match ('^[a-fA-F0-9]{64}\s+\*?' + [regex]::Escape($file) + '$')
}
if (@($expected).Count -ne 1 -or ($expected -split '\s+')[0] -ne $actual) {
    throw "The file does not match the checksum manifest."
}
"SHA-256 verified"
```

The digest verifies integrity against the matching manifest. Verify the source of both files.

<a id="windows-quick-start"></a>

## Windows quick start

Run the installer. It bundles Python 3.12, Tk, Rust core 0.10.0 and audio dependencies. It installs offline per user at `%LOCALAPPDATA%\Programs\bemtevi\app` and leaves PATH unchanged. The Start menu contains shortcuts to the app, setup, history, Codex and Claude sessions. The latter two require their respective CLIs. In the setup wizard select English if the interface opens in another language, then try the keyless demo (simulated desktop). Configure only needed integrations.

Enable the Hermes native plugin from Integrations and restart Hermes. It starts a stdio MCP server. The installer prepares import caches. Hermes allows up to 90 seconds for initial negotiation. Action deadlines are separate.

```powershell
$app = "$env:LOCALAPPDATA\Programs\bemtevi\app\bemtevi.exe"
& $app --version
& $app demo
```

Local Whisper transcription requires the separate voice extra, for example `uv tool install --python 3.12 ".[voice]"` from a checkout. Close all Bemtevi processes and MCP clients before replacing or uninstalling an installation. Windows Installed apps can remove the package. Local settings, history and external profiles are preserved. Reconfigure integrations after moving the installation.

## Upgrade an existing installation

Close Bemtevi and its MCP connections. Remove the previous version from Windows Installed apps, then run the new installer. The installer refuses to overwrite an occupied folder. The uninstaller keeps settings and history outside the installation folder. Reopen your MCP client to start the new server.

## Build and verify

Use PowerShell, uv, MSVC, stable Rust and NSIS 3. The first build requires network access for dependencies and Python. The generated installer works offline.

```powershell
# Build the RC16.3 Windows package
uv sync --locked --extra dev --extra voice
.\scripts\build-native.ps1
uv run --no-sync ruff check src tests evals scripts
uv run --no-sync pytest
uv build --out-dir dist/rc16-3
uv run --no-sync python scripts/check_release.py dist/rc16-3
uv run --no-sync python scripts/build_windows.py --out dist/rc16-3 --makensis (Get-Command makensis.exe).Source
uv run --no-sync python scripts/verify_windows.py dist/rc16-3/bemtevi-0.24.0rc16.post3-windows-x64.exe --slow-start
```

The verifier uses a temporary path with spaces and accented characters. It checks MCP, refusal to overwrite an occupied installation, busy uninstall, reinstallation and preservation of unrelated files. The slow-start case delays response reads by 31 seconds with three concurrent callers. Portable mode omits registration and shortcuts. Add --hermes to check the installed plugin manifest.

## Before distribution

Check normal installation, shortcuts, settings preservation and removal in a clean Windows environment. Test on two physical monitors with differing scales and a secondary display on the left. Check focus, interrupted drags and input. Record the actual application outcome. Publish evaluations with the [protocol](comparison-protocol.md).
