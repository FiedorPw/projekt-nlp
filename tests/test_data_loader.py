import hashlib
import zipfile
from pathlib import Path

import pytest

from projekt_nlp import data_loader
from projekt_nlp.data_loader import SNAPSHOT_NAME, DataError, ensure_data, sha256_of

DB = b"pretend this is a 275 MB SQLite database"
DB_SHA = hashlib.sha256(DB).hexdigest()
TOP = "mpzp-snapshot-warszawa"


def make_zip(path: Path, files: dict[str, bytes]) -> Path:
    with zipfile.ZipFile(path, "w") as zf:
        for name, data in files.items():
            zf.writestr(name, data)
    return path


@pytest.fixture
def snapshot_zip(tmp_path: Path) -> Path:
    return make_zip(
        tmp_path / "snapshot.zip",
        {
            f"{TOP}/{SNAPSHOT_NAME}": DB,
            f"{TOP}/catalog.json": b"{}",
            f"{TOP}/README.md": b"# readme",
            f"{TOP}/export_snapshot.py": b"print('not needed')",
            f"{TOP}/txt/1.txt": b"uchwala 1",
            # What Finder adds when it zips a folder; must be ignored, not break folder stripping.
            "__MACOSX/._catalog.json": b"junk",
            f"{TOP}/.DS_Store": b"junk",
        },
    )


def test_unpacks_flat_and_verifies(snapshot_zip: Path, tmp_path: Path):
    data = tmp_path / "data"
    db = ensure_data(str(snapshot_zip), data, DB_SHA)

    assert db == data / SNAPSHOT_NAME and db.read_bytes() == DB
    assert (data / "catalog.json").exists() and (data / "README.md").exists()
    # txt/ is opt-in and the export script is never needed
    assert not (data / "txt").exists() and not (data / "export_snapshot.py").exists()
    assert not list(data.glob("*.part"))


def test_txt_is_unpacked_on_request(snapshot_zip: Path, tmp_path: Path):
    data = tmp_path / "data"
    ensure_data(str(snapshot_zip), data, DB_SHA, with_txt=True)
    assert (data / "txt" / "1.txt").read_bytes() == b"uchwala 1"


def test_zip_without_top_level_folder(tmp_path: Path):
    zip_path = make_zip(tmp_path / "flat.zip", {SNAPSHOT_NAME: DB})
    db = ensure_data(str(zip_path), tmp_path / "data", DB_SHA)
    assert db.read_bytes() == DB


def test_wrong_checksum_is_refused_and_keeps_the_existing_database(snapshot_zip: Path, tmp_path: Path):
    data = tmp_path / "data"
    data.mkdir()
    (data / SNAPSHOT_NAME).write_bytes(b"older but working copy")

    with pytest.raises(DataError, match="checksum"):
        ensure_data(str(snapshot_zip), data, "0" * 64)

    assert (data / SNAPSHOT_NAME).read_bytes() == b"older but working copy"
    assert not list(data.glob("*.part"))


def test_up_to_date_data_needs_no_source(snapshot_zip: Path, tmp_path: Path):
    data = tmp_path / "data"
    ensure_data(str(snapshot_zip), data, DB_SHA)
    # Second run with DATA_ZIP unset: nothing to do, so no error.
    assert ensure_data("", data, DB_SHA) == data / SNAPSHOT_NAME


def test_force_unpacks_again(snapshot_zip: Path, tmp_path: Path):
    data = tmp_path / "data"
    ensure_data(str(snapshot_zip), data, DB_SHA)
    (data / "catalog.json").write_bytes(b"tampered")
    ensure_data(str(snapshot_zip), data, DB_SHA, force=True)
    assert (data / "catalog.json").read_bytes() == b"{}"


def test_with_txt_unpacks_even_when_the_database_is_current(snapshot_zip: Path, tmp_path: Path):
    data = tmp_path / "data"
    ensure_data(str(snapshot_zip), data, DB_SHA)
    ensure_data(str(snapshot_zip), data, DB_SHA, with_txt=True)
    assert (data / "txt" / "1.txt").exists()


def test_missing_env_value_explains_what_to_do(tmp_path: Path):
    with pytest.raises(DataError, match="DATA_ZIP is not set"):
        ensure_data("  ", tmp_path / "data", DB_SHA)


def test_missing_local_file(tmp_path: Path):
    with pytest.raises(DataError, match="does not exist"):
        ensure_data(str(tmp_path / "nope.zip"), tmp_path / "data", DB_SHA)


def test_not_a_zip_hints_at_drive_sharing(tmp_path: Path):
    html = tmp_path / "login.zip"
    html.write_text("<html>Sign in to Google</html>")
    with pytest.raises(DataError, match="anyone with the link"):
        ensure_data(str(html), tmp_path / "data", DB_SHA)


@pytest.mark.parametrize("evil", ["../outside.txt", "/tmp/outside.txt", f"{TOP}/../../outside.txt"])
def test_zip_slip_is_refused(tmp_path: Path, evil: str):
    zip_path = make_zip(tmp_path / "evil.zip", {f"{TOP}/{SNAPSHOT_NAME}": DB, evil: b"pwned"})
    with pytest.raises(DataError, match="unsafe path"):
        ensure_data(str(zip_path), tmp_path / "data", DB_SHA)
    assert not (tmp_path / "outside.txt").exists()
    # Refused as a whole: nothing was unpacked before the check.
    assert not (tmp_path / "data" / SNAPSHOT_NAME).exists()


def test_archive_without_the_database(tmp_path: Path):
    zip_path = make_zip(tmp_path / "empty.zip", {f"{TOP}/README.md": b"x"})
    with pytest.raises(DataError, match="not found in the archive"):
        ensure_data(str(zip_path), tmp_path / "data", DB_SHA)


def test_drive_link_goes_through_gdown(snapshot_zip: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    calls = []

    # Same signature as the real gdown.download (checked below), so a wrong keyword fails here too.
    def fake_download(url=None, output=None, quiet=False):
        calls.append(url)
        Path(output).write_bytes(snapshot_zip.read_bytes())
        return output

    import gdown

    monkeypatch.setattr(gdown, "download", fake_download)
    url = "https://drive.google.com/file/d/abc123/view?usp=sharing"
    db = ensure_data(url, tmp_path / "data", DB_SHA)

    assert calls == [url] and db.read_bytes() == DB


def test_loader_only_uses_parameters_the_real_gdown_has():
    import inspect

    import gdown

    # The loader passes url, output and quiet; guard against gdown renaming or dropping them.
    assert {"url", "output", "quiet"} <= set(inspect.signature(gdown.download).parameters)


def test_failed_drive_download_has_a_readable_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    import gdown

    monkeypatch.setattr(gdown, "download", lambda *a, **k: None)
    with pytest.raises(DataError, match="download from Drive failed"):
        ensure_data("https://drive.google.com/file/d/x/view", tmp_path / "data", DB_SHA)


def test_cli_exits_with_the_message(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv(data_loader.ENV_VAR, raising=False)
    monkeypatch.setattr(data_loader, "ensure_data", lambda *a, **k: (_ for _ in ()).throw(DataError("boom")))
    with pytest.raises(SystemExit, match="fetch-data: boom"):
        data_loader.main([])


def test_sha256_of(tmp_path: Path):
    f = tmp_path / "x"
    f.write_bytes(DB)
    assert sha256_of(f) == DB_SHA
