# ruff: noqa: E501
"""The repository knowledge graph read model (ADR 0013): typed nodes and edges, queries and results.

Every node and edge carries the evidence it came from. Every query runs under a budget and says when
it stopped early (``truncated`` with a reason) instead of failing.
"""

from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field

from app.domain.scope import Contract
from app.domain.source_ranges import SourceRangeV1

KgNodeKind = Literal[
    "repository",
    "package",
    "module",
    "class",
    "interface",
    "struct",
    "enum",
    "trait",
    "function",
    "method",
    "route",
    "data_model",
    "config_key",
    "test",
    "external",
    "entrypoint",
    "feature",
]
KgEdgeKind = Literal[
    "contains",
    "imports",
    "calls",
    "inherits",
    "implements",
    "references",
    "handles",
    "reads_model",
    "writes_model",
    "configures",
    "tests",
    "depends_on",
    "enters",
    "part_of",
]
KgResolution = Literal["resolved", "ambiguous", "external", "unresolved"]
KgBasis = Literal["observed", "derived", "inferred"]
JsonScalar = str | int | float | bool | None

#: Kinds that name something declared in a source file (the others are sites or grouping nodes).
DECLARATION_KINDS = frozenset(
    {"module", "class", "interface", "struct", "enum", "trait", "function", "method"}
)


class KgEvidenceV1(Contract):
    """Where a node or edge comes from: a file range, and the stored evidence record when there is one."""

    path: str | None = Field(default=None, max_length=1024)
    file_id: UUID | None = None
    range: SourceRangeV1 | None = None
    evidence_id: UUID | None = None


class KgNodeV1(Contract):
    id: str = Field(min_length=1, max_length=4096)
    kind: KgNodeKind
    name: str = Field(max_length=2048)
    qualified_name: str = Field(max_length=2048)
    file_path: str | None = Field(default=None, max_length=1024)
    range: SourceRangeV1 | None = None
    language: str | None = Field(default=None, max_length=64)
    properties: dict[str, JsonScalar] = Field(default_factory=dict)
    evidence: KgEvidenceV1
    #: Set by the workspace overlay when the file changed after this run.
    stale: bool = False


class KgEdgeV1(Contract):
    source: str = Field(min_length=1, max_length=4096)
    target: str = Field(min_length=1, max_length=4096)
    kind: KgEdgeKind
    resolution: KgResolution
    basis: KgBasis
    evidence: KgEvidenceV1
    properties: dict[str, JsonScalar] = Field(default_factory=dict)


class KgBudgetV1(Contract):
    max_nodes: int = Field(default=200, ge=1, le=2000)
    max_edges: int = Field(default=400, ge=1, le=4000)
    max_depth: int = Field(default=3, ge=1, le=8)
    max_visited: int = Field(default=2000, ge=1, le=20000)
    wall_ms: int = Field(default=1500, ge=10, le=10000)


class KgBudgetUsedV1(Contract):
    nodes: int = Field(ge=0)
    edges: int = Field(ge=0)
    visited: int = Field(ge=0)
    elapsed_ms: int = Field(ge=0)


class KgGroupV1(Contract):
    """A counted group in a result (impact by module, overview by package or language)."""

    key: str = Field(max_length=1024)
    count: int = Field(ge=0)
    ids: list[str] = Field(default_factory=list, max_length=50)


class KgResultV1(Contract):
    operation: str
    run_id: UUID
    #: Where the graph came from: the structural analysis (code property graph) or the per-file facts.
    source: Literal["structural", "facts"] = "structural"
    nodes: list[KgNodeV1] = Field(default_factory=list)
    edges: list[KgEdgeV1] = Field(default_factory=list)
    groups: list[KgGroupV1] = Field(default_factory=list)
    #: Text a caller can use as it is (the repository map).
    rendered: str | None = None
    summary: dict[str, JsonScalar] = Field(default_factory=dict)
    truncated: bool = False
    truncation_reason: Literal["nodes", "edges", "depth", "visited", "time", "limit"] | None = None
    budget_used: KgBudgetUsedV1


class KgSearchQueryV1(Contract):
    op: Literal["search"] = "search"
    text: str = Field(min_length=1, max_length=256)
    kinds: list[KgNodeKind] = Field(default_factory=list, max_length=20)
    limit: int = Field(default=20, ge=1, le=50)


class KgSymbolQueryV1(Contract):
    op: Literal["symbol"] = "symbol"
    id: str = Field(min_length=1, max_length=4096)


class KgNeighborsQueryV1(Contract):
    op: Literal["neighbors"] = "neighbors"
    id: str = Field(min_length=1, max_length=4096)
    edge_kinds: list[KgEdgeKind] = Field(default_factory=list, max_length=14)
    direction: Literal["out", "in", "both"] = "both"
    depth: int = Field(default=1, ge=1, le=3)


class KgPathQueryV1(Contract):
    op: Literal["path"] = "path"
    source: str = Field(min_length=1, max_length=4096)
    target: str = Field(min_length=1, max_length=4096)
    edge_kinds: list[KgEdgeKind] = Field(default_factory=list, max_length=14)


class KgImpactQueryV1(Contract):
    op: Literal["impact"] = "impact"
    id: str = Field(min_length=1, max_length=4096)


class KgOverviewQueryV1(Contract):
    op: Literal["overview"] = "overview"


class KgRepoMapQueryV1(Contract):
    """A ranked outline of the repository that fits a token budget, tilted toward what the task is about."""

    op: Literal["repo_map"] = "repo_map"
    budget_tokens: int = Field(default=2000, ge=200, le=8000)
    focus_paths: list[str] = Field(default_factory=list, max_length=20)
    focus_symbols: list[str] = Field(default_factory=list, max_length=20)
    focus_text: str | None = Field(default=None, max_length=200)


class KgFeatureQueryV1(Contract):
    """A feature's members, entrypoints and external dependencies; with no id, the list of features."""

    op: Literal["feature"] = "feature"
    id: str | None = Field(default=None, max_length=4096)


class KgEntrypointsQueryV1(Contract):
    op: Literal["entrypoints"] = "entrypoints"
    kinds: list[str] = Field(default_factory=list, max_length=10)


class KgOutlineQueryV1(Contract):
    op: Literal["file_outline"] = "file_outline"
    path: str = Field(min_length=1, max_length=1024)


KgQueryV1 = Annotated[
    KgSearchQueryV1
    | KgSymbolQueryV1
    | KgNeighborsQueryV1
    | KgPathQueryV1
    | KgImpactQueryV1
    | KgOverviewQueryV1
    | KgFeatureQueryV1
    | KgRepoMapQueryV1
    | KgEntrypointsQueryV1
    | KgOutlineQueryV1,
    Field(discriminator="op"),
]
