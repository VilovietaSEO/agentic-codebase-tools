# Managed task execution

Run from the selected target workspace. Use the same plan name and directory as the reviewed handoff. The runner uses the existing SQLite task store.

| Command | Use |
| --- | --- |
| `npm run -s orchestrate -- validate-spec --spec <path>` | Check the file table, sections, task graph, and write ownership before handoff. |
| `npm run -s orchestrate -- convert-to-tasks --plan-name <name>` | Compile the exact reviewed spec. Safe to rerun for the same reviewed content. |
| `npm run -s orchestrate -- next-actions --plan-name <name>` | Read compact ready, running, and blocked jobs. Add `--details` for the graph view. |
| `npm run -s orchestrate -- claim --plan-name <name> --limit <free-slots>` | Reserve eligible attempts in one transaction. Assign every claimed task to its named role. |
| `npm run -s orchestrate -- bind-worker --plan-name <name> --task-id <id> --attempt <token> --thread <id>` | Retain the exact worker thread for resume. |
| `npm run -s orchestrate -- brief --plan-name <name> --task-id <id> --attempt <token>` | Read one worker’s task, file contract, and required inputs. |
| `npm run -s orchestrate -- consume --plan-name <name> --task-id <id> --attempt <token>` | Check the current attempt’s report and its required evidence after collecting and closing the child. |
| `npm run -s orchestrate -- retry --plan-name <name> --task-id <id> --attempt <token> --reason <reason>` | Requeue a specific settled failure or abandoned attempt after the previous worker has stopped. A failed paired review reopens its builder. |
| `npm run -s orchestrate -- attach-follow-up --plan-name <name> --task-id <id> --attempt <token> --spec <path>` | Compile an in-scope correction and hold the blocked task until the correction passes its own gates. |
| `npm run -s orchestrate -- complete-execute-if-clean --plan-name <name>` | Persist completion after every managed check and triage result is accepted. |

When briefing workers, give them their task and attempt IDs, shared context, role, exclusive ownership, report path, and any scope limits. End every brief with the required signal:

```text
ORCHESTRATOR_SIGNAL: DONE task={task-id} status={COMPLETE|PASS|FAIL|BLOCKED|ISSUES_FOUND|CLEAN} output={primary-output-path-or-none} next={continue|needs_revision|blocked|triage|retry}
```

Run independent builders together. A review becomes eligible as soon as its own builder is accepted. A downstream writer still waits for the prerequisite’s accepted review. Keep source-write collisions explicit in the dependency graph. Audit and test barriers follow the phase’s actual dependencies.
