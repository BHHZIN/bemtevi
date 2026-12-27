# Aprender por demonstração / Learn by demonstration

No Windows, abra **⋯ → Demonstrações** no Bemtevi ou execute `bemtevi routines`.
Durante a reprodução, o Bemtevi oculta a seta para conferir os pixels do controle. Acompanhe a execução pela central.
Selecione explicitamente uma única janela, mantendo-a inteira e visível.
Para reutilizar a rotina, a janela deve estar na tela secundária. O gravador
só acompanha gestos físicos completos dentro da área cliente da janela
selecionada enquanto ela está em primeiro plano.

1. Mostre o indicador de gravação e inicie. Ative a janela selecionada.
2. Demonstre cliques simples, arrastos retos com o botão esquerdo e
   rolagens de mouse em controles acessíveis. Use **Pausar** e **Retomar**
   para suspender a gravação.
3. Termine a gravação, revise as ações locais e salve um arquivo JSON novo.
   **Cancelar** descarta a gravação. O limite padrão é de 120 segundos,
   com máximo de 300 segundos e 128 gestos completos.
4. Restaure o estado inicial do aplicativo e selecione novamente a janela
   para reprodução. Confira a prévia antes da confirmação explícita.
   Mantenha o mouse físico na tela principal. Intervenções na tela
   secundária, Esc conforme o mecanismo de interrupção do Bemtevi, alterações
   do alvo e falhas de entrega interrompem as ações restantes.

Também é possível inspecionar e executar pelo terminal interativo:

```powershell
bemtevi routines preview CAMINHO.json
bemtevi routines play CAMINHO.json --hwnd N
```

No segundo comando, confirme o alvo após revisar a prévia, digitando
`REPRODUZIR`. O modo de segurança deve estar em `review`. Os limites de
ações e tempo da configuração de segurança se aplicam à reprodução.

A rotina registra versão do formato, identidade do executável e classe da
janela em hash, nome do executável, dimensões e DPI, coordenadas locais,
tipo de gesto e evidência visual e semântica em hash. O gravador usa somente
um hook de mouse. Não registra teclas, áudio, texto, valores de campos,
rótulos, títulos, clipboard ou imagens em disco. Movimentos fora da janela
selecionada são descartados. Se o indicador desaparecer, uma captura ficar
indisponível ou um arrasto sair da janela, a sessão é invalidada.

A reprodução valida o JSON, a identidade do aplicativo, dimensões, DPI e
controle acessível antes da ação. Confere a evidência local novamente na
entrada do transporte. O Executor aplica a política de revisão e a fila
AgentHub coordena o acesso concorrente. Se um gesto exigir confirmação de
risco ou não puder ser enviado por mensagens de janela, o lote para. A
reprodução usa somente mensagens direcionadas à janela e mantém o mouse
físico e o foco sob controle do operador. Não existe desfazer automático de
ações já entregues.

A identificação visual é deliberadamente estrita. Mudanças de aparência,
zoom, estado, efeitos de hover, controles sem UI Automation e áreas
encobertas podem impedir a reutilização. Arrastos curvos e cliques em
campos de edição são incompatíveis com essa versão. Gestos devem ser
simples e sem modificadores. A validação automatizada utiliza fixtures
locais sintéticas e não comprova compatibilidade com aplicativos reais.

## English

On Windows, run `bemtevi routines` and explicitly pick one visible window.
Replay hides the pointer overlay during visual checks. Follow progress in the agent center.
Start recording with the visible recording indicator, give the target
window foreground focus, and demonstrate simple clicks, straight left
drags and wheel events on accessible controls. Pause, resume, stop and
inspect the versioned JSON routine or cancel to discard it. Recording
expires after 120 seconds by default (up to 300 seconds and 128 gestures).

Use `bemtevi routines preview PATH.json` and
`bemtevi routines play PATH.json --hwnd N`. Choose the destination explicitly,
review the preview and enter `REPRODUZIR` in the interactive terminal.
Replay requires review mode, the same application identity, window size and
DPI, matching visual/semantic control evidence and an unobstructed
secondary-monitor window. AgentHub coordinates access, and Executor
applies the safety policy. Intervention, a changed target, unverified
delivery or a risky action stops the remaining gestures. The physical
pointer and foreground remain under operator control.

The recorder observes mouse gestures only. The routine stores local
coordinates, validated action types and non-readable visual/semantic
hashes. It stores no keystrokes, audio, field values, labels, titles,
clipboard content or image files. A missing indicator invalidates the
recording. Exact visual evidence means appearance changes and
unsupported accessibility providers can prevent replay. Editing fields,
curved drags and modified gestures are unsupported. Prior delivered
actions cannot automatically be undone. Tests use synthetic local
fixtures.
