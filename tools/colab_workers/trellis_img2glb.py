#!/usr/bin/env python3
"""Remote Colab GPU worker: Batch Image-to-3D `.glb` via Microsoft TRELLIS (MIT).

Invoked remotely by the agent via `google-colab-cli`:
  1. `colab new -s brew3d --gpu L4`
  2. `colab upload -s brew3d <clean_concept.png> /content/in/<name>.png`
  3. `colab exec -s brew3d -f tools/colab_workers/trellis_img2glb.py`
  4. `colab download -s brew3d /content/out/<name>.glb /tmp/raw_<name>.glb`
  5. `colab stop -s brew3d`
  6. Local: `python3 tools/mesh_pipe.py normalize /tmp/raw_<name>.glb assets/models/<name>.glb`
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

IN_DIR = Path("/content/in")
OUT_DIR = Path("/content/out")
TRELLIS_DIR = Path("/content/TRELLIS")


def ensure_trellis() -> None:
    if not TRELLIS_DIR.exists():
        print("[colab_worker] Cloning Microsoft TRELLIS (MIT)...", flush=True)
        subprocess.run(
            [
                "git",
                "clone",
                "--recurse-submodules",
                "https://github.com/microsoft/TRELLIS.git",
                str(TRELLIS_DIR),
            ],
            check=True,
        )
        subprocess.run(
            [
                "bash",
                "setup.sh",
                "--basic",
                "--xformers",
                "--flash-attn",
                "--diffoctreerast",
                "--spconv",
                "--mipgaussian",
                "--kaolin",
                "--nvdiffrast",
            ],
            cwd=str(TRELLIS_DIR),
            check=True,
        )
    if str(TRELLIS_DIR) not in sys.path:
        sys.path.insert(0, str(TRELLIS_DIR))


def main() -> None:
    os.environ.setdefault("SPCONV_ALGO", "native")
    IN_DIR.mkdir(parents=True, exist_ok=True)
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    inputs = sorted(IN_DIR.glob("*.png"))
    if not inputs:
        raise SystemExit("No input PNG files found in /content/in")

    ensure_trellis()
    from PIL import Image
    from trellis.pipelines import TrellisImageTo3DPipeline  # type: ignore
    from trellis.utils import postprocessing_utils  # type: ignore

    print("[colab_worker] Loading JeffreyXiang/TRELLIS-image-large on GPU...", flush=True)
    pipe = TrellisImageTo3DPipeline.from_pretrained("JeffreyXiang/TRELLIS-image-large")
    pipe.cuda()

    for img_path in inputs:
        print(f"[colab_worker] Generating 3D mesh for {img_path.name}...", flush=True)
        outputs = pipe.run(Image.open(img_path), seed=42)
        glb = postprocessing_utils.to_glb(
            outputs["gaussian"][0],
            outputs["mesh"][0],
            simplify=0.92,
            texture_size=1024,
        )
        out_file = OUT_DIR / f"{img_path.stem}.glb"
        glb.export(str(out_file))
        print(f"[colab_worker] Exported -> {out_file} ({out_file.stat().st_size} bytes)", flush=True)


if __name__ == "__main__":
    main()
