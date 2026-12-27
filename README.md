# Bemtevi

**Controle uma janela do Windows pelo Codex, Hermes ou outro cliente MCP.** O Bemtevi mostra ao agente a janela escolhida, indica onde ele está agindo e permite parar uma tarefa sem encerrar as outras.

[English](README.en.md) · [Instalação](docs/windows-release.md) · [Guia visual](docs/interface.md) · [Privacidade](docs/safety.md) · [Novidades](CHANGELOG.md)

<p align="center">
  <img src="docs/media/popup-active.png" width="36%" alt="Barra do Bemtevi conferindo uma planilha de exemplo">
  <img src="docs/media/agents.png" width="58%" alt="Central com Codex e Hermes na fila da mesma janela">
</p>

*Interface da RC12 com dados de exemplo. A seta do agente também funciona em sessões MCP compatíveis com a barra fechada.*

## Comece sem chave de API

A **0.24.0rc12** é uma prévia para Windows x64. Em [Releases](https://github.com/BHHZIN/bemtevi/releases), confira a versão do arquivo antes de instalar. Se a RC12 ainda não estiver listada, use o código desta revisão. Versões anteriores podem ter outros recursos.

**Com o instalador**, confira o SHA-256, abra o executável e selecione **Configurar o bemtevi → Testar sem chave**. O instalador ainda não tem assinatura digital. A demonstração usa uma área de trabalho simulada.

**Com o código-fonte**, abra o PowerShell na raiz desta revisão. Use [uv](https://docs.astral.sh/uv/) e Python 3.11 a 3.13.

```powershell
uv sync --locked --extra live
uv run --no-sync bemtevi --version
uv run --no-sync bemtevi demo
uv run --no-sync bemtevi onboard
```

A demonstração deve terminar com `status=done`. O assistente de configuração permite escolher o cliente, revisar permissões e habilitar integrações. Para transcrição local com Whisper, use `--extra voice` no lugar de `--extra live`.

## Conecte seu agente

| Quero usar | Como começar |
|---|---|
| **Codex** | Na barra, escolha **ChatGPT · Codex MCP** e verifique o login da CLI. Para conectar um chat externo, veja a [configuração MCP](docs/clients.md). |
| **Hermes Agent ou Desktop** | Em **Integrações**, ative o [plugin nativo](docs/hermes-setup.md) e reinicie o Hermes. O plugin já inicia o servidor por stdio. |
| **OpenCode** | Instale o [plugin do OpenCode](docs/opencode-setup.md) em **Integrações**. |
| **Claude Code ou outro cliente MCP** | Use o [servidor local](docs/clients.md) com a conta do cliente. Confira as aprovações por ferramenta. |
| **API própria ou modelo local** | Escolha o motor Dive. Consulte [provedores, chaves e consentimento](docs/models.md). |

## Experimente em um documento descartável

1. Deixe uma planilha de exemplo visível no monitor secundário. Na barra, pressione `Alt+2` e escolha a janela. A seleção vale para essa sessão. Clientes MCP externos precisam de [vínculo próprio](docs/clients.md).
2. Escolha **Guiar** e peça *“Mostre a célula com o total de vendas sem editar a planilha.”* Confira o alvo indicado pela seta.
3. Em **Executar**, peça *“Na célula vazia B2, digite 42 e verifique o valor. Não salve o arquivo.”* Confira o resultado no aplicativo.
4. Abra **⋯ → Central de agentes** para acompanhar a fila ou parar um lote. Dois clientes podem agir em janelas distintas. Na mesma janela, o segundo precisa observar de novo se o primeiro agiu.

A entrada protegida usa mensagens da janela e recursos de acessibilidade. Alguns aplicativos ignoram arrastos em segundo plano ou abrem diálogos que podem tomar o foco. Se a ação falhar, confira o efeito antes de tentar novamente. [Como funciona o cursor e quando parar](docs/background.md).

## Explore a RC12

| Recurso | Para que serve |
|---|---|
| [Central de agentes](docs/agent-center.md) | Acompanhar o progresso, cancelar um lote e evitar envios repetidos em aplicativos reconhecidos. |
| [Demonstrações](docs/demonstrations.md) | Gravar cliques, rolagens e arrastos retos, revisar a rotina e reproduzi-la em uma janela compatível. |
| [Live](docs/realtime.md) | Compartilhar a janela autorizada e interromper ações por voz. Vídeo e microfone têm controles separados. |
| [Decalque](docs/trace.md) | Converter um PNG em curvas, polígonos ou cópia de pixels. O decalque é uma operação local distinta de desenhar no Paint. |
| [Ações de desktop](docs/desktop-actions.md) | Preencher uma grade no Calc, digitar HTML estático e verificar mudanças de alvo. |

## Antes de compartilhar a tela

O provedor ou cliente escolhido pode receber imagens da janela e texto da interface. Use documentos de teste, feche conteúdo pessoal e revise cada destino de envio. Em **Guiar**, o Bemtevi indica o que fazer sem injetar entrada. **Parar** cancela ações pendentes. Uma ação já entregue pode ter efeito. [Dados e limites de proteção](docs/safety.md) · [Captura no Windows](docs/capture-privacy.md).

## Testes e contribuições

Ainda não há um comparativo oficial desta versão com Skydive e Freefall. Os [ensaios anteriores](docs/benchmarks.md) usam protocolos diferentes. Veja [como reproduzir as verificações](evals/README.md) e o [protocolo proposto para a comparação](docs/comparison-protocol.md).

[Documentação](docs/README.md) · [Contribuir](CONTRIBUTING.md) · [Relatar um problema](https://github.com/BHHZIN/bemtevi/issues) · [Licença MIT](LICENSE)

Projeto independente, sem afiliação com os fornecedores e projetos citados.
