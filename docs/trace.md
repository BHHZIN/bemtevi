# Trace images with Bemtevi

<a id="english"></a>

Choose **⋯ → Trace** in the bar or use the orb menu. Open a static local PNG with Ctrl+O. Choose Curves, Polygons or Exact copy with Ctrl+1, Ctrl+2 or Ctrl+3. Scroll to zoom both previews together, drag to pan, and double click or press Ctrl+0 to reset. Ctrl+S creates a new folder containing the SVG, PNG and measurements. Existing folders are never overwritten.

The CLI examples above work without a model or a desktop session. The PNG limit is 8 MiB, 1,048,576 pixels, 4,096 pixels on either side, and eight bits per channel. Both vector modes use VTracer with an opacity mask derived from the reference. Exact copy reconstructs visible RGBA samples from runs of color. Inspect the exported PNG for pixel equality. SVG viewers may round translucent colors differently. The metrics measure visible pixel equality, silhouette overlap, mean premultiplied color error and path count. These are reference-assisted operations, distinct from freehand drawing.

The separate stdio server uses only the local input and new output directory specified at launch. Use `bemtevi_observe` for the image, then `bemtevi_act` with `mode` set to `spline`, `polygon` or `exact`. Inspect the result and pass `mode="save"` once. It provides no desktop input or arbitrary file access. Only authorize references that you may share with the MCP client and its model.

## CLI and dedicated MCP server

![Trace with synchronized previews](media/trace.png)

The trace tool refuses animated or fully transparent references. SVG output is limited to 32 MiB. Exact mode supports up to 131,072 distinct visible colors. Vector modes use precision 4–8 (default 8) and difference 1–64 (default 1). A failed conversion invalidates the previous preview. Output has no source metadata.

```powershell
bemtevi trace "image.png" --mode spline --out "curves"
bemtevi trace "image.png" --mode polygon --out "polygons"
bemtevi trace "image.png" --mode exact --out "copy"
```

```json
{
  "mcpServers": {
    "bemtevi_trace": {
      "command": "bemtevi",
      "args": ["trace", "D:/Art/input.png", "--mcp", "--out", "D:/Art/new-output"]
    }
  }
}
```
