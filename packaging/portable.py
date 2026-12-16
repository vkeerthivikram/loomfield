"""Cross-build a per-user Windows installer and drag-to-install macOS apps.

Each contains the SDK wheel and an upstream, hash-verified uv for its architecture.
First launch provisions Python and the application environment.
"""

import argparse
import hashlib
import json
import os
import plistlib
import shutil
import subprocess
import tempfile
import urllib.request
import zipfile
from pathlib import Path

UV_VERSION = "0.13.10"


def uv_for(tag, folder):
    with urllib.request.urlopen(
        f"https://pypi.org/pypi/uv/{UV_VERSION}/json", timeout=30
    ) as response:
        metadata = json.load(response)
    matched = [
        item
        for item in metadata["urls"]
        if tag in item["filename"] and item["filename"].endswith(".whl")
    ]
    if len(matched) != 1:
        raise ValueError(f"Expected one uv wheel for {tag}")
    item = matched[0]
    dest = folder / item["filename"]
    with urllib.request.urlopen(item["url"], timeout=90) as response:
        dest.write_bytes(response.read())
    if hashlib.sha256(dest.read_bytes()).hexdigest() != item["digests"]["sha256"]:
        raise ValueError("uv archive hash mismatch")
    executable = "uv.exe" if "win" in tag else "uv"
    target = folder / executable
    with zipfile.ZipFile(dest) as archive:
        source = next(
            s for s in archive.namelist() if s.endswith(".data/scripts/" + executable)
        )
        target.write_bytes(archive.read(source))
        licenses = [
            s for s in archive.namelist() if "/licenses/" in s and not s.endswith("/")
        ]
        for s in licenses:
            (folder / Path(s).name).write_bytes(archive.read(s))
    target.chmod(0o755)
    return target


def archive_app(staging, dest):
    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED, compresslevel=5) as z:
        for file in staging.rglob("*"):
            if file.is_file():
                z.write(file, file.relative_to(staging))


def mac(target, arch, wheel, output, work, version):
    with tempfile.TemporaryDirectory(dir=work) as tmp:
        root = Path(tmp)
        source = uv_for(target, root)
        staging = root / "app"
        contents = staging / "Loomfield.app" / "Contents"
        bins = contents / "MacOS"
        res = contents / "Resources"
        bins.mkdir(parents=True)
        res.mkdir()
        shutil.copy2(source, bins / "uv")
        shutil.copy2(wheel, res / wheel.name)
        for license in root.glob("LICENSE*"):
            shutil.copy2(license, res / ("uv-" + license.name))
        launcher = bins / "Loomfield"
        launcher.write_text(
            '#!/bin/sh\nset -eu\nBIN="$(cd "$(dirname "$0")" && pwd)"\nexec "$BIN/uv" tool run --python 3.12 --from "$BIN/../Resources/'
            + wheel.name
            + '" loomfield-desktop\n'
        )
        launcher.chmod(0o755)
        (contents / "Info.plist").write_bytes(
            plistlib.dumps(
                dict(
                    CFBundleIdentifier="studio.loomfield.desktop",
                    CFBundleName="Loomfield",
                    CFBundleExecutable="Loomfield",
                    CFBundlePackageType="APPL",
                    CFBundleVersion=version,
                    CFBundleShortVersionString=version.split("a")[0],
                    LSMinimumSystemVersion="12.0",
                )
            )
        )
        archive_app(staging, output / f"Loomfield-{version}-macOS-{arch}.app.zip")


def windows(wheel, output, work, version):
    with tempfile.TemporaryDirectory(dir=work) as tmp:
        root = Path(tmp)
        uv_for("win_amd64", root)
        shutil.copy2(wheel, root / wheel.name)
        (root / "Open Loomfield.vbs").write_text(
            'Set shell = CreateObject("WScript.Shell")\nSet files = CreateObject("Scripting.FileSystemObject")\nbase = files.GetParentFolderName(WScript.ScriptFullName)\nq = Chr(34)\ncmd = q & base & "\\uv.exe" & q & " tool run --python 3.12 --from " & q & base & "\\'
            + wheel.name
            + '" & q & " loomfield-desktop"\nrc = shell.Run(cmd, 0, True)\nIf rc <> 0 Then MsgBox "Loomfield could not start. Check internet access and the setup guide.", 48, "Loomfield"\n'
        )
        filename = output / f"Loomfield-{version}-Windows-x64-Setup.exe"
        script = r"""Unicode True
Name "Loomfield Studio"
OutFile "@OUTPUT@"
RequestExecutionLevel user
InstallDir "$LOCALAPPDATA\Programs\Loomfield"
Page directory
Page instfiles
UninstPage uninstConfirm
UninstPage instfiles
Section
  SetOutPath "$INSTDIR"
  File "uv.exe"
  File "@WHEEL@"
  File "Open Loomfield.vbs"
  File /nonfatal "LICENSE*"
  WriteUninstaller "$INSTDIR\Uninstall.exe"
  CreateShortcut "$SMPROGRAMS\Loomfield Studio.lnk" "$SYSDIR\wscript.exe" '$\"$INSTDIR\Open Loomfield.vbs$\"'
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\Loomfield" "DisplayName" "Loomfield Studio"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\Loomfield" "UninstallString" '$\"$INSTDIR\Uninstall.exe$\"'
SectionEnd
Section "Uninstall"
  Delete "$SMPROGRAMS\Loomfield Studio.lnk"
  Delete "$INSTDIR\uv.exe"
  Delete "$INSTDIR\Open Loomfield.vbs"
  Delete "$INSTDIR\@WHEEL@"
  Delete "$INSTDIR\LICENSE-MIT"
  Delete "$INSTDIR\LICENSE-APACHE"
  Delete "$INSTDIR\Uninstall.exe"
  RMDir "$INSTDIR"
  DeleteRegKey HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\Loomfield"
SectionEnd
""".replace("@OUTPUT@", str(filename.resolve())).replace("@WHEEL@", wheel.name)
        (root / "setup.nsi").write_text(script)
        subprocess.run(
            [os.environ.get("MAKENSIS", "makensis"), "-V2", "setup.nsi"],
            cwd=root,
            check=True,
        )


def main():
    p = argparse.ArgumentParser()
    p.add_argument("wheel", type=Path)
    p.add_argument("--output", required=True, type=Path)
    p.add_argument("--scratch", required=True, type=Path)
    a = p.parse_args()
    a.output.mkdir(parents=True, exist_ok=True)
    a.scratch.mkdir(parents=True, exist_ok=True)
    version = a.wheel.name.split("-")[1]
    windows(a.wheel.resolve(), a.output.resolve(), a.scratch, version)
    for tag, arch in [("macosx_11_0_arm64", "arm64"), ("macosx_10_12_x86_64", "x64")]:
        mac(tag, arch, a.wheel.resolve(), a.output.resolve(), a.scratch, version)


if __name__ == "__main__":
    main()
