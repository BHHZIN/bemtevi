# Verificação antes de publicar uma versão

Use uma única revisão para o código-fonte, o instalador e os testes. A revisão identificada no relatório deve ser a mesma que uma pessoa conseguirá baixar.

## Conteúdo

- Confira versão do pacote, dos plugins, do instalador e do changelog. Execute `uv lock --check`.
- Confira a lista de arquivos novos e alterados. Faça uma varredura de segredos na árvore que será publicada e no histórico. Investigue cada alerta sem expor valores em logs.
- Abra imagens de exemplo, vídeos e relatórios. Use perfis fictícios. Remova nomes de conta, abas pessoais, caminhos do computador, credenciais, referências privadas e dados de clientes.
- Não distribua o diretório de trabalho inteiro. Monte uma pasta com os pacotes conferidos, as notas da versão e o manifesto de hashes. Não inclua pastas de testes, históricos locais ou gravações.
- Se encontrar uma credencial real em uma versão anterior, trate a revogação com o responsável. Alterar a versão atual não apaga cópias anteriores.

## Validação

- Siga o [roteiro de Windows](windows-release.md). Confira a demonstração sem chave, o primeiro início do Hermes, a integração MCP, uma janela vinculada e o cancelamento de um lote.
- Teste o instalador em um Windows limpo. Registre separadamente o que foi verificado no computador de desenvolvimento, em modo portátil e em instalação normal.
- Documente aplicativos que recusam entrada em segundo plano e cenários em que o usuário precisa intervir.
- Verifique links, nomes de arquivos e hashes no texto que acompanha a versão. Não prometa um download que ainda não esteja acessível.

## Resultados públicos

Siga o [protocolo de comparação](comparison-protocol.md). Identifique vídeos de demonstração, exemplos com dados sintéticos e pilotos. Não use um caso isolado para anunciar uma vantagem geral. Se a versão distribuída mudar, identifique os testes que precisam ser repetidos.
