# Freefall no WSL2/WSLg: tentativa sem sudo (2026-12-23)

> Registro histórico. As versões e condições deste documento não representam uma comparação oficial da RC12 ou da v1. [Protocolo de comparação](comparison-protocol.md).

Objetivo: rodar o Freefall Linux de verdade (executando ações) no WSL2 para comparar com o
bemtevi nas mesmas tarefas. Ambiente: Ubuntu 24.04 no WSL2, WSLg com X11 (`DISPLAY=:0`), sem sudo.

## O que funcionou

- **Firefox portátil** (`~/bench/firefox`) com libs do sistema extraídas localmente de `.deb`
  (`apt-get download` + `dpkg -x`, sem sudo): `libasound2t64`; abre no WSLg
  (`GDK_BACKEND=x11`).
- **Freefall AppImage** (`Freefall-linux-x86_64.AppImage`, 77,6 MB) extraído com
  `--appimage-extract`; o cliente Linux roda após extrair `libpipewire-0.3-0t64`.
- **Cérebro do Freefall no WSL** com o mesmo modelo do bemtevi (`deepseek-v4.1-flash-fast` via
  relay local para OpenCode Go) e `decider=local`:
  `brain listening on ws://127.0.0.1:8765/v1/session`.
- O cliente conecta no modo privado: `sharing only the windows of firefox (Private mode)`.

## O bloqueio

- Captura: `capture: no frame: NoTargetWindow` e `Task failed: no frames captured`.
- Causa investigada no código aberto do Freefall: o `Weston WM` do WSLg reparenta a janela do
  Firefox (o top-level `0x600003` vira filho de uma moldura) e **não publica**
  `_NET_CLIENT_LIST`; o cliente lista só filhas diretas da raiz. Mesmo publicando a lista à mão
  (`xprop -root -f _NET_CLIENT_LIST 32a -set _NET_CLIENT_LIST 0x600003`) e movendo a janela
  para (0,0) com `xdotool`, a captura continua recusando: em modo privado o Freefall só aceita a
  janela depois de um evento Damage de repintura completa do top-level, e o Firefox pinta no
  filho (`0x600010`), então o Damage do top-level nunca chega.
- Portal/PipeWire também não existe no WSLg; forçar X11 (`env -u WAYLAND_DISPLAY`) foi necessário
  para chegar até aqui.
- `--mode drive` (input real via XTEST) exige consentimento interativo que o cliente headless
  não tem; `--mode background` é o único modo de ação disponível.

## Comandos-chave

```bash
# brain (mesmo modelo do bemtevi), a partir de ~/bench
OPENCODE_API_KEY=... ./squashfs-root/python/bin/python3 opencode_go_relay.py 8790   # relay
./squashfs-root/AppRun brain --config /mnt/d/tmp/wsl-freefall.toml --only-named-hosted

# cliente (X11, modo privado)
env -u WAYLAND_DISPLAY DISPLAY=:0 ./squashfs-root/usr/bin/freefall-linux \
  --text "..." --mode background --private firefox --seconds 90 --yes --max-width 1280
```

## Resultado: Xvfb + AT-SPI destravaram a execução

Depois do bloqueio acima, a execução foi obtida sem sudo:

- **Xvfb :99** extraído de `.deb` (com `libfontenc1`, `libxkbfile1`, `x11-xkb-utils`) e rodado
  via `proot` mapeando o `xkbcomp` local em `/usr/bin/xkbcomp`. Sem Weston WM, a janela do
  Firefox é filha direta da raiz e a captura X11 funciona.
- **AT-SPI**: `gdbus call ... org.a11y.Bus.GetAddress` inicia o bus; Firefox com
  `GTK_MODULES=gail:atk-bridge GNOME_ACCESSIBILITY=1 NO_AT_BRIDGE=0` expõe a árvore de
  acessibilidade, e o modo `background` do Freefall aceita `press #N`/`type #N`.
- **`confirmations = false`** no TOML do brain: o cliente headless nega toda confirmação.
- Primeira rodada nas mesmas tarefas `seq/form/pick` do `reflex_bench` (1 trial cada): **3/3 sucesso**.
- Rodada cronometrada seguinte (mesmo setup): `seq` **falhou** (6 s e 1 s em duas tentativas; o modelo
  escolheu elemento sem ação ou emitiu comando de ponteiro), `form` **sucesso em 4 s**, `pick`
  **sucesso em 9 s**. Referência do bemtevi no Windows com o mesmo modelo: `seq` 37,92 s,
  `form` 21,65 s, `pick` 55,26 s (1 trial). O `seq` do Freefall é instável com o modelo pequeno;
  não é ranking (SO, navegador e harness diferentes).
  JSON bruto em `docs/benchmarks/2026-12-23-freefall-linux-execution.json`.

## Próximo caminho possível (histórico)

Rodar o Firefox num **Xvfb** (sem Weston WM e sem reparenting) extraído de `.deb` local e repetir
a captura. Se o Damage do top-level ainda não chegar, o caminho de execução no Linux fica
bloqueado no WSLg e a comparação de execução continua indisponível nesta máquina.

**Nota honesta**: nada aqui é medição de sucesso de tarefa do Freefall; foi só a tentativa de
montar o ambiente.
