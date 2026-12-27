# Local observation during MCP batches

<a id="english"></a>

The MCP client receives a summary of local window samples taken during input. Only the most recent thumbnail and small region fingerprints stay in memory. The interim frames are never sent to the model. The normal final image follows `include_image` for successful batches. A changed future click or drag location, an unexpected window change or an unavailable sample stops the batch.

The signs `+` and `?` indicate visible activity or an inconclusive observation. Check the application before claiming success. Calc samples cover the initial selection and each completed cell. Animations can cause a stop. A visual match cannot establish that the intended target is still present.

For arrow-only batches in a bound Chromium window using `messages` with a focused document, the reader waits for the initial and final captures. Periodic sampling continues in the background. One sign covers the whole sequence. Each key still goes through window, policy and interruption checks. A numeric title change can trigger one additional accessibility read. The same document must retain focus, identity and bounds. Keys are never replayed.
