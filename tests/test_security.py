from pathlib import Path

import pytest

from drop.security import RateLimiter, UnsafePath, check_relpath, clean_name, clean_relpath, safe_resolve, unique_path


@pytest.mark.parametrize("raw,expected", [
    ("hello.txt", "hello.txt"),
    ('a<b>c:d"e|f?g*h.txt', "a_b_c_d_e_f_g_h.txt"),
    ("CON", "_CON"),
    ("con.txt", "_con.txt"),
    ("NUL.tar.gz", "_NUL.tar.gz"),
    ("COM1.log", "_COM1.log"),
    ("LPT9", "_LPT9"),
    ("CONSOLE.txt", "CONSOLE.txt"),
    ("..", "file"),
    (".", "file"),
    ("", "file"),
    ("trailing dots...", "trailing dots"),
    ("  spaced  ", "spaced"),
    ("tab\there\x00.txt", "tab_here_.txt"),
    ("Привет мир.txt", "Привет мир.txt"),
    ("日本語ファイル.pdf", "日本語ファイル.pdf"),
    ("emoji 🎉.png", "emoji 🎉.png"),
])
def test_clean_name(raw, expected):
    assert clean_name(raw) == expected


def test_clean_name_long_keeps_extension():
    n = clean_name("x" * 400 + ".mp4")
    assert n.endswith(".mp4") and len(n.encode()) <= 240


@pytest.mark.parametrize("bad", [
    "../evil.txt", "..\\evil.txt", "a/../../evil", "a\\..\\..\\evil", "/etc/passwd", "\\\\server\\share\\x",
    "C:\\Windows\\win.ini", "c:/x", "a/\x00b",
])
def test_clean_relpath_rejects_traversal(bad):
    with pytest.raises(UnsafePath):
        clean_relpath(bad)


def test_clean_relpath_sanitizes_parts():
    assert clean_relpath("Photos/2024/CON.jpg") == ["Photos", "2024", "_CON.jpg"]
    assert clean_relpath("a\\b\\c.txt") == ["a", "b", "c.txt"]
    assert clean_relpath("./a//b/") == ["a", "b"]


@pytest.mark.parametrize("bad", ["..", "../x", "a/../..", "/abs", "C:/x", "a/b:c"])
def test_check_relpath_rejects(bad):
    with pytest.raises(UnsafePath):
        check_relpath(bad)


def test_safe_resolve_stays_inside(tmp_path):
    root = tmp_path / "root"
    (root / "sub").mkdir(parents=True)
    assert safe_resolve(root, "sub") == (root / "sub").resolve()
    assert safe_resolve(root, "") == root.resolve()
    with pytest.raises(UnsafePath):
        safe_resolve(root, "../outside")
    with pytest.raises(UnsafePath):
        safe_resolve(root, ["..", "x"])


def test_safe_resolve_blocks_symlink_escape(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    outside = tmp_path / "secret"
    outside.mkdir()
    link = root / "link"
    try:
        link.symlink_to(outside, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks not permitted on this system")
    with pytest.raises(UnsafePath):
        safe_resolve(root, "link")


def test_unique_path(tmp_path):
    (tmp_path / "a.txt").write_text("1")
    assert unique_path(tmp_path, "a.txt").name == "a (1).txt"
    (tmp_path / "a (1).txt").write_text("1")
    assert unique_path(tmp_path, "a.txt").name == "a (2).txt"
    (tmp_path / "noext").write_text("1")
    assert unique_path(tmp_path, "noext").name == "noext (1)"
    (tmp_path / ".hidden").write_text("1")
    assert unique_path(tmp_path, ".hidden").name == ".hidden (1)"
    assert unique_path(tmp_path, "new.txt") == Path(tmp_path / "new.txt")


def test_rate_limiter():
    now = [0.0]
    rl = RateLimiter(max_fails=3, lockout=60, clock=lambda: now[0])
    for _ in range(2):
        rl.fail("ip")
    assert rl.locked("ip") == 0
    rl.fail("ip")
    assert rl.locked("ip") == pytest.approx(60)
    now[0] = 59
    assert rl.locked("ip") > 0
    now[0] = 61
    assert rl.locked("ip") == 0
    rl.fail("ip")
    assert rl.locked("ip") == 0  # counter reset after lockout ended
