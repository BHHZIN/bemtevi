# Freefall on WSL2/WSLg (December 23, 2026)

Historical experiment with Ubuntu 24.04, X11 and no sudo. Portable Firefox and extracted Freefall Linux AppImage (77.6 MB) started using locally extracted dependencies. A local relay used deepseek-v4.1-flash-fast via OpenCode Go and local decider.

Under WSLg the private capture failed with NoTargetWindow. Weston reparents the window, _NET_CLIENT_LIST was absent and the Firefox child received damage events while the parent did not. Publishing a custom root property did not resolve the capture. Portal/PipeWire was unavailable. Headless drive mode required interactive consent.

## Xvfb and AT-SPI

A locally extracted Xvfb display (:99) and AT-SPI enabled private Firefox capture and accessible press/type through Freefall's background mode. The headless brain used confirmations=false. The first round passed seq, form and pick (one each). In a later timed run seq failed twice (6 s and 1 s), form passed in 4 s and pick passed in 9 s. The earlier Bemtevi Windows observations for the same model were 37.92, 21.65 and 55.26 s respectively (one each). Platforms, browsers and harnesses differ.

[Raw results](benchmarks/2026-12-23-freefall-linux-execution.json) · [Comparison protocol](comparison-protocol.md)

For the historical setup commands and detailed diagnostics, see the [original dated laboratory notes](https://github.com/BHHZIN/bemtevi/blob/98ed33d/docs/freefall-wsl-run.md).
