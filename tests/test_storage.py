import hashlib

import pytest

from app.services.storage import FileStorage, StoredFile, file_hash

PDF = b"%PDF-1.7\nfake invoice\n%%EOF"


@pytest.fixture
def storage(tmp_path) -> FileStorage:
    return FileStorage(tmp_path / "invoices")


def test_file_hash_is_sha256_hex():
    assert file_hash(PDF) == hashlib.sha256(PDF).hexdigest()
    assert len(file_hash(PDF)) == 64


def test_save_writes_the_file_named_by_its_hash(storage):
    stored = storage.save(PDF)

    digest = hashlib.sha256(PDF).hexdigest()
    assert stored == StoredFile(file_hash=digest, file_path=f"{digest}.pdf")
    assert (storage.root / f"{digest}.pdf").read_bytes() == PDF


def test_save_creates_the_storage_folder(storage):
    assert not storage.root.exists()

    storage.save(PDF)

    assert storage.root.is_dir()


def test_saving_the_same_bytes_twice_keeps_one_file(storage):
    first = storage.save(PDF)
    second = storage.save(PDF)

    assert first == second
    assert len(list(storage.root.iterdir())) == 1


def test_different_bytes_get_different_files(storage):
    first = storage.save(PDF)
    second = storage.save(PDF + b"\n")

    assert first.file_hash != second.file_hash
    assert len(list(storage.root.iterdir())) == 2


def test_no_temp_files_are_left_behind(storage):
    storage.save(PDF)

    assert [path.suffix for path in storage.root.iterdir()] == [".pdf"]


def test_read_returns_the_saved_bytes(storage):
    stored = storage.save(PDF)

    assert storage.read(stored.file_path) == PDF


def test_path_of_rejects_paths_outside_the_storage(storage):
    storage.save(PDF)

    with pytest.raises(ValueError, match="escapes"):
        storage.path_of("../secret.txt")
