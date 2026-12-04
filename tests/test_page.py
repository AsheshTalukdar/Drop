"""Checks on the page itself (drop/static) that catch a broken UI without opening a browser.

The scripts are plain files loaded in order and share one global scope, so a name declared
twice, a missing file, a renamed element id or a missing icon breaks the page at load time.
"""
import re
import shutil
import subprocess
from collections import Counter
from pathlib import Path

import pytest

STATIC = Path(__file__).resolve().parent.parent / "drop" / "static"
INDEX = (STATIC / "index.html").read_text(encoding="utf-8")
SCRIPTS = re.findall(r'<script[^>]+src="/static/([\w.-]+\.js)"', INDEX)
JS = {name: (STATIC / name).read_text(encoding="utf-8") for name in SCRIPTS}
ICONS = set(re.findall(r'<symbol id="([\w-]+)"', (STATIC / "icons.svg").read_text(encoding="utf-8")))


def test_every_file_the_page_loads_exists():
    assert SCRIPTS == ["core.js", "notes.js", "files.js", "uploads.js", "settings.js", "main.js"]
    for ref in re.findall(r'(?:src|href)="/static/([\w./-]+?)(?:#[\w-]+)?"', INDEX):
        assert (STATIC / ref).is_file(), ref


def test_scripts_are_strict_and_deferred():
    for name in SCRIPTS:
        assert re.search(rf'<script src="/static/{re.escape(name)}" defer></script>', INDEX), name
        assert '"use strict";' in JS[name][:400], name


def test_no_top_level_name_is_declared_twice():
    # classic scripts share one global scope: a second `const X` anywhere stops that whole file loading
    decl = re.compile(r"^(?:const|let|var|class|function|async function)\s+([A-Za-z_$][\w$]*)", re.M)
    names = Counter(n for src in JS.values() for n in decl.findall(src))
    assert [n for n, c in names.items() if c > 1] == []


def test_element_ids_used_by_scripts_exist():
    html_ids = set(re.findall(r'\bid="([\w-]+)"', INDEX))
    made_by_js = {i for src in JS.values() for i in re.findall(r'\bid: "([\w-]+)"', src)}
    used = {i for src in JS.values() for i in re.findall(r'\$\("#([\w-]+)"\)', src)}
    assert sorted(used - html_ids - made_by_js) == []


def test_icons_used_exist():
    used = set(re.findall(r'icons\.svg#([\w-]+)', INDEX))
    for src in JS.values():
        used |= set(re.findall(r'icon\("((?:i|ft)-[\w-]+)"', src))
        used |= set(re.findall(r'\bicon: "(i-[\w-]+)"', src))
    assert sorted(used - ICONS) == []


@pytest.mark.skipif(not shutil.which("node"), reason="Node.js not installed")
@pytest.mark.parametrize("name", SCRIPTS)
def test_scripts_parse(name):
    r = subprocess.run(["node", "--check", str(STATIC / name)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
