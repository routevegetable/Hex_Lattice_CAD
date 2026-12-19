# The panel: the root shell inside labwc on the display, running the instrument, with uv.
#
#   docker build --ssh default -f embedded/Dockerfile -t lattice .      # from Viewer/
#
# --ssh default lends the build your SSH agent, for the private hexnet repo.

FROM ghcr.io/astral-sh/uv:0.12 AS uv

FROM debian:trixie-slim AS build

RUN apt-get update \
 && apt-get install -y --no-install-recommends \
        ca-certificates \
        gcc \
        libc6-dev \
        pkg-config \
        libgirepository-2.0-dev \
        libcairo2-dev \
        git-core \
        openssh-client \
 && rm -rf /var/lib/apt/lists/*

COPY --from=uv /uv /usr/local/bin/uv

# CPython 3.11, which the lock has wheels for; the project's .python-version is PyPy.
ENV UV_PYTHON=cpython-3.11 \
    UV_PYTHON_INSTALL_DIR=/opt/python \
    UV_LINK_MODE=copy

WORKDIR /opt/lattice
COPY py/pyproject.toml py/setup.py py/uv.lock py/README.md ./
# beat-link's jars from Maven Central, which the install then carries as package data.
COPY py/pylattice/dj_link/jars.py ./pylattice/dj_link/
RUN uv run --no-project python pylattice/dj_link/jars.py
COPY py/pylattice ./pylattice
# GitHub's host keys, so ssh trusts it without asking.
COPY embedded/known_hosts /etc/ssh/ssh_known_hosts
RUN --mount=type=ssh uv sync --frozen --no-editable

FROM debian:trixie-slim

RUN apt-get update \
 && apt-get install -y --no-install-recommends \
        labwc \
        kanshi \
        gir1.2-webkit2-4.1 \
        libgirepository-2.0-0 \
        libcairo2 \
        libasound2 \
        libportaudio2 \
        libpcap0.8t64 \
        libgl1-mesa-dri \
        libegl-mesa0 \
        fonts-dejavu-core \
        fonts-noto-color-emoji \
 && rm -rf /var/lib/apt/lists/*

COPY --from=uv /uv /usr/local/bin/uv
COPY --from=build /opt/python /opt/python
COPY --from=build /opt/lattice /opt/lattice
# The instrument's working directory: its presets, and lattice-config.json once written.
COPY py/presets /var/lib/lattice/presets
COPY embedded/rc.xml embedded/autostart /etc/xdg/labwc/
COPY embedded/kanshi.config /etc/xdg/kanshi/config

# Root with the devices passed in, so libseat opens them directly.
ENV LIBSEAT_BACKEND=noop \
    XDG_RUNTIME_DIR=/run/xdg
RUN mkdir -m 0700 /run/xdg

WORKDIR /var/lib/lattice
# The root shell on the display, which runs the instrument as its child.
# The gateway on the bridge only, which carries both Ethernet and USB (see lattice-connectivity).
CMD ["labwc", "-S", "uv run --project /opt/lattice --no-sync -m pylattice.root --full-screen --gateway-iface br0"]
