"""Editroom for Windows and the web: the server. Serves the editor to your browser and does the work
(FFmpeg on NVENC/NVDEC, Whisper and SigLIP on CUDA, the language model on Ollama/vLLM)."""
from __future__ import annotations

import asyncio
import json
import shutil
import threading
import time
from pathlib import Path

from fastapi import Body, FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles

from . import analysis, captions, export, fx, generate, jobs, library, looks, magic, planner, portable, projects, textfx, thumbnail, tools
from .ai import eleven, llm, setup, speech, tags as scene
from . import config
from .config import settings

WEB = Path(__file__).resolve().parent.parent / "web"
app = FastAPI(title="Editroom", docs_url="/api/docs")


# ---------------------------------------------------------------- Background AI for each file


def ai_available() -> dict:
    out = {}
    for mod, key in [("faster_whisper", "faster_whisper"), ("transformers", "transformers"), ("open_clip", "open_clip"), ("torch", "torch")]:
        try:
            __import__(mod)
            out[key] = True
        except Exception:
            out[key] = False
    out["speech"] = out["faster_whisper"] or (out["transformers"] and out["torch"])
    out["tags"] = out["open_clip"] and out["torch"]
    return out


_AI = None


def ai() -> dict:
    global _AI
    if _AI is None:
        _AI = ai_available()
    return _AI


def study(a: dict, urgent: bool = False) -> None:
    """Everything Magic and search use, made once per file in the background: transcript, scene tags, shot analysis, beats."""
    library.warm(a)
    p = a["path"]
    if a.get("hasAudio") and ai()["speech"] and speech.cached(p) is None:
        jobs.gpu_lane.submit(p, "transcript", lambda: speech.transcribe(p), urgent)
    if a["kind"] in ("video", "image") and ai()["tags"] and scene.cached(p) is None:
        jobs.gpu_lane.submit(p, "tags", lambda: scene.see(p, a["kind"], a["duration"]))
    if a["kind"] in ("video", "image") and analysis.cached_clip(p) is None:
        jobs.cpu_lane.submit(p, "analysis", lambda: analysis.clip(a))
    if planner.is_song(a) and analysis.cached_music(p) is None:
        jobs.cpu_lane.submit(p, "beats", lambda: analysis.music(a))


def asset_status(a: dict) -> dict:
    p = a["path"]
    st = {"proxy": "ready" if not a.get("needsProxy") or library.proxy_path(a).exists() else None,
          "poster": "ready" if library.poster_path(a).exists() else None,
          "strip": "ready" if library.strip_path(a).exists() else None,
          "wave": "ready" if library.wave_path(a).exists() else None,
          "transcript": "ready" if speech.cached(p) is not None else None,
          "tags": "ready" if scene.cached(p) is not None else None,
          "analysis": "ready" if analysis.cached_clip(p) is not None else None,
          "beats": "ready" if analysis.cached_music(p) is not None else None}
    for k, v in jobs.get_states(p).items():
        if st.get(k) != "ready":
            st[k] = v
    return {k: v for k, v in st.items() if v}


def decorate(project: dict) -> dict:
    for a in project["assets"]:
        library.refresh(a)
        a["status"] = asset_status(a)
        a["missing"] = not Path(a["path"]).exists()
    return project


# ---------------------------------------------------------------- System and settings


@app.get("/api/system")
def system():
    info = tools.system_info()
    info["llm"] = llm.status()
    info["ai"] = ai()
    info["engines"] = {"speech": speech.engine(), "tags": scene.engine()}
    info["data"] = str(settings.path.parent)
    info["queues"] = {n.name: n.q.qsize() for n in (jobs.media_lane, jobs.gpu_lane, jobs.cpu_lane)}
    info["setup"] = setup.STATE
    info["docker"] = tools.in_docker()
    info["gpu_gb"] = round(tools.gpu_memory_gb(), 1)
    return info


@app.on_event("startup")
def start_setup():
    # Find the model server and get the models, in the background; keep looking if there's none yet.
    setup.run()
    setup.watch()


@app.get("/api/setup")
def setup_state():
    return setup.STATE


@app.post("/api/setup/run")
def setup_run(body: dict = Body(default={})):
    """Look again (optionally at one address) and download what's missing."""
    return setup.run(pull_models=body.get("pull"), url=body.get("url") or None)


def _masked(values: dict) -> dict:
    """Settings for the browser: the ElevenLabs key shown only as its last characters."""
    import copy

    out = copy.deepcopy(values)
    mask = lambda k: ("••••" + k[-4:]) if k else ""
    env_mask = lambda k: ("••••" + k[-4:] + " (from .env)") if k else ""
    el_ = out.setdefault("elevenlabs", {})
    el_["api_key"] = env_mask(settings.secret("elevenlabs")) or mask(el_.get("api_key") or "")
    llm_ = out.setdefault("llm", {})
    keys = {k: mask(v) for k, v in (llm_.get("api_keys") or {}).items()}
    for name in config.SECRET_ENV:
        if settings.secret(name) and name != "elevenlabs":
            keys[name] = env_mask(settings.secret(name))
    service = llm_.get("service") or ""
    llm_["api_keys"] = keys
    llm_["api_key"] = keys.get(service) or mask(llm_.get("api_key") or "")
    out["keys_in_env"] = sorted(n for n in config.SECRET_ENV if settings.secret(n))
    return out


@app.get("/api/settings")
def get_settings():
    return _masked(settings.values)


@app.put("/api/settings")
def put_settings(changes: dict = Body(...)):
    el = changes.get("elevenlabs")
    if isinstance(el, dict) and str(el.get("api_key", "")).startswith("••••"):
        el.pop("api_key")  # the masked key came back unchanged
    lm = changes.get("llm")
    if isinstance(lm, dict):
        lm.pop("api_keys", None)  # kept on the server; only the key being typed comes in
        key = lm.pop("api_key", None)
        if key is not None and not str(key).startswith("••••"):
            service = lm.get("service") or settings["llm"].get("service") or "custom"
            keys = dict(settings["llm"].get("api_keys") or {})
            keys[service] = key.strip()
            lm["api_keys"] = keys
            lm["api_key"] = key.strip()
    out = settings.update(changes)
    if "llm" in changes:
        setup.run()  # a new address or model: find it and fetch what's missing
    return _masked(out)


# ---------------------------------------------------------------- Projects


@app.get("/api/projects")
def list_projects():
    return projects.listing()


@app.post("/api/projects")
def create_project(body: dict = Body(default={})):
    p = projects.blank(body.get("name") or "Untitled")
    return projects.save(p)


def _load(pid: str) -> dict:
    try:
        return projects.load(pid)
    except FileNotFoundError:
        raise HTTPException(404, "No such project")


@app.get("/api/projects/{pid}")
def get_project(pid: str):
    p = _load(pid)
    for a in p["assets"]:
        if Path(a["path"]).exists():
            study(a)
    return decorate(p)


@app.put("/api/projects/{pid}")
def put_project(pid: str, project: dict = Body(...)):
    if project.get("id") != pid:
        raise HTTPException(400, "Project id mismatch")
    for a in project.get("assets", []):
        a.pop("status", None)
        a.pop("missing", None)
    kept = projects.keep_new_media(project)
    projects.save(project)
    return {"ok": True, "modified": project["modified"], "kept": [dict(a, status=asset_status(a)) for a in kept]}


@app.delete("/api/projects/{pid}")
def delete_project(pid: str):
    projects.delete(pid)
    return {"ok": True}


# ---------------------------------------------------------------- Media


@app.get("/api/browse")
def browse(path: str | None = None):
    try:
        return library.browse(path)
    except PermissionError as e:
        raise HTTPException(403, str(e))


def _import(pid: str, paths: list[str]) -> dict:
    p = _load(pid)
    have = {a["path"] for a in p["assets"]}
    added, errors = [], []
    for path in paths:
        if not library.allowed(path):
            errors.append(f"{Path(path).name}: outside the media folders in Settings")
            continue
        full = str(Path(path).resolve())
        if full in have:
            continue
        try:
            a = library.read_asset(full)
        except Exception as e:
            errors.append(f"{Path(path).name}: {e}")
            continue
        a["added"] = projects.now()  # (a save from an older copy of the project keeps it: see put_project)
        p["assets"].append(a)
        have.add(full)
        added.append(a)
    projects.save(p)
    for a in added:
        study(a, urgent=True)
    return {"added": [dict(a, status=asset_status(a)) for a in added], "errors": errors, "modified": p["modified"]}


@app.post("/api/projects/{pid}/import")
def import_media(pid: str, body: dict = Body(...)):
    paths = list(body.get("paths") or [])
    folder = body.get("folder")
    if folder:
        listing = library.browse(folder)
        paths += [f["path"] for f in listing["files"]]
    return _import(pid, paths)


@app.post("/api/projects/{pid}/upload")
async def upload(pid: str, files: list[UploadFile] = File(...)):
    dest = Path(settings["upload_dir"]) / pid
    dest.mkdir(parents=True, exist_ok=True)
    paths = []
    for f in files:
        name = Path(f.filename or "file").name
        target = dest / name
        k = 2
        while target.exists():
            target = dest / f"{Path(name).stem} {k}{Path(name).suffix}"
            k += 1
        with target.open("wb") as out:
            while chunk := await f.read(1 << 22):
                out.write(chunk)
        paths.append(str(target))
    return await asyncio.to_thread(_import, pid, paths)


def _asset(pid: str, aid: str) -> dict:
    a = projects.asset(_load(pid), aid)
    if not a:
        raise HTTPException(404, "No such media")
    return a


MEDIA_TYPES = {".mp4": "video/mp4", ".mov": "video/mp4", ".m4v": "video/mp4", ".webm": "video/webm", ".m4a": "audio/mp4",
               ".mp3": "audio/mpeg", ".wav": "audio/wav", ".ogg": "audio/ogg", ".opus": "audio/ogg", ".flac": "audio/flac",
               ".aac": "audio/aac", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".webp": "image/webp",
               ".gif": "image/gif", ".bmp": "image/bmp"}


@app.get("/api/media/{pid}/{aid}/file")
def media_file(pid: str, aid: str):
    a = _asset(pid, aid)
    path = library.playable(a)
    if a.get("needsProxy") and path == a["path"]:
        raise HTTPException(409, "The browser copy is still being made")
    return FileResponse(path, media_type=MEDIA_TYPES.get(Path(path).suffix.lower(), "application/octet-stream"))


@app.get("/api/media/{pid}/{aid}/poster")
def media_poster(pid: str, aid: str):
    a = _asset(pid, aid)
    f = library.poster_path(a)
    if not f.exists():
        try:
            library.make_poster(a)
        except Exception:
            pass
    if not f.exists():
        raise HTTPException(404, "No poster yet")
    return FileResponse(f, media_type="image/jpeg", headers={"Cache-Control": "max-age=86400"})


@app.get("/api/media/{pid}/{aid}/strip")
def media_strip(pid: str, aid: str):
    f = library.strip_path(_asset(pid, aid))
    if not f.exists():
        raise HTTPException(404, "Not ready")
    return FileResponse(f, media_type="image/jpeg", headers={"Cache-Control": "max-age=86400"})


@app.get("/api/media/{pid}/{aid}/wave")
def media_wave(pid: str, aid: str):
    f = library.wave_path(_asset(pid, aid))
    if not f.exists():
        raise HTTPException(404, "Not ready")
    return FileResponse(f, media_type="application/octet-stream", headers={"Cache-Control": "max-age=86400"})


@app.get("/api/media/{pid}/{aid}/info")
def media_info(pid: str, aid: str, words: bool = False):
    a = _asset(pid, aid)
    t = speech.cached(a["path"])
    out = {"asset": a, "status": asset_status(a), "tags": scene.cached(a["path"]), "analysis": None, "music": analysis.cached_music(a["path"])}
    if t is not None:
        out["transcript"] = {"language": t.get("language"), "sentences": speech.sentences(t)}
        if words:
            out["transcript"]["words"] = t["words"]
    an = analysis.cached_clip(a["path"])
    if an:
        out["analysis"] = {"duration": an["duration"], "moments": planner.moments(an, a["duration"])}
    return out


@app.post("/api/media/{pid}/{aid}/study")
def media_study(pid: str, aid: str):
    a = _asset(pid, aid)
    study(a, urgent=True)
    return asset_status(a)


@app.get("/api/media/{pid}/{aid}/sheet")
def media_sheet(pid: str, aid: str, frames: int = 6, times: str | None = None):
    """Frames from across a video in a grid, each marked with its time (for agents to look at)."""
    a = _asset(pid, aid)
    if a["kind"] == "image":
        return FileResponse(library.playable(a))
    ts = [float(x) for x in times.split(",")] if times else [a["duration"] * (i + 0.5) / max(1, min(12, frames)) for i in range(max(1, min(12, frames)))]
    import cv2
    import numpy as np

    tiles = []
    for t in ts[:12]:
        b = scene.frame_jpeg(a["path"], t, 480)
        if not b:
            continue
        img = cv2.imdecode(np.frombuffer(b, np.uint8), cv2.IMREAD_COLOR)
        img = cv2.resize(img, (480, int(480 * img.shape[0] / img.shape[1])))
        cv2.rectangle(img, (0, 0), (110, 30), (0, 0, 0), -1)
        cv2.putText(img, f"{t:.2f}s", (6, 22), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 255), 2)
        tiles.append(img)
    if not tiles:
        raise HTTPException(500, "No frames")
    h = max(t.shape[0] for t in tiles)
    tiles = [cv2.copyMakeBorder(t, 0, h - t.shape[0], 0, 0, cv2.BORDER_CONSTANT) for t in tiles]
    cols = 3 if len(tiles) > 4 else len(tiles)
    rows = [tiles[i:i + cols] for i in range(0, len(tiles), cols)]
    blank = np.zeros_like(tiles[0])
    grid = np.vstack([np.hstack(r + [blank] * (cols - len(r))) for r in rows])
    ok, jpg = cv2.imencode(".jpg", grid, [cv2.IMWRITE_JPEG_QUALITY, 80])
    return Response(jpg.tobytes(), media_type="image/jpeg")


@app.get("/api/projects/{pid}/search")
def search(pid: str, q: str):
    p = _load(pid)
    q = q.strip()
    out = []
    for a in p["assets"]:
        hit = {"id": a["id"], "name": a["name"], "kind": a["kind"]}
        words = [w for w in speech.tokens(q) if len(w) >= 2]
        if q.lower() in a["name"].lower():
            hit["by"] = "name"
        tg = scene.cached(a["path"])
        if tg and words and all(scene.shows(tg, w, typing=(i == len(words) - 1)) for i, w in enumerate(words)):
            hit["by"] = hit.get("by") or "shows"
            hit["shows"] = sorted({m["name"] for w in words for m in scene.matching(tg, w, True)})
            hit["times"] = sorted({t for w in words for m in scene.matching(tg, w, True) for t in m["times"]})[:20]
        t = speech.cached(a["path"])
        if t and speech.says(t, q, typing=True):
            hit["by"] = hit.get("by") or "said"
            occ = speech.occurrences(t, q)
            if occ:
                hit["said"] = occ[:10]
                hit["times"] = sorted(set(hit.get("times", [])) | {round(o["start"], 2) for o in occ})[:20]
        if "by" in hit:
            out.append(hit)
    return out


# ---------------------------------------------------------------- Looks


@app.get("/api/looks")
def list_looks():
    """The built-in looks and any .cube LUTs loaded (as "lut:<name>")."""
    return looks.LOOK_NAMES + looks.user_luts()


@app.post("/api/luts")
async def upload_lut(files: list[UploadFile] = File(...)):
    """A .cube LUT to use as a look; returns its look name ("lut:<name>")."""
    import re as _re

    file = files[0]

    name = _re.sub(r"[^\w\- ]+", "", Path(file.filename or "LUT").stem).strip()[:60] or "LUT"
    data = await file.read()
    tmp = looks.USER / f".{name}.upload"
    tmp.write_bytes(data)
    if not looks.read_cube(str(tmp)):
        tmp.unlink(missing_ok=True)
        raise HTTPException(400, "That isn't a 3D .cube LUT (it needs LUT_3D_SIZE and its rows of numbers).")
    tmp.replace(looks.USER / f"{name}.cube")
    return {"look": f"lut:{name}", "looks": looks.LOOK_NAMES + looks.user_luts()}


@app.get("/api/lut")
def lut(grade: str):
    try:
        g = json.loads(grade)
    except json.JSONDecodeError:
        raise HTTPException(400, "Bad grade")
    return Response(looks.cube_png(g), media_type="image/png", headers={"Cache-Control": "max-age=31536000"})


# ---------------------------------------------------------------- Magic


@app.post("/api/projects/{pid}/magic")
def run_magic(pid: str, body: dict = Body(...)):
    project = body.get("project") or _load(pid)
    request = (body.get("request") or "").strip()
    if not request:
        raise HTTPException(400, "Say what you want")
    had = {a["id"] for a in project["assets"]}
    out = magic.run(project, request, body.get("pointed") or [], body.get("selection") or [], body.get("playhead"))
    jobs.events.emit("magic", project=pid, status=None)
    for a in (out.get("project") or {}).get("assets", []):
        if a["id"] not in had:
            study(a, urgent=True)  # music or a voiceover Magic made: waveform, transcript, beats
    return out


@app.post("/api/projects/{pid}/analyze/{aid}")
def analyze(pid: str, aid: str, moment_length: float = 2):
    a = _asset(pid, aid)
    if planner.is_song(a) or a["kind"] == "audio":
        m = analysis.music(a)
        if not m:
            return {"kind": "audio", "beats": None}
        return {"kind": "music", "bpm": m["bpm"], "barPhase": m["barPhase"], "beats": m["beats"][:400], "duration": m["duration"]}
    an = analysis.clip(a)
    return {"kind": a["kind"], "moments": planner.moments(an, a["duration"], moment_length) if an else []}


# ---------------------------------------------------------------- Export and stills


@app.post("/api/projects/{pid}/export")
def start_export(pid: str, body: dict = Body(...)):
    project = body.get("project") or _load(pid)
    e = export.start(project, body.get("options") or {})
    return {"id": e.id}


@app.get("/api/exports/{eid}")
def export_state(eid: str):
    e = export.exports.get(eid)
    if not e:
        raise HTTPException(404, "No such export")
    return {"id": e.id, "state": e.state, "progress": e.progress, "message": e.message, "output": e.output}


@app.post("/api/exports/{eid}/cancel")
def export_cancel(eid: str):
    e = export.exports.get(eid)
    if e:
        e.cancel()
    return {"ok": True}


@app.get("/api/exports/{eid}/file")
def export_file(eid: str):
    e = export.exports.get(eid)
    if not e or not e.output:
        raise HTTPException(404, "Not ready")
    return FileResponse(e.output, media_type="video/mp4", filename=Path(e.output).name)


@app.get("/api/exports/{eid}/srt")
def export_srt(eid: str):
    e = export.exports.get(eid)
    srt = Path(e.output).with_suffix(".srt") if e and e.output else None
    if not srt or not srt.exists():
        raise HTTPException(404, "No captions for that export")
    return FileResponse(srt, media_type="application/x-subrip", filename=srt.name)


# ---------------------------------------------------------------- ElevenLabs: voiceovers and music


@app.get("/api/eleven/voices")
def eleven_voices(search: str | None = None, refresh: bool = False):
    try:
        return {"configured": True, "voices": eleven.voices(search, refresh)}
    except eleven.ElevenError as e:
        return {"configured": eleven.configured(), "voices": [], "error": str(e)}


def _generated(p: dict, made: tuple[dict, dict]) -> dict:
    a, c = made
    study(a, urgent=True)
    return {"project": p, "asset": dict(a, status=asset_status(a)), "clip": c}


@app.post("/api/projects/{pid}/generate/voiceover")
def generate_voiceover(pid: str, body: dict = Body(...)):
    """A voiceover on the timeline. Takes the browser's project and gives it back with the new media and clip (not saved)."""
    p = body.get("project") or _load(pid)
    try:
        return _generated(p, generate.voiceover(p, body.get("text") or "", float(body.get("start") or 0), body.get("track_id"),
                                                body.get("voice"), float(body.get("speed") or 1), float(body.get("stability", 0.5)),
                                                float(body.get("style") or 0), float(body.get("gain_db") or 0), bool(body.get("duck", True))))
    except (eleven.ElevenError, ValueError) as e:
        raise HTTPException(400, str(e))


@app.post("/api/projects/{pid}/generate/music")
def generate_music(pid: str, body: dict = Body(...)):
    p = body.get("project") or _load(pid)
    try:
        return _generated(p, generate.music(p, body.get("prompt") or "", body.get("seconds"), float(body.get("start") or 0),
                                            body.get("track_id"), bool(body.get("instrumental", True)),
                                            float(body.get("gain_db", -6)), duck=bool(body.get("duck", True)),
                                            replace=bool(body.get("replace", False))))
    except (eleven.ElevenError, ValueError) as e:
        raise HTTPException(400, str(e))


@app.post("/api/projects/{pid}/duck")
def duck(pid: str, body: dict = Body(...)):
    """Dips one sound clip under talking and voiceovers (a volume curve). Takes and returns the browser's project."""
    p = body.get("project") or _load(pid)
    try:
        n = generate.duck_clip(p, body.get("clip_id"), float(body.get("depth") or -12))
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"project": p, "dips": n}


@app.post("/api/projects/{pid}/music_brief")
def music_brief(pid: str, body: dict = Body(default={})):
    """A music prompt that fits the video, written by the local model (for the editor's music window)."""
    p = body.get("project") or _load(pid)
    return {"prompt": magic.music_brief(p, body.get("request") or "music that fits this video")}


@app.get("/api/projects/{pid}/package")
def package(pid: str, media: bool = True):
    """Downloads the project as an Editroom project file: .editroom.zip with its media and analysis, or .editroom.json."""
    import tempfile

    from starlette.background import BackgroundTask

    p = _load(pid)
    name = portable.filename(p, media)
    if not media:
        return Response(portable.to_json(p), media_type="application/json",
                        headers={"Content-Disposition": f'attachment; filename="{name}"'})
    out = Path(tempfile.mkdtemp(prefix="editroom-package-")) / name
    portable.to_zip(p, out)
    return FileResponse(out, media_type="application/zip", filename=name,
                        background=BackgroundTask(lambda: shutil.rmtree(out.parent, ignore_errors=True)))


@app.post("/api/projects/import")
async def import_project(files: list[UploadFile] = File(...)):
    """Opens an Editroom project file (.editroom.zip or .editroom.json) as a new project."""
    import tempfile

    tmp = Path(tempfile.mkdtemp(prefix="editroom-import-"))
    try:
        f = files[0]
        path = tmp / Path(f.filename or "project").name
        with path.open("wb") as out:
            while chunk := await f.read(1 << 22):
                out.write(chunk)
        try:
            p = await asyncio.to_thread(portable.import_file, path)
        except ValueError as e:
            raise HTTPException(400, str(e))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    for a in p["assets"]:
        if not a.get("missing"):
            study(a)  # previews, filmstrips and waveforms; what was learned came in the file
    return {"id": p["id"], "name": p["name"], "assets": len(p["assets"]), "missing": sum(1 for a in p["assets"] if a.get("missing"))}


@app.post("/api/projects/{pid}/save_as")
def save_as(pid: str, body: dict = Body(default={})):
    """A copy of the project under a new name: the same media with all their tags, transcripts and analysis (they're
    kept per file), and the edit too unless empty is true."""
    p = body.get("project") or _load(pid)
    return projects.save(projects.copy_of(p, body.get("name") or f"{p.get('name') or 'Untitled'} copy", bool(body.get("empty"))))


# ---------------------------------------------------------------- Text styles, captions, thumbnails


@app.get("/api/fx")
def fx_catalogue():
    """Transitions, video effects and audio effects: names, labels and what each looks like."""
    return fx.catalogue()


@app.get("/api/fx/preview/{name}.jpg")
def fx_preview(name: str):
    """A still of a video effect on a sample scene, for the Effects tab's cards (made once, then cached)."""
    try:
        out = fx.preview(name, config.sub("fxpreview"))
    except KeyError:
        raise HTTPException(404, f"No effect {name}")
    except Exception as e:
        raise HTTPException(500, str(e))
    return FileResponse(out, media_type="image/jpeg", headers={"Cache-Control": "max-age=86400"})


@app.get("/api/textfx/catalogue")
def textfx_catalogue():
    return textfx.catalogue()


@app.post("/api/textfx")
def textfx_render(body: dict = Body(...)):
    """A text clip's look as a transparent PNG for a w×h frame; X-Left / X-Top say where it goes."""
    w, h = int(body.get("w", 1920)), int(body.get("h", 1080))
    path, left, top, iw, ih = textfx.png(body.get("text") or {}, w, h, float(body.get("k") or h / 1080))
    return FileResponse(path, media_type="image/png", headers={"X-Left": str(left), "X-Top": str(top), "Cache-Control": "max-age=3600"})


@app.post("/api/projects/{pid}/captions")
def make_captions(pid: str, body: dict = Body(default={})):
    """The project with captions from its transcripts (or without, with remove). Not saved: the caller keeps it."""
    p = body.get("project") or _load(pid)
    if body.get("remove"):
        n = captions.remove(p)
        return {"project": p, "count": 0, "removed": n}
    made = captions.build(p, body.get("style") or "captions", body.get("y"), body.get("size"), int(body.get("max_words") or 5))
    return {"project": p, "count": len(made)}


@app.post("/api/projects/{pid}/thumbnail")
def make_thumbnail(pid: str, body: dict = Body(default={})):
    """Makes a thumbnail; with "preview": true in options, returns it as a data URL without saving it."""
    p = body.get("project") or _load(pid)
    try:
        return thumbnail.make(p, body.get("options") or {})
    except (ValueError, RuntimeError) as e:
        raise HTTPException(400, str(e))


@app.get("/api/thumbnails/{name}")
def thumbnail_file(name: str, download: bool = False):
    f = (thumbnail.OUT / Path(name).name)
    if f.suffix.lower() not in (".jpg", ".png") or not f.exists():
        raise HTTPException(404, "No such thumbnail")
    return FileResponse(f, media_type="image/jpeg", filename=f.name if download else None)


@app.post("/api/projects/{pid}/frame")
def frame(pid: str, body: dict = Body(...)):
    """A still of the edit at a time, exactly as it exports (grades, titles, transforms)."""
    import tempfile

    project = body.get("project") or _load(pid)
    t = float(body.get("time", 0))
    W, H = int(project["width"]), int(project["height"])
    k = min(1.0, 960 / max(W, H))
    W, H = export._even(W * k), export._even(H * k)
    fps = float(project.get("fps") or 30)
    inputs, graph = export.build_chunk(project, t, t + 1 / fps, W, H, fps, False, 0)
    with tempfile.TemporaryDirectory() as d:
        script = Path(d) / "g.txt"
        script.write_text(";\n".join(graph), "utf-8")
        args = [tools.ffmpeg(), "-y", "-v", "error"]
        for x in inputs:
            args += x
        if not inputs:
            args += ["-f", "lavfi", "-i", "anullsrc"]
        out = Path(d) / "f.jpg"
        args += export._script_args(str(script)) + ["-map", "[out]", "-frames:v", "1", "-q:v", "3", str(out)]
        r = tools.run(args, timeout=120)
        if r.returncode != 0 or not out.exists():
            raise HTTPException(500, r.stderr.decode(errors="replace")[-500:])
        return Response(out.read_bytes(), media_type="image/jpeg")


# ---------------------------------------------------------------- Live changes for the browser


@app.get("/api/events")
async def events_stream(request: Request):
    q = jobs.events.subscribe()

    async def gen():
        try:
            yield "retry: 2000\n\n"
            while True:
                if await request.is_disconnected():
                    break
                try:
                    msg = await asyncio.wait_for(q.get(), timeout=15)
                    yield f"data: {msg}\n\n"
                except asyncio.TimeoutError:
                    yield ": ping\n\n"
        finally:
            jobs.events.unsubscribe(q)
    return StreamingResponse(gen(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


# Agents (the MCP bridge) can ask the open editor to reload after they change a project.
@app.post("/api/projects/{pid}/changed")
def changed(pid: str, body: dict = Body(default={})):
    jobs.events.emit("project", project=pid, by=body.get("by", "agent"), said=body.get("said"))
    return {"ok": True}


@app.get("/")
def index():
    return FileResponse(WEB / "index.html", headers={"Cache-Control": "no-cache"})


class _Fresh(StaticFiles):
    """The editor's own files: the browser checks for a newer copy each load (a quick 304 when unchanged), so an update
    never runs new modules alongside cached old ones."""

    async def get_response(self, path, scope):
        r = await super().get_response(path, scope)
        r.headers["Cache-Control"] = "no-cache"
        return r


app.mount("/web", _Fresh(directory=WEB), name="web")
