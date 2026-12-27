# Cursor próprio e entrada em segundo plano

## Como reconhecer a ação do MCP

No Windows, a etiqueta da seta identifica clientes MCP conhecidos, como **BT · Codex**
e **BT · Hermes**. O nome vem da apresentação do cliente na conexão, serve apenas para
orientação visual e não concede permissões. Para clientes desconhecidos, aparece **Bemtevi**.
Os lotes paralelos mantêm a numeração por janela. A seta acompanha cliques e arrastos
mesmo quando o chat não abriu a barra flutuante. Ao digitar, ela indica o campo identificado
pela acessibilidade, a última posição do agente ou o canto da janela. Nesse último caso a
seta indica qual janela está em uso. Ela não indica a posição exata de inserção do texto.
O marcador desaparece após alguns segundos sem ações ou ao encerrar o processo.

A seta tem um ciclo de vida próprio. O painel e o microfone podem ficar desligados. A integração protegida do Codex indica a janela na primeira observação, mostra o cursor antes da ação e mantém o marcador por 12 segundos após a última atualização ou até o fim da sessão. O marcador ignora cliques e não pede foco. No restante do aplicativo, a opção `overlay.cursor=off` permite ocultar a indicação.

Use as ferramentas do servidor `bemtevi_desktop` quando ele estiver configurado no Codex. Outros controladores, ferramentas de automação e scripts que só leem informações do Windows não passam pelo executor do Bemtevi. O marcador não representa ações de outros programas.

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

- No Windows, **auto** e **messages** usam mensagens. O MCP e as sessões do Codex não enviam toque. O Windows pode converter toque em eventos do mouse. O transporte experimental **touch** exige seleção explícita na CLI local, fora do Codex. Nem todo aplicativo aceita entrada por mensagens.
- A seta identificada acompanha o trabalho em uma camada sem ativação.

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

No Windows, a configuração antiga de empréstimo não autoriza entrada física automática. Somente uma sessão local iniciada explicitamente com `--foreground`, fora do Codex e do servidor MCP, pode usar os dispositivos compartilhados. O modo guia permanece sem injeção de entrada.

## Como funciona

O executor protegido envia cliques, arrastos, rolagem e teclas à janela por mensagens do Windows. A automação de interface identifica os controles e ajuda a verificar o destino. O comando `move` desenha a seta do agente. Os pedidos de foco, abertura de aplicativos ou compartilhamento do mouse são recusados em sessões protegidas. A aplicação pode ignorar a mensagem ou ativar uma janela por iniciativa própria. Observe o estado após uma operação incerta.

## O que foi validado ao vivo (Windows 11)

- `type #N "bg ola 42"` em um Bloco de Notas **em segundo plano** (outra janela em foco): texto anexado via
  `WM_CHAR (elemento)` em ~158 ms; cursor físico não mudou de posição; a janela de foco do usuário continuou em
  primeiro plano.
- `click #N` em botão UIA do mesmo app em segundo plano: `UIA Invoke` em ~681 ms. Observação: alguns `Invoke`
  podem ativar a janela alvo (o ponteiro não se move).
- `press enter` em segundo plano: enviado por `PostMessage teclas` (best-effort; combinações com `Ctrl`/`Alt` podem
  não ser reconhecidas por apps que consultam `GetKeyState`).
- `click` em controles desenhados sem HWND/UIA (ex.: canvas, jogos, partes de Electron/Chromium) pode ser ignorado
  pela aplicação. Confira o efeito na janela antes de prosseguir.

## Limitações

- **Best-effort por app**: UIA depende de o app expor controles; mensagens sintéticas funcionam bem em controles
  clássicos/Edit, mas alguns apps (Chromium, apps imersivos, jogos) ignoram `PostMessage` de mouse/teclado.
- `type` sem `#N` pode falhar em segundo plano (`background: não achei campo editável`): use `type #N`.
- `drag` e atalhos (`press ctrl+s`) em background são tentativas (mensagens de janela), não garantias.
- O servidor MCP não converte recusas em entrada física.
- Segurança: a política é avaliada exatamente como no modo clássico (confirmação de risco, senhas, cofre,
  elevação, repetição etc. continuam bloqueando antes da execução).

## Co-work em dois monitores (v0.23.0)

Com `desktop.monitor_isolation=true` (padrão), o agente fica **fixado ao monitor/janela** em que começou: se você
clicar, digitar ou rolar no outro monitor, a próxima observação continua sendo a janela do agente (o resumo mostra
`humano: '…' (outro monitor — ignorado)`). Um diálogo do mesmo processo ou uma janela no mesmo monitor continua
sendo seguido normalmente; fora da segunda tela, os pedidos explícitos de `bemtevi_observe(rebind=true)`
movem o pin quando você quiser.

- `desktop.monitor_isolation_ttl_s` (padrão 120 s): em chamadas MCP interativas sem tarefa ativa, o pin expira
  após esse tempo parado; tarefa ativa (Dive/Live) nunca expira.
- `safety.input_scope="monitor"` (padrão; `"global"` volta ao antigo): teclado/mouse no **outro monitor** não pausa
  nem aborta o agente. `Esc`×2, PTT e Enter/Esc da confirmação continuam globais.
- A opção `desktop.focus_restore=true` permite tentar devolver o foco após a ativação involuntária de uma janela vinculada. O Windows pode recusar o pedido.
