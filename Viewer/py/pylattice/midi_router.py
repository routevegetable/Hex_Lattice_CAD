"""The MIDI router, one of the root's children. The sync source's clock, start,
stop and position go out to every MIDI output but the sync source itself, and
the track input's channel messages - notes, CCs, program changes and the rest -
go to the loopback, where the instrument reads them. The sync goes to the
loopback too, as one of the outputs; the others on the bus, and programs'
connections (see midi.is_connection), are left out.

The sync source can be DJ Link instead of a port (see dj_link.sync), whose
clock goes out the same way.

The outputs' last beat, and when it went, are kept in POSITION for the root's
console (see song_beat).

The log has the sync source's start, stop, continue and position, sent or
held back; manual sync going on and off, and its resync; and the clock as it
starts and stops, and its tempo each time it moves by TEMPO_STEP.

Manual sync, while MANUAL_SYNC exists, holds back the sync source's start, stop, continue
and position, and passes only its clock. As it goes on, the next tick on a beat
is preceded by stop, position 0 and continue, so everything listening starts
its bar there together. The root sends MANUAL_SIGNAL as it changes the file,
so the router acts on it at once rather than at its next rescan.

Both inputs are named in lattice-config.json. The router reads it again every
RESCAN_S, along with the ports there are, so a change of choice and devices
coming and going are picked up live. A port that goes before it can be opened
is tried again at the next rescan.

Listing ports through mido holds the interpreter for a few ms, and the inputs'
callbacks wait on it, which shows as jitter in the clock passed on. Under ALSA
the ports are listed only when the kernel's own list of them, which is cheap
to read, or the choices have changed.

    python -m pylattice.midi_router
"""

import mmap
import os
import signal
import socket
import struct
import tempfile
import threading
import time
from pathlib import Path

import mido

from pylattice.examples.midi import is_connection, is_loopback, loopback, port_key
from pylattice import config
from pylattice.config import DJ_LINK
from pylattice.dj_link.sync import TICKS, DjLink

# ALSA gives a replugged device its old client number, and so its old name. A
# rescan has to fall between the unplug and the replug to see it go, and with it
# the connection to it.
RESCAN_S = 0.25
SEQ_CLIENTS = Path("/proc/asound/seq/clients")
# Manual sync is on while this exists. The root makes it, and clears it as it
# starts, so manual sync always starts off.
MANUAL_SYNC = Path(tempfile.gettempdir()) / "lattice-manual-sync"
MANUAL_SIGNAL = signal.SIGUSR1
# The outputs' last beat, from song position 0, and when it went in seconds
# since the epoch: mapped into memory, so writing it costs no system call.
POSITION = Path(tempfile.gettempdir()) / "lattice-midi-position"
BEAT = struct.Struct("<qd")
SYNC = {"clock", "start", "stop", "continue", "songpos", "quarter_frame"}
TRANSPORT = {"start", "stop", "continue", "songpos"}
TICKS_PER_SPP = 6           # a song position counts sixteenths
RESYNC = (mido.Message("stop"), mido.Message("songpos", pos=0), mido.Message("continue"))
CLOCK_GAP_S = 0.5           # no tick this long, and the clock has stopped
TEMPO_STEP = 1.0            # BPM the tempo moves by before it is logged again


class Router:
    def __init__(self):
        self._loopback = mido.open_output(loopback(mido.get_output_names()))
        print(f"loopback {self._loopback.name!r}", flush=True)
        self._sync: str | None = None       # by port_key
        self._track: str | None = None
        self._inputs: dict[str, mido.ports.BaseInput] = {}
        # Sends from the inputs' callbacks, and closes here, take turns.
        self._lock = threading.Lock()
        self._outputs: dict[str, mido.ports.BaseOutput] = {}
        self._seen: tuple | None = None     # the kernel's ports and the choices, at the last listing
        self._dj_link: DjLink | None = None  # its JVM, made the first time it is chosen
        self._manual = False
        self._resync = False                # RESYNC waits for the next tick on a beat
        self._resync_from = 0.0             # when manual sync went on
        self._tick = 0                      # a MIDI sync source's ticks since its start or position
        self._sent_tick = 0                 # the outputs' ticks since position 0
        self._last_tick: float | None = None  # when the last tick went; None while stopped
        self._beat_ticks = 0                # ticks since the clock started, for its tempo
        self._beat_at = 0.0                 # when the last beat's worth of ticks began
        self._logged_bpm: float | None = None
        partial = POSITION.with_name(POSITION.name + ".partial")
        partial.write_bytes(bytes(BEAT.size))
        partial.replace(POSITION)
        with POSITION.open("r+b") as f:
            self._position = mmap.mmap(f.fileno(), BEAT.size)

    def rescan(self):
        """Read the choices again, and open and close ports to match them and
        the ports there are."""
        self._notice_clock_stop()
        saved = config.load()
        midi = saved.midi
        seen = (_seq_ports(), midi, saved.dj_link)
        if seen[0] is not None and seen == self._seen:
            return
        self._seen = seen
        self._sync, self._track = midi.sync_source, midi.track_input
        self._choose_dj_link(midi.sync_source == DJ_LINK, saved.dj_link.follow)

        wanted_inputs = {name for name in mido.get_input_names()
                         if not is_loopback(name) and port_key(name) in (self._sync, self._track)}
        wanted_outputs = {name for name in mido.get_output_names()
                          if not is_loopback(name) and not is_connection(name)
                          and port_key(name) != self._sync}

        # An input's callback can be waiting on the lock, and closing the input
        # waits for its callback, so inputs open and close outside it.
        for name in self._inputs.keys() - wanted_inputs:
            self._inputs.pop(name).close()
            print(f"input {name!r} closed", flush=True)
        for name in wanted_inputs - self._inputs.keys():
            try:
                self._inputs[name] = mido.open_input(name, callback=self._route(port_key(name)))
            except OSError as e:
                print(f"input {name!r}: {e}", flush=True)
                self._seen = None           # list again next time, to try it again
                continue
            print(f"input {name!r} open", flush=True)

        with self._lock:
            for name in self._outputs.keys() - wanted_outputs:
                self._outputs.pop(name).close()
                print(f"output {name!r} closed", flush=True)
            for name in wanted_outputs - self._outputs.keys():
                try:
                    self._outputs[name] = mido.open_output(name)
                except OSError as e:
                    print(f"output {name!r}: {e}", flush=True)
                    self._seen = None
                    continue
                print(f"output {name!r} open", flush=True)

    def _choose_dj_link(self, chosen: bool, follow: int | None):
        if chosen and self._dj_link is None:
            self._dj_link = DjLink(self._send_sync)
        if self._dj_link is None:
            return
        self._dj_link.follow = follow
        if chosen != self._dj_link.on:
            (self._dj_link.start if chosen else self._dj_link.stop)()

    def _choose_manual(self, manual: bool):
        with self._lock:
            changed = manual != self._manual
            if changed:
                self._resync = manual
                self._resync_from = time.monotonic()
            self._manual = manual
        if changed:
            print(f"manual sync {'on' if manual else 'off'}", flush=True)

    def _send_sync(self, msg: mido.Message, beat: bool = False):
        """Send a sync message to every output; `beat` marks a tick on a beat."""
        log = []
        with self._lock:
            if msg.type in TRANSPORT:
                log.append(f"{self._sync}: {_describe(msg)}"
                           + (", held back by manual sync" if self._manual else ""))
            if self._manual and msg.type in TRANSPORT:
                msgs = ()
            elif self._resync and beat:
                msgs = (*RESYNC, msg)
                self._resync = False
                waited = (time.monotonic() - self._resync_from) * 1000
                log.append(f"manual sync: stop, position 0, continue, {waited:.0f} ms after it went on")
            else:
                msgs = (msg,)
            for m in msgs:
                for out in (*self._outputs.values(), self._loopback):
                    out.send(m)
                self._follow_sent(m)
            if msg.type == "clock":
                log.extend(self._time_tick())
        # Printed once the lock is let go, so the next tick is not held up.
        for line in log:
            print(line, flush=True)

    def _time_tick(self) -> list[str]:
        """Note a tick's time: the clock starting, and a beat's tempo when it has
        moved by TEMPO_STEP since it was last logged."""
        now = time.monotonic()
        started = self._last_tick is None
        self._last_tick = now
        if started:
            self._beat_ticks, self._beat_at, self._logged_bpm = 0, now, None
            return ["clock started"]
        self._beat_ticks += 1
        if self._beat_ticks % TICKS:
            return []
        bpm = 60 / (now - self._beat_at)
        self._beat_at = now
        if self._logged_bpm is not None and abs(bpm - self._logged_bpm) < TEMPO_STEP:
            return []
        self._logged_bpm = bpm
        return [f"clock {bpm:.1f} BPM"]

    def _notice_clock_stop(self):
        with self._lock:
            stopped = (self._last_tick is not None
                       and time.monotonic() - self._last_tick > CLOCK_GAP_S)
            if stopped:
                self._last_tick = None
        if stopped:
            print("clock stopped", flush=True)

    def _follow_sent(self, msg: mido.Message):
        """Count the outputs' ticks, and put each beat in POSITION as it goes."""
        if msg.type == "start":
            self._sent_tick = 0
        elif msg.type == "songpos":
            self._sent_tick = msg.pos * TICKS_PER_SPP
        elif msg.type == "clock":
            if self._sent_tick % TICKS == 0:
                BEAT.pack_into(self._position, 0, self._sent_tick // TICKS, time.time())
            self._sent_tick += 1

    def _beat(self, msg: mido.Message) -> bool:
        """Follow a MIDI sync source's position; whether this message is a tick on a beat."""
        if msg.type == "start":
            self._tick = 0
        elif msg.type == "songpos":
            self._tick = msg.pos * TICKS_PER_SPP
        elif msg.type == "clock":
            self._tick += 1
            return (self._tick - 1) % TICKS == 0
        return False

    def _route(self, key: str):
        """What an input does with each message, by what it is chosen as."""
        def route(msg: mido.Message):
            if msg.type in SYNC and key == self._sync:
                self._send_sync(msg, self._beat(msg))
            elif hasattr(msg, "channel") and key == self._track:
                with self._lock:
                    self._loopback.send(msg)
        return route


def _describe(msg: mido.Message) -> str:
    return f"position {msg.pos}" if msg.type == "songpos" else msg.type


def song_beat() -> tuple[int, float] | None:
    """The outputs' last beat, and when it went in seconds since the epoch;
    None until a router has sent one."""
    if not POSITION.exists():
        return None
    beat, at = BEAT.unpack(POSITION.read_bytes())
    return (beat, at) if at else None


def _seq_ports() -> list[str] | None:
    """The ALSA sequencer's clients and ports, without the counters that change
    with every message; None where there is no ALSA."""
    if not SEQ_CLIENTS.exists():
        return None
    return [line for line in SEQ_CLIENTS.read_text().splitlines()
            if line.startswith(("Client", "  Port"))]


def _follow_manual(router: Router, wakeups: socket.socket):
    """Take manual sync on and off as the root signals it: a byte on `wakeups`
    for each signal caught, whichever thread caught it."""
    while True:
        if wakeups.recv(1)[0] == MANUAL_SIGNAL:
            router._choose_manual(MANUAL_SYNC.exists())


def main():
    # Ctrl-C ends the process at once, like SIGTERM: left to Python, the
    # interrupt stops the main thread and the exit then waits on beat-link's
    # threads for ever.
    signal.signal(signal.SIGINT, signal.SIG_DFL)
    # Caught rather than left to kill the process, in whichever thread the
    # kernel hands it to; the catch writes it to the wakeup socket at once.
    wakeups, caught = socket.socketpair()
    caught.setblocking(False)
    signal.set_wakeup_fd(caught.fileno(), warn_on_full_buffer=False)
    signal.signal(MANUAL_SIGNAL, lambda *_: None)
    parent = os.getppid()
    router = Router()
    router._choose_manual(MANUAL_SYNC.exists())
    threading.Thread(target=_follow_manual, args=(router, wakeups), name="manual-sync",
                     daemon=True).start()
    # Exit once whatever started the router has gone, rather than running on as an orphan.
    while os.getppid() == parent:
        router.rescan()
        time.sleep(RESCAN_S)
    print(f"parent {parent} gone, exiting", flush=True)


if __name__ == "__main__":
    main()
