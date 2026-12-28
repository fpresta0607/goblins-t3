"""Build a reproducible, local distribution from an explicit file list."""

from hashlib import sha256
from pathlib import Path
from zipfile import ZipFile, ZipInfo

from install import CORE_FILES, companions, read_package

ROOT = Path(__file__).resolve().parent
NAME = "goblins-0.10.0"
FILES = (
    "LICENSE",
    "README.md",
    "GUIDE.md",
    "assets/flow.svg",
    "assets/lantern.webp",
    "install.py",
    *(f"goblins/{name}" for name in CORE_FILES),
    "companions/pocock/LICENSE",
    "companions/pocock/CATALOG.md",
    "companions/tstack/LICENSE",
    "companions/tstack/CATALOG.md",
    *(
        path.relative_to(ROOT).as_posix()
        for path in companions("all", has_design=True).values()
    ),
)


def build(output):
    core = read_package(ROOT)
    output.mkdir(parents=True, exist_ok=True)
    archive = output / f"{NAME}.zip"
    with ZipFile(archive, "x") as package:
        for name in FILES:
            source = ROOT / name
            if source.resolve() != source or not source.is_file():
                raise ValueError(f"Expected a regular file: {name}")
            entry = ZipInfo(f"{NAME}/{name}")
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            if name.startswith("goblins/"):
                content = core[name.removeprefix("goblins/")]
            elif source.suffix in {".webp", ".png"}:
                content = source.read_bytes()
            else:
                content = source.read_text(encoding="utf-8").encode()
            package.writestr(entry, content)
    checksum = sha256(archive.read_bytes()).hexdigest()
    with archive.with_suffix(".zip.sha256").open(
        "x", encoding="ascii", newline="\n"
    ) as file:
        file.write(f"{checksum}  {archive.name}\n")
    return archive


if __name__ == "__main__":
    print(build(ROOT / "dist"))
