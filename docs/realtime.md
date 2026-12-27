# Motor Live (realtime)

Na RC12, o Live envia quadros continuamente da janela vinculada autorizada nos provedores que
aceitam imagens. O envio continua durante lotes, sem usar imagens do monitor inteiro. A captura
local usa somente pixels da janela e valida seu vínculo; a perda do destino interrompe o
stream. O modo privado mantém vídeo desligado por padrão; o opt-in explícito de vídeo vinculado
permite apenas essa janela. O consentimento por provedor continua obrigatório. O microfone
só abre após ativação explícita.

Ao detectar nova fala durante uma ação, o Live sinaliza o cancelamento ao executor,
descarta resultados e métricas da instrução anterior e exige uma observação nova antes
de executar o pedido corrigido. A confirmação física continua obrigatória para ações de
risco; uma confirmação pendente é negada quando o lote é interrompido. Confira no aplicativo
se uma operação teve efeito parcial. A detecção local por energia PCM é conservadora e pode
reagir a ruído ou eco; use fones para reduzir interrupções involuntárias. As imagens e os
quadros recentes ficam somente em RAM. Transcrições e imagens enviadas estão sujeitas ao
processamento pelo provedor.

O quarto motor do popup (`bemtevi popup --engine live`) troca o ciclo "tira screenshot → pensa → escreve linhas"
por uma sessão **WebSocket bidirecional** com um modelo realtime: quando ativado, o microfone é transmitido em fluxo contínuo
(PCM16), imagens da janela vão em ~1 fps e o modelo responde com **voz** e **chamadas de função** (`observe_screen` e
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
| `openai:gpt-realtime` (ex.: `openai:gpt-realtime-2.1`) | `OPENAI_API_KEY` | `wss://api.openai.com/v1/realtime` | 24 kHz PCM | 24 kHz PCM | Sim em modelos habilitados (`input_image`, até 1 fps) |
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
send_screen = true  # envia frames da janela vinculada quando o provedor suporta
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

- O instalador RC12 inclui o áudio e o transporte do Live. Pelo código-fonte, use `uv tool install ".[live]"` ou `uv tool install ".[voice]"` para incluir também a transcrição local. Sem microfone ou alto-falante o Live avisa e continua aceitando texto.

## Como usar

```powershell
bemtevi popup --engine live --model fake:demo --fake     # offline
bemtevi popup --engine live                              # usa realtime.model
bemtevi popup --engine live --model openai:gpt-realtime
bemtevi popup                                            # e clique em "Live" na barra expandida (ou 🎤)
```

- Vincule a janela com `Alt+2` e escolha **⋯ → Live com vídeo da janela**. Confira o aplicativo e o identificador da janela antes de compartilhar. Verifique se há dados sensíveis à vista. O provedor pode cobrar pelas imagens enviadas durante a sessão.
- Selecionar o motor Live permite digitar com vídeo e microfone desligados. Ative o microfone pelo botão de voz. Use **Parar** para encerrar a sessão. Uma sessão vinculada recusa `focus` e `open` e segue a [fila da central](agent-center.md).
- O chat mostra transcrições do usuário (`🎤`) e do assistente em streaming, além de chips de ações executadas
  (`› click #3 · ok`) e callouts (balões escuros numerados) na tela.
- **Barge-in**: o início de fala cancela o lote atual (`interrupted` limpa a fila de áudio local), invalida as referências da observação anterior e publica
  `interrompido — ouvindo…` na pílula.
- Ações de risco exigem aprovação física na cápsula de confirmação.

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
- O streaming da janela usa **~1 fps** (frames JPEG redimensionados), com rajadas limitadas pelo provedor. O modelo deve usar `observe_screen` para `#N`/coordenadas exatas.
- A qualidade do barge-in depende do VAD do provedor; em alto-falantes altos pode haver eco (use fones ou
  `realtime.screen_fps`/voz mais baixa).
- O adaptador Qwen aguarda o primeiro áudio antes de transmitir imagens. O adaptador OpenAI habilita imagens para `gpt-realtime`, `gpt-realtime-mini` e `gpt-realtime-2.1`. Cada JPEG segue como `input_image` em um item de conversa, sem solicitar uma resposta por quadro. [Guia de conversas Realtime](https://developers.openai.com/api/docs/guides/realtime-conversations/).
- O Live não substitui o Dive para tarefas longas com planejamento detalhado: ele é mais reativo e conversacional.

## Stream de janela adaptativo

- **Captura**: `BoundFrameSource` usa a captura isolada da janela vinculada no Windows, valida o destino antes e depois e amostra até 8 fps. O caminho genérico de demonstração permanece disponível no desktop falso. Os quadros ficam num `FrameRing` em RAM
  (`stream.ring_s`, padrão 2 s) e são descartados ao parar; nada é gravado em disco.
- **Pacing (upstream)**: `realtime.screen_mode = adaptive` (padrão): keyframes em repouso a `realtime.screen_fps`
  (padrão 1 fps), rajadas quando `FrameRing.motion()` está ativo a `realtime.screen_active_fps` (padrão 2 fps)
  limitado por `max_video_fps` do provedor, keyframe forçado a cada `realtime.screen_keyframe_s` (2 s) e descarte
  de quadros quando não é hora de enviar. `screen_mode = fixed` reenvia o quadro mais recente a `screen_fps` fixo.
- **Limites por provedor (`max_video_fps`)**: Gemini Live 2 fps, Qwen-Omni 2 fps (e só depois do primeiro áudio), OpenAI Realtime até 1 fps em modelos habilitados, `fake:` 30 fps (testes offline). A captura vinculada local roda até 8 fps e o envio usa a cadência do provedor.
- **Ferramentas**: `observe_screen` e `act` devolvem `motion`: `{active, score, peak_recent, last_motion_ms_ago, sent_frames, source}` quando o vídeo está ativo. `pause_for_human()` para o envio de frames/áudio, limpa `obs` (refs `#N` inválidas) e manda `response.cancel` para OpenAI/Qwen; `resume()`/`send_text()` retomam.
- **Testes offline**: `FakeRealtimeBackend` tem `supports_video=True`, `max_video_fps=30`, grava `video` e `cancels` (`video_stats()`), e aceita `on_transcript`/`feed_user_transcript` sem microfone. Veja `tests/test_stream.py`.

## English

Bind a window with `Alt+2`, select **⋯ → Live with window video** and review the application and window ID. Check for sensitive information first. Enabling Live alone starts with text input, window sharing off and the microphone off. Mic and window sharing require separate actions. Provider consent is required. Image and audio inputs may incur charges.

The client sends JPEG images of the approved window while actions run. Its local sampling limit is eight frames per second. The adapter limits outbound traffic to two images per second for Gemini and Qwen, and one for the enabled OpenAI models (`gpt-realtime`, `gpt-realtime-mini` and `gpt-realtime-2.1`). Qwen waits for audio. Only offline protocol tests were run for these providers.

When speech interrupts a running batch, the executor drops remaining actions and requires a fresh observation. A local audio energy detector can also react to noise. Inspect partial effects before continuing. **Stop** ends the session. Bound sessions participate in the [agent queue](agent-center.md#english).
