# bemtevi

> **O pássaro que vê e fala.** Computer use com voz, aberto, para **OpenCode**, **Hermes Agent** e **Claude Code** no Windows.

bemtevi (o *bem-te-vi*, pássaro brasileiro que "vê bem" e canta alto) é um companheiro de computer use
inspirado no Skydive da OpenAI e no Freefall: ele dá **olhos** (captura de tela + UI Automation), **mãos**
(clique, digitação, scroll, atalhos), **voz** (push-to-talk com transcrição local) e uma **trava de
segurança** com confirmação física — tudo empacotado como **skill + servidor MCP** para ser usado de
dentro dos agentes que você já usa, com o **modelo que você escolher** (OpenCode Go, Ollama/Qwen 4 local,
qualquer endpoint OpenAI-compatível).

> Projeto independente, licença MIT. **Não afiliado** à OpenAI, ao OpenCode, ao Nous Research ou ao Freefall.

> 🐣 **Novo por aqui? Comece pelo tutorial explicado como se você tivesse 5 anos:** [`docs/tutorial-eli5.md`](docs/tutorial-eli5.md) · [English](docs/tutorial-eli5.en.md)

## Prévia para Windows · 0.24.0rc5

[Baixe o instalador x64 e confira o SHA-256](https://github.com/BHHZIN/bemtevi/releases/tag/v0.24.0rc5).
O executável ainda não possui assinatura digital. O instalador prepara o cache local do MCP.
Se você já usava o Hermes, atualize o plugin nativo em **Integrações** e reinicie o Hermes.

No Windows, a seta com o nome **Bemtevi** identifica as ações do MCP mesmo sem a barra aberta.
Na troca de documentos, o agente confere a janela e a seleção exposta pelo Calc. Se uma fórmula
ficar pendente em outra planilha, conclua a edição e peça uma nova observação.
[Comparação com GPT Terra nos dois executores](docs/terra-windows.md).

Na segunda tela, o Bemtevi reconhece atalhos e botões de diálogo, verifica os controles
novamente antes do clique e interrompe a entrada se o aplicativo assumir o foco. O Windows
pode negar a restauração. [Resultados em Writer, Calc e Edge](docs/daily-windows.md).

**Para trabalhar em dois monitores**, abra a janela desejada na tela secundária. Na barra do
bemtevi, abra **⋯ → Segunda tela** ou pressione **Alt+2** e selecione a janela. O cursor azul com
contorno amarelo acompanha os gestos. O agente pausa se você entrar nessa tela ou se o alvo for
coberto. O suporte varia por aplicativo. [Veja como vincular a janela e usar o MCP](docs/background.md).

**Sem DeepSeek?** Abra **Configurações → Modelo**. Escolha **ChatGPT · Codex MCP** para usar o
GPT-6.1 Terra pelo login do Codex, ou **Claude Code · MCP** com o login do Claude Code.
Para usar uma chave diretamente, escolha **OpenAI API** ou **Claude API · Anthropic**.
[Veja as quatro opções e os comandos de teste](docs/models.md).

Com o **instalador Windows x64**, abra o executável, escolha **Configurar o bemtevi** e clique em
**Testar sem chave**. A demonstração offline usa uma tela simulada. O instalador inclui Python, Tk e
o núcleo nativo. A voz é um extra opcional da instalação Python.

Para testar esta árvore, rode `uv sync --locked --extra dev` e depois `uv run --no-sync bemtevi onboard`.
No **Hermes**, escolha o plugin nativo em **Integrações**. Ele inicia seu próprio servidor MCP via stdio.
Reabra o Hermes Desktop. O cadastro direto em `mcp_servers` é uma alternativa separada.

- [Conheça a interface](docs/interface.md) · [Primeiro uso e retomada](docs/first-run.md) · [Instalador Windows e validações](docs/windows-release.md)
- [Trabalhar em dois monitores](docs/background.md) · [Reproduzir os benchmarks](evals/README.md)

**Cursor próprio por padrão.** Cliques, arrastos, rolagem, texto e teclas usam a janela de destino.
Se ela recusar um comando, o lote para e o mouse e o teclado físicos continuam livres.
O atalho local `--foreground` permite compartilhar os dispositivos nessa execução. Confira o modo com
`bemtevi doctor --offline`. [Teste do cursor e desenho pelo Terra](docs/paint-comparison.md).

![Barra de conversa do bemtevi com sugestões editáveis e perfil Hermes de demonstração](docs/media/popup.png)

<details>
<summary>Histórico das versões até 0.23.1</summary>

## Novidades da v0.23.1 — brilho do cursor amarelo, desenho com o cursor próprio no Paint e proteção contra conflito de cliques

- **Cursor com brilho amarelo**: a seta azul-marinho agora tem rim dourado e halo amarelo quente (`rgba(255,196,70)`), mantendo a discrição no claro/escuro — sem rótulos nem ondas.
- **Cliques do bemtevi não conflitam mais com os seus**: cliques/arrasto/roda físicos no monitor do agente pausam/abortam o agente mesmo no cursor próprio; antes de agir há uma janela de silêncio (`safety.human_quiet_ms=250`) e, se você continuar usando mouse/teclado, a ação é adiada (`safety.human_guard_max_wait_ms=800`) e o lote `bemtevi_act` cancela o resto. No fallback físico, qualquer movimento do mouse aborta e devolve cursor/foco; no outro monitor (co-work) você continua livre.
- **Paint nessa versão histórica.** O desenho do gato usou o mouse físico. A seta do Windows ficava escondida durante o gesto. No código atual, uma recusa do Paint interrompe o lote por padrão.
- **Hermes CU Bench v2 — gato no MS Paint real**: `evals/paint_cat_task.py` abre um PNG 1000×700 no `mspaint.exe` com a referência ao lado (janela Tk estática, sem navegador), o agente desenha com `drag` e salva com Ctrl+S; rubrica raster `paint-cat-raster-v1` (8 critérios) e artefatos PNG/screenshot. Rodada limpa: **1/1 · 8/8 · 118,5 s · 20 chamadas · $0,0784** (artefato `docs/benchmarks/artifacts/draw_cat_f175a832db98.png`, JSON `2026-12-23-hermes-cu-draw-cat-v2.json`). Contra o Hermes publicado no Excalidraw (132,1 s / 18 chamadas / Astra Low / Linux X11), o tempo ficou próximo, mas não é maçã-com-maçã; as tarefas de escritório v2 (10 linhas, 12 faturas, 8 linhas/6 células) ficam para uma rodada limpa separada. Detalhes em [`docs/hermes-bench.md`](docs/hermes-bench.md).
- **Testes/versão**: **484 testes passando**, `ruff` limpo; wheel `bemtevi-0.23.1-py3-none-any.whl`.

## Novidades da v0.23.0 — cursor azul-marinho sem rótulos/ondas (~146 fps), liberdade multi-monitor e Hermes CU Bench

- **Cursor redesenhado**: ponteiro **azul-marinho arredondado** com brilho ciano e sombra suave (só o ponteiro, sem balão). Renderizado com alpha por pixel (`UpdateLayeredWindow`) na mesma janela Tk persistente, click-through e excluído da captura. **Sem mensagens ao lado do cursor** (“clique”, “digitando”, “bemtevi” etc.) e **sem ondas/anel/ripple/halo** ou HUDs automáticos — ficam só o movimento e as anotações explícitas (`point`/`callout`/`circle`/`highlight`) + confirmação. Movimento minimum-jerk + Fitts com tick de 5 ms, inclinação suave pela velocidade, squash no clique (0,90→1,0) e respiração discreta. Medido: **146/150 fps** (145 fps sob carga do Tk), **1 única janela em 7 movimentos**.
- **Liberdade multi-monitor**: o bemtevi fica **fixado ao monitor/janela dele** (`core/affinity.py`): se você clicar ou digitar no outro monitor, ele continua onde estava. O escopo de entrada por monitor evita que seu teclado/mouse no outro monitor pause ou aborte o agente (Esc×2, PTT e Enter/Esc de confirmação seguem globais). Na lane do cursor próprio, `type` tenta **digitação em background sem roubar foco** e restaura a janela do humano quando o foco é inevitável; se um clique em background falhar com você no outro monitor, o fallback físico é **adiado** em vez de puxar seu mouse (`desktop.own_cursor_fallback=auto|always|never`). Novas chaves: `desktop.monitor_isolation=true`, `desktop.monitor_isolation_ttl_s=120`, `desktop.background_typing=true`, `desktop.focus_restore=true`, `safety.input_scope="monitor"`; no MCP, `bemtevi_observe/act(..., rebind=true)` para seguir você quando quiser; `bemtevi doctor` mostra monitores e isolamento. Validado ao vivo com Notepad + outra janela em primeiro plano no outro monitor (digitação via `WM_CHAR` sem roubar foco e retorno do foco no fallback).
- **Hermes CU Bench**: `evals/hermes_cu_bench.py` espelha as tarefas do PR #173479 do Hermes Agent (`returns`, `browser_editor`, `spreadsheet`, `draw_cat`) num app local determinístico, com o motor OpenCode real + plugin bemtevi (perfil `fast`). Rodada 1 trial/tarefa: **4/4**; 3 de escritório em **45,0 s / 17 chamadas / $0,022** vs **159,4 s / 37 chamadas / $0,989** publicados pelo Hermes (Astra Low, Linux X11 privado); gato **23,1 s / 8 chamadas** (canvas local, rubrica 8/8) vs **132,1 s / 18 chamadas** (Excalidraw). **Não é comparação maçã-com-maçã** (modelo, SO, fixtures e dificuldade diferentes; 1 trial); micro de driver nosso: 1 571 ms (3 cliques + releitura UIA, não ponta a ponta). Detalhes e ressalvas em [`docs/hermes-bench.md`](docs/hermes-bench.md); plano futuro de PR ao Hermes (não iniciado) em [`docs/hermes-pr-plan.md`](docs/hermes-pr-plan.md).
- **Testes/versão**: **409 testes passando**, `ruff` limpo; wheel `bemtevi-0.23.0-py3-none-any.whl`.

## Novidades da v0.22.0 — pré-observação no prompt, modelo fast (~1,2 s de resposta), cursor humano-rápido (Fitts + minimum-jerk)

- **Pré-observação no primeiro prompt** (`engines.py`, `popup.py`): o popup captura a tela + elementos `#N` antes de lançar o OpenCode e anexa o JPEG (`-f`) e a observação ao prompt (`[TELA INICIAL JÁ ANEXADA]`); o modelo começa direto em `bemtevi_act`, sem a 1ª ida de `bemtevi_observe` (~82–87 ms de captura; config `popup.opencode_preobserve`). O `find_exe` agora desembrulha shims `.cmd` do npm para o `.exe` real — evita o cmd.exe quebrar com aspas/`&` da observação.
- **Modelo `deepseek-v4.1-flash-fast`**: matriz de TTFT (`evals/ttft_bench.py`) deu ~608 ms texto / ~690 ms com imagem vs ~1130 / ~1743 ms do flash low. O novo perfil `fast` do Reflex Bench usa esse modelo + pré-observação: **resposta-ação p50 2911 → 1196 ms** (2,43×; média 2,58×), TTFT 2112 → 1117 ms, tempo/tarefa p50 23,5 → 15,4 s (média −34%), sucesso 6/6 (rodada 18/18 válida). Contra o Skydive (17×/26× e ~5,5× publicados em OSWorld 2.1) ainda estamos atrás no múltiplo, mas o ganho é bem maior que a v0.21.1 e não é comparação maçã-com-maçã.
- **Cursor humano-rápido** (`AgentCursor`): trajetória **minimum-jerk** + duração por **lei de Fitts** (pelo tamanho do alvo) + arco suave, feedback de pressão no clique (seta 0,88× + anel) e movimento nativo `SetWindowPos` com fallback Tk. Medido: **125 fps** isolado e **sob carga do Tk**, 1 única janela em 7 movimentos, continuidade do alvo anterior; ~82 ms de captura da pré-observação.
- **Dive e Live**: perfil `dive` (`bemtevi run --json --max-turns 24`, métricas do journal) pilotado: 3/3 nos dois pilotos (Dive+flash p50 11,4 s / resposta 2516 ms; Dive+flash-fast p50 25,5 s / resposta 1550 ms; 1 trial, amostra mínima, sem vencedor claro vs OpenCode `fast`), em `docs/benchmarks/2026-12-22-dive-pilot-v0.22.0.json` e `2026-12-22-dive-fast-pilot-v0.22.0.json`; servidor quente descartado (bug de streaming no CLI 1.19.6); Live realtime não medido (sem chave Gemini/OpenAI/Qwen — só fake offline).
- **Testes/versão**: **370 testes passando**, `ruff` limpo; wheel `bemtevi-0.22.0-py3-none-any.whl`.

## Novidades da v0.21.1 — cursor único e fluido (~136 fps) + Reflex Bench reexecutado (12/12)

- **Cursor do agente persistente e fluido** (`core/annotations.py`, `AgentCursor`): antes cada movimento criava **uma nova janela Tk** e a animava com `after(8)` (~65 fps de teto medido) e o TTL destruía o cursor — então ele "respawnava" a cada clique. Agora existe **uma única Toplevel persistente**, animação analítica por tempo (ease cúbico + arco suave) com retarget sem salto no meio do voo, ticks de 7 ms (~140 Hz) com timer de 1 ms balanceado, rótulo atualizado no mesmo canvas e pulso de chegada. Medido: **136/131 fps** e **1 janela após 6 movimentos** (antes: 6 janelas; teto ~65 fps).
- **Executor lembra onde o cursor está** (`core/executor.py`): a primeira ação ainda parte do ponteiro humano, mas as seguintes partem da **última posição do cursor do agente** (`from_x/from_y`), com duração calculada pela distância real; arrasto continua até o ponto de soltura. O ponteiro físico não é mais o ponto de partida de cada ação.
- **Reflex Bench reforçado e reexecutado** (`evals/reflex_bench.py`): handshake `ready` da página, título exato + primeiro plano antes do motor, vigia que mata o motor se a janela sumir e fechamento que só mata a árvore do navegador lançado → **12/12 execuções válidas**, 6/6 sucesso em cada perfil. Resultado (v0.20.2 → v0.21.1): resposta-ação p50 **2981 → 2636 ms** (−11,6%; média −15,2%, 1,18×), passos 4,33 → 3,83, tokens de raciocínio **6856 → 3416** (−50%), contexto final −17,8%, tempo/tarefa p50 16,3 → 15,1 s (média −13,3%), TTFT ~igual; legenda 3,1% → 100%; **micro_cursor** 136 fps/1 janela. Contra o Skydive (OSWorld 2.1: 17×/26× resposta, ~5,5× tempo): ganho local real, mas modesto e não comparável em absoluto — ver [`docs/reflex-bench.md`](docs/reflex-bench.md).
- **Testes/versão**: **330 testes passando**, `ruff` limpo; wheel `bemtevi-0.21.1-py3-none-any.whl`.

## Novidades da v0.21.0 — reflexos mais rápidos + respostas grandes na tela e em linguagem simples (ELI5)

- **Reflexos mais rápidos no motor OpenCode**: o plugin agora **compacta o histórico antigo antes de cada chamada ao modelo** (`context.js`, hook `experimental.chat.messages.transform`): mantém os 2 resultados de ferramenta mais recentes com screenshot e tira as imagens/observações velhas dos anteriores. O `opencode run` também passa **`--variant low`** por padrão (`popup.opencode_variant`), cortando o raciocínio longo antes de cada clique. Medido: 5 observações + resposta em 11,7 s, com passos de 1,2–1,8 s e contexto parado em ~8 k tokens (antes crescia ~2,8 k/passo e os passos chegavam a 8–10 s).
- **Prompt de reflexo**: o agente é instruído a **encadear 2–6 comandos previsíveis no mesmo `bemtevi_act`** (ex.: `click A → wait 250 → click B → press esc`) com waits curtos, em vez de um clique por chamada. A skill do checkout fonte agora é copiada certa para o motor.
- **Saída simples (estilo ELI5)**: `say`, `callout`, `done` e a resposta final seguem a explicação simples — resposta em 1 frase, palavras do dia a dia, 3–6 bullets curtos, próximo passo no fim.
- **Legenda grande cabe na tela**: com `popup.caption_autofit=true`, respostas grandes **alargam até a área útil do monitor, crescem em altura e só então reduzem a fonte** (até 11 px) em vez de mostrar só as últimas 4 linhas. A legenda grande fica no topo-centro e não bloqueia os cliques do agente (`set_popup_clickthrough` cobre os overlays).
- **Benchmark local + pesquisa**: `evals/reflex_bench.py` (Reflex Bench) mede `before` (v0.20.2) × `after` (v0.21.0) com o mesmo modelo em 3 tarefas locais determinísticas — tempo de resposta da ação, tempo/sucesso por tarefa, passos, tokens e contexto — além de um microbench da legenda; a pesquisa dos benchmarks do Skydive e concorrentes (OSWorld 2.1, WindowsAgentArena, Skydive‑Arena…) e os resultados estão em [`docs/reflex-bench.md`](docs/reflex-bench.md). O exemplo do prompt agora usa `\n` literal entre comandos (antes o `split()` virava espaços e o modelo colava tudo num comando inválido). **Resultado (execuções válidas):** resposta-ação p50 2203→2030 ms (-7,9%), passos 6,17→5,2, raciocínio 360→206 tokens/execução, contexto final 12,9k→8,5k tokens, tempo/tarefa p50 25,8→20,3 s (média empatada); legenda 3,1%→100% do texto visível.
- **Testes/versão**: **314 testes passando**, `ruff` limpo; wheel `bemtevi-0.21.0-py3-none-any.whl`.

## Novidades da v0.20.2 — OpenCode e Hermes Agent não aparecem mais como “parcial”

- **Causa**: o estado “instalado” em Configurações → Integrações só olhava skill + entrada **MCP legada**; como o setup nativo instala plugin e remove o MCP antigo, OpenCode e Hermes ficavam em “parcial” mesmo funcionando.
- **Correção**: `integration_status()` ganhou `hermes_enabled` e `*_ready` (skill + MCP legado **ou** plugin nativo; Hermes exige o plugin listado em `plugins.enabled`); `integration_state()` usa isso e o checkbox já vem marcado; `bemtevi doctor` mostra `habilitado=sim/não`.
- **Hermes sem `HERMES_HOME`**: o status/configuração agora usa o **perfil ativo** do Hermes Desktop (`operator` via `active-profile.json`) em vez de `~/.hermes`.
- **Testes/versão**: novo `tests/test_integration_status.py`; **303 testes passando**, wheel `bemtevi-0.20.2-py3-none-any.whl`.

## Novidades da v0.20.1 — salvar Configurações não trava mais o app

- **Bug corrigido**: clicar em **Salvar** nas Configurações congelava a janela porque a configuração das integrações rodava na thread do Tk e chamava `hermes plugins enable bemtevi` de forma síncrona (~10 s).
- **Agora é assíncrono**: o botão mostra **“Salvando…”** (desabilitado, cursor de espera) e o app continua respondendo; ao terminar, o resumo aparece e a tela aplica o idioma/reabre se preciso. Se o plugin do Hermes já estava habilitado, nem chama o CLI (0,018 s vs ~10 s).
- **Testes/versão**: novo `tests/test_save_async.py` + asserções de UI responsiva nos testes Tk; **300 testes passando**, wheel `bemtevi-0.20.1-py3-none-any.whl`.

## Novidades da v0.20.0 — bemtevi em 3 idiomas (Português, English, Español) com troca nas Configurações

- **Multi-idioma de verdade (PT/EN/ES)**: popup (status, chips, confirmações, botões, menus, mini, voz, live, erros), Configurações/onboarding (modelos, dicas, segurança, integrações, perfil Hermes, resumos) e mensagens do executor/política/runtime agora falam o idioma escolhido em `ui.language`.
- **Trocar o idioma nas Configurações**: **Configurações → Segurança & visual → Idioma** → `Português (BR)` · `English` · `Español` → **Salvar**. A tela de Configurações recarrega na hora no idioma novo e o popup atualiza seus rótulos/menus na hora; feche e reabra o bemtevi para aplicar o tema/idioma em todo o app (o resumo avisa).
- **Testes/versão**: novo `tests/test_i18n.py` (tr3/catálogo + fluxo Tk completo trocando para Español dentro das Configurações); **299 testes passando**, wheel `bemtevi-0.20.0-py3-none-any.whl`.

## Novidades da v0.19.0 — cursor próprio do agente (seu mouse fica livre) + Parar de verdade

- **Cursor próprio.** A seta indica o alvo do agente. Veja a [política atual de entrada](docs/background.md) para entender quando uma ação pode usar dispositivos físicos.
- **Seu mouse continua seu**: com o cursor próprio, mexer o mouse **não pausa** mais o agente (o takeover por mouse fica desligado por padrão; controle em `safety.takeover_on_mouse`). Quem pausa é o **teclado** físico, como antes.
- **Parar funciona de verdade**: o botão **Parar** (e `Esc`, bandeja, fechar) agora mata a **árvore inteira** do motor (shim `.CMD` → `opencode.exe` → bridge MCP), não só o wrapper; o popup mostra “parando…”, tem watchdog de 1,5 s e nunca fica preso em “ocupado”. O PID do popup é protegido mesmo quando ele nasceu como filho do bridge MCP.
- **Testes/versão**: **297 testes passando**, `ruff` limpo (novos `tests/test_stop_tree.py` e casos de cursor próprio/fallback/hover/takeover em `tests/test_agent_cursor.py`); wheel `bemtevi-0.19.0-py3-none-any.whl`.

## Novidades da v0.18.1 — engrenagem ⚙ também na pílula mini

- **Pílula mini com engrenagem**: o chat minúsculo agora tem **⚙** à direita dos ícones — campo de texto · 🎤 microfone · ↑ enviar · 💬 conversa · **⚙ configurações**. Um clique na engrenagem abre as Configurações dentro do app (a pílula expande para a tela embutida; `Fechar`/`Esc` volta para a Conversa).
- **Ícone vetorial**: `bar_ui.gear_icon(26)` desenha a engrenagem no mesmo estilo circular dos outros ícones, sem depender de fonte. Larguras da pílula ajustadas para 4 ícones (`MINI_CHROME_W` 148; base ~228 px; teto `popup.mini_width` = 420).
- **Testes/versão**: ícone da engrenagem, nova largura da pílula e fluxo de abrir Configurações pela pílula mini no teste Tk; **289 testes passando**, wheel `bemtevi-0.18.1-py3-none-any.whl`.

## Novidades da v0.18.0 — Configurações dentro do app: engrenagem ⚙ na barra do chat

- **Engrenagem ⚙ na barra do chat**: botão novo ao lado do `⋯` (depois de velocidade, motor e Conversa/Recolher). Um clique abre as **Configurações dentro do próprio bemtevi** — mesma janela, sem janela separada.
- **Tela de Configurações embutida (`onboard.py::SetupApp` com `embedded=True` + `popup.py`)**: a janela cresce para até 960×660 e mostra **Modelo**, **Segurança & visual**, **Integrações** (com o seletor de perfil Hermes) e **Pronto**; **Salvar** aplica já no próximo turno (modelo, modo de segurança, perfil Hermes, integrações, velocidade), **Fechar**/`Esc` volta para a conversa. Tema e idioma valem ao reabrir o app (a própria tela avisa).
- **Em todo lugar**: menu `⋯ → Configurações…`, botão direito do orbe, bandeja e `bemtevi settings` abrem a mesma tela dentro do app quando ele está rodando (o CLI só abre a janela própria se o popup não estiver aberto).
- **Testes/versão**: glifo real da engrenagem (Segoe UI Symbol), rota do `bemtevi settings` e fluxo completo da engrenagem até salvar/fechar (Tk); **288 testes passando**, wheel `bemtevi-0.18.0-py3-none-any.whl`.

## Novidades da v0.17.1 — atalho do app abre a Conversa expandida mesmo com o popup já aberto

- **Atalho/ícone do bemtevi sempre abre a Conversa (`cli.py`, `popup.py`)**: `bemtevi popup --show --expanded` com um popup já rodando no mini/orbe agora envia o verbo de controle `expand` e expande a Conversa no mesmo processo (antes só revelava o mini e ignorava `--expanded`). Sem popup rodando, sobe normalmente com `--expanded`. Verificado ao vivo pelo atalho do Desktop (`mini=1` → clique no ícone → mesmo PID `expanded=1 mini=0`).
- **Testes/versão**: novo `test_cmd_popup_show_expanded_reuses_running_popup`; **285 testes passando**, wheel `bemtevi-0.17.1-py3-none-any.whl`.

## Novidades da v0.17.0 — o agente ignora o próprio popup (cliques que falhavam) + escolha do perfil Hermes nas Configurações

- **Cliques que falhavam quando o chat cobria a tela (`core/windows.py`, `core/desktop.py`, `popup.py`)**: a causa era o próprio popup sempre-no-topo. Ao abrir o chat (ocupando metade da tela), a janela “em foco” para a observação podia ser o popup do bemtevi e o clique físico do agente era engolido por ele (`click #51 · FAILED (ação interrompida…)` / `DENIED (elemento #51 não existe na observação atual)`). Agora:
  - `WindowsDesktop.observe()` usa `app_foreground_window()` — pula janelas do próprio bemtevi (PID do popup lido de `popup.json` + PID atual) e mostra o app de verdade que está em foco — e `list_windows()` exclui esses PIDs.
  - Toda ação de mouse/teclado (`click`, `move`, `drag`, `scroll`, `type_text`, `press`) roda com `set_popup_clickthrough(True)` (`WS_EX_TRANSPARENT` no HWND principal do popup) e restaura no `finally`: o clique atravessa o chat e atinge o app atrás dele, sem o popup roubar o evento.
  - Depois de enviar pelo popup, `_yield_focus_to_app()` devolve o foco (`bring_to_front`) para a janela do app embaixo do popup.
- **`focus`/`open` no meio de um lote (`mcp_server.py`)**: se as linhas seguintes usam `#N`, o servidor refaz a observação com UIA uma vez depois de `focus`/`open` para os refs valerem na janela nova; sem `#N`, continua sem reobservar.
- **Perfil Hermes escolhido nas Configurações (`onboard.py`, `core/hermes_profile.py`, `popup.py`, `config.py`)**: em **Configurações → Integrações** há o seletor **Perfil do Hermes (motor Hermes)** com **Automático** (segue o perfil ativo do Hermes Desktop) ou um dos perfis do usuário (ex.: `operator`, `entrack-coder`, …; o ativo agora vem marcado). Grava `popup.hermes_profile` no `config.toml`; o popup lê do disco a cada turno e prioriza `--hermes-home` explícito → escolha das Configurações `(escolhido)` → detecção automática `(auto)`. Trocar o perfil reinicia a sessão interna do Hermes e a escolha vale já no próximo turno.
- **Testes/versão**: novo `tests/test_popup_guard.py` + novos casos em `tests/test_hermes_profile.py` e `tests/test_misc.py`; **284 testes passando**, `ruff` limpo; wheel `bemtevi-0.17.0-py3-none-any.whl`.

## Novidades da v0.16.0 — perfil Hermes identificado automaticamente + ícone próprio do bemtevi (app no Desktop/Menu Iniciar)

- **Hermes: perfil ativo detectado sozinho (`core/hermes_profile.py`)**: ao usar o motor Hermes no popup (ou `--engine hermes` sem `--hermes-home`), o bemtevi identifica o perfil automaticamente nesta ordem: `--hermes-home` explícito (botão do Hermes Desktop) → `HERMES_HOME` quando aponta para um perfil concreto → `%APPDATA%\Hermes\active-profile.json` (perfil ativo do Hermes Desktop, ex.: `operator`) → arquivo fixo `active_profile` → perfil padrão → perfil modificado mais recentemente. O perfil aparece no status (`hermes_profile=operator`), no contexto (`Hermes · <projeto> · operator`) e na nota ao trocar de motor (`— motor: Hermes · perfil operator (auto) —`); se o perfil ativo mudar entre turnos, a sessão interna do Hermes é reiniciada e passa a usar o novo `HERMES_HOME`. O botão do Hermes Desktop continua mandando o perfil explícito e vence a detecção. Confirmado ao vivo: com `HERMES_HOME` apontando para a raiz e `active-profile.json` = `operator`, o popup subiu com `hermes_home=...\profiles\operator` e `hermes_profile=operator`.
- **Ícone próprio como app (`bemtevi shortcut --desktop`)**: o atalho agora abre o bemtevi como aplicativo de verdade — `bemteviw popup --show --expanded` (abre a **Conversa expandida**, e `Recolher` volta ao orbe), com ícone `bemtevi.ico` gerado do orbe/ícone do app, descrição e janela normal. Já criei os dois atalhos nesta máquina: **Área de Trabalho** (`bemtevi.lnk`) e **Menu Iniciar → Programas**; dá para fixar na barra de tarefas. Não depende de abrir pelo OpenCode ou Hermes Desktop.
- **Testes/versão**: novo `tests/test_hermes_profile.py` (prioridade da detecção com Desktop ativo, `HERMES_HOME` concreto vs raiz, arquivo fixo, perfil padrão, mais recente; auto-detecção no popup + reset de sessão ao trocar de perfil + respeito ao `--hermes-home` explícito); **275 testes passando**; wheel `bemtevi-0.16.0-py3-none-any.whl`.

## Novidades da v0.15.0 — controle de velocidade: Fast / Normal / Slow (ritmo de mouse, teclado, scroll e legenda)

- **Três perfis de velocidade (`speed.profile = fast | normal | slow`)** em `core/speed.py`, aplicados ao vivo em todas as ações de desktop e na legenda:
  - **Fast (padrão)**: mantém os tempos afinados atuais — glide 70–190 ms (adaptativo), clique com hold de 12 ms, digitação 12 ms/char, drag 200–360 ms, scroll 16 ms/notch, tecla hold 18 ms, legenda 100 cps (catch-up 1400 cps).
  - **Normal**: glide ×1,45 (~100–276 ms), digitação 22 ms/char, clique hold 18 ms, drag ×1,45, scroll 26 ms/notch, tecla hold 26 ms, legenda 82/910 cps — fluido e mais “humano”.
  - **Slow**: glide ×2,0 (~140–380 ms), digitação 36 ms/char, clique hold 30 ms, drag ×2,0, scroll 42 ms/notch, tecla hold 38 ms, legenda 62/630 cps e dwell +15% — ritmo deliberado para assistir/ensinar.
- **Controles para o usuário**:
  - **Pílula de velocidade no cabeçalho da Conversa** (`Fast` / `Normal` / `Slow`): clique esquerdo alterna na ordem Fast → Normal → Slow.
  - **Submenu `Velocidade`** no menu `⋯`, no menu de botão direito do orbe e no menu da bandeja (rádios com check no perfil atual).
  - **Canal de controle** `speed` (ex.: `popup_control("speed normal")`, `popup_control("speed")` devolve `ok fast`) e status do popup com `speed=fast`.
  - **Config/CLI**: `bemtevi config set speed.profile slow` (aceita aliases `rapido`/`medio`/`lento`/`medium`); o popup salva a escolha em `config.toml` e o bridge MCP sincroniza o perfil do disco a cada `bemtevi_act`/`bemtevi_run_task`, então a mudança vale já na próxima ação do agente mesmo com o processo MCP aberto.
- **Onde aplica**: `Executor` (glide do ponteiro, cursor overlay, intervalo de digitação, drag), `core/act.py` (hold de clique, gap de duplo clique, pausas de drag, passos de scroll, hold/gaps de tecla, digitação direta), `CaptionOverlay` (cps, catch-up e dwell, com `reload_speed()` ao vivo) e Dive/instantâneos usam o mesmo Executor. `wait` explícito do modelo não é alterado.
- **Testes/versão**: **273 testes passando** (novo `tests/test_speed_profiles.py`: aliases, ordem dos perfis, timings do Executor/cursor/digitação, reload da legenda, sync do disco e `_set_speed_profile`/cycle do popup); wheel `bemtevi-0.15.0-py3-none-any.whl`.

## Novidades da v0.14.1 — Skydive completo: pesquisar é abrir aba e digitar como uma pessoa

- **Receitas humanas no contrato e nas ferramentas**: o prompt `[MODO BEMTEVI ATIVADO]`, as descrições das ferramentas (plugin OpenCode, plugin Hermes e servidor MCP/Claude Code) e a skill `bemtevi` agora ensinam explicitamente o comportamento de pessoa usando o PC: **pesquisar = `press ctrl+t` → `press ctrl+l` → `type "termo"` → `press enter` → `wait 900`**, depois observar, clicar/rolar/ler os resultados e só então responder — nunca pesquisa de memória nem `webfetch`. Também: abrir site (`ctrl+l` + URL), abrir app (`open`/Iniciar), trocar guia/janela, preencher formulários, achar texto (`ctrl+f`) e confirmar cada passo pela tela.
- **Continuidade**: o motor OpenCode isolado segue com `webfetch`, `websearch`, `skill`, `bash`, `read`, `edit` etc. negados (só ferramentas `bemtevi_*` habilitadas) e o modelo configurado (DeepSeek com reasoning em `roles.planner`/`popup.opencode_model`) continua o mesmo — nada de trocar o cérebro, só o jeito de usar as mãos.
- **Skill atualizada**: `skills/bemtevi/SKILL.md` ganhou a seção **“Estilo Skydive: use o PC como uma pessoa (receitas)”** e a regra de lotes 2–6 comandos com `wait 300–900`; o wheel embute a skill nova em `bemtevi/resources/SKILL.md`. **267 testes passando**; wheel `bemtevi-0.14.1-py3-none-any.whl`.

## Novidades da v0.14.0 — computer use de verdade: cliques funcionando, só ferramentas bemtevi_* e menos lag

- **Cliques voltaram a funcionar de verdade (bug crítico corrigido)**: o monitor de entrada física dos hooks carimbava `last_activity_ts` com `time.time()` (relógio epoch) enquanto o `Executor._abort_check` compara com `time.perf_counter()` (relógio monotônico). Resultado: depois de qualquer input físico anterior, **todo** `click`/`move`/`drag`/`type` abortava na hora com “ação interrompida (entrada física do usuário ou alvo não respondeu)” — e o agente caía para teclado/`webfetch`. Agora os dois usam `perf_counter()`. Além disso `safety.takeover_move_px` (padrão **6 px**) passou a valer: tremor/jiro do mouse abaixo de 6 px não aborta mais a ação; cliques de botão, teclado e scroll contam na hora.
- **Só computer use estilo Skydive no motor OpenCode**: a config isolada `bemtevi-engine/opencode/opencode.json` agora nega (`permission: deny`) as ferramentas nativas de código/web/skill — `webfetch`, `websearch`, `skill`, `read`, `edit`, `glob`, `grep`, `list`, `bash`, `task`, `todowrite`, `question`, `lsp` — deixando habilitadas **apenas** `bemtevi_observe`, `bemtevi_act`, `bemtevi_run_task`, `bemtevi_task_status`, `bemtevi_stop`, `bemtevi_set_mode`, `bemtevi_models`, `bemtevi_confirm` e `bemtevi_popup` (confirmado com `opencode debug agent build`). O prompt `[MODO BEMTEVI ATIVADO]` ficou mais firme: olhar a tela e **agir no PC** (cliques, digitação, atalhos), sempre `observe → act`, lotes de 2–6 comandos com waits curtos (200–600 ms), preferir `#N`, nunca trocar a ação por `webfetch`/skills/terminal, e mostrar o resultado com `say`/`callout` curtos.
- **Menos lag no primeiro tool call**: o plugin OpenCode agora **pré-aquece** o processo persistente `bemtevi mcp` ao carregar (`mcp.ensure()` no `setup` V2 e no `server` V1), em paralelo com o raciocínio do modelo. Como cada `opencode run` cria um processo novo, isso esconde o cold start de ~1,3–2 s do bridge Python em todo turno.
- **`bemtevi_act` sem UIA repetido**: removidas as reobservações intermediárias após cada comando; a observação inicial só enumera a árvore de UI Automation (~0,24 s na janela testada) quando o lote referencia `#N` — lotes só de coordenadas/anotações partem de uma observação leve (~1 ms). Cada chamada faz no máximo 2 observações (inicial leve + final fresca com screenshot/elementos). Medido: `say` + `wait 50` caiu de 0,42 s para **0,25 s**; `wait 100` de 0,51 s para **0,37 s**; cada ação intermediária economiza ~0,25 s.
- **HUD sem bloquear a ação**: `RemoteHud.status/annotate/log/say` viraram **fire-and-forget** enfileirados para uma thread remetente (sem esperar o pump Tk do popup nem o jitter de loopback por chamada; ordem preservada com flush antes de `ask_confirm`), conexão direta `AF_INET` (sem `getaddrinfo`, ~10–25 ms no Windows) e backlog do servidor de controle 8 → 32.
- **Legenda mais ágil**: `popup.caption_cps` 85 → **100**, `popup.caption_catchup_cps` 620 → **1400**, limiares de catch-up 160/48 caracteres (taxa intermediária 360 cps) — respostas longas que chegam de uma vez terminam de digitar bem mais rápido sem perder o efeito Skydive de máquina de escrever. Migração schema 16 (só altera quem ainda estava nos defaults antigos).
- **Testes/versão**: **266 testes passando** (novos: `test_input_monitor_uses_perf_counter_clock_and_move_threshold`, `test_mcp_act_uses_minimal_observations`; atualizados prompts/permissões do motor OpenCode e migração schema 16); wheel `bemtevi-0.14.0-py3-none-any.whl`.

## Novidades da v0.13.2 — pílula do mini mais enxuta, um pouco mais comprida e com ar entre ela e o orbe

- **Pílula mais magra e comprida**: altura 46 → **40 px** (raio 20), botões circulares 28 → 26 px e campo de texto com 28 px de altura; largura inicial ~184 → **~200 px** (`MINI_MIN_INPUT_PX = 80`) e o crescimento acompanha o texto em passos de 4 px até `popup.mini_width = 420`, como antes.
- **Respiro entre o orbe e a pílula**: o vão subiu de 4 para **8 px** (`MINI_ORB_GAP = 8`) para os dois não parecerem PNGs colados/sobrepostos; altura total do conjunto 88 px (orbe 40 + vão 8 + pílula 40; `popup.mini_height` padrão 88, migração schema 15 converte 90 → 88 mantendo escolhas explícitas). O orbe continua idêntico ao ícone da barra de tarefas.
- **264 testes passando**; wheel `bemtevi-0.13.2-py3-none-any.whl`.

## Novidades da v0.13.1 — orbe flutuante idêntico ao ícone da barra de tarefas

- **Orbe do mini sem “barras pretas”**: o badge flutuante agora usa exatamente o mesmo desenho do ícone da barra de tarefas (`bar_ui.app_icon`): disco escuro + **anel âmbar** na borda + orbe amarelo brilhante com highlight (sem os anéis cinzas/extras do badge antigo). O contorno externo é binário no transparentcolor (sem franja), com respiração bem sutil de ±2,5% e cores por estado (âmbar ocioso/trabalhando, laranja ouvindo, branco confirmando, verde ok, vermelho erro, cinza pausado). **264 testes passando**; wheel `bemtevi-0.13.1-py3-none-any.whl`.

## Novidades da v0.13.0 — mini chat estilo Skydive: orbe em cima, pílula minúscula que cresce com o input e aparece no hover/clique; legenda ajustável e sem anotações pinadas

- **Dois modos só: mini ou Conversa expandida (a barra compacta 780×124 deixou de existir)**: o antigo modo “barra compacta” e o botão `mini` do cabeçalho foram removidos. Agora o popup vive em **mini** (orbe; passar o mouse ou clicar revela a pílula minúscula) ou na **Conversa expandida** (drawer com histórico + composer). O ícone de balão na pílula abre a conversa expandida; `Recolher` no cabeçalho dela volta direto para o orbe (sem passar por barra intermediária), e a posição do orbe é restaurada exatamente onde estava (a menos que você tenha arrastado a janela grande). `--expanded` (ou `popup.mini = false`) já abre a conversa expandida. Dentro do mini, `Esc` fecha a pílula revelada antes de esconder o orbe.
- **Mini chat é o padrão (`popup.mini = true`) e vira uma unidade só, móvel, com a cara do Skydive**: o orbe âmbar (badge circular de 40 px, sem franja escura em fundo claro) flutua **em cima** de uma pílula de conversa **minúscula** (~184 px de largura, 46 px de altura) — `Digite…` + botões circulares de microfone, enviar e conversa (balão de fala que abre a barra grande com o histórico). Ele **só aparece quando você passa o mouse por cima do orbe ou clica nele**; clicar fixa a pílula e foca o input; arrastar move a unidade inteira; tirar o mouse (com a pílula vazia e sem foco) ou clicar fora colapsa de volta para só o orbe.
- **A pílula acompanha o tamanho do que você digita**: começa pequena (≈184 px) e cresce em passos de 4 px conforme o texto aumenta, até `popup.mini_width = 420` (configurável); ao apagar, encolhe de volta. O orbe fica ancorado no topo/centro (a janela cresce para baixo e para os lados sem o orbe sair do lugar). Enquanto ouve/transcreve, o campo vira uma **onda animada** de 6 barras (sem texto), como no modo voz do Skydive/OpenAI.
- **Saída (legenda) junto da bolinha/chat**: a bolha de resposta em typewriter agora sai **logo abaixo da unidade mini** — embaixo do orbe quando colapsado, embaixo da pílula quando aberto (e ela acompanha o arrasto em tempo real, sempre centralizada). Na barra grande/drawer continua no topo-centro; com o drawer expandido a legenda some para não cobrir o transcript (que já mostra a resposta).
- **Legenda redimensionável**: arraste a alça no canto inferior direito da bolha (horizontal = largura; vertical = tamanho da fonte) ou use a roda do mouse sobre ela (fonte 11–28 px). O tamanho fica salvo em `popup.caption_width` e `popup.caption_font_px`; passar o mouse sobre a bolha pausa o fade e segurar no canto segura a leitura. Limites: largura 240–1100 px, fonte 11–28 px.
- **Nada de anotações pinadas de observação**: por padrão `overlay.annotations = off` — `callout`, `point` e `rect` deixam de ficar presos na tela (o texto de um `callout` vira legenda; efeitos transitórios de ação como ripple, halo, HUD de digitação/tecla/scroll e o rótulo no cursor continuam). Quem quiser o comportamento antigo usa `overlay.annotations = on`.
- **Orbe de presença topo-centro agora é opcional (`overlay.presence = off` por padrão)**: o orbe que respira vive dentro da unidade mini (reassível com `auto | always | off`); o cursor overlay some mais rápido (`overlay.cursor_ttl_s = 1.2`).
- **Migração automática e testes**: configs antigas (v0.12) são migradas uma vez (schema 14) — `popup.mini` vira `true`, `mini_height` 64→90, `overlay.presence` auto→off, `cursor_ttl_s` 4.0→1.2 — sem sobrescrever escolhas explícitas. Bug do início em mini sem posicionar a janela corrigido. **264 testes passando**; wheel `bemtevi-0.13.0-py3-none-any.whl`.

## Novidades da v0.12.0 — polish visual e de comportamento no estilo Skydive: legenda typewriter, orbe de presença e mais velocidade

- **Legenda de resposta estilo Skydive (`CaptionOverlay`, `core/skydive_ui.py`)**: uma única bolha escura arredondada no topo-centro do monitor, com texto revelado em **typewriter** (~85 cps, accelerates when backlog grows), **cursor branco piscando** no fim da linha, crescimento linha a linha até 4 linhas (as mais antigas rolam para fora), fade in/out e tempo de leitura proporcional ao texto. É independente da barra (continua aparecendo mesmo com a barra escondida), click-through e excluída das capturas — nunca duplica. Alimentada pelo streaming dos motores OpenCode/Hermes/Claude Code, pelo `say` do Dive e pelo `hud_say` das ferramentas nativas; também corrigimos o buffer do turno que era zerado a cada chip de ferramenta (texto antes de tool calls não some mais).
- **Orbe de presença `bemtevi` (`PresenceOrb`)**: orbe âmbar com brilho e respiração (28 quadros antialiasados, ~12 Hz) + rótulo `bemtevi` + ponto de estado no topo-centro do monitor enquanto o agente está trabalhando/ouvindo/confirmando/pausado. Fica âmbar durante o trabalho, laranja ouvindo, branco confirmando, cinza pausado, verde/vermelho em ok/erro. Configurável em `overlay.presence = auto | always | off`.
- **Barra e botões polidos**: botões do cabeçalho e do drawer viraram **pills arredondados antialiasados** (Pillow, estados normal/hover/perigo), cartão e campo de entrada com supersampling 3–4× e **cache de superfícies** (expandir/recolher e crescer o composer não recalculam mais a imagem inteira), brilho interno sutil e menu `⋯` com três pontos desenhados.
- **Botão `mini` (pílula de 420×64)**: o cabeçalho ganhou um botão **mini** que encolhe a barra para uma pílula pequena (orbe + status + botões `Barra` e `Conversa`), ancorada no mesmo rodapé; legenda e orbe continuam funcionando e o botão `Conversa` abre a barra grande com o **histórico da conversa**. A escolha persiste (`popup.mini`), clicar no corpo da pílula volta à barra normal, arrastar move, e dá para configurar `popup.mini_width`/`popup.mini_height`.
- **Overlay repaginado**: `callout` agora é um **balão escuro arredondado com selo numerado âmbar**, seta e anel no alvo (em vez do balão verde chapado); o halo pulsa suavemente em seno a 25 Hz (não pisca mais em dois estados); o ripple ficou click-through e excluído de captura; o rótulo do cursor amarelo virou uma **pílula escura com borda âmbar** que narra a ação (`clique em Salvar`, `digitando`, `arrastando`, `tecla ctrl+s`); HUDs de digitação/tecla/scroll/arrasto aparecem **antes/durante** a ação (a digitação revela o texto em tempo real; tecla/scroll/arrasto deixam de ser recibo pós-ação); o contador de callouts reseta quando todos expiram.
- **Mais rápido, comparável ao “fast mode” do Skydive**: glide do ponteiro adaptativo à distância (70–190 ms; 120 px ≈ **85–90 ms**, 400 px ≈ **132–140 ms**, antes 190 ms fixos), clique com hold real de 12 ms (mais confiável, ainda 12 ms), arrasto 200–360 ms (antes ~590 ms), digitação 12 ms/char (100 chars ≈ **1,22 s** vs 1,50 s) e abortável por takeover, tecla `ctrl+s` ~26 ms (antes ~43 ms), scroll 16 ms/notch (antes 30 ms), cursor overlay padrão 160 ms (antes 260 ms). No popup o pump roda a **16 ms** enquanto ocupado (antes 40 ms) e funde deltas de texto consecutivos; `prepare_opencode_engine` só reinstala o plugin quando a origem muda (**2,7 ms** quente vs copiar a cada turno); `RemoteHud` pula a sondagem `status` redundante e cacheia `popup.json` (uma conexão a menos por atualização de HUD).
- **Novas opções**: `overlay.presence`, `popup.caption_width`, `popup.caption_max_lines`, `popup.caption_cps`, `popup.caption_catchup_cps`, `popup.caption_top`, `popup.caption_dwell_s`, `safety.type_interval_ms`.
- **Pesquisa e benchmarks**: [`docs/research/skydive-xqc-stream-analysis.md`](docs/research/skydive-xqc-stream-analysis.md) (transcrição do stream do xQc + achados dos frames: orbe topo-centro, bolha de resposta com typewriter/caret, Model speed/Mouse speed no fast mode) e [`docs/benchmarks.md`](docs/benchmarks.md#ui--input-feel-v0120). **253 testes passando**; wheel `bemtevi-0.12.0-py3-none-any.whl`; release v0.12.0.

## Novidades da v0.11.1 — modo bemtevi de verdade nos botões: texto na tela, tools nativas e contexto visível

- **OpenCode interno em modo bemtevi isolado**: o motor OpenCode do popup não roda mais `opencode run --pure` (que ignorava nosso plugin e deixava o OpenCode usar `open-computer-use`/MCPs externos em vez do bemtevi). Ele prepara uma config isolada em `~/.config/opencode/bemtevi-engine/` com **só** o plugin nativo do bemtevi, a skill e o modelo escolhido (`popup.opencode_model` ou derivado do `roles.planner`) — sem outros plugins nem MCPs — e prefixa cada pedido com `[MODO BEMTEVI ATIVADO]` (em uma linha só, porque o CLI do OpenCode no Windows trunca argumentos multi-linha). Resultado: a sessão interna recebe as 9 ferramentas `bemtevi_*` nativas e o modelo usa `bemtevi_observe`/`bemtevi_act` em vez de computer use externo. `popup.opencode_mode_bemtevi = true` (padrão); se a config isolada falhar, cai no `--pure` antigo.
- **Hermes interno em modo bemtevi**: o motor Hermes agora chama `hermes chat -Q --format stream-json -s bemtevi -t bemtevi ...` — o `-t bemtevi` restringe a sessão ao toolset nativo do bemtevi (sem `computer_use`/cua-driver concorrente) — e recebe o mesmo prefixo `[MODO BEMTEVI ATIVADO]`, instruindo o modelo a mostrar a resposta/analise na tela com `say`/`callout` além do texto final.
- **Texto na tela, não só no chat interno**: com `popup.harness_compact = true` (padrão), os motores de harness **não expandem mais o drawer “Conversa”** ao enviar; a resposta aparece em streaming numa **legenda flutuante na tela** (subtitle estilo Skydive) e os comandos `say`/`callout` viram balões/legendas na tela via `RemoteHud` (novo verbo `hud_say`; `bemtevi_act` com `say` agora mostra a legenda no popup). O botão **Conversa** continua abrindo o transcript completo quando você quiser.
- **Contexto visível (onde abriu e em qual projeto)**: a barra mostra no estado ocioso `OpenCode · <projeto> · sessão nova/ses_…` ou `Hermes · <projeto> · <perfil> · …`; o cabeçalho do drawer mostra o contexto, o início de cada turno grava no transcript `projeto <caminho completo>` (+ perfil no Hermes) e, quando a sessão é criada, aparece `sessão ses_… · <caminho>`. O handoff de contexto mantém a barra compacta e mostra `bemtevi · <contexto>` na legenda.
- **Observações**: no Hermes, o bridge do plugin precisa de um processo novo do gateway/Desktop (o gateway antigo mantinha o módulo velho em memória e falhava com `bemtevi mcp encerrou`); feche e reabra o Hermes Desktop depois do setup. No OpenCode, o pill só aparece depois de clicar **Enable** no diálogo “Enable plugin bemtevi?” (capability `process`).

## Novidades da v0.11.0 — botão no OpenCode/Hermes, sessão interna e cursor Skydive amarelo

- **Botão no OpenCode Desktop** (não é comando `/`): o plugin nativo agora tem uma metade GUI (`plugin.toml` + `gui/init.js`, `contract 1.22`, capability `process`). Um pill **bemtevi** aparece acima do composer (e um comando na paleta). Clicar abre o app flutuante já ligado ao **projeto da sessão atual**: `bemtevi popup --engine opencode --cwd <diretório>` é lançado por `Process.Spawn` (sem terminal). O bemtevi conversa com uma **sessão interna do OpenCode** (`opencode run --format json --dir <projeto> --session/--continue`) enquanto você só vê a barra flutuante na tela (ajustado na v0.11.1: config isolada em modo bemtevi, sem computer use externo).
- **Botão no Hermes Desktop** (não é comando `/`): `desktop/plugin.js` (chip **bemtevi** na status bar + comando na paleta) chama o backend `dashboard/plugin_api.py` (`POST /api/plugins/bemtevi/open`), que lança `bemtevi popup --engine hermes --hermes-home <perfil> --cwd <diretório>` destacado e sem console. O bemtevi roda uma **sessão interna do Hermes** naquele perfil (`hermes chat -Q --format stream-json -s bemtevi -t bemtevi`, `--resume` depois) e você só interage com o app flutuante (ajustado na v0.11.1).
- **Sem comandos `/bemtevi*` como ponto de entrada**: `bemtevi setup opencode --write` instala o plugin com o botão e **remove** os antigos `commands/bemtevi*.md` (`command/` legado); o plugin nativo do Hermes não registra mais `/bemtevi-popup` e o setup remove o legado `bemtevi-popup` de `plugins.enabled` (além da pasta antiga). O modo MCP legado (`--mcp`) continua instalando os comandos antigos se você pedir.
- **Contexto no popup**: `bemtevi popup --show --engine opencode --cwd <dir>` e `bemtevi popup --show --engine hermes --hermes-home <perfil> --cwd <dir>`; se já existir um popup aberto, o handoff (`open` pelo canal de controle) troca motor/contexto e zera a sessão interna para o novo projeto/perfil (sem abrir uma segunda barra).
- **Cursor Skydive amarelo e fluido**: a seta do agente virou uma seta **amarela `#FFD60A`** com glow, contorno escuro, brilho e anel de pouso (overlay Tk click-through), que desliza por uma curva suave com ease-in-out cúbico a 120 Hz. O **ponteiro real** também se move com ease-in-out + leve arco e timer de 1 ms (`overlay.cursor_ms = 260`, `safety.smooth_mouse_ms = 190`), e o marcador de cursor na captura (`bemtevi-core` em Rust e fallback Python) agora é amarelo.
- **Base v0.10.0 mantida**: plugins nativos no Hermes (`$HERMES_HOME/plugins/bemtevi/`) e no OpenCode (`~/.config/opencode/plugins/bemtevi/`, loaders V1 + V2), 9 ferramentas `bemtevi_*` em cada registro nativo, um bridge `bemtevi mcp` com ambiente sanitizado, migração automática do MCP antigo com backup, e **Claude Code** segue como skill + MCP. Docs: [`docs/hermes-setup.md`](docs/hermes-setup.md), [`docs/opencode-setup.md`](docs/opencode-setup.md), [`CHANGELOG.md`](CHANGELOG.md).

## Novidades da v0.9.0 — “Skydive mode”: núcleo Rust, stream ao vivo, takeover e guardrails

- **Núcleo nativo em Rust (`bemtevi-core`, 0,9 MB, incluído na wheel)**: captura de tela + downscale + JPEG, diff 96×54, árvore de UI Automation, monitores/janelas/foco e stream com detecção de mudança — tudo em Rust, com fallback automático para Python (`BEMTEVI_NATIVE=0` desliga). `bemtevi bench --compare` mede os dois: nesta máquina Windows 11, captura+JPEG em 1280×720 caiu de ~51 ms (Python) para **34 ms**, e o stream nativo sustenta **30 fps em 768–960 px** (veja [`docs/benchmarks.md`](docs/benchmarks.md)).
- **Percepção ao vivo, não polling de screenshot**: `core/stream.py` mantém um anel de quadros só em RAM (nada em disco), mede movimento com histerese e alimenta (1) o **motor Live** (keyframes em repouso + rajadas quando a tela muda, limitado por provedor — Gemini 2 fps, Qwen 2 fps, OpenAI 0) e (2) o **planejador do Dive**, que agora recebe uma **MOTION STRIP** (quadros antes → depois lado a lado) após ações que mudam a tela — o modelo vê a barra de progresso enchendo em vez de adivinhar por uma foto velha.
- **Sua entrada sempre vence**: mouse/teclado físicos durante uma tarefa agora **pausam de verdade** o agente (Dive e Live), cancelam o resto do plano, invalidam refs `#N`, mandam `response.cancel` ao provedor (OpenAI/Qwen) e mostram “pausado — você está no controle”. Diga/escreva “continuar” (ou mande nova instrução) para retomar; o runner reobserva e recebe um `USER UPDATE` explicando o que o humano fez. `Esc`×2 continua parando tudo.
- **Cursor visível do agente**: sprite de cursor click-through (seta clássica + ponto âmbar + etiqueta “bemtevi”, excluído da captura) desliza até o alvo em modo `guide`, em `point`/`callout` e em ações em background (`overlay.cursor = auto | always | off`).
- **Guardrails que guardam**: Enter/Ctrl+Enter/Alt+S logo após digitar um texto agora pede confirmação com trecho do texto; `shift+delete`, `Delete` no Explorer e arrastar para lixeira/alvo de risco perguntam; `open` bloqueia shells/ferramentas de sistema/metacaracteres; digitar chaves/tokens ou comandos de shell destrutivos é bloqueado (o segredo nunca aparece no motivo); `safety.max_actions` e `safety.max_runtime_s` são aplicados; a elevação real do processo é lida do Windows (bug do `self_elevated=False` fixo corrigido).
- **Pesquisa**: [`docs/research/competitors-deep-dive.md`](docs/research/competitors-deep-dive.md) (como Freefall, DeskDive, iCode Dive e Opensky são construídos — só ideias, sem copiar código) e [`docs/research/skydive-video-breakdown.md`](docs/research/skydive-video-breakdown.md) (análise do vídeo “OpenAI Skydive Explained in 10 Mins” e o que virou código). Veja [`CHANGELOG.md`](CHANGELOG.md).

</details>

## Por que mais um? (o que ele tem de diferente)

- **Mora dentro dos agentes**: um único núcleo MCP serve **OpenCode**, **Hermes Agent** e **Claude Code** via `SKILL.md` + `bemtevi mcp`. Não é mais um app Electron concorrendo com Freefall/DeskDive.
- **Escolha de modelo por papel** (`provedor:modelo`): planejador, decisor rápido e STT independentes. Padrão: `opencode-go:deepseek-v4.1-flash`; dá para rodar `ollama:qwen4` local ou qualquer outro. Detalhes em [`docs/models.md`](docs/models.md).
- **Voz de verdade**: push-to-talk global (`Ctrl+Alt+Espaço`), `faster-whisper` local em PT-BR (sem chave), barge-in (falar de novo durante a tarefa redireciona), respostas curtas faladas opcionais, e roteamento da fala para o Dive loop, **OpenCode**, **Hermes**, **Claude Code** ou área de transferência. No Hermes, a voz nativa (`Ctrl+B`, barge-in, TTS) continua valendo — a skill só pluga o desktop.
- **Rápido de verdade (v0.9.0)**: núcleo nativo em Rust incluído na wheel (captura, JPEG, UIA, stream 30 fps, diff), motor Live com streaming adaptativo de tela, motion strip no planejador do Dive, cursor visível do agente e takeover físico que pausa/retoma. Números reproduzíveis em [`docs/benchmarks.md`](docs/benchmarks.md) — sem multiplicadores mágicos.
- **Inspirado no Freefall**: planejador + **decisor** para perguntas fechadas, **comandos em linha** executados enquanto o modelo ainda escreve (não JSON), **gramática instantânea sem modelo** ("rolar para baixo", "próxima aba", "aumentar zoom", "abrir calculadora", "de novo"), modos `dry-run`/`review`/`auto`/`guide`, consentimento antes do primeiro frame, modo privado por janela, demo offline (`fake:demo`), relógios por etapa em JSONL, `replay`/`bench`/`doctor --ping`.
- **Segurança em primeiro lugar**: pill de confirmação **física** (Enter = sim, Esc = não, funciona mesmo sem foco de janela via hooks globais), `Esc` duas vezes para tudo, sua entrada física pausa o agente, campos de senha e apps de cofre bloqueados, janelas elevadas (UIPI) bloqueadas, guarda de repetição, nada de imagem gravada em disco por padrão.
- **PT-BR nativo** (comandos, HUD, erros, docs) e pronto para o mundo (README em inglês em [`README.en.md`](README.en.md)).

<details>
<summary>Notas das versões iniciais</summary>

## Novidades (v0.9.0)

- **Núcleo Rust**: `native/bemtevi-core/` (crate próprio, MIT) — `bemtevi-core.exe serve` fala JSON-lines por stdin e frames binários por stdout; `bemtevi/core/native.py` integra em `screen.py`, `uia.py` e `windows.py` com fallback. `bemtevi bench --compare [--stream] [--json]` e `bemtevi doctor` mostram o núcleo e os tempos; `scripts/build-native.ps1` recompila e copia para `src/bemtevi/resources/bin/`.
- **Stream ao vivo**: `core/stream.py` (`FrameRing`, `LiveFrameSource`, `compose_strip`, `glide_positions`) + `RealtimeSession._stream_loop` (pacing adaptativo: `realtime.screen_mode/screen_fps/screen_active_fps/screen_keyframe_s`, `max_video_fps` por provedor) + `FakeRealtimeBackend` gravando vídeo/cancel para testes offline. `observe_screen`/`act` devolvem `motion`.
- **Motion strip no Dive**: `DiveRunner` anexa uma imagem extra (antes → agora) no próximo turno após mudança de tela (`planner.motion_strip`, `motion_strip_tile_w`); `user_message()` aceita `extra_images`.
- **Takeover**: `Runtime.human_paused` + `request_takeover()/resume()/clear_takeover()`, `monitor.on_activity` ligado, `DiveRunner.pause()/resume()`, `RealtimeSession.pause_for_human()/resume()`, `Executor.pause_check`, `voice.intents.resume_intent`, popup com chips/status e retomada por texto/voz. `executor` envia `{"kind":"cursor"}` antes/depois conforme `overlay.cursor`.
- **Guardrails**: `policy.py` (segredos, shell destrutivo, quebra de linha, Enter após digitar, drag-to-trash, `open` endurecido, self_elevated real), limites `safety.max_actions/max_runtime_s` no `DiveRunner`, `PolicyDecision.excerpt` exibido na cápsula.
- **Docs**: `docs/benchmarks.md`, `docs/research/*`, `CHANGELOG.md`, `scripts/smoke_mcp.py`.

## Novidades do P1 (v0.5.0): mais perto do Skydive em tempo real

- **Motor `Live` (realtime) no popup**: `bemtevi popup --engine live` abre uma sessão WebSocket com **áudio contínuo (VAD + barge-in), frames da tela em ~1 fps e function calling** (`observe_screen`, `act`) — com **Gemini Live**, **OpenAI Realtime**, **Qwen-Omni-Realtime** ou `fake:` offline. Usa o mesmo executor, política, confirmação ancorada e `callout` na tela.
  ```powershell
  bemtevi popup --engine live --model fake:demo --fake   # testa o fluxo Live offline, sem chave/rede
  bemtevi popup --engine live --model gemini:gemini-live-2.5-flash-native-audio   # GEMINI_API_KEY + consent
  bemtevi popup --engine live --model openai:gpt-realtime                        # OPENAI_API_KEY
  bemtevi popup --engine live --model qwen:qwen3.8-omni-flash-realtime            # DASHSCOPE_API_KEY
  ```
  Detalhes, consentimento, config (`realtime.model`, `voice`, `screen_fps`…) e limitações em [`docs/realtime.md`](docs/realtime.md).
- **Overlay rico + pill de confirmação ancorado no alvo**: além de `callout`/`point`/`circle`/`highlight`/anel, cada ação desenha **halo** antes de clicar, **ripple** no clique, **trilha animada** no arrasto, **selo de scroll** (`rolagem ↓ 3`), **keycap** (`Ctrl + S`) e **HUD de digitação** (`digitando: "..."`). A confirmação de risco surge **ao lado do elemento** (abaixo ou acima, presa ao monitor do alvo) com **contagem regressiva** (`⏱ 45s`), Enter/Esc, botões e voz — inclusive em monitores com coordenada negativa.
- **Voz no overlay/MCP (OpenCode, Hermes, Claude Code)**: com `[voice]` e `voice.always_listen = true`, o próprio `bemtevi mcp` escuta a mesma palavra de ativação (**“oi bemtevi”**): responde `sim`/`não`/`cancela` na confirmação pendente, redireciona uma tarefa Dive em andamento, “parar” interrompe e “oi bemtevi, <pedido>” inicia uma tarefa em background. Se o popup estiver aberto, a voz fica só nele. Desligue com `voice.overlay = false` (ou `BEMTEVI_NO_VOICE=1`).
- **Console visual + replay**: `bemtevi console` abre uma janela com **histórico pesquisável**, passos legíveis (comando, política, resultado, tempos, alvo), **prévia esquemática do passo** (desenha o monitor capturado, o retângulo/anel do alvo, trilha e balão `callout` — o journal continua sem gravar imagens) e botões de replay (não executa nada). Headless: `bemtevi console --list | --print [run] | --json [run]`.
- **Background mode (sem mexer o cursor)**: `--background` em `run`/`act`/`popup`/`voice`, `desktop.background = true` ou `bemtevi_act(..., background=true)` / `bemtevi_run_task(..., background_mode=true)`. Usa **UI Automation** (Invoke/Toggle/SelectionItem/ExpandCollapse/Legacy/ValuePattern) e cai para **mensagens de janela** (WM_CHAR, WM_LBUTTON*, WM_MOUSEWHEEL, WM_KEY*, sempre best-effort). `desktop.background_fallback = true` permite repetir no modo clássico se o app ignorar o background. Veja [`docs/background.md`](docs/background.md).
- **Claude Code**: `bemtevi setup claude-code --write` instala skill, comandos `/bemtevi` + `/bemtevi-guia` e a entrada MCP (com backup). A voz também roteia para ele: `bemtevi voice --target claude-code` chama o CLI headless (`claude -p --continue`), com retry em sessão nova.

## Novidades do app (v0.8.0): sem terminal, atalho próprio e botão no OpenCode Desktop

- **Nunca mais terminal**: o app flutuante agora é iniciado por `pythonw`/`bemteviw` (subsistema gráfico do Windows), então o processo do popup **não abre nenhuma janela de terminal** — nem console preto, nem ícone de terminal na barra de tarefas. O ícone âmbar do bemtevi na barra de tarefas/bandeja é o app; o `--pure` no motor OpenCode continua evitando o plugin quebrado.
- **Atalho de app de verdade**: `bemteviw` é o launcher gráfico e `bemtevi shortcut [--desktop]` cria um atalho **bemtevi** no Menu Iniciar (e opcionalmente na Área de Trabalho) com o ícone do orbe, apontando direto para a barra flutuante — sem console.
- **Botão dentro do OpenCode Desktop (MCP Apps)**: o servidor MCP agora expõe um **MCP App** oficial (`ui://bemtevi/app.html`, `text/html;profile=mcp-app`): a ferramenta `bemtevi_app` desenha um cartão do bemtevi dentro da resposta do OpenCode Desktop (com `experimental.mcp_apps: true`, já ativo no seu config) com os botões **Abrir barra do bemtevi** e **Nova conversa**, que chamam `bemtevi_popup` pelo próprio Desktop. O comando `/bemtevi-app` (instalado pelo `setup opencode`) pede ao agente para mostrar esse botão; `bemtevi_app` também abre a barra.

```powershell
bemtevi shortcut                 # atalho "bemtevi" no Menu Iniciar (ícone do orbe, sem terminal)
bemtevi shortcut --desktop       # cria também na Área de Trabalho
bemteviw popup --show            # launcher gráfico (sem console)
# no OpenCode Desktop:
/bemtevi-app                     # mostra o cartão/botão do bemtevi na conversa (MCP App)
```

## Novidades do app flutuante (v0.7.0): barra estilo Skydive

- **Barra de mensagem flutuante (não é terminal!)**: `bemtevi popup` agora abre uma **barra estilo Skydive** no rodapé central — visual arredondado, orbe do bemtevi, status ao vivo, campo de mensagem que cresce até 4 linhas (`Enter` envia, `Shift+Enter` quebra linha), botões redondos de microfone e enviar/parar, seletor de motor (`Dive`, `OpenCode`, `Hermes`, `Claude Code`, `Live`) e botão **Conversa**. Ao enviar, a conversa abre **acima da barra** com bolhas, streaming e chips de ação; `Recolher` devolve só a barra. Arraste pela barra para mover; o app tem **ícone próprio na barra de tarefas e na bandeja**.
- **Sem terminal e sem `/bemtevi` obrigatório**: o app **sobe sozinho quando o MCP inicia** (via `pythonw`/`bemteviw`, sem janela de console) (`popup.autostart=true`, sem roubar o foco; desligue com `BEMTEVI_NO_AUTOSTART=1` ou `popup.autostart=false`). O `/bemtevi` do OpenCode não usa mais bloco de shell `!`: ele só ativa o modo bemtevi no chat atual, sem abrir janela de terminal. A nova ferramenta MCP `bemtevi_popup(action, message?)` mostra/oculta/alterna a barra, abre nova conversa, envia mensagem ao app ou consulta o status.
- **Motor OpenCode à prova de plugin**: o motor `OpenCode` da barra roda `opencode run --pure --format json` (padrão `popup.opencode_pure=true`), ignorando plugins externos do OpenCode — era um plugin de goal quebrado que causava `Unexpected server error`. As ferramentas MCP do `opencode.jsonc` continuam carregando.
- **Motor Claude Code no app**: além de `Dive`, `OpenCode`, `Hermes` e `Live`, a barra fala com o **Claude Code** (`claude -p --output-format json`, continuando com `--continue` e caindo para sessão nova quando necessário). O motor escolhido na barra fica salvo em `popup.engine`.
- **Aparência configurável**: `popup.compact_style = bar` (padrão, barra flutuante) ou `orb` (`bemtevi popup --orb`, orbe compacto no canto). Temas `midnight`/`aurora`/`daylight` e idiomas `pt`/`en`/`es` valem para a barra, o drawer, a bandeja, o wizard e o Console.

```powershell
bemtevi popup                                  # barra flutuante no rodapé (motor Dive, modelo configurado)
bemtevi popup --expanded                       # já com a conversa aberta acima da barra
bemtevi popup --engine claude-code             # digitar na barra e o Claude Code executa
bemtevi popup --engine opencode                # idem com o CLI do OpenCode
bemtevi popup --orb                            # orbe compacto no canto (opcional)
```

## Novidades do P2 (v0.6.0): o app bemtevi

- **O app flutuante é a cara do bemtevi — e funciona com OpenCode, Hermes e Claude Code**: `bemtevi popup` abre a **barra flutuante no rodapé** (ou **orbe no canto** com `bemtevi popup --orb` / `popup.compact_style = orb`), com **ícone próprio na barra de tarefas e na bandeja**. Quando OpenCode, Hermes ou Claude Code usam as ferramentas MCP, status, balões, confirmações e chips de ação são **espelhados nesse app** (`core/remote_hud.py` → canal de controle do popup). O app **abre sozinho quando o MCP inicia** (`popup.autostart=true`) e, se necessário, no primeiro uso (`hud.remote_popup=true`; desligue com `BEMTEVI_NO_AUTOSTART=1` / `BEMTEVI_REMOTE_HUD=0`). O cérebro e o modelo continuam sendo os do harness; `bemtevi popup --engine dive|live` também roda o loop próprio dentro do app, como o Skydive.
- **Primeiro uso e Configurações em janela**: `bemtevi onboard` abre o assistente (Boas-vindas → Modelo → Segurança & visual → Integrações → Pronto) e `bemtevi settings` a mesma janela para ajustes. Você escolhe o provedor/modelo (OpenCode Go, Ollama local, OpenAI/compatível, demo offline), cola a chave de API (**protegida por DPAPI do Windows** em `%APPDATA%\bemtevi\secrets.dat`, carregada automaticamente no ambiente), dá o consentimento, escolhe modo de segurança, tema, idioma, barra/orbe, background mode, mãos livres e quais agentes configurar (OpenCode, Hermes, Claude Code). Inclui botão de demo offline e resumo do que foi salvo.
- **Temas, idiomas e polimento**: `ui.theme = midnight | aurora | daylight`, `ui.language = pt | en | es` (wizard, bandeja, orbe, Console), cantos arredondados/barra escura no Windows 11; os chips de motor saíram do cabeçalho para o corpo (expansão limpa).
- **Atalhos globais + bandeja**: `Ctrl+Shift+Space` liga/desliga a escuta (ou inicia/para o motor Live quando selecionado; `voice.listen_hotkey`), `Ctrl+Alt+B` mostra/esconde, `Ctrl+Alt+Espaço` push-to-talk. Bandeja (`popup.tray=true`): Mostrar/ocultar, Escuta, Console, Configurações, Primeiro uso, Parar tudo, Sair.
- **Confirmação v2**: **anel de contagem regressiva** (não só texto), **pausa ao passar o mouse** (`⏸ pausado`) no TkHUD e no popup, resumo legível da ação e voz `sim`/`não`.
- **Console com replay em frames reais (opt-in)**: `bemtevi config set console.store_frames true` grava miniaturas JPEG locais em `runs/<id>/frames/` (`console.max_frames` 120, `console.frame_width` 640) e o Console desenha o frame real com alvos/balões por cima; padrão continua desligado (prévia esquemática). Novos botões **Copiar log**, **Copiar JSONL** e **Abrir pasta**.

```powershell
bemtevi onboard                                # assistente de primeiro uso
bemtevi settings                               # configurações (modelo, tema, segurança, integrações)
bemtevi popup --orb                            # estilo orbe no canto (ou popup.compact_style = orb)
bemtevi popup --engine live --model fake:demo --fake   # Live offline com o app flutuante
```

</details>

## Instalação com Python

Requer **Windows 10 2004+ / Windows 11** e Python 3.12 (o [`uv`](https://docs.astral.sh/uv/) cuida disso).

```powershell
# núcleo (sem voz)
uv tool install "bemtevi @ git+https://github.com/BHHZIN/bemtevi"

# com voz (microfone + faster-whisper local)
uv tool install "bemtevi[voice] @ git+https://github.com/BHHZIN/bemtevi"
```

Do código-fonte:

```powershell
git clone https://github.com/BHHZIN/bemtevi && cd bemtevi
uv sync --extra dev            # testes/lint
uv sync --extra dev --extra voice
uv run bemtevi --version
```

## Início rápido

```powershell
bemtevi doctor                       # ambiente, dependências, captura, UIA, provedor, integrações
bemtevi doctor --ping                # testa uma chamada curta ao planejador (ex.: OpenCode Go)
bemtevi consent --yes                # aceita enviar tela/texto ao provedor do planejador
bemtevi demo                         # demo offline no desktop falso (sem chave, sem rede)

bemtevi models --vision-only         # modelos de visão do OpenCode Go + Ollama local
bemtevi choose planner               # escolhe o planejador (padrão: opencode-go:deepseek-v4.1-flash)

bemtevi run "Abra o Bloco de Notas e escreva um parágrafo sobre o mar"
bemtevi run --mode dry-run "renomeie o arquivo relatorio.txt para final.txt"
bemtevi voice                        # segure Ctrl+Alt+Espaço e fale
bemtevi voice --target opencode      # fala vira prompt na última sessão do OpenCode
```

## Escolhendo o modelo do Skydive

O Dive loop tem **papéis** independentes em `%APPDATA%\bemtevi\config.toml`:

```toml
[roles]
planner = "opencode-go:deepseek-v4.1-flash"   # enxerga a tela e escreve os comandos
decider = "local"                             # ou "opencode-go:jev-1.16", "chat:opencode-go:hy4-flash"
stt     = "local:faster-whisper:small"        # ou "groq:whisper-large-v3-turbo"

[planner]
reasoning_effort = ""     # vazio = automático ("low" quando o catálogo do modelo suporta)
max_turns = 12
max_lines_per_turn = 14
```

| Spec | O que é | Observações |
|---|---|---|
| `opencode-go:<id>` | OpenCode Go (`https://opencode.ai/inference/go/openai/v1`, chave `OPENCODE_API_KEY`) | **Padrão**. Envia `User-Agent: bemtevi/…` e `x-opencode-session` (exigidos pelo Go). `deepseek-v4.1-flash` é visão + tools + JSON, US$ 100 de uso mensal no Go |
| `ollama:<modelo>` | Ollama local (`http://127.0.0.1:11434/v1`) | ex.: `ollama:qwen4` (Qwen 4, multimodal, 1M ctx; escolha a tag conforme sua VRAM) — 100% offline |
| `lmstudio:<modelo>`, `vllm:<modelo>`, `openai-compatible:<modelo>` | Servidores locais/self-hosted | configure `providers.<x>.base_url` se preciso |
| `openai:<modelo>`, `openrouter:<modelo>`, `deepseek:<modelo>` | Nuvem com chave própria | `OPENAI_API_KEY`, `OPENROUTER_API_KEY`, `DEEPSEEK_API_KEY` |
| `fake:demo`, `fake:enviar`, `fake:loop`, `fake:annotate`, `fake:password` | Demo offline roteirizada | sem chave/rede; ótimo para testar a segurança |

- **Por tarefa**: `bemtevi run --model ollama:qwen4 "…"` ou via MCP `bemtevi_run_task(text, provider="opencode-go:qwen3.8-flash")`.
- **Trocar e salvar**: `bemtevi choose planner` ou `bemtevi config set roles.planner "ollama:qwen4"`.
- O **decider** (opcional) responde perguntas fechadas rápidas ("essa fala é pra mim?", "a tarefa terminou?") e pode ser um modelo de decisão do Go (`opencode-go:jev-1.16`, `opencode-go:gemini-decision-2`) via `decider = "chat:opencode-go:hy4-flash"`, ou `local` (heurísticas offline).
- `bemtevi doctor --ping --spec opencode-go:deepseek-v4.1-flash` testa acesso; `bemtevi models --vision-only` mostra o catálogo ao vivo (visão/preço/uso mensal) e o `doctor` bloqueia modelos só-texto como planejador.

Lista completa, pegadinhas (região Global para DeepSeek no Go, multiplicador de horário, retenção) em [`docs/models.md`](docs/models.md).

## Integração com Hermes Agent / Hermes Desktop

```powershell
bemtevi setup hermes --write
```

O comando configura os seguintes itens.

- O **plugin nativo** em `$HERMES_HOME/plugins/bemtevi/` (`plugin.yaml` + `__init__.py` + `desktop/` + `dashboard/`), com as 9 ferramentas `bemtevi_*` no toolset nativo `bemtevi`;
- o **botão do Hermes Desktop** em `<raiz>/desktop-plugins/bemtevi/plugin.js` e `$HERMES_HOME/desktop-plugins/bemtevi/plugin.js` (chip **bemtevi** na status bar + comando na paleta ⌘K/Ctrl+K);
- a skill em `$HERMES_HOME/skills/desktop/bemtevi/SKILL.md` (o modelo aprende a usar as ferramentas; o ponto de entrada para abrir o app é o **botão**);
- habilita `bemtevi` em `plugins.enabled`, remove o plugin legado `bemtevi-popup` (pasta e entrada em `plugins.enabled`) e remove a entrada antiga `mcp_servers.bemtevi` do `config.yaml` (backup `.yaml.bak`).

Ao clicar no botão, o backend `POST /api/plugins/bemtevi/open` lança `bemtevi popup --show --quiet --engine hermes --hermes-home <perfil> --cwd <pasta da sessão>`, sem janela de console; o popup cria uma sessão interna do Hermes naquele perfil e mostra só a barra flutuante. **Reinicie o Hermes Desktop / o gateway** se ele já estava aberto antes do setup para carregar o plugin e o botão novos. Modo MCP legado: `bemtevi setup hermes --write --mcp`. Mais detalhes em [`docs/hermes-setup.md`](docs/hermes-setup.md).

## Integração com OpenCode (CLI + Desktop)

```powershell
bemtevi setup opencode --write            # global (~/.config/opencode) + skill + botão
bemtevi setup opencode --write --project .  # no projeto atual (.opencode)
bemtevi voice --target opencode           # voz: fala vira prompt para o OpenCode (--continue)
```

O setup instala o **plugin nativo** em `~/.config/opencode/plugins/bemtevi/` (ou `.opencode/plugins/bemtevi/`): um pacote só com o servidor (V1 + V2) e a metade GUI (`plugin.toml` + `gui/init.js`). No **OpenCode Desktop**, um pill **bemtevi** aparece acima do composer (e um comando na paleta); clicar abre `bemtevi popup --show --quiet --engine opencode --cwd <projeto da sessão>` via `Process.Spawn`. O app então conversa com uma sessão interna do OpenCode (`opencode run --pure --format json --dir <projeto>`), sem terminal visível. O setup nativo **não instala comandos `/bemtevi*`** e remove os antigos `commands/bemtevi*.md`; a entrada MCP antiga (`mcp.bemtevi` / `mcp.servers.bemtevi`) também é migrada para fora com backup. Modo MCP legado: `bemtevi setup opencode --write --mcp`.

O OpenCode não tem entrada de voz nativa; `bemtevi voice --target opencode` segura o `Ctrl+Alt+Espaço`, transcreve localmente e roda `opencode run --continue "<sua fala>"` no diretório atual. Mais em [`docs/opencode-setup.md`](docs/opencode-setup.md).

## Ferramentas (nativas nos plugins; MCP no Claude Code e no modo legado)

| Ferramenta | O que faz |
|---|---|
| `bemtevi_observe(private?, include_image?, rebind?, since?)` | Screenshot do monitor ativo + janela em foco + elementos UIA numerados (`#N`) com retângulos na imagem |
| `bemtevi_act(commands, mode?, private?, include_image?, background?, rebind?, since?)` | Executa linhas de comando pela trava de segurança e devolve resultados + observação nova |
| `bemtevi_run_task(text, mode?, provider?, decider?, private?, max_turns?)` | Inicia uma tarefa no loop próprio (background) com planejador escolhido por tarefa |
| `bemtevi_task_status(task_id?)`, `bemtevi_stop(task_id?)` | Acompanha / para a tarefa ativa |
| `bemtevi_set_mode(mode)` | `dry-run` \| `review` \| `auto` \| `guide` |
| `bemtevi_models()` | Papéis configurados + modelos de visão disponíveis (cache) |
| `bemtevi_confirm(question)` | Pill de confirmação para o humano (Enter = sim, Esc = não) |
| `bemtevi_popup(action?, message?)` | Mostra/oculta/alterna a barra flutuante, abre nova conversa (`new`), envia mensagem (`ask`) ou consulta `status` |
| `bemtevi_app()` | MCP App: desenha o cartão/botão do bemtevi dentro do OpenCode Desktop (botões Abrir barra/Nova conversa) e abre a barra |

### Linguagem de comandos (uma linha por comando)

```
click 640 360 [left|right|middle] [x2]     click #12 [x2]
double 640 360 | double #12                right 640 360 | right #12
move 640 360                               drag 100 100 400 300
scroll 640 360 0 3                         (DX>0 direita, DY>0 baixo; 1 = uma volta de roda)
type "olá, tudo bem?"                      type #12 "texto"
press ctrl+s | press enter | press alt+tab
focus "Calculadora"                        open "notepad" | open "https://exemplo.com"
wait 600
point 640 360 "aqui" | circle #12 | callout #12 "explicação aqui" | highlight #12 | clear
say "frase curta"                          done "resumo" | fail "motivo"
```

Coordenadas são pixels da **imagem** retornada por `bemtevi_observe` (o harness converte para a tela real);
prefira `#N`. O elemento é revalidado antes de agir (`elemento mudou antes de agir` se a tela mudou).

## Popup flutuante estilo Skydive (Dive Bar) e botões no OpenCode/Hermes

`bemtevi popup` (ou só `bemtevi`; iniciado por `pythonw`/`bemteviw`, sem janela de terminal) abre o **app flutuante do bemtevi**: uma barra de mensagem estilo Skydive no rodapé, sempre-no-topo, com conversa expansível acima — fora do caminho enquanto você usa os seus apps — e que fala, ouve e escreve **em cima da tela**.

- **Barra flutuante por padrão** (arraste pela barra): orbe + `bemtevi` + status ao vivo + seletor de motor (`Dive ▾`) + botão `Conversa ⌃`; abaixo, o campo de mensagem (cresce até 4 linhas; `Enter` envia, `Shift+Enter` quebra linha) e os botões de microfone e enviar/parar. Enviar abre a conversa acima da barra (histórico, bolhas, chips, `＋ Nova`, `■ Parar`, `🔊/🔇`); `Recolher` volta à barra. `bemtevi popup --orb` usa o orbe compacto no canto.
- **Mãos livres com palavra de ativação**: diga **“Oi bemtevi, …”** (também `bemtevi`, `bem-te-vi`, `hey bemtevi`). Depois que o agente responde, você tem ~8 s para continuar falando sem repetir a palavra de ativação; durante uma tarefa, falar de novo **redireciona** (barge-in) e “parar”/“pare” interrompe na hora. O microfone pode ser pausado no 🎤 (ou `--no-listen`); `Ctrl+Alt+Espaço` (segurar para falar) continua funcionando sempre.
- **Legenda ao vivo + começa a agir enquanto você fala**: enquanto a fala está em andamento, a legenda acima da barra mostra `🎤 …` com a transcrição parcial. Comandos instantâneos completos e “parar” são executados na hora; para pedidos maiores, o planejador **já começa com a transcrição parcial** (“⚡ comecei a agir enquanto você fala”) e, quando você termina, o complemento entra como atualização prioritária — ele adapta sem refazer o que já deu certo.
- **Interrompe o agente falando por cima**: enquanto o TTS fala, o limiar do microfone sobe; se você falar mais alto/por perto, a fala do agente para na hora (`SAPI purge`) e você já está no comando, sem palavra de ativação.
- **Loop reativo (age → olha → replaneja)**: depois de cada ação que muda a tela (abre janela, menu, diálogo, envia), o restante do plano escrito é **cancelado** e o planejador reobserva antes de continuar; ação negada/falha também dispara replanejamento imediato. Cada clique/digitação em `#N` mostra um **anel de feedback** no ponto exato e o status em português na barra flutuante (`clicando em "Salvar"…`, `digitando "olá"…`, `abrindo notepad…`).
- **Memória do chat (motor Dive)**: os últimos turnos (pedido → resultado) vão como `CONVERSA RECENTE` para o planejador, então “agora salve”, “feche isso”, “faça de novo” funcionam na sequência. `＋ nova` limpa a memória.
- **O agente escreve na tela (estilo Skydive)**: uma **legenda de resposta** no topo-centro do monitor — bolha escura arredondada, texto revelado em **typewriter** com cursor piscando, crescendo linha a linha e com fade — mostra em tempo real o que o agente está respondendo (inclusive com a barra escondida), acompanhada do **orbe de presença `bemtevi`** (âmbar, respirando; laranja ouvindo, branco confirmando, cinza pausado). Para apontar elementos, `callout #N "frase"` desenha **balões escuros arredondados com selo numerado âmbar, seta e anel no alvo** (ficam ~14 s); `say` alimenta a legenda; `circle`/`highlight`/`point` destacam alvos. Em modo `guide` ele só explica e aponta, sem clicar. No OpenCode/Hermes (pelas ferramentas nativas) os balões, a legenda e o orbe são desenhados pelo overlay do próprio bemtevi, no monitor da janela em foco, sem abrir outra janela.
- **Só escrever na tela, sem voz**: o botão/popup e as ferramentas nativas do OpenCode/Hermes não precisam de microfone nem TTS. Se quiser o popup mudo também: `bemtevi config set popup.speak false`, `bemtevi config set voice.always_listen false` (ou abra com `bemtevi popup --mute --no-listen`).
- **Observação sob demanda (sem spam de screenshots)**: não há captura contínua nem gravação de vídeo. O MCP tira **1 screenshot** quando o agente chama `bemtevi_observe` e **1 ao final** de cada `bemtevi_act` (`include_image=false` desliga; as reobservações intermediárias entre comandos do mesmo lote não capturam imagem). O motor Dive tira 1 screenshot por turno do planejador e, após ações que mudam a tela (click, drag, open, focus…), no máximo 1 captura rápida 480p para medir a mudança. O journal guarda só metadados, nunca as imagens.
- **Fala as respostas** (TTS SAPI offline, ligado por padrão; `--mute` ou botão 🔊 desliga) e pausa a escuta enquanto fala.
- **“Começa a agir enquanto você ainda fala”**: veja acima (parciais + tarefa provisória + complemento).
- **Confirmação sem sair da barra**: ações de risco abrem uma **cápsula de confirmação** flutuante (Sim/Enter · Não/Esc) — funciona com a barra recolhida; Enter/Esc físicos chegam pelos hooks globais.
- **Cinco motores no mesmo chat**: `Dive` (loop próprio, planejador configurável), `OpenCode` (CLI `opencode run --format json`, retomando com `--session`), `Hermes` (`hermes chat -Q --format stream-json -s bemtevi`, retomando com `--resume`), **`Claude Code`** (`claude -p --output-format json`, retomando com `--continue`, com fallback para sessão nova) e **`Live`** (realtime: Gemini Live / OpenAI Realtime / Qwen-Omni / `fake:`, áudio contínuo + frames ~1 fps + `observe_screen`/`act`; `--engine live`). `＋ nova` recomeça a conversa. O popup e os balões ficam **excluídos da captura de tela** para não aparecerem nas observações do próprio agente (em debug, `BEMTEVI_CAPTURE_DEBUG=1` inclui os overlays nas capturas).
- **Cursor do agente (estilo Skydive)**: seta azul-marinho com brilho/rim amarelo (halo `rgba(255,196,70)`, overlay click-through, excluído da captura) que desliza por curva suave; o ponteiro real usa leve arco com timer de 1 ms (`overlay.cursor_ms=260`, `safety.smooth_mouse_ms=190`). O marcador de cursor na captura também é amarelo.
- **Atalhos globais**: `Ctrl+Alt+Espaço` (segure e fale — grava, transcreve e envia mesmo com o popup escondido), `Ctrl+Alt+B` (mostra/esconde a barra), `Esc` cancela gravação/para/esconde, `Esc`×2 para tudo.
- **Controle por linha de comando**: `bemtevi popup --show --quiet` (mostra a barra), `--hide`, `--toggle`, `--ask "texto"` (manda uma mensagem ao popup), `--transcript`, `--quit`.
- **Botão no OpenCode Desktop (sem comando `/`)**: `bemtevi setup opencode --write` instala o plugin nativo completo e **remove** os comandos antigos (`commands/bemtevi*.md`). No Desktop, o pill **bemtevi** acima do composer (e o comando na paleta) abre o app flutuante já conectado ao projeto da sessão (`--engine opencode --cwd <projeto>`) e dispara uma sessão interna do OpenCode em **modo bemtevi isolado** (só o plugin nativo do bemtevi, sem `open-computer-use`/MCPs externos; o prompt manda usar `bemtevi_observe`/`bemtevi_act` e mostrar texto com `say`/`callout`). A barra fica compacta, a resposta aparece na legenda/balões sobre a tela e o contexto `OpenCode · <projeto> · ses_…` fica visível. O modo MCP legado (`--mcp`) ainda instala `/bemtevi`, `/bemtevi-guia` e `/bemtevi-app` para quem pedir.
- **Claude Code**: `bemtevi setup claude-code --write` instala skill + comandos + MCP (em `~/.claude` + `~/.claude.json`, com backup). `bemtevi voice --target claude-code` roteia a fala para o CLI headless correspondente.
- **Botão no Hermes Desktop (sem comando `/`)**: `bemtevi setup hermes --write` instala o plugin nativo (9 ferramentas), o chip **bemtevi** na status bar (e comando na paleta) e a skill; não registra `/bemtevi-popup` e remove o legado `bemtevi-popup` de `plugins.enabled`. O botão chama `POST /api/plugins/bemtevi/open` e abre o popup ligado ao perfil e à pasta da sessão, rodando uma sessão interna do Hermes restrita ao toolset `bemtevi` (`-t bemtevi -s bemtevi`) com o prompt `[MODO BEMTEVI ATIVADO]`, barra compacta e texto na legenda/balões da tela; o contexto `Hermes · <projeto> · <perfil> · ses_…` fica visível. Feche e reabra o Hermes Desktop após o setup para carregar o gateway/plugin novos. A voz nativa (`/voice on` + `Ctrl+B`) continua valendo para falar.
- **Modelos de voz**: `voice.always_listen` (padrão `true`), `voice.overlay` (`true` — voz no overlay do MCP quando o popup não está aberto), `voice.followup_s` (8), `voice.partial_commands` (true), `voice.early_start` (true), `voice.barge_in` (true), `voice.speech_rms` (0.014), `voice.barge_in_rms` (0.035), `popup.speak` (true), `planner.reactive` (true), `planner.change_threshold` (0.03), `desktop.background` (false), `desktop.background_fallback` (false), `realtime.model`, `realtime.voice`, `realtime.send_screen` (true), `realtime.screen_fps` (1.0), `realtime.screen_width` (768).
- **Latência / modelo rápido**: medi o primeiro token com screenshot no OpenCode Go: `deepseek-v4.1-flash` ~1,6–1,8 s quando não “pensa muito” (pode passar de 3 s em turnos com mais raciocínio), **`deepseek-v4.1-flash-fast` ~1,0–1,9 s** (cota mensal Go de US$ 20), **`glm-5.3-flash` ~1,5 s sem tokens de raciocínio** (cota US$ 60, plano correto no teste), `qwen3.8-flash` ~2,3 s, `mimo-v2.6-flash` ~2,3 s, `hy4-flash` ~4,0 s. Para o “modo turbo”: `bemtevi config set roles.planner "opencode-go:glm-5.3-flash"` ou `"opencode-go:deepseek-v4.1-flash-fast"`.

```powershell
bemtevi popup                                   # abre a barra flutuante (motor Dive, mãos livres)
bemtevi popup --expanded                        # já com a conversa aberta acima da barra
bemtevi popup --engine hermes                   # chat com o Hermes Agent no popup
bemtevi popup --engine opencode --cwd C:\proj   # chat com o OpenCode no popup
bemtevi popup --show --quiet                    # mostra a barra existente (ou abre)
bemtevi popup --ask "rolar para baixo"          # manda uma mensagem ao popup
bemtevi popup --transcript                      # imprime a conversa atual
bemtevi popup --no-listen --mute                # sem mãos livres e sem TTS (só digitação + PTT)
bemtevi popup --quit                            # fecha
```

## Voz

```powershell
bemtevi popup                                   # barra flutuante + mãos livres ("oi bemtevi") + TTS + barge-in
bemtevi popup --engine hermes                   # mesmo chat com o motor Hermes Agent
bemtevi popup --engine opencode --cwd C:\proj   # mesmo chat com o motor OpenCode
bemtevi popup --engine live --model fake:demo --fake  # motor Live (realtime) offline; sem --fake usa realtime.model
bemtevi popup --background                      # motor Dive age sem mover o cursor (background mode)
bemtevi popup --show --quiet                    # mostra a barra existente (ou abre)
bemtevi popup --ask "rolar para baixo"          # manda uma mensagem ao popup
bemtevi popup --quit                            # fecha
bemtevi console                                 # Console visual: histórico pesquisável + replay com prévia
bemtevi console --list | --print [run] | --json [run]  # versão headless
```

## Voz (daemon separado, opcional)

```powershell
bemtevi voice                                  # destino padrão: config voice.target (dive)
bemtevi voice --target opencode --dir C:\proj
bemtevi voice --target hermes
bemtevi voice --target claude-code             # CLI headless: claude -p --continue (fallback sessão nova)
bemtevi voice --target clipboard
```

- **Atalho**: segure `Ctrl+Alt+Espaço` e fale; solte para enviar. `Esc` cancela a gravação; `Esc`×2 para tudo.
- **STT**: `local:faster-whisper:small` (padrão, grátis, offline; baixa ~460 MB na primeira vez) ou
  `groq:whisper-large-v3-turbo` / `openai:gpt-4o-mini-transcribe` (mais rápidos, com chave).
- **Barge-in**: com uma tarefa rodando, segure o atalho e fale de novo — a próxima volta do planejador recebe
  sua fala como atualização prioritária e o stream atual é interrompido.
- **Fala de volta**: `bemtevi config set voice.speak_replies true` (SAPI do Windows, offline) para ouvir os `say`.
- Instale com `uv tool install "bemtevi[voice] @ git+https://github.com/BHHZIN/bemtevi"` para ter `sounddevice`, `numpy` e `faster-whisper`.

## Segurança

| Modo | Comportamento |
|---|---|
| `dry-run` | Planeja e mostra o que faria; **nada** é postado (nem cliques, nem digitação) |
| `review` (padrão) | Executa; ações potencialmente irreversíveis abrem uma **cápsula de confirmação ancorada no alvo** (Enter = sim, Esc = não, botões, voz “sim”/“não” quando a escuta está ativa; expira em 45 s → **não**) |
| `auto` | Não pede confirmação para ações de risco; bloqueios duros continuam |
| `guide` | Só aponta/explica (`point`, `circle`, `highlight`, `say`); nunca age |

- **Pede confirmação**: clicar em rótulos como Enviar, Excluir/Apagar, Pagar, Comprar, Transferir, Confirmar, Publicar, Finalizar, Sair da conta, Desinstalar…; atalhos `alt+f4`, `ctrl+w`, `win+r`, `win+l`, `ctrl+shift+esc`.
- **Sempre bloqueado**: campos marcados como senha (clique é permitido, digitar não), apps de cofre de senhas (KeePass, 1Password, Bitwarden, LastPass…), janelas elevadas quando o bemtevi não está elevado (UIPI), `ctrl+alt+delete`.
- **Você no controle**: `Esc` duas vezes em 1 s para tudo (hooks globais); cliques/arrasto/roda físicos no monitor do agente (ou teclar) durante uma ação a interrompem — no cursor próprio, só mexer o mouse não pausa; antes de agir o agente espera uma janela de silêncio (`safety.human_quiet_ms=250`); no modo `guide` nada é tocado.
- **Guardas**: máx. de turnos/linhas/ ações, repetição do mesmo clique bloqueada após 3×, `done` pode ser verificado pelo decider (quando não é `local`).
- **Prompt injection**: a tela é dado não confiável; o planejador ignora instruções escritas em páginas/e-mails/chats.
- **Privacidade**: `--private` captura só a janela em foco (o resto fica preto) e filtra os elementos UIA; capturas **não** são gravadas em disco (só o journal de ações e tempos em `%LOCALAPPDATA%\bemtevi\runs\`); consentimento é pedido por provedor antes do primeiro frame (`bemtevi consent --show|--revoke`).

### O que sai do seu computador (Dive loop)

| Para quem | O quê | Quando |
|---|---|---|
| Provedor do **planner** (ex.: OpenCode Go) | captura de tela (1 por turno), texto dos elementos UIA da janela em foco (sem valores de senha), objetivo, histórico de ações e suas falas | a cada turno do Dive loop |
| Provedor do **decider** (se não for `local`) | pergunta de verificação + captura de tela | ao chegar em `done` / checar fala |
| STT em nuvem (se escolhido) | áudio da fala | ao soltar o atalho de voz |
| Provedor **realtime** (motor `Live`) | áudio contínuo do microfone, frames da tela em foco (~1 fps, redimensionados), transcrições e comandos | durante a sessão Live, após `bemtevi consent --yes --spec "gemini:..."` (ou openai/qwen) |
| STT local (`faster-whisper`) | nada sai | escuta contínua do popup/overlay (`voice.always_listen`), pois o padrão é local |
| **Nada** | no modo agente, quem recebe a tela é o modelo do seu agente (Hermes/OpenCode), não o bemtevi | — |

- O **Console** (`bemtevi console`) só lê os journals locais; ele **não** executa ações e o journal continua sem imagens (a prévia é esquemática a partir de coordenadas/retângulos), a menos que você ligue `console.store_frames = true` — aí miniaturas JPEG locais vão para `runs/<id>/frames/` (nunca enviadas a provedores; `console.max_frames` limita).
- **Chaves de API**: quando salvas pelo wizard (`bemtevi onboard`/`settings`), ficam criptografadas com DPAPI do Windows em `%APPDATA%\bemtevi\secrets.dat` e são carregadas no ambiente do processo na inicialização (sem sobrescrever variáveis já definidas).
- **HUD remoto**: o app flutuante recebe status/anotações/confirmações dos servidores MCP via `127.0.0.1` autenticado pelo token local do popup (`popup.json`); ele abre junto com o MCP (`popup.autostart=true`) e também no primeiro uso se necessário (desligue com `BEMTEVI_NO_AUTOSTART=1`, `BEMTEVI_NO_POPUP=1` ou `hud.remote_popup=false`).
- O **background mode** não muda o que é enviado: continua sendo uma captura por observação/turno (ou frames ~1 fps no Live).

## CLI

```
bemtevi doctor [--ping] [--spec P:M] [--json]   diagnóstico completo
bemtevi models [--provider P] [--vision-only] [--refresh]
bemtevi choose [planner|decider|stt] [--set P:M]
bemtevi consent [--yes] [--spec P:M] | --show | --revoke
bemtevi config show | get CHAVE | set CHAVE VALOR
bemtevi observe [--private] [--no-image] [--out foto.jpg]
bemtevi act 'click #3' 'type "oi"' [--mode M] [--background|--foreground] [--yes]
bemtevi run "objetivo" [--model P:M] [--decider SPEC] [--mode M] [--private] [--background] [--yes] [--max-turns N] [--json]
bemtevi voice [--target dive|opencode|hermes|claude-code|clipboard] [--model P:M] [--dir DIR] [--background]
bemtevi mcp [--yes] [--no-hud] [--no-hooks]         (stdio; usado por OpenCode/Hermes/Claude Code)
bemtevi popup [--engine dive|opencode|hermes|claude-code|live] [--orb] [--model P:M] [--background] [--cwd DIR] [--show|--hide|--toggle|--quit] [--ask TEXTO] [--transcript]
bemtevi onboard [--step N]                         assistente de primeiro uso (modelo/chave DPAPI, segurança, tema, integrações)
bemtevi settings                                   janela de configurações
bemtevi console [RUN_DIR] [--search TEXTO] [--print] [--json] [--list]   histórico pesquisável + preview/replay (somente leitura)
bemtevi replay [RUN_DIR] [--json]                   tabela de ações e métricas (6 relógios)
bemtevi bench [-n 5]                                latência local de captura e UIA
bemtevi demo [--type demo|enviar|annotate|password] demo offline no desktop falso
bemtevi setup hermes|opencode|claude-code [--write] [--project]
bemtevi shortcut [--desktop]                      cria atalho do app no Menu Iniciar (e opcionalmente na Área de Trabalho)
bemtevi selftest --input                            testa clique + digitação reais numa janela própria
```

## Arquitetura (resumo)

```
Voz (hotkey global / pista contínua) → faster-whisper local → roteador ─┬─▶ Dive loop (planner → linhas → trava → executor)
                                                                        ├─▶ OpenCode (`opencode run --continue`)
                                                                        ├─▶ Hermes (`hermes chat -q`)
                                                                        ├─▶ Claude Code (`claude -p`, CLI headless)
                                                                        └─▶ clipboard

Hermes Agent ─┐
OpenCode     ─┼─ MCP stdio ─▶ bemtevi mcp (observe / act / run_task / …)    barra flutuante (Dive|OpenCode|Hermes|Claude Code|Live)
Claude Code  ─┘                   │                                             │
                                  ├─ Desktop: captura (mss) + UIA (uiautomation) + SendInput + background (UIA/WM_*)
                                  ├─ Policy: modos, deny-list, senhas, UIPI, risco → confirmação ancorada no alvo
                                  ├─ HUD/Overlay: barra + cursor próprio (cursor_path) + callout/point/circle/highlight/rect (Tk, multi-monitor)
                                  ├─ Voz do overlay: wake word "oi bemtevi", sim/não, steer, parar (mesmo STT local)
                                  ├─ Live (realtime): WS Gemini/OpenAI/Qwen/fake ↔ áudio + frames ~1 fps + tools
                                  └─ Journal: JSONL + alvos/captura → replay, console (UI) e bench
```

Mais em [`docs/architecture.md`](docs/architecture.md), [`docs/realtime.md`](docs/realtime.md), [`docs/background.md`](docs/background.md) e [`docs/safety.md`](docs/safety.md).

## Desenvolvimento

```powershell
uv sync --extra dev --extra voice
uv run pytest            # suíte completa (484 testes na v0.23.1)
uv run ruff check src tests
uv run bemtevi demo      # demo offline
```

Ideias, bugs e PRs são bem-vindos. Se for adicionar provider, siga o padrão de `src/bemtevi/brain/providers/openai_compat.py`.

## Limitações e roadmap

Consulte as [verificações da prévia](docs/windows-release.md) e o [plano de lançamento original](docs/release-readiness.md).

- MVP **Windows-first** (inclui multi-monitor: captura o monitor da janela em foco; overlays e confirmação ancorados no monitor do alvo, inclusive coordenadas negativas). **macOS: backend experimental** (`core/macos.py` + extra `macos`, CI em `macos-latest`, não verificado em hardware real); **Linux: backend X11 experimental** (`core/linux.py`, verificado de ponta a ponta no WSLg) — veja [`docs/macos.md`](docs/macos.md) e [`docs/linux.md`](docs/linux.md).
- **Botão no OpenCode Desktop** depende do suporte experimental a **MCP Apps** (`experimental.mcp_apps: true` no `opencode.jsonc`) e de o modelo chamar `bemtevi_app`; em clientes sem MCP Apps, a ferramenta só abre a barra e responde em texto (sem cartão).
- **Visual é Tk + Pillow** (barra arredondada, orbe, ícones e ícone próprio na barra de tarefas/bandeja), não um shell web/nativo; não há i18n completo de todas as strings internas da barra (wizard/bandeja/barra/Console-chrome e mensagens principais estão em pt/en/es).
- **Frames do Console** são opt-in e locais (`console.store_frames`); nada é gravado por padrão.
- **Bandeja** usa `pystray` (dependência instalada); em ambientes sem bandeja (SSH/CI) ela é ignorada silenciosamente.
- **Motor `Live` (realtime)**: os adapters de Gemini Live, OpenAI Realtime e Qwen-Omni-Realtime foram implementados conforme os protocolos WebSocket atuais e validados offline (unitários + servidor WebSocket local + backend `fake:`); **não foram testados contra chaves reais** neste ambiente. O streaming de tela é ~1 fps (não vídeo contínuo nativo 30–60 fps como o Skydive); OpenAI Realtime não recebe frames (usa `observe_screen` em texto); Qwen só aceita imagens depois de áudio. Veja [`docs/realtime.md`](docs/realtime.md).
- **Background mode** é best-effort: `click #N` (padrões UIA) e `type #N` (`WM_CHAR`/`ValuePattern`) funcionam bem em apps UIA/Edit; `click` por coordenada, `drag` e atalhos podem ser ignorados por apps que não aceitam mensagens sintéticas — use `desktop.background_fallback = true` se quiser cair no modo clássico. `focus`/`open` continuam trazendo a janela para frente. Veja [`docs/background.md`](docs/background.md).
- Sem overlay de desenho livre (temos cursor próprio animado, cursor_path no arrasto, callout, círculo/retângulo/highlight e a pílula de confirmação). A prévia do Console é esquemática por padrão.
- Sem vídeo contínuo nativo/visão de 30+ fps nem AEC próprio: o barge-in do Live depende do VAD do provedor (alto-falantes altos podem ativar eco); o Dive continua turno a turno com streaming de linhas, parciais, early-start e loop reativo.
- Antes de promover a prévia, faltam uma VM Windows limpa, testes físicos com DPI misto e a comparação pareada com um modelo real.

## Créditos e licença

MIT — veja [`LICENSE`](LICENSE). Inspirado em ideias do [Freefall](https://github.com/walidboulanouar/freefall) (MIT) e na experiência do Skydive da OpenAI; nenhum código do Freefall foi copiado. "Hermes Agent" é projeto da Nous Research; "OpenCode" é da Anomaly; marcas citadas apenas para identificação.
