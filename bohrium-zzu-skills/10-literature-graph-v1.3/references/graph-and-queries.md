# Graph ledger and query procedures

The bundled helper works with Python 3.10+ and the standard library. It checks anchors, endpoint coverage and optional paper boundaries, then runs directional edge filters. The agent verifies the scientific meaning and chooses the ontology and source identities.

The frozen UTF-8 source index is `{"units":[{"source_id":"P","unit_id":"R","locator":"P, Results paragraph R","text":"Filter F reduces sensor noise."}]}`. An accessible visual item may use `kind:"visual"` and a source locator. Each quoted evidence item uses the real `source_id`, `unit_id`, and exact `quote` from that indexed unit. Each visual observation uses `mode:"visual"` and `observation`. Verify exact text and semantic entailment before exporting.

The graph JSON has `nodes`, `edges` and `queries`. A node has `id`, `type`, `label` and `evidence`. An edge has `id`, `subject`, `predicate`, `object`, an evidence-supported `statement`, and `evidence`. IDs are stable and distinct across nodes and edges. Nodes and edges default to `reported`; `inferred` and `conflicting` preserve source status and require judgment. Hold unavailable or hypothetical relations in the gap ledger or label them under the case contract, outside asserted queries.

## Cross-paper alignment

Add an `alignment_decisions` array to the working graph when the task requires cross-source identity decisions. A node may carry `aliases` as a list of original terms, so qualified labels like `Filter K (ceramic)` and `Filter K (polymer)` can still flag the shared name `Filter K`. The checker reports exact normalized labels or aliases occurring across papers and any node already sharing citations across papers. It checks that both decision anchors exist and the distinct paper/node pairs agree with the declared decision. Review other aliases and the scientific meaning manually.

```json
{"id":"A1","decision":"distinct","reason":"The papers report different construction materials for their devices.","sides":[{"node_id":"K-P","source_id":"P","unit_id":"R","quote":"ceramic device"},{"node_id":"K-Q","source_id":"Q","unit_id":"R","quote":"polymer device"}]}
```

For `merged`, use one stable node ID with evidence from both papers. For `distinct` or `undetermined`, retain separate IDs. Use the source-bearing passages that establish the distinction or the identity at the appropriate level. The report supplies the locators for both sides. Some synonymous labels will still need a manual check when the word forms differ. On a graph without cross-paper candidates the `alignment_decisions` array may be empty.

## Paper-scoped findings

Set `"paper_scoped_edges": true` on a multi-paper working graph. Give each paper's finding a separate edge ID and retain the conditions in its statement or a dedicated field. Attach evidence for both endpoint nodes from the paper supporting the edge. A shared concept can have anchors in both papers if an alignment decision supports the identity. Its experimental edges still have separate conditions and anchors.

For example, if P reports a reduction under warm conditions and Q reports the same directional relationship under cool conditions, create `E-P` and `E-Q` with separate results and sources. A query with `"source_id": "P"` returns only the P edge and allows the reader to verify the exact conditions in P. Compare the two edges in the case's evidence or uncertainty section. The checker reports `cross_paper_edge` for a combined edge and `edge_endpoint_outside_paper` when an endpoint lacks a local anchor. Correct those findings, then rerun the queries. Check each statement's quantities, conditions and scientific meaning against the returned excerpts.

For a paper-scoped `reported` edge with text quotes, the helper also checks recognized value and unit pairs in a plain-text `conditions` field. For example, the edge `"conditions": "at 20 °C"` needs a source excerpt containing `20 °C` or a formatting equivalent such as `20°C`. A quote reporting only the effect needs an additional excerpt that specifies the setting. A missing pair produces `edge_condition_quantity_not_anchored` with the edge's source locators before queries run. Keep the original value and unit in the checked ledger and explain any conversion in the final artifact when requested. Confirm qualitative conditions, visual evidence, and the connection between a reported setting and the specific result by reading the source.

## Directional queries

Each query contains a unique `id` and `where`, an object with any exact filter among `subject`, `predicate`, `object`, and `source_id`. Filters combine. A `source_id` query retrieves the matching paper's anchors. `minimum_queries` defaults to three. Derive the queries from the case. An empty answer is a valid result of running an appropriate query. Save the actual query and result, including the source qualifiers.

```sh
python3 scripts/check_graph.py source-index.json graph.json -o queries-and-review.json
```

Use `py -3` on Windows. Exit 0 means clean, 1 means findings, and 2 means invalid input or I/O failure. A structural error blocks query execution. Visual or inferred links can produce review findings while queries execute, with those links still labeled. Record the reviewed disposition. If Python is unavailable, verify links manually and use any case-permitted local graph engine or deterministic traversal. Record exactly how queries were executed and any gap.

## Synthetic graph for the supplied example index

```json
{"nodes":[{"id":"F","type":"method","label":"Filter F","evidence":[{"source_id":"P","unit_id":"R","quote":"Filter F"}]},{"id":"N","type":"metric","label":"sensor noise","evidence":[{"source_id":"P","unit_id":"R","quote":"sensor noise"}]}],"edges":[{"id":"E1","subject":"F","predicate":"reduces","object":"N","statement":"Filter F reduces sensor noise.","evidence":[{"source_id":"P","unit_id":"R","quote":"Filter F reduces sensor noise."}]}],"queries":[{"id":"Q1","where":{"subject":"F"}},{"id":"Q2","where":{"source_id":"P"}},{"id":"Q3","where":{"object":"F"}}]}
```

The example queries return E1, E1 and an empty result, respectively. E1 is outgoing from F and the source locator shows why the ordered edge is supported. Within a multi-paper task preserve each independent source ID, conflicts and any relation-dependent context in the delivered graph.
