"""
Builds "JOEL Setup.exe", the Windows setup wizard. Works on Windows, and on Linux through Wine.

    python installer/build.py [--source DIR] [--out DIR] [--version X.Y.Z]

The wizard carries everything JOEL needs (Python and all his parts), so installing him needs no downloads.
Only the files listed in WANTED go in: never .env, data/, logs or anything else that belongs to one person.
Needs:  pip install uv
"""
import argparse
import hashlib
import io
import os
import re
import shutil
import struct
import subprocess
import sys
import tarfile
import urllib.request
import zipfile
import zlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
# Fixed versions with their checksums, so a changed download stops the build.
PYTHON = ("https://github.com/astral-sh/python-build-standalone/releases/download/20260718/"
          "cpython-3.12.13%2B20260718-x86_64-pc-windows-msvc-install_only_stripped.tar.gz",
          "0d422a1439ec308e03f47df551bc30f5994727c456e414b026d202bcda9b7c1c")
INNO = ("https://api.nuget.org/v3-flatcontainer/tools.innosetup/6.7.3/tools.innosetup.6.7.3.nupkg",
        "f780898e402ff80612cc8d9fcb8c6e02932bd1cb4c900ffdaa31f9341cfb49f4")

WANTED = ["config.py", "supervisor.py", "run_joel.bat", "requirements.txt", ".env.example", "README.md", "LICENSE",
          "CHANGELOG.md", "SECURITY.md", "app/**/*.py", "app/**/*.html", "assets/*", "hud_web/**/*", "docs/*.md",
          "plugins/**/*", "scripts/*.bat", "data/models/**/*"]
NEVER = re.compile(r"(^|/)(\.env$|\.env\.(?!example)|__pycache__|\.git|.*\.(log|pyc|key|pem|jks|keystore)$)", re.I)
SECRETS = re.compile(r"gsk_\w{20,}|sk-[\w-]{20,}|AIza[\w-]{30,}|gh[pousr]_\w{30,}|xox[abp]-[\w-]{10,}")
EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[a-z]{2,}", re.I)
EMAIL_OK = re.compile(r"@(example|email|company|test|domain)\.|^(you|name|someone|user|git|sample)@|noreply|\.(png|svg|js)$", re.I)
TRIM = ["bin", "Scripts", "numpy/**/tests", "onnxruntime/transformers", "onnxruntime/quantization",
        "onnxruntime/tools", "onnxruntime/datasets", "pythonwin", "win32/Demos", "win32/test", "win32com/demos",
        "win32com/test", "PyWin32.chm", "speech_recognition/pocketsphinx-data", "**/*.lib", "**/*.pyi", "**/__pycache__"]


def fetch(name, source, cache):
    """Download and unpack one tool, once."""
    url, checksum = source
    folder = cache / f"{name}-{checksum[:12]}"
    if not folder.exists():
        print("Downloading", name)
        with urllib.request.urlopen(url) as reply:
            data = reply.read()
        if hashlib.sha256(data).hexdigest() != checksum:
            sys.exit(f"The {name} download isn't the expected file.")
        if data[:2] == b"PK":
            zipfile.ZipFile(io.BytesIO(data)).extractall(folder)
        else:
            tarfile.open(fileobj=io.BytesIO(data)).extractall(folder, filter="data")
    return folder


def copy_app(source, target):
    files = sorted({p for pattern in WANTED for p in source.glob(pattern) if p.is_file()})
    problems = []
    for path in files:
        name = path.relative_to(source).as_posix()
        if NEVER.search(name):
            continue
        text = path.read_bytes().decode("utf-8", errors="ignore")
        if path.suffix not in {".onnx", ".png", ".ico"}:
            problems += [f"{name}: looks like a key" for _ in SECRETS.findall(text)]
            problems += [f"{name}: email address {e}" for e in EMAIL.findall(text) if not EMAIL_OK.search(e)]
        (target / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, target / name)
    if problems:
        sys.exit("Stopped, private details would have gone into the installer:\n  " + "\n  ".join(problems))
    for needed in ("app/joel.py", "supervisor.py", "config.py", "assets/joel.ico"):
        if not (target / needed).exists():
            sys.exit(f"{source} isn't a JOEL folder: {needed} is missing.")


def copy_python(cache, source, target):
    root = fetch("python", PYTHON, cache) / "python"
    unused = shutil.ignore_patterns("site-packages", "nmake", "tix*", "*.lib", "test", "tests", "idlelib", "turtledemo",
                                    "lib2to3", "__pycache__")

    def skip(folder, names):
        # Only the top-level Scripts: Windows ignores case, and Lib/venv/scripts holds what makes JOEL's venv.
        return unused(folder, names) | ({"include", "libs", "Scripts"} if Path(folder) == root else set())

    shutil.copytree(root, target / "python", ignore=skip)
    for needed in ("python.exe", "Lib/venv/scripts/nt/venvlauncher.exe"):
        if not (target / "python" / needed).exists():
            sys.exit(f"Python's {needed} is missing from the files to pack.")
    packages = target / "venv" / "Lib" / "site-packages"

    def install(folder, *what):
        subprocess.run(["uv", "pip", "install", "--quiet", "--python-platform", "x86_64-pc-windows-msvc",
                        "--python-version", "3.12", "--only-binary", ":all:", "--target", str(folder), *what], check=True)

    install(packages, "-r", str(source / "requirements.txt"), "pip")
    for pattern in TRIM:
        for path in list(packages.glob(pattern)):
            shutil.rmtree(path) if path.is_dir() else path.unlink()
    # Compiled now, so the wizard's check and JOEL's first start are quick.
    for folder in (packages, target / "python" / "Lib"):
        subprocess.run(["uv", "run", "--no-project", "--quiet", "--python", "3.12", "python", "-m", "compileall", "-qq",
                        "-j", "0", "--invalidation-mode", "unchecked-hash", "-s", str(target), str(folder)])
    # Microsoft's C++ runtime, which onnxruntime needs and a new PC may not have.
    runtime = cache / "msvc"
    install(runtime, "msvc-runtime")
    found = {p.name.lower(): p for p in runtime.rglob("*.dll")}
    for name in ("msvcp140.dll", "msvcp140_1.dll", "vcruntime140.dll", "vcruntime140_1.dll"):
        shutil.copyfile(found[name], target / "python" / name)


def red_style(inno, target):
    """Inno Setup's dark Windows 11 style, with its blue buttons, ticks and edges in JOEL's red."""
    program = (inno / "tools" / "Compil32.exe").read_bytes()
    mark = b"VCL_STYLE 2.0"
    style = bytearray(zlib.decompressobj().decompress(program[program.index(mark + b"x\x9c") + len(mark):]))
    reds = {}
    for name in re.finditer(rb"(?:[\w.]\0)+?\.\0p\0n\0g\0", bytes(style)):
        start = name.end() + 8
        width, height = struct.unpack("<II", style[name.end():start])
        for i in range(start, start + width * height * 4, 4):
            blue, green, red = pixel = bytes(style[i:i + 3])
            if blue > red + 12 and blue >= green:
                if pixel not in reds:
                    low = min(pixel)
                    reds[pixel] = bytes((low, low + (blue - low) // 40, blue * 232 // 255))
                style[i:i + 3] = reds[pixel]
    target.write_bytes(mark + zlib.compress(bytes(style)))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", type=Path, default=HERE.parent)
    parser.add_argument("--out", type=Path, default=HERE / "output")
    parser.add_argument("--version")
    parser.add_argument("--fast", action="store_true", help="quick, much bigger file, for trying changes")
    args = parser.parse_args()
    source, work = args.source.resolve(), HERE / "work"
    version = args.version or re.search(r"(?m)^## \[(\d[\d.]*)\]",
                                        (source / "CHANGELOG.md").read_text(encoding="utf-8")).group(1)
    cache, payload = work / "cache", work / "payload"
    cache.mkdir(parents=True, exist_ok=True)
    shutil.rmtree(payload, ignore_errors=True)
    copy_app(source, payload)
    copy_python(cache, source, payload)
    inno = fetch("inno", INNO, cache)
    red_style(inno, work / "joel.vsf")
    iscc = [str(inno / "tools/ISCC.exe")]
    path = str
    if os.name != "nt":
        iscc.insert(0, "wine")

        def path(p):
            return "Z:" + str(p).replace("/", "\\")
    subprocess.run([*iscc, "/Qp", f"/DVersion={version}", f"/DWork={path(work)}", f"/O{path(args.out.resolve())}",
                    *(["/DFast"] if args.fast else []), path(HERE / "joel.iss")], check=True)
    print("Built", args.out / "JOEL Setup.exe")


if __name__ == "__main__":
    main()
