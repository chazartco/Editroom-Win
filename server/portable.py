"""Editroom's own project files, to move projects between machines or keep a backup.

  <name>.editroom.json   the project on its own (media stay where they are; good on the same machine)
  <name>.editroom.zip    the project, its media files, what Editroom learned about them (transcripts, scene tags, shot
                         analysis, beats) and any .cube LUTs it uses, so it opens elsewhere ready to edit, nothing re-studied

Both hold {"format": "editroom-project", "version": 1, "project": {...}} (in the zip as project.json).
"""
from __future__ import annotations

import json
import re
import zipfile
from pathlib import Path

from . import analysis, looks, projects
from .ai import speech, tags
from .config import settings

FORMAT = "editroom-project"


def _caches(path: str) -> dict[str, Path]:
    """What Editroom keeps about a file, by kind."""
    return {"transcript": speech.cache_file(path), "tags": tags.cache_file(path),
            "clip": analysis._cache(path, "clip"), "beat": analysis._cache(path, "beat")}


def _clean(p: dict) -> dict:
    p = json.loads(json.dumps(p))
    for a in p.get("assets", []):
        a.pop("status", None)
        a.pop("missing", None)
    return p


def _safe(name: str) -> str:
    return re.sub(r"[^\w\- .()]+", "_", name).strip() or "Untitled"


def to_json(p: dict) -> bytes:
    return json.dumps({"format": FORMAT, "version": 1, "project": _clean(p)}, indent=1).encode()


def to_zip(p: dict, out: Path, media: bool = True) -> Path:
    """Writes the project (and its media, analysis and LUTs) to out."""
    p = _clean(p)
    used_luts = {(c.get("grade") or {}).get("look") for c in p["clips"]} & set(looks.user_luts())
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, allowZip64=True) as z:
        for a in p["assets"]:
            src = Path(a["path"])
            if not src.exists():
                continue
            if media:
                a["file"] = f"media/{a['id']}/{src.name}"
                z.write(src, a["file"], compress_type=zipfile.ZIP_STORED)  # video is compressed already
            for kind, f in _caches(str(src)).items():
                if f.exists():
                    z.write(f, f"analysis/{a['id']}/{kind}.json")
        for lut in used_luts:
            f = looks.USER / (lut[4:] + ".cube")
            if f.exists():
                z.write(f, f"luts/{f.name}")
        z.writestr("project.json", json.dumps({"format": FORMAT, "version": 1, "project": p}, indent=1))
    return out


def _read(path: Path) -> tuple[dict, zipfile.ZipFile | None]:
    if zipfile.is_zipfile(path):
        z = zipfile.ZipFile(path)
        try:
            doc = json.loads(z.read("project.json"))
        except KeyError:
            raise ValueError("That zip has no project.json: it isn't an Editroom project.")
        return doc, z
    try:
        doc = json.loads(Path(path).read_text("utf-8"))
    except Exception:
        raise ValueError("That isn't an Editroom project file (.editroom.json or .editroom.zip).")
    return doc, None


def import_file(path: Path, name: str | None = None) -> dict:
    """A new project from a project file; its media are unpacked into the project's uploads (zip) or found where they
    were (json). Returns the saved project."""
    doc, z = _read(path)
    p = doc.get("project") if isinstance(doc, dict) and doc.get("format") == FORMAT else doc
    if not isinstance(p, dict) or "clips" not in p or "assets" not in p:
        raise ValueError("That isn't an Editroom project file.")
    p = json.loads(json.dumps(p))
    p["id"] = projects.new_id()
    if name:
        p["name"] = name
    dest = Path(settings["upload_dir"]) / p["id"] / "media"
    try:
        if z:
            members = set(z.namelist())
            for a in p["assets"]:
                inner = a.pop("file", None)
                if inner and inner in members:
                    dest.mkdir(parents=True, exist_ok=True)
                    target, k = dest / _safe(Path(inner).name), 2
                    while target.exists():
                        target, k = dest / f"{Path(inner).stem} {k}{Path(inner).suffix}", k + 1
                    with z.open(inner) as src, open(target, "wb") as out:
                        while chunk := src.read(1 << 22):
                            out.write(chunk)
                    a["path"] = str(target.resolve())
                # What was learned about it, filed under the file's new name so nothing is studied again.
                for kind, f in _caches(a["path"]).items():
                    inner = f"analysis/{a['id']}/{kind}.json"
                    if inner in members and not f.exists():
                        f.parent.mkdir(parents=True, exist_ok=True)
                        f.write_bytes(z.read(inner))
            for inner in (m for m in members if m.startswith("luts/") and m.endswith(".cube")):
                f = looks.USER / Path(inner).name
                if not f.exists():
                    f.write_bytes(z.read(inner))
        else:
            for a in p["assets"]:
                a.pop("file", None)
    finally:
        if z:
            z.close()
    for a in p["assets"]:
        if not Path(a["path"]).exists():
            a["missing"] = True
    return projects.save(p)


def filename(p: dict, media: bool) -> str:
    return f"{_safe(p.get('name') or 'Untitled')}.editroom." + ("zip" if media else "json")
