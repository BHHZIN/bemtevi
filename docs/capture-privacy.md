# Privacidade da captura no Windows

O Bemtevi verifica o executável proprietário da janela antes de observá-la. Janelas de gerenciadores conhecidos, como 1Password, Bitwarden, Dashlane, KeePass, KeePassXC, LastPass, NordPass e Proton Pass, e janelas de proprietário desconhecido ficam fora da lista de alvos e dos resumos. Se uma delas for o alvo, a observação é recusada, inclusive quando só foi solicitada a leitura por UI Automation. Uma janela pública fixada continua disponível quando o usuário abre o cofre em outro monitor.

A captura de uma janela consulta apenas o proprietário desse HWND antes e depois de PrintWindow. Nas imagens do monitor e nos recortes, o Bemtevi enumera janelas visíveis, inclusive diálogos sem título, antes e depois da captura. Se encontrar áreas protegidas, cobre os retângulos completos em memória antes de redimensionar ou codificar a imagem. Isso pode ocultar parte de um aplicativo sobreposto. Se a enumeração falhar ou os retângulos mudarem, descarta o quadro. O modo Live no Windows passa pela mesma observação a cada quadro.

## Limites

A detecção usa nomes de executáveis locais. Ela não reconhece automaticamente extensões, páginas de navegador, executáveis renomeados, miniaturas da barra de tarefas ou conteúdo reproduzido por outro aplicativo. A enumeração e a captura não são atômicas. Uma janela transitória entre as duas consultas pode escapar à detecção. Prefira uma janela vinculada e feche o cofre antes de compartilhar o monitor. O diagnóstico de desempenho e chamadas diretas ao binário Rust não passam por esta camada.

Os testes em `tests/test_capture_privacy.py` usam apenas dados sintéticos.
