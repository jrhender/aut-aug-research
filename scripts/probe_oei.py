"""Measure how well OEI primary task IDs join to the O*NET crosswalk.

Reads only the cheap columns from a few shards. matched_tasks_filtered is a
list of {task_id, task_text} structs; the first entry is the primary task.
"""

import argparse
import sys
from collections import Counter
from pathlib import Path

import pyarrow.parquet as pq

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from h1.onet import load_crosswalk  # noqa: E402

CHEAP = ["conversation_hash", "matched_tasks_filtered"]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--oei-dir", type=Path, required=True)
    ap.add_argument("--onet-dir", type=Path, default=Path("data/onet"))
    ap.add_argument("--shards", type=int, default=3, help="how many shards to probe")
    args = ap.parse_args()

    shards = sorted(args.oei_dir.rglob("*.parquet"))
    if not shards:
        raise SystemExit(f"no parquet under {args.oei_dir}")
    print(f"{len(shards)} shards available; probing {args.shards}")

    cw = load_crosswalk(args.onet_dir)
    print(f"crosswalk covers {len(cw.task_to_gwa)} task IDs across "
          f"{len(set(cw.task_to_gwa.values()))} GWAs")

    total = with_task = joined = 0
    lengths: Counter = Counter()
    unjoined_examples: list[str] = []
    gwa_hits: Counter = Counter()

    for shard in shards[: args.shards]:
        for batch in pq.ParquetFile(shard).iter_batches(batch_size=8192, columns=CHEAP):
            for matched in batch.column("matched_tasks_filtered").to_pylist():
                total += 1
                lengths[len(matched or [])] += 1
                if not matched:
                    continue
                with_task += 1
                task_id = str(matched[0]["task_id"])
                gwa = cw.task_to_gwa.get(task_id)
                if gwa is None:
                    if len(unjoined_examples) < 10:
                        unjoined_examples.append(task_id)
                else:
                    joined += 1
                    gwa_hits[gwa] += 1

    print(f"\nrows inspected:             {total}")
    print(f"with >=1 matched task:      {with_task} ({with_task / total:.1%})")
    print(f"primary task joins to GWA:  {joined} ({joined / max(with_task, 1):.1%})")
    print(f"matched-list lengths:       {dict(sorted(lengths.items()))}")
    print(f"distinct GWAs reached:      {len(gwa_hits)}")
    print(f"thinnest 5 GWAs (per {args.shards} shards): "
          f"{gwa_hits.most_common()[-5:]}")
    if unjoined_examples:
        print(f"example unjoined task_ids:  {unjoined_examples}")


if __name__ == "__main__":
    main()
