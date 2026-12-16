"""Build native installers on the OS they target; run after building the web studio."""

import argparse
import os
import platform
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

import uv

ROOT = Path(__file__).resolve().parents[1]
VERSION = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))[
    "project"
]["version"]


def build(output, scratch):
    dist = scratch / "dist"
    intermediate = scratch / "build"
    output.mkdir(parents=True, exist_ok=True)
    scratch.mkdir(parents=True, exist_ok=True)
    sysname = platform.system()
    args = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onedir",
        "--windowed",
        "--name",
        "Loomfield",
        "--paths",
        str(ROOT),
        "--distpath",
        str(dist),
        "--workpath",
        str(intermediate),
        "--specpath",
        str(scratch),
        "--add-data",
        str(ROOT / "loomfield" / "static") + os.pathsep + "loomfield/static",
        "--add-data",
        str(ROOT / "loomfield" / "bundle") + os.pathsep + "loomfield/bundle",
        "--add-binary",
        uv.find_uv_bin() + os.pathsep + "bin",
        "--add-binary",
        str(
            Path(uv.find_uv_bin()).with_name(
                "monty.exe" if os.name == "nt" else "monty"
            )
        )
        + os.pathsep
        + "bin",
        "--collect-submodules",
        "keyring.backends",
        "--collect-submodules",
        "pydantic_monty",
        "--collect-data",
        "botocore",
        "--collect-data",
        "boto3",
        str(ROOT / "packaging" / "desktop.py"),
    ]
    subprocess.run(args, check=True)
    if sysname == "Linux":
        stage = scratch / "deb"
        app = stage / "opt" / "loomfield"
        shutil.copytree(dist / "Loomfield", app, dirs_exist_ok=True)
        control = stage / "DEBIAN"
        control.mkdir(exist_ok=True)
        arch = subprocess.check_output(
            ["dpkg", "--print-architecture"], text=True
        ).strip()
        (control / "control").write_text(
            f"Package: loomfield-studio\nVersion: {VERSION.replace('a', '~alpha')}\nSection: utils\nPriority: optional\nArchitecture: {arch}\nMaintainer: Loomfield contributors\nDescription: Local agent project studio and native framework exporter\n"
        )
        entries = stage / "usr/share/applications"
        entries.mkdir(parents=True, exist_ok=True)
        (entries / "loomfield.desktop").write_text(
            "[Desktop Entry]\nName=Loomfield Studio\nExec=/opt/loomfield/Loomfield\nType=Application\nTerminal=false\nCategories=Development;Office;\n"
        )
        subprocess.run(
            [
                "dpkg-deb",
                "--build",
                "--root-owner-group",
                "-Zxz",
                "-z2",
                str(stage),
                str(output / f"Loomfield-{VERSION}-{arch}.deb"),
            ],
            check=True,
        )
    elif sysname == "Darwin":
        subprocess.run(
            [
                "pkgbuild",
                "--component",
                str(dist / "Loomfield.app"),
                "--install-location",
                "/Applications",
                "--identifier",
                "studio.loomfield.desktop",
                "--version",
                VERSION,
                str(output / f"Loomfield-{VERSION}-{platform.machine()}.pkg"),
            ],
            check=True,
        )
    elif sysname == "Windows":
        compiler = shutil.which("ISCC") or str(
            Path(os.environ.get("ProgramFiles(x86)", "C:/Program Files (x86)"))
            / "Inno Setup 6"
            / "ISCC.exe"
        )
        subprocess.run(
            [
                compiler,
                "/DAppDir=" + str(dist / "Loomfield"),
                "/DAppVersion=" + VERSION,
                "/DOutputDir=" + str(output),
                str(ROOT / "packaging" / "windows.iss"),
            ],
            check=True,
        )
    else:
        raise RuntimeError("Unsupported installer platform")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--scratch", type=Path, required=True)
    args = p.parse_args()
    build(args.output.resolve(), args.scratch.resolve())
