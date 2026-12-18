"""Validate built distributions and block unprepared public releases."""

import hashlib
import json
import os
import tarfile
import tomllib
from pathlib import Path
from zipfile import ZipFile

from packaging.version import Version

project = tomllib.loads(Path("pyproject.toml").read_text())["project"]
version = Version(project["version"])
base = f"gaggimate_client-{version}"
wheel = Path(f"dist/{base}-py3-none-any.whl")
sdist = Path(f"dist/{base}.tar.gz")
if set(Path("dist").iterdir()) != {wheel, sdist}:
    raise SystemExit("Expected only the current wheel and sdist; use a clean dist directory")

with ZipFile(wheel) as archive:
    files = set(archive.namelist())
    if "gaggimate_client/py.typed" not in files or any(
        not name.startswith(("gaggimate_client/", f"{base}.dist-info/")) for name in files
    ):
        raise SystemExit("Missing py.typed or unexpected wheel contents")
with tarfile.open(sdist) as archive:
    if any("core-migration" in Path(name).parts for name in archive.getnames()):
        raise SystemExit("Core snapshot must not ship in the sdist")

manifest = Path("core-migration/homeassistant/components/gaggimate/manifest.json")
if manifest.exists():
    pin = f"gaggimate-client=={version}"
    if pin not in json.loads(manifest.read_text())["requirements"]:
        raise SystemExit("Update the Core manifest to match the client")

if os.getenv("GITHUB_EVENT_NAME") == "release":
    if (
        version.base_version != str(version)
        or version.epoch
        or len(version.release) != 3
        or os.environ["GITHUB_REF"] != f"refs/tags/v{version}"
    ):
        raise SystemExit("Only matching stable vX.Y.Z releases are eligible for publication")
    if not project.get("license") or not Path("LICENSE").is_file():
        raise SystemExit("Confirm the project license and add LICENSE before publishing")
    if not (project.get("authors") or project.get("maintainers")):
        raise SystemExit("Confirm authors or maintainers before publishing")
    repo = os.environ["GITHUB_REPOSITORY"]
    if project["urls"]["Repository"].lower() != f"https://github.com/{repo}".lower():
        raise SystemExit("Package repository URL must match the publishing repository")

# Pin the exact local artifact for the offline installation test, outside dist/.
print(f"{wheel.as_posix()} --hash=sha256:{hashlib.sha256(wheel.read_bytes()).hexdigest()}")
