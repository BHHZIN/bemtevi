# Segurança e privacidade

## O que revisar na RC12

- Comece com uma janela de teste. O [vínculo da janela](clients.md) vale para o processo configurado. Permissões de outros servidores e ferramentas do cliente são independentes.
- O cliente externo pode receber pixels da janela, texto de acessibilidade e o objetivo digitado. O uso de `--private` reduz o escopo da captura. Verifique exatamente o que está visível antes de compartilhar. A [máscara de aplicativos conhecidos](capture-privacy.md) tem limites.
- A [central](agent-center.md) guarda identificadores de sessão e janela, atividade e progresso em `agent-hub.sqlite3`. O histórico de tentativas de envio usa assinaturas em `send-attempts.sqlite3`. A proteção depende de sinais reconhecidos na interface. Um botão personalizado pode não ser identificado.
- O [Live](realtime.md) tem autorização de vídeo e controle do microfone separados. O provedor escolhido pode processar as imagens e o áudio habilitados. A interrupção cancela as ações restantes e não desfaz entregas já realizadas.
- Histórico, relatórios, rotinas e configurações são locais e podem revelar o contexto do trabalho. Não anexe uma pasta de perfil a um relato de erro. Use arquivos de exemplo e retire identificadores privados.

## Modos (`safety.mode` ou `--mode` / `bemtevi_set_mode`)

| Modo | O que acontece |
|---|---|
| `dry-run` | Toda ação que postaria input é **não executada** e reportada como `dry-run: <comando>`; `say/done/fail/wait` e anotações funcionam. Ótimo para revisar o plano de um modelo novo |
| `review` (padrão) | Ações seguras executam; ações de risco abrem a **cápsula de confirmação ancorada no alvo** (contagem regressiva, Enter/Esc, botões ou voz); sem HUD/confirmador a resposta é não |
| `auto` | Algumas confirmações são dispensadas. Os bloqueios continuam e envios reconhecidos em aplicativos de comunicação ainda pedem confirmação |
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
  (“ação interrompida”). No cursor próprio o *movimento* do mouse não pausa, mas **cliques/arrasto/roda físicos
  no monitor do agente contam como takeover** (pausam Dive/Live e abortam a ação em voo; no outro monitor são
  ignorados pelo escopo de monitor). Antes de agir há uma janela de silêncio (`safety.human_quiet_ms=250`); se a
  entrada continuar além de `safety.human_guard_max_wait_ms=800`, a ação é adiada (“ação adiada para não
  conflitar”) e o lote `bemtevi_act` cancela os comandos restantes. O cursor próprio não usa entrada física automaticamente.
  Se o usuário habilitar empréstimo local, o executor também verifica movimento global do mouse
  durante o gesto. Um evento humano o interrompe. O MCP não pode ativar uso físico por chamada.
- **Guardas de loop**: `max_turns` (12), `max_lines_per_turn` (14), repetição do mesmo `click X Y`/`#N` limitada
  a 3 (`safety.repeat_click_limit`) com aviso no histórico; `max_actions`/`max_runtime_s` disponíveis na config.
- **Revalidação de elemento**: antes de clicar/digitar em `#N`, o UIA é reconsultado; se o elemento sumiu ou
  mudou de lugar/nome, a ação falha em vez de clicar no lugar errado.
- **Prompt injection**: o prompt do planejador trata tela/páginas como dado não confiável; instruções achadas
  na tela não são seguidas.

## Privacidade

- **`--private` / `private=true`** limita a captura ao retângulo visível da janela alvo e omite a lista
  de outras janelas do resumo. Se a janela ou o recorte não puderem ser validados, a captura falha.
  Uma janela sobreposta dentro desse retângulo ainda pode aparecer na imagem. Feche conteúdo sensível.
  No Live privado, o envio contínuo de vídeo fica desligado e a observação textual continua disponível.
- O OpenCode pode usar uma prévia JPEG no início do turno. A opção `popup.opencode_preobserve`
  permite desativá-la. Em modo privado, a barra não grava esse anexo. Em modo normal, o cache local
  pode manter até quatro prévias. Provedores e agentes externos podem reter dados conforme sua configuração.
- O histórico local do Dive pode incluir objetivos, títulos de janelas, ações, tempos e respostas. Revise
  esses dados antes de compartilhar um log. O texto das ações `type` é omitido. Cada lote MCP validado
  registra apenas os tipos de comando, referências numéricas, estado e tempos, sem imagens nem argumentos livres.
  Um lote MCP isolado não cria um objetivo para retomada.
- Imagens do Dive ficam fora do histórico por padrão. Com `console.store_frames=true` o Console pode
  guardar prévias locais, exceto nas execuções privadas. O aplicativo que recebe o MCP ainda pode manter
  seu próprio histórico. O modo incremental mantém em memória os resumos digitais da última resposta
  para comparação por até 30 s. A política e o executor recebem a observação integral atualizada.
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
- **Callouts** (`callout #N "texto"`): balões escuros arredondados com selo numerado âmbar, ancorados no alvo (até ~14 s), desenhados em janelas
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

## v0.9.0 — Takeover, guardrails de conteúdo e retenção

- **Takeover físico**: entrada física (mouse/teclado) durante uma tarefa Dive ou sessão Live **pausa** o agente
  (`Runtime.request_takeover`), aborta a ação em voo (`Executor.pause_check`), cancela o resto do plano, limpa
  referências `#N` antigas e avisa o provedor (`response.cancel` em OpenAI/Qwen). A retomada acontece por
  “continuar”/texto/▶ (`Runtime.resume`), que reobserva a tela e injeta um `USER UPDATE`. `Esc`×2 ou parar
  encerram tudo e limpam a pausa. Configure com `safety.takeover_pause` (padrão true).
- **Revisão de ações consequentes**: `Enter`/`Ctrl+Enter`/`Alt+S` depois de digitar um texto (≥ 25 caracteres,
  mesma janela, até 3 min) viram `CONFIRM` com um trecho do texto na cápsula (`safety.send_text_min_chars`);
  `shift+delete`, `Delete` no Explorer, arrastar para Lixeira/alvo de risco, `mailto:`/`tel:`/`file:` e
  executáveis/scripts baixados pedem confirmação; `open` bloqueia shells/ferramentas de sistema
  (`safety.open_deny`), esquemas perigosos e metacaracteres de shell.
- **Guardrails de saída (determinísticos)**: digitar padrões de chave/token (`safety.secret_patterns`) ou comandos
  de shell destrutivos (`safety.shell_patterns`) é **bloqueado** (hard deny, inclusive em `auto`); o motivo cita
  apenas o padrão, nunca o segredo. Texto com quebra de linha pede confirmação (Enter pode enviar).
- **Orçamento**: `safety.max_actions` (60) e `safety.max_runtime_s` (600) são aplicados pelo `DiveRunner`; ao
  estourar, a tarefa termina como `failed` com o motivo e o journal registra `limit`.

### Retenção (o que nunca fica guardado vs. o que fica)

- **Nunca guardado por padrão**: screenshots, quadros de vídeo e áudio do microfone. Frames e áudio existem só em
  RAM durante a sessão (Live: chunks PCM + anel `stream.ring_s` segundos de quadros; Dive: um screenshot por turno
  do planejador + motion strip opcional). Nada vai para o disco sem opt-in (`console.store_frames = true` grava
  miniaturas JPEG em `runs/<id>/frames/`).
- **Guardado localmente**: metadados do run (`runs/<id>/events.jsonl`, `run.json`: comandos, decisões, tempos,
  uso de tokens; trechos digitados não são gravados para comandos `type`). O journal registra decisões e trechos
  de revisão (`excerpt`) para auditoria local; nada disso inclui imagens, áudio ou valores de segredos.
- **O que sai do computador**: apenas o que o provedor escolhido recebe — screenshot/quadros JPEG (Live: frames em
  repouso + rajadas de movimento; Dive: screenshot + motion strip), texto do objetivo/histórico e, no Live, áudio
  PCM — somente para provedores consentidos (`bemtevi consent`). A política de retenção do provedor se aplica.
- **Limpeza**: `runs/` fica em `%LOCALAPPDATA%\bemtevi\runs`; apague quando quiser (nada mais depende dele).
  `history.retention_days`/`flagged_retention_days` existem na configuração como política-alvo; a limpeza
  automática dedicada ainda não foi implementada nesta versão.

## English

Start with a disposable document in Guide mode. The client can receive window images and accessible text. Restrict its target and review each tool permission. Other tools in the client can have broader access. Live audio and video are controlled separately. Check the provider’s retention settings before sharing.

Review mode asks for approval on recognized risky actions. Custom controls can escape detection. Check the recipient and document contents yourself. A stopped batch can leave partial changes. Keep logs, routines, local databases, configuration and screenshots private. See [client setup](clients.md#english) and [agent coordination](agent-center.md#english).
