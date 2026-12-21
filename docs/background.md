# Background mode (agir sem mover o cursor)

No modo padrão o bemtevi move o ponteiro suavemente até o alvo (você acompanha o clique). No **background mode**
o cursor físico fica onde o humano o deixou: o bemtevi usa **UI Automation** e, quando necessário, **mensagens de
janela** para agir na janela observada.

## Como ativar

```powershell
bemtevi act --background 'click #6'          # uma chamada
bemtevi run --background "feche este diálogo" # tarefa Dive inteira (também no popup)
bemtevi popup --background                    # motor Dive do popup
bemtevi voice --background                    # daemon de voz
bemtevi config set desktop.background true    # padrão global
bemtevi config set desktop.background_fallback true  # usa o modo clássico se o background falhar
```

No MCP (`OpenCode`/`Hermes`/qualquer cliente): `bemtevi_act(commands="...", background=true)` e
`bemtevi_run_task(text=..., background_mode=true)`. `--foreground` / `background=false` forçam o modo clássico
mesmo com o config ligado.

## Como funciona

1. **UI Automation primeiro** (`window pattern`):
   - `click #N` / clique em coordenada: procura o controle UIA (pelo `runtime_id` do `#N` ou pelo ponto) e tenta, em
     ordem: `Invoke`, `Toggle`, `SelectionItem`, `ExpandCollapse`, `LegacyIAccessible.DoDefaultAction` (subindo até
     4 ancestrais). O detalhe do resultado mostra qual padrão foi usado (ex.: `UIA Invoke`).
   - `type #N "texto"`: usa o `NativeWindowHandle` do controle (postando `WM_CHAR`, que **anexa no cursor** como
     digitar de verdade) ou `ValuePattern.SetValue` (anexa ao valor atual) quando não há janela nativa.
   - `type "texto"` sem `#N`: manda `WM_CHAR` para o controle com foco lógico da janela alvo
     (`GetGUIThreadInfo.hwndFocus`) — prefira `type #N` para maior compatibilidade.
2. **Mensagens de janela** (fallback):
   - clique: `WM_LBUTTONDOWN`/`WM_LBUTTONUP` (ou botão direito/meio) no filho mais profundo da janela no ponto;
   - scroll: `WM_MOUSEWHEEL`/`WM_MOUSEHWHEEL` (coordenadas de tela);
   - arrasto: sequência `WM_LBUTTONDOWN` → `WM_MOUSEMOVE` → `WM_LBUTTONUP`;
   - `press`: `WM_KEYDOWN`/`WM_KEYUP` para o controle com foco lógico.
3. **`move`** não move nada (retorna `background: cursor não movido`); **`focus`** e **`open`** continuam trazendo
   a janela para frente (são pedidos explícitos de troca de janela).
4. O overlay continua funcionando: halo, tipo/tecla/scroll, anel/ripple, trilha — só o ponteiro que não se mexe.

## O que foi validado ao vivo (Windows 11)

- `type #N "bg ola 42"` em um Bloco de Notas **em segundo plano** (outra janela em foco): texto anexado via
  `WM_CHAR (elemento)` em ~158 ms; cursor físico não mudou de posição; a janela de foco do usuário continuou em
  primeiro plano.
- `click #N` em botão UIA do mesmo app em segundo plano: `UIA Invoke` em ~681 ms. Observação: alguns `Invoke`
  podem ativar a janela alvo (o ponteiro não se move).
- `press enter` em segundo plano: enviado por `PostMessage teclas` (best-effort; combinações com `Ctrl`/`Alt` podem
  não ser reconhecidas por apps que consultam `GetKeyState`).
- `click` em controles desenhados sem HWND/UIA (ex.: canvas, jogos, partes de Electron/Chromium) pode ser ignorado
  pela aplicação; nesse caso o comando retorna falha explícita ou use `focus`/modo foreground.

## Limitações

- **Best-effort por app**: UIA depende de o app expor controles; mensagens sintéticas funcionam bem em controles
  clássicos/Edit, mas alguns apps (Chromium, apps imersivos, jogos) ignoram `PostMessage` de mouse/teclado.
- `type` sem `#N` pode falhar em segundo plano (`background: não achei campo editável`): use `type #N`.
- `drag` e atalhos (`press ctrl+s`) em background são tentativas (mensagens de janela), não garantias.
- Com `desktop.background_fallback = true`, quando o background falha o bemtevi repete a ação no modo clássico
  (movendo o cursor). O padrão é `false`: a falha é reportada com o motivo.
- Segurança: a política é avaliada exatamente como no modo clássico (confirmação de risco, senhas, cofre,
  elevação, repetição etc. continuam bloqueando antes da execução).
