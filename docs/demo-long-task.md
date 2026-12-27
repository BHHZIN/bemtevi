# Demo de tarefa longa (P3) — bemtevi dirigindo um app criativo no Windows

Roteiro e receita de gravação do vídeo-demo "loop multi-app" (o que o vídeo do Freefall mostra
em Blender + Higgsfield + Premiere, adaptado para apps instaláveis de graça no Windows).

## Objetivo do vídeo (2–4 min final)

Mostrar o bemtevi executando uma tarefa longa e criativa, sem o humano tocar em teclado/mouse,
com o cursor próprio visível e o tempo real acelerado no fim.

## Tarefa demo (prompt sugerido)

> "Abra o Paint e crie 3 quadros 1280×720: um céu com sol, um céu com nuvem e um céu com pássaro.
> Salve como frame1.png, frame2.png e frame3.png em D:\tmp\demo. Depois abra o Shotcut, importe os
> 3 quadros, coloque 2 s de cada no timeline, adicione um título 'bemtevi demo' nos primeiros 2 s,
> e exporte como D:\tmp\demo\demo.mp4."

Por que é um bom teste: cruza **3 apps** (Paint → Explorer → Shotcut), exige desenho (input
físico no Paint), manipulação de arquivos e um fluxo de edição/exportação com diálogo.

## Pré-requisitos

- **Shotcut** instalado (`winget install --id Meltytech.Shotcut -e`); DaVinci Resolve também serve
  se estiver instalado.
- bemtevi configurado (popup/OpenCode) e o monitor secundário livre para o agente.
- `ffmpeg` no PATH (já usado pelo projeto).
- Monitor/ escala conhecidos; fechar notificações (Focus Assist) antes de gravar.

## Gravação

1. Terminal A: rode a gravação da tela inteira a 30 fps:
   ```powershell
   ffmpeg -y -f gdigrab -framerate 30 -i desktop -c:v libx264 -preset veryfast `
     -pix_fmt yuv420p D:\tmp\demo_raw.mp4
   ```
   Pare com `q` (ou Ctrl+C) no terminal.
2. Terminal B: dispare a tarefa no bemtevi (popup ou `bemtevi mcp`/OpenCode) com o prompt acima.
3. Ao terminar a exportação do Shotcut, pare a gravação.

Áudio opcional: a voz do bemtevi (TTS) sai pelos alto-falantes; para capturar junto use um
dispositivo de loopback (ex.: `-f dshow -i audio="CABLE Output"` ou WASAPI loopback) na mesma
chamada do ffmpeg.

## Edição (opcional, mas recomendada)

- Acelerar 2–4× os trechos de espera e manter 1× o desenho e o clique final no Export.
- Legendas com o prompt, contagem de chamadas e o resultado (`demo.mp4` aberto no fim).
- Sempre divulgar o **tempo real** da tarefa e o **modelo** usado no cartão do vídeo.

## Critérios de aceitação

- [ ] `D:\tmp\demo\demo.mp4` existe, abre e tem duração > 4 s.
- [ ] O vídeo mostra Paint, Explorer e Shotcut na mesma execução.
- [ ] Nenhum clique/tecla humana durante a tarefa (só para parar a gravação).
- [ ] O vídeo final traz tempo real, modelo e uma nota curta de limitações.

## Caveats honestos

- Shotcut pode abrir diálogos nativos de exportação; o executor precisa de `press enter`/cliques
  validados e talvez de confirmação de risco.
- O tempo do vídeo não é benchmark: 1 execução, modelo e máquina locais. Para números, use
  `evals/compare_agents.py` e `evals/hermes_cu_bench.py`.
- Sem Shotcut instalado, a gravação fica bloqueada (o roteiro acima continua válido).

## Tentativa real (2026-12-23)

- Shotcut 26.11.15 instalado via winget em `%LOCALAPPDATA%\Programs\Shotcut\shotcut.exe`.
- A tarefa Dive `task_7aeb38ca` (modo auto, `deepseek-v4.1-flash`) foi iniciada com o prompt acima:
  ela executou `open ...\shotcut.exe -> ok` e replanejou com a nova observação.
- O guard de input físico **pausou a tarefa** (`takeover paused=true, reason=physical_input`)
  porque o humano estava usando o mouse/teclado no monitor do agente. A tarefa foi então parada.
- A gravação `gdigrab` (virtual desktop 3840×1080, 15 fps, ~3m17s, `D:\tmp\demo_raw.mp4`) foi
  capturada, mas **nenhum `demo.mp4` foi produzido** e o Shotcut não permaneceu aberto na janela
  observada.
- Conclusão: o roteiro está pronto e o app está instalado; falta uma execução com o desktop
  **ocioso** (sem input humano) e confirmar que o Shotcut abre e responde ao agente.
- Teste direto posterior: `shotcut.exe` **abre normalmente** (processo + janela) quando iniciado
  à mão; o processo de teste foi encerrado. Ou seja, a gravação é viável assim que o desktop
  estiver livre.

## Resultado final (2026-12-23)

O agente (bemtevi_act) montou o projeto no Shotcut 26.11.15:

1. Shotcut aberto já com as 3 imagens na playlist (contornando o bug do `open` com caminho
   Windows, que perde as barras invertidas).
2. Cada imagem foi aberta (duplo clique na playlist) e anexada ao timeline pelo botão Append:
   **3 clipes de 4 s = 12 s** no V1.
3. O painel Export abriu, mas o botão “Export Video/Audio” não foi acionável via UIA/coordenadas.
   Solução: o projeto foi salvo (`Save XML`) com um helper UIA local e renderizado pelo
   **`melt.exe`** que vem com o Shotcut.

Artefatos (em `docs/benchmarks/artifacts/`):

| Arquivo | O que é | Verificação |
|---|---|---|
| `demo_shotcut.mlt` | projeto salvo | 8 980 bytes |
| `demo_shotcut.mp4` | render do timeline (3 imagens) | 12,01 s, 36 678 bytes |
| Replay local | captura do monitor acelerada 6×, mantida fora do repositório por incluir outras janelas | 13,33 s |

O que o demo prova: o agente operou um app criativo real (Shotcut) pelo bemtevi_act, montou um
timeline multi-clipe e salvou o projeto. O que ele **não** prova: exportação pelo diálogo da GUI
(feita pelo motor MLT), narração/áudio, nem qualidade de edição — é um demo, não benchmark.

Warts registrados: o diálogo modal de abrir arquivo travou uma chamada `bemtevi_act` (timeout
130 s); as gravações brutas da sessão original ficaram ilegíveis (`moov atom not found` por kill
forçado do ffmpeg) e foram descartadas; o replay acima foi gravado com parada automática (`-t`).

## Concluído: gravação longa do timeline no Shotcut (2026-12-23)

- Gravação de **150 s** (2 250 frames, MP4 válido) do agente montando o timeline pelo
  `bemtevi_act`: abrir o Shotcut com as 3 imagens, duplo clique em cada item da playlist e
  Append no timeline → **3 clipes de 4 s (12 s)** no V1.
- Projeto salvo como `demo3.mlt` (Ctrl+S + nome digitado no campo focado do diálogo Save XML) e
  renderizado pelo `melt.exe` do Shotcut: **`demo3.mp4` com 12,01 s**.
- Replay acelerado 6× (25 s) gerado com ffmpeg a partir da gravação.

Artefatos em `docs/benchmarks/artifacts/`:

| Arquivo | O que é | Verificação |
|---|---|---|
| `demo_shotcut_long.mlt` | projeto salvo da rodada longa | 8 980 bytes |
| `demo_shotcut_long.mp4` | render do timeline | 12,01 s, 36 678 bytes |
| Replay local | gravação de 150 s acelerada 6×, mantida fora do repositório por incluir outras janelas | 446 529 bytes |

O que prova: o agente operou o Shotcut num loop real de GUI (playlist → timeline) e o projeto
renderizou. O que não prova: exportação pelo diálogo da GUI (o render foi pelo motor MLT), áudio
ou qualidade de edição. É um demo, não benchmark.
