"""Validate built distributions and block unprepared public releases."""

import hashlib
import json
import os
import tarfile
import tomllib
from collections import Counter
from pathlib import Path
from zipfile import ZipFile

from packaging.metadata import Metadata
from packaging.requirements import Requirement
from packaging.specifiers import SpecifierSet
from packaging.version import Version

project = tomllib.loads(Path("pyproject.toml").read_text())["project"]
version = Version(project["version"])
base = f"gaggimate_client-{version}"
wheel = Path(f"dist/{base}-py3-none-any.whl")
sdist = Path(f"dist/{base}.tar.gz")
if set(Path("dist").iterdir()) != {wheel, sdist}:
    raise SystemExit("Expected only the current wheel and sdist; use a clean dist directory")


def check_files(path: Path, names: list[str], expected: set[str]) -> None:
    """Reject missing, extra or duplicate archive members."""
    actual = set(names)
    if len(actual) != len(names):
        raise SystemExit(f"Duplicate members in {path}")
    if actual != expected:
        raise SystemExit(
            f"{path}: missing {sorted(expected - actual)}, unexpected {sorted(actual - expected)}"
        )


def check_metadata(path: Path, data: bytes) -> None:
    """Verify the published package contract, including extra-only dependencies."""
    info = Metadata.from_email(data)
    if info.name != "gaggimate-client" or info.version != version:
        raise SystemExit(f"{path}: incorrect package name or version")
    if info.requires_python != SpecifierSet(project["requires-python"]):
        raise SystemExit(f"{path}: incorrect Python requirement")
    if "Typing :: Typed" not in (info.classifiers or []):
        raise SystemExit(f"{path}: missing typed classifier")
    urls = project["urls"]
    if info.project_urls != urls or urls.get("Source") != urls["Repository"]:
        raise SystemExit(f"{path}: incorrect project URLs or mismatched Source and Repository")
    expected = Counter(Requirement(dep) for dep in project["dependencies"])
    for extra, dependencies in project["optional-dependencies"].items():
        expected.update(Requirement(f"{dep}; extra == '{extra}'") for dep in dependencies)
    if Counter(info.requires_dist or []) != expected:
        raise SystemExit(f"{path}: dependencies differ from pyproject.toml")


package = {p.relative_to("src").as_posix() for p in Path("src/gaggimate_client").rglob("*.py")}
package.add("gaggimate_client/py.typed")
licenses = {p.name for p in Path().glob("LICENSE*") if p.is_file()}
metadata = {"METADATA", "WHEEL", "RECORD"} | {f"licenses/{name}" for name in licenses}
with ZipFile(wheel) as archive:
    check_files(wheel, archive.namelist(), package | {f"{base}.dist-info/{n}" for n in metadata})
    check_metadata(wheel, archive.read(f"{base}.dist-info/METADATA"))

sources = {".gitignore", "README.md", "pyproject.toml", "PKG-INFO"} | licenses
sources.update(f"src/{name}" for name in package)
sources.update(p.as_posix() for p in Path("tests").rglob("*.py"))
with tarfile.open(sdist) as archive:
    if any(not member.isfile() for member in archive):
        raise SystemExit("Expected only regular files in the sdist")
    check_files(sdist, archive.getnames(), {f"{base}/{name}" for name in sources})
    with archive.extractfile(f"{base}/PKG-INFO") as pkg_info:
        check_metadata(sdist, pkg_info.read())

manifest = Path("core-migration/homeassistant/components/gaggimate/manifest.json")
if not manifest.is_file():
    raise SystemExit(f"Missing Core manifest: {manifest}")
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
