# Silent failure method

Trace each fallible call through returns, exceptions, promise rejection, retries, and final state. Look for swallowed errors, default success responses, partial results presented as complete, fire-and-forget work, stale cache, and background failures without actionable feedback. Verify how the caller reacts when the dependency fails. Separate deliberate degradation with monitored recovery from a false success. Report severity, exact source, triggering condition, observed or expected effect, and an executable acceptance check.

Use the [managed worker procedure](../worker-execution.md) for briefing, evidence, and settlement.
