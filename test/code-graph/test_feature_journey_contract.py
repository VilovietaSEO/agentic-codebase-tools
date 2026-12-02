"""CLI regressions for workflow ownership and bounded endpoint evidence."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


CLI = Path(__file__).resolve().parents[2] / 'code-graph'
CATALOG_ROUTER = 'services/python/catalog/router.py'


def analyze(nodes, edges, mode, identifier):
    with tempfile.TemporaryDirectory() as directory:
        base = Path(directory)
        snapshot = base / 'graph.json'
        result = base / 'result.json'
        snapshot.write_text(json.dumps({'nodes': nodes, 'edges': edges}), encoding='utf-8')
        process = subprocess.run([
            sys.executable, str(CLI), 'analyze', '--graph', str(snapshot), mode, identifier,
            '--output', str(result),
        ], capture_output=True, text=True)
        if process.returncode:
            raise AssertionError(process.stderr)
        return json.loads(result.read_text(encoding='utf-8'))


class FeatureJourneyContractTest(unittest.TestCase):
    def test_named_workflow_owns_the_reconciled_feature(self):
        nodes = [
            {'id': CATALOG_ROUTER, 'type': 'router'},
            {'id': 'services/python/sync/router.py', 'type': 'router'},
            {'id': 'workflow:sync', 'type': 'workflow', 'metadata': {'workflow_chain': {
                'description': 'Synchronize the catalog', 'backend_file': CATALOG_ROUTER,
            }}},
        ]
        reconciled = analyze(nodes, [], '--reconcile', 'sync')
        self.assertEqual(reconciled['feature_view']['feature'], 'catalog')
        self.assertEqual(reconciled['workflow_view']['workflow'], 'sync')
        self.assertEqual([item['file_path'] for item in reconciled['reconciliation']['shared_files']],
                         [CATALOG_ROUTER])
        self.assertEqual(analyze(nodes, [], '--feature', 'sync')['feature'], 'sync')

        missing_owner = analyze(nodes[1:], [], '--reconcile', 'sync')
        self.assertIsNone(missing_owner['feature_view'])
        self.assertIsNone(missing_owner['reconciliation'])

    def test_trace_candidates_use_all_bounded_branches(self):
        nodes = [{'id': CATALOG_ROUTER, 'type': 'router', 'auth_required': True,
                  'endpoints': [
                      {'path': '/items', 'function': 'items'},
                      {'path': '/refresh', 'function': 'refresh', 'auth_required': False},
                  ], 'db_writes': ['sibling_route_write']}]
        edges = [
            {'source': CATALOG_ROUTER, 'target': 'collection:items_direct_write', 'type': 'writes',
             'attributes': {'function': 'items'}},
            {'source': CATALOG_ROUTER, 'target': 'collection:sibling_route_write', 'type': 'writes',
             'attributes': {'function': 'refresh'}},
        ]
        for index in range(4):
            service = f'services/python/catalog/service{index}.py'
            nodes.append({'id': service, 'type': 'service'})
            edges.extend([
                {'source': CATALOG_ROUTER, 'target': service, 'type': 'calls', 'confidence': 'inferred'},
                {'source': service, 'target': f'collection:data{index}', 'type': 'writes',
                 'origin': 'runtime_trace' if index == 0 else 'source_metadata'},
            ])

        view = analyze(nodes, edges, '--feature', 'catalog')
        traces = {query['result']['endpoint']: query['result'] for query in view['queries']
                  if query['type'] == 'trace_path'}
        trace = traces['GET /items']
        self.assertEqual(len(trace['call_chains']), 3)
        self.assertEqual(trace['side_effects']['collections_written'],
                         ['data0', 'data1', 'data2', 'data3', 'items_direct_write', 'sibling_route_write'])
        self.assertEqual(trace['handler_side_effects']['collections_written'], ['items_direct_write'])
        self.assertEqual(traces['GET /refresh']['handler_side_effects']['collections_written'],
                         ['sibling_route_write'])
        self.assertEqual(trace['side_effect_scope'], {'scope': 'reachable_file_candidates', 'max_call_hops': 2})
        self.assertIsNone(trace['handler']['auth_required'])
        self.assertIs(traces['GET /refresh']['handler']['auth_required'], False)
        self.assertEqual(trace['call_chains'][0][1]['confidence'], 'inferred')
        self.assertEqual(trace['call_chains'][0][-1]['origin'], 'runtime_trace')

    def test_trace_uses_the_shorter_route_to_a_shared_file_at_the_depth_limit(self):
        redirect = 'services/python/catalog/redirect.py'
        shared = 'services/python/catalog/shared.py'
        target = 'services/python/catalog/target.py'
        deep = 'services/python/catalog/deep.py'
        placeholder = 'unresolved:shared'
        nodes = [{'id': CATALOG_ROUTER, 'type': 'router', 'endpoints': [{'path': '/items'}]}]
        nodes.extend({'id': file, 'type': 'service'} for file in (redirect, shared, target, deep))
        nodes.append({'id': placeholder, 'type': 'missing_endpoint'})
        edges = [{'source': source, 'target': destination, 'type': kind} for source, destination, kind in (
            (CATALOG_ROUTER, redirect, 'calls'),
            (redirect, shared, 'calls'),
            (CATALOG_ROUTER, shared, 'calls'),
            (CATALOG_ROUTER, placeholder, 'calls'),
            (shared, target, 'calls'),
            (target, deep, 'calls'),
            (placeholder, deep, 'calls'),
            (target, 'collection:reachable', 'writes'),
            (deep, 'collection:out_of_scope', 'writes'),
        )]
        view = analyze(nodes, edges, '--feature', 'catalog')
        trace = next(query['result'] for query in view['queries'] if query['type'] == 'trace_path')
        self.assertEqual(trace['side_effects']['collections_written'], ['reachable'])
        self.assertEqual([step['file'] for step in trace['call_chains'][0] if 'file' in step],
                         [CATALOG_ROUTER, shared, target])

    def test_trace_disambiguates_same_named_handlers_by_definition_line(self):
        nodes = [{'id': CATALOG_ROUTER, 'type': 'router', 'endpoints': [
            {'path': '/items', 'function': 'items', 'handler_line': 40},
            {'path': '/nested-items', 'function': 'items', 'handler_attribution': 'file'},
        ]}]
        edges = [
            {'source': CATALOG_ROUTER, 'target': 'collection:other_items', 'type': 'writes',
             'attributes': {'function': 'items', 'function_line': 10}},
            {'source': CATALOG_ROUTER, 'target': 'collection:selected_items', 'type': 'writes',
             'attributes': {'function': 'items', 'function_line': 40}},
            {'source': CATALOG_ROUTER, 'target': 'collection:unknown_location', 'type': 'writes',
             'attributes': {'function': 'items'}},
        ]

        view = analyze(nodes, edges, '--feature', 'catalog')
        traces = {query['result']['endpoint']: query['result'] for query in view['queries']
                  if query['type'] == 'trace_path'}
        self.assertEqual(traces['GET /items']['handler_side_effects']['collections_written'], ['selected_items'])
        self.assertEqual(traces['GET /nested-items']['handler_side_effects']['collections_written'], [])
        self.assertEqual(traces['GET /items']['side_effects']['collections_written'],
                         ['other_items', 'selected_items', 'unknown_location'])


if __name__ == '__main__':
    unittest.main()
