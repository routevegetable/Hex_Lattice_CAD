from enum import StrEnum, auto
import os
import re
import sys
import time
from dataclasses import dataclass, field
from typing import Callable, Literal
import mido

from pylattice.examples.tempo import Event, EventLatch


# What a control is, and the one place its range is declared: a field reads
# through it, so this is a setting rather than a label. A tagged union.

@dataclass(frozen=True)
class FloatRange:
    # Range start and end, in whatever the knob means - not its 0-127.
    start: float
    end: float
    # What the numbers are, if they are anything - "ms", or None for a bare
    # fraction.
    unit: str | None = None
    # A constant ratio per knob step rather than a constant difference, which
    # is how every period and speed here is dialled: a few ms at one end and
    # seconds at the other, usable the whole way along.
    geometric: bool = False
    kind: Literal["float_range"] = "float_range"

    def at(self, value: int) -> float:
        """What the knob means at a 0-127 position."""
        if self.geometric:
            return self.start * (self.end / self.start) ** (value / 127)

        return self.start + (self.end - self.start) * (value / 127)

@dataclass(frozen=True)
class GradientChoice:
    kind: Literal["gradient"] = "gradient"

@dataclass(frozen=True)
class CustomChoice:
    # value on the wire -> what to call it
    items: dict[int, str]
    kind: Literal["custom"] = "custom"

    def at(self, value: int) -> str:
        """What the knob means at a 0-127 position: the nearest one named.

        The same rule the UI steps between them by, so what is on screen is
        what the field is reading.
        """
        return self.items[min(self.items, key=lambda listed: abs(listed - value))]

CCMeta = FloatRange | GradientChoice | CustomChoice


@dataclass
class CCMapping:
    """A named control: where it is plugged in, and where it was declared.

    The name is the identity - `rotary.period` is that control wherever it
    lives. A patch carries only the mappings that differ from their default,
    so a preset written before a control existed still brings it up where it
    was meant to be.
    """

    midi_cc: int | None = None
    default_cc: int | None = None
    # Plumbing rather than a knob - a preset selector, say. Still watched and
    # still latched, just not something to put in front of anyone.
    hidden: bool = False

    meta: CCMeta = FloatRange(0, 127)


@dataclass
class CCState:
    """One CC number: what it last read.

    The state belongs to the knob, not to whatever is plugged into it, so a
    value is a knob position rather than a control's memory of one. What is
    listening is not here: a CCMapping already says which number its control
    is on, and watched_ccs() reads that the other way round.
    """

    event: EventLatch[int] = field(default_factory=EventLatch)

    def __post_init__(self):
        # Seeded, so a knob nobody has touched reads 0 rather than None. Its
        # `when` is 0, which nothing watching for movement counts as a move.
        self.event.latch(Event(when=0, data=0))

    @property
    def value(self) -> int:
        """Where the knob is now."""
        return self.event.read().data


@dataclass
class NoteState:
    """A note: when it went down, when it came up, how hard it is being leaned
    on, and what it is there for.

    Aftertouch lives here rather than in a map of its own - it is the same key
    being talked about, and anything watching one usually wants the other.
    """

    on: EventLatch[int] = field(default_factory=EventLatch)
    off: EventLatch[int] = field(default_factory=EventLatch)
    # Set to the velocity when the key goes down, moved by aftertouch, and
    # back to 0 when the key comes up - a pad that is not being held is not
    # being leaned on. Both kinds of release clear it, including a note-on of
    # velocity 0, which is how some boxes say the same thing.
    pressure: int = 0
    comments: list[str] = field(default_factory=list)


# Notes from elsewhere that count as one of the BSP's pads. The instrument
# only knows 36-51, so anything another box plays has to arrive as one of
# those or nothing is watching it.
#
# The Akai MPD232's pads, as heard (pad bank A, Controller mode), from the
# unit's pad 1 at the bottom left, along each row and up: 16 pads, 16 notes,
# each its own BSP pad. The top row is PA1-PA4, then PB1-PB4 and PB5-PB8
# below it, with PA5-PA8 along the bottom, so the pads the rig uses sit
# together where the hand falls. Hardcoded for now: when there is a second box
# worth naming, this becomes something it owns rather than a constant here.
AKAI_PAD_NOTES = (60, 62, 64, 65, 67, 69, 71, 72, 74, 76, 77, 79, 81, 83, 84, 86)
# The BSP pad (as a note, PB1 = 36 ... PA8 = 51) each of those is.
_AKAI_PAD_BSP = (48, 49, 50, 51, 40, 41, 42, 43, 36, 37, 38, 39, 44, 45, 46, 47)
PAD_ALIASES: dict[int, int] = dict(zip(AKAI_PAD_NOTES, _AKAI_PAD_BSP))


def port_key(name: str) -> str:
    """A port's name without ALSA's client:port numbers, which can change from
    one boot to the next: 'f_midi:f_midi 28:0' is 'f_midi:f_midi'."""
    return re.sub(r" \d+:\d+$", "", name)


class MIDI:
    RETRY_S = 1.0       # how often the input is checked for, and opened if it can be

    def __init__(self, port: Callable[[], str | None]):
        # mido reaches for python-rtmidi by default, which cannot build on
        # PyPy. portmidi talks to CoreMIDI through ctypes instead, so it needs
        # nothing compiled. An explicit MIDO_BACKEND still wins.
        if sys.implementation.name == 'pypy' and not os.environ.get('MIDO_BACKEND'):
            mido.set_backend('mido.backends.portmidi')

        # The port to listen to, by port_key, asked again at each check; None
        # for the first one listed. Until it can be opened, nothing is heard.
        self._wanted = port
        self._m: mido.ports.BaseInput | None = None
        self._checked = -self.RETRY_S
        self._notes: dict[int, NoteState] = {}

        # Note number -> the pad it counts as. Applied on the way in and on
        # registration both, so an aliased number is the same pad everywhere
        # rather than a number that quietly watches nothing.
        self._pads = dict(PAD_ALIASES)

        # CC number -> what that knob last read. The primary store: every
        # number that says anything gets one, plugged into or not, which is
        # how a knob can be seen moving before it has been mapped.
        self._cc_by_id: dict[int, CCState] = {}

        # name -> which number it is listening to. A lookup, not a store.
        self._ccs: dict[str, CCMapping] = {}

        # Called with the program number when a program change arrives, between
        # the messages either side of it.
        self.load_program: Callable[[int], None] = lambda program: None

    def _keep_open(self):
        """Close the input if it has gone or another is wanted, and open the
        wanted one if it is there - at most once a RETRY_S."""
        now = time.monotonic()
        if now - self._checked < self.RETRY_S:
            return
        self._checked = now

        wanted = self._wanted()
        names = mido.get_input_names()
        if self._m is not None:
            if self._m.name in names and (wanted is None or port_key(self._m.name) == wanted):
                return
            print(f"MIDI input {self._m.name!r} closed", flush=True)
            self._m.close()
            self._m = None

        name = next((n for n in names if wanted is None or port_key(n) == wanted), None)
        if name is None:
            return
        try:
            self._m = mido.open_input(name)
        except OSError as e:                    # gone again since it was listed
            print(f"MIDI input {name!r}: {e}", flush=True)
            return
        print(f"MIDI input {name!r} open", flush=True)

    def tick(self):
        self._keep_open()
        if self._m is None:
            return

        msg: mido.Message
        # Consume any pending MIDI messages, in the order they arrived
        while msg := self._m.poll():
            match msg.type:
                case "note_on":
                    print(msg)
                    note = self._notes.get(self.pad(msg.note))
                    if note is not None:
                        if msg.velocity == 0:
                            note.off.put(0)             # a note-off in disguise
                            note.pressure = 0           # ... so it lets go too
                        else:
                            note.off.clear()            # this press is not over
                            note.on.put(msg.velocity)
                            # How hard it was hit is where the pressure
                            # starts; polytouch takes it from there.
                            note.pressure = msg.velocity
                case "note_off":
                    note = self._notes.get(self.pad(msg.note))
                    if note is not None:
                        note.off.put(msg.velocity)
                        note.pressure = 0
                case "control_change":
                    print(msg)
                    # Every number, whether anything is listening or not: an
                    # unplugged knob still has to be visible to be mapped onto.
                    self._cc_state(msg.control).event.set(msg.value)
                case "polytouch":
                    note = self._notes.get(self.pad(msg.note))
                    if note is not None:
                        note.pressure = msg.value
                case "program_change":
                    print(msg)
                    self.load_program(msg.program)

    def for_(self, prefix: str) -> "MIDIFor":
        """This same box, but everything asked of it says who asked.

        `for` is a keyword, hence the underscore. Hand one of these to a field
        instead of the MIDI object and its controls end up labelled with the
        field's name rather than just being watched by something unnamed.
        """
        return MIDIFor(prefix, self)

    def cc(self, default_id: int, comment: str,
           meta: CCMeta = FloatRange(0, 127),
           hidden: bool = False) -> Callable[[], Event[int]]:
        """
        Watch a control by name. Returns a getter for the latest event - its
        `data` is the 0-127 value, its `when` is when the control last moved.

        `comment` is the control's identity, not a label. `rotary.period` is
        that control wherever it is plugged in, and `default_id` is only where
        it starts out - a patch can move it somewhere else. Two things asking
        by the same name get the same control, which is how the phase-shifted
        copies of an effect share one knob.

        Seeded at zero, so it is never None. `hidden` marks the control as
        plumbing, which keeps it out of anything showing what just moved.
        """
        mapping = self._ccs.get(comment)

        if mapping is None:
            mapping = CCMapping(default_cc=default_id, hidden=hidden, meta=meta)
            self._ccs[comment] = mapping
            self._attach(comment, default_id)
        elif hidden:
            mapping.hidden = True

        # The value belongs to the knob, so the lookup happens on every read.
        # Two dict hops against a frame: not worth designing around.
        return lambda: self._cc_state(mapping.midi_cc).event.read()

    def _attach(self, comment: str, number: int):
        """Point a named control at a CC number, off whatever it was on."""
        self._ccs[comment].midi_cc = number

        # Make sure the knob has a state, so a control that has been mapped
        # can always be read even if that number has never said anything.
        self._cc_state(number)

    def watched_ccs(self) -> set[int]:
        """The CC numbers a named control is pointed at.

        Read off the mappings each time rather than kept alongside them: they
        are the same fact the other way round. Which *names* are on a number
        is nobody's question here - whoever is drawing has the mappings.
        """
        return {mapping.midi_cc for mapping in self._ccs.values()
                if mapping.midi_cc is not None}

    def cc_map(self) -> dict[str, int]:
        """Where every named control is plugged in, by name."""
        return {name: m.midi_cc for name, m in self._ccs.items()
                if m.midi_cc is not None}

    def cc_defaults(self) -> dict[str, int]:
        """Where every named control was declared to live."""
        return {name: m.default_cc for name, m in self._ccs.items()
                if m.default_cc is not None}

    def set_cc_map(self, mapping: dict[str, int]):
        """Move named controls. Anything the mapping leaves out goes back to
        the default it was declared with. Two controls may share a number -
        both end up on that knob's state and both read it."""
        for name, m in self._ccs.items():
            wanted = mapping.get(name, m.default_cc)

            if wanted is not None and wanted != m.midi_cc:
                self._attach(name, wanted)

    def get_mappings(self) -> dict[str, CCMapping]:
        """Every named control, and where it is listening."""
        return dict(self._ccs)

    def get_ccs_by_number(self) -> dict[int, CCState]:
        """Every CC number that has said anything, plugged into or not."""
        return dict(self._cc_by_id)

    def get_notes(self) -> dict[int, NoteState]:
        """Every note someone has watched, by note number."""
        return dict(self._notes)

    def set_cc(self, id: int, value: int):
        """Move a control from code - a preset being loaded, say. It lands as a
        change like any other, so anything watching `when` sees it move.

        Addressed by CC number, because that is what a preset records: where
        the knobs on the desk are sitting.

        Setting a knob to where it already is does nothing at all. A patch
        writes every control it carries whether or not any of them changed, so
        without this an edit to anything would make all thirty-odd look as
        though a hand had just been on them. Only the real path, through
        tick(), stamps a repeat - a button sending the same value twice is two
        presses.
        """
        state = self._cc_state(id)

        if state.value != value:
            state.event.set(value)

    def _cc_state(self, number: int) -> CCState:
        """What a CC number last read, made on demand. Every number that
        speaks gets one, so a knob nothing is plugged into is still visible."""
        state = self._cc_by_id.get(number)

        if state is None:
            state = CCState()
            self._cc_by_id[number] = state

        return state

    def pad(self, note: int) -> int:
        """Which pad a note counts as. Its own number, unless it is one of the
        aliases for a pad this box already has."""
        return self._pads.get(note, note)

    def _note_state(self, id: int, comment: str | None = None) -> NoteState:
        """The state of a note, made on demand. Making one is what makes tick()
        record that note at all, aftertouch included."""
        id = self.pad(id)
        state = self._notes.get(id)

        if state is None:
            state = NoteState()
            self._notes[id] = state

        if comment:
            state.comments.append(comment)

        return state

    def set_note(self, id: int, held: bool, velocity: int = 127):
        """Press or release a watched note from here, if it is not already so."""
        state = self._notes.get(self.pad(id))
        if state is None:
            return

        down = state.on.read() is not None and state.off.read() is None

        if held and not down:
            state.off.clear()
            state.on.put(velocity)
            state.pressure = velocity
        elif down and not held:
            state.off.put(0)
            state.pressure = 0

    def polytouch(self, id: int, comment: str | None = None) -> Callable[[], int]:
        """Watch how hard a note is being leaned on. Shares its state with
        note(), so either call registers the key."""
        state = self._note_state(id, comment)
        return lambda: state.pressure

    def note(self, id: int, comment: str | None = None) -> Callable[[], tuple[Event[int], Event[int] | None] | None]:
        """
        Watch a note. Returns a getter for the press and its release:

            (press, None)     while the note is held - press.data is velocity
            (press, release)  once it is let go - release.when is when

        The press is never disturbed by a release, so anything that only cares
        about presses can ignore the second half. None until the note is first
        played.

        Registering here is what makes tick() record the note at all.
        """
        state = self._note_state(id, comment)

        def get() -> tuple[Event[int], Event[int] | None] | None:
            pressed = state.on.read()
            return None if pressed is None else (pressed, state.off.read())

        return get


@dataclass
class MIDIFor:
    """A MIDI object that names what it is asking on behalf of.

    Straight passthrough, except that comments come out as `{prefix}.{comment}`
    - and a caller that leaves the comment off still says what kind of thing it
    took, so a control is never watched by something anonymous.
    """

    current_prefix: str
    midi: MIDI

    def cc(self, id: int, comment: str = "cc",
           meta: CCMeta = FloatRange(0, 127)) -> Callable[[], Event[int]]:
        return self.midi.cc(id, f"{self.current_prefix}.{comment}", meta)

    def note(self, id: int, comment: str = "note") -> Callable[
            [], tuple[Event[int], Event[int] | None] | None]:
        return self.midi.note(id, f"{self.current_prefix}.{comment}")

    def polytouch(self, id: int, comment: str = "polytouch") -> Callable[[], int]:
        return self.midi.polytouch(id, f"{self.current_prefix}.{comment}")
