# Test execution method

Use the target repository’s test conventions and the mode in the brief. Unit checks cover isolated behavior. Integration checks exercise the real boundary and verify persisted or returned results. Scenario and system checks exercise the intended workflow and recovery. UX and UI checks cover navigation, visible state and feedback, error recovery, and supported viewports.

Check environment, fixture and auth prerequisites before running. For UI failures inspect the DOM, console, and requests, and open each screenshot used as evidence. For database-backed results check a durable record or the live API readback. Preserve expected and observed results, failed attempts, safe console or request evidence, and explicit coverage gaps.

Use the [managed worker procedure](../worker-execution.md) for briefing, evidence, and settlement.
