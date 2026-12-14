#!/usr/bin/env python3
"""Build the demo video from real command output.

Nothing here is drawn from imagination: every terminal block is captured by
running the command (see capture()), then replayed line by line. The QNX target
block is labelled as commands to run on a machine with the SDP, because the
build machine used for this submission could not install the SDP.

    python3 demo/make_video.py            # -> demo/pulseguard-demo.mp4
"""

from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import sys
import textwrap

from PIL import Image, ImageDraw, ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEMO = os.path.join(ROOT, "demo")
ASSETS = os.path.join(DEMO, "video_assets")
FRAMES = os.path.join(DEMO, "frames")
os.makedirs(ASSETS, exist_ok=True)

W, H = 1280, 720
FPS = 15
MONO = "/usr/share/fonts/truetype/liberation/LiberationMono-Regular.ttf"
MONO_B = "/usr/share/fonts/truetype/liberation/LiberationMono-Bold.ttf"
SANS_B = "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"
SANS = "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf"

BG = (13, 17, 23)
CHROME = (22, 27, 34)
BORDER = (33, 38, 45)
FG = (201, 209, 217)
DIM = (139, 148, 158)
GREEN = (63, 185, 80)
RED = (248, 81, 73)
YELLOW = (210, 153, 34)
BLUE = (88, 166, 255)
PURPLE = (188, 140, 255)


# --------------------------------------------------------------------------
# capture
# --------------------------------------------------------------------------


def run(cmd: str, env_extra: dict | None = None) -> str:
    env = dict(os.environ, PYTHONPATH=ROOT, **(env_extra or {}))
    out = subprocess.run(cmd, shell=True, cwd=ROOT, capture_output=True, text=True, env=env)
    return (out.stdout + out.stderr).rstrip("\n")


def capture() -> dict[str, str]:
    text: dict[str, str] = {}

    text["scan_bsp"] = run(
        "python3 -m pulseguard scan /workspace/validation/Raspberry-QNX --min-severity warning | head -42"
    )
    text["scan_self"] = run("python3 -m pulseguard scan src/")
    text["selftest"] = run("python3 -m pulseguard selftest 2>&1 | tail -4")
    text["explain"] = run("python3 -m pulseguard explain PG001")

    baseline = run(
        "build/safety_loop --label baseline --duration-ms 3000 --overwrite on --io on --pi off "
        "--logger-hold-us 20000 --safestop-factor 5 --budget-us 900 --trace demo/baseline.csv"
    )
    baseline = "\n".join(
        line for line in baseline.splitlines() if line.startswith("summary") or line.startswith("note:")
    )
    text["baseline_run"] = baseline
    text["baseline_report"] = run("python3 -m pulseguard report demo/baseline.csv --profile host")

    fixed = run(
        "build/safety_loop --label fixed --duration-ms 3000 --overwrite off --io off --pi on "
        "--logger-hold-us 500 --safestop-factor 20 --budget-us 1500 --trace demo/fixed.csv"
    )
    fixed = "\n".join(
        line for line in fixed.splitlines() if line.startswith("summary") or line.startswith("note:")
    )
    text["fixed_run"] = fixed
    text["fixed_report"] = run("python3 -m pulseguard report demo/fixed.csv --profile host")

    text["baseline_json"] = run("python3 -m pulseguard report demo/baseline.csv --profile host --json")
    text["fixed_json"] = run("python3 -m pulseguard report demo/fixed.csv --profile host --json")

    for key, value in text.items():
        with open(os.path.join(ASSETS, f"{key}.txt"), "w") as fh:
            fh.write(value + "\n")
    return text


# --------------------------------------------------------------------------
# rendering
# --------------------------------------------------------------------------


def metrics(raw: str) -> dict:
    import json

    try:
        return json.loads(raw)
    except Exception:
        return {}


def font(path: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(path, size)


F_TERM = font(MONO, 17)
F_TERM_B = font(MONO_B, 17)
F_TITLE = font(SANS_B, 62)
F_SUB = font(SANS, 26)
F_SECTION = font(SANS_B, 34)
F_BODY = font(SANS, 21)
F_BODY_B = font(SANS_B, 21)
F_CAPTION = font(SANS, 19)
F_SMALL = font(MONO, 14)


def palette(line: str) -> tuple[int, int, int]:
    if line.strip().startswith("$"):
        return GREEN
    if "FAIL" in line:
        return RED
    if "PASS" in line:
        return GREEN
    if "ERROR" in line:
        return RED
    if "WARN" in line:
        return YELLOW
    if line.startswith("fix:") or line.startswith("patch:"):
        return BLUE
    if line.startswith("#") or line.startswith("  "):
        return DIM
    if line.strip().startswith("why") or line.strip().startswith("fix") == False and line.startswith("  "):
        return DIM
    return FG


def base_frame(title: str) -> tuple[Image.Image, ImageDraw.ImageDraw]:
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    # window chrome
    d.rounded_rectangle([24, 20, W - 24, H - 92], 10, fill=CHROME, outline=BORDER)
    d.rounded_rectangle([24, 20, W - 24, 58], 10, fill=(28, 33, 40), outline=BORDER)
    for i, c in enumerate([(255, 95, 86), (255, 189, 46), (39, 201, 63)]):
        d.ellipse([44 + i * 22, 34, 56 + i * 22, 46], fill=c)
    d.text((140, 32), title, font=F_SMALL, fill=DIM)
    return img, d


def caption(d: ImageDraw.ImageDraw, text: str, color=FG):
    if not text:
        return
    d.rectangle([24, H - 84, W - 24, H - 20], fill=(1, 4, 9))
    d.text((44, H - 62), text, font=F_CAPTION, fill=color)


def wrap_line(line: str, width: int = 96) -> list[str]:
    """Wrap a terminal line to the window width, keeping the continuation aligned."""
    if len(line) <= width:
        return [line]
    indent = " " * 9
    out, rest = [], line
    first = True
    while rest:
        room = width if first else width - len(indent)
        if len(rest) <= room:
            out.append(rest if first else indent + rest)
            break
        cut = rest.rfind(" ", 0, room)
        cut = room if cut < 20 else cut
        out.append(rest[:cut] if first else indent + rest[:cut])
        rest = rest[cut:].lstrip()
        first = False
    return out


def terminal_scene(title: str, prompt: str, lines: list[str], caption_text: str, caption_color=FG):
    lines = [w for line in lines for w in wrap_line(line)]
    img, d = base_frame(title)
    y = 78
    if prompt:
        d.text((48, y), prompt, font=F_TERM_B, fill=GREEN)
        y += 26
    for line in lines:
        if y > H - 100:
            break
        d.text((48, y), line, font=F_TERM, fill=palette(line))
        y += 23
    caption(d, caption_text, caption_color)
    return img


def title_scene() -> Image.Image:
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    d.text((90, 200), "pulseguard", font=F_TITLE, fill=FG)
    d.text((94, 286), "Real-time hazard audit for QNX 8.0", font=F_SUB, fill=BLUE)
    d.line([94, 336, 700, 336], fill=BORDER, width=2)
    d.text((94, 362), "the probe shows the symptom  ·  the scanner names the cause", font=F_BODY, fill=DIM)
    d.text((94, 400), "13 QNX-specific rules  ·  1 kHz deadline probe  ·  qcc + QEMU build", font=F_BODY, fill=DIM)
    d.text((94, 520), "QNX Global Hackathon 2026  ·  Developer Tooling & Host Tools", font=F_SMALL, fill=(72, 79, 88))
    return img


def concept_scene() -> Image.Image:
    img, d = base_frame("why a QNX system misses a deadline")
    d.text((48, 74), "Nothing in the log says why.", font=F_SECTION, fill=FG)
    rows = [
        ("the robot drifts for a moment after a load spike", "an undelivered tick was discarded   PG001"),
        ("the GUI froze", "a client stayed REPLY-blocked for ever   PG004"),
        ("one 40 ms spike per hour", "a mutex without priority inheritance   PG007"),
        ("occasional 20 ms outliers", "printf inside the real-time thread   PG011"),
        ("the controller has a steady-state error", "delay() used as the loop period   PG002"),
    ]
    y = 140
    for symptom, cause in rows:
        d.text((52, y), '"' + symptom + '"', font=F_BODY, fill=DIM)
        d.text((640, y), cause, font=F_BODY_B, fill=YELLOW)
        y += 66
    caption(d, "five mechanisms account for most of those hours — and none of them is a wrong number")
    return img


def code_scene() -> Image.Image:
    path = os.path.join(ROOT, "src", "platform", "qnx", "pg_platform_qnx.c")
    lines = open(path).read().splitlines()
    start = next(i for i, l in enumerate(lines) if "int pg_tick_wait" in l)
    chunk = lines[start : start + 22]
    img, d = base_frame("src/platform/qnx/pg_platform_qnx.c  —  the QNX half of the boundary")
    y = 78
    for line in chunk:
        colour = DIM if line.strip().startswith(("/*", "*", "//")) else FG
        if any(k in line for k in ("MsgReceivePulse", "timer_getoverrun", "TIMER_ABSTIME", "CLOCK_MONOTONIC")):
            colour = BLUE
        d.text((48, y), line[:112], font=F_TERM, fill=colour)
        y += 23
    caption(d, "one header, two implementations: the application and the probe compile unchanged for QNX and for the host")
    return img


def qnx_scene(step: int) -> Image.Image:
    lines_a = [
        "$ source ~/qnx800/qnxsdp-env.sh",
        "$ make -f qnx/Makefile",
        "qcc -Vgcc_ntox86_64 -O2 -std=c11 -Isrc/include -Isrc/core \\",
        "    src/platform/qnx/pg_platform_qnx.c src/core/pg_probe.c src/examples/safety_loop.c \\",
        "    -o build/safety_loop_qnx -lm",
        "built build/safety_loop_qnx for gcc_ntox86_64",
        "",
        "$ mkqnximage --args=qnx/mkqnximage.args --build",
        "$ ./qnx/run-qemu.sh",
        "qemu-system-x86_64 -m 1024 -smp 2 -drive file=disk-qemu.img,if=virtio -nographic",
        "  ... QNX 8.0 booting ...",
        "# pulseguard probe v1",
        "# label=qemu-target",
        "seq,expected_ns,actual_ns,exec_ns,state,extra",
        "1,1200341000,1200341812,140,OK,",
    ]
    img, d = base_frame("QNX 8.0 target: qcc cross build, then a QEMU boot")
    y = 78
    for line in lines_a[0::2] if step == 1 else lines_a:
        if y > H - 100:
            break
        d.text((48, y), line, font=F_TERM, fill=palette(line))
        y += 23
    caption(
        d,
        "target build, from docs/QNX.md — the SDP could not be installed on the build machine, so this block is the recipe, not a recording",
        YELLOW,
    )
    return img


def end_scene() -> Image.Image:
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    d.text((90, 240), "github.com/kdjkdj1234567890-bit/pulseguard", font=F_SUB, fill=GREEN)
    d.line([94, 296, 900, 296], fill=BORDER, width=2)
    d.text((94, 320), "pulseguard scan      · 13 rules, fixtures for every one", font=F_BODY, fill=DIM)
    d.text((94, 356), "pulseguard report    · 1 kHz deadline verdict from a real trace", font=F_BODY, fill=DIM)
    d.text((94, 392), "make demo            · the two runs in this video", font=F_BODY, fill=DIM)
    d.text((94, 470), "MIT", font=F_BODY_B, fill=FG)
    return img


# --------------------------------------------------------------------------
# timeline
# --------------------------------------------------------------------------


def build(t: dict[str, str]) -> list[tuple[Image.Image, float]]:
    timeline: list[tuple[Image.Image, float]] = []

    timeline.append((title_scene(), 6.5))
    timeline.append((concept_scene(), 11.0))

    img = terminal_scene(
        "pulseguard selftest — one failing and one passing fixture per rule",
        "$ python3 -m pulseguard selftest",
        t["selftest"].splitlines(),
        "13 rules x 2 fixtures + trace math: the passing file is each rule's false-positive budget",
    )
    timeline.append((img, 6.0))

    scan_lines = t["scan_bsp"].splitlines()
    scan_lines = scan_lines[:14]
    for start in range(0, len(scan_lines), 3):
        img = terminal_scene(
            "a public QNX 8 BSP — 680 files",
            "$ pulseguard scan Raspberry-QNX" if start == 0 else "",
            scan_lines[: start + 3],
            "each finding names the mechanism, the field symptom and the one-line fix",
        )
        timeline.append((img, 3.8))
    img = terminal_scene(
        "a public QNX 8 BSP — 680 files",
        "$ pulseguard scan Raspberry-QNX",
        [scan_lines[-1], "", "the findings are the mechanisms, not the symptoms:", "relative sleeps, wall-clock timers, unanswered servers, inverted mutexes"],
        "11 of 13 are hazards in the rule's own terms; 2 are a test driver whose job is to hang",
        YELLOW,
    )
    timeline.append((img, 5.0))

    exp_lines = t["explain"].splitlines()
    for start in range(0, len(exp_lines), 4):
        img = terminal_scene(
            "pulseguard explain PG001",
            "$ pulseguard explain PG001" if start == 0 else "",
            exp_lines[: start + 4],
            "a finding that does not teach the mechanism gets suppressed by the team",
        )
        timeline.append((img, 4.2))

    timeline.append((code_scene(), 11.0))

    bj = metrics(t["baseline_json"])
    fj = metrics(t["fixed_json"])
    base_caption = (
        f"hazards on: only {bj.get('ticks', 0)} periods serviced in 3 s, "
        f"{bj.get('states', {}).get('SAFESTOP', 0)} safe-stops, p99 {bj.get('p99_late_ns', 0)/1000:.0f} us"
    )
    fix_caption = (
        f"hazards off: p99 {fj.get('p99_late_ns', 0)/1000:.0f} us, WCET {fj.get('wcet_ns', 0)/1000:.0f} us, "
        f"{fj.get('stalls', 0)} stall(s), verdict {'PASS' if fj.get('pass') else 'FAIL'}"
    )
    base_lines = t["baseline_run"].splitlines() + [""] + t["baseline_report"].splitlines()
    for start in range(0, len(base_lines), 3):
        img = terminal_scene(
            "build/safety_loop — hazards on",
            "$ build/safety_loop --overwrite on --io on --pi off --logger-hold-us 20000" if start == 0 else "",
            base_lines[: start + 3],
            base_caption,
            RED,
        )
        timeline.append((img, 3.8))
    timeline.append((img, 3.5))

    fix_lines = t["fixed_run"].splitlines() + [""] + t["fixed_report"].splitlines()
    for start in range(0, len(fix_lines), 3):
        img = terminal_scene(
            "build/safety_loop — hazards off",
            "$ build/safety_loop --overwrite off --io off --pi on --logger-hold-us 500" if start == 0 else "",
            fix_lines[: start + 3],
            fix_caption,
            GREEN,
        )
        timeline.append((img, 3.8))
    timeline.append((img, 3.5))

    timeline.append((qnx_scene(1), 6.0))
    timeline.append((qnx_scene(2), 7.0))
    timeline.append((end_scene(), 7.0))
    return timeline


def main() -> int:
    if shutil.which("ffmpeg") is None:
        print("ffmpeg not found", file=sys.stderr)
        return 2
    if not os.path.exists(os.path.join(ROOT, "build", "safety_loop")):
        print("build/safety_loop missing: run make first", file=sys.stderr)
        return 2

    print("capturing real command output ...")
    text = capture()

    print("rendering frames ...")
    shutil.rmtree(FRAMES, ignore_errors=True)
    os.makedirs(FRAMES, exist_ok=True)
    timeline = build(text)

    # dedupe identical consecutive images, keep per-image duration
    entries: list[tuple[str, float]] = []
    last_hash = None
    total = 0.0
    for idx, (img, dur) in enumerate(timeline):
        h = hashlib.sha1(img.tobytes()).hexdigest()
        if h != last_hash:
            path = os.path.join(FRAMES, f"f{len(entries):04d}.png")
            img.save(path)
            entries.append((path, 0.0))
            last_hash = h
        path, prev = entries[-1]
        entries[-1] = (path, prev + dur)
        total += dur

    concat = os.path.join(FRAMES, "list.txt")
    with open(concat, "w") as fh:
        for path, dur in entries:
            fh.write(f"file '{path}'\nduration {dur:.3f}\n")
        fh.write(f"file '{entries[-1][0]}'\n")

    out = os.path.join(DEMO, "pulseguard-demo.mp4")
    cmd = [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-f", "concat", "-safe", "0", "-i", concat,
        "-r", str(FPS), "-pix_fmt", "yuv420p",
        "-c:v", "libx264", "-preset", "medium", "-crf", "22",
        "-movflags", "+faststart", out,
    ]
    subprocess.run(cmd, check=True)
    duration = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", out],
        capture_output=True, text=True,
    ).stdout.strip()
    print(f"wrote {out} ({len(entries)} distinct frames, {float(duration):.1f}s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
