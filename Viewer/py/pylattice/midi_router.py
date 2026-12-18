"""The MIDI router, one of the root's children. The sync source's clock, start,
stop and position go out to every MIDI output but the sync source itself, and
the track input's channel messages - notes, CCs, program changes and the rest -
go to the loopback, where the instrument reads them. The sync goes to the
loopback too, as one of the outputs; the others on the bus, and programs'
connections (see midi.is_connection), are left out.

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

import threading
import time
from pathlib import Path

import mido

from pylattice.examples.midi import is_connection, is_loopback, loopback, port_key
from pylattice import config

# ALSA gives a replugged device its old client number, and so its old name. A
# rescan has to fall between the unplug and the replug to see it go, and with it
# the connection to it.
RESCAN_S = 0.25
SEQ_CLIENTS = Path("/proc/asound/seq/clients")
SYNC = {"clock", "start", "stop", "continue", "songpos", "quarter_frame"}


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

    def rescan(self):
        """Read the choices again, and open and close ports to match them and
        the ports there are."""
        midi = config.load().midi
        seen = (_seq_ports(), midi)
        if seen[0] is not None and seen == self._seen:
            return
        self._seen = seen
        self._sync, self._track = midi.sync_source, midi.track_input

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

    def _route(self, key: str):
        """What an input does with each message, by what it is chosen as."""
        def route(msg: mido.Message):
            if msg.type in SYNC and key == self._sync:
                with self._lock:
                    for out in (*self._outputs.values(), self._loopback):
                        out.send(msg)
            elif hasattr(msg, "channel") and key == self._track:
                with self._lock:
                    self._loopback.send(msg)
        return route


def _seq_ports() -> list[str] | None:
    """The ALSA sequencer's clients and ports, without the counters that change
    with every message; None where there is no ALSA."""
    if not SEQ_CLIENTS.exists():
        return None
    return [line for line in SEQ_CLIENTS.read_text().splitlines()
            if line.startswith(("Client", "  Port"))]


def main():
    router = Router()
    while True:
        router.rescan()
        time.sleep(RESCAN_S)


if __name__ == "__main__":
    main()
