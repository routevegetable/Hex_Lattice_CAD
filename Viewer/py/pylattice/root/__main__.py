"""The panel's shell: always on, in one window with a page of its own, from
which the window goes over to the instrument's UI. It runs the instrument, the
hexnet gateway and the MIDI router too, as its children, in the same working
directory (see supervisor).

    python -m pylattice.root [--full-screen] [--port 8700] [--instrument URL]

The instrument UI is watched. Its page pets the watchdog each time the
instrument answers it, and once it goes WD_TIMEOUT seconds without a pet the
window goes back to the root page. An instrument that is down, reloading
or never came up costs a few seconds of a dead page, and opening it again is
another try.
"""

import argparse
import atexit
import json
import os
import signal
import sys
import threading
import time
from dataclasses import asdict
from pathlib import Path
from urllib.error import URLError
from urllib.parse import urljoin
from urllib.request import urlopen

import mido
import uvicorn
import webview
from fastapi import Body, FastAPI, HTTPException
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles

from pylattice import config
from pylattice.examples.midi import is_connection, is_loopback, port_key
from pylattice.config import DJ_LINK, DjLinkConfig, Geometry, MidiConfig
from pylattice.dj_link import STATUS as DJ_LINK_STATUS
from pylattice.midi_router import MANUAL_SIGNAL, MANUAL_SYNC, song_beat
from pylattice.root.supervisor import Supervisor

STATIC = Path(__file__).parent / "static"
# Names to show for MIDI ports, by the port's own part of port_key.
MIDI_LABELS = {"f_midi": "USB"}
WD_TIMEOUT = 5.0        # seconds without a pet before the window goes
WD_CHECK = 0.5          # how often the watchdog looks
POLL_TIMEOUT = 0.5      # seconds the instrument's /status gets to answer


class WindowApi:
    """What the window's pages may call, as window.pywebview.api: the root page
    opens the instrument UI and shows the song position, and the instrument UI
    pets the watchdog and goes home.
    A page goes to the address it is given itself, so the call has returned
    before the page goes."""

    def __init__(self, shell: "Shell"):
        self._shell = shell

    def open_instrument(self) -> str:
        """The instrument UI's address, for the page to go to."""
        return self._shell.open_instrument()

    def song_beat(self) -> tuple[int, float] | None:
        """The MIDI outputs' last beat, and when it went in seconds since the
        epoch (see midi_router)."""
        return song_beat()

    def wd_pet(self):
        """The instrument answered the page."""
        self._shell.pet()

    def close(self) -> str:
        """The root page's address, for the page to go to."""
        return self._shell.go_home()


class Shell:
    """The root's one window, showing the root page or the instrument UI."""

    def __init__(self, root_url: str, instrument_url: str, full_screen: bool):
        self._root_url = root_url
        self._instrument_url = instrument_url
        self._full_screen = full_screen
        self._lock = threading.Lock()
        self._window: webview.Window | None = None
        self._on_instrument = False
        self._petted = time.monotonic()

    def open_window(self):
        """Create the window, on the root page."""
        self._window = webview.create_window("Lattice", self._root_url, js_api=WindowApi(self),
                                             fullscreen=self._full_screen)

    def open_instrument(self) -> str:
        """Count the window as on the instrument UI, and give its address."""
        with self._lock:
            self._on_instrument = True
            self._petted = time.monotonic()
        return self._instrument_url

    def go_home(self) -> str:
        """Count the window as on the root page, and give its address."""
        with self._lock:
            self._on_instrument = False
        return self._root_url

    def pet(self):
        self._petted = time.monotonic()

    def showing_instrument(self) -> bool:
        return self._on_instrument

    def watch(self):
        """Go home once the instrument UI has gone WD_TIMEOUT without a pet."""
        while True:
            time.sleep(WD_CHECK)
            if self._on_instrument and time.monotonic() - self._petted >= WD_TIMEOUT:
                print(f"instrument UI not petted for {WD_TIMEOUT:.0f}s - going home", flush=True)
                self._window.load_url(self.go_home())


def instrument_ready(status_url: str) -> bool:
    """Whether the instrument's REST API answers /status."""
    try:
        with urlopen(status_url, timeout=POLL_TIMEOUT) as response:
            return json.load(response)["ready"]
    except (URLError, TimeoutError):
        return False


def close_on_sigterm():
    """Close every window on SIGTERM, so webview.start returns and atexit stops
    the children. Under GTK, PyGObject wakes its loop for the handler to run;
    Cocoa never lets it run, so a thread also waits on the wakeup fd, which
    PyGObject takes over while GTK runs."""
    def close(*_):
        for window in list(webview.windows):
            window.destroy()

    read, write = os.pipe()
    os.set_blocking(write, False)
    signal.set_wakeup_fd(write)
    signal.signal(signal.SIGTERM, close)

    def wait():
        while os.read(read, 1)[0] != signal.SIGTERM:
            pass
        close()

    threading.Thread(target=wait, name="root-sigterm", daemon=True).start()


def make_app(shell: Shell, instrument: Supervisor, gateway: Supervisor,
             router: Supervisor, status_url: str) -> FastAPI:
    app = FastAPI(title="lattice root")

    # WebKit keeps pages and scripts it has no instructions for, so ask it to check.
    @app.middleware("http")
    async def revalidate(request, call_next):
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-cache"
        return response

    app.mount("/static", StaticFiles(directory=STATIC), name="static")

    @app.get("/", response_class=HTMLResponse)
    def page() -> str:
        return (STATIC / "index.html").read_text()

    @app.get("/instrument")
    def instrument_status() -> dict:
        """The instrument process - running or stopped, its pid, its last exit
        code and its last lines of output - whether its REST API is up yet, and
        whether the window shows its UI."""
        status = instrument.status()
        return {**asdict(status),
                "ready": status.state == "running" and instrument_ready(status_url),
                "showing_instrument": shell.showing_instrument()}

    @app.post("/instrument/start")
    def start_instrument() -> dict[str, str]:
        """Start the instrument, unless it is running."""
        instrument.start()
        return {"detail": "started"}

    @app.post("/instrument/stop")
    def stop_instrument() -> dict[str, str]:
        """Stop the instrument."""
        instrument.stop()
        return {"detail": "stopped"}

    @app.post("/instrument/reload")
    def reload_instrument() -> dict[str, str]:
        """Stop the instrument and start it again."""
        instrument.reload()
        return {"detail": "reloaded"}

    @app.get("/gateway")
    def gateway_status() -> dict:
        """The gateway process - running or stopped, its pid, its last exit code
        and its last lines of output."""
        return asdict(gateway.status())

    @app.post("/gateway/start")
    def start_gateway() -> dict[str, str]:
        """Start the gateway, unless it is running."""
        gateway.start()
        return {"detail": "started"}

    @app.post("/gateway/stop")
    def stop_gateway() -> dict[str, str]:
        """Stop the gateway."""
        gateway.stop()
        return {"detail": "stopped"}

    @app.post("/gateway/reload")
    def reload_gateway() -> dict[str, str]:
        """Stop the gateway and start it again."""
        gateway.reload()
        return {"detail": "reloaded"}

    @app.get("/midi")
    def read_midi() -> dict:
        """The MIDI router's track input and sync source, and the inputs to
        choose them from - each device mido lists but the loopback, and the ones
        lattice-config.json names if they are not listed. DJ Link is not a port,
        so not among them."""
        midi = config.load().midi
        present = {port_key(name) for name in mido.get_input_names()
                   if not is_loopback(name) and not is_connection(name)}
        chosen = {midi.track_input, midi.sync_source} - {None, DJ_LINK}
        return {**asdict(midi), "manual_sync": MANUAL_SYNC.exists(),
                "inputs": [{"name": key, "present": key in present,
                            "label": MIDI_LABELS.get(key.split(":")[-1], key.split(":")[-1])}
                           for key in sorted(present | chosen)]}

    @app.put("/midi")
    def write_midi(midi: MidiConfig) -> MidiConfig:
        """Set the MIDI router's inputs in lattice-config.json; it follows within a second."""
        saved = config.load()
        saved.midi = midi
        config.save(saved)
        return midi

    @app.put("/manual-sync")
    def write_manual_sync(on: bool = Body(embed=True)) -> dict[str, bool]:
        """Latch manual sync down or let it up, and tell the router at once."""
        if on:
            MANUAL_SYNC.touch()
        else:
            MANUAL_SYNC.unlink(missing_ok=True)
        status = router.status()
        if status.state == "running":
            os.kill(status.pid, MANUAL_SIGNAL)
        return {"on": on}

    @app.get("/dj-link")
    def read_dj_link() -> dict:
        """The player DJ Link sync follows, and the devices the MIDI router sees
        on the network while DJ Link is the sync source."""
        seen = json.loads(DJ_LINK_STATUS.read_text()) if DJ_LINK_STATUS.exists() else {}
        return {**asdict(config.load().dj_link), "devices": seen.get("devices", [])}

    @app.put("/dj-link")
    def write_dj_link(dj_link: DjLinkConfig) -> DjLinkConfig:
        """Set the player to follow in lattice-config.json; the router follows within a second."""
        saved = config.load()
        saved.dj_link = dj_link
        config.save(saved)
        return dj_link

    @app.get("/geometry")
    def read_geometry() -> Geometry:
        """The lattice's size in lattice-config.json, which the instrument reads as it starts."""
        return config.load().geometry

    @app.put("/geometry")
    def write_geometry(geometry: Geometry) -> Geometry:
        """Set the lattice's size in lattice-config.json, for the instrument's next start."""
        if geometry.cols < 2 or geometry.cols % 2 or geometry.rows < 1:
            raise HTTPException(status_code=400,
                                detail="cols must be even and at least 2, rows at least 1")
        saved = config.load()
        saved.geometry = geometry
        config.save(saved)
        return geometry

    return app


def main():
    parser = argparse.ArgumentParser(prog="python -m pylattice.root")
    parser.add_argument("--full-screen", action="store_true", help="open every window full screen")
    parser.add_argument("--port", type=int, default=8700, help="the root's own server")
    parser.add_argument("--instrument", default="http://127.0.0.1:8800/mobile",
                        help="the instrument UI to open")
    parser.add_argument("--gateway-iface", action="append", default=[], metavar="IFACE",
                        help="an interface for the gateway; repeatable. Default: every usable one")
    args = parser.parse_args()

    close_on_sigterm()
    shell = Shell(f"http://127.0.0.1:{args.port}/", args.instrument, args.full_screen)
    instrument = Supervisor("instrument", [sys.executable, "-m", "pylattice.instrument"])
    gateway = Supervisor("gateway", [sys.executable, "-m", "hexnet.gateway",
                                     "--cors-origin", f"http://127.0.0.1:{args.port}",
                                     *(arg for iface in args.gateway_iface
                                       for arg in ("--iface", iface))])
    router = Supervisor("router", [sys.executable, "-m", "pylattice.midi_router"])
    MANUAL_SYNC.unlink(missing_ok=True)

    for child in (router, instrument, gateway):
        atexit.register(child.stop)
        child.start()

    server = uvicorn.Server(uvicorn.Config(make_app(shell, instrument, gateway, router,
                                                    urljoin(args.instrument, "/status")),
                                           host="127.0.0.1", port=args.port, log_level="warning"))
    threading.Thread(target=server.run, name="root-api", daemon=True).start()
    threading.Thread(target=shell.watch, name="root-watchdog", daemon=True).start()

    # The root's window opens on its own server, so wait for that to be up.
    while not server.started:
        time.sleep(0.05)

    shell.open_window()
    # Not private, so the pages' localStorage outlives each visit.
    webview.start(private_mode=False, storage_path="/tmp/instrument_ui")


main()
