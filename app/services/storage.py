import hashlib
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class StoredFile:
    file_hash: str
    file_path: str


def file_hash(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class FileStorage:
    def __init__(self, root: Path) -> None:
        self.root = root

    def save(self, data: bytes) -> StoredFile:
        digest = file_hash(data)
        relative = f"{digest}.pdf"
        target = self.root / relative
        if not target.exists():
            self.root.mkdir(parents=True, exist_ok=True)
            descriptor, temp_name = tempfile.mkstemp(dir=self.root, suffix=".part")
            try:
                with os.fdopen(descriptor, "wb") as temp_file:
                    temp_file.write(data)
                os.replace(temp_name, target)
            except BaseException:
                Path(temp_name).unlink(missing_ok=True)
                raise
        return StoredFile(file_hash=digest, file_path=relative)

    def path_of(self, file_path: str) -> Path:
        path = (self.root / file_path).resolve()
        if not path.is_relative_to(self.root.resolve()):
            raise ValueError(f"Path escapes storage: {file_path}")
        return path

    def read(self, file_path: str) -> bytes:
        return self.path_of(file_path).read_bytes()
