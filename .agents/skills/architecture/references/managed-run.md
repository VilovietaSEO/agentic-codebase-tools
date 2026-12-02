# Managed execution

Use the target's installed architecture runner and manifest. Check the runner's help for arguments and validate the manifest before materializing a plan. Use the resolved target root, plan name, output directory, and mode consistently.

- For a fresh run, initialize the output tree and materialize the manifest tasks. For an interrupted run, use `resume-plan` to recover the saved mode, plan, and open worker threads. Reconcile any artifacts written before the interruption.
- Use `next-wave` and `dispatch-plan` to identify runnable tasks. Dispatch the eligible wave concurrently up to the configured worker limit. Continue dispatching eligible work as slots free up. Give each worker the shared context, its assigned template and inputs, and the declared output path. Record each dispatch against its task and child thread.
- On completion, consume the signal and inspect the named output. Pass the recorded child ID as `--thread-id` when consuming completion. Worker attempts are recorded in the task database. Close the child and record its closure. Verify that the runner accepted the artifact before admitting dependent work.
- Reconcile recorded attempts and existing artifacts before a retry. Surface missing context or an invalid artifact with the exact task and reason. Preserve the phase checks in the relevant procedure.

Worker briefs and quality guidance live in the phase references. Scheduling, task IDs, worker role names, and completion markers come from the runtime manifest. Use `status` for the saved run state and `list-runs` when resolving prior runs.

The [worker directions](../workers/) define what each role does. The manifest gives each dispatched worker one task method in `templates/`. Send the assigned method, its input and output paths, and the shared run context. The coordinator keeps dispatch, reconciliation, and phase review.

Run commands from the target root with `npm run -s architecture -- <command>`. Pass `--details` to `status` or `resume-plan` when you need complete task records. Run `npm run -s tasks -- get --plan <plan> --task-id <id>` for one task’s full record.

`dispatch-plan` returns runnable jobs after enforcing their dependencies. Request `--details` when inspecting those dependency IDs.
