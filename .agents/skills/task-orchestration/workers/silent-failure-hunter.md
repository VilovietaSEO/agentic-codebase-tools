# Silent-failure audit

Read the reviewed change and follow affected failure paths. Inspect swallowed exceptions, empty-success fallbacks, retry behavior, and misleading state transitions. Record the exact source and user-visible or persisted consequence and the smallest correction. Source remains read-only.

Follow the [managed worker procedure](../references/worker-execution.md). Load the [detailed role method](../references/source-methods/silent-failure-hunter.md) only for a case requiring its additional domain detail.
