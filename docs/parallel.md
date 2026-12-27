# Cursores simultâneos no Windows

Use `bemtevi workspaces` para identificar de duas a quatro janelas independentes, inclusive **documentos do mesmo aplicativo e do mesmo processo**. Mantenha cada uma inteiramente dentro de uma tela secundária, sem sobreposição com as outras. Deixe o mouse e o foco no monitor principal.

Abra cada documento em uma janela própria, com HWND distinto. Abas de uma única janela e diálogos dependentes não servem. No mesmo processo, escolha títulos diferentes, sem contar diferenças de maiúsculas, espaços ou asteriscos nas extremidades. O comando reserva cada PID até encerrar os lotes. Outra execução de `parallel` na mesma sessão do Windows que tente usar esse processo será recusada.

Use documentos independentes. Duas visualizações do mesmo arquivo podem ter títulos e controles diferentes. O bemtevi não consulta o caminho do arquivo nem isola o estado interno do aplicativo. Uma única thread de interface pode processar as mensagens em sequência.

O operador escolhe os HWNDs na linha de comando. Cada lista do arquivo UTF-8 corresponde a uma janela, na ordem dos parâmetros. Por exemplo, salve em `lotes.json` os comandos abaixo, ajustando as coordenadas em pixels a partir do canto superior esquerdo de cada janela.

```json
[
  ["move 80 100", "click 80 100"],
  ["move 60 120", "drag 60 120 160 150"]
]
```

```powershell
bemtevi parallel --hwnd 123 --hwnd 456 --file lotes.json
```

Em Python, a mesma operação recebe as janelas separadas dos comandos.

```python
from threading import Event
from bemtevi.parallel import run_parallel

stop = Event()
counts = run_parallel(
    [123, 456],
    [["move 80 100", "click 80 100"], ["move 60 120", "drag 60 120 160 150"]],
    stop=stop,
)
```

Cada janela tem uma seta visual numerada. Apenas `move`, `click` simples e `drag` são aceitos. Cliques e arrastos usam mensagens do Windows, sem injeção de mouse, teclado ou toque, sem usar a área de transferência e sem alterar ou restaurar o foco. Aplicativos podem ignorar mensagens ou assumir o foco por iniciativa própria. Verifique o efeito no aplicativo. O retorno conta comandos concluídos por janela.

O bemtevi verifica HWND, PID, executável, classe, título e posição durante a execução. Até uma mudança de título causada por uma edição interrompe os lotes. Antes de cada ação, quando a UI Automation expõe controles de documento, o bemtevi também verifica seus identificadores. Identificadores ausentes, alterados ou compartilhados no mesmo processo bloqueiam a rodada. Sem esses controles, a identificação depende da janela.

Cada rodada valida uma ação por janela e executa as ações em paralelo. Uma confirmação necessária bloqueia a rodada. Use a sessão individual para confirmar. Os modos guia e simulação impedem a execução paralela. O comando dispensa modelos e mantém o uso habitual de uma única janela inalterado.

Para interromper todos os lotes, pressione Esc duas vezes em um segundo ou sinalize `stop.set()` em outra thread. Intervenção nas telas do agente, janela movida, falha ou perda do alvo também cancelam as próximas ações. Mensagens já enviadas podem ter efeito.

## English

On Windows, select two to four non-overlapping windows with independent HWNDs, including documents in the same application and process with `bemtevi workspaces`. Keep each window fully on a secondary monitor and work on the primary monitor. Pass each HWND separately in the order of the UTF-8 JSON batches shown above. Coordinates are native pixels relative to each window. Each numbered pointer supports `move`, single `click` and `drag`. Input uses Windows messages only. The command does not inject mouse, keyboard or touch input, access the clipboard, activate windows or restore focus. Applications can ignore them, so verify results in the app. Counts indicate completed commands.

Use separate windows for independent documents. Tabs in one window and owned dialogs are unsupported. Within a process, titles must differ beyond case and surrounding spaces or asterisks. A second `parallel` run in the same Windows session cannot use a reserved PID. A shared UI thread can process messages sequentially.

The command checks HWND, PID, executable, class, title and bounds throughout execution. Even an edit that changes the title interrupts all batches. Before each action, exposed UI Automation document controls must have stable IDs unique within the process. Without these controls, identification relies on window metadata. Different views of one file can look distinct. The command cannot verify file paths or isolate shared application state.

Rounds run concurrently after policy checks. Guide and dry-run modes block execution. Use a single session for actions requiring confirmation. Press Esc twice within one second or call `stop.set()` from another thread to cancel pending actions. Human intervention on the agent monitors, a moved window or a failure stops all batches. Already sent messages cannot be undone.
