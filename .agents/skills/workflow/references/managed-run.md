# Managed planning

Run commands from the target root. The manifest names the stages and their outputs. Keep one plan name from context acquisition through the spec handoff.

- Run `npm run -s workflow -- probe --plan-name <name> --codebase <slug>` before preflight. Record the evidence and initial scope in `design/architecture-context-probe.md`.
- Save the confirmed pre-work and design mode in `design/preflight.md`. Run `npm run -s workflow -- materialize --plan-name <name>` with `--enable-trace`, `--enable-research`, and any applicable `--review runtime trust data ui` lanes. Record the line `Preflight: CONFIRMED` in the preflight artifact. Selected trace and research finish before context acquisition. Selected review lanes run in parallel before the final verdict.
- Save the context decision and source anchors in `design/context-acquisition.md`. Record any explicitly authorized live-code-only decision here. Keep the design and spec at the output paths in the manifest.
- Rerun `materialize` to reconcile saved stage artifacts as work proceeds. The runner reuses the selected optional stages and the original plan directory. Use `status` to inspect progress, and add `--details` for complete task records.
- End completed non-review stage files with `Status: COMPLETE`. When a material input is missing, state `Status: NEEDS_MORE_CONTEXT` and give the reason. Dependent work waits.
- Before handoff, use `status` to get the current `specSha256`. Save an accepted review in `design/spec-review.md` with a line `Spec SHA256: <hash>` and a final line `STATUS: PASS`. Keep the initial reviewer findings and any remediation in the review record. Reconcile the review with `materialize`. If the spec changes, verify the changed spec and update the verdict before handing it off.
