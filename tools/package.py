"""Build from an explicit file list. Never archive a developer's working tree."""
import argparse
from hashlib import sha256
from pathlib import Path
import subprocess
import tempfile
import tomllib
import zipfile

ROOT = Path(__file__).resolve().parents[1]
RUNTIME = (
    "plugin.toml", "main.py", "game_window.py", "games.py", "detection.py", "profiles.py", "session_memory.py",
    "requirements.txt", "requirements.lock", "LICENSE", "README.md", "icon.svg",
    "locales.lock.json", "locales/en.json", "locales/ru.json",
)
SOURCE = RUNTIME + (
    ".gitignore", ".gitattributes", ".github/workflows/release.yml",
    "tools/package.py", "build.ps1", "test_detection.py", "test_plugin.py",
    "PUBLISHING.md", "CHANGELOG.md",
)


def build(cli):
    meta = tomllib.loads((ROOT / "plugin.toml").read_text(encoding="utf-8"))["plugin"]
    name = f"{meta['id']}-{meta['version']}"
    output = ROOT / "dist"
    output.mkdir(exist_ok=True)
    bundle = output / f"{name}-windows-x64.astraplugin"
    source = output / f"{name}-source.zip"

    def run(*args):
        subprocess.run([cli, *args], cwd=ROOT, check=True)

    run("check", "--strict")
    with tempfile.TemporaryDirectory() as temp:
        stage = Path(temp)
        for file in RUNTIME:
            (stage / file).parent.mkdir(exist_ok=True, parents=True)
            (stage / file).write_bytes((ROOT / file).read_bytes().replace(b"\r\n", b"\n"))
        run("build", stage, "--target", "windows-x64", "--reproducible", "--no-sign", "-o", bundle)
    run("verify", bundle)
    with zipfile.ZipFile(bundle) as archive:
        if sorted(archive.namelist()) != sorted((*RUNTIME, "MANIFEST.json")):
            raise ValueError("Unexpected package contents")
        for file in RUNTIME:
            expected = (ROOT / file).read_bytes().replace(b"\r\n", b"\n")
            actual = archive.read(file).replace(b"\r\n", b"\n")
            if file == "plugin.toml":
                manifest = tomllib.loads(expected.decode())
                manifest["bundle"] = {"schema": "astra.bundle/2", "target": "windows-x64"}
                if tomllib.loads(actual.decode()) != manifest:
                    raise ValueError("Unexpected manifest change during packaging")
            elif actual != expected:
                raise ValueError(f"{file} changed during packaging. Check dependencies and CLI version.")
    with zipfile.ZipFile(source, "w") as archive:
        for file in sorted(SOURCE):
            data = (ROOT / file).read_bytes().replace(b"\r\n", b"\n")
            archive.writestr(zipfile.ZipInfo(file), data, zipfile.ZIP_DEFLATED)
    checksums = "".join(f"{sha256(p.read_bytes()).hexdigest()}  {p.name}\n" for p in (bundle, source))
    (output / "SHA256SUMS.txt").write_text(checksums, encoding="ascii", newline="\n")
    print(checksums)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--cli", default="astra-plugin")
    build(parser.parse_args().cli)
