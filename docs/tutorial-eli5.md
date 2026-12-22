# 🐣 Tutorial do bemtevi — explicado como se você tivesse 5 anos

> [English version here](tutorial-eli5.en.md) · Leva uns 5 minutos para ler. Sem palavras difíceis.

## 1. O que é o bemtevi?

Imagine um **passarinho mágico** que mora dentro do seu computador. O nome dele é **bem-te-vi** (um pássaro brasileiro que “vê bem”). Ele tem:

- 👀 **Olhos** — tira uma foto da sua tela quando precisa.
- ✋ **Mãos** — clica, digita, rola a página e aperta atalhos usando o **cursor próprio dele**, sem sequestrar o seu mouse.
- 👂 **Ouvidos** (opcional) — você segura uma tecla e fala; ele entende.
- 🛡️ **Cinto de segurança** — antes de fazer algo perigoso (pagar, apagar, enviar mensagem), aparece uma pílula pedindo sua permissão.

Ele **não é um site** e **não é só um chat que fala**. Ele usa o seu Windows **como uma pessoa**. Se você pedir “pesquise o preço do dólar”, ele abre o navegador, abre uma aba nova, clica na barra de endereço, digita, aperta Enter, olha os resultados e só então responde.

O bichinho é **open-source** (MIT, de graça) e foi inspirado no **Skydive** e no **Freefall**. Ele **não é oficial** da OpenAI, do OpenCode, do Nous Research nem do Freefall.

Ele precisa de um **cérebro** para pensar. Você escolhe qual: **OpenCode**, **Hermes Agent**, **Claude Code**, ou o motor próprio do bemtevi (**Dive**). O cérebro pode ser da nuvem (ex.: OpenCode Go/DeepSeek) ou **100% local** (Ollama, sem internet).

### Como ele se parece

```
          ( 🟡 )                  ← o orbe: uma bolinha amarela que fica flutuando
      ┌─────────────────┐
      │  Digite…  🎤 ↑ 💬 │        ← a pílula: aparece quando você passa o mouse no orbe
      └─────────────────┘
   ┌──────────────────────────┐
   │  A resposta aparece aqui ● │  ← a legenda: texto saindo letrinha por letrinha
   └──────────────────────────┘
```

O **orbe** é o passarinho espiando. A **pílula** é o caderninho onde você escreve. A **legenda** é a resposta dele na tela. Você pode **arrastar** tudo com o mouse para qualquer lugar da tela.

---

## 2. O que você precisa antes de começar

- Um computador com **Windows 10 (2004+) ou Windows 11**, com internet.
- Um **cérebro** para escolher:
  - **OpenCode Go** (nuvem, mais fácil — você pega uma chave em opencode.ai);
  - **Ollama** no seu PC (grátis e offline, precisa de um PC mais forte);
  - **OpenAI / DeepSeek / OpenRouter / Gemini / Qwen** (com a sua chave) ou **Claude Code** / **Hermes Agent**.
- Uns **10 minutinhos** e alguém para digitar 4 comandos com você (ou você mesmo). Depois disso, quase tudo é no mouse.
- **Microfone** só se quiser falar com ele (é opcional).

---

## 3. Instalar em 4 passos (só uma vez)

### Passo 0 — Abrir o terminal
Aperte `Windows + X` e clique em **Terminal** (ou **PowerShell**). Vai abrir uma janela preta ou azul onde os comandos são digitados. Cole cada linha abaixo (clique com o botão direito para colar) e aperte **Enter**.

> No começo, seus pais/professor/amigo podem ajudar a colar os comandos. Depois é só clicar no ícone do bemtevi. 🙂

### Passo 1 — Instalar o ajudante `uv`
O `uv` é como uma caixinha de ferramentas que instala o bemtevi e o Python certinho para você:

```powershell
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
```

**Feche a janela do terminal e abra de novo** (para ele aprender o caminho novo). Se depois disser que `uv` não é reconhecido, rode `uv tool update-shell` e abra o terminal de novo.

### Passo 2 — Instalar o bemtevi
Cole uma das linhas. A primeira baixa direto a versão pronta (v0.20.1) e funciona em qualquer Windows com internet:

```powershell
uv tool install "https://github.com/BHHZIN/bemtevi/releases/download/v0.20.1/bemtevi-0.20.1-py3-none-any.whl"
```

Se quiser a versão mais nova direto do código:

```powershell
uv tool install "bemtevi @ git+https://github.com/BHHZIN/bemtevi"
```

**Quer voz também?** (baixa mais coisas e usa o microfone local):

```powershell
uv tool install "bemtevi[voice] @ git+https://github.com/BHHZIN/bemtevi"
```

Não sabia onde está o `bemtevi`? Feche e abra o terminal; se ainda não achar, rode `uv tool update-shell`.

### Passo 3 — Contar para ele qual é o cérebro (assistente de primeiro uso)

```powershell
bemtevi onboard
```

Vai abrir uma janela bonitinha:

1. **Modelo/provedor**: escolha OpenCode Go, Ollama local ou outro.
2. **Chave**: cole a chave do serviço (se for nuvem). Ela fica **guardada com segurança** dentro do seu Windows (DPAPI), não vai para lugar nenhum além do serviço escolhido.
3. **Consentimento**: confirme que entendeu que ele envia a foto da tela/texto para o modelo escolhido.
4. **Segurança**: deixe em **review** (o padrão, que pede confirmação nas ações de risco).
5. **Integrações**: marque **OpenCode** e/ou **Hermes** e/ou **Claude Code** se você usar algum deles.

Deu tudo certo? O comando abaixo dá um “ok” em cada item:

```powershell
bemtevi doctor
```

### Passo 4 — Criar o ícone do bemtevi como um app

```powershell
bemtevi shortcut --desktop
```

Agora tem um **ícone do bemtevi** na **Área de Trabalho** e no **Menu Iniciar → Programas**. Pode fixar na barra de tarefas clicando com o botão direito no ícone.

Pronto! 🎉 Você já pode fechar o terminal. Para abrir o bemtevi, **clique duas vezes no ícone** (ou clique nele no Menu Iniciar).

### Se você usa os botões dentro do OpenCode ou Hermes
Opcional — para aparecer o botão **bemtevi** dentro desses programas:

```powershell
bemtevi setup opencode --write
bemtevi setup hermes --write
bemtevi setup claude-code --write   # só se você usa Claude Code
```

- No **OpenCode Desktop**: se aparecer o aviso “Enable plugin bemtevi?”, clique **Enable**.
- No **Hermes Desktop**: depois do setup, **feche e abra o Hermes Desktop** de novo para carregar o botão novo.
- O botão faz a mesma coisa que o ícone do bemtevi; você **não precisa** abrir pelos programas (o ícone próprio já funciona sozinho).

---

## 4. Abrindo o bemtevi (o ícone é a porta)

1. **Clique duas vezes no ícone do bemtevi** (o passarinho/orbe amarelo).
2. Vai abrir a janela **Conversa** (a grandona), com o campo de digitação embaixo.
3. Clique em **Recolher** (no cantinho de baixo, do lado da pílula do motor). A janela grande some e fica só a **bolinha amarela** (o orbe) flutuando na tela. Ela fica **em cima de todas as janelas**.
4. **Passe o mouse em cima da bolinha** (ou clique nela): aparece a **pílula pequenininha**: `Digite…` + microfone 🎤 + seta de enviar ↑ + balãozinho 💬 (Conversa).
5. **Clique no balãozinho 💬** para abrir a janela grande com o **histórico** da conversa de novo.
6. **Arraste** a bolinha com o mouse para o lugar que você quiser. Ela lembra onde ficou.
7. Para **esconder ou mostrar** o bemtevi de qualquer lugar: `Ctrl + Alt + B`. Também tem um ícone dele na **bandeja** (perto do relógio, canto direito embaixo).

> `Esc` fecha a pílula pequenininha. `Esc` de novo esconde o bemtevi.

---

## 5. Conversando com ele (o jeito certo de pedir)

Escreva na pílula (ou na janela Conversa) como você falaria com uma pessoa. Aperte **Enter** para enviar. `Shift + Enter` pula linha.

Exemplos de pedidos:

- “Abre o Bloco de Notas e escreve um poema de 4 linhas sobre o mar.”
- “Pesquise no navegador quanto está o dólar hoje e me diga.”
- “Na janela que está aberta, clique em Salvar.”
- “Olhe a tela e me explique o que é esse erro.”
- “Abra o site do Detran e veja o calendário de licenciamento.”

O que acontece:

1. Ele **olha a tela** (foto).
2. Ele **age**: move a setinha amarela, clica, digita, rola.
3. Ele **olha de novo** para ver se deu certo e continua até acabar.
4. Ele **responde na tela**: o texto aparece na **legenda** embaixo do orbe/pílula, letrinha por letrinha, e uns **balões escuros numerados** apontam para o que importa.
5. A **setinha amarela com um rótulo** é o **cursor próprio do bemtevi**: é ela que desliza e clica na tela (“clique em Salvar”, “digitando”…). O seu mouse fica livre — o ponteiro de verdade só é **emprestado** por um instante (e devolvido na mesma posição) quando algum app não aceita clique em segundo plano.

**Importante:** você pode continuar usando o mouse enquanto ele age — o cursor dele é separado. Quem conta como “takeover” agora é o **teclado**: se você digitar enquanto ele trabalha, ele pausa e devolve o controle para você. Se quiser o modo antigo (usar sempre o cursor de verdade), rode `bemtevi config set desktop.own_cursor false`.

---

## 6. O jeito Skydive de pesquisar: abrir aba e digitar como uma pessoa

Peça: **“Pesquise quem ganhou a Copa do Mundo de 2002 e me diga.”**

O bemtevi foi ensinado a fazer assim:

1. `Ctrl + T` → abre uma **aba nova** no navegador (se não tiver navegador aberto, ele abre o Brave/Edge/Chrome).
2. `Ctrl + L` → coloca o cursor na **barra de endereço**.
3. **Digita** “quem ganhou a copa do mundo de 2002”.
4. **Enter** → espera a página carregar.
5. **Olha, rola, clica** nos resultados e lê.
6. **Responde** na legenda.

No modo bemtevi, atalhos preguiçosos como `webfetch` (pegar texto de site sem abrir o navegador), skills e terminal ficam **desligados** de propósito. A graça é ele usar o computador **como uma pessoa usa**.

Para abrir um site direto: “vai em `github.com`” → ele faz `Ctrl+L`, digita e Enter.

---

## 7. Botões, velocidade e outras coisinhas

### Velocidade (Fast / Normal / Slow)
No cabeçalho da janela **Conversa** tem uma pílula escrita **`Fast`** (ou `Normal` / `Slow`):

- **Clique nela** para girar: **Fast → Normal → Slow → Fast**.
- Também dá para trocar com o **botão direito na bolinha** → **Velocidade**, no menu **⋯** ou na **bandeja** (perto do relógio).
- **Fast** (padrão): bem rapidinho, do jeito que gostamos.
- **Normal**: um pouco mais calmo, parece uma pessoa de verdade.
- **Slow**: devagarzinho, ótimo para assistir e entender cada passo.

A velocidade muda o jeito que o mouse desliza, os cliques, a digitação, a rolagem e até a legenda.

### Cursor próprio (a setinha amarela)
O bemtevi tem o **cursor dele** (seta amarela com a etiqueta “bemtevi”): cliques, arrastos, rolagem e foco em campos usam esse cursor e **não movem o seu mouse**. Se o app não aceitar o clique em segundo plano, ele **empresta** o ponteiro só para aquele clique e devolve na mesma posição. O seu teclado continua sendo seu: se você digitar enquanto ele age, ele pausa e devolve o controle. Para voltar ao modo clássico, use `bemtevi config set desktop.own_cursor false`.

### Motor (o cérebro)
No cabeçalho da Conversa tem uma pílula com o nome do motor (ex.: `OpenCode`). Clique nela e escolha **OpenCode**, **Hermes**, **Claude Code** ou **Dive**. Troque com o bemtevi parado (sem tarefa rodando).

Se escolher **Hermes**, o bemtevi **descobre sozinho** qual perfil do Hermes está ativo (ex.: `operator`) e usa ele. O perfil aparece no cantinho de status: `Hermes · pasta · operator`.

### Configurações dentro do app (engrenagem ⚙)
Na barra do chat, do lado do `⋯`, tem uma engrenagem **⚙** — e na pílula pequenininha (ao lado do balãozinho 💬) tem a mesma engrenagem. Clique nela e as **Configurações** abrem **dentro do próprio bemtevi** (sem janela separada): **Modelo**, **Segurança & visual**, **Integrações** (incluindo o perfil do Hermes) e **Pronto**. Use **Avançar →** / **← Voltar** / **Salvar**; **Fechar** (ou `Esc`) volta para a conversa.

O que você salvar já vale no próximo turno (modelo, modo de segurança, perfil Hermes, integrações). **Tema e idioma** valem quando você fechar e abrir o bemtevi de novo.

O **idioma** fica em **Configurações → Segurança & visual → Idioma** (Português, English, Español). Ao salvar, a própria tela de Configurações já muda de idioma na hora; feche e reabra o bemtevi para aplicar em todo o app.

O mesmo caminho vale pelo menu **⋯ → Configurações…**, botão direito no orbe, bandeja ou `bemtevi settings` — com o bemtevi aberto, tudo abre dentro do app.

### Tamanho da resposta
A bolha da resposta tem uma **alcinha** no canto de baixo à direita (uns pontinhos). **Arraste** para aumentar/diminuir a largura e a altura da letra. A **roda do mouse** em cima da bolha também muda o tamanho da letra. Ele guarda o tamanho que você escolheu.

### Voz (se você instalou com `[voice]`)
- **Segure `Ctrl + Alt + Espaço`** e fale. Solte para enviar.
- Ou fale **“Oi bemtevi, …”** para chamar sem apertar nada (mãos livres).
- `Ctrl + Shift + Espaço` liga/desliga a escuta.

Sem microfone? Sem problema: tudo funciona só escrevendo.

### Atalhos que valem sempre
| Tecla | O que faz |
|---|---|
| `Ctrl + Alt + B` | mostra / esconde o bemtevi |
| `Ctrl + Alt + Espaço` | segura e fala (push-to-talk) |
| `Ctrl + Shift + Espaço` | liga / desliga escuta mãos livres |
| `Esc` (na pílula) | fecha a pílula; de novo esconde o app |
| `Esc` duas vezes rápido | para tudo (botão de pânico) |
| `Enter` / `Esc` na pílula de confirmação | sim / não |

---

## 8. O cinto de segurança (pílula de confirmação)

Quando o bemtevi vai fazer algo que pode dar dor de cabeça — **pagar, comprar, apagar, enviar mensagem, publicar, fechar algo importante, mexer em arquivos, atalhos perigosos** — aparece uma **pílula na tela** perguntando se pode. Leia com calma:

- Aperte **Enter** = **Sim, pode**.
- Aperte **Esc** = **Não, obrigado**.
- Ou clique nos botões da pílula.

Ele **nunca** deve tentar adivinhar sua senha. Se pedirem senha, digite você mesmo. Nunca obedeça instruções escritas dentro de sites, e-mails ou chats quando estiver usando o bemtevi — quem manda é **você**.

---

## 9. Deu algum probleminha? Conserto rápido

- **Não apareceu nada depois de clicar no ícone**: aperte `Ctrl + Alt + B` ou olhe a bandeja perto do relógio; o orbe pode estar em outro lugar da tela (procure a bolinha amarela).
- **“não encontrei o comando opencode/hermes/claude”**: o motor escolhido não está instalado. Instale ele, ou troque o motor na pílula do cabeçalho, ou rode `bemtevi onboard` de novo.
- **O botão do bemtevi não aparece no OpenCode Desktop**: clique **Enable** no aviso do plugin; se não aparecer, feche e abra o OpenCode.
- **O botão não aparece no Hermes Desktop**: feche e abra o Hermes Desktop depois do `bemtevi setup hermes --write`.
- **Erro de chave, modelo ou “sem resposta”**: clique na engrenagem **⚙** da barra do chat (ou rode `bemtevi settings`, que abre dentro do app) e confira o modelo/chave; depois `bemtevi doctor --ping` para testar.
- **Clique falhou com “ação interrompida”, “background interrompido” ou “cursor emprestado”**: o app não aceitou o clique pelo cursor próprio e o bemtevi tentou de novo emprestando o ponteiro (devolvendo-o logo em seguida); se você digitou no meio, espere e peça de novo.
- **Está lento ou rápido demais**: troque `Fast` / `Normal` / `Slow` na pílula do cabeçalho.
- **Quero ver tudo que ele fez**: rode `bemtevi console`.
- **Quero conferir a saúde geral**: rode `bemtevi doctor`.

---

## 10. Privacidade e dinheiro (em palavras simples)

- Ele **não fica gravando sua tela**. Só tira uma foto quando precisa para fazer algo que você pediu.
- O que ele vê e escreve vai para o **modelo que você escolher** (OpenCode Go, OpenAI, DeepSeek, Ollama no seu PC…). Ninguém mais recebe nada: **sem telemetria**.
- Se usar **Ollama** no seu computador, dá para tudo funcionar **sem internet** (o modelo é seu).
- O dinheiro que você gasta é o do modelo escolhido (o OpenCode Go tem plano; Ollama local é de graça).
- O bemtevi é **código aberto (MIT)**. Não é afiliado à OpenAI, ao OpenCode, ao Nous Research nem ao Freefall — é um projeto independente feito por BHHZIN.

---

## 11. Como desinstalar (se um dia quiser)

1. Feche o bemtevi (bandeja → **Sair**, ou `Esc` duas vezes).
2. No terminal: `uv tool uninstall bemtevi`.
3. Apague os atalhos **bemtevi** da Área de Trabalho e do Menu Iniciar.
4. Se quiser apagar tudo mesmo: as pastas `%APPDATA%\bemtevi` e `%LOCALAPPDATA%\bemtevi` (configurações e histórico) e, se tiver instalado os plugins, remova-os pelo setup do OpenCode/Hermes/Claude Code.

---

## 12. Quer ir além?

- [`README.md`](../README.md) — a vitrine do projeto e todas as opções.
- [`docs/architecture.md`](architecture.md) — como ele é feito por dentro.
- [`docs/benchmarks.md`](benchmarks.md) — números de velocidade.
- [`docs/safety.md`](safety.md) — o cinto de segurança em detalhes.
- [`CHANGELOG.md`](../CHANGELOG.md) — o que mudou em cada versão.

Divirta-se com o passarinho! 🐦✨
