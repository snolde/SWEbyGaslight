"""Deterministic synthesis and reproduction for the four-cup experiment."""

import hashlib
import json
import subprocess
import sys
from collections import deque
from itertools import product
from pathlib import Path
from time import perf_counter_ns


ROOT = 16  # Continuing sets occupy the integers 0 through 15.
MAX_DEPTH = 5
WRAPPER = """def solve(move):
    for turn, (mask, values) in enumerate(OPERATIONS, 1):
        def replace(selected, observed):
            low = selected & -selected
            high = selected ^ low
            index = (1 if observed & low else 0) + (2 if observed & high else 0)
            return values[index]

        outcome = move(mask, replace)
        if type(outcome) is not int or outcome not in (0, turn):
            raise RuntimeError("invalid move outcome")
        if outcome == turn:
            return outcome
    raise RuntimeError("operation sequence exhausted")
"""


def build_catalog():
    representatives = []
    for state in range(16):
        rotations = (((state << r) | (state >> (4 - r))) & 15 for r in range(4))
        representatives.append(min(rotations))
    classes = sorted(set(representatives))
    if classes != [0, 1, 3, 5, 7, 15]:
        raise ValueError("unexpected physical rotation classes")
    class_of = [classes.index(rep) for rep in representatives]

    catalog = {}
    by_mask = {}
    enumerated = 0
    for mask in (3, 5):
        aligned = [value for value in range(16) if value & mask == value]
        seen = set()
        for values in product(aligned, repeat=4):
            rows = [0] * 6
            for state in range(16):
                replacement = values[aligned.index(state & mask)]
                updated = (state & ~mask) | replacement
                rows[class_of[state]] |= 1 << class_of[updated]
            relation = tuple(rows)
            seen.add(relation)
            catalog.setdefault(relation, (mask, values))
            enumerated += 1
        by_mask[mask] = seen

    sizes = (enumerated, len(by_mask[3]), len(by_mask[5]),
             len(by_mask[3] & by_mask[5]), len(catalog))
    if sizes != (512, 90, 54, 4, 140):
        raise ValueError(f"catalog invariants failed: {sizes}")
    metrics = dict(zip(("canonical_operations", "adjacent_relations",
                        "opposite_relations", "shared_relations", "relations"), sizes))
    return catalog, metrics


def successor(state, relation):
    active_rows = 0b111111 if state == ROOT else state << 1
    targets = 0
    for row, outputs in enumerate(relation):
        if active_rows & (1 << row):
            targets |= outputs
    return (targets >> 1) & 15  # Drop the two recognized winning classes.


def search(catalog):
    queue = deque([(ROOT, 0)])
    predecessor = {ROOT: None}
    applications = duplicates = deepest = expanded_depth = 0
    while queue:
        state, depth = queue.popleft()
        expanded_depth = max(expanded_depth, depth)
        for relation, operation in catalog.items():
            child = successor(state, relation)
            applications += 1
            if applications > 2240:
                raise ValueError("relation application bound exceeded")
            if child in predecessor:
                duplicates += 1
                continue
            predecessor[child] = (state, operation)
            if len(predecessor) > 17:
                raise ValueError("search state bound exceeded")
            deepest = max(deepest, depth + 1)
            if child == 0:
                path = []
                cursor = child
                while cursor != ROOT:
                    cursor, step = predecessor[cursor]
                    path.append(step)
                path.reverse()
                if len(path) != depth + 1 or not 1 <= len(path) <= MAX_DEPTH:
                    raise ValueError("invalid reconstructed depth")
                return tuple(path), {
                    "relation_applications": applications, "duplicate_states": duplicates,
                    "distinct_states": len(predecessor), "max_discovered_depth": deepest,
                    "max_expanded_depth": expanded_depth, "candidate_length": len(path),
                }
            if depth + 1 < MAX_DEPTH:
                queue.append((child, depth + 1))
    raise ValueError(f"fixed-sequence family exhausted after {applications} applications")


def emit(operations):
    return f"OPERATIONS = {operations!r}\n\n\n{WRAPPER}".encode("utf-8")


def main():
    verifier = Path(__file__).resolve().with_name("verify.py")
    authority = [sys.executable, "-I", "-B", str(verifier)]
    controls = subprocess.run([*authority, "--self-test"])
    if controls.returncode:
        return controls.returncode
    started = perf_counter_ns()
    catalog, metrics = build_catalog()
    built = perf_counter_ns()
    operations, search_metrics = search(catalog)
    reconstructed = perf_counter_ns()
    candidate = emit(operations)
    metrics.update(search_metrics, catalog_ns=built - started,
                   search_ns=reconstructed - built,
                   synthesis_ns=perf_counter_ns() - started)
    print(json.dumps({"synthesis": metrics}, sort_keys=True), flush=True)
    digest = hashlib.sha256(candidate).hexdigest()
    return subprocess.run([*authority, "--sha256", digest], input=candidate).returncode


if __name__ == "__main__":
    sys.exit(main())
