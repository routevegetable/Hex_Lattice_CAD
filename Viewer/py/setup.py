"""Compiles the per-frame modules with Cython; everything else in pyproject.toml."""
from glob import glob

from Cython.Build import cythonize
from setuptools import Extension, setup

SOURCES = [
    "pylattice/graph.py",
    "pylattice/frame.py",
    "pylattice/lattice_writer.py",
    "pylattice/examples/tempo.py",
    "pylattice/examples/colors.py",
    "pylattice/fields/*.py",
    "pylattice/effects/*.py",
    "pylattice/instrument/fields.py",
]

# Named from the path, since fields, effects and instrument have no
# __init__.py for Cython to work the package out from.
extensions = [Extension(path[:-3].replace("/", "."), [path])
              for pattern in SOURCES for path in sorted(glob(pattern))]

setup(
    ext_modules=cythonize(
        extensions,
        # Annotations are left as Python ones, not read as C types.
        compiler_directives={"language_level": 3, "annotation_typing": False},
        # The generated C goes under build/, not beside the source.
        build_dir="build/cython",
        nthreads=8,
    ),
    options={"build_ext": {"parallel": 8}},
)
