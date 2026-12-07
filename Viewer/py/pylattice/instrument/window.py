"""A desktop window onto the mobile UI, in a process of its own.

    open_window(url, full_screen=False)      # from the instrument: starts the window process

    python -m pylattice.instrument.window <url> [--full-screen]      # the window process
"""
import atexit
import subprocess
import sys


def open_window(url: str, full_screen: bool = False) -> None:
    """Start the window process, and stop it when the instrument exits."""
    command = [sys.executable, "-m", "pylattice.instrument.window", url]
    if full_screen:
        command.append("--full-screen")

    try:
        process = subprocess.Popen(command)
    except OSError as e:
        print(f"no window: {e}")
        return

    atexit.register(process.terminate)


if __name__ == "__main__":
    import webview

    webview.create_window("Lattice", sys.argv[1], fullscreen="--full-screen" in sys.argv[2:])
    webview.start()
