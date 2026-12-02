"""Run the ADW code graph commands."""

import argparse
import sys
from importlib import import_module


def main() -> int:
    commands = {
        "generate": "codegraph.indexing.source_index",
        "index-source": "codegraph.indexing.source_index",
        "import-gortex": "codegraph.indexing.gortex_export",
        "query": "codegraph.query.snapshot_query",
        "investigate": "codegraph.query.investigation",
        "analyze": "codegraph.query.feature_analysis",
    }
    parser = argparse.ArgumentParser(
        prog="python3 code-graph",
        description="Build, import, and query local code graphs.",
    )
    parser.add_argument("command", choices=commands, help="Use COMMAND --help for its options")
    command = parser.parse_args(sys.argv[1:2]).command
    if command == "generate":
        return import_module(commands[command]).main(sys.argv[2:], command="generate")
    return import_module(commands[command]).main(sys.argv[2:])


if __name__ == "__main__":
    sys.exit(main())
