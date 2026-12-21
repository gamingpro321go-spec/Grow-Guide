"""Build a narrated training video from a module definition.

Everything here uses what the machine already has: Windows SAPI for narration,
Pillow to compose frames, ffmpeg to encode. Nothing is installed, bought or
sent anywhere.

A module is a JSON file:

    {
      "id": "01-introduction",
      "title": "What GrowGuide Foundry Is",
      "track": "Foundry Operations",
      "segments": [
        {"heading": "...", "narration": "...", "screenshot": "overview.png",
         "bullets": ["...", "..."], "callout": "..."}
      ]
    }

Each segment becomes one shot: its narration is synthesised, its duration is
measured from the audio rather than guessed, and the frame is held for exactly
that long. Captions are written as SRT from the same text, so narration and
subtitles cannot drift apart.
"""
from __future__ import annotations

import json
import subprocess
import sys
import textwrap
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
SHOTS = ROOT / "screenshots"
W, H = 1600, 900

# Palette: ink-on-chalk, with the deep green the dashboard itself uses.
BG = (17, 24, 21)
PANEL = (247, 249, 246)
INK = (22, 32, 28)
MUTED = (90, 104, 95)
ACCENT = (31, 90, 62)
RULE = (205, 213, 203)


def font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    for name in (
        ("seguisb.ttf", "segoeuib.ttf", "arialbd.ttf") if bold
        else ("segoeui.ttf", "arial.ttf")
    ):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default()


def mono(size: int) -> ImageFont.FreeTypeFont:
    for name in ("consola.ttf", "cour.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default()


def say(text: str, out_wav: Path) -> float:
    """Synthesise narration with Windows SAPI; return its duration in seconds."""
    ps = (
        "Add-Type -AssemblyName System.Speech; "
        "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
        "$s.Rate = -1; "
        f"$s.SetOutputToWaveFile('{out_wav}'); "
        f"$s.Speak([Console]::In.ReadToEnd()); $s.Dispose()"
    )
    subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
        input=text, text=True, check=True, capture_output=True,
    )
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=nw=1:nk=1", str(out_wav)],
        capture_output=True, text=True, check=True,
    )
    return float(probe.stdout.strip())


def title_card(title: str, subtitle: str, track: str) -> Image.Image:
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    d.rectangle([0, H - 6, W, H], fill=ACCENT)
    d.text((110, 250), track.upper(), font=font(22, True), fill=(140, 170, 150))
    d.text((110, 300), "GROWGUIDE FOUNDRY", font=font(30, True), fill=(200, 212, 202))
    y = 380
    for line in textwrap.wrap(title, 30):
        d.text((110, y), line, font=font(72, True), fill=PANEL)
        y += 86
    if subtitle:
        y += 10
        for line in textwrap.wrap(subtitle, 62):
            d.text((112, y), line, font=font(28), fill=(150, 165, 152))
            y += 42
    return img


def content_frame(seg: dict, module_title: str, n: int, total: int) -> Image.Image:
    """One shot: heading, the real screenshot if there is one, and the points."""
    img = Image.new("RGB", (W, H), PANEL)
    d = ImageDraw.Draw(img)

    # Header band.
    d.rectangle([0, 0, W, 86], fill=BG)
    d.text((40, 24), module_title, font=font(26, True), fill=PANEL)
    d.text((W - 150, 32), f"{n}/{total}", font=mono(22), fill=(150, 165, 152))
    d.rectangle([0, 86, W, 90], fill=ACCENT)

    d.text((40, 118), seg["heading"], font=font(40, True), fill=INK)
    top = 182

    shot_name = seg.get("screenshot")
    shot_path = SHOTS / shot_name if shot_name else None
    bullets = seg.get("bullets") or []

    if shot_path and shot_path.exists():
        # Screenshot on the left, points on the right -- the viewer sees the
        # real interface and the explanation at the same time.
        shot = Image.open(shot_path).convert("RGB")
        box_w, box_h = 940, 620
        shot.thumbnail((box_w, box_h), Image.LANCZOS)
        x, y = 40, top
        d.rectangle([x - 2, y - 2, x + shot.width + 2, y + shot.height + 2], outline=RULE, width=2)
        img.paste(shot, (x, y))
        tx, tw = 1020, 540
    else:
        tx, tw = 40, W - 80

    ty = top
    for b in bullets:
        for i, line in enumerate(textwrap.wrap(b, 44 if tx > 100 else 92)):
            if i == 0:
                d.ellipse([tx, ty + 11, tx + 9, ty + 20], fill=ACCENT)
            d.text((tx + 22, ty), line, font=font(25), fill=INK)
            ty += 37
        ty += 16

    if seg.get("callout"):
        cy = H - 128
        d.rectangle([40, cy, W - 40, H - 40], fill=(232, 240, 233))
        d.rectangle([40, cy, 46, H - 40], fill=ACCENT)
        for i, line in enumerate(textwrap.wrap(seg["callout"], 118)[:2]):
            d.text((64, cy + 18 + i * 32), line, font=font(24), fill=(20, 60, 42))
    return img


def srt_time(t: float) -> str:
    h, rem = divmod(t, 3600)
    m, s = divmod(rem, 60)
    return f"{int(h):02d}:{int(m):02d}:{int(s):02d},{int((s % 1) * 1000):03d}"


def build(module_path: Path, out_dir: Path) -> dict:
    mod = json.loads(module_path.read_text(encoding="utf-8"))
    # Absolute: ffmpeg resolves concat entries relative to the list file.
    work = (out_dir / "_work" / mod["id"]).resolve()
    work.mkdir(parents=True, exist_ok=True)

    segments = mod["segments"]
    opening = {
        "heading": mod["title"],
        "narration": mod.get("intro") or f"{mod['title']}.",
        "title_card": True,
    }
    shots = [opening] + segments

    concat_lines, srt_parts, clock = [], [], 0.0
    for i, seg in enumerate(shots):
        wav = work / f"{i:02d}.wav"
        dur = say(seg["narration"], wav)
        dur = max(dur + 0.6, 2.5)  # a breath at the end of each shot

        frame = (
            title_card(mod["title"], mod.get("subtitle", ""), mod.get("track", ""))
            if seg.get("title_card")
            else content_frame(seg, mod["title"], i, len(segments))
        )
        png = work / f"{i:02d}.png"
        frame.save(png)

        concat_lines.append(f"file '{png.as_posix()}'\nduration {dur:.3f}")
        srt_parts.append(
            f"{len(srt_parts) + 1}\n{srt_time(clock)} --> {srt_time(clock + dur)}\n"
            + "\n".join(textwrap.wrap(seg["narration"], 78)[:3]) + "\n"
        )
        clock += dur

    # The concat demuxer ignores the final duration unless the last file repeats.
    concat_lines.append(f"file '{(work / f'{len(shots) - 1:02d}.png').resolve().as_posix()}'")
    (work / "frames.txt").write_text("\n".join(concat_lines), encoding="utf-8")

    audio_list = "\n".join(f"file '{(work / f'{i:02d}.wav').as_posix()}'" for i in range(len(shots)))
    (work / "audio.txt").write_text(audio_list, encoding="utf-8")

    srt = out_dir / f"{mod['id']}.srt"
    srt.write_text("\n".join(srt_parts), encoding="utf-8")

    video = out_dir / f"{mod['id']}.mp4"
    subprocess.run([
        "ffmpeg", "-y", "-loglevel", "error",
        "-f", "concat", "-safe", "0", "-i", str(work / "frames.txt"),
        "-f", "concat", "-safe", "0", "-i", str(work / "audio.txt"),
        "-c:v", "libx264", "-preset", "medium", "-crf", "20",
        "-pix_fmt", "yuv420p", "-r", "25",
        "-c:a", "aac", "-b:a", "128k",
        "-shortest", str(video),
    ], check=True, capture_output=True)

    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=nw=1:nk=1", str(video)],
        capture_output=True, text=True, check=True,
    )
    return {
        "id": mod["id"],
        "title": mod["title"],
        "video": str(video),
        "srt": str(srt),
        "seconds": round(float(probe.stdout.strip()), 1),
        "shots": len(shots),
    }


if __name__ == "__main__":
    out = Path(sys.argv[2])
    out.mkdir(parents=True, exist_ok=True)
    info = build(Path(sys.argv[1]), out)
    print(json.dumps(info, ensure_ascii=False))
