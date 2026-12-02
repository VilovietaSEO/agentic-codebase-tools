# Diagnostic logging method

Trace catch blocks, early error returns, async boundaries, provider callbacks, and retry exhaustion in the assigned behavior. Identify the severity, structured context, correlation ID, and boundary where the error becomes visible. Check that the original error or its safe cause survives, duplicate logs do not hide the investigation, and records exclude secrets and sensitive payloads.

When UI is in scope, compare the user-facing error and recovery option to what operators can trace. Verify logging at the actual caller and distinguish expected control flow, recoverable failure, and terminal failure. Report an exact location, visible consequence, proposed event or context, and verification.

Use the [managed worker procedure](../worker-execution.md) for briefing, evidence, and settlement.
