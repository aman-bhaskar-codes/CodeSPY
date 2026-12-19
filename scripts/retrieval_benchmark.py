"""Compare retrieval on owned static fixtures without a provider or a database."""

import argparse
import re
from statistics import mean, median
from time import perf_counter_ns
from uuid import uuid4

from kg_eval import FIXTURES, build_from_facts, load_project


def terms(value):
    return set(re.findall(r"[a-z0-9]+", value.lower()))


def seed_ids(graph, sources, query):
    words = terms(query)
    lexical = []
    exact = []
    for node_id, node in graph.nodes.items():
        if not node.range or not node.file_path:
            continue
        span = sources[node.file_path][node.range.start_line - 1 : node.range.end_line]
        score = len(words & terms(" ".join(span)))
        if score:
            lexical.append((node_id, score))
        if node.name.casefold() == query.casefold():
            exact.append(node_id)
    lexical.sort(key=lambda pair: (-pair[1], pair[0]))
    scores = {}
    for weight, channel in ((1.5, exact[:20]), (1.0, [key for key, _ in lexical[:20]])):
        for rank, key in enumerate(channel, 1):
            scores[key] = scores.get(key, 0) + weight / (60 + rank)
    return sorted(scores, key=lambda key: (-scores[key], key))


def main():
    import json

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--expand", action="store_true")
    args = parser.parse_args()
    questions = json.loads(
        (FIXTURES.parents[1] / "retrieval/questions.json").read_text()
    )
    if args.expand:
        from app.services.graph_retrieval import DIRECT_LIMIT, graph_neighbors

    for name, cases in questions.items():
        entries, _ = load_project(FIXTURES / name)
        paths = [entry.path for entry in entries]
        graph = build_from_facts(uuid4(), entries, paths)
        sources = {
            path: (FIXTURES / name / path).read_text().splitlines() for path in paths
        }
        recalls = {5: [], 8: []}
        latencies = []
        empty = 0
        for query, expected in cases:
            begin = perf_counter_ns()
            ids = seed_ids(graph, sources, query)
            if args.expand:
                added = graph_neighbors(graph, ids)
                ids = (
                    ids[:DIRECT_LIMIT]
                    + [
                        node.id
                        for node, _, _ in added
                        if node.id not in ids[:DIRECT_LIMIT]
                    ]
                    + ids[DIRECT_LIMIT:]
                )
                ids = list(dict.fromkeys(ids))
            latencies.append((perf_counter_ns() - begin) / 1_000_000)
            if expected:
                for k, results in recalls.items():
                    found = {graph.nodes[key].name for key in ids[:k]}
                    results.append(len(set(expected) & found) / len(expected))
            else:
                empty += not ids
        print(
            f"{name}: R@5={mean(recalls[5]):.3f} R@8={mean(recalls[8]):.3f} "
            f"median={median(latencies):.3f} ms empty={empty}/2"
        )


if __name__ == "__main__":
    main()
