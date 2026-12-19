"""Pioneer DJ Link as a sync source, through beat-link on a JVM in the MIDI
router's process: jars for the libraries, sync for the clock made from them."""

import tempfile
from pathlib import Path

# The devices the router sees on the network, for the root's DJ Link page.
STATUS = Path(tempfile.gettempdir()) / "lattice-dj-link.json"
