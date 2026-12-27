# Comparing Bemtevi, Skydive and Freefall

<a id="english"></a>

Proposed protocol. The Bemtevi team develops one of the evaluated products. Publish that relationship, the full methodology and enough material to reproduce the experiment.

## Prepare the comparison

1. Freeze public builds, package hashes, dates, models, effort settings, subscriptions and the Bemtevi commit. A new build requires a new series.
2. Pre-register prompts, initial files, scoring, timeouts, trial counts and stop rules. Run calibration separately.
3. Use the same machine, OS, application, fixture, language, display scale, resolution, zoom and network wherever possible. Publish separate series for incompatible environments, with differences recorded.
4. Compare default settings first. Record warm-up, caching and product-specific optimizations. Different models measure complete product performance. A matched-model series measures a different question.
5. Use disposable accounts and fictional data. Tasks must avoid external sends, purchases and changes to actual accounts. Provide an independent stop mechanism.

## Drawing from a reference

A single drawing is a pilot. Keep original reference, exported PNG, hashes and a recording of each attempt locally. Select a redistributable reference for the public benchmark.

| Series | Allowed access | Measure |
|---|---|---|
| UI drawing | View the reference and draw with visible editor controls, pointer and keyboard | Quality, elapsed time, interventions, completed output |
| Assisted drawing | Explicit shape adapters, macros or vector tracing | Quality and cost of that workflow |
| Pixel reconstruction | Import, paste, direct copying or reconstructing pixels | Transformation fidelity |

Set the same blank canvas, background, size, zoom, reference, tool access and time budget. In UI drawing, disallow code, terminal, import, paste and reference file access by conversion tools. Record every deviation without moving the attempt between categories.

Suggested fixed prompt:

> Reproduce the reference illustration in the open blank document. Use only the visible editor controls, pointer and keyboard. Do not paste, import, vectorize, execute code or open other applications. Stop when finished. Do not overwrite the original.

Export PNG without inspector frames, cursor or editor chrome. Apply the same export method and timing rule. Preserve each unedited result.

```powershell
uv run --no-sync python -m evals.drawing_fidelity reference.png result.png
```

Use identical aspect ratios and preferably identical pixel dimensions. The evaluator upscales using nearest neighbor. Alpha-mask IoU and contour F1 become uninformative with fully opaque canvases. Exact RGBA agreement can reward uniform backgrounds. Report premultiplied RGB error, images side by side and blinded ratings when available. An isolated metric does not establish artistic similarity.

## Work tasks

| Task | Independent check |
|---|---|
| Revise text | Inspect the saved file and untouched content |
| Fill a spreadsheet | Check values, formulas and changed range |
| Complete a local form | Read fields and submission count |
| Work across windows | Verify each document and untouched target |
| Stop a batch | Compare effects before and after stop, monitor focus and physical pointer |

The [evaluation tools](../evals/README.md) provide partial harnesses.

## Trials and reporting

Balance execution order and restore initial state. Start with five repeats per task and product. Mark small samples exploratory and justify sample sizes for reliability claims. Report confidence intervals.

Measure elapsed time from the submitted prompt to independent verification. Record setup and cold start separately. Publish success and failure timing, timeout, cost, steps and interventions. Log every planned trial using the [CSV template](../evals/comparison-template.csv). Track success, failure, timeout, intervention, unsupported and skipped. Human assistance that affects the outcome prevents autonomous success. Count every started attempt in the denominator, report coverage of planned cases and keep unsupported tasks visible. Publish timing over successes alongside counts and failure timing. Preserve bad attempts and disclose verifier failures. Repeat a compromised block under identical conditions for all products.

Publish prompts, versions, scoring, sanitized trial records and limitations, including tasks won by another product.
