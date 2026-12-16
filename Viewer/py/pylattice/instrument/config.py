"""What this instrument is plugged into, read from lattice-config.json in the
working directory at startup.

    {"geometry": {"cols": 10, "rows": 2}, "midi": {"in_port": "f_midi:f_midi"}}

The root rewrites the file. The geometry is read only as the instrument
starts; the MIDI input is read again every second, so a change of port is
picked up live. A missing file, or a missing section, means the defaults below.
"""

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

PATH = Path("lattice-config.json")


@dataclass
class Geometry:
    """The lattice's size in graph columns and rows. A module spans two columns."""
    cols: int = 10
    rows: int = 2


@dataclass
class MidiConfig:
    """The MIDI input to listen to, by its name without ALSA's numbers (see
    midi.port_key). None is the first one listed."""
    in_port: str | None = None


@dataclass
class Config:
    geometry: Geometry = field(default_factory=Geometry)
    midi: MidiConfig = field(default_factory=MidiConfig)


def load() -> Config:
    """The config in the file, or the defaults where it says nothing."""
    saved = json.loads(PATH.read_text()) if PATH.exists() else {}
    return Config(geometry=Geometry(**saved.get("geometry", {})),
                  midi=MidiConfig(**saved.get("midi", {})))


def save(config: Config) -> None:
    PATH.write_text(json.dumps(asdict(config), indent=2) + "\n")
