#!/usr/bin/env python3
"""Finish a reel: slow the source clip, burn in forced-aligned captions, mux the VO.

    python3 tools/reel_finish.py \
        --raw  series/reel01-euclid.mp4 \
        --vo   vo/reel01-complication-slow-vo_000.wav \
        --script vo/reel01-complication.txt \
        --target 17.0 \
        --out  series/reel01-euclid-master-1080p24-captioned.mp4

Why this exists instead of tools/reel_pipeline.py's mux_final():
  * That one ended the output with `-shortest` while feeding a *finite* mov_text
    subtitle stream. The subtitle track therefore set the output length and every
    master got cut to ~10s, discarding half the slowed footage and clipping the
    narration mid-word. Here the duration is stated explicitly with `-t` and
    asserted against the VO before ffmpeg runs.
  * Captions are burned in (Pillow plates + `overlay`) because this ffmpeg build
    has no libass. Soft mov_text tracks do not render on Instagram/TikTok.
"""
import argparse
import json
import shlex
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CAPTION_VENV = ROOT / "captions" / ".venv" / "bin" / "python"
CAPTION_RENDER = ROOT / "tools" / "caption_render.py"

W, H, FPS = 1080, 1920, 24
CAPTION_STRIP_H = 340
CAPTION_BOTTOM_Y = 1500  # keep clear of the platform's bottom UI furniture


def probe_duration(path):
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "csv=p=0", str(path)],
        capture_output=True, text=True, check=True,
    )
    return float(out.stdout.strip())


def build_retime(anchors, raw_dur, total):
    """Piecewise time-warp: pin source moments to final moments.

    Uniform slowdown means a visual event lands wherever the arithmetic puts it. Anchors
    let you say "the amber figure enters at source 6.5s and the narration reaches 'the
    fifth' at final 12.1s" and have those meet exactly. Each span between anchors gets its
    own factor, so events either side stay put.

    anchors: [(source_t, final_t)] strictly increasing in both, exclusive of the
    implicit (0,0) and (raw_dur, total) endpoints.
    Returns (filter_prefix, label) producing a single retimed stream labelled [rt].
    """
    pts = [(0.0, 0.0)] + sorted(anchors) + [(raw_dur, total)]
    for (s0, f0), (s1, f1) in zip(pts, pts[1:]):
        if s1 <= s0 or f1 <= f0:
            raise SystemExit(f"anchors must increase in both axes: {(s0, f0)} -> {(s1, f1)}")

    n = len(pts) - 1
    parts = [f"[0:v]split={n}" + "".join(f"[s{i}]" for i in range(n))]
    for i, ((s0, f0), (s1, f1)) in enumerate(zip(pts, pts[1:])):
        fac = (f1 - f0) / (s1 - s0)
        if fac < 0.9:
            print(f"  [warn] segment {i} SPEEDS UP ({fac:.2f}x) — source {s0:.2f}-{s1:.2f}s")
        elif fac > 3.5:
            print(f"  [warn] segment {i} stretches {fac:.2f}x — minterpolate may look soft")
        else:
            print(f"  segment {i}: source {s0:.2f}-{s1:.2f}s -> final {f0:.2f}-{f1:.2f}s  ({fac:.3f}x)")
        parts.append(f"[s{i}]trim=start={s0:.4f}:end={s1:.4f},"
                     f"setpts=(PTS-STARTPTS)*{fac:.6f}[t{i}]")
    parts.append("".join(f"[t{i}]" for i in range(n)) + f"concat=n={n}:v=1:a=0[rt]")
    return parts


def build_filtergraph(factor, caps, lead, total, n_inputs, anchors=None, raw_dur=None):
    """Retime (uniform or piecewise), interpolate, scale, then overlay caption plates."""
    if anchors:
        chain = build_retime(anchors, raw_dur, total)
        src = "[rt]"
    else:
        chain = []
        src = f"[0:v]setpts={factor:.6f}*PTS"
        chain.append(f"{src}[u0]")
        src = "[u0]"
    chain.append(
        f"{src}minterpolate='fps={FPS}:mi_mode=mci:mc_mode=aobmc',"
        f"scale={W}:{H},setsar=1[v0]"
    )
    cur = "v0"
    y = CAPTION_BOTTOM_Y - CAPTION_STRIP_H
    for i, c in enumerate(caps):
        nxt = f"v{i + 1}"
        s, e = c["start"] + lead, c["end"] + lead
        # input 0 is the video, 1 is the VO, so plates start at index 2
        chain.append(
            f"[{cur}][{i + 2}:v]overlay=x=0:y={y}:"
            f"enable='between(t,{s:.3f},{e:.3f})'[{nxt}]"
        )
        cur = nxt
    chain.append(f"[{cur}]trim=duration={total:.3f},setpts=PTS-STARTPTS[v]")

    # Normalise loudness before anything else touches the audio. Qwen3-TTS output varies
    # enormously between takes of the same voice — measured across one batch with an
    # identical instruct: -21.6, -38.5, -23.1, -26.0 and -33.1 LUFS, a 17 LUFS spread.
    # Un-normalised, a series reads as several different voices. -16 LUFS sits just under
    # the usual social target with headroom; -1.5 dBTP keeps lossy re-encodes from clipping.
    delay = int(round(lead * 1000))
    chain.append(f"[1:a]loudnorm=I=-16:TP=-1.5:LRA=11,"
                 f"adelay={delay}|{delay},apad,atrim=duration={total:.3f}[a]")
    return "; ".join(chain)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw", required=True)
    ap.add_argument("--vo", required=True)
    ap.add_argument("--script", required=True)
    ap.add_argument("--out", required=True)
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--target", type=float, help="finished duration in seconds")
    g.add_argument("--factor", type=float, help="slowdown factor instead of --target")
    ap.add_argument("--lead", type=float, default=0.3, help="VO delay (s)")
    ap.add_argument("--min-tail", type=float, default=1.0,
                    help="required silence after the VO ends (s)")
    ap.add_argument("--font-size", type=int, default=54)
    ap.add_argument("--no-captions", action="store_true")
    ap.add_argument("--anchor", action="append", default=[], metavar="SRC:FINAL",
                    help="pin a source-clip moment to a finished-reel moment, e.g. 6.5:12.1. "
                         "Repeatable. Without any, the clip is slowed uniformly.")
    ap.add_argument("--force", action="store_true", help="overwrite an existing --out")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    raw, vo = Path(args.raw), Path(args.vo)
    out = Path(args.out)
    for p in (raw, vo, Path(args.script)):
        if not p.exists():
            raise SystemExit(f"missing input: {p}")
    if out.exists() and not (args.force or args.dry_run):
        raise SystemExit(f"{out} exists; pass --force to overwrite")

    raw_dur, vo_dur = probe_duration(raw), probe_duration(vo)
    factor = args.factor if args.factor else args.target / raw_dur
    total = raw_dur * factor

    # The guard the old mux lacked: the picture must outlast the narration.
    need = args.lead + vo_dur + args.min_tail
    if total < need:
        raise SystemExit(
            f"video would be {total:.2f}s but the VO needs {need:.2f}s "
            f"(lead {args.lead} + vo {vo_dur:.2f} + tail {args.min_tail}). "
            f"Raise --target to at least {need:.2f} (factor {need / raw_dur:.3f})."
        )

    anchors = []
    for a_ in args.anchor:
        try:
            st, ft = (float(x) for x in a_.split(":"))
        except ValueError:
            raise SystemExit(f"--anchor wants SRC:FINAL in seconds, got {a_!r}")
        if not (0 < st < raw_dur):
            raise SystemExit(f"--anchor source {st} outside the clip (0-{raw_dur:.2f}s)")
        if not (0 < ft < total):
            raise SystemExit(f"--anchor final {ft} outside the reel (0-{total:.2f}s)")
        anchors.append((st, ft))

    print(f"source {raw.name}: {raw_dur:.3f}s -> {total:.3f}s "
          f"({'piecewise, ' + str(len(anchors)) + ' anchor(s)' if anchors else f'uniform {factor:.3f}x'})")
    print(f"vo {vo.name}: {vo_dur:.3f}s, lead {args.lead}s, tail {total - args.lead - vo_dur:.2f}s")

    caps = []
    if not args.no_captions:
        capdir = out.parent / "_captions" / out.stem
        r = subprocess.run(
            [str(CAPTION_VENV), str(CAPTION_RENDER), "--wav", str(vo),
             "--script", str(args.script), "--outdir", str(capdir),
             "--width", str(W), "--font-size", str(args.font_size),
             "--strip-height", str(CAPTION_STRIP_H)],
            capture_output=True, text=True,
        )
        print(r.stdout.strip() or r.stderr.strip()[-800:])
        if r.returncode != 0:
            raise SystemExit("caption render failed")
        caps = json.loads((capdir / "manifest.json").read_text())

    cmd = ["ffmpeg", "-y", "-i", str(raw), "-i", str(vo)]
    for c in caps:
        cmd += ["-i", c["png"]]
    cmd += [
        "-filter_complex", build_filtergraph(factor, caps, args.lead, total, 2 + len(caps),
                                             anchors=anchors, raw_dur=raw_dur),
        "-map", "[v]", "-map", "[a]",
        "-t", f"{total:.3f}",
        "-c:v", "libx264", "-preset", "slow", "-crf", "18", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "192k",
        str(out),
    ]
    if args.dry_run:
        print(" ".join(shlex.quote(c) for c in cmd))
        return 0

    out.parent.mkdir(parents=True, exist_ok=True)
    print(f"muxing {len(caps)} caption plates -> {out.name} (this runs minterpolate; be patient)")
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        print(r.stderr[-3000:], file=sys.stderr)
        raise SystemExit("ffmpeg failed")

    got = probe_duration(out)
    print(f"wrote {out} — {got:.3f}s")
    if abs(got - total) > 0.35:
        raise SystemExit(f"DURATION MISMATCH: wanted {total:.3f}s, got {got:.3f}s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
