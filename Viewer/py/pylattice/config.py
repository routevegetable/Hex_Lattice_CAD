"""What this instrument is plugged into, read from lattice-config.json in the
working directory at startup.

    {"geometry": {"cols": 10, "rows": 2},
     "midi": {"track_input": "f_midi:f_midi", "sync_source": "DJ Link"},
     "dj_link": {"follow": null}}

The root writes the file, and nothing else does. The geometry is read only as
the instrument starts; the MIDI router keeps reading the MIDI and DJ Link
sections, so a change is picked up live. A missing file, or a missing section, means the
defaults below.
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
    """The MIDI router's inputs, by name without ALSA's numbers (see
    midi.port_key); None for none. The track input's notes and CCs go to the
    instrument, and the sync source's clock to every output."""
    track_input: str | None = None
    sync_source: str | None = None


# The sync source that is DJ Link rather than a MIDI port.
DJ_LINK = "DJ Link"


@dataclass
class DjLinkConfig:
    """The player DJ Link sync follows, by number; None for the tempo master."""
    follow: int | None = None


@dataclass
class Config:
    geometry: Geometry = field(default_factory=Geometry)
    midi: MidiConfig = field(default_factory=MidiConfig)
    dj_link: DjLinkConfig = field(default_factory=DjLinkConfig)


def load() -> Config:
    """The config in the file, or the defaults where it says nothing."""
    saved = json.loads(PATH.read_text()) if PATH.exists() else {}
    return Config(geometry=Geometry(**saved.get("geometry", {})),
                  midi=MidiConfig(**saved.get("midi", {})),
                  dj_link=DjLinkConfig(**saved.get("dj_link", {})))


def save(config: Config) -> None:
    """Write the config whole, so a reader never sees half of it."""
    partial = PATH.with_name(PATH.name + ".partial")
    partial.write_text(json.dumps(asdict(config), indent=2) + "\n")
    partial.replace(PATH)
