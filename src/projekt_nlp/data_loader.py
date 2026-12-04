"""Fetch the frozen MPZP snapshot into data/.

The snapshot (SQLite plus resolution texts, ~76 MB zipped) is too big for git and not ours to
publish, so it lives as a ZIP on Google Drive. DATA_ZIP in .env points at it:

    DATA_ZIP=https://drive.google.com/file/d/<id>/view?usp=sharing   # shared with "anyone with the link"
    DATA_ZIP=~/Downloads/mpzp-snapshot-warszawa-2026-11-20.zip       # or a local file

    uv run fetch-data              # download, verify, unpack (does nothing if already up to date)
    uv run fetch-data --force      # download and unpack again
    uv run fetch-data --with-txt   # also unpack txt/ (same texts as the table uchwaly_tekst)

The SQLite file is checked against data.sqlite_sha256 from config.yaml, so both of us always work
on byte-identical data.
"""

import argparse
import hashlib
import os
import shutil
import sys
import tempfile
import zipfile
from pathlib import Path, PurePosixPath

SNAPSHOT_NAME = "mpzp_warszawa.sqlite"
ENV_VAR = "DATA_ZIP"
# Unpacked by default. txt/ is opt-in: it duplicates the table uchwaly_tekst and weighs 223 MB.
_DEFAULT_FILES = {SNAPSHOT_NAME, "catalog.json", "README.md"}


class DataError(RuntimeError):
    """Anything that stops the data from being fetched; the message is meant for the user."""


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        # 1 MiB chunks keep memory flat for the 275 MB database.
        for chunk in iter(lambda: f.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _members(zf: zipfile.ZipFile, with_txt: bool) -> list[tuple[zipfile.ZipInfo, PurePosixPath]]:
    """Choose what to unpack, with paths relative to data/. Rejects archives that escape data/."""
    entries = []
    for info in zf.infolist():
        parts = PurePosixPath(info.filename).parts
        # Finder adds resource-fork copies and .DS_Store when it zips a folder; they are noise.
        if info.is_dir() or not parts or parts[0] == "__MACOSX" or parts[-1] == ".DS_Store":
            continue
        entries.append((info, parts))

    # The ZIP was made from the folder mpzp-snapshot-warszawa/, so drop that single top-level folder.
    strip = 1 if entries and all(len(p) > 1 and p[0] == entries[0][1][0] for _, p in entries) else 0

    chosen = []
    for info, parts in entries:
        rel = PurePosixPath(*parts[strip:])
        # Zip-slip guard: an absolute path or '..' would write outside data/. Checked for every
        # entry, also the ones we skip, because a hostile archive should be refused as a whole.
        if rel.is_absolute() or ".." in rel.parts:
            raise DataError(f"unsafe path in the archive: {info.filename}")
        if rel.as_posix() in _DEFAULT_FILES or (with_txt and rel.parts[0] == "txt"):
            chosen.append((info, rel))
    # The database first: if its checksum is wrong we stop before touching anything else.
    chosen.sort(key=lambda item: item[1].as_posix() != SNAPSHOT_NAME)
    return chosen


def unpack(zip_path: Path, data_dir: Path, expected_sha: str, *, with_txt: bool = False) -> None:
    try:
        zf = zipfile.ZipFile(zip_path)
    except zipfile.BadZipFile as e:
        raise DataError(
            f"{zip_path.name} is not a ZIP file. If it was downloaded from Drive, the link is probably "
            "not shared as 'anyone with the link' and Drive returned a web page instead."
        ) from e

    with zf:
        members = _members(zf, with_txt)
        if not any(rel.as_posix() == SNAPSHOT_NAME for _, rel in members):
            raise DataError(f"{SNAPSHOT_NAME} not found in the archive")
        data_root = data_dir.resolve()
        for info, rel in members:
            target = data_dir / rel.as_posix()
            if not target.resolve().is_relative_to(data_root):
                raise DataError(f"unsafe path in the archive: {info.filename}")
            target.parent.mkdir(parents=True, exist_ok=True)
            # Write next to the target and move it into place at the end, so a failed or
            # interrupted run never leaves a half-written file under the real name.
            part = target.with_name(target.name + ".part")
            with zf.open(info) as src, open(part, "wb") as dst:
                shutil.copyfileobj(src, dst)
            if rel.as_posix() == SNAPSHOT_NAME:
                actual = sha256_of(part)
                if actual != expected_sha:
                    part.unlink()
                    raise DataError(
                        f"checksum of {SNAPSHOT_NAME} does not match config.yaml "
                        f"(expected {expected_sha[:12]}…, got {actual[:12]}…). "
                        "Is DATA_ZIP an older or different snapshot?"
                    )
            os.replace(part, target)


def _download(url: str, dest: Path) -> Path:
    import gdown  # imported here: only the Drive path needs it, local ZIPs and tests do not

    # gdown extracts the file id from a normal share link by itself and also gets past Drive's
    # "file too large to scan for viruses" confirmation page.
    result = gdown.download(url, str(dest), quiet=False)
    if result is None or not dest.exists():
        raise DataError(
            "download from Drive failed. Check DATA_ZIP and that the file is shared as "
            "'anyone with the link' (Drive limits downloads of popular files for a day or so)."
        )
    return dest


def ensure_data(
    source: str, data_dir: Path, expected_sha: str, *, force: bool = False, with_txt: bool = False
) -> Path:
    """Make data/ contain the verified snapshot and return the path of the SQLite file."""
    db = data_dir / SNAPSHOT_NAME
    txt_ok = not with_txt or (data_dir / "txt").is_dir()
    if not force and txt_ok and db.exists() and sha256_of(db) == expected_sha:
        return db

    source = source.strip()
    if not source:
        raise DataError(f"{ENV_VAR} is not set. Put the Drive link (or a local ZIP path) in .env.")

    if source.startswith(("http://", "https://")):
        with tempfile.TemporaryDirectory() as tmp:
            zip_path = _download(source, Path(tmp) / "snapshot.zip")
            unpack(zip_path, data_dir, expected_sha, with_txt=with_txt)
    else:
        zip_path = Path(source).expanduser()
        if not zip_path.is_file():
            raise DataError(f"{ENV_VAR} points at a file that does not exist: {zip_path}")
        unpack(zip_path, data_dir, expected_sha, with_txt=with_txt)
    return db


def main(argv: list[str] | None = None) -> None:
    # Imported here so that the loader's pure functions stay importable without config.yaml.
    from projekt_nlp.config import load_config

    ap = argparse.ArgumentParser(description="Fetch the frozen MPZP snapshot into data/.")
    ap.add_argument("--force", action="store_true", help="download and unpack even if data/ is up to date")
    ap.add_argument("--with-txt", action="store_true", help="also unpack txt/ (223 MB)")
    args = ap.parse_args(argv)

    cfg = load_config()
    try:
        db = ensure_data(
            os.environ.get(ENV_VAR, ""),
            cfg.paths.snapshot_db.parent,
            cfg.data.sqlite_sha256,
            force=args.force,
            with_txt=args.with_txt,
        )
    except DataError as e:
        sys.exit(f"fetch-data: {e}")
    print(f"OK: {db} ({db.stat().st_size / 1e6:.0f} MB, checksum matches config.yaml)")
