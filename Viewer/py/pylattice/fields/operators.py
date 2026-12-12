from collections.abc import Callable
from enum import StrEnum, auto

import numpy as np

from pylattice.examples.midi import (
    CCMeta,
    CustomChoice,
    FloatRange,
    GradientChoice,
    MIDIFor,
)
from pylattice.examples.tempo import ZERO, Event, EventLatch, periodic, sweep
from pylattice.fields.gradients import GradientDef
from pylattice.fields.mask import lines
from pylattice.fields.types import ScalarField
from pylattice.graph import EdgeClass, EndRef, Graph


class Arity(StrEnum):
    """How many arguments an operator is written with.

    For showing one, not for checking one: nothing enforces it, and `get` is
    handed however many the expression names. It is here so a UI can lay the
    operands out and say what an operator wants, rather than inferring it from
    however many a saved expression happens to have.
    """

    UNARY = auto()
    BINARY = auto()
    NARY = auto()


class Operator:
    """
    Long-lived thingy
    """

    # Presentation only - see Arity. `nary` is what an operator that has not
    # said is, rather than a guess at what it meant: `get` takes however many
    # it is given, so that is the truthful answer until one says otherwise.
    #
    # Usually set on the class, since what an operator is written with is a
    # property of the operator. An operator built round something else - Math,
    # round a callable - sets it per instance instead, because that is where
    # the number lives, so it is read off the object rather than its class.
    arity: Arity = Arity.NARY

    def get(self, now: Event, end: EndRef, *args: ScalarField) -> float: ...

    def compute_all(self, now: Event, graph: Graph, out: np.ndarray, *args: ScalarField):
        """Fill `out` by getting each end in turn."""
        get = self.get
        for end in graph.ends():
            out[end.index] = get(now, end, *args)






class ProbZap(Operator):
    """A zap per end, at the likelihood its argument reads there.

    Every end rolls its own chance a few times a second, and when one comes up
    it sweeps from 1 down to 0 over the length on the knob. Dark the rest of
    the time - before anything has fired and once a sweep has run out - so
    what comes out is mostly nothing with the odd flash, as often as the field
    asks for.

    The same pieces the ProbZaps effect fires its edges with, read as a value
    instead of drawn: a latch per end, rolled with `maybe`, swept with
    `sweep`. Unary for the same reason the effect keeps its length on a knob
    rather than in a slot - the argument says how often, and how long a flash
    lasts shapes it rather than driving it.

    One object per operator, so two slots both naming this share its latches
    and flash together. That is what makes a zap's hue and its brightness the
    same zap, the way the effect's saturation and value envelopes are.
    """

    arity = Arity.UNARY

    SHORTEST = 60       # ms a zap takes to fade at CC 0, as the effect has it
    LONGEST = 1500      # ms at CC 127
    LENGTH = FloatRange(SHORTEST, LONGEST, "ms", geometric=True)

    # How often an end rolls its chance, in ms, jittered per end rather than
    # one rate for all of them. On a single period every end rolls on the same
    # tick, and one likelihood across the lattice would flash the whole thing
    # at once instead of scattering.
    SOONEST = 10
    SPREAD = 30

    def __init__(self, graph: Graph, midi: MIDIFor, length: int):
        self._length = midi.cc(length, "length", meta=self.LENGTH)

        # end -> its latch, how often it rolls, and what it salts the roll
        # with. Built from the graph up front, and the period and salt worked
        # out once: both come off the end, and a get happens per end per frame.
        self._ends = {
            end: (EventLatch(), self.SOONEST + end.__hash__() % self.SPREAD,
                  end.__hash__())
            for end in graph.ends()
        }

    def get(self, now: Event, end: EndRef, *args: ScalarField) -> float:
        latch, period, salt = self._ends[end]
        trigger = latch.maybe(now, salt, period, args[0].computed(now, end.graph)[end.index])

        # 1 the moment it fires, 0 by the end of the length, and 0 while
        # nothing has - the shape of the effect's own value envelope.
        return sweep(now, trigger, self.LENGTH.at(self._length().data), 1, 0, 0)


class Cycle(Operator):
    """One argument after another, on the clock instead of on a knob.

    Select with the picking automated: each argument has its turn for as long
    as the rate says, and the turn after the last argument's is the first
    argument's again. Only the one showing is evaluated, so the others cost
    nothing while they wait.

    The knob sets how long a *step* lasts, not how long a lap does. A fifth
    argument then simply appends, where a lap-length knob would have to speed
    the other four up to keep the lap the same - and the rate on the desk
    would stop meaning what it meant.
    """

    arity = Arity.NARY

    # A rate, so the period it names runs the other way: slow at the bottom of
    # the knob, fast at the top, as LFOField's does.
    RATE = FloatRange(2000, 60, "ms", geometric=True)

    def __init__(self, midi: MIDIFor, rate: int):
        self._rate = midi.cc(rate, "rate", meta=self.RATE)

    def get(self, now: Event, end: EndRef, *args: ScalarField) -> float:
        # Whose turn it is comes off the clock, not off any state of its own:
        # every end is on the same argument at the same moment, and nothing
        # drifts if a frame is missed.
        step = periodic(now, int(self.RATE.at(self._rate().data)))

        return args[step.data % len(args)].computed(now, end.graph)[end.index]


class Randomize(Operator):
    """One argument at random, re-picked whenever a pad is hit.

    Select with the choosing handed to a pad: a press picks afresh and that
    one holds until the next press. Only the chosen argument is evaluated, so
    the rest cost nothing while they are not up.

    Which one comes out of the press event itself, the way NoteRandomField's
    numbers do, so there is nothing to store: the same press always picks the
    same argument, and every end agrees on it without being told. Seeded at
    time zero, so before anything is played it is sitting on one argument
    rather than on none.
    """

    arity = Arity.NARY

    def __init__(self, midi: MIDIFor, note: int):
        self._note = midi.note(note)

    def get(self, now: Event, end: EndRef, *args: ScalarField) -> float:
        pressed = self._note()
        press = ZERO if pressed is None else pressed[0]

        # A release picks nothing: the choice is made on the way down and held.
        return args[press.rand() % len(args)].computed(now, end.graph)[end.index]


class Select(Operator):
    """
    Long lived thing that can also be called with arguments.
    Passing fields to fields is now possible :O
    """

    # One of however many it is offered, so there is no number to state.
    arity = Arity.NARY

    def __init__(self, midi: MIDIFor, select: int):
        self._select_cc = midi.cc(select, "select", CustomChoice({i:str(i) for i in range(10)}))

    def get(self, now: Event, end: EndRef, *args: ScalarField) -> float:
        # Stuff to look up a given gradient in the currently selected patch

        sel = self._select_cc().data
        try:
            f = args[sel]
            assert isinstance(f, ScalarField)
            return f.computed(now, end.graph)[end.index]
        except:
            # Probably missing the requested arg
            return 0
        
class GradientChooser(Operator):
    """The hue or the saturation of a gradient, at wherever its argument says.

    A knob picks which gradient, by index (see `fields/gradients.py`), and
    the argument says where along it to be: `gradient_1_h(wipe1)` is the hue
    of whatever gradient knob 1 is on, at the place wipe1 reads. Hue and
    saturation are separate operators so a slot can take either alone, or
    mix one with something else; the two that share a knob are named after it
    (`gradient_1_h`, `gradient_1_s`), which is why they share an owner on the
    desk - see docs/CONTROLS.md.

    Looks the gradient up on every call - `lookup` is handed the knob's value
    and says what is there - so a preset's own gradients are the ones heard once
    it is playing. With no gradient at all
    at the knob's value it reads 0, which is dark, not a crash.
    """

    # The one field it reads the gradient at.
    arity = Arity.UNARY

    def __init__(
        self,
        hue: bool,
        midi: MIDIFor,
        select: int,
        lookup: Callable[[int], GradientDef | None],
    ):
        self._hue = hue
        self._lookup = lookup
        self._select_cc = midi.cc(select, "select", GradientChoice())

    def get(self, now: Event, end: EndRef, *args: ScalarField) -> float:
        gradient = self._lookup(self._select_cc().data)

        if gradient is None:
            return 0.0

        hue, sat = gradient.at(args[0].computed(now, end.graph)[end.index])

        return hue if self._hue else sat


def _exists(end: EndRef) -> bool:
    """Whether an end is on the lattice: F edges on the bottom row are not."""
    return not (end.tile.y == 0 and end.edge_class == EdgeClass.F)


class AvgVerts(Operator):
    """Its argument averaged over the ends that meet at this end's vertex."""

    arity = Arity.UNARY

    def __init__(self, graph: Graph):
        self._groups = {
            end: tuple(e for e in end.vertex().ends_cw() if _exists(e))
            for end in graph.ends()
        }

    def get(self, now: Event, end: EndRef, *args: ScalarField) -> float:
        buffer = args[0].computed(now, end.graph)
        group = self._groups[end]
        return sum(buffer[e.index] for e in group) / len(group)


class AvgEdges(Operator):
    """Its argument averaged over both ends of this end's edge."""

    arity = Arity.UNARY

    def get(self, now: Event, end: EndRef, *args: ScalarField) -> float:
        buffer = args[0].computed(now, end.graph)
        return (buffer[end.index] + buffer[end.other().index]) / 2


class LineAvg(Operator):
    """Its argument averaged along the `family` line through this end's vertex.

    Each line's average is worked out once per frame per argument, and every
    end on that line reads it from there.
    """

    arity = Arity.UNARY

    def __init__(self, graph: Graph, family: frozenset[EdgeClass]):
        self._lines = [[e for end in line for e in (end, end.other())]
                       for line in lines(graph, family)]

        line_at = {e.vertex(): i for i, line in enumerate(self._lines) for e in line}
        self._line_of = {end: line_at[end.vertex()] for end in graph.ends()}

        self._now: Event | None = None
        self._averages: dict[ScalarField, list[float]] = {}

    def get(self, now: Event, end: EndRef, *args: ScalarField) -> float:
        if now is not self._now:
            self._now = now
            self._averages = {}

        field = args[0]
        averages = self._averages.get(field)

        if averages is None:
            buffer = field.computed(now, end.graph)
            averages = [sum(buffer[e.index] for e in line) / len(line)
                        for line in self._lines]
            self._averages[field] = averages

        return averages[self._line_of[end]]


class OperatorField(ScalarField):
    """One node of an expression: an operator, and the fields it reads.

    The operator is long-lived and shared between every node that names it;
    this is what holds the arguments. They go in unevaluated, so an operator
    that only wants some of them - Select reads the one it picked - does not
    pay for the rest.
    """

    def __init__(self, op: Operator, mod: bool, *args: ScalarField):
        self._op = op
        self._mod = mod
        self._args = args

    def compute_all(self, now: Event, graph: Graph, out: np.ndarray):
        self._op.compute_all(now, graph, out, *self._args)
        if self._mod:
            np.mod(out, 1, out=out)
        else:
            np.clip(out, 0, 1, out=out)

    def __repr__(self) -> str:
        return (f"{type(self._op).__name__}"
                f"({', '.join(repr(arg) for arg in self._args)})")
