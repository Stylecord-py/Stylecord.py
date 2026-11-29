import io, os, mimetypes
from pathlib import Path

class File:
    def __init__(self, fp:str | Path | io.IOBase, filename:str = None, *, spoiler:bool = False, type:str = None):
        self.spoiler = spoiler
        self.type = type or mimetypes.guess_type(filename)[0] or "application/octet-stream"
        self._original_fp = fp
        self._close = False

        if isinstance(fp, (str, Path)):
            path = Path(fp)
            if not path.is_file():
                raise FileNotFoundError(f"The specified file could not be found: {path}")
            
            self.filename = filename or path.name
            self.fp = open(path, "rb")
            self._close = True
        else:
            self.filename = filename or getattr(fp, "name", "unknown.png")
            self.fp = fp

        if self.spoiler and not self.filename.startswith("SPOILER_"):
            self.filename = f"SPOILER_{self.filename}"

    def reset(self):
        if hasattr(self.fp, "seek"):
            self.fp.seek(0)

    def read(self) -> bytes:
        self.reset()
        return self.fp.read()

    def close(self):
        if self._close and hasattr(self.fp, "close"):
            self.fp.close()

    def __enter__(self):
        return self

    def __iter__(self):
        self.reset()
        return self

    def __next__(self) -> bytes:
        chunk = self.fp.read(8192)
        if not chunk:
            raise StopIteration
        return chunk

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.close()