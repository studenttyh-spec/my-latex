#!/usr/bin/env python3
"""Verify graph evidence and execute directional graph queries from a saved ledger."""

import argparse
from collections import defaultdict
from itertools import combinations
import json
from pathlib import Path
import sys

sys.dont_write_bytecode = True
import verify_notes as evidence


TRIPLE = ("subject", "predicate", "object")
ALIGNMENTS = {"merged", "distinct", "undetermined"}
QUERYABLE = {"reported", "inferred", "conflicting"}


def alignment_rows(graph, projected):
    rows = evidence.array(graph, "alignment_decisions", "graph")
    for i, row in enumerate(rows):
        path = f"alignment_decisions[{i}]"
        id_ = evidence.string(row, "id", path)
        reason = evidence.string(row, "reason", path)
        evidence.choice(row, "decision", path, ALIGNMENTS)
        sides = evidence.array(row, "sides", path)
        if len(sides) != 2:
            raise ValueError(f"{path}.sides must contain two source-anchored nodes")
        for side in sides:
            evidence.string(side, "node_id", f"{path}.sides")
            evidence.string(side, "quote", f"{path}.sides")
            if side.get("mode", "quote") != "quote":
                raise ValueError(f"{path}.sides require text quotes")
        projected.append({"id": id_, "statement": reason, "kind": "other", "status": "reported",
                          "evidence": sides})
    return rows


def verify_alignments(nodes, rows, issue):
    lexemes = defaultdict(set)
    node_sources = {}
    for node in nodes:
        id_ = node["id"]
        sources = {link["source_id"] for link in node.get("evidence", [])}
        node_sources[id_] = sources
        aliases = evidence.array(node, "aliases", f"node {id_}", optional=True)
        if any(not isinstance(a, str) or not a.strip() for a in aliases):
            raise ValueError(f"node {id_}.aliases must contain nonempty strings")
        for label in [node["label"], *aliases]:
            lexemes[evidence.normalize(label).casefold()].update((source, id_) for source in sources)

    stated = set()
    for row in rows:
        sides = tuple(sorted((s["source_id"], s["node_id"]) for s in row["sides"]))
        (left_source, left_node), (right_source, right_node) = sides
        if any(source not in node_sources.get(node, ()) for source, node in sides):
            issue(row["id"], "unknown_alignment_side", "Each side needs a node anchored in that exact paper.")
        if left_source == right_source or (row["decision"] == "merged") != (left_node == right_node):
            issue(row["id"], "inconsistent_alignment_decision",
                  "Use two different papers, with one node for merged and separate nodes for distinct or undetermined.")
        if sides in stated:
            issue(row["id"], "duplicate_alignment_decision", "This cross-paper node pair already has a decision.")
        stated.add(sides)

    candidates = {}
    for label, locations in lexemes.items():
        for left, right in combinations(sorted(locations), 2):
            if left[0] != right[0]:
                candidates.setdefault((left, right), label)
    for left, right in sorted(candidates.keys() - stated):
        issue(None, "missing_alignment_decision", "Review this cross-paper shared label or alias and record a decision.",
              shared_term=candidates[left, right],
              sides=[{"source_id": source, "node_id": node} for source, node in (left, right)])


def verify_condition_quantities(edge, locators, issue):
    conditions = edge.get("conditions")
    if edge.get("status", "reported") != "reported" or not isinstance(conditions, str):
        return
    expected = evidence.quantities(evidence.normalize(conditions))
    links = edge.get("evidence", [])
    if not expected or not links or any(link.get("mode", "quote") != "quote" for link in links):
        return
    observed = set()
    for link in links:
        observed.update(evidence.quantities(evidence.normalize(link["quote"])))
    missing = expected - observed
    if missing:
        issue(edge["id"], "edge_condition_quantity_not_anchored",
              "Check the exact quantity and unit against this edge's source excerpts.",
              scientific_quantities=[{"value": value, "unit": unit} for value, unit in sorted(missing)],
              evidence=[{**link, "locator": locators.get(evidence.anchor(link))} for link in links])


def verify_paper_scope(nodes, edges, locators, issue):
    node_papers = {row["id"]: {link["source_id"] for link in row.get("evidence", [])} for row in nodes}
    for edge in edges:
        if edge.get("status", "reported") not in QUERYABLE:
            continue
        papers = {link["source_id"] for link in edge.get("evidence", [])}
        if len(papers) > 1:
            issue(edge["id"], "cross_paper_edge", "Give each independently sourced relationship its own edge.",
                  source_ids=sorted(papers))
        elif papers:
            paper = next(iter(papers))
            for side in ("subject", "object"):
                node = edge[side]
                if node in node_papers and paper not in node_papers[node]:
                    issue(edge["id"], "edge_endpoint_outside_paper",
                          "Anchor the endpoint in the same paper as this edge.", side=side, node_id=node, source_id=paper)
            verify_condition_quantities(edge, locators, issue)


def check_graph(index, graph):
    nodes = evidence.array(graph, "nodes", "graph")
    edges = evidence.array(graph, "edges", "graph")
    queries = evidence.array(graph, "queries", "graph")
    minimum = graph.get("minimum_queries", 3)
    if type(minimum) is not int or minimum < 0:
        raise ValueError("minimum_queries must be a nonnegative integer")
    paper_scoped = graph.get("paper_scoped_edges", False)
    if type(paper_scoped) is not bool:
        raise ValueError("paper_scoped_edges must be a boolean")
    projected = []
    for i, row in enumerate(nodes):
        label = evidence.string(row, "label", f"nodes[{i}]")
        evidence.string(row, "type", f"nodes[{i}]")
        projected.append({**row, "statement": label, "kind": "other", "status": row.get("status", "reported")})
    for i, row in enumerate(edges):
        for field in (*TRIPLE, "statement"):
            evidence.string(row, field, f"edges[{i}]")
        projected.append({**row, "kind": "other", "status": row.get("status", "reported")})
    alignments = alignment_rows(graph, projected) if "alignment_decisions" in graph else None
    units, claims, required = evidence.validate(index, {"claims": projected})
    report = evidence.verify(units, claims, required)
    locators = {evidence.anchor(unit): unit["locator"] for unit in units}

    def issue(id_, code, message, **fields):
        report["findings"].append({"id": id_, "code": code, "severity": "error", "message": message, **fields})
        report["counts"]["errors"] += 1

    node_ids = {node["id"] for node in nodes}
    if alignments is not None:
        verify_alignments(nodes, alignments, issue)
        report["alignment_decisions"] = [
            {**row, "sides": [{**side, "locator": locators.get(evidence.anchor(side))} for side in row["sides"]]}
            for row in alignments
        ]
    for row in edges:
        for side in ("subject", "object"):
            if row[side] not in node_ids:
                issue(row["id"], "unknown_node", "A relation endpoint has no matching node.", side=side, node_id=row[side])
    if paper_scoped:
        verify_paper_scope(nodes, edges, locators, issue)

    seen = set()
    for i, query in enumerate(queries):
        id_ = evidence.string(query, "id", f"queries[{i}]")
        if id_ in seen:
            issue(id_, "duplicate_query", "Query ID is repeated.")
        seen.add(id_)
        where = query.get("where")
        if not isinstance(where, dict) or set(where) - {*TRIPLE, "source_id"}:
            raise ValueError("query.where accepts subject, predicate, object, and source_id")
        if any(not isinstance(item, str) or not item.strip() for item in where.values()):
            raise ValueError("query.where values must be nonempty strings")
    if len(seen) < minimum:
        issue(None, "missing_queries", "The required number of independently identified queries is absent.", expected=minimum)
    report["queries"] = []
    report["counts"].update(nodes=len(nodes), edges=len(edges), executed_queries=0)
    if report["findings"]:
        report["status"] = "findings"
    if report["counts"]["errors"]:
        return report

    for query in queries:
        where = query["where"]
        paper = where.get("source_id")
        matches = []
        for row in edges:
            if row.get("status", "reported") not in QUERYABLE:
                continue
            if any(row[key] != where[key] for key in TRIPLE if key in where):
                continue
            anchors = [{**link, "locator": locators[(link["source_id"], link["unit_id"])]}
                       for link in row.get("evidence", []) if paper is None or link["source_id"] == paper]
            if not anchors:
                continue
            matches.append({**row, "evidence": anchors})
        report["queries"].append({"id": query["id"], "where": where, "matches": matches})
        report["counts"]["executed_queries"] += 1
    return report


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")
    sys.stderr.reconfigure(encoding="utf-8", errors="backslashreplace")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source_index", type=Path)
    parser.add_argument("graph", type=Path)
    parser.add_argument("-o", "--output", type=Path)
    args = parser.parse_args()
    try:
        report = check_graph(evidence.read_json(args.source_index), evidence.read_json(args.graph))
        result = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
        if args.output:
            if args.output.exists() and any(args.output.samefile(path) for path in (args.source_index, args.graph)):
                raise ValueError("output would overwrite an input")
            args.output.write_text(result, encoding="utf-8")
        else:
            print(result, end="")
    except (ValueError, OSError) as exc:
        print(f"check_graph.py: {exc}", file=sys.stderr)
        return 2
    return 1 if report["findings"] else 0


if __name__ == "__main__":
    sys.exit(main())
