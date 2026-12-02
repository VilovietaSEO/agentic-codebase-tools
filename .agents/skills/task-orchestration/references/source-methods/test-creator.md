# Coverage assessment method

Start with the actual entrypoint and acceptance criteria, then inventory the existing tests and target infrastructure. Compare assertions against source inputs, state changes, downstream handoffs, and failure recovery. Confirm that each proposed command reaches the covered behavior and that fixtures, databases, containers, browser sessions, and authorized provider access are available when needed.

Assess unit coverage for isolated logic, contracts and integration for actual boundaries, system checks for a running stack, scenarios for complete user journeys, UI or UX for controls and recovery, and golden masters where stable rendered or structured output is part of the contract. Check failures, retries, concurrency, cancellation, durable data, and default or older inputs when relevant. Mark omitted modes with a reason. For each blocking gap give a target test path, setup, exact assertion, and command. Report test gaps to the coordinator for managed follow-up.

Use the [managed worker procedure](../worker-execution.md) for briefing, evidence, and settlement.
