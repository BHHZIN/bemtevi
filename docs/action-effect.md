# Scroll effect verification on Windows

The executor verifies `scroll X Y DX DY` for message-bound windows and Windows sessions with `shared_input_locked`, including Codex. Use one nonzero axis per command. A command with both axes zero or both nonzero is denied before dispatch.

Bemtevi checks window identity and geometry before and after each capture. It captures the target HWND using PrintWindow, keeping only a narrow sample in memory. Each capture has a 1.5-second timeout. While a blocked capture occupies the resource, another verification fails.

After dispatching the command once, the executor waits about 100 ms for repaint and compares strips up to 192 × 1024 pixels around the requested point. It searches for unique rows with predominantly consistent displacement across the panel and contrast at the target column. Positive DY expects content to move upward. Positive DX expects leftward movement. The result reports visual displacement in pixels. It does not establish wheel steps consumed or the actual item revealed.

At a list boundary, repeated rows, low contrast, animations, slow repaint and jumps larger than the sample can all produce inconclusive results. The MCP batch stops without retry or physical mouse fallback. Inspect a new observation before proceeding because the scroll may already have occurred. An animation mimicking translation can mislead the verifier.

## Validation

`tests/test_action_effect.py` uses simulated windows and synthetic images. For manual Windows validation, use two independent numbered panels. Check both directions on each axis, the start and end of the list, and whether an uncertain result stops a subsequent action. Inspect the actual panel and verify that the operator retains focus and mouse control on the other monitor.
