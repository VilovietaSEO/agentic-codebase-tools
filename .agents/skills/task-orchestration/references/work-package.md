# Work package

The Universal Spec owns the durable task decisions. The runner sends one section to one worker and extracts the common system context into `AGENT_SYSTEM.md`. Put system identity, existing patterns, invariants, and shared constraints there through the spec’s Context and Constraints sections. Keep task-specific decisions in the task section.

Each section identifies why the work matters, the exact file operations and symbols, required context reads, implementation actions, acceptance criteria, and runnable verification. Give each writer exclusive source paths. Move an independent job into its own section. When two writers truly need the same file, declare their ordering in the spec. An explicit specialist role can route audit, scenario, test-assessment, test-resolution, and live tasks.

The coordinator supplies the current task and attempt, role, report path, shared context, and relevant prior results. The worker loads the one assigned method. A paired reviewer receives the actual brief and builder report to check the resulting behavior and evidence.
