"""beat-link and the libraries it needs at run time, from Maven Central, which uv
cannot fetch. They go in JAR_DIR, inside the package, so a non-editable install
carries them. Standard library only, and no imports from the package, so it
runs by path before the project is synced.

    python pylattice/dj_link/jars.py
"""

import hashlib
import urllib.request
from pathlib import Path

JAR_DIR = Path(__file__).parent / "jars"
MAVEN = "https://repo1.maven.org/maven2"

# group, artifact, version, sha256
JARS = [
    ("org.deepsymmetry", "beat-link", "8.0.0",
     "b3c11c49429aa973fa6072689cd92f8396b0ebe3cb9a35d76a073d0cd97ed245"),
    ("org.deepsymmetry", "electro", "0.1.4",
     "da695512dca66f1aa8a096affac3dc17b51cdbf1fe5b8eae16fda84e50757bad"),
    ("org.apache.commons", "commons-math3", "3.6.1",
     "1e56d7b058d28b65abd256b8458e3885b674c1d588fa43cd7d1cbb9c7ef2b308"),
    ("org.deepsymmetry", "crate-digger", "0.2.1",
     "68403a26d79c34787b8fd2eb04740cd9310accc4bf0cb7dca366a9d40d8c85ef"),
    ("io.kaitai", "kaitai-struct-runtime", "0.10",
     "6d63f82b3b2166d39767598bc458bad7b546fd76a1bf27aecd33f12cae3e1196"),
    ("org.acplt.remotetea", "remotetea-oncrpc", "1.1.4",
     "e419a656c1bbfab6b96c5c5a8f854c504a038cb5b2d51a084a77791c80f453ac"),
    ("org.apiguardian", "apiguardian-api", "1.1.2",
     "b509448ac506d607319f182537f0b35d71007582ec741832a1f111e5b5b70b38"),
    ("org.slf4j", "slf4j-api", "1.7.36",
     "d3ef575e3e4979678dc01bf1dcce51021493b4d11fb7f1be8ad982877c16a1c0"),
    # beat-link's log, to stderr.
    ("org.slf4j", "slf4j-simple", "1.7.36",
     "2f39bed943d624dfa8f4102d0571283a10870b6aa36f197a8a506f147010c10f"),
    ("io.github.willena", "sqlite-jdbc", "3.49.0.0",
     "8240639e54a1270fbc11cd56b5f5f0d0ea4aab839a9b80c791978aef4522e01e"),
]


def path(artifact: str, version: str) -> Path:
    return JAR_DIR / f"{artifact}-{version}.jar"


def classpath() -> list[str]:
    return [str(path(artifact, version)) for _, artifact, version, _ in JARS]


def main():
    JAR_DIR.mkdir(exist_ok=True)
    for group, artifact, version, sha256 in JARS:
        jar = path(artifact, version)
        if jar.exists() and hashlib.sha256(jar.read_bytes()).hexdigest() == sha256:
            continue
        url = f"{MAVEN}/{group.replace('.', '/')}/{artifact}/{version}/{jar.name}"
        data = urllib.request.urlopen(url).read()
        if hashlib.sha256(data).hexdigest() != sha256:
            raise SystemExit(f"{url}: sha256 does not match")
        jar.write_bytes(data)
        print(f"fetched {jar.name}", flush=True)


if __name__ == "__main__":
    main()
