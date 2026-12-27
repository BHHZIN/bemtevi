# Comparativo rápido (dez/2026)

> Registro histórico. As versões e condições deste documento não representam uma comparação oficial da RC12 ou da v1. [Protocolo de comparação](comparison-protocol.md).

| | **bemtevi** | OpenAI Skydive | Freefall | Opensky (saadkamal) | DeskDive | iCode Dive |
|---|---|---|---|---|---|---|
| Licença | MIT | fechado | MIT | MIT | MIT/Apache-2.0 | Apache-2.0 |
| Stack | Python + MCP + Tk | nativo macOS/Windows + nuvem | Python + Swift/SwiftUI | Electron | Rust | Electron + Go |
| Plataformas | **Windows** (MVP) | macOS, Windows | macOS (Win/Linux preview) | Mac/Win/Linux | Win/Mac/Linux | Win/Mac/Linux |
| Onde vive | **dentro do Hermes/OpenCode** (skill + MCP) | app ChatGPT | app próprio + MCP | app próprio | app + MCP | app próprio + MCP |
| Voz | PTT global, faster-whisper local ou nuvem, barge-in; roteia p/ Dive/OpenCode/Hermes | full-duplex | PTT, local/cloud | embutida | Whisper local | realtime (Qwen-Omni/Gemini Live) |
| Escolha de modelo | planner/decider/stt por `provedor:modelo` (OpenCode Go, Ollama/Qwen 4, OpenAI-compatible…) | GPT‑6.1 Terra | qualquer provedor | ChatGPT, local, chaves | local/qualquer | Qwen-Omni-Realtime, Gemini Live |
| Loop | planner + decider, linhas em streaming, gramática instantânea PT/EN | vídeo contínuo + áudio no modelo | planner + decider, linhas, gramática instantânea | plano/ação | captura rápida (<6 ms) | realtime |
| Segurança | confirmação física por hooks, bloqueios duros, modos, private, consent, journal | sondas inline, revisão, Esc×2 | safety gate, Esc×2, input vence | regras de confirmação | lock físico | políticas, aprovação |
| Pegada | `uv tool install`, sem Electron | app pesado, US$ 100+/mês | app nativo | ~130–190 MB updates | binário 17 MB | Electron |

## O que inspiramos do Freefall (e o que é nosso)

- **Do Freefall**: divisão planner + decider; comandos em linha executados em streaming; gramática instantânea sem modelo;
  modos (dry-run/review/auto/guide); “pergunta só antes do que não dá para desfazer”; consentimento antes do
  primeiro frame; modo privado por janela; demo offline; relógios/JSONL/`replay`/`bench`/`doctor --ping`;
  MCP com `observe/run_task/task_status/act/decide/stop/set_mode`; exemplo de “sua entrada vence”.
- **Nosso**: foco Hermes + OpenCode como superfície principal; Windows-first com UIA híbrido + SendInput; seleção de
  modelo por papel com OpenCode Go (incluindo catálogo ao vivo com visão/preço/uso mensal) e Ollama/Qwen 4; confirmação
  física via hooks globais (Enter/Esc funcionam sem foco de janela); gramática instantânea em PT-BR e inglês; private
  mode com recorte real da janela; validação de elemento antes de agir; `bemtevi voice` com roteamento para o OpenCode.
