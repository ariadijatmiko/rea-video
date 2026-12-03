"""A ready-to-paste prompt for a coding agent to rebuild the video with Remotion, with the files it needs.

`rea-video remotion out/ref` writes `out/ref/remake/remotion/`:
  PROMPT.md            the final prompt: spec, project layout, one card per shot, sound, text, checks
  data/timeline.json   the measured timeline in frames (shots, captions, stickers, sound effects): the project imports it
  public/audio/        the separated sound tracks and sound-effect clips
  public/footage/      the pictures code cannot draw (filmed / AI / 3D shots, stills): clips from remake/mine.json or
                       remake/results.json are copied in, files already there are picked up on the next run
  reference/           key frames, sticker crops and the storyboard: to look at, never to render

Nothing is generated or billed. Running it again rewrites PROMPT.md and data/, and keeps what is in public/
(--reset copies the audio again)."""
from __future__ import annotations

import shutil
from pathlib import Path

from .code_remake import _display_even
from .i18n import using
from .plan import CODE_STYLES, code_scene, shot_prompts
from .readings import shot_description
from .util import read_json, write_json

PROMPT_LANGS = ("en", "id")
VIDEO_EXT = (".mp4", ".mov", ".webm", ".m4v")
IMAGE_EXT = (".jpg", ".jpeg", ".png", ".webp")
STILL_LABELS = ("still_motion", "static_hold")
ANALYSIS_W = 480  # width the pan speed is measured at

_LABELS = {"live_action": "live action", "film_footage": "film / TV footage", "ai_video": "AI video", "avatar": "digital human",
           "cg_3d": "3D render", "anim_2d": "2D animation", "stop_motion": "stop motion", "code_render": "code / template render",
           "screen_capture": "screen recording / screenshot", "still_motion": "still with a move", "static_hold": "static frame"}


def _inside(root: Path, rel) -> Path | None:
    """A file named by the breakdown, only if it really is inside the package (a package can come from someone else)."""
    if not rel:
        return None
    p = (root / str(rel)).resolve()
    return p if p.is_file() and p.is_relative_to(root.resolve()) else None


def _copy(src: Path | None, dst: Path, keep: bool = False) -> bool:
    if src is None:
        return False
    if not (keep and dst.exists()):
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)
    return True


def _supplied(out: Path) -> dict[str, Path]:
    """{shot number: clip} already generated (remake/results.json) or supplied by the user (remake/mine.json, wins)."""
    found: dict[str, Path] = {}
    for name in ("results.json", "mine.json"):
        f = out / "remake" / name
        if not f.is_file():
            continue
        for key, v in (read_json(f).get("results") or {}).items():
            video = v.get("video") if isinstance(v, dict) else None
            if not video:
                continue
            p = Path(video).expanduser()
            p = p if p.is_absolute() else f.parent / p
            if p.is_file() and p.suffix.lower() in VIDEO_EXT:
                found[str(key)] = p
    return found


def _kind(shot: dict) -> str:
    """How the shot gets into the Remotion project: drawn in code, one still moved in code, or a clip someone supplies."""
    label = (shot.get("base") or {}).get("label")
    if label == "code_render":
        return "code"
    if label in STILL_LABELS:
        return "still"
    return "footage"


def _asset(pdir: Path, shot: dict, kind: str, supplied: dict[str, Path]) -> dict | None:
    if kind == "code":
        return None
    i = int(shot["index"])
    stem = f"footage/shot_{i:02d}"
    clip = supplied.get(str(i))
    if clip:
        rel = stem + clip.suffix.lower()
        _copy(clip, pdir / "public" / rel)
        return {"file": rel, "type": "video", "provided": True}
    for ext in VIDEO_EXT + IMAGE_EXT:
        if (pdir / "public" / (stem + ext)).is_file():
            return {"file": stem + ext, "type": "video" if ext in VIDEO_EXT else "image", "provided": True}
    still = kind == "still"
    return {"file": stem + (".jpg" if still else ".mp4"), "type": "image" if still else "video", "provided": False}


def _px(box, W: int, H: int) -> dict:
    x, y, w, h = box
    return {"x": round(x * W), "y": round(y * H), "width": round(w * W), "height": round(h * H)}


def _span(t0: float, t1: float, fps: float, total: int) -> tuple[int, int]:
    a = min(max(0, round(t0 * fps)), max(0, total - 1))
    return a, max(1, min(total, round(t1 * fps)) - a)


def _caption(c: dict, W: int, H: int, fps: float, total: int) -> dict:
    a, n = _span(c["t0"], c["t1"], fps, total)
    st = c.get("style") or {}
    size = max(8, round(float(c.get("line_h") or 0.04) * H))
    return {"id": c.get("id"), "kind": c.get("kind"), "from": a, "durationInFrames": n,
            "lines": c.get("lines") or str(c.get("text", "")).split("/"), "box": _px(c["bbox"], W, H), "lineHeightPx": size,
            "angle": c.get("angle") or 0, "color": st.get("fill"), "strokeColor": st.get("stroke"),
            "strokeWidthPx": round(float(st.get("stroke_ratio") or 0) * size, 1) if st.get("stroke") else 0,
            "highlightColor": st.get("highlight"), "highlightWhenSpoken": st.get("highlight_timing") == "spoken",
            "boxColor": st.get("box"), "gradient": bool(st.get("gradient")),
            "animIn": (c.get("anim_in") or {}).get("kind"), "animOut": (c.get("anim_out") or {}).get("kind"),
            "typewriter": bool(c.get("reveal")), "partOfPicture": bool(c.get("part_of_picture"))}


def _shot(pdir: Path, out: Path, shot: dict, W: int, H: int, fps: float, total: int, next_start: float | None,
          supplied: dict[str, Path]) -> dict:
    i = int(shot["index"])
    a = min(max(0, round(shot["start"] * fps)), total - 1)
    z = round((next_start if next_start is not None else shot["end"]) * fps)
    n = max(1, min(total, z) - a)
    kind = _kind(shot)
    f = shot.get("features") or {}
    label = (shot.get("base") or {}).get("label")
    e: dict = {"index": i, "from": a, "durationInFrames": n, "kind": kind, "label": label,
               "confidence": (shot.get("base") or {}).get("confidence"), "description": shot_description(shot) or "",
               "transitionIn": None, "keyframes": [], "motion": None, "code": None,
               "asset": _asset(pdir, shot, kind, supplied), "prompts": shot_prompts(shot), "references": []}
    tr = shot.get("transition") or {}
    if shot.get("transition_in") not in (None, "cut", "start"):
        dur = tr.get("duration") or shot.get("flash_s") or 0
        e["transitionIn"] = {"type": shot["transition_in"], "durationInFrames": round(float(dur) * fps),
                             **{k: tr[k] for k in ("direction", "via", "mode") if tr.get(k)}}
    e["keyframes"] = [{"frame": max(0, min(n - 1, round(k["t"] * fps) - a)), "role": k.get("role")} for k in shot.get("keyframes") or []]
    zoom, pan = float(f.get("zoom_per_s") or 0), float(f.get("pan_px_per_s") or 0)
    e["motion"] = {"camera": f.get("camera"), "zoomPerSecond": round(zoom, 4), "panPxPerSecond": round(pan * W / ANALYSIS_W, 1),
                   "panDirectionDeg": round(float(f.get("pan_dir_deg") or 0), 1), "rotateDegPerSecond": round(float(f.get("rot_deg_per_s") or 0), 2)}
    if kind == "code":
        sc = code_scene(shot)
        style = sc["style"]
        name, technique = CODE_STYLES()[style]
        events = []
        for ev in sc.get("events") or []:
            s, d = _span(ev["t0"], ev["t1"], fps, total)
            events.append({"from": max(0, s - a), "durationInFrames": d, "box": _px(ev["box"], W, H) if ev.get("box") else None,
                           **{k: ev[k] for k in ("kind", "easing", "sweep", "slide", "scale", "colour", "text") if ev.get(k)}})
        e["code"] = {"style": style, "styleName": name, "technique": technique, "picture": sc["picture"], "move": sc["move"],
                     "background": sc["background"], "palette": sc["palette"], "drawnColours": sc["drawn"],
                     "onScreenText": sc["on_screen_text"], "events": events}
    assets = shot.get("assets") or {}
    for key in ("sheet", "first_frame", "last_frame"):
        src = _inside(out, assets.get(key))
        if src and _copy(src, pdir / "reference" / src.name):
            e["references"].append(f"reference/{src.name}")
    return e


def _audio(pdir: Path, out: Path, b: dict, fps: float, total: int, reset: bool) -> dict:
    audio = b.get("audio") or {}
    res: dict = {"tracks": [], "sfx": [], "bpm": audio.get("tempo_bpm"), "beatSyncedCuts": bool(audio.get("beat_synced_edit"))}
    if not audio.get("has_audio"):
        return res
    present = {"voice": ("vocals.wav", (audio.get("voice") or {}).get("present")),
               "music": ("music.wav", (audio.get("music") or {}).get("present"))}
    for role, (name, here) in present.items():
        if here and _copy(_inside(out, f"stems/{name}"), pdir / "public" / "audio" / name, keep=not reset):
            res["tracks"].append({"role": role, "file": f"audio/{name}"})
    if not res["tracks"] and _copy(_inside(out, "stems/original.wav"), pdir / "public" / "audio" / "original.wav", keep=not reset):
        res["tracks"].append({"role": "mix", "file": "audio/original.wav"})
    has_mix = any(t["role"] == "mix" for t in res["tracks"])  # the effects are already in the full mix
    for ev in [] if has_mix else (b.get("audio_plan") or {}).get("sfx_merged") or audio.get("sfx", {}).get("events", []):
        t = float(ev.get("t", 0))
        if not 0 <= round(t * fps) < total:
            continue
        clip = _inside(out, ev.get("clip"))
        rel = f"audio/{clip.name}" if clip and _copy(clip, pdir / "public" / "audio" / clip.name, keep=not reset) else None
        # the clips are cut with a 0.12 s lead-in, so they start that much before the hit
        res["sfx"].append({"from": max(0, round((t - (0.12 if rel else 0)) * fps)), "hitFrame": round(t * fps),
                           "type": ev.get("type") or ev.get("what") or "sfx", "file": rel,
                           "confidence": ev.get("confidence") or ("low" if ev.get("source") == "deterministic" else None)})
    return res


def build(out: Path, pdir: Path, reset: bool = False) -> dict:
    """data/timeline.json from the breakdown, copying the files it names."""
    out, pdir = Path(out), Path(pdir)
    b = read_json(out / "breakdown.json")
    src = b.get("source") or {}
    W, H = _display_even(src)
    fps = round(float(src.get("fps") or 30), 3)
    shots = sorted(b.get("shots") or [], key=lambda s: s["start"])
    if not shots:
        raise ValueError("no shots in breakdown.json")
    total = max(1, round(float(src.get("duration") or shots[-1]["end"]) * fps))
    supplied = _supplied(out)
    data: dict = {"width": W, "height": H, "fps": fps, "durationInFrames": total, "sourceName": src.get("filename"),
                  "contentLanguage": b.get("lang") or "zh"}
    data["shots"] = [_shot(pdir, out, s, W, H, fps, total, shots[k + 1]["start"] if k + 1 < len(shots) else None, supplied)
                     for k, s in enumerate(shots)]
    pack = b.get("packaging") or {}
    data["captions"] = [_caption(c, W, H, fps, total) for c in sorted(pack.get("text_cues") or [], key=lambda c: c["t0"])]
    data["stickers"] = []
    for s in sorted(pack.get("stickers") or [], key=lambda s: s["t0"]):
        if s.get("confirmed") is False or (s.get("in_picture") and not s.get("confirmed")):
            continue
        a, n = _span(s["t0"], s["t1"], fps, total)
        crop = _inside(out, s.get("image"))
        ref = f"reference/{crop.name}" if crop and _copy(crop, pdir / "reference" / crop.name) else None
        data["stickers"].append({"id": s.get("id"), "from": a, "durationInFrames": n, "box": _px(s["bbox"], W, H),
                                 "what": s.get("what") or s.get("kind"), "animated": bool(s.get("animated")),
                                 "confirmed": bool(s.get("confirmed")), "reference": ref})
    data["audio"] = _audio(pdir, out, b, fps, total, reset)
    board = _inside(out, (b.get("assets") or {}).get("storyboard"))
    data["storyboard"] = "reference/storyboard.jpg" if board and _copy(board, pdir / "reference" / "storyboard.jpg") else None
    intent = b.get("intent") or {}
    f = out / "remake" / "intent.yaml"
    if f.is_file():
        import yaml

        intent = yaml.safe_load(f.read_text(encoding="utf-8")) or intent
    data["swaps"] = [{"from": s.get("from"), "to": s.get("to")} for s in intent.get("swaps") or [] if isinstance(s, dict)]
    write_json(pdir / "data" / "timeline.json", data)
    return data


# ------------------------------------------------------------------ the prompt ------------------------------------

def _line(s) -> str:
    return " ".join(str(s).split())


def _motion_words(m: dict, L) -> str:
    bits = []
    if abs(m["zoomPerSecond"]) > 0.01:
        bits.append(L("zoom", "zoom") + f" {m['zoomPerSecond']:+.1%}/s")
    if m["panPxPerSecond"] > 8:
        bits.append(L("pan", "geser") + f" {m['panPxPerSecond']:.0f} px/s @ {m['panDirectionDeg']:.0f}° "
                    + L("(0° = right, 90° = down)", "(0° = kanan, 90° = bawah)"))
    if abs(m["rotateDegPerSecond"]) > 1:
        bits.append(L("rotate", "rotasi") + f" {m['rotateDegPerSecond']:+.1f}°/s")
    return "; ".join(bits)


def _card(s: dict, fps: float, L) -> list[str]:
    a, n = s["from"], s["durationInFrames"]
    kinds = {"code": L("draw in code", "gambar dengan kode"), "still": L("one still, moved in code", "satu gambar diam, digerakkan dengan kode"),
             "footage": L("footage slot", "slot footage")}
    rows = [f"### Shot {s['index']:02d} · frame {a}–{a + n - 1} ({n} f, {n / fps:.2f} s) · {kinds[s['kind']]}", "",
            f"- {L('Original is', 'Aslinya')}: {_LABELS.get(s['label'], s['label'])} ({float(s['confidence'] or 0):.0%})"
            + (L(" — low confidence, check the reference frames", " — keyakinan rendah, cek frame referensi") if float(s["confidence"] or 0) < 0.6 else "")]
    if s["description"]:
        rows.append(f"- {L('Picture', 'Gambar')}: {_line(s['description'])}")
    t = s["transitionIn"]
    if t:
        extra = " ".join(str(t[k]) for k in ("direction", "via", "mode") if t.get(k))
        rows.append(f"- {L('Transition in', 'Transisi masuk')}: {t['type']} {extra} ({t['durationInFrames']} f)".replace("  ", " "))
    move = _motion_words(s["motion"], L)
    if move:
        rows.append(f"- {L('Measured motion', 'Gerak terukur')}: {move}")
    c = s["code"]
    if c:
        rows.append(f"- {L('Technique', 'Teknik')} ({c['styleName']}): {c['technique']}")
        if c["picture"] and c["picture"] != s["description"]:
            rows.append(f"- {L('Scene', 'Adegan')}: {_line(c['picture'])}")
        colours = [x for x in [c["background"], *c["palette"]] if x]
        if colours:
            rows.append(f"- {L('Colours (background first)', 'Warna (latar dulu)')}: {', '.join(dict.fromkeys(colours))}")
        if c["onScreenText"]:
            rows.append(f"- {L('Text that is part of the picture', 'Teks yang menjadi bagian gambar')}: " + " · ".join(f"“{_line(w)}”" for w in c["onScreenText"]))
        if c["events"]:
            rows.append(f"- {L('Element events (frames inside the shot; boxes in data/timeline.json)', 'Event elemen (frame di dalam shot; kotak ada di data/timeline.json)')}: "
                        + "; ".join(f"{e['from']}+{e['durationInFrames']} {e.get('kind', '')} {e.get('easing', '')}".strip()
                                    + "".join(f" {k} {e[k]}" for k in ("slide", "sweep") if e.get(k)) for e in c["events"][:12]))
    x = s["asset"]
    if x:
        state = L("provided", "sudah tersedia") if x["provided"] else L("missing: render the placeholder", "belum ada: render placeholder")
        rows.append(f"- Asset: `public/{x['file']}` — {state}")
        for key, value in (s["prompts"] or {}).items():
            if not x["provided"]:
                rows.append(f"- {L('Prompt to make this asset', 'Prompt untuk membuat asset ini')} ({key}): {_line(value)}")
    if s["keyframes"]:
        rows.append(f"- {L('Key frames (inside the shot)', 'Keyframe (di dalam shot)')}: " + ", ".join(f"{k['frame']} ({k['role']})" for k in s["keyframes"][:12]))
    if s["references"]:
        rows.append(f"- {L('Look at', 'Lihat')}: " + ", ".join(f"`{r}`" for r in s["references"]))
    return rows + [""]


def render_prompt(data: dict, lang: str = "en", brief: str | None = None) -> str:
    def L(en: str, id_: str) -> str:
        return id_ if lang == "id" else en

    W, H, fps, total = data["width"], data["height"], data["fps"], data["durationInFrames"]
    shots, audio = data["shots"], data["audio"]
    missing = [s for s in shots if s["asset"] and not s["asset"]["provided"]]
    P: list[str] = [
        L("# Task: rebuild this video as a Remotion project", "# Tugas: buat ulang video ini sebagai proyek Remotion"), "",
        L("You are a senior motion designer and Remotion engineer. Build a Remotion (React + TypeScript) project in this folder that "
          "recreates the structure, timing, layout, text and sound placement of a reference video, then render it to `out/video.mp4`. "
          "Everything below was measured from the reference. Frame numbers are authoritative.",
          "Kamu adalah motion designer senior sekaligus engineer Remotion. Bangun proyek Remotion (React + TypeScript) di folder ini yang "
          "membuat ulang struktur, timing, tata letak, teks, dan penempatan suara dari video referensi, lalu render ke `out/video.mp4`. "
          "Semua data di bawah diukur dari video referensi. Nomor frame adalah acuan utama."), ""]
    if brief or data["swaps"]:
        P += [L("## What to change (overrides the measurements below)", "## Yang harus diubah (lebih diutamakan daripada data di bawah)"), ""]
        if brief:
            P += [brief.strip(), ""]
        P += [f"- {L('Replace', 'Ganti')} “{_line(s['from'])}” → “{_line(s['to'])}”" for s in data["swaps"]] + ([""] if data["swaps"] else [])
    P += [L("## Composition", "## Komposisi"), "",
          f"- id `Main` · {W}×{H} · {fps:g} fps · {total} frames ({total / fps:.2f} s)",
          f"- {len(shots)} shot · {len(data['captions'])} {L('text cues', 'teks overlay')} · {len(data['stickers'])} {L('stickers', 'stiker')} · {len(audio['sfx'])} SFX", "",
          L("## Files in this folder", "## File di folder ini"), "",
          f"- `data/timeline.json` — {L('import it; never retype its numbers into components', 'import file ini; jangan mengetik ulang angkanya di komponen')}",
          f"- `public/` — {L('assets, loaded with staticFile()', 'asset, dimuat dengan staticFile()')}",
          f"- `reference/` — {L('frames of the original, to look at only. Never import or render them', 'frame video asli, hanya untuk dilihat. Jangan pernah di-import atau dirender')}"
          + (f" ({L('start with', 'mulai dari')} `{data['storyboard']}`)" if data["storyboard"] else ""), "",
          L("## Setup", "## Setup"), "",
          L("- Create `package.json` here (do not overwrite `public/`, `data/`, `reference/`). Install `remotion`, `@remotion/cli`, `react`, `react-dom`, `typescript`, "
            "`@types/react`; add `@remotion/google-fonts`, `@remotion/three`, `@remotion/transitions` only where a shot needs them. "
            "Pin every `remotion` and `@remotion/*` package to the same exact version. Check the current Remotion docs before using an API you are unsure of.",
            "- Buat `package.json` di sini (jangan menimpa `public/`, `data/`, `reference/`). Install `remotion`, `@remotion/cli`, `react`, `react-dom`, `typescript`, "
            "`@types/react`; tambahkan `@remotion/google-fonts`, `@remotion/three`, `@remotion/transitions` hanya jika ada shot yang membutuhkan. "
            "Kunci semua paket `remotion` dan `@remotion/*` pada versi persis yang sama. Cek dokumentasi Remotion terbaru sebelum memakai API yang belum pasti."),
          "- `src/index.ts`, `src/Root.tsx`, `src/Main.tsx`, `src/shots/ShotXX.tsx`, `src/layers/{Captions,Stickers,Sound}.tsx`, `src/components/Placeholder.tsx`, `src/theme.ts`", "",
          L("## Rules", "## Aturan"), "",
          L("1. Place every shot with `<Sequence from durationInFrames>` using the absolute frames below. Do not let transitions shift the timeline "
            "(`<TransitionSeries>` overlaps shorten it): draw each transition inside the first frames of the incoming shot.",
            "1. Tempatkan setiap shot dengan `<Sequence from durationInFrames>` memakai frame absolut di bawah. Transisi tidak boleh menggeser timeline "
            "(overlap pada `<TransitionSeries>` memperpendeknya): gambar tiap transisi di frame-frame awal shot yang masuk."),
          L("2. All animation derives from `useCurrentFrame()` with `interpolate()` / `spring()`, clamped at both ends. No CSS transitions or keyframes, no timers; "
            "randomness only through `random(seed)`. Every render must be identical.",
            "2. Semua animasi diturunkan dari `useCurrentFrame()` dengan `interpolate()` / `spring()`, di-clamp di kedua ujung. Tanpa CSS transition/keyframes dan timer; "
            "angka acak hanya lewat `random(seed)`. Setiap render harus identik."),
          L("3. Footage slots: use `<OffthreadVideo muted>` for video and `<Img>` for images, `objectFit: 'cover'`. While `asset.provided` is false, render "
            "`Placeholder` (shot number, description, expected file path) so the project always renders. Never fake filmed footage with shapes.",
            "3. Slot footage: pakai `<OffthreadVideo muted>` untuk video dan `<Img>` untuk gambar, `objectFit: 'cover'`. Selama `asset.provided` bernilai false, render "
            "`Placeholder` (nomor shot, deskripsi, path file yang diharapkan) agar proyek selalu bisa dirender. Jangan memalsukan footage asli dengan bentuk-bentuk."),
          L("4. Text: render `captions` where `partOfPicture` is false in one overlay layer above the shots; those with `partOfPicture` true belong inside their shot. "
            "Use `box`, `lineHeightPx`, colours, stroke (`paintOrder: 'stroke fill'`) and `animIn` / `animOut`. The text was read by OCR: fix obvious misreadings, "
            "drop garbage, keep the language. Pick the closest Google Font and load it so it covers that script. Fit long lines inside the box.",
            "4. Teks: render `captions` yang `partOfPicture`-nya false dalam satu layer overlay di atas shot; yang true digambar di dalam shot-nya. "
            "Gunakan `box`, `lineHeightPx`, warna, stroke (`paintOrder: 'stroke fill'`), serta `animIn` / `animOut`. Teks dibaca dengan OCR: perbaiki salah baca yang jelas, "
            "buang yang sampah, pertahankan bahasanya. Pilih Google Font terdekat dan muat subset yang mencakup aksaranya. Baris panjang harus muat di dalam kotak."),
          L("5. Stickers: detected automatically, so check each crop in `reference/` first; skip ones that are part of the picture. Redraw the real ones as SVG / emoji "
            "or take a file from the user. Do not paste the crop.",
            "5. Stiker: dideteksi otomatis, jadi periksa dulu tiap crop di `reference/`; lewati yang sebenarnya bagian dari gambar. Gambar ulang yang asli sebagai SVG / emoji "
            "atau minta file ke user. Jangan menempel crop-nya."),
          L("6. Keep colours, fonts and spacing in `src/theme.ts`; make headline texts and main colours editable props with defaults on the composition.",
            "6. Simpan warna, font, dan jarak di `src/theme.ts`; jadikan teks utama dan warna utama sebagai props komposisi yang bisa diedit, dengan nilai default."),
          "", L("## Shots", "## Daftar shot"), ""]
    if data["contentLanguage"] != "en":
        P += [L(f"Descriptions below are in the breakdown's language (`{data['contentLanguage']}`).",
                f"Deskripsi di bawah memakai bahasa hasil analisis (`{data['contentLanguage']}`)."), ""]
    for s in shots:
        P += _card(s, fps, L)
    P += [L("## Sound", "## Suara"), ""]
    if audio["tracks"]:
        P += [f"- {t['role']}: `public/{t['file']}` → `<Audio>` {L('from frame 0', 'mulai frame 0')}" for t in audio["tracks"]]
        if audio["sfx"]:
            P.append(L("- SFX: for each `audio.sfx` entry with a `file`, put an `<Audio>` in a `<Sequence from={from}>`; `hitFrame` is where the picture event lands. "
                       "Entries with low confidence are only candidates: listen first.",
                       "- SFX: untuk tiap entri `audio.sfx` yang punya `file`, taruh `<Audio>` di dalam `<Sequence from={from}>`; `hitFrame` adalah titik jatuhnya event gambar. "
                       "Entri berkeyakinan rendah hanya kandidat: dengarkan dulu."))
        if audio["bpm"]:
            P.append(f"- BPM {float(audio['bpm']):.0f}" + (L(", cuts follow the beat", ", potongan mengikuti beat") if audio["beatSyncedCuts"] else ""))
        P.append(L("- These tracks come from the reference video: keep them for timing, and replace them before publishing unless the user owns the rights.",
                   "- Track ini berasal dari video referensi: pakai untuk acuan timing, dan ganti sebelum dipublikasikan kecuali user memegang haknya."))
    else:
        P.append(L("- The reference has no usable sound: render without audio.", "- Video referensi tidak punya suara yang bisa dipakai: render tanpa audio."))
    P.append("")
    if missing:
        P += [L("## Assets the user still has to supply", "## Asset yang masih harus disediakan user"), "",
              L("List these to the user at the end. Do not call any paid generation service without their approval.",
                "Sampaikan daftar ini ke user di akhir. Jangan memanggil layanan generate berbayar tanpa persetujuan user."), ""]
        P += [f"- `public/{s['asset']['file']}` — shot {s['index']:02d}, ≥ {s['durationInFrames'] / fps:.2f} s, {W}×{H}"
              + (f": {_line(s['description'])[:120]}" if s["description"] else "") for s in missing]
        P += ["", L("When a file arrives, set that shot's `asset.provided` to true (or run `rea-video remotion` again).",
                    "Kalau file sudah ada, ubah `asset.provided` shot tersebut menjadi true (atau jalankan ulang `rea-video remotion`)."), ""]
    stills = sorted({s["from"] for s in shots} | {s["from"] + s["durationInFrames"] // 2 for s in shots})
    P += [L("## Work order and acceptance", "## Urutan kerja dan kriteria selesai"), "",
          L("1. Read `data/timeline.json` and look at `reference/`. 2. Build the skeleton with placeholders and sound, confirm it renders. 3. Build the shots one at a time. "
            "4. Add text, stickers, transitions. 5. Verify and render.",
            "1. Baca `data/timeline.json` dan lihat `reference/`. 2. Bangun kerangka dengan placeholder dan suara, pastikan bisa dirender. 3. Kerjakan shot satu per satu. "
            "4. Tambahkan teks, stiker, transisi. 5. Verifikasi dan render."), "",
          "- [ ] `npx tsc --noEmit` " + L("passes", "lolos"),
          "- [ ] " + L("Stills compared by eye with the reference frames", "Still dibandingkan secara visual dengan frame referensi")
          + f": `npx remotion still Main out/f.png --frame=N`, N = {', '.join(map(str, stills[:16]))}",
          "- [ ] " + L("Every cut lands on its frame; no empty or black frame that the reference does not have", "Setiap potongan jatuh tepat di frame-nya; tidak ada frame kosong/hitam yang tidak ada di referensi"),
          "- [ ] " + L("Text is readable, inside the frame, on time", "Teks terbaca, berada di dalam frame, tepat waktu"),
          "- [ ] `npx remotion render Main out/video.mp4`",
          "- [ ] " + L("If the user has the reference video and `rea-video` installed", "Jika user punya video referensi dan `rea-video` terpasang")
          + f": `rea-video compare <{data['sourceName'] or 'reference.mp4'}> out/video.mp4 -o out/compare` "
          + L("and fix the worst moments (meaningful for code-drawn shots)", "lalu perbaiki momen terburuk (bermakna untuk shot yang digambar dengan kode)"),
          "- [ ] " + L("Final report: what matches, what is approximated, which assets are still placeholders",
                       "Laporan akhir: apa yang sudah cocok, apa yang masih perkiraan, asset mana yang masih placeholder"), ""]
    return "\n".join(P)


def remotion_prompt(out: Path, lang: str = "en", brief: str | None = None, dest: Path | None = None, reset: bool = False) -> dict:
    if lang not in PROMPT_LANGS:
        raise ValueError(f"unsupported prompt language {lang!r} (choose from {', '.join(PROMPT_LANGS)})")
    out = Path(out)
    pdir = Path(dest) if dest else out / "remake" / "remotion"
    with using("en"):  # the prompt's measured words and technique notes: English for either prompt language
        data = build(out, pdir, reset=reset)
        text = render_prompt(data, lang, brief)
    prompt = pdir / "PROMPT.md"
    prompt.write_text(text, encoding="utf-8")
    shots = data["shots"]
    return {"prompt": str(prompt), "dir": str(pdir), "shots": len(shots),
            "drawn_in_code": sum(s["kind"] == "code" for s in shots),
            "assets_missing": [s["asset"]["file"] for s in shots if s["asset"] and not s["asset"]["provided"]]}
