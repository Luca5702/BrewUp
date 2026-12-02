#!/usr/bin/env python3
"""BrewUp Audio Standardization & Placeholder Synth Pipeline (`tools/audio_pipe.py`).

Features:
  1. `process`: Uses FFmpeg to trim leading/trailing dead silence (zero playback latency),
     normalizes loudness via EBU R128 (`-16 LUFS` for SFX, `-18 LUFS` for BGM), and routes
     short SFX to uncompressed 44.1kHz 16-bit `.wav` and long BGM/ambience to Vorbis `.ogg`.
  2. `align-stems`: Pads/trims multi-layer BGM tracks (base/drums/melody) to identical duration
     and encodes `.ogg` stems ready for Godot 4's `AudioStreamSynchronized` dynamic music node.
  3. `synth-placeholders`: Pure-NumPy procedural synthesis of 5 CC0 alchemy placeholder SFX
     (`cauldron_bubble`, `mortar_grind`, `bottle_clink`, `overbrew_warning`, `coin_chime`).
"""

from __future__ import annotations

import argparse
import subprocess
import wave
from pathlib import Path

import numpy as np

from manifest import record_asset


def ffprobe_duration(path: Path) -> float:
    out = subprocess.check_output(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(path),
        ],
        text=True,
    ).strip()
    return float(out)


def process_one_audio(
    in_path: Path,
    out_path: Path,
    *,
    kind: str,
    target_lufs: float | None,
    trim_silence: bool,
    ai_generated: bool,
    license_id: str,
) -> None:
    lufs = target_lufs if target_lufs is not None else (-16.0 if kind == "sfx" else -18.0)
    filters: list[str] = []
    if trim_silence:
        filters.append(
            "silenceremove=start_periods=1:start_silence=0.01:start_threshold=-48dB,"
            "areverse,silenceremove=start_periods=1:start_silence=0.02:start_threshold=-48dB,areverse"
        )
    filters.append(f"loudnorm=I={lufs}:TP=-1.5:LRA=11")
    af = ",".join(filters)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = ["ffmpeg", "-y", "-v", "error", "-i", str(in_path), "-af", af, "-ar", "44100"]
    if out_path.suffix.lower() == ".ogg" or kind == "bgm":
        out_path = out_path.with_suffix(".ogg")
        cmd += ["-c:a", "libvorbis", "-q:a", "5", str(out_path)]
    else:
        out_path = out_path.with_suffix(".wav")
        cmd += ["-ac", "1", "-c:a", "pcm_s16le", str(out_path)]

    subprocess.run(cmd, check=True)
    dur = round(ffprobe_duration(out_path), 3)
    record_asset(
        out_path,
        category=f"audio_{kind}",
        tool="tools/audio_pipe.py:process",
        source=in_path.name,
        license_id=license_id,
        ai_generated=ai_generated,
        params={"target_lufs": lufs, "duration_sec": dur, "trimmed_silence": trim_silence},
    )
    print(f"[audio_pipe] Processed {kind} -> {out_path} ({dur}s, {lufs} LUFS)")


def cmd_process(args: argparse.Namespace) -> None:
    in_path = Path(args.input)
    out_path = Path(args.output)
    if in_path.is_dir():
        exts = {".wav", ".mp3", ".ogg", ".flac", ".m4a"}
        files = sorted(p for p in in_path.iterdir() if p.suffix.lower() in exts)
        out_path.mkdir(parents=True, exist_ok=True)
        ext = ".ogg" if args.kind == "bgm" else ".wav"
        for f in files:
            process_one_audio(
                f,
                out_path / f"{f.stem}{ext}",
                kind=args.kind,
                target_lufs=args.lufs,
                trim_silence=not args.no_trim,
                ai_generated=args.ai_generated,
                license_id=args.license,
            )
    else:
        process_one_audio(
            in_path,
            out_path,
            kind=args.kind,
            target_lufs=args.lufs,
            trim_silence=not args.no_trim,
            ai_generated=args.ai_generated,
            license_id=args.license,
        )


def cmd_align_stems(args: argparse.Namespace) -> None:
    out_dir = Path(args.output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    stems = [Path(s) for s in args.stems]
    max_dur = max(ffprobe_duration(s) for s in stems)

    for s in stems:
        out_file = out_dir / f"{s.stem}.ogg"
        af = f"apad,atrim=0:{max_dur:.6f},loudnorm=I=-18:TP=-1.5:LRA=11"
        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-v",
                "error",
                "-i",
                str(s),
                "-af",
                af,
                "-ar",
                "44100",
                "-c:a",
                "libvorbis",
                "-q:a",
                "5",
                str(out_file),
            ],
            check=True,
        )
        record_asset(
            out_file,
            category="audio_bgm_stem",
            tool="tools/audio_pipe.py:align-stems",
            source=s.name,
            license_id=args.license,
            ai_generated=args.ai_generated,
            params={"aligned_duration_sec": round(max_dur, 4)},
        )
        print(f"[audio_pipe] Aligned BGM stem -> {out_file} ({max_dur:.3f}s)")


def write_wav(path: Path, samples: np.ndarray, sr: int = 44100) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    # Intentionally add 80ms silence padding so `process` can prove silence trimming works
    pad = np.zeros(int(sr * 0.08), dtype=np.float32)
    full = np.concatenate([pad, samples.astype(np.float32), pad])
    pcm = np.clip(full * 0.45, -1.0, 1.0)
    pcm16 = (pcm * 32767.0).astype(np.int16)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm16.tobytes())


def cmd_synth_placeholders(args: argparse.Namespace) -> None:
    sr = 44100
    out_dir = Path(args.output_dir)
    rng = np.random.default_rng(42)

    # 1. Cauldron bubble (upward pitch-swept sine pops)
    t_bub = np.linspace(0, 0.55, int(sr * 0.55), endpoint=False)
    bub = np.zeros_like(t_bub)
    for start, f0, f1 in [(0.02, 180, 520), (0.19, 220, 640), (0.36, 160, 480)]:
        mask = (t_bub >= start) & (t_bub < start + 0.12)
        lt = t_bub[mask] - start
        freq = f0 + (f1 - f0) * (lt / 0.12) ** 1.6
        env = np.sin(np.pi * lt / 0.12) ** 1.2
        bub[mask] += np.sin(2 * np.pi * np.cumsum(freq) / sr) * env
    write_wav(out_dir / "cauldron_bubble.wav", bub, sr)

    # 2. Mortar grind (filtered noise burst + stone thud)
    t_gr = np.linspace(0, 0.28, int(sr * 0.28), endpoint=False)
    thud = np.sin(2 * np.pi * (140 * np.exp(-18 * t_gr)) * t_gr) * np.exp(-22 * t_gr)
    grit = rng.normal(0, 0.5, len(t_gr)) * np.exp(-12 * t_gr)
    write_wav(out_dir / "mortar_grind.wav", thud + grit, sr)

    # 3. Glass bottle clink (high inharmonic modal partials)
    t_cl = np.linspace(0, 0.32, int(sr * 0.32), endpoint=False)
    clink = (
        0.6 * np.sin(2 * np.pi * 2180 * t_cl) * np.exp(-18 * t_cl)
        + 0.4 * np.sin(2 * np.pi * 3490 * t_cl) * np.exp(-26 * t_cl)
        + 0.25 * np.sin(2 * np.pi * 5120 * t_cl) * np.exp(-38 * t_cl)
    )
    write_wav(out_dir / "bottle_clink.wav", clink, sr)

    # 4. Overbrew warning beep (urgent two-pulse alchemical chime)
    t_al = np.linspace(0, 0.42, int(sr * 0.42), endpoint=False)
    env_al = ((t_al < 0.16) | ((t_al >= 0.22) & (t_al < 0.38))).astype(np.float32)
    alarm = (np.sin(2 * np.pi * 880 * t_al) + 0.35 * np.sin(2 * np.pi * 1760 * t_al)) * env_al
    write_wav(out_dir / "overbrew_warning.wav", alarm, sr)

    # 5. Gold coin chime (bright major fifth arpeggio)
    t_co = np.linspace(0, 0.45, int(sr * 0.45), endpoint=False)
    n1 = np.sin(2 * np.pi * 1318.5 * t_co) * np.exp(-10 * t_co)
    n2 = np.where(
        t_co >= 0.08,
        np.sin(2 * np.pi * 1975.5 * np.maximum(0, t_co - 0.08)) * np.exp(-8 * np.maximum(0, t_co - 0.08)),
        0.0,
    )
    write_wav(out_dir / "coin_chime.wav", 0.6 * n1 + 0.65 * n2, sr)
    print(f"[audio_pipe] Synthesized 5 raw placeholder SFX in {out_dir}")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="BrewUp audio normalization & stem alignment CLI")
    sub = p.add_subparsers(dest="cmd", required=True)

    p_proc = sub.add_parser("process", help="Trim silence, normalize LUFS, encode wav/ogg")
    p_proc.add_argument("input")
    p_proc.add_argument("output")
    p_proc.add_argument("--kind", choices=["sfx", "bgm"], default="sfx")
    p_proc.add_argument("--lufs", type=float, default=None)
    p_proc.add_argument("--no-trim", action="store_true")
    p_proc.add_argument("--ai-generated", action="store_true")
    p_proc.add_argument("--license", default="CC0")
    p_proc.set_defaults(func=cmd_process)

    p_stem = sub.add_parser("align-stems", help="Align multi-track BGM stems to identical length")
    p_stem.add_argument("output_dir")
    p_stem.add_argument("stems", nargs="+")
    p_stem.add_argument("--ai-generated", action="store_true")
    p_stem.add_argument("--license", default="MIT-ACE-Step-1.5")
    p_stem.set_defaults(func=cmd_align_stems)

    p_syn = sub.add_parser("synth-placeholders", help="Generate procedural alchemy SFX")
    p_syn.add_argument("output_dir")
    p_syn.set_defaults(func=cmd_synth_placeholders)

    return p


if __name__ == "__main__":
    parser = build_parser()
    ns = parser.parse_args()
    ns.func(ns)
