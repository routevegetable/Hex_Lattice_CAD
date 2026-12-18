"""The root's child processes - the instrument, the gateway and the MIDI
router - each started with the root, then started, stopped and reloaded
through the API, and its output kept for the API to show."""

import os
import subprocess
import sys
import threading
from collections import deque
from dataclasses import dataclass

LINES = 500             # output lines kept, per stream
STOP_WAIT = 5.0         # seconds a stop waits before killing


@dataclass
class Status:
    state: str                  # "running" or "stopped"
    pid: int                    # the running process, or the last one
    exit_code: int | None       # how the process ended, None while it runs
    stdout: list[str]           # the last LINES lines of each
    stderr: list[str]


class Supervisor:
    """Runs a command, one process at a time."""

    def __init__(self, name: str, command: list[str]):
        self._name = name
        self._command = command
        self._lock = threading.Lock()
        self._changing = threading.Lock()
        self._process: subprocess.Popen | None = None
        self._stdout: deque[str] = deque(maxlen=LINES)
        self._stderr: deque[str] = deque(maxlen=LINES)

    def start(self):
        """Start the process, unless it is running."""
        with self._changing:
            if not self._running():
                self._start()

    def stop(self):
        """Stop the process if it is running."""
        with self._changing:
            self._stop()

    def reload(self):
        """Stop the process if it is running, then start it again."""
        with self._changing:
            self._stop()
            self._start()

    def status(self) -> Status:
        with self._lock:
            process = self._process
            running = process.poll() is None
            return Status(state="running" if running else "stopped",
                          pid=process.pid,
                          exit_code=None if running else process.returncode,
                          stdout=list(self._stdout),
                          stderr=list(self._stderr))

    def _running(self) -> bool:
        with self._lock:
            return self._process is not None and self._process.poll() is None

    def _start(self):
        with self._lock:
            self._process = subprocess.Popen(
                self._command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                env={**os.environ, "PYTHONUNBUFFERED": "1"})

        for pipe, kept, echo in ((self._process.stdout, self._stdout, sys.stdout),
                                 (self._process.stderr, self._stderr, sys.stderr)):
            threading.Thread(target=self._follow, args=(pipe, kept, echo), daemon=True).start()

    def _stop(self):
        """Terminate the process, and kill it if it has not gone in STOP_WAIT."""
        with self._lock:
            process = self._process
        if process.poll() is not None:
            return

        process.terminate()
        try:
            process.wait(STOP_WAIT)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
        print(f"{self._name} stopped with {process.returncode}", flush=True)

    def _follow(self, pipe, kept: deque[str], echo):
        """Keep each line of one stream, and pass it on to the root's own."""
        for line in pipe:
            with self._lock:
                kept.append(line.rstrip("\n"))
            echo.write(line)
            echo.flush()
