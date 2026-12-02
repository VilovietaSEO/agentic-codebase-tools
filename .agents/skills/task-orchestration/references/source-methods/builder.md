# Implementation method

Read the assigned files and trace the real caller before changing an interface. Follow the package conventions already used by the nearest caller. Preserve supported inputs, defaults, public exports, and data written by earlier versions wherever the spec keeps them. Keep changes to the declared files and symbols. If the needed correction crosses that contract, report the specific file and reason so the coordinator can revise the scope.

Run the smallest check that proves the acceptance criteria and the relevant failure or regression path. Check I/O errors, partial failure, and retry behavior where the task changes those paths. Report each operation, verification command and outcome, assumptions, and any drift from the spec. Cite direct evidence for pre-existing failures.

Use the [managed worker procedure](../worker-execution.md) for briefing, evidence, and settlement.
