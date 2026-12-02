# Agentic Codebase Tools

![Illustration of an amber path traced through a blue dependency graph](assets/codebase-graph-cover.jpg)

Trace how a codebase works, turn findings into a reviewed plan, and verify the work through implementation. This repository includes Code Graph and the ADW-2 runners, Codex skills, and worker definitions.

## Get started

Clone the repository and open its root in a terminal. Use Node.js 22.14.0 or later with npm, Python 3.10 or later for Code Graph, and a POSIX shell.

```sh
npm ci
./bin/adw2 --help
```

### Try Code Graph

Create a tiny fixture, index it, and look up a function. The query returns the declaration for `greet` in `example.mjs` with its source location.

```sh
example_dir=$(mktemp -d)
printf '%s\n' 'export function greet() { return "hello"; }' 'greet();' > "$example_dir/example.mjs"
./bin/adw2 --target "$example_dir" graph index-source --base-path . --output graph.json
./bin/adw2 --target "$example_dir" graph query --graph graph.json --symbol greet --language javascript --json
```

Use `--target` to run tools against another checkout. If it is omitted, the launcher uses `CODEX_AGENT_ROOT` when set or the current directory. See the [Code Graph guide](code-graph/README.md) for callers, callees, paths, and Gortex export imports.

### Use the Codex skills

Open this checkout as a trusted Codex workspace. Invoke `$architecture` for structural diagnosis, `$execution-integrity` for a managed runtime audit or focused review, `$workflow` to plan a change, `$task-orchestration` to execute a reviewed Universal Spec, or `$code-graph` to trace source and workflow relationships. The managed workflows use the worker roles registered in this checkout. Use the `architecture`, `workflow`, and `orchestrate` commands with `--help` for their available actions.

Keep repository tests under [`test/`](test/). `npm test` runs both suites. Use `npm run test:adw` for the JavaScript smoke tests or `npm run test:code-graph` for the Python graph tests.

On first use, review and trust the two project hooks in Codex. Open `/hooks` in the CLI or Settings → Hooks in the desktop app. The hooks check direct changes to generated runtime files and source comments. The runners enforce task evidence and completion.

Task and audit stores are created locally under `.agents/data/`. Run artifacts are under `.agents/runs/`. Keep these directories with the workspace when moving existing runs. Paths owned by the workspace are stored relative to its root. Absolute paths still identify explicitly external artifacts. Runtime state is excluded from source control.

## Code Graph

Use the [Code Graph CLI](code-graph/README.md) to trace source relationships, declared ADW workflows, and multi-language symbol and call graphs imported from Gortex. A runtime audit can use a selected snapshot through `orchestrate start-integrity --graph <path>`.

## Workflow

| Piece | Responsibilities to carry forward |
| --- | --- |
| Architecture | Parallel inventory and diagnosis, dependencies, completion checks, synthesis, principles audit, independent verification, issue enrichment, database retention, and spec conversion. |
| Planning | Reuse scoped architecture evidence, design the change, and produce a Universal Spec with executable acceptance criteria and applicable specialist verdicts. |
| Execution Integrity | Inventory and diagnose a named runtime journey in parallel, synthesize findings, and prepare a reviewed remediation spec. |
| Task orchestration | Materialize the dependency graph, control dispatch and write scope, pair builders with reviewers, and resolve failures, revisions, and triage. |
| Verification and recovery | Preserve required test work, evidence readback, lifecycle state, and resumption after interruption. |

## Where the directions live

| Work | Coordinator and worker directions |
| --- | --- |
| Architecture | The [Architecture skill](.agents/skills/architecture/SKILL.md) coordinates the audit. Its [workers](.agents/skills/architecture/workers/) cover inventory, diagnosis, synthesis, principles review, and spec conversion. The [manifest](.agents/contracts/architecture.manifest.json) assigns each worker a task template and output. |
| Planning | The [Workflow skill](.agents/skills/workflow/SKILL.md) coordinates design and handoff. Its [workers](.agents/skills/workflow/workers/) handle research and independent review. The [manifest](.agents/contracts/workflow.manifest.json) records the stages and their outputs. |
| Execution Integrity | The [Execution Integrity skill](.agents/skills/execution-integrity/SKILL.md) coordinates runtime diagnosis. Its [workers](.agents/skills/execution-integrity/workers/) cover inventory, diagnosis, synthesis, principles audit, and independent spec review. The [manifest](.agents/contracts/execution-integrity.manifest.json) defines tasks, dependencies, and artifacts. |
| Task Orchestration | The [Task Orchestration skill](.agents/skills/task-orchestration/SKILL.md) runs a reviewed spec. Its [workers](.agents/skills/task-orchestration/workers/) cover implementation, test and audit work, follow-ups, and triage. The [paired reviewer](.agents/skills/workflow/workers/task-reviewer.md) checks each build or correction before dependent work proceeds. |

Codex discovers the roles in [`.codex/agents/`](.codex/agents/). Each registration points to its directions in the owning skill. A dispatch adds the exact assignment, evidence, and output path.

## Verification

Run `npm test` to exercise the managed workflows and Code Graph. The fixtures test parallel assignment, paired review, recovery, and resumption after moving a checkout.

## Connect and work with us

Follow Andrew Ansley on [LinkedIn](https://www.linkedin.com/in/andrew-ansley-marketing/), [GitHub](https://github.com/VilovietaSEO), and [YouTube](https://www.youtube.com/@andrew-does-marketing).

For hiring or collaboration in AI engineering, developer tooling, or search, [message Andrew on LinkedIn](https://www.linkedin.com/in/andrew-ansley-marketing/) with a short note about the role or project.

## More from Andrew

<h3><a href="https://mcpscraper.dev/"><img src="assets/brands/mcp-scraper-mark.svg" width="36" height="36" alt=""> MCP Scraper</a></h3>

Give your AI agents access to web search, page extraction, and data from supported platforms. Save the sources you want to use again in shared memory.

<h3><a href="https://offer.thorbit.ai/"><img src="assets/brands/thorbit-wordmark.jpg" width="190" height="106" alt="Thorbit website growth"></a></h3>

Work with Andrew to make your website easier to find in Google and AI answers, and turn more of the right visits into customer inquiries.

## License

Copyright Thorbit. The source is available for public viewing. See [LICENSE](LICENSE) for permissions and restrictions. Dependencies retain their respective licenses.
