#!/usr/bin/env python3
"""Shared provenance & commercial-license ledger helper (`assets_manifest.json`).

Tracks every processed game asset's source, tool/model used, SHA-256 hash, and
license status so we prevent non-commercial weight leaks (e.g. RMBG-2.0) and
have a one-click audit trail for Steam's Pre-Generated AI Content survey.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_MANIFEST = REPO_ROOT / "assets_manifest.json"

# Models/weights that MUST NOT be shipped in a commercial Steam build without a paid license.
NON_COMMERCIAL_MODELS = {
    "bria-rmbg",
    "rmbg-2.0",
    "briaai/rmbg-2.0",
}


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def check_commercial_safe(model_name: str, allow_noncommercial: bool = False) -> None:
    norm = model_name.strip().lower()
    if norm in NON_COMMERCIAL_MODELS and not allow_noncommercial:
        raise ValueError(
            f"Model '{model_name}' uses non-commercial weights and is blocked by default. "
            "Use MIT-licensed 'isnet-general-use' or 'birefnet-general', or pass "
            "--allow-noncommercial for local non-shipping experiments."
        )


def record_asset(
    output_path: Path,
    *,
    category: str,
    tool: str,
    source: str,
    license_id: str,
    ai_generated: bool,
    params: dict[str, Any] | None = None,
    manifest_path: Path = DEFAULT_MANIFEST,
) -> dict[str, Any]:
    output_path = output_path.resolve()
    try:
        rel_out = output_path.relative_to(REPO_ROOT).as_posix()
    except ValueError:
        rel_out = str(output_path)

    if manifest_path.exists():
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
    else:
        data = {
            "schema_version": 1,
            "project": "BrewUp!",
            "steam_ai_disclosure_note": (
                "Assets marked ai_generated=true require Steam Content Survey Tier-1 "
                "(Pre-Generated AI Content) disclosure before store submission."
            ),
            "assets": {},
        }

    entry = {
        "category": category,
        "tool": tool,
        "source": source,
        "license": license_id,
        "ai_generated": ai_generated,
        "sha256": sha256_file(output_path),
        "bytes": output_path.stat().st_size,
        "updated_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "params": params or {},
    }
    data["assets"][rel_out] = entry
    manifest_path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2, sort_keys=False) + "\n",
        encoding="utf-8",
    )
    return entry
