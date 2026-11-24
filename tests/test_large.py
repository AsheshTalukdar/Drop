"""Large-file tests: prove memory stays low while streaming GBs.

Sizes: DROP_BIG_MB (default 2048) for download/zip of a sparse file,
DROP_UPLOAD_MB (default 512) for the chunked upload. Set DROP_SKIP_SLOW=1 to skip.
"""
import os
import tracemalloc
import zipfile
from pathlib import Path

import pytest

pytestmark = [pytest.mark.slow,
              pytest.mark.skipif(os.environ.get("DROP_SKIP_SLOW") == "1", reason="slow tests skipped")]

MB = 1024 * 1024
BIG = int(os.environ.get("DROP_BIG_MB", "2048")) * MB
UP = int(os.environ.get("DROP_UPLOAD_MB", "512")) * MB
LIMIT = 64 * MB  # peak Python allocations allowed while moving GBs


def make_sparse(path: Path, size: int):
    with open(path, "wb") as f:
        f.truncate(size)


@pytest.fixture
def big_shared(tmp_path, settings):
    d = tmp_path / "bigshare"
    d.mkdir()
    make_sparse(d / "huge.iso", BIG)
    settings.update({"shared_dir": str(d)})
    yield d
    (d / "huge.iso").unlink(missing_ok=True)


async def test_big_download_streams(guest, big_shared):
    tracemalloc.start()
    r = await guest.get("/api/shared/dl", params={"p": "huge.iso"})
    assert int(r.headers["Content-Length"]) == BIG
    n = 0
    async for chunk in r.content.iter_chunked(4 * MB):
        n += len(chunk)
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    assert n == BIG
    assert peak < LIMIT, f"peak {peak / MB:.1f} MB"


async def test_big_zip_streams(guest, big_shared, tmp_path):
    out = tmp_path / "out.zip"
    tracemalloc.start()
    r = await guest.get("/api/shared/zip", params={"p": "huge.iso"})
    with open(out, "wb") as f:
        async for chunk in r.content.iter_chunked(4 * MB):
            f.write(chunk)
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    assert peak < LIMIT, f"peak {peak / MB:.1f} MB"
    with zipfile.ZipFile(out) as z:
        info = z.getinfo("huge.iso")
        assert info.file_size == BIG and info.compress_type == zipfile.ZIP_STORED
        # check the tail of the stored data is readable (proves zip64 offsets are right)
        with z.open(info) as f:
            f.seek(BIG - 10)
            assert f.read() == b"\0" * 10
    out.unlink()


async def test_big_chunked_upload(guest, settings):
    chunk = 8 * MB
    zeros = bytes(chunk)
    r = await guest.post("/api/upload/init", json={"path": "big.bin", "size": UP})
    uid = (await r.json())["id"]
    tracemalloc.start()
    off = 0
    while off < UP:
        n = min(chunk, UP - off)
        r = await guest.put(f"/api/upload/{uid}?offset={off}", data=zeros[:n])
        d = await r.json()
        off = d["offset"]
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    assert d["done"]
    dest = Path(settings["storage_dir"]) / "Received" / "big.bin"
    assert dest.stat().st_size == UP
    dest.unlink()
    assert peak < LIMIT, f"peak {peak / MB:.1f} MB"
