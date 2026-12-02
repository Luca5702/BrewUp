#!/usr/bin/env python3
"""Remote Colab GPU worker: Celtic Tavern BGM Generation + Demucs Stem Splitting.

Invoked remotely by the agent via `google-colab-cli` (`colab exec -f ...`), producing
clean instrumental stems (`/content/out_bgm/bass.wav`, `drums.wav`, `other.wav`) ready
for local `tools/audio_pipe.py align-stems` -> Godot 4 `AudioStreamSynchronized`.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

OUT_DIR = Path("/content/out_bgm")


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    prompt = os.environ.get(
        "BREWUP_BGM_PROMPT",
        "upbeat cozy medieval fantasy tavern instrumental, acoustic lute, wooden flute, "
        "light hand percussion, cheerful Celtic folk loop, no vocals, high clarity",
    )
    duration = float(os.environ.get("BREWUP_BGM_DURATION", "60.0"))

    subprocess.run(
        ["pip", "install", "-q", "git+https://github.com/ace-step/ACE-Step.git", "demucs"],
        check=True,
    )

    from acestep.pipeline_ace_step import ACEStepPipeline  # type: ignore

    print(f"[colab_worker] Generating {duration}s tavern BGM via ACE-Step (MIT)...", flush=True)
    pipe = ACEStepPipeline(dtype="bfloat16")
    full_wav = OUT_DIR / "tavern_full.wav"
    pipe(
        audio_duration=duration,
        prompt=prompt,
        lyrics="[inst]",
        infer_step=60,
        guidance_scale=15.0,
        save_path=str(full_wav),
    )

    print("[colab_worker] Separating dynamic stems via Demucs (MIT)...", flush=True)
    subprocess.run(
        ["demucs", "-n", "htdemucs", "--out", "/tmp/demucs_out", str(full_wav)],
        check=True,
    )
    stem_src = Path("/tmp/demucs_out/htdemucs/tavern_full")
    for stem_name in ("bass.wav", "drums.wav", "other.wav"):
        src = stem_src / stem_name
        if src.exists():
            dst = OUT_DIR / stem_name
            dst.write_bytes(src.read_bytes())
            print(f"[colab_worker] Ready stem -> {dst}", flush=True)


if __name__ == "__main__":
    main()
