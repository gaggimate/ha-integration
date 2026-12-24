"""Run snapshot tests against a local Core environment without modifying Core."""

import os
import sys
import tempfile
from pathlib import Path
from shutil import copyfile, copytree

import homeassistant.components as components
import pytest

root = Path(__file__).resolve().parent
assert components.__file__ is not None
core = Path(components.__file__).resolve().parents[2]
sys.path.insert(0, str(root.parent / "src"))
with tempfile.TemporaryDirectory(dir=root) as tmp:
    os.environ["TMPDIR"] = tempfile.tempdir = tmp
    package = copytree(root / "homeassistant/components/gaggimate", Path(tmp) / "gaggimate")
    (package / "translations").mkdir(exist_ok=True)
    copyfile(package / "strings.json", package / "translations/en.json")
    components.__path__.insert(0, tmp)
    import gaggimate_client as client

    coverage = None
    if "--adapter-coverage" in sys.argv:
        from coverage import Coverage

        sys.argv.remove("--adapter-coverage")
        coverage = Coverage(source=[str(package)], branch=True, config_file=False, data_file=None)
        coverage.start()

    import homeassistant.components.gaggimate as adapter

    assert adapter.__file__ and Path(adapter.__file__).parent == package
    assert client.__file__ and Path(client.__file__).parent == root.parent / "src/gaggimate_client"
    result = pytest.main(
        [
            "-c",
            str(core / "pyproject.toml"),
            "-p",
            "no:cacheprovider",
            "-p",
            "no:sugar",
            "--tb=short",
            str(root / "tests/components/gaggimate"),
            *sys.argv[1:],
        ]
    )
    if coverage is not None:
        coverage.stop()
        total = coverage.report(show_missing=True, precision=2)
        flow = coverage.report(
            morfs=[str(package / "config_flow.py")], show_missing=True, precision=2
        )
        if result == pytest.ExitCode.OK and (total < 95 or flow < 100):
            result = pytest.ExitCode.TESTS_FAILED
    raise SystemExit(result)
