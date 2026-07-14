"""CLI: Phase 13 CAD knowledge model builder.

Usage:
    python build_cad_model.py dxf_semantic.json [-o cad_model.json]
    python build_cad_model.py output/            (loads dxf_semantic.json from folder)
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from cad.knowledge import KnowledgeBuilder


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Build a structured CAD knowledge model from dxf_semantic.json."
    )
    parser.add_argument(
        "input",
        help="Path to dxf_semantic.json OR a folder that contains it.",
    )
    parser.add_argument(
        "-o", "--output",
        default="cad_model.json",
        help="Output path for cad_model.json (default: cad_model.json).",
    )
    parser.add_argument(
        "--wall-min",
        type=float,
        default=200.0,
        help="Minimum line length (drawing units) to consider as a wall candidate (default: 200).",
    )
    args = parser.parse_args()

    input_path = Path(args.input)
    if input_path.is_dir():
        candidates = list(input_path.glob("dxf_semantic.json"))
        if not candidates:
            print(f"No dxf_semantic.json found in {input_path}", file=sys.stderr)
            return 1
        input_path = candidates[0]

    if not input_path.exists():
        print(f"File not found: {input_path}", file=sys.stderr)
        return 1

    print(f"Building CAD knowledge model from {input_path} …")
    builder = KnowledgeBuilder(wall_length_min=args.wall_min)
    model = builder.build_from_file(str(input_path))
    model.to_json_file(args.output)

    # ── summary ──────────────────────────────────────────────────────────────
    print(f"\nCAD Knowledge Model — {model.document_count} document(s)")
    print(f"Total entities : {model.total_entities}")
    print(f"Global types   : {model.global_type_counts}")
    print()
    for doc in model.documents:
        print(f"  [{doc.source_file}]")
        print(f"    walls={len(doc.walls)}  doors={len(doc.doors)}  windows={len(doc.windows)}"
              f"  rooms={len(doc.rooms)}  symbols={len(doc.symbols)}"
              f"  text={len(doc.text_labels)}  unknown={len(doc.unknown_entities)}")
        print(f"    wall_relationships={doc.topology.connected_wall_count}")
        print(f"    room_candidates={len(doc.room_candidates)}")

    print(f"\nOutput written → {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
