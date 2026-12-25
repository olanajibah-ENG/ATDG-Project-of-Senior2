#!/usr/bin/env python3
"""Group predictions.jsonl by Docker image into per-image JSONL shards + images.json."""
import argparse
import json
from collections import defaultdict
from pathlib import Path


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--predictions", required=True)
    ap.add_argument("--merged-root", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    merged_root = Path(args.merged_root)

    groups = defaultdict(list)
    with Path(args.predictions).open("r", encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            rec = json.loads(line)
            image = rec.get("image", "")
            if not image and rec.get("row_dir"):
                meta_file = merged_root / rec["row_dir"] / "meta.json"
                if meta_file.exists():
                    image = json.loads(meta_file.read_text(encoding="utf-8")).get("image", "")
            groups[image].append(rec)

    images_meta = []
    for idx, (image, rows) in enumerate(sorted(groups.items())):
        shard_path = out_dir / f"{idx}.jsonl"
        with shard_path.open("w", encoding="utf-8") as sf:
            for r in rows:
                sf.write(json.dumps(r, ensure_ascii=False) + "\n")
        images_meta.append({
            "index": idx,
            "image": image,
            "count": len(rows),
            "file": shard_path.name,
        })

    (out_dir / "images.json").write_text(json.dumps(images_meta, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Split into {len(images_meta)} image group(s) in {out_dir}")


if __name__ == "__main__":
    main()
