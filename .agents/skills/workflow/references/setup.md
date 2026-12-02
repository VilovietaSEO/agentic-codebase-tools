## Variable Resolution

Resolve these at the start of every invocation, before mode selection.

```bash
CODEBASE_NAME=$(basename "$PWD")
CODEBASE_PATH="$PWD"
CODEBASE_SLUG=$(printf "%s" "$CODEBASE_NAME" | tr '[:upper:]' '[:lower:]' | tr -cs 'a-z0-9' '-' | sed 's/^-//; s/-$//')
PLAN_NAME=""          # derived below — first stable noun from request, lowercased, spaces→hyphens
AGENT_ROOT="$CODEBASE_PATH/.agents"
PLAN_ROOT="$AGENT_ROOT/runs/$PLAN_NAME"
FEATURE_SLUG=""       # first noun phrase in request, lowercased, spaces→hyphens
DESIGN_DIR="$PLAN_ROOT/design"
SPEC_DIR="$PLAN_ROOT/spec"
DESIGN_DRAFT="$DESIGN_DIR/design-draft.md"
UNIVERSAL_SPEC="$SPEC_DIR/universal-spec.md"
ARCHITECTURE_CONTEXT="$DESIGN_DIR/architecture-context.json"
```

Derivation rules:
- `FEATURE_SLUG`: take the first stable noun phrase in the request (e.g. "add estimate generation" → "estimate"; "refactor the auth layer" → "auth"). Lowercase, spaces and underscores → hyphens.
- `PLAN_NAME`: same as `FEATURE_SLUG` unless the user supplies an explicit name.
- `CODEBASE_SLUG`: normalized `CODEBASE_NAME`. This must match the slug used by `architecture` when it persists audit results.

Create output directories:
```bash
mkdir -p "$DESIGN_DIR" "$SPEC_DIR"
```

Print resolved values before proceeding:
```
CODEBASE_NAME: {value}
CODEBASE_PATH: {value}
CODEBASE_SLUG: {value}
PLAN_ROOT:     {value}
```

---

## Mode Selection

Before starting, determine which mode applies.

**Mode A — Design from scratch**
Signals: new feature, new service, new domain concept, greenfield, "add X", "build Y".
No existing code to constrain the design. Work entirely from the request and principles.

**Mode B — Analysis-driven design**
Signals: "change X", "fix the Y layer", "refactor Z", the request references existing files or types.
Run architecture context acquisition first (see below), then design the changes against what exists.

State the mode explicitly before proceeding.

---
