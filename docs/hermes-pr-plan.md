# Plano — PR do bemtevi/Skydive para o Hermes Agent (roadmap)

> **Status (23/12/2026): só planejamento — não abrir PR agora.** v0.23.0 já entregou cursor azul-marinho
> sem rótulos/ondas e liberdade multi-monitor (`core/affinity.py`), além do espelho do Hermes CU Bench
> (`docs/hermes-bench.md`); depois de consolidar a release, adaptar as peças e abrir PRs pequenas no
> `NousResearch/hermes-agent`.
>
> Pesquisa feita sobre o `main` do `NousResearch/hermes-agent` (PR #173479 mergeado em 20/12/2026) e sobre a
> cópia local instalada em `%LOCALAPPDATA%/hermes/hermes-agent/` (commit `8c402791620`,
> 08/12/2026 — **anterior** ao PR: não tem `notebook.py`, `program.py`, `observation.py`, `native_ax.py` e fixa
> cua-driver 0.52.0, contra 0.76.3 no `pm/lock.json` do `main`). Onde este plano diz "main", vale o GitHub; a
> cópia local só foi usada para os módulos que não mudaram.

## 1. Objetivo e não-objetivos

**Objetivo:** doar ao computer use do Hermes as ideias e as peças genéricas do bemtevi que complementam o que
eles já têm, em PRs pequenas e compostas, **depois** que o bemtevi/Skydive estiver finalizado. O bemtevi
continua projeto independente (MIT, não afiliado — README); o Hermes continua com o `computer_use` dele
(cua-driver, aprovações, lease, schema e toolsets próprios).

**Não-objetivos:**

- Não abrir PR agora, nem fork, nem fazer o Hermes depender do pacote `bemtevi`.
- Não substituir o backend `cua` (cua-driver) nem criar um segundo driver no core.
- Não mudar o schema/model-facing do `computer_use` sem necessidade: mudança em system prompt ou `tools[]` falha
  `tests/ci/test_prompt_surface.py` até `scripts/ci/prompt_surface.py render` ser commitado, e o snapshot em
  `tests/fixtures/prompt_surface/` precisa de aprovação `hermes-agent-core` (`AGENTS.md`).
- Não embutir o produto bemtevi no core: a política do Hermes rejeita integrações de produtos de terceiros na
  árvore (`CONTRIBUTING.md`, `plugins/AGENTS.md` — "ship a standalone plugin repo"). O caminho do produto é
  **plugin/provider standalone + catálogo**, não absorção.
- Não quebrar fluxos existentes: o `AGENTS.md` do Hermes pede para preservar o que usuários já dependem, mesmo
  o não documentado (prompt novo pode quebrar job desacompanhado).
- Não duplicar o que o Hermes já tem bem resolvido: background driver, notebook/programas, approvals, lease do
  Bot Desktop e voz nativa (`/voice on`, `Ctrl+B`, barge-in, TTS).
- Cross-platform: nosso código é Windows-first, mas cada contribuição ao Hermes precisa respeitar
  macOS/Linux/Wayland — ou ser explicitamente Windows-only com fallback no-op e teste na plataforma real
  (`@pytest.mark.platforms(...)`, nunca fingindo `sys.platform`).

## 2. O que o Hermes já tem (para não redescobrir a roda)

- **Driver e ABC:** `computer_use` fala com o cua-driver via `tools/computer_use/cua_backend*.py`; o contrato é
  `ComputerUseBackend` / `ComputerUseProvider` em `tools/computer_use/backend.py`; o `cua` é só um provider em
  `plugins/computer_use/cua/` (`ctx.register_computer_use_provider()`). Background-first, sem mover o cursor
  real nem trocar foco (no Windows: UIA + `SendInput`/`PostMessage`).
- **Overlay cursor:** o cua-driver já desenha um cursor tintado e cosmético (`set_agent_cursor_enabled`,
  `set_agent_cursor_style`; sessão `hermes-<hex>`); desligado por padrão em macOS, Linux headless/WSL2 e Linux
  X11, ligado em Windows e Wayland (`computer_use.no_overlay` força).
- **PR #173479 — "speed up desktop tasks and reduce model costs in ordinary chats"** (59 arquivos, +3035/−729,
  mergeado 2026-12-20): `action="program"` (QuickJS isolado em `program.py`/`program_worker.py`; `shot()`,
  `refresh()`, `find()`, `bind()`, `bindApp()`, `verify()`, até 4 refreshes e 16 inputs), `action="run_steps"`
  (1–16 inputs, aprovação antes do 1º input, para no 1º erro), `notebook.py`, `observation.py`, `native_ax.py`
  (leitura AX nativa com query/diff), skill enxuta + `references/individual.md`.
- **Captura de abertura:** só em sessão CLI interativa nova, sem histórico, com toolset exatamente
  `["computer_use"]` e sem campo `device` (`gateway/session_cli_turn.py::computer_prelude` → primeira chamada
  `computer_use(action="program", code="shot()", capture_after=True)`). Chats comuns/mistos, retomados e
  one-shot esperam uma chamada explícita.
- **Segurança:** `approval/gate.py::_run_approval_gate` com chaves `cua:<action>:<background|foreground>`,
  hard-blocks no tool (`_reject_unsafe`), fail-closed sem humano, lease do Bot Desktop com fence/epoch que
  descarta frame capturado depois de takeover (`bots/desktop/lease.py`) e `device="user"` separado.
- **Resultados do PR (registrados no corpo do PR):** 45/45 end states verificados em dois experimentos; na
  comparação do build selecionado contra o build anterior do mesmo PR, 10 tarefas: 503,4 → 453,3 s (−9,9%),
  pós-1ª chamada de desktop 421,5 → 352,1 s (−16,5%), custo estimado US$ 2,930 → 2,578 (−12,0%), 10/10 nos dois.
  Contra o Hermes padrão (números de um build anterior do PR, não do commit final, segundo o próprio PR):
  trio de escritório 191,3 → 159,4 s e US$ 1,218 → 0,989; gato no Excalidraw 337,3 → 132,1 s. Modelo
  `gpt-6.3-astra` low, Linux X11 privado 1280×900, driver 0.76.3.
  O harness dessas tarefas **não está no repositório** (fixtures locais/privadas).

**Leitura honesta:** o Hermes já cobre background driver, overlay cursor (cosmético), batching/programas,
captura de abertura em sessão dedicada, approvals, lease e benchmarks. O valor do bemtevi não é "trazer
computer use"; são poucas peças específicas, listadas abaixo.

## 3. O que o bemtevi traz de complementar (com a sobreposição explícita)

| Peça do bemtevi | Onde vive hoje | O que o Hermes já tem | Lacuna real / o que propor |
|---|---|---|---|
| **Pré-observação no 1º prompt + planejador rápido** | `popup.py::_preobserve_screen` (config `popup.opencode_preobserve`), `engines.py::bemtevi_mode_prompt_with_observation`: captura (~82–87 ms) + JPEG anexado (`-f`) + resumo `#N` ao 1º prompt; o 1º turno já chama `bemtevi_act`, sem 1º `bemtevi_observe` | Captura de abertura só na sessão CLI dedicada e como resultado de tool call (`computer_prelude`); em chat comum, o modelo ainda gasta uma ida de `capture`/`shot()` | Anexar a observação inicial (imagem + elementos) à 1ª mensagem em **chats interativos opt-in**, com o mesmo capture/summary do Hermes. Honestidade: no Reflex Bench v0.22.0 o ganho grande veio do conjunto (prompt/plugin enxuto + pré-obs + `deepseek-v4.1-flash-fast`): resposta-ação p50 2911 → 1196 ms (2,43×), tempo/tarefa p50 23,5 → 15,4 s, 6/6 em cada perfil (18/18 execuções válidas). O perfil `after` sem o modelo fast reduziu passos (5,0 → 3,17) mas **piorou** a 1ª ação (5656 vs 3941 ms). Não vender pré-obs isolada como ganho universal. |
| **Cursor humano-rápido (sem rótulos) + cursor_path** | `core/annotations.py::AgentCursor`/`CursorPath`: lei de Fitts + minimum-jerk + arco, ~146 fps, 1 única `Toplevel` persistente, sem rótulo/anel; `core/executor.py` mantém continuidade da posição; `core/cursor_hide.py` oculta o ponteiro do SO no fallback físico | Overlay cursor do cua-driver (tintado, cosmético), estilos e flags no driver | Qualidade de movimento + caminho contínuo no arrasto + esconder o ponteiro real durante o empréstimo físico. Propor no **cua-driver** (`trycua/cua`) e consumir pelo wrapper (`cua_backend.py` já chama `set_agent_cursor_enabled`/`set_agent_cursor_style`); não criar overlay concorrente no core. |
| **Cursor próprio / background + monitor affinity** | `core/background.py` (UIA Invoke/Toggle/SelectionItem/ExpandCollapse/Legacy/Value + `WM_CHAR`/`WM_LBUTTON*`/`WM_MOUSEWHEEL`/`WM_KEY*`), `desktop.own_cursor`, `core/desktop.py::WindowsDesktop.observe()` (captura o monitor da janela em foco, ignora o próprio popup), `core/annotations.py::anchored_pill_position` (inclusive monitores com coordenada negativa) | Background-first no cua-driver; `screen` é um grab composto de tudo; o driver "captures one window at a time and exposes no whole-virtual-desktop or per-monitor capture" (`cua_backend_capture.py::_NO_DESKTOP_WINDOW_MSG`) | **Escopo por monitor** (captura de pré-observação e ancoragem de overlay no monitor da janela alvo), que é o que deixa o humano trabalhar em outro monitor sem o overlay do agente invadir o dele. O input background em si é sobreposição alta: só propor se houver bug/repro concreto que o driver não cubra. |
| **Trava de segurança + confirmação física + voz** | `core/policy.py::PolicyEngine` (`dry-run`/`review`/`auto`/`guide`, deny-list de apps, senhas, UIPI, palavras/atalhos de risco), `core/hooks.py::InputMonitor` (hooks globais, ignoram eventos injetados, Enter/Esc físicos, `Esc`×2 mata tudo, atividade física), pill ancorado com countdown (`core/overlay.py::TkHUD`), `voice/intents.py` ("sim"/"não") | Approval gate + hard-blocks + lease/fence + fail-closed; voz nativa no CLI/Desktop | Canal de confirmação **físico e ancorado no alvo** (fora do terminal/gateway) e "sim/não" por voz para aprovação pendente. Propor como plugin/desktop chamando o gate do Hermes (`approval_callback`), sem afrouxar chaves `cua:*`, fail-closed ou `smart` approval (que não substitui manifesto). Não duplicar voz. |
| **Legenda ELI5 / presença** | `core/skydive_ui.py::CaptionOverlay` (typewriter, autofit com 100% do texto visível, click-through, excluída da captura) e `PresenceOrb` | Desktop Plugin SDK cobre janela do app (panes, status bar, palette, backend `/api/plugins/<id>`); não há overlay de tela inteira | Provável capacidade de overlay de tela (ou nada no core). Cabe melhor num plugin standalone do que em PR de core. |
| **Reflex Bench + harness** | `evals/reflex_bench.py` (3 tarefas determinísticas com nota no servidor, perfis `before`/`after`/`fast`, resposta-ação, TTFT, tokens, contexto, `micro_cursor`, `micro_caption`), `evals/ttft_bench.py`, `docs/benchmarks/*.json` | `evals/` com harnesses live-model A/B e probes; testes de `computer_use`; harness do #173479 não publicado | Régua reproduzível no estilo deles (tarefas + verificação independente de end-state) para Windows/Linux, antes/depois de cada PR. |
| **Captura/UIA Windows + MCP** | `core/desktop.py`, `core/uia.py`, `core/native.py` (cliente do `bemtevi-core.exe`; captura+JPEG p50 34,1 ms no núcleo nativo vs 51,0 ms no Python, 1280×720 q72), `mcp_server.py` (`bemtevi_*`), plugin nativo `resources/plugins/hermes/bemtevi/__init__.py` (toolset `bemtevi`, bridge `bemtevi mcp`), `desktop/plugin.js` + `/api/plugins/bemtevi/open` | cua-driver com UIA + `SendInput`/`PostMessage` no Windows; plugin nativo já é nosso | Nada para o core. O caminho é `ComputerUseProvider` standalone + catálogo (já citado como roadmap em `docs/hermes-setup.md`). |

## 4. Mapa para os módulos do Hermes e fatias de PR

**Princípios (do `AGENTS.md`/`CONTRIBUTING.md` do main):** estender antes de duplicar; 3+ PRs na mesma
categoria → ABC + orquestrador; plugin nunca toca arquivo do core; hook só com consumidor concreto; config
não-secreta vai em `config.yaml` (nada de `HERMES_*` novo); código compila em 3.11; `scripts/check` (ratchet:
CC ≤ 20, função ≤ 300 linhas, nesting ≤ 6, arquivo ≤ 2.000 linhas; `scripts/code_health/config.py`);
`scripts/run_tests.sh` (nunca `pytest` puro); Conventional Commits; rebase em `main`; buscar PR/issue
duplicados antes; para trabalho maior, abrir issue primeiro.

| Fase | Onde entra no Hermes | O que muda | Risco / observação |
|---|---|---|---|
| **0. Agora** | nada no Hermes | Finalizar bemtevi v0.23, congelar API, publicar wheel (checklist §7) | Não abrir PR antes disso |
| **1. Docs + harness** | `evals/` (pasta nova, fixtures locais determinísticas) + `apps/docs/content/en/user-guide/features/computer-use.md` | Tarefas espelhando o #173479 (returns/ticket routing, browser→editor, spreadsheet, Excalidraw cat) e medição de latência do driver; doc de método e resultados | Risco baixo; confirmar apetite dos mantenedores para eval novo; sem rede nos testes; não alegar paridade com as fixtures privadas deles |
| **2. Cursor/overlay** | `trycua/cua` (cua-driver) primeiro; no Hermes só `cua_backend*.py`/docs se precisar consumir; legenda/pill via plugin standalone/Desktop SDK | Política de movimento (Fitts + minimum-jerk + retarget) e rótulo narrativo no cursor do driver; overlay de resposta/presença fora do core | Overlay é cosmético e tem histórico de bug (CPU idle no macOS, fullscreen X11 que trava); não ligar por padrão onde o Hermes já desliga; nada de Tk no runtime do Hermes |
| **3. Pré-observação + planejador rápido** | `gateway/session_cli_turn.py::computer_prelude`, `gateway/run_turn_runner.py`, `tools/computer_use/tool.py` (reusar `_do_capture`/`_present` e o summary existentes), skill em `skills/autonomous-ai-agents/computer-use/SKILL.md` | Generalizar o prelude para anexar a 1ª observação em chats interativos opt-in (sem mudar o schema congelado; se mexer em descrição, rodar `prompt_surface.py render`); perfil rápido de visão para computer use (`auxiliary.vision`/override de modelo) | Prompt cache: só antes do 1º request; privacidade: opt-in, nunca em cron/gateway sem humano; custo de imagem no 1º turno (nosso bench: 1ª ação pior com `flash` low); não quebrar sessão retomada/um-shot |
| **4. Monitor affinity** | `tools/computer_use/cua_backend_capture.py`, `cua_backend.py`, `schema.py` (só se inevitável), `apps/desktop`/plugin para ancorar overlay | Escopo por monitor (geometria da janela + `get_displays`) para pré-observação e ancoragem; fallback para o comportamento atual em macOS/Wayland/X11 | cua-driver é pinado em `pm/lock.json`; o driver é single-select e o schema é o mesmo para todo provider; captura por monitor pode exigir mudança upstream no driver (ou composição via `get_displays` + `window_id`) |
| **5. Provider bemtevi (produto, opcional)** | Plugin standalone em `~/.hermes/plugins/bemtevi/` + `plugin-catalog/bemtevi.yaml` (SHA de 40 hex) | `ComputerUseProvider.create_backend()` → backend falando com `bemtevi mcp`; `doctor()` próprio; validar com `hermes plugins validate --install-deps` | Não vai para o core (política de terceiros). Provider carrega in-process e é recusado sob `plugins.isolation: host`; approvals, lease, dedup e caps continuam no tool acima do backend. Hoje o bemtevi exige `>=3.11,<3.14` e o Hermes aceita `>=3.11,<3.15` (roda 3.14): precisa de bridge por subprocesso (como o plugin nativo já faz) ou suporte a 3.14 |

## 5. Plano de teste/benchmark para provar valor nos termos do Hermes

- **Alvo A — formas do PR #173479** (o harness não está no repo; pedir aos mantenedores ou reconstruir
  equivalente local, deixando claro que é equivalente, não idêntico):
  - 10 tarefas: ticket routing A/B, freight, edit two records, browser returns, Excalidraw cat, dispatch
    manifest, inspection queue, browser→editor, spreadsheet; trio de escritório (returns, browser→editor,
    spreadsheet) e "dynamic five" como recortes.
  - Verificação independente de end-state: arquivos salvos, fórmulas/valores da planilha, registro editado,
    bystanders intactos, gato do Excalidraw reaberto com 15 objetos editáveis e geometria/cores conferindo.
    Critério de aceite: 100% de sucesso (como os 45/45 deles) antes de qualquer ganho de tempo.
  - Latência do driver: bytes/ms de AX full/diff/query (no PR: GTK 5.487 B / 37,7 ms full, consulta 2.589 B /
    35,9 ms; Chrome 13.493 B / 1.094,9 ms full, consulta 4.640 B / 906,8 ms; driver 0.76.3) e p50/p95 de
    captura/input.
- **Alvo B — Reflex Bench nosso** (`evals/reflex_bench.py`): 3 tarefas determinísticas (`seq`, `form`, `pick`)
  com nota no servidor; perfis `before`/`after`/`fast`; 2 trials por perfil; reportar sucesso, resposta-ação
  p50/média, tempo/tarefa, passos, tokens, contexto; `micro_cursor` (fps, nº de janelas) e `micro_caption`.
  Rodar também com o Hermes como motor quando o provider/plugin estiver disponível.
- **Modelos:** o PR deles usou `gpt-6.3-astra` low. Neste ambiente temos OpenCode Go: `deepseek-v4.1-flash-fast`
  (TTFT 608 ms texto / ~690 ms imagem no `evals/ttft_bench.py`, n=3) e `deepseek-v4.1-flash` low
  (1130 ms / 1743 ms). **Nunca comparar ms absolutos entre modelos diferentes**; o A/B é sempre build A vs
  build B no mesmo modelo. Se der para rodar com um modelo mais forte disponível no Go (ex.: `claude-haiku-5-5`,
  791 ms texto na matriz), rodar como segunda amostra — não como substituto do Astra low.
- **Métricas e relato:** tempo total, tempo pós-1ª chamada de desktop, nº de chamadas de modelo e de desktop,
  tokens (input/output/cache) e custo estimado pela tabela do provedor em uso, latência do driver. Reportar
  p50 e média, dispersão e nº de trials. O PR deles usou 1 trial por tarefa (com aviso de variância), então
  nosso padrão para afirmar ganho é ≥ 2 trials e 100% de sucesso; não combinar percentuais de coortes
  diferentes (lição do próprio PR).
- **Regressão/segurança:** `scripts/run_tests.sh tests/tools/test_computer_use_*.py`, `just check`,
  `scripts/check-windows-footguns.py`; contratos de aprovação (`cua:<action>:<mode>`), fail-closed sem humano,
  lease/fence (frame após takeover é descartado), hard-blocks de `type`/`key`, e testes de plataforma com
  `@pytest.mark.platforms(...)`.
- **Onde guardar:** JSON bruto + resumo em `docs/benchmarks/` (nosso repo); no Hermes só harness reproduzível
  com fixtures locais e sem rede, e os números no corpo do PR no formato do #173479.

## 6. Perguntas abertas e pré-requisitos

- **Licença:** os dois são MIT (nosso `LICENSE`: 2026 Bruno Henrique; Hermes: 2025 Nous Research + aviso de
  OAuth/fork). Confirmar atribuição e que nada proprietário de terceiros entre; o bemtevi já se declara não
  afiliado. O plugin de terceiro entra no catálogo com SHA pinado.
- **Política de produto de terceiros:** `CONTRIBUTING.md` manda integração de produto externo para plugin
  standalone/catálogo; o core só recebe capacidade genérica. Validar com os mantenedores via issue antes de
  codar; checar duplicidade com `gh search issues`/`gh search prs`.
- **Versão do cua-driver:** o `main` fixa **0.76.3** no `pm/lock.json` (consulta de 22/12/2026) e foi a versão
  medida no PR #173479; o piso do contrato de runtime no código é 0.20.0. A menção a "0.81.1+" não foi
  confirmada — verificar antes de depender de recurso novo. Nossa cópia local (0.52.0, commit de 08/12) está
  defasada; desenvolvimento tem que ser contra o `main`.
- **Python/empacotamento:** bemtevi `requires-python >=3.11,<3.14`; Hermes `>=3.11,<3.15` e ambiente local em
  3.14. Provider in-process exige suporte a 3.14; o bridge por subprocesso (já usado pelo plugin nativo) evita
  acoplar ambientes.
- **Overlay cross-platform:** no Windows o overlay Tk topmost click-through com exclusão de captura funciona
  (e é a base do nosso cursor/pill); em macOS, Linux headless/WSL2 e Linux X11 o próprio Hermes desliga o
  overlay do cua-driver por padrão (CPU idle no macOS; janela fullscreen que pode travar o X11). Wayland é o
  caso mais incerto. Qualquer peça nova precisa de fallback no-op, opt-in e docs; não prometer paridade.
- **Captura por monitor:** depende de o cua-driver ganhar o escopo (PR upstream em `trycua/cua`) ou de o
  Hermes compor com `get_displays` + `window_id`. Definir onde antes de codar; hoje o driver só captura janela
  ou o desktop composto.
- **Privacidade/consentimento:** pré-observação automática manda frame ao provedor; precisa ser opt-in,
  respeitar sessão privada, nunca rodar em cron/gateway sem humano e não persistir imagem por padrão (nosso
  `_preobserve_screen` grava JPEG temporário em cache — revisar antes de portar).
- **Docs/idioma:** textos do core do Hermes são em inglês; nosso código/HUD é PT-BR. Cada chave nova de
  `config.yaml` exige docs e `cli-config.yaml.example` (`tests/ci/test_docs_drift.py`); docs no `main` ficam em
  `apps/docs/content/en/` (a cópia local ainda usa `website/docs/`).
- **Voz/ELI5:** o Hermes já tem voz nativa; o Desktop Plugin SDK cobre a janela do app (panes, status bar,
  palette, `/api/plugins/<id>`), não a tela inteira. Decidir se legenda/presença fica só no plugin standalone.

## 7. Checklist — o que significa "finalizar o bemtevi/Skydive primeiro"

- [x] **v0.23.0 concluída:** cursor azul-marinho sem rótulos/ondas (`core/annotations.py`, `UpdateLayeredWindow`,
  ~146 fps) e multi-monitor (`core/affinity.py`, digitação background sem roubar foco, escopo de entrada,
  fallback físico adiado), validados em 2 monitores (secundário com coordenada negativa) e em testes unitários.
- [ ] **Benchmarks v0.23 documentados:** Reflex Bench reexecutado (≥ 12 execuções válidas, 6/6 por perfil),
  `micro_cursor` e `micro_caption` remedidos, JSONs em `docs/benchmarks/`, resumo em `docs/benchmarks.md`,
  `docs/reflex-bench.md` e README.
- [ ] **Qualidade:** suíte pytest verde (eram 370 testes na v0.22.0), `ruff` limpo, `bemtevi doctor --ping` ok.
- [ ] **Wheel estável:** release no GitHub com `bemtevi-0.23.x-py3-none-any.whl`, instalação limpa via
  `uv tool install` e `bemtevi setup hermes --write` testado do zero (perfil novo) e com o plugin já habilitado.
- [ ] **API estável e documentada:** nomes/assinaturas das ferramentas `bemtevi_*` (`mcp_server.py`), plugin
  nativo `register(ctx)` (`resources/plugins/hermes/bemtevi/`), journal JSONL, migrações de config; sem
  renomear chave sem migração.
- [ ] **Limpeza para o PR:** nenhum segredo/caminho pessoal nos arquivos do plugin; licença/atribuição
  revisadas; textos destinados ao Hermes em inglês.
- [ ] **Receptividade:** issue no `NousResearch/hermes-agent` com as peças e números; duplicidade pesquisada;
  ambiente de benchmark pronto (clone do `main`, cua-driver pinado, chave OpenCode Go, fixtures Windows).

## 8. Fontes

- Hermes docs (computer use): <https://hermes-agent.nousresearch.com/docs/user-guide/features/computer-use>.
- PR #173479: <https://github.com/NousResearch/hermes-agent/pull/173479> (59 arquivos; corpo com números,
  método e limites).
- Hermes `main`: `AGENTS.md`, `CONTRIBUTING.md`, `tools/AGENTS.md`, `tests/AGENTS.md`, `plugins/AGENTS.md`,
  `scripts/code_health/config.py`, `pm/lock.json`, `tools/computer_use/{backend,tool,cua_backend,cua_backend_capture,notebook,observation,program,native_ax,schema}.py`,
  `gateway/session_cli_turn.py`, `gateway/run_turn_runner.py`, `plugins/computer_use/cua/`,
  `apps/docs/content/en/developer-guide/plugins/index.md`, `apps/docs/content/en/user-guide/features/computer-use.md`.
- Cópia local: `%LOCALAPPDATA%/hermes/hermes-agent/` (commit `8c402791620`, 08/12/2026).
- Nosso repo: `README.md`, `docs/architecture.md`, `docs/benchmarks.md`, `docs/reflex-bench.md`,
  `docs/hermes-setup.md`, `docs/safety.md`, `docs/background.md`, `docs/models.md`, `pyproject.toml`,
  `evals/reflex_bench.py`, `evals/ttft_bench.py`, `src/bemtevi/`.
