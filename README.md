

https://github.com/user-attachments/assets/2a192dd6-c465-4d30-8dfe-c070538cef57



https://github.com/user-attachments/assets/618eb21f-1aeb-42f0-8152-8681a1be4601

# Editroom for Windows, Linux and the web

A video editor that runs in your browser, with the heavy lifting (decoding, AI, export) on your own machine in Docker.
It started as a port of [Editroom](https://github.com/robbietilton/Editroom), the open-source Mac editor, with Apple's
on-device AI swapped for open models on your NVIDIA GPU, and has grown well past it: layered video, speed ramps, volume
curves, styled titles, captions, thumbnails, ElevenLabs voiceovers and music, and an AI that edits for you (local
"Magic", Claude, or ChatGPT/Codex).

> **Community project.** This fork is shared for the community to use and build on. It isn't actively maintained:
> issues may not get answers and pull requests may not be reviewed. Fork it, improve it, and share your version.
> Mac users: the original is at [robbietilton/Editroom](https://github.com/robbietilton/Editroom).

New here? [How to run Editroom.md](How%20to%20run%20Editroom.md) is a step-by-step guide from phone clips to a
finished video.

## See it

[![Editroom x Claude: a 45-second promo that Claude made and edited in Editroom (click to play)](docs/editroom-claude-promo.jpg)](docs/editroom-claude-promo.mp4?raw=true)

**[▶ Watch the 45-second promo](docs/editroom-claude-promo.mp4?raw=true)**: Claude, connected to Editroom from Claude Desktop, was
given one prompt and an empty project. It generated the shots (Leonardo.ai), voiceover and music (ElevenLabs), then cut this promo itself on
Editroom's timeline: clips, titles, transitions, and music that ducks under the voice. No auto-edit, and every step stays
editable by hand.

## What it does

**Editing by hand** (Premiere-style, no AI needed)
- Unlimited video and audio tracks; drag to move, drag edges to trim, split, ripple delete, snapping, markers, in/out.
- **Each track its own height** (drag the bottom edge of its header, Alt+wheel over it, or right-click › Height), and a
  **scrollbar** on the right when the tracks don't all fit.
- **Target tracks**: click a track's name (V1, A1…) to target it; paste, insert and overwrite go there.
- **Right-click menus** everywhere:
  - a clip: cut, copy, paste, duplicate, split, delete, ripple delete, speed presets, reverse, freeze, its effects
    (edit, copy, remove, or add from a searchable slide-out list), transition in, fades, frame (fit/fill/slow zoom),
    grade, link/unlink, show in Media;
  - an empty part of a track: paste here, close the gap, add text or colour, select everything after;
  - the ruler: markers, in/out, **lift** and **extract** in-to-out;
  - a transition: change it, its length, copy/paste, use at every cut, make it the default, remove;
  - a track header: target, rename, hide/mute/solo/lock, height, add or delete tracks;
  - a media item: preview, overwrite, insert, add to the end, details, remove.
- **Copy and paste** clips (with their sound and effects), a transition, or effects onto other clips.
- **Media preview** (a source monitor): click a file in MEDIA to play it there, mark **In** and **Out**, then
  **Insert** (pushes later clips along), **Overwrite**, or drag ⠿ to the timeline; only the marked part is used. Hover
  a thumbnail to scrub through it, resize thumbnails with the slider, drag the line under the preview to resize it.
- Speed (5–1000%), reverse, freeze frame, and **speed ramps** (start speed → the clip's speed → end speed, eased).
- Track **M**ute and **S**olo work while the video plays.
- Undo/redo for everything, including what Magic and Claude do.
- Resizable panels: drag the dividers between the media panel, viewer, right panel and timeline (double-click resets).
- Editable keyboard shortcuts (Settings › Keyboard shortcuts).

**The right panel's tabs**
- **Project**: frame size and rate, length, counts, targeted tracks, the default transition (Ctrl+D), markers, keys.
- **Media**: the selected clip (timing, text, frame, move, fades, transition, sound, video and audio effects, grade) or
  the selected file (what it shows, what's said, best moments).
- **Effects**: cards for the 20 video effects (each a preview made by the export's own filters) and 10 audio effects,
  in groups you can collapse, and a search. Drag a card onto a clip (or double-click it to add to the selected clips);
  the clip opens in Media on that effect. The selected clip's effects sit at the top to adjust.
- **Transitions**: cards showing each transition from a blue shot to a green one (hover to play), grouped. Drag one
  onto a cut; click a transition's tab on the timeline to pick it, and it shows at the top to adjust (kind, length,
  copy, every cut, make default, remove).

**Picture**
- Scale, position and crop any clip; **moving zooms and pans** (Ken Burns) across a clip.
- **Layering and split screens**: grid (2×2), side by side, stacked, three across/stacked, picture-in-picture, four
  corners over a full-frame main video, or your own cells; each video is cropped to fill its cell.
- **24 transitions**: dissolve, dip to black, dip to white, flash, wipes (right, left, up, down, diagonal, soft),
  circle open/close, diamond, box, clock wipe, blinds, vertical bars, checkerboard, slides from each side, zoom in/out.
  Plus fades with curves.
- **20 video effects**, stackable, each with an amount: blur, sharpen, vignette, film grain, sepia, invert, posterize,
  pixelate, flip horizontal/vertical, mirror, RGB split, glow, sketch, emboss, rainbow, VHS, camera shake, letterbox,
  duotone (the Effects tab, or Media › VIDEO EFFECTS).
- Colour: built-in looks (Warm film, Golden hour, Film print, Teal and orange, Pastel, Bleach bypass, Mono, Cool night),
  exposure, contrast, saturation, temperature, tint, colour wheels, and **your own .cube LUTs** (Load .cube LUT… in the
  inspector). The viewer and the export use the same baked colour cube.

**Sound**
- Clip and track levels, fades, mute/solo.
- **10 audio effects**, stackable, each with an amount: compressor, noise gate, limiter, noise reduction, echo, reverb,
  low cut, high cut, bass boost, telephone. The preview plays them (except the gate and noise reduction, which only the
  export has); the export uses FFmpeg's filters.
- **Volume curves** on any sound clip (drawn as a yellow line on the timeline).
- **Ducking**: music dips under talking and voiceovers (inspector › Duck under talking, Magic, or Claude).
- **Live audio meters** (left/right peak with hold) in the transport bar.
- **ElevenLabs voiceovers and music**: 🎙 and ♫ on any audio track, or ask Magic/Claude. The result is an ordinary clip
  you can move, trim, split and speed up. (Suno has no public API, so it isn't included.)
- Export loudness to −14/−16/−23 LUFS (two-pass EBU R128).

**Text, captions and thumbnails**
- Styled text in 22 bundled fonts (Anton, Bebas Neue, Montserrat, Bangers, Luckiest Guy, Permanent Marker…) with 12
  presets (clickbait, youtube, bold, neon, comic, gradient, marker, minimal, boxed, captions, karaoke, plain), outline,
  shadow, glow, background box, gradient fill, highlighted words, tilt, and animations (pop, slide in, zoom).
- **Captions (CC)** from the transcripts, timed to the words, on their own CC track (editable like any text), in styles
  including word-by-word karaoke. Or burn them in at export, with an .srt alongside.
- **Thumbnail designer** with a live preview: pick frames (or let it pick the best, faces first), a layout, and any
  number of styled text layers. Text shrinks to stay inside the frame.

**Understanding your footage** (on your GPU, in the background, once per file)
- Whisper transcribes everything; search by what's said.
- SigLIP tags what's in each shot (plus keywords from a vision model); search by what's shown.
- Shot analysis finds each clip's best moments; beat detection finds a song's tempo, beats and bars.

**Projects**
- Save As (with the edit, or an empty timeline that keeps all the media and what was learned about them).
- **Editroom project files**: export a project as `.editroom.zip` (with its media, transcripts, tags, analysis and LUTs,
  to open on another machine) or `.editroom.json` (the project alone), and import either (Projects › Import a project).

## Magic (✦, Ctrl+K)

Type what you want; the local model reads it (Ollama on this PC, a DGX Spark, or ChatGPT) and Editroom's planner cuts
it. Ctrl+Z undoes any of it. Examples:

| You type | It does |
|---|---|
| `a 30 second montage of the best moments, cut to the beat, Film print look, vertical` | A new cut from the library |
| `improve it` / `tighten it up` | Keeps your cut: moves shots to their best moments, evens exposure, drops weak shots, tightens long ones, puts cuts on the beat |
| `make this clip black and white` (with clips selected) | Only the selected clips |
| `add a title here` / `split screen here` | At the playhead (`@playhead` works too) |
| `remove this clip` | Removes the selected clips and closes the gap |
| `add speed ramps` | Shots speed up into the next cut |
| `add circle transitions` / `add a mix of transitions` / `remove the transitions` | Transitions into every shot (a lively mix on any "fun" or "energetic" edit) |
| `add a subtle VHS effect` / `add film grain and a vignette` / `make this clip glitchy` | Video effects (all clips, or the selected ones); `remove the effects` |
| `remove the background noise and compress the voice` / `add reverb` / `make it sound like a phone call` | Audio effects on the talking (camera sound and voiceovers, not the music), or on the selected clips; `remove the audio effects` |
| `add a slow zoom to the shots` / `punch in on the shots` | Moving or still zooms |
| `put 4 videos over the main one in the middle` | A split screen (corners, grid, side by side, picture-in-picture…) |
| `duck the music under the talking` | Volume curves on the music |
| `add captions word by word` | Karaoke captions |
| `add a clickbait title` / `make the title neon` | A title written for you / restyled titles |
| `make a clickbait thumbnail` | A thumbnail with a hook written for you |
| `make some music that matches the vibe` | ElevenLabs music from a brief written from your footage |
| `add a british female narration at the end` | An ElevenLabs voiceover, script written for you |
| `use the <name> look` | One of your loaded LUTs |

## Start it

You need Docker: Docker Desktop on Windows (WSL 2 backend) or Mac, Docker Engine on Linux, and for the GPU a current
NVIDIA driver (Windows) or the NVIDIA Container Toolkit (Linux).

- **Windows, project in WSL (recommended):** in an Ubuntu terminal, `cd` to the folder and run `./start.sh`.
- **Windows, project on a Windows drive:** double-click `Start Editroom.bat` (runs `start.ps1`).
- **Linux / DGX Spark:** `./start.sh`.

Then open http://localhost:7860. The script:

1. Uses your NVIDIA GPU if there is one (falls back to the CPU if Docker can't reach it).
2. Uses the Ollama already running on this machine (natively or in a container), or starts its own (`editroom-ollama`).
3. Builds and starts Editroom in its own container (`editroom`). The first build downloads a few GB; later starts take
   seconds.

On first run Editroom finds Ollama, picks or downloads models sized for your GPU, and loads Whisper and SigLIP. The
badge at the top shows progress. Models already in your Ollama are used first.

| Your GPU | Magic | Frame keywords | Speech |
|---|---|---|---|
| 10 GB or more | qwen3:8b | qwen2.5vl:7b | Whisper large-v3-turbo |
| 5 to 10 GB | qwen3:4b | qwen2.5vl:3b | Whisper large-v3-turbo |
| none | qwen3:4b | off | Whisper small (CPU) |

Options (remembered in `.env`):

```
./start.sh --media /data/footage        start.bat -Media D:\Footage          your footage folder (default: Videos)
./start.sh --exports ~/renders          start.bat -Exports D:\Renders        where exports land (default: ./exports)
./start.sh --ollama http://spark:11434  start.bat -Ollama ...                another machine's Ollama
./start.sh --no-gpu --rebuild --port 7861 --lan
```

`.env` can also hold `EDITROOM_LLM_MODEL=<a model you already have>` and `ELEVENLABS_API_KEY=...`. Stop with
`./stop.sh` / `stop.ps1`; projects, models and exports stay. After changing the code, `./start.sh --rebuild`.

### Using a DGX Spark (optional)

- **Spark as the model server:** start with `--ollama http://<spark-ip>:11434`, or set it in Settings. Ollama on the
  Spark has to listen on the network (`OLLAMA_HOST=0.0.0.0`).
- **All of Editroom on the Spark:** `./start.sh --lan` there (the image builds for ARM64 on NVIDIA's PyTorch base) and
  open `http://<spark-ip>:7860` from your PC.

## Settings (⚙)

- **AI for Magic** (Service): **Ollama** (found by itself, on this PC or a DGX Spark), **another local server** (LM
  Studio, vLLM, llama.cpp, Jan, LocalAI… at `http://host.docker.internal:<port>`), **Claude** (through Anthropic's SDK;
  default model `claude-opus-5-5`), **ChatGPT**, **Grok** (xAI) and **MiniMax** (M3), or **any other OpenAI-compatible
  service**. Pick one and the address and a model fill in; paste the key and **Save and test**, and the Model box lists
  what your account offers. Each service keeps its own key (shown masked). Only Magic's reading of your request goes
  there; the editing runs here. A chosen service is never swapped for another, and Settings shows what it answered
  (a refused key, say). Choices made here survive restarts.
- **ElevenLabs:** API key (kept on the server, shown masked), default voice, voice and music models.
- **Speech and scenes:** Whisper model and device, language, tag sensitivity.
- **Video and files:** encoder (NVENC or x264/x265), media folders.
- **Keyboard shortcuts:** click one and press the new key; Reset all to defaults.

Default shortcuts: Space play/pause · J/K/L shuttle · ←/→ frame (Shift: second) · ↑/↓ previous/next edit ·
Home/End · S or Ctrl+B split · B blade · A select · Del delete (a picked transition: removes it) · Shift+Del ripple
delete · Ctrl+C/X/V copy, cut, paste · Ctrl+Shift+D duplicate · Ctrl+D default transition · Alt+←/→ nudge a frame
(Alt+Shift: five) · Q/W ripple trim the start/end to the playhead · X mark the clip · , insert · . overwrite · M marker ·
N snap · I/O in/out (with the mouse over the media preview: its in/out, Space plays it) · Alt+X clear in/out ·
E add selected media at the end · =/− zoom · Shift+Z zoom to fit · Ctrl+Z/Ctrl+Shift+Z undo/redo · Ctrl+K Magic ·
Ctrl+E Export · Ctrl+S save · Ctrl+A select all · Ctrl+Alt+C/V copy/paste grade · Esc clear selection / close.

## Claude Desktop

With Editroom running in Docker, add this to Claude Desktop's config:

```json
{
  "mcpServers": {
    "editroom": { "command": "docker", "args": ["exec", "-i", "editroom", "python", "/app/mcp_server.py"] }
  }
}
```

Where the config is: Settings › Developer › Edit Config, or the file itself:
`%APPDATA%\Claude\claude_desktop_config.json` (Microsoft Store install:
`%LOCALAPPDATA%\Claude-Data\claude_<id>\claude_desktop_config.json`), `~/Library/Application Support/Claude/` on a
Mac. If `docker` isn't found, use its full path (`C:\Program Files\Docker\Docker\resources\bin\docker.exe`). Quit
Claude Desktop from the tray and reopen it after editing.

Claude edits the project open in Editroom (the most recent one; tools take `project_id` for another), the editor reloads
after each change, and Ctrl+Z undoes it. Its tools:

| Area | Tools |
|---|---|
| Reading | `get_project`, `list_media`, `search_media`, `get_transcript`, `analyze_media`, `look_at_media`, `get_frame` |
| Editing | `add_clip`, `move_clip`, `trim_clip`, `split`, `delete_clips`, `set_clip` (speed, sound, fades, transitions, grade/look/LUT, scale/position/crop, moving zoom), `set_speed_ramp`, `set_markers` |
| Transitions and effects | `list_transitions_and_effects`, `apply_transitions` (every cut, a mix, or none), `set_effects`, `add_effect`, `set_audio_effects`, `add_audio_effect` |
| Tracks | `add_track`, `remove_track`, `set_track` |
| Layering | `split_screen` |
| Sound | `set_volume_curve`, `duck_under_speech`, `generate_voiceover`, `generate_music`, `list_voices` |
| Text | `add_text`, `set_text_style`, `text_styles`, `add_captions`, `remove_captions` |
| Looks | `list_looks` |
| Output | `export` (shapes, resolution, loudness, burned-in captions), `make_thumbnail` (shows Claude the image) |
| Projects | `save_project_as`, `export_project_file`, `auto_edit` (runs Magic) |

Tip: ask Claude to do the edit itself ("don't use auto_edit") when you want its judgement rather than Magic's.

## ChatGPT and Codex

- **ChatGPT (or Claude, Grok, MiniMax) as Magic's brain:** Settings › Service (above).
- **Codex CLI edits like Claude does:** add Editroom's MCP server to `~/.codex/config.toml`:

  ```toml
  [mcp_servers.editroom]
  command = "docker"
  args = ["exec", "-i", "editroom", "python", "/app/mcp_server.py"]
  ```

  Then ask Codex to edit the video. The ChatGPT desktop/web app can't start local MCP servers, so use Codex (or Claude
  Desktop) for agent editing.

## Export (Ctrl+E)

Project size or vertical/square/portrait/horizontal with a framing slider, 720p–4K, H.264 or HEVC (NVENC on the GPU),
loudness target, whole edit or in-to-out, and captions. Files land in your exports folder (and download from the
dialog). The picture is rendered in pieces joined without re-encoding; the sound is mixed once and loudness-matched.
The Export window also opens the thumbnail designer.

## How it's built

| | |
|---|---|
| `server/app.py` | FastAPI server: projects, media, search, Magic, export, generation, settings |
| `server/library.py`, `analysis.py`, `ai/speech.py`, `ai/tags.py` | Media import, browser proxies, filmstrips, waveforms, shot analysis, beats, Whisper, SigLIP |
| `server/export.py` | FFmpeg render (NVDEC/NVENC), audio mix, loudness, captions |
| `server/planner.py`, `magic.py`, `ai/brain.py` | Magic: reading requests, cutting, improving, applying changes |
| `server/layouts.py`, `ramps.py` | Split screens, volume curves, moving frames, speed ramps |
| `server/textfx.py`, `captions.py`, `thumbnail.py` | Styled text (one renderer for viewer, export and thumbnails), captions, thumbnails |
| `server/looks.py` | Looks, grades and LUTs baked into one colour cube |
| `server/fx.py` | Transitions, video effects and audio effects (the viewer draws and plays the same ones in WebGL and Web Audio), effect previews |
| `server/ai/llm.py`, `ai/setup.py` | Magic's model: Ollama, OpenAI-compatible servers, or Claude; finding and checking it |
| `server/ai/eleven.py`, `generate.py` | ElevenLabs voices, speech and music on the timeline |
| `server/portable.py`, `projects.py` | Project storage, Save As, project files |
| `mcp_server.py` | The MCP server for Claude Desktop / Codex |
| `web/` | The editor (plain ES modules, WebGL viewer); `edit.js` and `menus.js` hold the by-hand editing and right-click menus, `fxpanel.js` the Effects and Transitions tabs |
| `docker/` | Image (CUDA PyTorch or NVIDIA's ARM64 base, FFmpeg with NVENC, bundled fonts) and compose add-ons |

## Without Docker

`scripts\install.ps1` sets up Python, FFmpeg and the AI packages on Windows directly; then `scripts\run-native.bat`.
On Linux: a venv, `pip install -r requirements.txt -r requirements-ai.txt`, then `scripts/run-native.sh`. Fonts for
styled text come from the Docker build; natively, put the .ttf files in a `fonts/` folder at the top of the project.

## Not in this version

- The Mac app's masks, green screen, hue/saturation by range, levels and voice isolation.
- Opening Mac `.room` projects (use Editroom's own project files to move projects between machines).
- Dragging volume-curve points on the timeline (draw curves with Claude or Magic; the inspector clears them).
- Speed ramps on reversed or frozen clips; a ramp's sound is rendered in 12 steady-speed pieces (pitch kept).
- Suno music (no public API).

## Things to know

- The image is large (about 8 GB on x86, more on ARM64) because it carries CUDA and PyTorch.
- FFmpeg comes from the latest BtbN build at image build time; a rebuild picks up a newer one.
- Editroom has no login. It listens only on this machine unless you start it with `--lan` / `-Lan`; do that only on a
  network you trust.
- HDR/10-bit iPhone footage gets an 8-bit SDR browser copy for the viewer; exports read the original but don't
  tone-map yet (turn off HDR Video on the phone for best colour).
- API keys belong in `.env` (see `.env.example`); they're kept in memory only. Keys typed in Settings live in the
  server's settings in its Docker volume. Neither is ever in projects or this repo (`.env` is git-ignored).

Licence: MIT, as the original (see LICENSE).
