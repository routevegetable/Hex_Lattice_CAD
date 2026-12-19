"""MIDI sync from Pioneer DJ Link: clock, start and stop following the tempo
master, or one player, through beat-link on a JVM in this process.

CDJs send a packet on each beat and their status a few times a second, not a
clock. Clock makes the 24 ticks a beat at the player's tempo and lands one on
each beat as it arrives. Start goes out on the downbeat after the player starts
playing, so the sequencers' bar lines up with the player's, and Stop as it stops.

The devices seen, and the one followed, go to STATUS for the root's DJ Link page.
"""

import json
import threading
import time
from pathlib import Path

import jdk4py
import jpype
import jpype.config
import jpype.imports
import mido

from pylattice.dj_link import STATUS
from pylattice.dj_link.jars import classpath

TICKS = 24                  # MIDI clocks a beat
STALE_S = 2.0               # no word from the followed player this long, and the clock stops
WATCH_S = 0.5               # how often the devices are looked over
NO_TRACK = 0xffff           # a status's bpm when no track is loaded


def start_jvm():
    """jdk4py's JVM in this process, with beat-link on its classpath."""
    if not jpype.isJVMStarted():
        jvm = next(Path(jdk4py.JAVA_HOME, "lib", "server").glob("libjvm.*"))
        jpype.startJVM(str(jvm), classpath=classpath())


class Clock:
    """MIDI clock on its own thread, at the tempo and phase the beats set.
    `send` takes a message, and for a tick whether it is on a beat."""

    def __init__(self, send):
        self._send = send
        self._cond = threading.Condition()
        self._period: float | None = None   # seconds a tick; None while halted
        self._sent = 0                      # ticks sent, from 0 on a beat
        self._anchor = (0.0, 0)             # a time, and the tick due then
        self._started = False               # Start sent, and no Stop since
        self._armed = False                 # Start waits for the next downbeat
        threading.Thread(target=self._run, daemon=True).start()

    def beat(self, at: float, bpm: float, downbeat: bool):
        """Land a tick on the beat at `at`: the next tick when counting starts
        again, at a Start or from halted, otherwise the nearest beat's tick."""
        with self._cond:
            if self._armed and downbeat:
                self._send(mido.Message("start"))
                self._armed, self._started = False, True
                self._sent = 0
            elif self._period is None:
                self._sent = 0
            self._anchor = (at, round(self._sent / TICKS) * TICKS)
            self._period = 60 / (bpm * TICKS)
            self._cond.notify()

    def tempo(self, bpm: float):
        """Change tempo from the next tick on, keeping its time."""
        with self._cond:
            if self._period is None:
                return
            self._anchor = (self._due(), self._sent)
            self._period = 60 / (bpm * TICKS)
            self._cond.notify()

    def playing(self, playing: bool):
        with self._cond:
            if playing:
                self._armed = not self._started
            else:
                self._armed = False
                self._stop()

    def halt(self):
        """Stop, and stop ticking until a beat comes."""
        with self._cond:
            self._armed = False
            self._stop()
            self._period = None

    def running(self) -> bool:
        return self._period is not None

    def _stop(self):
        if self._started:
            self._send(mido.Message("stop"))
            self._started = False

    def _due(self) -> float:
        at, tick = self._anchor
        return at + (self._sent - tick) * self._period

    def _run(self):
        with self._cond:
            while True:
                if self._period is None:
                    self._cond.wait()
                    continue
                wait = self._due() - time.monotonic()
                if wait > 0:
                    self._cond.wait(wait)
                    continue
                self._send(mido.Message("clock"), self._sent % TICKS == 0)
                self._sent += 1


class DjLink:
    """beat-link's finders, and the clock they drive, sent through `send`.
    `follow` is the player number to follow, or None for the tempo master."""

    def __init__(self, send):
        start_jvm()
        from org.deepsymmetry.beatlink import (BeatFinder, CdjStatus, DeviceFinder,
                                               VirtualCdj)
        self._beats, self._devices, self._cdj = (BeatFinder.getInstance(),
                                                 DeviceFinder.getInstance(),
                                                 VirtualCdj.getInstance())
        self._CdjStatus = CdjStatus
        self.follow: int | None = None
        self._clock = Clock(send)
        self._heard = 0.0                   # when the followed player last said anything
        self._lock = threading.Lock()       # start and stop, against the watch
        self._on = False
        self._beats.addBeatListener(_BeatListener(self))
        self._cdj.addUpdateListener(_UpdateListener(self))
        threading.Thread(target=self._watch, daemon=True).start()

    def start(self):
        with self._lock:
            self._devices.start()
            self._beats.start()
            self._on = True
        print("DJ Link on", flush=True)

    def stop(self):
        with self._lock:
            self._on = False
            self._beats.stop()
            self._cdj.stop()
            self._devices.stop()
            self._clock.halt()
            STATUS.unlink(missing_ok=True)
        print("DJ Link off", flush=True)

    @property
    def on(self) -> bool:
        return self._on

    def _follows(self, update) -> bool:
        if self.follow is None:
            return bool(update.isTempoMaster())
        return int(update.getDeviceNumber()) == self.follow

    def _beat(self, beat):
        if self._follows(beat):
            self._heard = time.monotonic()
            downbeat = not beat.isBeatWithinBarMeaningful() or beat.getBeatWithinBar() == 1
            self._clock.beat(self._heard, float(beat.getEffectiveTempo()), bool(downbeat))

    def _update(self, update):
        if not isinstance(update, self._CdjStatus) or not self._follows(update):
            return
        self._heard = time.monotonic()
        if update.getBpm() != NO_TRACK:
            self._clock.tempo(float(update.getEffectiveTempo()))
        self._clock.playing(bool(update.isPlaying()))

    def _watch(self):
        """Start the virtual CDJ once there is a device to join, which it waits
        for otherwise; stop the clock when the followed player goes quiet; and
        keep STATUS up to date."""
        written = None
        while True:
            time.sleep(WATCH_S)
            with self._lock:
                if not self._on:
                    written = None
                    continue
                if self._devices.getCurrentDevices().size() and not self._cdj.isRunning():
                    self._cdj.start()
                if self._clock.running() and time.monotonic() - self._heard > STALE_S:
                    self._clock.halt()
                status = self._status()
                if status != written:
                    partial = STATUS.with_name(STATUS.name + ".partial")
                    partial.write_text(json.dumps(status))
                    partial.replace(STATUS)
                    written = status

    def _status(self) -> dict:
        devices = []
        for announcement in self._devices.getCurrentDevices():
            number = int(announcement.getDeviceNumber())
            update = self._cdj.getLatestStatusFor(number) if self._cdj.isRunning() else None
            known = isinstance(update, self._CdjStatus) and update.getBpm() != NO_TRACK
            devices.append({
                "number": number,
                "name": str(announcement.getDeviceName()),
                "bpm": round(float(update.getEffectiveTempo()), 1) if known else None,
                "playing": bool(update.isPlaying()) if isinstance(update, self._CdjStatus) else False,
                "master": bool(update.isTempoMaster()) if update is not None else False,
            })
        return {"devices": devices, "clock": self._clock.running()}


@jpype.JImplements("org.deepsymmetry.beatlink.BeatListener", deferred=True)
class _BeatListener:
    def __init__(self, link: DjLink):
        self._link = link

    @jpype.JOverride
    def newBeat(self, beat):
        self._link._beat(beat)


@jpype.JImplements("org.deepsymmetry.beatlink.DeviceUpdateListener", deferred=True)
class _UpdateListener:
    def __init__(self, link: DjLink):
        self._link = link

    @jpype.JOverride
    def received(self, update):
        self._link._update(update)
