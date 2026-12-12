"""Python port of ts/lib/graph.ts — the module/edge/vertex connectivity graph.

Everything outside the app addresses LEDs in module/edge terms. This graph maps
between tiles, edges, ends and vertices so higher-level (hex) authoring can be
translated down to module edges.

Every tile, edge, end and vertex is made once, when the Graph is, and handed
out from then on: a ref is never built twice, so two refs to the same place are
the same object. TILE holds the tiles; a tile owns its edges and vertices, and
an edge owns its two ends. Equality and hashing are by identity - the dataclasses are
eq=False, so they keep object's. The links between them -
an end's other end and vertex, an edge's ends and vertices, a vertex's ends -
are worked out up front, so walking the lattice reads attributes rather than
building anything.
"""

from __future__ import annotations

import math
from collections.abc import Generator, Iterable
from dataclasses import dataclass, field
from enum import StrEnum
from random import getrandbits
from typing import ClassVar, Dict, Tuple


def _rand() -> int:
    return getrandbits(32)


class EdgeClass(StrEnum):
    A = "A"
    B = "B"
    C = "C"
    D = "D"
    E = "E"
    F = "F"


class VertexClass(StrEnum):
    ABF = "ABF"
    ABC = "ABC"
    CDE = "CDE"
    DEF = "DEF"


@dataclass(slots=True, eq=False)
class TileRef:
    """A tile. It owns its edges and vertices, keyed by class."""

    graph: Graph = field(repr=False)
    x: int
    y: int
    edges: Dict[EdgeClass, EdgeRef] = field(init=False, repr=False)
    vertices: Dict[VertexClass, VertexRef] = field(init=False, repr=False)
    # A random number, fixed for this tile for the life of the graph.
    rand: int = field(init=False, repr=False, default_factory=_rand)

    WIDTH: ClassVar[float] = 1.0
    HEIGHT: ClassVar[float] = 1.732

    RADIUS: ClassVar[float] = 0.577

    # Location of the main hex center within a tile.
    ORIGIN_OFFSET_X: ClassVar[float] = 0.5
    ORIGIN_OFFSET_Y: ClassVar[float] = 2 * RADIUS

    @staticmethod
    def from_physical(graph: Graph, x: float, y: float) -> "TileRef":
        """Inverse of physical(). Note the box it floors into is measured from
        the hex center, not the tile corner, so only exact centers round-trip."""
        return graph.TILE[
            math.floor((x - TileRef.ORIGIN_OFFSET_X) / TileRef.WIDTH),
            math.floor((y - TileRef.ORIGIN_OFFSET_Y) / TileRef.HEIGHT),
        ]

    def edge(self, c: EdgeClass) -> "EdgeRef":
        return self.edges[c]

    def vertex(self, v: VertexClass) -> "VertexRef":
        return self.vertices[v]

    def top_end(self, c: EdgeClass) -> "EndRef":
        return self.edges[c].top

    def bottom_end(self, c: EdgeClass) -> "EndRef":
        return self.edges[c].bottom

    def physical(self) -> Tuple[float, float]:
        """Physical position of this tile's main hex center."""
        # A tile's origin is its main hex center, at (0.5, 0.577) within a tile
        # that is 1 wide and 1.732 high.
        return (
            self.x * TileRef.WIDTH + TileRef.ORIGIN_OFFSET_X,
            self.y * TileRef.HEIGHT + TileRef.ORIGIN_OFFSET_Y,
        )


@dataclass(slots=True, eq=False)
class VertexRef:
    tile: TileRef
    vertex_class: VertexClass
    _ends_cw: Tuple[EndRef, EndRef, EndRef] = field(init=False)
    # A random number, fixed for this vertex for the life of the graph.
    rand: int = field(init=False, repr=False, default_factory=_rand)

    def __repr__(self) -> str:
        return f"VertexRef({self.tile.x}, {self.tile.y}, {self.vertex_class})"

    @property
    def graph(self) -> Graph:
        return self.tile.graph

    def ends_cw(self) -> Tuple["EndRef", "EndRef", "EndRef"]:
        """Clockwise ends around the vertex; index 0 is always the vertical."""
        return self._ends_cw

    def physical(self) -> Tuple[float, float]:
        """Physical position of this vertex."""
        cx, cy = self.tile.physical()  # center of the main hex
        ox, oy = TILE_VERTEX_OFFSETS[self.vertex_class]  # offset from center
        return (cx + ox, cy + oy)


@dataclass(slots=True, eq=False)
class EdgeRef:
    """An edge. It owns its two ends."""

    tile: TileRef
    edge_class: EdgeClass
    top: EndRef = field(init=False)
    bottom: EndRef = field(init=False)
    _pair: EdgeVertexPair = field(init=False)
    # A random number, fixed for this edge for the life of the graph.
    rand: int = field(init=False, repr=False, default_factory=_rand)

    def __repr__(self) -> str:
        return f"EdgeRef({self.tile.x}, {self.tile.y}, {self.edge_class})"

    @property
    def graph(self) -> Graph:
        return self.tile.graph

    def ends(self) -> Tuple["EndRef", "EndRef"]:
        return (self.top, self.bottom)

    def vertex_pair(self) -> "EdgeVertexPair":
        return self._pair


@dataclass(frozen=True)
class FilamentRef:
    tile: TileRef
    idx: int
    first_end: EndRef


@dataclass(slots=True, eq=False)
class EndRef:
    """One end of an edge - an edge with a direction."""

    edge: EdgeRef
    _lr: Tuple[EndRef, EndRef] = field(init=False)
    # Where this end's value sits in a field's buffer.
    index: int = field(init=False, repr=False)
    # A random number, fixed for this end for the life of the graph.
    rand: int = field(init=False, repr=False, default_factory=_rand)

    def __repr__(self) -> str:
        e = self.edge
        return f"EndRef({e.tile.x}, {e.tile.y}, {e.edge_class}, {'top' if self.top else 'bottom'})"

    @property
    def graph(self) -> Graph:
        return self.edge.tile.graph

    @property
    def tile(self) -> TileRef:
        return self.edge.tile

    @property
    def edge_class(self) -> EdgeClass:
        return self.edge.edge_class

    @property
    def top(self) -> bool:
        return self.edge.top is self

    def other(self) -> "EndRef":
        edge = self.edge
        return edge.bottom if edge.top is self else edge.top

    def vertex(self) -> VertexRef:
        pair = self.edge._pair
        return pair.top if self.edge.top is self else pair.bottom

    def lr(self) -> Tuple["EndRef", "EndRef"]:
        return self._lr

    def rotate(self, steps: int) -> EndRef:
        steps = steps % 3
        if steps == 0:
            return self
        else:
            return self._lr[steps - 1]

    def physical_to_next(self) -> Tuple[float, float]:
        """Vector pointing from this end to the opposite end of the edge."""
        fx, fy = self.vertex().physical()
        tx, ty = self.other().vertex().physical()
        return (tx - fx, ty - fy)

    def path(self, seq: Iterable[str]) -> Generator[EndRef, None, None]:
        # Starting at an end, navigate according to seq
        # Yields the first end of each edge visited
        # Empty 'seq' just gives a line
        current = self
        yield current
        for c in seq:
            current = current.other()
            lr = current._lr
            match c:
                case "L":
                    current = lr[0]
                case "R":
                    current = lr[1]

            yield current

    def hex_ends(self) -> list[EndRef]:
        left = self._lr[0]
        return list(left.path("R" * 5))

    def filament(self, idx: int) -> FilamentRef:
        return FilamentRef(self.edge.tile, idx, first_end=self)


@dataclass(frozen=True)
class EdgeVertexPair:
    top: VertexRef
    bottom: VertexRef


# Vertex offsets from the main hex center. On a pointy-top hex the horizontal
# offset is RADIUS*sqrt(3)/2, which is half a tile width - not RADIUS itself.
TILE_VERTEX_OFFSETS: Dict[VertexClass, Tuple[float, float]] = {
    VertexClass.ABC: (-TileRef.WIDTH / 2, TileRef.RADIUS / 2),
    VertexClass.ABF: (0.0, TileRef.RADIUS),
    VertexClass.CDE: (-TileRef.WIDTH / 2, -TileRef.RADIUS / 2),
    VertexClass.DEF: (0.0, -TileRef.RADIUS),
}

# The three ends meeting at each class of vertex, as (dx, dy, edge class, top)
# from the vertex's tile: the vertical, then the left and the right.
_VERTEX_ENDS: Dict[VertexClass, Tuple[tuple, tuple, tuple]] = {
    VertexClass.ABC: ((0, 0, EdgeClass.C, True), (-1, 0, EdgeClass.B, False), (0, 0, EdgeClass.A, False)),
    VertexClass.ABF: ((0, 1, EdgeClass.F, False), (0, 0, EdgeClass.A, True), (0, 0, EdgeClass.B, True)),
    VertexClass.CDE: ((0, 0, EdgeClass.C, False), (-1, 0, EdgeClass.E, True), (0, 0, EdgeClass.D, True)),
    VertexClass.DEF: ((0, 0, EdgeClass.F, True), (0, 0, EdgeClass.D, False), (0, 0, EdgeClass.E, False)),
}

# The vertices at each class of edge's top and bottom ends, as (dx, dy, vertex
# class) from the edge's tile.
_EDGE_VERTICES: Dict[EdgeClass, Tuple[tuple, tuple]] = {
    EdgeClass.A: ((0, 0, VertexClass.ABF), (0, 0, VertexClass.ABC)),
    EdgeClass.B: ((0, 0, VertexClass.ABF), (1, 0, VertexClass.ABC)),
    EdgeClass.C: ((0, 0, VertexClass.ABC), (0, 0, VertexClass.CDE)),
    EdgeClass.D: ((0, 0, VertexClass.CDE), (0, 0, VertexClass.DEF)),
    EdgeClass.E: ((1, 0, VertexClass.CDE), (0, 0, VertexClass.DEF)),
    EdgeClass.F: ((0, 0, VertexClass.DEF), (0, -1, VertexClass.ABF)),
}

# Working with the hex grid:


@dataclass(frozen=True)
class HexRef:
    # A precise hexagon is defined by a base vertex and an orientation - aka an end:
    base: EndRef

    def ends(self) -> Iterable[EndRef]:
        return self.base.path("R" * 5)

    def rotate(self, steps: int) -> HexRef:
        # Rotate the hexagon clockwise some number of steps
        steps = steps % 6
        *_, last = self.base.path("R" * steps)
        return HexRef(base=last)


class HexGrid:
    def __init__(self, graph: Graph):
        self.graph = graph

    def __getitem__(self, key: tuple[int, int]) -> HexRef:
        x, y = key
        if y % 2 == 0:
            vertex = self.graph.TILE[x, y // 2].vertices[VertexClass.DEF]
        else:
            vertex = self.graph.TILE[x + 1, y // 2].vertices[VertexClass.ABC]

        below = vertex.ends_cw()[0]  # top of the vertical below the vertex
        return HexRef(base=below.lr()[0])

    def neighbors(self, x: int, y: int) -> list[tuple[int, int]]:
        w = self.graph.width
        s = 1 if y % 2 else -1
        deltas = [(-1, 0), (1, 0), (0, 1), (s, 1), (0, -1), (s, -1)]
        return [((x + dx) % w, y + dy) for dx, dy in deltas]

    def is_adjacent(self, a: tuple[int, int], b: tuple[int, int]) -> bool:
        return b in self.neighbors(*a)


class TileGrid:
    """Every tile, indexed by x and y, wrapping both ways."""

    def __init__(self, graph: Graph):
        self.graph = graph
        self._tiles = [[TileRef(graph, x, y) for y in range(graph.height)]
                       for x in range(graph.width)]

    def __getitem__(self, key: tuple[int, int]) -> TileRef:
        return self._tiles[key[0] % self.graph.width][key[1] % self.graph.height]


class VertexGrid:
    def __init__(self, graph: Graph):
        self.graph = graph

    def __getitem__(self, key: tuple[int, int]) -> VertexRef:
        x, y = key
        vertices = self.graph.TILE[x, y // 4].vertices
        # 4 rows per tile
        match (y % 4):
            case 0:
                return vertices[VertexClass.DEF]
            case 1:
                return vertices[VertexClass.CDE]
            case 2:
                return vertices[VertexClass.ABC]
            case _:
                return vertices[VertexClass.ABF]


class Graph:
    width: int
    height: int

    def __init__(self, width: int, height: int):
        self.width = width
        self.height = height
        self.TILE = TileGrid(self)
        self.VERTEX = VertexGrid(self)
        self.HEX = HexGrid(self)

        # Every ref, made once.
        for tile in self.tiles():
            tile.edges = {}
            for c in EdgeClass:
                edge = EdgeRef(tile, c)
                edge.top = EndRef(edge)
                edge.bottom = EndRef(edge)
                tile.edges[c] = edge

            tile.vertices = {v: VertexRef(tile, v) for v in VertexClass}

        # The links: each edge's vertices, each end's other end and its
        # vertex, each vertex's ends clockwise, and each end's neighbours to
        # the left and right round its vertex.
        for edge in self.edges():
            x, y = edge.tile.x, edge.tile.y
            (tdx, tdy, tv), (bdx, bdy, bv) = _EDGE_VERTICES[edge.edge_class]
            edge._pair = EdgeVertexPair(self.TILE[x + tdx, y + tdy].vertices[tv],
                                        self.TILE[x + bdx, y + bdy].vertices[bv])

        for vertex in self.vertexes():
            x, y = vertex.tile.x, vertex.tile.y
            v, l, r = (self.TILE[x + dx, y + dy].top_end(c) if top else self.TILE[x + dx, y + dy].bottom_end(c)
                       for dx, dy, c, top in _VERTEX_ENDS[vertex.vertex_class])
            points_up = not v.top
            vertex._ends_cw = (v, r, l) if points_up else (v, l, r)

        self.end_count = 0
        for end in self.ends():
            end.index = self.end_count
            self.end_count += 1

        for end in self.ends():
            cw = end.vertex()._ends_cw
            if cw[0].edge_class == end.edge_class:
                end._lr = (cw[1], cw[2])
            elif cw[1].edge_class == end.edge_class:
                end._lr = (cw[2], cw[0])
            else:
                end._lr = (cw[0], cw[1])

    # -- going over all of them ---------------------------------------------

    def tiles(self) -> Generator[TileRef, None, None]:
        for col in self.TILE._tiles:
            yield from col

    def edges(self) -> Generator[EdgeRef, None, None]:
        for tile in self.tiles():
            yield from tile.edges.values()

    def ends(self) -> Generator[EndRef, None, None]:
        for edge in self.edges():
            yield from edge.ends()

    def vertexes(self) -> Generator[VertexRef, None, None]:
        for tile in self.tiles():
            yield from tile.vertices.values()
