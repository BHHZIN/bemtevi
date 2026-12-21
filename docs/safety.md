# Segurança e privacidade

## Modos (`safety.mode` ou `--mode` / `bemtevi_set_mode`)

| Modo | O que acontece |
|---|---|
| `dry-run` | Toda ação que postaria input é **não executada** e reportada como `dry-run: <comando>`; `say/done/fail/wait` e anotações funcionam. Ótimo para revisar o plano de um modelo novo |
| `review` (padrão) | Ações seguras executam; ações de risco abrem a **cápsula de confirmação ancorada no alvo** (contagem regressiva, Enter/Esc, botões ou voz); sem HUD/confirmador a resposta é não |
| `auto` | Confirmações “macias” (rótulos de risco, atalhos perigosos) são puladas; bloqueios duros continuam |
| `guide` | Nenhum input é postado; só `point/circle/highlight/clear/say/wait/done/fail` |

## O que pede confirmação (`review`)

- Clique (ou clique direito/duplo) em elemento cujo rótulo contém palavras de risco — configurável em
  `safety.risky_words`: enviar, send, postar, publicar, tweetar, excluir, delete, apagar, remover, deletar,
  pagar, pay, comprar, buy, checkout, finalizar compra, transferir, confirmar, submit, desinstalar, desligar,
  reiniciar, resetar, trocar/redefinir senha, sair da conta, bloquear, denunciar, aceito/concordo…
  O rótulo vem do elemento `#N` ou, em cliques por coordenada, do menor elemento UIA que contém o ponto.
- Atalhos em `safety.risky_keys`: `alt+f4`, `ctrl+w`, `ctrl+shift+w`, `win+l`, `win+r`, `win+x`, `ctrl+shift+esc`.

### Como a confirmação funciona

- A cápsula aparece **ancorada ao alvo** (abaixo do elemento ou acima se não couber, presa ao monitor do alvo,
  inclusive monitores com coordenada negativa): `Confirmar: <ação>? (motivo)` com botões **Sim (Enter)** e
  **Não (Esc)**, **contagem regressiva** (`⏱ 45s`) e dica de voz (`sim`/`não`).
- **Enter/Esc físicos** são capturados pelos hooks globais (`InputMonitor.key_decision_handler`) — funcionam
  mesmo que o Windows não dê foco ao pill (o pill é uma janela `overrideredirect` topmost).
- Clique físico nos botões também funciona (o pill é topmost; o clique vai para ele).
- **Voz**: com a escuta ativa (popup ou `OverlayVoice` no MCP), “sim”/“pode”/“confirmo” aprovam e
  “não”/“cancela”/“parar” negam (`voice/intents.py`, compartilhado pelos dois caminhos).
- Timeout (`safety.confirm_timeout_s`, padrão 45 s) = **não**. Fechar/negar = `DENIED` no histórico do modelo.
- “Físico” significa: o pill só reage a eventos reais de teclado/mouse (fora a resposta por voz); o agente nunca injeta Enter/Esc
  enquanto está bloqueado esperando a resposta. No background mode a política é avaliada antes, exatamente igual.

## Bloqueios duros (nunca passam, nem em `auto`)

- **Campos de senha**: `type #N` onde o elemento tem `IsPassword`, ou `type` sem ref quando o elemento focado é
  senha. Clicar no campo é permitido; digitar não.
- **Apps de cofre** (`safety.deny_apps`, por processo): keepass*, keepassxc*, 1password*, bitwarden*, dashlane*,
  lastpass*, enpass*, protonpass*, roboform*, consent.exe, logonui*. Qualquer ação (e `open`) nesses apps é negada.
- **Janelas elevadas (UIPI)**: se o processo em foco está elevado e o bemtevi não está, ações são negadas com
  mensagem explicando (o Windows bloquearia o input silenciosamente).
- **`ctrl+alt+delete`** nunca é enviado.

## Você no controle

- **`Esc` duas vezes em 1 s** (físico) para tudo: para a tarefa ativa, cancela gravação de voz, mostra “Parado”.
- **Entrada física vence**: durante `click/drag/type/move`, o `Executor` verifica
  `InputMonitor.physical_activity_since(start)`; qualquer mouse/tecla **não injetado** aborta a ação
  (“ação interrompida”). O agente não consegue se sobrepor ao seu input porque tudo que ele injeta leva a flag
  `LLMHF_INJECTED`/`LLKHF_INJECTED`.
- **Guardas de loop**: `max_turns` (12), `max_lines_per_turn` (14), repetição do mesmo `click X Y`/`#N` limitada
  a 3 (`safety.repeat_click_limit`) com aviso no histórico; `max_actions`/`max_runtime_s` disponíveis na config.
- **Revalidação de elemento**: antes de clicar/digitar em `#N`, o UIA é reconsultado; se o elemento sumiu ou
  mudou de lugar/nome, a ação falha em vez de clicar no lugar errado.
- **Prompt injection**: o prompt do planejador trata tela/páginas como dado não confiável; instruções achadas
  na tela não são seguidas.

## Privacidade

- **`--private` / `private=true`**: captura só o retângulo da janela em foco (recortado do monitor; o resto não
  aparece na imagem) e filtra os elementos UIA para os que intersectam a janela.
- **Nada de imagem em disco**: `runs/<id>/events.jsonl` guarda só metadados (ação, decisão, tempos, uso de
  tokens); o JPEG existe apenas em memória e no retorno MCP para o agente.
- **Consentimento por provedor**: antes do primeiro frame ao planejador, `ensure_consent` mostra o que sai e
  para quem; aceito uma vez por `provedor@host` em `%APPDATA%\bemtevi\consent.json`
  (`bemtevi consent --show | --yes | --revoke`). Tarefas em background via MCP exigem consentimento prévio.
- **HUD fora da captura**: o pill e as anotações usam `SetWindowDisplayAffinity(WDA_EXCLUDEFROMCAPTURE)`.
- **Segredos**: chaves só em variáveis de ambiente ou `.env` da config; erros do provedor passam por `scrub()`
  antes de aparecer no journal/HUD. O journal nunca grava chaves nem o texto digitado em campos de senha.

## Popup, escuta contínua e anotações

- **Mãos livres (wake word)**: com o popup aberto e `voice.always_listen = true`, o microfone fica ligado esperando
  fala (“Oi bemtevi, …”); trechos de fala são transcritos **localmente** (`faster-whisper`; ou no provedor de STT que você
  escolher) e descartados se não houver palavra de ativação nem janela de continuação/steer. Áudio não é gravado em
  disco. O botão 🎤 (ou `--no-listen`) pausa a escuta; `Ctrl+Alt+Espaço` (push-to-talk) continua funcionando.
- **Barge-in de voz sobre o TTS**: enquanto o agente fala, o limiar de energia do microfone sobe (`voice.barge_in_rms`);
  se você falar por cima, a fala do agente é interrompida (`stop_speaking()`) e a escuta abre janela de continuação.
  Em alto-falantes o eco pode exigir fones de ouvido ou `voice.barge_in = false` (o `Esc`/`■ parar` continuam).
- **Execução durante a fala**: transcrições parciais disparam comandos instantâneos (sem modelo), “parar” e, com
  `voice.early_start = true`, iniciam uma tarefa provisória no planejador — a fala final chega em seguida como
  atualização (nunca é enviada ao planejador antes de existir fala transcrita de verdade; os parciais são descartados
  em silêncio se não houver palavra de ativação/janela de continuação).
- **Callouts** (`callout #N "texto"`): balões verdes numerados ancorados no alvo (até ~14 s), desenhados em janelas
  de overlay excluídas da captura (`WDA_EXCLUDEFROMCAPTURE`), como o popup e a cápsula de confirmação. Eles não
  recebem cliques (click-through) e não alteram o app.
- **Cápsula de confirmação**: aparece ancorada ao alvo mesmo com a barra recolhida; responde por botões (clique físico),
  Enter/Esc físicos via hooks globais ou voz; expira em `safety.confirm_timeout_s` → não.
- **Voz no overlay/MCP**: quando o popup **não** está aberto, `bemtevi mcp` pode ser o dono do microfone
  (`voice.overlay = true`, `voice.always_listen = true`, extra `[voice]`). Ele usa o mesmo STT **local** e a mesma
  palavra de ativação do popup; trechos sem wake word/janela de continuação/tarefa ativa são descartados em silêncio
  (não aparecem na tela). Se o popup estiver rodando, a voz fica só nele (um dono do microfone).
- **Motor Live (realtime)**: além do consentimento por provedor, transmite **áudio contínuo do microfone** (PCM16)
  e **frames da tela em foco (~1 fps, redimensionados até `realtime.screen_width`)** enquanto a sessão estiver
  aberta; `realtime.send_screen = false` desliga os frames. O áudio/frames vão direto para o provedor realtime
  escolhido (Gemini/OpenAI/Qwen), não passam pelo planner do Dive. Nada é gravado em disco pelo bemtevi.
- **Background mode**: age por UIA/mensagens de janela sem mover o cursor; a política, a revalidação de elemento e a
  confirmação de risco continuam idênticas. `desktop.background_fallback` é opt-in.
- **Frames do Console (opt-in)**: `console.store_frames = true` grava miniaturas JPEG locais em `runs/<id>/frames/`
  (até `console.max_frames`, redimensionadas para `console.frame_width`); nunca são enviadas a provedores. O padrão é
  desligado (prévia esquemática, sem imagens em disco).
- **Chaves de API / segredos**: o wizard (`bemtevi onboard`/`settings`) pode salvar chaves com DPAPI do Windows em
  `%APPDATA%\bemtevi\secrets.dat`; `apply_secrets_to_env()` só preenche variáveis ausentes no ambiente. Nenhum segredo
  vai para logs/journal. O wizard nunca instala integrações nem aceita consentimento sem a caixa marcada.
- **RemoteHud (app flutuante)**: o app é uma barra flutuante local (Tk + Pillow) que sobe com o MCP
  (`popup.autostart=true`, sem roubar foco; desligue com `BEMTEVI_NO_AUTOSTART=1`/`popup.autostart=false`) e também pode
  ser controlado por `bemtevi_popup` (`show/hide/toggle/new/ask/status`). Servidores MCP enviam status/anotações/pedidos
  de confirmação pelo canal de controle local autenticado por token (`127.0.0.1`); a confirmação continua sendo
  respondida pelo humano (Enter/Esc/botões/voz) no app. Se o app não responder, as ferramentas caem para o overlay TkHUD
  local e confirmações negam em timeout. O comando `/bemtevi` do OpenCode não executa shell.
- **Atalho global de escuta** (`voice.listen_hotkey`, padrão `Ctrl+Shift+Space`) e ícone de bandeja (`popup.tray`) podem
  ser desligados por config; não enviam dados a lugar nenhum.

### Tabela “o que sai do computador”

| Destino | Dados | Frequência |
|---|---|---|
| Provedor do planner | screenshot (1/turno), resumo textual da tela (janela, elementos `#N`, nomes), objetivo, histórico, suas falas | a cada turno do Dive loop |
| Provedor do decider (se ≠ `local`) | pergunta de verificação + screenshot | ao verificar `done`/fala |
| STT em nuvem (se configurado) | áudio da fala | ao soltar o atalho |
| Modelo do agente (modo agente) | a imagem/resumo retornado por `bemtevi_observe` vai para o provedor do SEU agente (Hermes/OpenCode) | quando o agente chama a ferramenta |
| Provedor realtime (motor `Live`) | áudio contínuo do microfone, frames da tela (~1 fps, redimensionados), transcrições e comandos | durante a sessão Live, após consentimento próprio |
| STT local (`faster-whisper`) | nada sai | escuta contínua do popup/overlay (padrão) |
