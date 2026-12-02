"""Render the collected analysis evidence as a text report."""

from collections import defaultdict
from typing import Any, Dict
from pathlib import Path


class AnalysisReport:
    """Synthesizes raw drill results into unified architecture view - PRESERVES EVERYTHING"""

    def __init__(self, drill_results: Dict[str, Any]):
        # Check if this is a reconciled result
        self.mode = drill_results.get("mode", "single")

        if self.mode == "reconciled":
            # Use feature view as primary, but note workflow context
            self.identifier = drill_results.get("identifier", "unknown")
            self.feature = drill_results.get("identifier", "unknown")

            # Combine queries from both views
            self.queries = []
            if drill_results.get("feature_view"):
                self.queries.extend(drill_results["feature_view"].get("queries", []))
            if drill_results.get("workflow_view"):
                self.queries.extend(drill_results["workflow_view"].get("queries", []))

            # Prefer feature boundary, but note workflow boundary exists
            self.boundary = None
            if drill_results.get("feature_view"):
                self.boundary = drill_results["feature_view"].get("boundary")

            self.reconciliation = drill_results.get("reconciliation")
        else:
            # Single mode (feature or workflow)
            self.feature = drill_results.get("feature") or drill_results.get("workflow")
            self.queries = drill_results["queries"]
            self.boundary = drill_results.get("boundary")
            self.reconciliation = None

        # Extract each query type
        self.feature_index = next((q["result"] for q in self.queries if q["type"] == "feature_index"), None)
        self.trace_paths = [q["result"] for q in self.queries if q["type"] == "trace_path"]
        self.entity_cards = [q["result"] for q in self.queries if q["type"] == "entity_card"]
        self.collection_contracts = [q["result"] for q in self.queries if q["type"] == "collection_contract"]

        # Build indexes for cross-referencing
        self._build_indexes()

    def _build_indexes(self):
        """Build lookup indexes for deduplication and cross-referencing"""
        # File index: file_path -> all metadata
        self.file_index = {}
        if self.feature_index:
            for file_info in self.feature_index["files"]:
                self.file_index[file_info["file"]] = file_info

        # Entity card index: file_path -> entity card
        self.entity_card_index = {}
        for card in self.entity_cards:
            self.entity_card_index[card["file"]] = card

        # Collection usage index: collection -> {readers: set(), writers: set()}
        self.collection_usage = defaultdict(lambda: {"readers": set(), "writers": set()})

        # Aggregate from all traces and entity cards
        for trace in self.trace_paths:
            endpoint = trace["endpoint"]
            effects = trace.get("handler_side_effects", {})
            for coll in effects.get("collections_read", []):
                self.collection_usage[coll]["readers"].add(endpoint)
            for coll in effects.get("collections_written", []):
                self.collection_usage[coll]["writers"].add(endpoint)

        for card in self.entity_cards:
            file_path = card["file"]
            for coll in card["io_profile"]["db_reads"]:
                self.collection_usage[coll]["readers"].add(file_path)
            for coll in card["io_profile"]["db_writes"]:
                self.collection_usage[coll]["writers"].add(file_path)

        # External API usage index: api -> set of files using it
        self.api_usage = defaultdict(set)
        for card in self.entity_cards:
            file_path = card["file"]
            for api in card["io_profile"]["external_apis"]:
                self.api_usage[api].add(file_path)

        # Ring membership if available
        self.ring_membership = {}
        self.frontend_clients = []
        if self.boundary:
            for ring_file in self.boundary.get("ring_0", []):
                self.ring_membership[ring_file["file_path"]] = (0, "Core")
            for ring_file in self.boundary.get("ring_1", []):
                self.ring_membership[ring_file["file_path"]] = (1, "Adjacent")
            for ring_file in self.boundary.get("ring_2", []):
                self.ring_membership[ring_file["file_path"]] = (2, "Infrastructure")
            self.frontend_clients = self.boundary.get("frontend_clients", [])

    def synthesize(self) -> str:
        """Generate complete synthesis report - PRESERVES ALL DATA"""
        sections = []

        sections.append(self._generate_header())

        # Add reconciliation section if reconciled mode
        if self.mode == "reconciled" and self.reconciliation:
            sections.append(self._generate_reconciliation_section())

        sections.append(self._generate_toc())
        sections.append(self._generate_architecture_overview())
        sections.append(self._generate_complete_component_registry())
        sections.append(self._generate_complete_data_flows())
        sections.append(self._generate_dependency_map())
        sections.append(self._generate_complete_quick_reference())
        sections.append(self._generate_footer())

        return "\n\n".join(sections)

    def _generate_reconciliation_section(self) -> str:
        """Generate reconciliation analysis section"""
        if not self.reconciliation:
            return ""

        s = self.reconciliation["summary"]
        lines = [
            "",
            "RECONCILIATION ANALYSIS",
            "=" * 80,
            "",
            "This is a RECONCILED view combining both Feature and Workflow analysis.",
            "",
            f"Total Unique Files: {s['total']}",
            f"  Shared (in both views): {s['shared']} files",
            f"  Feature-only (backend logic): {s['feature_only']} files",
            f"  Workflow-only (orchestration): {s['workflow_only']} files",
            "",
        ]

        if self.reconciliation["shared_files"]:
            lines.append("SHARED FILES (appear in BOTH views):")
            lines.append("-" * 80)
            for f in self.reconciliation["shared_files"][:15]:
                fname = f["file_path"].split('/')[-1]
                lines.append(f"  {fname}")
                lines.append(f"    Feature: Ring {f['feature_ring']} | Workflow: Ring {f['workflow_ring']}")
            if len(self.reconciliation["shared_files"]) > 15:
                lines.append(f"  ... and {len(self.reconciliation['shared_files']) - 15} more")
            lines.append("")

        return "\n".join(lines)

    def _generate_header(self) -> str:
        """Generate report header with metadata"""
        feature_name = self.feature or "UNKNOWN"

        if not self.feature_index:
            return f"# {feature_name.upper()} - COMPLETE CODE SYNTHESIS\n{'='*80}"

        summary = self.feature_index["summary"]
        lines = [
            f"{feature_name.upper()} - COMPLETE CODE SYNTHESIS",
            "=" * 80,
            "",
            f"Feature: {self.feature}",
            f"Total Files: {summary['total_files']}",
            f"  Routers: {summary['routers']}",
            f"  Services: {summary['services']}",
            f"  Tasks: {summary['tasks']}",
            f"  Scripts: {summary['scripts']}",
            f"Endpoints: {summary['endpoints']}",
            f"Collections: {summary['collections_accessed']}",
            f"External APIs: {summary['external_apis']}",
            "",
            f"Queries Executed: {len(self.queries)}",
            f"  Feature Index: 1",
            f"  Trace Paths: {len(self.trace_paths)}",
            f"  Entity Cards: {len(self.entity_cards)}",
            f"  Collection Contracts: {len(self.collection_contracts)}",
        ]

        if self.boundary:
            lines.append("")
            lines.append("Ring Distribution:")
            lines.append(f"  Ring 0 (Core): {len(self.boundary.get('ring_0', []))} files")
            lines.append(f"  Ring 1 (Adjacent): {len(self.boundary.get('ring_1', []))} files")
            lines.append(f"  Ring 2 (Infrastructure): {len(self.boundary.get('ring_2', []))} files")
            frontend_count = len(self.boundary.get('frontend_clients', []))
            if frontend_count > 0:
                lines.append(f"  Frontend Clients: {frontend_count} files")

        return "\n".join(lines)

    def _generate_toc(self) -> str:
        """Generate table of contents"""
        return "\n".join([
            "=" * 80,
            "TABLE OF CONTENTS",
            "=" * 80,
            "",
            "1. Architecture Overview - Layer structure, ring membership, frontend clients, data flow",
            "2. Complete Component Registry - EVERY file detailed (backend + frontend, no removals)",
            "3. Complete Data Flows - ALL endpoints, collections, API usage",
            "4. Dependency Map - Service relationships, cross-feature usage",
            "5. Complete Quick Reference - ALL endpoints, services, collections",
        ])

    def _generate_architecture_overview(self) -> str:
        """Generate architectural overview"""
        if not self.feature_index:
            return "# SECTION 1: ARCHITECTURE OVERVIEW\n(No feature index available)"

        lines = [
            "=" * 80,
            "SECTION 1: ARCHITECTURE OVERVIEW",
            "=" * 80,
            "",
            "LAYER ARCHITECTURE",
            ""
        ]

        # Group files by type
        routers = [f for f in self.feature_index["files"] if f["type"] == "router"]
        services = [f for f in self.feature_index["files"] if f["type"] == "service"]
        tasks = [f for f in self.feature_index["files"] if f["type"] == "task"]
        scripts = [f for f in self.feature_index["files"] if f["type"] == "script"]

        # Entry Layer - show ALL routers
        lines.append(f"Entry Layer ({len(routers)} Routers):")
        for router in sorted(routers, key=lambda x: x.get("endpoints", 0), reverse=True):
            ep_count = router.get("endpoints", 0)
            reads = router.get("db_reads", 0)
            writes = router.get("db_writes", 0)
            ring_info = self.ring_membership.get(router["file"], (None, None))
            ring_label = f" [Ring {ring_info[0]}: {ring_info[1]}]" if ring_info[0] is not None else ""
            lines.append(f"  ├─ {Path(router['file']).name}{ring_label}")
            lines.append(f"  │  {ep_count} endpoints, {reads}R/{writes}W")

        # Service Layer - show ALL services
        lines.append("")
        lines.append(f"Service Layer ({len(services)} Services):")
        for service in sorted(services, key=lambda x: x.get("db_reads", 0) + x.get("db_writes", 0)*5, reverse=True):
            reads = service.get("db_reads", 0)
            writes = service.get("db_writes", 0)
            ring_info = self.ring_membership.get(service["file"], (None, None))
            ring_label = f" [Ring {ring_info[0]}: {ring_info[1]}]" if ring_info[0] is not None else ""
            lines.append(f"  ├─ {Path(service['file']).name}{ring_label}")
            lines.append(f"  │  {reads}R/{writes}W")

        # Task Layer - show ALL tasks
        if tasks:
            lines.append("")
            lines.append(f"Task Layer ({len(tasks)} Background Jobs):")
            for task in sorted(tasks, key=lambda x: x.get("db_writes", 0), reverse=True):
                reads = task.get("db_reads", 0)
                writes = task.get("db_writes", 0)
                ring_info = self.ring_membership.get(task["file"], (None, None))
                ring_label = f" [Ring {ring_info[0]}: {ring_info[1]}]" if ring_info[0] is not None else ""
                lines.append(f"  ├─ {Path(task['file']).name}{ring_label}")
                lines.append(f"  │  {reads}R/{writes}W")

        # Script Layer - show ALL scripts
        if scripts:
            lines.append("")
            lines.append(f"Script Layer ({len(scripts)} Scripts):")
            for script in sorted(scripts, key=lambda x: x.get("db_writes", 0), reverse=True):
                reads = script.get("db_reads", 0)
                writes = script.get("db_writes", 0)
                lines.append(f"  ├─ {Path(script['file']).name}")
                lines.append(f"  │  {reads}R/{writes}W")

        # Frontend Clients - show ALL frontend files that call this feature
        if self.frontend_clients:
            lines.append("")
            lines.append(f"Frontend Clients ({len(self.frontend_clients)} Components):")
            for client in sorted(self.frontend_clients, key=lambda x: x.get("file_path", "")):
                file_path = client.get("file_path", "")
                reason = client.get("reason", "")
                file_name = Path(file_path).name if file_path else "unknown"

                # Determine component type from path
                if "/components/" in file_path:
                    comp_type = "component"
                elif "/pages/" in file_path or "/app/" in file_path:
                    comp_type = "page"
                elif "/lib/" in file_path or "/hooks/" in file_path:
                    comp_type = "hook/utility"
                else:
                    comp_type = "frontend"

                lines.append(f"  ├─ {file_name} [{comp_type}]")

                # Show what this frontend file calls (from reason field)
                if reason:
                    # Parse reason field: "Calls endpoint:GET:/api/..."
                    if "endpoint:" in reason:
                        endpoint = reason.split("endpoint:")[-1]
                        lines.append(f"  │  → calls endpoint: {endpoint}")
                    elif "workflow:" in reason:
                        workflow = reason.split("workflow:")[-1]
                        lines.append(f"  │  → triggers workflow: {workflow}")
                    else:
                        lines.append(f"  │  → {reason}")

        # Data Layer - show ALL collections
        lines.append("")
        lines.append("Data Layer (Collections):")

        all_collections = set(self.feature_index["side_effects"]["collections_read"]) | \
                         set(self.feature_index["side_effects"]["collections_written"])

        for coll in sorted(all_collections):
            reader_count = len(self.collection_usage[coll]["readers"])
            writer_count = len(self.collection_usage[coll]["writers"])
            lines.append(f"  ├─ {coll} ({writer_count}W/{reader_count}R)")

        # External APIs - show ALL
        if self.feature_index["side_effects"]["external_apis"]:
            lines.append("")
            lines.append("External APIs:")
            for api in sorted(self.feature_index["side_effects"]["external_apis"]):
                usage_count = len(self.api_usage[api])
                lines.append(f"  ├─ {api} (used by {usage_count} components)")

        return "\n".join(lines)

    def _generate_complete_component_registry(self) -> str:
        """Generate COMPLETE component registry - EVERY file detailed"""
        lines = [
            "=" * 80,
            "SECTION 2: COMPLETE COMPONENT REGISTRY",
            "=" * 80,
            "",
            "Every file listed with complete details (NO REMOVALS).",
            ""
        ]

        # Get all files from feature index
        all_files = []
        if self.feature_index:
            for file_info in self.feature_index["files"]:
                file_path = file_info["file"]
                card = self.entity_card_index.get(file_path)
                hotness = next(
                    (h["hotness_score"] for h in self.feature_index["hot_spots"] if h["file"] == file_path),
                    0
                )
                all_files.append((file_path, hotness, file_info, card))

        # Sort by hotness
        all_files.sort(key=lambda x: x[1], reverse=True)

        # Show every single file
        for file_path, hotness, file_info, card in all_files:
            file_name = Path(file_path).name
            ring_info = self.ring_membership.get(file_path, (None, None))

            lines.append(f"{file_name}")
            lines.append(f"   Path: {file_path}")
            lines.append(f"   Type: {file_info['type']}")

            if ring_info[0] is not None:
                lines.append(f"   Ring: {ring_info[0]} ({ring_info[1]})")

            if hotness > 0:
                lines.append(f"   Hotness Score: {hotness}")

            # If we have entity card, show detailed info
            if card:
                # Callers
                if card["callers"]:
                    code_callers = [c for c in card["callers"] if c.endswith(".py")]
                    if code_callers:
                        lines.append(f"   Called By: {len(code_callers)} files")
                        for caller in code_callers:
                            lines.append(f"     - {Path(caller).name}")

                # IO Profile
                io = card["io_profile"]
                if io["db_reads"] or io["db_writes"] or io["external_apis"]:
                    lines.append(f"   IO Profile:")
                    if io["db_reads"]:
                        lines.append(f"     DB Reads: {', '.join(io['db_reads'])}")
                    if io["db_writes"]:
                        lines.append(f"     DB Writes: {', '.join(io['db_writes'])}")
                    if io["external_apis"]:
                        lines.append(f"     External APIs: {', '.join(io['external_apis'])}")
                    if io["is_pure"]:
                        lines.append(f"     Pure Function: ✓")
            else:
                # No entity card, show basic file info
                reads = file_info.get("db_reads", 0)
                writes = file_info.get("db_writes", 0)
                if reads > 0 or writes > 0:
                    lines.append(f"   DB: {reads}R/{writes}W")

            lines.append("")

        # Add frontend clients to registry
        if self.frontend_clients:
            lines.append("")
            lines.append(f"FRONTEND CLIENTS ({len(self.frontend_clients)} files)")
            lines.append("=" * 80)
            lines.append("")

            for client in sorted(self.frontend_clients, key=lambda x: x.get("file_path", "")):
                file_path = client.get("file_path", "")
                reason = client.get("reason", "")
                file_name = Path(file_path).name if file_path else "unknown"

                # Determine component type
                if "/components/" in file_path:
                    comp_type = "component"
                elif "/pages/" in file_path or "/app/" in file_path:
                    comp_type = "page"
                elif "/lib/" in file_path or "/hooks/" in file_path:
                    comp_type = "hook/utility"
                else:
                    comp_type = "frontend"

                lines.append(f"{file_name}")
                lines.append(f"   Path: {file_path}")
                lines.append(f"   Type: {comp_type}")

                # Show what this frontend file calls (from reason field)
                if reason:
                    lines.append(f"   Calls Feature Via:")
                    # Parse reason: "Calls endpoint:GET:/api/..."
                    if "endpoint:" in reason:
                        endpoint = reason.split("endpoint:")[-1]
                        lines.append(f"     - Endpoint: {endpoint}")
                    elif "workflow:" in reason:
                        workflow = reason.split("workflow:")[-1]
                        lines.append(f"     - Workflow: {workflow}")
                    else:
                        lines.append(f"     - {reason}")

                lines.append("")

        return "\n".join(lines)

    def _generate_complete_data_flows(self) -> str:
        """Generate COMPLETE data flow analysis - ALL endpoints"""
        lines = [
            "=" * 80,
            "SECTION 3: COMPLETE DATA FLOWS",
            "=" * 80,
            ""
        ]

        # ALL endpoint traces (not just top 5)
        if self.trace_paths:
            lines.append(f"ALL ENDPOINT TRACES ({len(self.trace_paths)} total)")
            lines.append("")

            for i, trace in enumerate(self.trace_paths, 1):
                lines.append(f"{i}. {trace['endpoint']}")
                lines.append(f"   Handler: {Path(trace['handler']['file']).name}")

                direct = trace.get("handler_side_effects", {})
                candidates = trace["side_effects"]
                for key, verb in [("collections_read", "reads"), ("collections_written", "writes")]:
                    attributed = set(direct.get(key, []))
                    other = set(candidates.get(key, [])) - attributed
                    if attributed:
                        lines.append(f"   Handler {verb}: {', '.join(sorted(attributed))}")
                    if other:
                        lines.append(f"   File or dependency candidates for {verb}: {', '.join(sorted(other))}")

                if not trace["call_chains"]:
                    lines.append(f"   Call Chain: (graph extraction incomplete)")

                lines.append("")

        # Complete collection contracts
        lines.append("COMPLETE COLLECTION CONTRACTS")
        lines.append("")

        all_collections = set(self.feature_index["side_effects"]["collections_read"]) | \
                         set(self.feature_index["side_effects"]["collections_written"]) \
                         if self.feature_index else set()

        for coll in sorted(all_collections):
            usage = self.collection_usage[coll]
            lines.append(f"Collection: {coll}")
            lines.append(f"  Writers: {len(usage['writers'])} components")
            lines.append(f"  Readers: {len(usage['readers'])} components")

            # Show ALL writers
            if usage["writers"]:
                for w in sorted(usage["writers"]):
                    if isinstance(w, str):
                        if "/" in w and w.endswith(".py"):
                            lines.append(f"    W: {Path(w).name}")
                        else:
                            lines.append(f"    W: {w}")

            # Show ALL readers
            if usage["readers"]:
                for r in sorted(usage["readers"]):
                    if isinstance(r, str):
                        if "/" in r and r.endswith(".py"):
                            lines.append(f"    R: {Path(r).name}")
                        else:
                            lines.append(f"    R: {r}")

            lines.append("")

        return "\n".join(lines)

    def _generate_dependency_map(self) -> str:
        """Generate dependency map"""
        lines = [
            "=" * 80,
            "SECTION 4: DEPENDENCY MAP",
            "=" * 80,
            ""
        ]

        # Service tier analysis
        if self.entity_cards:
            lines.append("SERVICE TIERS (by usage)")
            lines.append("")

            # Tier by caller count
            tiers = defaultdict(list)
            for card in self.entity_cards:
                caller_count = len([c for c in card["callers"] if c.endswith(".py")])
                file_path = card["file"]
                if caller_count >= 5:
                    tiers["Tier 1 (High Usage - 5+ callers)"].append((file_path, caller_count))
                elif caller_count >= 2:
                    tiers["Tier 2 (Moderate Usage - 2-4 callers)"].append((file_path, caller_count))
                else:
                    tiers["Tier 3 (Low Usage - 0-1 callers)"].append((file_path, caller_count))

            for tier_name in ["Tier 1 (High Usage - 5+ callers)", "Tier 2 (Moderate Usage - 2-4 callers)", "Tier 3 (Low Usage - 0-1 callers)"]:
                files = tiers.get(tier_name, [])
                if files:
                    lines.append(f"{tier_name}:")
                    for file_path, count in sorted(files, key=lambda x: x[1], reverse=True):
                        ring_info = self.ring_membership.get(file_path, (None, None))
                        ring_label = f" [Ring {ring_info[0]}]" if ring_info[0] is not None else ""
                        lines.append(f"  ├─ {Path(file_path).name}{ring_label} ({count} callers)")
                    lines.append("")

        # External API dependencies - show ALL
        if self.api_usage:
            lines.append("EXTERNAL API DEPENDENCIES")
            lines.append("")
            for api in sorted(self.api_usage.keys()):
                files = self.api_usage[api]
                lines.append(f"{api}:")
                lines.append(f"  Used by {len(files)} components:")
                for file_path in sorted(files):
                    lines.append(f"    - {Path(file_path).name}")
                lines.append("")

        return "\n".join(lines)

    def _generate_complete_quick_reference(self) -> str:
        """Generate complete quick reference - ALL entries"""
        lines = [
            "=" * 80,
            "SECTION 5: COMPLETE QUICK REFERENCE",
            "=" * 80,
            ""
        ]

        # ALL endpoints directory (not just top 10)
        if self.feature_index and self.feature_index["entrypoints"]:
            lines.append("COMPLETE ENDPOINT DIRECTORY")
            lines.append("")

            # Group by method
            by_method = defaultdict(list)
            for ep in self.feature_index["entrypoints"]:
                by_method[ep["method"]].append(ep)

            for method in ["GET", "POST", "PUT", "DELETE", "PATCH"]:
                if method in by_method:
                    lines.append(f"{method} Endpoints ({len(by_method[method])}):")
                    for ep in sorted(by_method[method], key=lambda x: x["path"]):
                        handler_name = Path(ep["handler"]).name
                        lines.append(f"  {ep['path']}")
                        lines.append(f"    → {handler_name}")
                    lines.append("")

        # Complete service directory
        if self.entity_cards:
            lines.append("COMPLETE SERVICE DIRECTORY")
            lines.append("")

            # Group by type
            by_type = defaultdict(list)
            for card in self.entity_cards:
                by_type[card["summary"]["type"]].append(card)

            for svc_type in sorted(by_type.keys()):
                cards = by_type[svc_type]
                lines.append(f"{svc_type.title()}s ({len(cards)}):")
                for card in sorted(cards, key=lambda x: x["file"]):
                    file_name = Path(card["file"]).name
                    apis = card["io_profile"]["external_apis"]
                    ring_info = self.ring_membership.get(card["file"], (None, None))
                    ring_label = f" [Ring {ring_info[0]}]" if ring_info[0] is not None else ""

                    if apis:
                        lines.append(f"  - {file_name}{ring_label} (uses: {', '.join(apis)})")
                    else:
                        lines.append(f"  - {file_name}{ring_label}")
                lines.append("")

        # Complete collection directory - ALL collections
        if self.feature_index:
            lines.append("COMPLETE COLLECTION DIRECTORY")
            lines.append("")
            lines.append(f"{'Name':<35} {'R/W':<10} {'Type'}")
            lines.append("-" * 80)

            all_collections = sorted(
                set(self.feature_index["side_effects"]["collections_read"]) |
                set(self.feature_index["side_effects"]["collections_written"])
            )

            for coll in all_collections:
                usage = self.collection_usage[coll]
                r_count = len(usage["readers"])
                w_count = len(usage["writers"])
                rw_str = f"{w_count}W/{r_count}R"

                # Determine type
                if coll in self.feature_index["side_effects"]["collections_written"]:
                    coll_type = "Read/Write"
                else:
                    coll_type = "Read-only"

                lines.append(f"{coll:<35} {rw_str:<10} {coll_type}")

        return "\n".join(lines)

    def _generate_footer(self) -> str:
        """Generate report footer"""
        lines = [
            "",
            "=" * 80,
            "END OF COMPLETE SYNTHESIS",
            "=" * 80,
            "",
            f"Feature: {self.feature}",
            f"Total Queries: {len(self.queries)}",
            f"Components Analyzed: {len(self.file_index)}",
        ]

        if self.boundary:
            lines.append(f"Ring 0 (Core): {len(self.boundary.get('ring_0', []))}")
            lines.append(f"Ring 1 (Adjacent): {len(self.boundary.get('ring_1', []))}")
            lines.append(f"Ring 2 (Infrastructure): {len(self.boundary.get('ring_2', []))}")

        lines.append("")
        lines.append("Note: Some graph relationships (call chains) may be incomplete")
        lines.append("due to Python's dynamic nature and current static analysis limitations.")

        return "\n".join(lines)
