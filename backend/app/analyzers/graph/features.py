# ruff: noqa: E501
"""Group entrypoints into features and say which declarations belong to which (ADR 0013).

Entrypoints that share a group (a route prefix, a command, a page section) seed one feature. A feature's members are the
declarations its seeds reach by calls, within a depth; a declaration reached from more than a third of the features is
shared infrastructure and goes to a ``platform`` pseudo-feature instead of being claimed by all of them; otherwise a
declaration belongs to the feature that reaches it in the fewest hops. Names come from the group, never from a model.
"""

import re
from collections import deque
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass

DEPTH = 6
PLATFORM_SHARE = 0.3
MIN_GROUPS_FOR_PLATFORM = 3
PLATFORM = "platform"


@dataclass(frozen=True)
class Feature:
    slug: str
    #: Group names that seeded it (a slug can merge several spellings).
    groups: tuple[str, ...]
    #: Member node id -> hops from the nearest seed (0 for a seed).
    members: Mapping[str, int]
    platform: bool = False


def slugify(group: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", group.lower()).strip("-") or "root"


def derive_features(
    seeds: Mapping[str, list[str]],
    successors: Callable[[str], Iterable[str]],
    *,
    depth: int = DEPTH,
) -> list[Feature]:
    """``seeds`` maps a group name to the declarations its entrypoints enter; ``successors`` follows calls."""
    merged: dict[str, list[str]] = {}
    spellings: dict[str, set[str]] = {}
    for group, nodes in seeds.items():
        slug = slugify(group)
        merged.setdefault(slug, []).extend(nodes)
        spellings.setdefault(slug, set()).add(group)
    reach: dict[str, dict[str, int]] = {}
    for slug, nodes in merged.items():
        seen: dict[str, int] = dict.fromkeys(nodes, 0)
        queue = deque(nodes)
        while queue:
            current = queue.popleft()
            if seen[current] >= depth:
                continue
            for nxt in successors(current):
                if nxt not in seen:
                    seen[nxt] = seen[current] + 1
                    queue.append(nxt)
        reach[slug] = seen
    reached_by: dict[str, int] = {}
    for seen in reach.values():
        for node in seen:
            reached_by[node] = reached_by.get(node, 0) + 1
    groups = len(reach)
    shared = (
        {n for n, c in reached_by.items() if c >= 2 and c / groups > PLATFORM_SHARE}
        if groups >= MIN_GROUPS_FOR_PLATFORM
        else set()
    )
    own_seeds = {n for nodes in merged.values() for n in nodes}
    owner: dict[str, tuple[int, str]] = {}
    for slug in sorted(reach):
        for node, hops in reach[slug].items():
            if node in shared and node not in own_seeds:
                continue
            best = owner.get(node)
            if best is None or (hops, slug) < best:
                owner[node] = (hops, slug)
    members: dict[str, dict[str, int]] = {slug: {} for slug in reach}
    for node, (hops, slug) in owner.items():
        members[slug][node] = hops
    features = [
        Feature(slug, tuple(sorted(spellings[slug])), dict(sorted(members[slug].items())))
        for slug in sorted(reach)
    ]
    platform = dict.fromkeys(sorted(shared - own_seeds), 1)
    if platform:
        features.append(Feature(PLATFORM, (PLATFORM,), platform, platform=True))
    return features
