# Live environment method

Use the test environment, service list, setup options, health checks, timeout and test commands provided in the brief. Check environment identity and prerequisites first. When starting Compose, use an isolated project name and directory where available. Check resource and port conflicts and report unrelated processes or resources as blockers. Exercise the target’s real callers once dependencies are healthy.

Track resources created by this attempt and tear them down on success, failure, or timeout. Record startup, readiness, test command, exits, failed cases, relevant redacted logs and durable state, and cleanup. Distinguish unavailable infrastructure from a failed behavioral assertion.

Use the [managed worker procedure](../worker-execution.md) for briefing, evidence, and settlement.
