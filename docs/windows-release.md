# Instalar e validar o Bemtevi 0.24.0rc12

A RC12 é uma prévia para Windows x64. Confira a versão em [Releases](https://github.com/BHHZIN/bemtevi/releases). Se a RC12 não estiver disponível, use as [instruções para o código-fonte](../README.md#comece-sem-chave-de-api). O pacote inclui o transporte WebSocket e o áudio do Live. A transcrição local com Whisper continua opcional.

## Conferir a origem

O instalador ainda não tem assinatura Authenticode. Baixe o executável e `SHA256SUMS.txt` da mesma versão. No PowerShell, abra a pasta dos arquivos e compare o SHA-256 antes de executar.

```powershell
$file = 'bemtevi-0.24.0rc12-windows-x64.exe'
$actual = (Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash
$expected = Get-Content -LiteralPath .\SHA256SUMS.txt | Where-Object {
    $_ -match ('^[a-fA-F0-9]{64}\s+\*?' + [regex]::Escape($file) + '$')
}
if (@($expected).Count -ne 1 -or ($expected -split '\s+')[0] -ne $actual) {
    throw "O arquivo não confere com o manifesto."
}
"SHA-256 conferido"
```

O hash permite conferir se o arquivo recebido é o mesmo descrito no manifesto. Confira também a procedência do manifesto.

## Instalação por usuário

1. Abra **bemtevi-0.24.0rc12-windows-x64.exe**. O instalador funciona offline e inclui Python 3.12,
   Tk e o núcleo Rust 0.10.0. Os arquivos ficam em `%LOCALAPPDATA%\Programs\bemtevi\app`.
2. Escolha **Configurar o bemtevi**. Comece com **Testar sem chave**. A demonstração usa uma tela
   simulada e não movimenta o mouse do Windows.
3. Em **Integrações**, selecione apenas os agentes desejados. Para Hermes, instale ou atualize o plugin nativo.
   Ele inicia o MCP via stdio. Reabra o Hermes Desktop e confira o botão. O instalador não altera o PATH.
4. O Menu Iniciar reúne **bemtevi**, **Configurar**, **Histórico**, **ChatGPT via Codex** e **Claude Code via MCP**.
   Os dois últimos exigem as respectivas CLIs instaladas e conectadas. Confira o alvo das ações em modo
   guia antes de habilitar entrada real. Em aplicativos sem suporte a ações de fundo, o foco ou o
   cursor físico podem ser necessários. A tecla Esc duas vezes interrompe o agente quando os hooks estão ativos.

Para usar a CLI no PowerShell, indique o caminho completo da instalação. Os comandos abaixo consultam
a versão e iniciam a demonstração offline.

```powershell
$app = "$env:LOCALAPPDATA\Programs\bemtevi\app\bemtevi.exe"
& $app --version
& $app demo
```

A transcrição local e os pesos de modelos são opcionais. Para instalar com Whisper a partir do código extraído, rode
`uv tool install --python 3.12 ".[voice]"` na raiz. Evite manter duas instalações associadas ao mesmo
agente. Para substituir a prévia, feche as barras e os clientes MCP, use **Aplicativos instalados**
no Windows e instale a nova versão. A desinstalação preserva configurações, históricos e integrações
nos perfis externos. Ao mudar de instalação, refaça a configuração dessas integrações.

## Compilar e testar

Use um terminal PowerShell na raiz, com uv, MSVC, Rust estável e NSIS 3 disponíveis. A compilação
precisa de rede na primeira vez para obter o Python e as dependências. A instalação do pacote gerado
é offline. O gerador confere o núcleo Rust incluído no wheel, usa as dependências fixadas no lockfile
e cria um ambiente independente da instalação de desenvolvimento.

```powershell
uv sync --locked --extra dev --extra voice
.\scripts\build-native.ps1
uv run --no-sync ruff check src tests evals scripts
uv run --no-sync pytest
uv build --out-dir dist/rc12
uv run --no-sync python scripts/check_release.py dist/rc12
uv run --no-sync python scripts/build_windows.py --out dist/rc12 --makensis (Get-Command makensis.exe).Source
uv run --no-sync python scripts/verify_windows.py dist/rc12/bemtevi-0.24.0rc12-windows-x64.exe --slow-start
```

O último teste instala em uma pasta temporária com espaços e acentos. Verifica atendimento MCP,
proteção contra sobrescrita, desinstalação com arquivo em uso, nova instalação e preservação de um
arquivo estranho ao pacote. A opção `--slow-start` atrasa em 31 s a leitura das respostas em um teste
adicional com três chamadas concorrentes. O modo portátil de teste omite registro e atalhos. Com Hermes disponível,
acrescente **--hermes** para validar também o manifesto do plugin instalado.

## Antes da distribuição pública

- Em uma VM Windows limpa, validar o fluxo gráfico, atalhos do Menu Iniciar, registro por usuário,
  instalação e desinstalação. Conferir que histórico e configuração sobrevivem à atualização.
- Testar em dois monitores físicos, inclusive com o secundário à esquerda e escalas diferentes.
  Alternar foco, interromper um arrasto, pressionar teclas durante a digitação e verificar o destino.
  Se ocorrer entrada na janela humana, corrigir a falha antes de promover a versão.
- Rodar o [piloto pareado](../evals/README.md) em sessão de teste. Publicar os erros, casos pulados,
  custos e tamanho da amostra junto com as taxas de conclusão. Uma simulação não estabelece um ranking.

## Windows quick start

Look for the exact version on [Releases](https://github.com/BHHZIN/bemtevi/releases). If RC12 is not listed, use the [source instructions](../README.en.md#try-it-without-an-api-key). The x64 preview bundles Python, Tk and the native engine. It is unsigned. Verify its source
and digest. Run the installer, select **Configurar o bemtevi** and try the keyless demo. The setup
wizard offers the Hermes native plugin backed by MCP over stdio. Refresh the plugin and restart Hermes after setup.
The installer primes the MCP import cache offline. The Windows plugin allows up to 90 seconds
for server initialization. Tool timeouts are unchanged.
The installer uses the current user’s profile and leaves PATH unchanged. The Start menu includes
the app, setup wizard and history. RC12 includes Live audio and WebSocket support. Local Whisper transcription requires the separate voice extra.

Close the app and its MCP clients before uninstalling through Windows Settings. The uninstaller
preserves history, settings and external plugin profiles. Configure integrations again after moving
to a different installation. See the [task recovery guide](first-run.md) and [benchmark protocol](../evals/README.md).
