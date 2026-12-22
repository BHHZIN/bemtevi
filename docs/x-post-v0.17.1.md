# Rascunho de post no X — lançamento v0.17.1 do bemtevi

> **Status: RASCUNHO — não publicado.** Nada aqui foi enviado ao X. Revise, grave o vídeo/GIF e publique quando quiser.
> Repositório: https://github.com/BHHZIN/bemtevi
> Release: https://github.com/BHHZIN/bemtevi/releases/tag/v0.17.1
> Tutorial (5 anos): https://github.com/BHHZIN/bemtevi/blob/main/docs/tutorial-eli5.md

## 1) Fio principal (PT-BR) — 6 posts

**1/6**
> O Skydive da OpenAI é incrível — mas é fechado e só roda no macOS. Eu construí o bemtevi: um agente de computer use open-source (MIT) para Windows que olha a tela e usa o PC de verdade: clica, digita, arrasta e pesquisa no navegador como uma pessoa. 🧵

**2/6**
> O visual é inspirado no Skydive: um orbe âmbar flutua na tela. Passe o mouse e vira uma pílula minúscula que cresce com o que você digita. A resposta aparece embaixo numa legenda typewriter, e balões escuros mostram o que ele está fazendo. Arraste para onde quiser.

**3/6**
> Dentro do OpenCode ou Hermes Agent, o modo bemtevi deixa só as ferramentas bemtevi_* ligadas — webfetch, skills e terminal ficam bloqueados. Pediu para pesquisar? Ele abre uma aba nova, Ctrl+L, digita, Enter, lê e clica nos resultados. Nada de responder de memória.

**4/6**
> Segurança primeiro: ações de risco (pagar, apagar, enviar) pedem confirmação física numa pílula — Enter = sim, Esc = não. Se você mexer o mouse ou o teclado, ele para e devolve o controle para você. Dá para rodar 100% local com Ollama.

**5/6**
> Controle de velocidade Fast / Normal / Slow, atalho próprio no Desktop/Menu Iniciar (abre como um app) e detecção automática do perfil do Hermes. 284 testes passando, Windows 10/11, licença MIT.

**6/6**
> Quer testar? Instale com uv, rode `bemtevi onboard` e crie o ícone com `bemtevi shortcut --desktop`. Tem tutorial explicado como para criança no repo. ⭐ e feedback são bem-vindos! 👇 github.com/BHHZIN/bemtevi

## 2) Post único (PT-BR) — alternativa ao fio

> Você pede “pesquise X”. O bemtevi abre uma aba, digita na barra de endereço, lê os resultados e responde na sua tela — no Windows, com o modelo que você quiser. Open-source (MIT), inspirado no Skydive. Tutorial explicado como para uma criança 👇 github.com/BHHZIN/bemtevi

## 3) Main thread (EN) — 5 posts

**1/5**
> OpenAI's Skydive is amazing — but closed and macOS-only. So I built bemtevi: an open-source (MIT) computer-use agent for Windows that looks at the screen and actually uses the PC: clicks, types, drags, and searches the web in a browser tab like a person. 🧵

**2/5**
> The UI is inspired by Skydive: a floating amber orb. Hover it and a tiny pill appears, growing as you type. Answers stream below in a typewriter caption, dark callouts point at what it is doing, and the whole unit is draggable anywhere.

**3/5**
> Inside OpenCode or Hermes Agent, bemtevi mode enables only the bemtevi_* tools — web fetch, skills and terminal are blocked. Ask it to research: new tab, Ctrl+L, type, Enter, read and click the results. Real computer use, not answers from memory.

**4/5**
> Safety built in: risky actions (pay, delete, send) require a physical confirmation pill — Enter = yes, Esc = no. Touch your mouse or keyboard and it stops, handing control back. Runs 100% local with Ollama too.

**5/5**
> Speed control Fast / Normal / Slow, its own Desktop/Start Menu app icon, auto Hermes profile detection. 275 tests, Windows 10/11, MIT. Install with uv → `bemtevi onboard` → `bemtevi shortcut --desktop`. ELI5 tutorial in the repo 👇 github.com/BHHZIN/bemtevi

## 4) Post único (EN) — alternativa ao fio

> Ask “search X”. bemtevi opens a tab, types in the address bar, reads the results and answers on your screen — on Windows, with the model you choose. Open-source (MIT), inspired by Skydive. ELI5 tutorial in the repo 👇 github.com/BHHZIN/bemtevi

## 5) Mídia sugerida (o que mais converte)

**Vídeo principal: 30–45 s, 16:9 (e um corte 9:16 para Shorts/Reels/TikTok), gravação de tela com legendas em PT-BR.**

Roteiro do vídeo (sem pressa, sem cortes secos):

1. **(0–4 s)** Área de Trabalho com o ícone do bemtevi; duplo clique → abre a janela **Conversa**. Texto na tela: “Um passarinho que usa o PC como uma pessoa”.
2. **(4–9 s)** Clique em **Recolher** → fica só o **orbe âmbar**. Passe o mouse → a pílula cresce enquanto digita: “Pesquise o preço do dólar hoje”.
3. **(9–20 s)** Ele age: abre a aba nova, `Ctrl+L`, digita, Enter, espera, rola e clica no resultado. A legenda typewriter escreve a resposta e o balão escuro aparece.
4. **(20–26 s)** Mostre a pílula **Fast → Normal → Slow** mudando o ritmo do cursor/digitação (grave um trecho de cada ou mostre o menu).
5. **(26–33 s)** Peça algo que dispare a **pílula de confirmação** (ex.: “feche esta aba”) e aperte **Enter** para confirmar (sim) e **Esc** para negar — mostra o cinto de segurança.
6. **(33–40 s)** Abra o **ícone no Desktop/Menu Iniciar** de novo para mostrar que abre como um app. Encerramento: “bemtevi — open-source, MIT, Windows. Link na descrição.”

**GIF de capa (para o primeiro post do fio):** corte de 5–8 s do orbe → pílula crescendo → resposta saindo na legenda, em loop suave.

**Texto alternativo (alt) do vídeo:** “Demonstração do bemtevi no Windows: um orbe âmbar flutua na tela, abre uma pílula de chat, pesquisa no navegador abrindo uma aba e digitando, mostra a resposta numa legenda e pede confirmação para ações de risco.”

Dica: anexe o vídeo direto no X (não só link do YouTube). Coloque o link do GitHub no último post do fio e fixe o fio no perfil.

## 6) Checklist antes de publicar

- [ ] Gravar o vídeo de 30–45 s e o GIF de capa (usar a própria máquina, sem expor abas pessoais/senhas/notificações).
- [ ] Revisar os números: 284 testes (`pytest`), v0.17.1, wheel `bemtevi-0.17.1-py3-none-any.whl`.
- [ ] Conferir link do GitHub/release e a página do tutorial em `docs/tutorial-eli5.md` (e a versão EN).
- [ ] Opcional: publicar no PyPI antes do lançamento para trocar o comando de instalação por `uv tool install bemtevi` (hoje é wheel URL/git).
- [ ] Publicar o fio, fixar no perfil e responder os comentários nas primeiras horas.
- [ ] **Não** usar mais de 1–2 hashtags por post (#opensource #Windows); o algoritmo do X prefere texto limpo.
- [ ] Evitar promessas que não testamos (ex.: “funciona em qualquer app”, “100% autônomo”, “substitui o Skydive”) — o diferencial honesto é: Windows, open-source, MIT, dentro do OpenCode/Hermes, com o modelo que a pessoa escolher.

## 7) Limitações para ter na ponta da língua ao responder

- **Windows 10/11 apenas** (por enquanto; sem macOS/Linux).
- Precisa de **Python/uv** para instalar e de um **modelo/cérebro** (OpenCode Go, Ollama local ou outro provedor com chave).
- **Voz é opcional** (`bemtevi[voice]`), o modo principal é digitando na pílula.
- O botão dentro do OpenCode/Hermes **não é obrigatório**: o ícone próprio do bemtevi abre o app.
- **Segurança**: ações de risco sempre pedem confirmação física (Enter/Esc); se você mexer o mouse/teclado de verdade, ele para e devolve o controle.
- Resultados variam com o modelo escolhido e com o app/site que está sendo operado.
- Ainda **não está no PyPI** (instalação por wheel URL ou `git+`); licença MIT; sem telemetria.
