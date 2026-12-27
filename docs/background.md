# Cursor próprio e entrada em segundo plano

## Como reconhecer a ação do MCP

No Windows, a seta azul e amarela traz o nome **Bemtevi**. Ela acompanha cliques e arrastos
mesmo quando o chat não abriu a barra flutuante. Ao digitar, ela indica o campo identificado
pela acessibilidade, a última posição do agente ou o canto da janela. Nesse último caso a
seta indica qual janela está em uso. Ela não indica a posição exata de inserção do texto.
O marcador desaparece após alguns segundos sem ações ou ao encerrar o processo.

O MCP normal respeita `--headless`, `--no-hud`, `hud.enabled=false` e `overlay.cursor=off`.
Em `--workspace` a seta da janela tem ciclo próprio e pode aparecer mesmo sem HUD.
Use `overlay.cursor=off` para ocultá-la também nesse modo. Alterações de versão ou configuração
exigem uma nova sessão do servidor. A skill é um guia para o cliente. A barra fechada por si só
não identifica qual executor o chat escolheu.

## Troca de documentos

Cada sessão de segunda tela permanece na janela escolhida. Se o mesmo processo tiver duas
janelas, escolha a desejada por título exato ou HWND. Selecione outra janela pela barra
depois de concluir a ação pendente. O cliente MCP deve observar de novo antes de enviar
comandos quando a janela ou o documento mudar.

No Calc, uma fórmula pendente pode receber referências de outra planilha. A caixa de endereço
vazia é um sinal desse estado. O Bemtevi suspende a ação quando detecta esse sinal e confere
a seleção entre comandos. Conclua a edição no documento de origem, volte ao destino e peça
uma nova observação. O agente não cancela edições alheias. Se a interface de acessibilidade
ocultar a caixa de endereço, a verificação de célula pode ficar indisponível.

## Trabalhar em uma janela da segunda tela no Windows

Mova o aplicativo de trabalho para um monitor secundário. Na barra de conversa, use **Alt+2**
ou **⋯ → Segunda tela** e escolha a janela. Volte ao monitor principal. A barra indica o processo
selecionado. Para encerrar a vinculação, abra o mesmo menu e escolha **Voltar ao modo normal**.
Só é possível trocar de destino com a tarefa parada. A seleção da barra vale para essa sessão.

Na CLI, `bemtevi workspaces` mostra os processos, títulos e números das janelas elegíveis.
Use um título exato, um processo que tenha uma única janela na tela secundária ou o número
exibido pelo comando. Substitua `123` pelo identificador atual.

```powershell
bemtevi workspaces
bemtevi observe --workspace hwnd:123 --out janela.png
bemtevi mcp --workspace hwnd:123
```

Com uma janela de teste compatível já aberta, o comando abaixo solicita um traço contínuo.
As posições são pares X Y em pixels da imagem da janela. Antes de agir, confira os pontos em
`janela.png`. A ferramenta `bemtevi_act` também aceita `stroke` com 2 a 1024 pontos.

```powershell
bemtevi act --workspace hwnd:123 --workspace-input touch "stroke 250 340 270 330 310 350 355 342"
```

- O modo **auto** escolhe toque secundário para conteúdo WinUI, incluindo o Paint, e mensagens
  locais para janelas clássicas. `--workspace-input touch` e `--workspace-input messages` permitem
  escolher o transporte. O toque atual cobre um ou dois toques à esquerda e arrastos. O clique
  direito por toque fica indisponível. Nem todo controle aceita digitação e atalhos por mensagens.
- A seta azul com contorno amarelo acompanha os pontos do agente, inclusive no MCP sem popup.
  O pequeno indicador de toque recebe o primeiro contato. O aplicativo recebe o segundo. O
  Windows pode ocultar a seta física enquanto há toque. Nesse caso o bemtevi mostra uma cópia
  visual na posição do mouse sem mover o dispositivo. A opção `overlay.cursor=off` oculta a seta do agente.
- A captura usa `PrintWindow` em resolução nativa. Ela contém somente o alvo. Se a janela mudar
  de processo ou de monitor, fechar ou deixar de responder à captura, a sessão não segue o aplicativo
  ativo. Um ponto coberto interrompe a ação. O usuário pode continuar trabalhando no monitor principal.
- Se você usar a tela vinculada, a ação pode ser cancelada no meio do caminho. Confira o resultado
  antes de retomar. **Esc duas vezes** interrompe o lote quando os atalhos estão ativos. O modo guia
  continua sem injeção de entrada. As regras de risco, campos protegidos e confirmação continuam valendo.
- O mesmo processo de servidor MCP não aceita `open`, `focus`, `rebind=true` ou `background=false`
  para mudar de janela. Essas restrições valem para as ferramentas do bemtevi. Outros servidores
  e ferramentas independentes do cliente não herdam o vínculo.

## Diálogos e controles que mudam de lugar

Na janela vinculada, atalhos como Ctrl+O, Ctrl+P, Ctrl+Shift+S e Alt+F4 e botões reconhecidos
como abertura de diálogo são recusados antes do envio. Isso também vale para rótulos com
reticências. Se for necessário abrir o diálogo, assuma essa etapa e feche-o antes de retomar.
O agente nunca escolhe uma resposta automática para a caixa. Quando um diálogo bloqueia a
janela, a próxima ação falha e os comandos que dependiam dela são cancelados.

O monitor acompanha a ação e permanece atento por até 1,5 segundo após o comando enquanto o
servidor está aberto. Se o destino assumir o foco, o Bemtevi interrompe o lote. Com
`desktop.focus_restore=true` e os hooks funcionando, tenta devolver o foco à janela anterior
apenas se o operador não interveio, o processo continua o mesmo e nenhuma terceira janela
substituiu o destino. O programa não simula Alt nem força a ativação quando o Windows recusa.

A referência `#N` vale para o controle observado. Se o rótulo, a identidade ou a posição
mudarem, observe novamente antes de escolher a nova referência. Na digitação em uma janela
SALFRAME do LibreOffice, o agente espera uma mudança visível antes de continuar. Uma diferença
de pixels não comprova que a fórmula ou o texto foram gravados. Confira o resultado no aplicativo.

**Limite atual.** A segunda tela compartilha a sessão do Windows, que permite a um aplicativo
ativar a própria janela. O bemtevi evita solicitar foco e interrompe a entrada ao detectar o alvo
ativo. Isso não garante foco permanente em todos os programas. Na prova local com o Paint 11, o
lançamento e uma interação com a caixa de cores puderam ativar o aplicativo. A edição artística foi
interrompida a pedido do operador e não conta como tarefa concluída. Não habilite o modo físico para
contornar uma pausa enquanto usa o PC.

## Cursor padrão sem vínculo de janela

Por padrão o agente indica o alvo com uma seta na tela e tenta agir por UI Automation ou por mensagens da janela. Se o destino recusar o clique, arrasto, rolagem, texto ou tecla, o agente adia a ação. O lote MCP termina ali. Isso vale em um ou mais monitores, com ou sem janela fixada.

`desktop.own_cursor_fallback` vem como `never`. Configurações antigas com `auto` também preservam o mouse. O desenho da seta é uma indicação visual. Uma janela pode ignorar mensagens mesmo se o Windows as tiver aceitado. Antes de seguir, confira o estado do aplicativo.

## Como escolher

```powershell
bemtevi doctor --offline
bemtevi config set desktop.own_cursor true
bemtevi config set desktop.own_cursor_fallback never
bemtevi config set desktop.background_fallback false
bemtevi act --background 'click #6'
```

O servidor aceita `bemtevi_act(..., background=true)` e `bemtevi_run_task(..., background_mode=true)`. O cliente não pode habilitar a entrada física passando `false` quando o servidor usa o cursor próprio ou o modo em segundo plano. Reinicie processos MCP abertos antes da atualização para carregar o código novo.

A CLI local permite `--foreground` para uma execução com o mouse e o teclado do sistema. A opção persistente `desktop.own_cursor_fallback="always"` autoriza o empréstimo em caso de falha e permite usar o teclado físico. Use apenas se aceitar disputar esses dispositivos. O backend Linux X11 ainda precisa de entrada física para executar ações. O modo guia continua disponível sem injeção de entrada.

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
4. O overlay do cursor continua funcionando (seta azul-marinho deslizando até o alvo); os efeitos automáticos de halo/ripple/anel/HUDs foram removidos — só o ponteiro não se mexe.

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

## Co-work em dois monitores (v0.23.0)

Com `desktop.monitor_isolation=true` (padrão), o agente fica **fixado ao monitor/janela** em que começou: se você
clicar, digitar ou rolar no outro monitor, a próxima observação continua sendo a janela do agente (o resumo mostra
`humano: '…' (outro monitor — ignorado)`). Um diálogo do mesmo processo ou uma janela no mesmo monitor continua
sendo seguido normalmente; `focus "Título"`, `open` e `bemtevi_observe(rebind=true)`/`bemtevi_act(rebind=true)`
movem o pin quando você quiser.

- `desktop.monitor_isolation_ttl_s` (padrão 120 s): em chamadas MCP interativas sem tarefa ativa, o pin expira
  após esse tempo parado; tarefa ativa (Dive/Live) nunca expira.
- `safety.input_scope="monitor"` (padrão; `"global"` volta ao antigo): teclado/mouse no **outro monitor** não pausa
  nem aborta o agente. `Esc`×2, PTT e Enter/Esc da confirmação continuam globais.
- A entrada de texto e atalhos pelo cursor próprio usa a janela de destino por padrão. A configuração `desktop.background_typing` afeta a tentativa em segundo plano antes do empréstimo quando este foi autorizado localmente.
- `desktop.focus_restore=true` permite tentar devolver o foco após um empréstimo autorizado. Não garante que o Windows aceitará a restauração.
- `desktop.own_cursor_fallback="always"` afeta o cursor próprio. `desktop.background_fallback=true` afeta o modo de fundo selecionado localmente. São opções separadas.

Diagnóstico: `bemtevi doctor` lista os monitores e o estado do isolamento. Em monitores únicos ou com
`desktop.monitor_isolation=false`, o comportamento é o clássico (segue o foreground).

## Conflitos com cliques do humano (v0.23.1)

O cursor próprio libera o **movimento** do mouse, mas cliques físicos têm prioridade sobre o agente:

- **Clique/arrasto/roda físicos no monitor do agente contam como atividade humana** mesmo com
  `desktop.own_cursor=true` (antes só o teclado pausava). Em tarefa Dive/Live isso pausa o agente;
  numa ação em voo (`click`, `drag`, `type`, `press`, `scroll`) aborta a ação; no outro monitor
  (co-work) continua ignorado.
- **Janela de silêncio antes de agir**: `safety.human_quiet_ms` (padrão 250 ms) — se você acabou de
  clicar/digitar no monitor do agente, o Executor espera esse silêncio antes de agir. Se sua
  entrada continuar por mais de `safety.human_guard_max_wait_ms` (padrão 800 ms), a ação é
  **adiada** com o aviso “você está usando o mouse/teclado — ação adiada para não conflitar” em
  vez de clicar junto. Em `bemtevi_act` (OpenCode/MCP), o lote inteiro para e os comandos
  restantes são cancelados com registro explícito.
- **Empréstimo opcional**. Com uso físico autorizado localmente, o agente vigia ambos os monitores durante o gesto. Se detectar movimento humano, interrompe a ação e evita desfazer a posição escolhida pelo usuário.
- Enter/Esc físicos que respondem à pílula de confirmação não contam como takeover.

Configs: `safety.human_quiet_ms`, `safety.human_guard_max_wait_ms`, `safety.input_scope="monitor"`
(já existente). Em `desktop.own_cursor=false` o movimento também volta a pausar (takeover clássico).
