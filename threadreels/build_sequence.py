#!/usr/bin/env python3
"""Assemble a reel from passages cut out of several clips, then finish it normally.

    python3 tools/build_sequence.py --edl edls/part3.edl \
        --vo vo/r7-deposed-vo_000.wav --script vo/r7-deposed.txt \
        --target 16.0 --out reels/part3.mp4

An EDL is one passage per line, timecodes read off shots.html:

    # part 3 — the break
    reel06-defiance   0.0  4.0   # Farkas beside the empty frame
    reel07-veto       2.0  6.5   # circle drawn, tiling appears
    reel07-veto       7.5  9.6   # the crack crossing both

Why this exists: no take is a failure, only a clip with a good passage and a bad one.
reel03-saccheri holds the best Saccheri quadrilateral in the archive and ends on a glowing
portal; reel06-defiance is exactly right for four seconds and drifts for six. Cutting to
the good passage is far cheaper than regenerating for an ending the model renders badly
anyway — endings are where nearly every generation fails.

The assembled sequence is handed straight to tools/reel_finish.py, so it inherits the
duration guard, loudness normalisation, burned captions and optional --anchor retiming.
"""
import argparse
import shlex
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "raw"
W, H, FPS = 1080, 1920, 24


def probe(p):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                        "-of", "csv=p=0", str(p)], capture_output=True, text=True)
    return float(r.stdout.strip() or 0)


def parse_edl(path):
    """clip in out [# label] — blank lines and # comments ignored."""
    cuts = []
    for n, line in enumerate(Path(path).read_text().splitlines(), 1):
        line = line.split("#")[0].strip()
        if not line:
            continue
        parts = line.split()
        if len(parts) < 3:
            raise SystemExit(f"{path}:{n}: want 'clip in out', got {line!r}")
        name, t_in, t_out = parts[0], float(parts[1]), float(parts[2])
        clip = RAW / (name if name.endswith(".mp4") else name + ".mp4")
        if not clip.exists():
            raise SystemExit(f"{path}:{n}: no such clip {clip}")
        dur = probe(clip)
        if not (0 <= t_in < t_out <= dur + 0.05):
            raise SystemExit(f"{path}:{n}: {t_in}-{t_out} outside {clip.name} (0-{dur:.2f}s)")
        cuts.append((clip, t_in, min(t_out, dur)))
    if not cuts:
        raise SystemExit(f"{path}: no passages")
    return cuts


def assemble(cuts, dest):
    """Trim each passage, normalise to a common size/fps, concat.

    Clips differ in resolution (Veo browser gives 720x1280, the API gave 1080x1920), so
    every passage is scaled and padded to the same frame before concat — otherwise the
    concat filter refuses, or worse, silently takes the first stream's geometry.
    """
    ins, chain, labels = [], [], []
    for i, (clip, a, b) in enumerate(cuts):
        ins += ["-i", str(clip)]
        chain.append(
            f"[{i}:v]trim=start={a:.3f}:end={b:.3f},setpts=PTS-STARTPTS,"
            f"scale={W}:{H}:force_original_aspect_ratio=decrease,"
            f"pad={W}:{H}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps={FPS}[p{i}]"
        )
        labels.append(f"[p{i}]")
    chain.append("".join(labels) + f"concat=n={len(cuts)}:v=1:a=0[out]")
    cmd = ["ffmpeg", "-v", "error", "-y", *ins, "-filter_complex", "; ".join(chain),
           "-map", "[out]", "-c:v", "libx264", "-preset", "medium", "-crf", "16",
           "-pix_fmt", "yuv420p", str(dest)]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        print(r.stderr[-2000:], file=sys.stderr)
        raise SystemExit("assemble failed")
    return probe(dest)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--edl", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--vo")
    ap.add_argument("--script")
    ap.add_argument("--target", type=float)
    ap.add_argument("--anchor", action="append", default=[])
    ap.add_argument("--keep-assembly", help="also write the raw concat here, for inspection")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    cuts = parse_edl(a.edl)
    total = sum(b - x for _, x, b in cuts)
    print(f"{len(cuts)} passages, {total:.2f}s of source material:")
    for clip, x, b in cuts:
        print(f"  {clip.stem:<28} {x:6.2f}-{b:6.2f}  ({b - x:.2f}s)")
    if a.target:
        print(f"  -> stretched {a.target / total:.3f}x to reach {a.target:.2f}s")
    if a.dry_run:
        return 0

    tmp = Path(a.keep_assembly) if a.keep_assembly else \
        Path(tempfile.gettempdir()) / f"seq_{Path(a.out).stem}.mp4"
    got = assemble(cuts, tmp)
    print(f"assembled {got:.3f}s -> {tmp}")

    if not (a.vo and a.script and a.target):
        print("no --vo/--script/--target; stopping at the assembly")
        return 0

    cmd = [sys.executable, str(ROOT / "tools" / "reel_finish.py"),
           "--raw", str(tmp), "--vo", a.vo, "--script", a.script,
           "--target", str(a.target), "--out", a.out, "--force"]
    for an in a.anchor:
        cmd += ["--anchor", an]
    print("  " + " ".join(shlex.quote(c) for c in cmd[:6]) + " …")
    return subprocess.run(cmd).returncode


if __name__ == "__main__":
    sys.exit(main())
