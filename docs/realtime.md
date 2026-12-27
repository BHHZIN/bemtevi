# Motor Live (realtime)

Na prévia 0.24, o Live privado desativa vídeo e preserva a observação textual privada da janela.
Durante uma pausa, nenhuma nova ação é iniciada. O controlador descarta comandos pendentes e exige
nova instrução após falha ou recusa. Confira no aplicativo se uma operação teve efeito parcial.
O texto de `type` é omitido dos resultados e eventos do lote. Transcrições de voz e imagens em
modo público continuam sujeitas ao processamento do provedor.

O quarto motor do popup (`bemtevi popup --engine live`) troca o ciclo "tira screenshot → pensa → escreve linhas"
por uma sessão **WebSocket bidirecional** com um modelo realtime: o microfone é transmitido em fluxo contínuo
(PCM16), imagens da tela vão em ~1 fps e o modelo responde com **voz** e **chamadas de função** (`observe_screen` e
`act`) que passam pelo mesmo executor, política, confirmação física e overlay do bemtevi.

## Teste offline (sem chave, sem rede)

```powershell
bemtevi popup --engine live --model fake:demo --fake --mute --no-listen
# digite no popup: "faça um callout" ou "o que tem na tela"
```

O backend `fake:` responde em texto e pode chamar `act`/`observe_screen` de verdade no desktop falso (desenha um
`callout` verde na tela). Para provar o transporte WebSocket sem provedor externo, a suíte de testes sobe um servidor
OpenAI-Realtime local e valida `session.update`, transcrições, áudio, interrupção e `conversation.item.create`.

## Provedores e configuração

| `--model` / `realtime.model` | Variável de ambiente | Endpoint padrão | Entrada | Saída | Frames de tela |
|---|---|---|---|---|---|
| `gemini:gemini-live-2.5-flash-native-audio` (padrão) | `GEMINI_API_KEY` ou `GOOGLE_API_KEY` | `wss://generativelanguage.googleapis.com/ws/.../BidiGenerateContent` | 16 kHz PCM | 24 kHz PCM | Sim (`realtimeInput.video`, JPEG ~1 fps) |
| `openai:gpt-realtime` (ex.: `openai:gpt-realtime-2.1`) | `OPENAI_API_KEY` | `wss://api.openai.com/v1/realtime` | 24 kHz PCM | 24 kHz PCM | Não (o modelo enxerga via `observe_screen`, que devolve janela + elementos `#N` em texto) |
| `qwen:qwen3.8-omni-flash-realtime` | `DASHSCOPE_API_KEY` | `wss://dashscope-intl.aliyuncs.com/api-ws/v1/realtime` | 16 kHz PCM | 24 kHz PCM | Sim (`input_image_buffer.append`, só depois do primeiro áudio) |
| `fake:demo` | — | — | — | — | — |

- Os nomes de modelo mudam com frequência: use o id que sua conta expõe; o protocolo aceita qualquer modelo do provedor.
- URLs podem ser sobrescritas em `config.toml` (`providers.gemini.realtime_url`, `providers.openai.realtime_url`,
  `providers.qwen.realtime_url`) — útil para gateways/proxies compatíveis.
- Configuração (`%APPDATA%\bemtevi\config.toml`):

```toml
[realtime]
model = "gemini:gemini-live-2.5-flash-native-audio"
voice = ""          # vazio = voz padrão do provedor (Gemini Zephyr, OpenAI marin, Qwen Tina)
send_screen = true  # envia frames da tela quando o provedor suporta
screen_fps = 1.0
screen_width = 768

[providers.gemini]
# realtime_url = "wss://..."

[providers.qwen]
# realtime_url = "wss://dashscope.aliyuncs.com/api-ws/v1/realtime"  # região China
```

- **Consentimento**: o áudio contínuo e os frames saem da máquina; antes de conectar, o Live exige consentimento por
  provedor (como o planner). Rode uma vez:

```powershell
bemtevi consent --yes --spec "gemini:gemini-live-2.5-flash-native-audio"
```

- O popup precisa do extra de voz: `uv tool install "bemtevi[voice] @ git+https://github.com/BHHZIN/bemtevi"`
  (inclui `sounddevice`, `numpy`, `faster-whisper` e `websockets`). Sem microfone/alto-falante o Live avisa e
  continua aceitando texto digitado no popup.

## Como usar

```powershell
bemtevi popup --engine live --model fake:demo --fake     # offline
bemtevi popup --engine live                              # usa realtime.model
bemtevi popup --engine live --model openai:gpt-realtime
bemtevi popup                                            # e clique em "Live" na barra expandida (ou 🎤)
```

- Ao conectar, a pílula mostra `ao vivo — fale ou digite (■ parar encerra)` e você pode simplesmente falar (VAD do
  servidor) ou digitar no popup; `■ parar`/`Esc`/“parar” encerram a sessão.
- O chat mostra transcrições do usuário (`🎤`) e do assistente em streaming, além de chips de ações executadas
  (`› click #3 · ok`) e callouts (balões escuros numerados) na tela.
- **Barge-in**: o VAD do provedor interrompe a fala do modelo (`interrupted` limpa a fila de áudio local) e publica
  `interrompido — ouvindo…` na pílula.
- A confirmação de ações de risco é a mesma cápsula âncora do alvo (Enter/Esc, botões ou voz “sim”/“não”).

### Ferramentas expostas ao modelo

| Ferramenta | Argumentos | Retorno |
|---|---|---|
| `observe_screen` | `{ "private"?: bool }` | atualiza a observação (janela em foco + elementos `#N` com retângulos) e devolve o resumo em texto |
| `act` | `{ "commands": "click #3\ntype #2 \"olá\"\ncallout #2 \"feito\"\ndone \"ok\"", "mode"?: "review" }` | lista de resultados por comando (`status: ok/denied/failed/dry-run/invalid`), `message`, `report` e observação atualizada |

A linguagem de comandos é a mesma da skill/MCP (`click`, `type`, `press`, `scroll`, `drag`, `open`, `focus`, `wait`,
`say`, `callout`, `point`, `circle`, `highlight`, `clear`, `done`, `fail`). Os callouts são desenhados pelo
`AnnotationLayer` do popup; a política (senhas, apps de cofre, elevação, `review` vs `auto`, `guide`, `dry-run`)
continua valendo integralmente para cada chamada `act`.

## Limitações e transparência

- **Não testado contra as APIs reais** de Gemini/OpenAI/Qwen neste ambiente (sem chaves): a codificação/decodificação
  dos três protocolos, o transporte WebSocket, o fake, as ferramentas, o áudio e o barge-in foram validados com
  testes offline + servidor WebSocket local. Se algum provedor mudar o formato de eventos, o adapter em
  `src/bemtevi/realtime/protocol.py` é o único lugar a ajustar.
- O streaming de tela é **~1 fps** (frames JPEG redimensionados), não vídeo contínuo 30–60 fps; o Skydive usa vídeo
  contínuo nativo. O modelo deve usar `observe_screen` para `#N`/coordenadas exatas.
- A qualidade do barge-in depende do VAD do provedor; em alto-falantes altos pode haver eco (use fones ou
  `realtime.screen_fps`/voz mais baixa).
- `qwen:` só aceita imagens depois de algum áudio ter sido enviado; `openai:` não recebe frames (use
  `observe_screen`).
- O Live não substitui o Dive para tarefas longas com planejamento detalhado: ele é mais reativo e conversacional.

## v0.9.0 — Stream de tela adaptativo (“Skydive mode”)

- **Captura**: `LiveFrameSource` (`core/stream.py`) usa o núcleo Rust (`bemtevi-core stream_start`) quando
  disponível — captura com detecção de mudança até 30 fps, diff por quadro em Rust — e cai para um thread Python
  (`desktop.observe(..., include_elements=False)`) quando não há binário. Os quadros ficam num `FrameRing` em RAM
  (`stream.ring_s`, padrão 2 s) e são descartados ao parar; nada é gravado em disco.
- **Pacing (upstream)**: `realtime.screen_mode = adaptive` (padrão): keyframes em repouso a `realtime.screen_fps`
  (padrão 1 fps), rajadas quando `FrameRing.motion()` está ativo a `realtime.screen_active_fps` (padrão 2 fps)
  limitado por `max_video_fps` do provedor, keyframe forçado a cada `realtime.screen_keyframe_s` (2 s) e descarte
  de quadros quando não é hora de enviar. `screen_mode = fixed` reenvia o quadro mais recente a `screen_fps` fixo.
- **Limites por provedor (`max_video_fps`)**: Gemini Live 2 fps, Qwen-Omni 2 fps (e só depois do primeiro áudio), OpenAI Realtime 0 (não envia imagens; o modelo recebe texto/observação), `fake:` 30 fps (testes offline). Isto é captura local até 30 fps + envio adaptativo — **não** “30 fps para o modelo”.
- **Ferramentas**: `observe_screen` e `act` devolvem `motion`: `{active, score, peak_recent, last_motion_ms_ago, sent_frames, source}` quando o vídeo está ativo. `pause_for_human()` para o envio de frames/áudio, limpa `obs` (refs `#N` inválidas) e manda `response.cancel` para OpenAI/Qwen; `resume()`/`send_text()` retomam.
- **Testes offline**: `FakeRealtimeBackend` tem `supports_video=True`, `max_video_fps=30`, grava `video` e `cancels` (`video_stats()`), e aceita `on_transcript`/`feed_user_transcript` sem microfone. Veja `tests/test_stream.py`.
