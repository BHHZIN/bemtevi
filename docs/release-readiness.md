# Checklist de release e plano para 1k estrelas (dez/2026)

> Documento histórico de planejamento de 21/12/2026. O estado da candidata atual e os comandos de
> validação estão no [guia de distribuição Windows](windows-release.md). Números e pendências abaixo
> correspondem à data do plano original.

> **Resumo honesto:** requisitos de release deixam o projeto *elegível*; estrelas vêm de **vitrine + distribuição**.
> Hoje o bemtevi tem um núcleo forte (MCP + skill + OpenCode/Hermes + overlay na tela + segurança + testes/CI),
> mas ainda **não tem release público instalável em 1 comando, nem vitrine (vídeo/GIF/landing), nem lançamento**.
> Meta realista: **1.000★ em 30–60 dias** após um lançamento bem executado, não no dia 1.

## 1. Onde estamos vs. o mercado (GitHub API, 21/12/2026)

| Projeto | ★ | Stack / foco | O que o faz ganhar estrelas |
|---|---:|---|---|
| [Freefall](https://github.com/walidboulanouar/freefall) | 38.209 | Python + app macOS (MIT) | First mover pós-Skydive, instalador 1 linha, GIF/vídeo no topo, 1.200★+ no 1º dia (330k views no X) |
| [OpenSky](https://github.com/saadkamal/opensky) | 6.982 | JS, Win/Mac/Linux | Instaladores assinados, auto-update, voz+vídeo ao vivo, site |
| [DeskDive](https://github.com/lymvista/DeskDive) | 4.897 | Rust, binário 10–14 MB | 1 linha de instalação, captura <6 ms, GIF demo, skill MCP p/ Claude Code/Codex/OpenCode/Cursor, README traduzido |
| [iCode Dive](https://github.com/icodehq/icode-dive) | 577 | Go, cross-platform | Harness voz-first, benchmarks públicos de modelos realtime, site, lista de 12 agentes compatíveis |
| **bemtevi** | **0** (criado hoje) | Python + MCP + overlay Tk | Ainda sem PyPI, sem GitHub Release, sem imagem/vídeo no README, sem landing page, `homepage` vazio |

**Leitura estratégica**

- **Não dá para "bater" o Freefall em estrelas no curto prazo** (líder, macOS, efeito first mover). Use-o como escola de lançamento.
- **Concorrente direto a ultrapassar primeiro:** iCode Dive (577★) e DeskDive (4.897★) em *instalação, confiança e presença*.
- **Cunha (wedge) do bemtevi:** *Windows-first + mora dentro do OpenCode/Hermes (MCP/skill) + qualquer modelo (OpenCode Go, Ollama local, OpenAI-compatible) + anotações na tela + confirmação física de risco + PT-BR/EN + leve (sem Electron)*.
- O momento é favorável: a categoria "alternativa open-source ao Skydive" está em alta e traz busca orgânica (tópicos `skydive-alternative`, `computer-use`).

## 2. P0 — Bloqueadores de release (não lançar sem)

### A. Instalável e confiável em máquina limpa

- [ ] **Publicar no PyPI** como `bemtevi` (hoje `https://pypi.org/pypi/bemtevi/json` → 404). Meta de instalação:
      `uv tool install bemtevi`, `uv tool install "bemtevi[voice]"`, `pipx install bemtevi`. Publicar wheel + sdist com Trusted Publishing no tag (`publish.yml`).
- [ ] **GitHub Release `v1.0.0`** com notas, wheel/sdist anexados, SHA256 e `CHANGELOG.md` (hoje há 0 releases).
- [ ] **Onboarding em 1 comando**: `bemtevi onboard` (ou `bemtevi setup`) que detecta OpenCode/Hermes, instala skill + comandos + MCP,
      pergunta o modelo (OpenCode Go / Ollama local / OpenAI-compatible), pede consentimento, roda `doctor` e abre a demo. Hoje são 3–4 comandos manuais e `setup` só cobre `hermes` e `opencode`.
- [ ] **`bemtevi doctor` completo e copiável**: SO/DPI/monitores, UIA, captura, hooks, mic (se `[voice]`), modelos/STT baixados, OpenCode/Hermes/MCP, provedor (`--ping`), consentimento. Ideal: `--json` e um resumo para colar em issue.
- [ ] **Teste em VM Windows 11 limpa** (sem Python/uv/OpenCode): instalar do zero com o comando do README, rodar `doctor`, `/bemtevi` e `/bemtevi-guia`, e desinstalar. Registrar evidência (screenshots/notas) no release.
- [ ] **Matriz de vídeo**: 100% e 150% de escala DPI, 2 monitores (incluindo secundário à esquerda/negativo — corrigido em 0.4.2), resolução 1366×768 e 1920×1080.
- [ ] **Robustez**: sem traceback no popup/overlay; erro de provedor/rate-limit/timeout amigável com retry; nenhum processo órfão; MCP reconecta após atualização; `Esc`×2 sempre para; arquivo de log para diagnóstico.
- [ ] **Sem voz obrigatória**: `bemtevi` funciona só escrevendo na tela (`/bemtevi`, `/bemtevi-guia`, MCP). Voz é opcional e deve ser apresentada como tal (ou validada ponta a ponta em máquina limpa se for destacada no vídeo).

### B. Prova pública (o que dá credibilidade para dar estrela)

- [ ] **Benchmark publicado no README** (hoje só existe `evals/tasks.yaml` com 12 tarefas e `bemtevi bench` mede captura/UIA local):
      rodar as 12 tarefas (idealmente expandir para ~20) em 2 modelos (ex.: `deepseek-v4.1-flash` e `ollama:qwen4` local) e publicar:
      **sucesso X/Y, 1ª ação p50/p95, duração, custo/tarefa e as falhas**. Números honestos + limitações = credibilidade (o iCode Dive publica tabela de benchmark; o Freefall publica latência).
- [ ] **Privacidade/telemetria explícita**: "zero telemetria; screenshots só sob demanda; journal sem imagens; dados só vão para o provedor escolhido; modo local 100% offline".
- [ ] **Revisão de segurança**: testes de política (senha, cofre, elevação, confirmação em `review`, `guide`/`dry-run`/`private`, `Esc`×2, prompt injection na tela) e threat model em `docs/safety.md`.
- [ ] **Compatibilidade com Claude Code**: além de Hermes/OpenCode, template de 1 minuto para **Claude Code** (escopo fechado em OpenCode, Hermes e Claude Code).
      O iCode Dive ganha alcance listando 12 agentes; aqui já existe o servidor MCP genérico, falta o "como plugar em X".
- [ ] **Modo local validado ponta a ponta** (Ollama/qwen4) e **modo guia** em 2 monitores — documentar com exemplo real.

### C. Vitrine (onde a estrela nasce)

- [ ] **README com vitrine em inglês como padrão** (hoje `README.md` é PT e `README.en.md` é secundário). Primeira dobra precisa ter:
      **banner/logo + GIF ou vídeo de 30–60 s + frase de posicionamento + comando de instalação + 3 bullets do diferencial**.
      Hoje o README **não tem nenhuma imagem** (`grep '!\[' README.md` → vazio).
- [ ] **Vídeo demo de 45–90 s** mostrando a experiência "Skydive": `/bemtevi-guia` no OpenCode desenhando callouts numerados com seta;
      depois uma tarefa real (`/bemtevi abra o Bloco de Notas e escreva ...`), a confirmação física (Enter/Esc) e o multi-monitor.
      Publicar no YouTube + arquivo leve/GIF no README. (Vídeo nativo no X foi o que viralizou o Freefall: 330k views.)
- [ ] **Landing page** (GitHub Pages) com vídeo, instalação, tabela comparativa honesta, benchmark, segurança, link "Star on GitHub". Preencher `homepage` do repositório (hoje `null`).
- [ ] **Social preview 1280×640** + descrição/tópicos do repo (`computer-use-agent`, `skydive`, `freefall-alternative`, `desktop-automation`, `hermes-agent`, `opencode`).
- [ ] **Higiene open source**: `CHANGELOG.md`, `SECURITY.md`, `CODE_OF_CONDUCT.md`, templates de issue/PR, Discussions habilitado, 5–10 `good first issue` reais, roadmap visível.
- [ ] **Comparativo honesto na frente do README** (já existe `docs/competitors.md`): tabela curta "vs Freefall / OpenSky / DeskDive / iCode Dive" — sem inventar números.

## 3. Lançamento → 1k estrelas (o que realmente move o contador)

**Conta de chegada:** 1.000★ costuma exigir ~30–80 mil impressões somadas (vídeo + posts + newsletters), com conversão de 1–3% em estrela.
Freefall fez 330k views no X → 1.200★ no 1º dia; isso é exceção. Plano-base: **150–300★ no dia do launch + 50–150★/semana** com 3–4 publicações fortes → 1k em 3–8 semanas.

**Assets antes do launch**
- vídeo principal (60–90 s) + 2–3 cortes verticais (30 s) para X/Shorts/Reels;
- 3–5 GIFs (callouts, confirmação, multi-monitor, local);
- post técnico ("Como construí uma alternativa open-source ao Skydive para Windows dentro do OpenCode/Hermes") com arquitetura, benchmark e limitações;
- README/landing revisados por 2–3 pessoas de fora (teste de "entendi e instalei em 2 min").

**Sequência de canais**
1. **X/Twitter** (thread com vídeo nativo, hook: "O Skydive é US$ 100/mês e só macOS. Fiz uma alternativa open-source que roda dentro do OpenCode/Hermes no Windows, com o modelo que você quiser"). Fixar post no perfil.
2. **Hacker News — Show HN** e **Product Hunt** (ter–qui, ~9–11h ET). Responder todos os comentários no dia.
3. **Reddit**: r/opencode, r/LocalLLaMA (modo 100% local), r/selfhosted, r/Windows, r/ArtificialInteligence — posts adaptados, não copiar/colar.
4. **Comunidades**: Discord/GitHub do OpenCode, comunidade Hermes, **TabNews + LinkedIn PT-BR + X BR** (o diferencial PT-BR e multi-monitor são bons ganchos locais).
5. **Awesome lists** (PRs): `Awesome-SkyDive`, `awesome-opencode`, `awesome-mcp-servers`, `awesome-computer-use`, `awesome-windows`.
6. **Newsletters e criadores** de AI/agents e de Windows/BR.

**Depois do launch (30 dias)**
- responder issues em <24 h; transformar bugs em fixes + release notes;
- 1 post de progresso por semana com números reais (downloads, tarefas concluídas, latência, correções);
- 1 vídeo novo a cada 1–2 semanas (ex.: "ele explica a tela em callouts", "100% local sem API", "quanto custa por tarefa");
- transformar usuários em contribuidores: issues `good first issue`, agradecer PRs, creditar no changelog.

**Métricas para acompanhar** (semanais): estrelas, clones/visitas (GitHub traffic), downloads PyPI, instalação→primeira tarefa, issues abertas/resolvidas, views do vídeo, taxa visitante→estrela.

## 4. Paridade/diferenciação (P1 — depois do lançamento, ou antes se quiser brigar de igual)

- **Motor realtime** (OpenAI Realtime / Gemini Live / Qwen-Omni-Realtime via function calling): o Skydive e o iCode Dive já estão aí; o bemtevi hoje é semi-realtime (parciais + early-start + loop reativo + barge-in). Plugar como 4º motor mantendo o harness é o próximo salto técnico — e rende um ótimo post com benchmark próprio.
- **Instalador one-liner** (`irm .../install.ps1 | iex`) e, depois, winget/scoop.
- **Auto-update** (`bemtevi upgrade`) e bandeja do Windows.
- **Cross-platform** (Linux/macOS) — o Freefall domina macOS; Windows-first continua sendo o posicionamento até ter tração.
- **Site de docs** e traduções (ES/ZH) — só faz sentido com tração internacional.

## 5. Ordem recomendada (2 semanas até o launch)

| Quando | Entregas |
|---|---|
| Semana 1 | PyPI + `v1.0.0` + `onboard`/`doctor` + README EN vitrine + benchmark das 12 tarefas + teste em VM limpa |
| Semana 1–2 | Vídeo demo + GIFs + landing page + social preview + CHANGELOG/SECURITY/templates + 5 good first issues |
| Dia do launch | X thread + Show HN + Product Hunt (mesma semana, dias diferentes) + Reddit + TabNews/LinkedIn |
| Semanas 3–6 | 1 post/semana + 1 vídeo/2 semanas + PRs em awesome lists + responder issues em <24 h + release 1.1 com correções |

## 6. Valor de portfólio

O que brilha no portfólio não é só o número de estrelas: é o **case study** com vídeo, arquitetura, benchmark reproduzível, decisões de segurança e tração medida
(★, downloads, usuários, issues resolvidas, latência/custo). 1k★ é a consequência de executar os itens acima e saber contar essa história.
