# Local actions in a bound window

<a id="english"></a>

The same checks apply to the compact form `grid B2 198 212 Item,Units|Paper,25|Pen,10`. Use commas between cells and a vertical bar between rows. Do not add spaces around delimiters or quote fields.

Bind a Windows Calc window using messages and observe it first. Send `grid CELL X Y JSON` as a standalone command. Specify the start cell and its visible center. The executor clicks the cell, verifies the address and types a rectangular array of at most 12 simple alphanumeric strings. Existing values can be overwritten. Partial edits are not rolled back. Check the resulting sheet.

Use `type_html` with a quoted JSON string in a plain text field. Only the passive tags listed above are supported, without attributes. Save and open the preview using the editor's controls. Verify the result in the application. Never resend an uncertain batch.

For Calc, each mouse button message can wait up to 900 ms for a response. Window sampling happens between completed cells. The executor still checks the address before typing, before committing and after advancing.

## Examples

HTML allows html, head, body, title, h1–h6, p, ul, li, strong, b and em without attributes or scripts, up to 2,000 characters. Newlines can require confirmation. Grid accepts up to twelve nonempty alphanumeric strings, internal spaces and up to 64 characters each. Formulas are unsupported. Adjust coordinates to the observed window.

```text
click 250 215
type_html "<h1>Notes</h1><ul><li>Check totals</li><li>Review</li></ul>"
click 610 122
```

```text
grid B2 198 212 [["Item","Units"],["Paper","25"],["Pen","10"]]
```

```text
grid B2 198 212 Item,Units|Paper,25|Pen,10
```
