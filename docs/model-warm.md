# Preparação e reutilização do Codex

No Windows, a barra pode preparar o processo, a conversa efêmera e as ferramentas depois que
você escolhe o Codex e vincula uma janela com **Alt+2**. O consentimento do cliente precisa estar
registrado. A preparação não lê a tela e não envia um pedido ao modelo. A imagem inicial é lida
depois de enviar a tarefa, no mesmo servidor que validará a primeira ação. Se a imagem faltar,
o modelo deve observar primeiro. O modo privado desativa essa antecipação da imagem.

O perfil Rápido usa esforço baixo. Os demais usam esforço médio. A velocidade de inferência
continua dependendo da conta, do serviço e da rede. A sessão preparada expira após dois minutos.

O Bemtevi pode manter um processo de `codex app-server` via stdio por até 120 segundos
de inatividade após o fim de uma tarefa. A CLI autenticada controla a conexão com o
provedor e o cache remoto. O aquecimento não envia pedidos de modelo em segundo plano.

A barra ativa essa opção ao selecionar Codex. Nas outras entradas, use
`$env:BEMTEVI_CODEX_WARM = "1"` antes de iniciar o Bemtevi no PowerShell.
Use `"0"` para desativar. A reutilização ocorre entre tarefas do mesmo processo Python.
Execuções independentes da CLI não compartilham recursos.

Em Python, monte uma instância por tarefa após obter consentimento para o destino.

```python
from bemtevi.codex_warm import prewarm
from bemtevi.engines import EngineRun
from bemtevi.mcp_clients import CodexStreamParser, codex_command

# Depois do consentimento, fora da thread de interface.
env = {"BEMTEVI_CODEX_WARM": "1"}
cmd = codex_command(exe, "gpt-6.1-terra", server, effort="low")
prepared = prewarm(cmd, env_extra=env)

# Só após o pedido do usuário, com janela vinculada e modo privado desligado.
run = EngineRun(
    cmd,
    CodexStreamParser(),
    prompt_stdin=prompt,
    initial_observe=True,
    env_extra=env,
    on_event=on_event,
)
run.start()
run.wait()
```

No app-server com `gpt-6.1-terra` e esforço `low`, a instrução base orienta o modelo a
usar as duas ferramentas de desktop sem preâmbulo. Para essa conversa efêmera, o cliente
pede ao Codex que inicie o MCP com a conversa, omita as instruções automáticas de skills,
desative as skills integradas e a ferramenta local `view_image`, dispense o resumo do
raciocínio e responda com verbosidade baixa. As imagens seguem anexadas sem alteração.
Confira as opções na [referência do Codex](https://developers.openai.com/codex/config-reference/).
O cliente dispensa notificações parciais de texto e raciocínio. Nenhum nível
prioritário é solicitado. Se o perfil local indicar uma tarifa especial, o cliente
recorre a `exec --ignore-user-config`. Se o pedido chegar durante a preparação para
o mesmo destino e configuração, o cliente espera até um segundo pelo processo em curso.

Para um ensaio com capturas próprias já autorizadas, substitua `initial_observe=True`
por `initial_images=[png_ou_jpeg, ...]` com os bytes originais. A rota aquecida mantém
ordem, resolução e codificação. A rota fria envia apenas texto. O pedido precisa
orientar o modelo a observar se a imagem estiver ausente.

Cada tarefa recebe diretório temporário, conversa efêmera e MCP próprios.
O chamador pode incluir contexto da conversa atual no pedido. O transporte não adiciona histórico de outras tarefas.
O MCP continua aplicando `--client-mode` e as confirmações físicas. O Codex usa sandbox de
leitura, com shell, busca web e compartilhamento de MCP desativados. Antes de enviar o texto,
o transporte exige login ChatGPT e confere que o catálogo MCP ativo oferece somente
`bemtevi_observe` e `bemtevi_act`. Provedores personalizados, outro MCP chamado
`bemtevi` e versões incompatíveis da CLI podem impedir a reutilização.

Se a preparação falhar, o Bemtevi pode usar `codex exec` antes do envio. Desde a tentativa
de enviar `turn/start`, nenhuma falha provoca repetição automática. Confira o estado do
aplicativo antes de tentar novamente. O limite de espera do turno é de 15 minutos.
`run.stop()` cancela o trabalho e descarta o processo.
`bemtevi.codex_warm.close()` libera o processo ocioso.

Meça de `start()` até a primeira ação validada no aplicativo. Separe os resultados pelo
valor de `run.codex_transport` após `wait()`.

| Valor | Execução |
| --- | --- |
| `cold` | CLI convencional, inclusive após falha de preparação |
| `started` | Processo app-server novo |
| `reused` | Processo app-server reutilizado |
| `prepared` | Processo, conversa e MCP preparados antes do pedido |

Ao preparar a conversa, o cliente enumera todos os servidores e exige uma única conexão ativa, com as duas ferramentas autorizadas. Antes de enviar o pedido para uma conversa já preparada, consulta a conta e pede o estado da conexão pelo nome `bemtevi` e pelo identificador da conversa. A consulta usa `toolsAndAuthOnly` e exige que as duas respostas correspondam aos pedidos. Uma alteração no arquivo de configuração, uma notificação de mudança no servidor ou a perda da identidade da conta invalida a preparação. Essas verificações ocorrem antes do envio do texto e das imagens.

Após `wait()`, `run.codex_timings` guarda os marcos alcançados pelo app-server em
segundos desde `start()`, sem texto ou imagens.

| Chave | Marco |
| --- | --- |
| `account_s` | Recebimento da resposta de conta na revalidação de conversa preparada |
| `catalog_s` | Recebimento da resposta do catálogo MCP na mesma revalidação |
| `ready_s` | Conta e catálogo conferidos |
| `sending_s` | Início do envio de `turn/start`, após montar as imagens |
| `submitted_s` | Escrita no canal local concluída |
| `accepted_s` | Resposta local de `turn/start` recebida |
| `first_tool_s` | Primeiro `item/started` de ferramenta MCP do modelo |
| `first_act_s` | Primeiro `item/started` de `bemtevi_act` |

Os marcos de ferramenta excluem a observação inicial feita pelo cliente. Podem faltar se o
modelo não usar ferramentas ou a CLI omitir o evento. Cronometre à parte a captura
externa, o recebimento da chamada pelo MCP e a confirmação do efeito no aplicativo.
O intervalo entre `accepted_s` e `first_act_s` pode incluir rede e outras chamadas.
Para comparar o contexto com a mesma tarefa e imagem, consulte `run.codex_first_usage`.
O dicionário contém só contagens numéricas da primeira atualização válida de consumo
do turno (`inputTokens`, `cachedInputTokens`, `outputTokens`, `reasoningOutputTokens`).
Ele fica vazio se a CLI não informar consumo. A atualização pode chegar após a ação.

Os testes em `tests/test_codex_warm.py` usam um processo JSONL simulado. A verificação
local no Windows com Codex 0.177.4, perfil temporário sem credenciais e resposta de conta
simulada iniciou duas conversas e conferiu o MCP sintético no mesmo processo. Nenhum
pedido foi enviado ao modelo nesse teste. Ganhos de latência exigem medição real.

## English

Setup checks the entire MCP inventory and requires a single active server. At checkout the app-server receives the account and named connection queries together. The connection query identifies the prepared thread and the Bemtevi server. Both replies must pass validation before any prompt or image is sent. Changes to the profile or account invalidate the prepared session.

For a bound window with prior client consent, the panel can prepare an empty MCP thread.
The first frame is captured after submission and only when private mode is off. Fast mode
uses low reasoning effort. A prepared thread is reported as `prepared`.
The popup enables this option for Codex by default. Other entry points can set
`BEMTEVI_CODEX_WARM=1` to reuse a local Codex app-server for up to 120 idle seconds
within one Python process. Set it to `0` to disable reuse. Each request starts a fresh
ephemeral thread and MCP server. Caller-provided context and desktop consent still apply.
For prepared threads, Bemtevi sends account and MCP catalog reads back-to-back with a
shared ten-second deadline. Both checks and the authentication file recheck must pass
before initial MCP capture or turn submission. The server may serialize these reads.
An incompatible setup can fall back to `codex exec` only before prompt submission.
If a turn fails after submission, inspect the application before retrying.
`run.codex_transport` reports `cold` for exec, `started` for a new app-server or `reused`
for an existing process. Remote cache reuse and latency gains are unverified.

With `gpt-6.1-terra` and `effort="low"`, warm threads request desktop-specific base
instructions, eager MCP startup, low verbosity and no reasoning summary. They disable
automatic skill instructions, bundled skills and local `view_image` for the thread,
keeping inline images unchanged. Special service tiers trigger
cold fallback. A matching in-flight preparation can be joined for up to one second.
For authorized benchmarks, supply original PNG or JPEG bytes via `initial_images`
instead of `initial_observe=True`. Cold exec sends only text, so instruct the model
to observe if no frame is attached. After `wait()`, `run.codex_timings` reports
elapsed seconds from `start()` to account and catalog replies during prepared thread
revalidation (`account_s`, `catalog_s`), completed validation (`ready_s`), local turn write start and
end (`sending_s`, `submitted_s`), local turn acknowledgement (`accepted_s`), first model
tool start (`first_tool_s`) and first action tool start (`first_act_s`), when available.
Measure actual MCP receipt and application effects separately. `run.codex_first_usage`
holds only numeric input, cached input, output and reasoning counts from the first
valid usage update for this turn. It stays empty if no such update arrives.
