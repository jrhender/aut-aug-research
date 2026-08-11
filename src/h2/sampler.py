"""Draw the H2 task-stratified sample and freeze it.

Two passes, as in H1: pass 1 streams the cheap frame columns from every shard,
pass 2 reopens shards for the selected rows only. `conversation` is ~97% of the
corpus on disk, so reading it for the whole frame would be the difference
between minutes and hours.
"""

import argparse
import hashlib
import json
from collections import Counter, defaultdict
from collections.abc import Iterable
from datetime import UTC, datetime
from pathlib import Path

import pyarrow.parquet as pq

import h2
from h1.sampler import project_conversation
from h2.aei import AEI_CSV, METRIC, PERIOD, published_tasks
from h2.draw import CAP, FLOOR, SEED, draw, eligible_tasks
from h2.frame import FRAME_COLUMNS, build_frame


def sample_id(conversation_hash: str, seed: int) -> str:
    return hashlib.sha256(f"{conversation_hash}:{seed}".encode()).hexdigest()[:16]


def write_sample(path, rows: list[dict], header: dict) -> None:
    """Write the frozen draw. Refuses to clobber an existing one."""
    path = Path(path)
    if path.exists():
        raise FileExistsError(
            f"{path} exists; the frozen draw is immutable, choose a new path"
        )
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        fh.write(json.dumps({"record_type": "header", **header}) + "\n")
        for row in rows:
            fh.write(json.dumps({"record_type": "sample", **row}) + "\n")


def _pass_one(shards: list[Path]) -> tuple[list[dict], dict]:
    def _stream() -> Iterable[tuple[str, list[dict]]]:
        for i, shard in enumerate(shards, 1):
            pf = pq.ParquetFile(shard)
            for batch in pf.iter_batches(batch_size=8192, columns=FRAME_COLUMNS):
                yield shard.name, batch.to_pylist()
            print(f"  pass 1: {i}/{len(shards)} shards streamed", flush=True)

    rows, stats = build_frame(_stream())
    print(
        f"  pass 1: dropped {stats['duplicate_rows_dropped']} duplicate-conversation "
        f"rows, {len(rows)} distinct candidates remain",
        flush=True,
    )
    return rows, stats


def _pass_two(oei_dir: Path, selected: list[dict]) -> None:
    wanted: dict[str, list[dict]] = defaultdict(list)
    for row in selected:
        wanted[row["shard"]].append(row)
    for shard_name, rows in wanted.items():
        by_hash = {r["conversation_hash"]: r for r in rows}
        pf = pq.ParquetFile(oei_dir / "data" / shard_name)
        for batch in pf.iter_batches(
            batch_size=2048, columns=["conversation_hash", "conversation"]
        ):
            hashes = batch.column("conversation_hash").to_pylist()
            if not any(h in by_hash for h in hashes):
                continue
            convos = batch.column("conversation").to_pylist()
            for h, convo in zip(hashes, convos):
                if h in by_hash:
                    by_hash[h]["conversation"] = project_conversation(convo)
        print(f"  pass 2: {shard_name} done", flush=True)
    missing = [r["conversation_hash"] for r in selected if "conversation" not in r]
    if missing:
        raise RuntimeError(
            f"no conversation text found for {len(missing)} rows: {missing[:5]}"
        )


def main() -> None:
    ap = argparse.ArgumentParser(description="Draw the H2 task-stratified sample.")
    ap.add_argument("--oei-dir", type=Path, required=True)
    ap.add_argument("--aei-csv", type=Path, default=Path(AEI_CSV))
    ap.add_argument("--out", type=Path, default=Path("out/h2_sample.jsonl"))
    ap.add_argument("--floor", type=int, default=FLOOR)
    ap.add_argument("--cap", type=int, default=CAP)
    ap.add_argument("--seed", type=int, default=SEED)
    args = ap.parse_args()

    shards = sorted(args.oei_dir.rglob("*.parquet"))
    if not shards:
        raise SystemExit(f"no parquet under {args.oei_dir}")

    published = published_tasks(args.aei_csv)
    print(f"AEI publishes {len(published)} tasks for {PERIOD}")

    print(f"pass 1: building frame from {len(shards)} shards")
    rows, stats = _pass_one(shards)

    keep = eligible_tasks(rows, published, args.floor)
    rows = [r for r in rows if r["primary_task_id"] in keep]
    print(f"{len(keep)} tasks clear the floor of {args.floor} and are published by AEI")

    selected = draw(rows, floor=args.floor, cap=args.cap, seed=args.seed)
    print(f"selected {len(selected)} rows; pass 2: fetching conversation text")
    _pass_two(args.oei_dir, selected)

    for row in selected:
        row["sample_id"] = sample_id(row["conversation_hash"], args.seed)

    allocation = Counter(r["primary_task_id"] for r in selected)
    header = {
        "seed": args.seed,
        "floor": args.floor,
        "cap": args.cap,
        "sampler_version": h2.__version__,
        "oei_dir": str(args.oei_dir),
        "aei_csv": str(args.aei_csv),
        "aei_period": PERIOD,
        "aei_metric": METRIC,
        "drawn_at": datetime.now(UTC).isoformat(),
        "frame_stats": stats,
        "n_published_tasks": len(published),
        "realized_allocation": dict(sorted(allocation.items())),
        "n_selected": len(selected),
        "n_tasks": len(allocation),
    }
    write_sample(args.out, selected, header)
    print(json.dumps({k: v for k, v in header.items() if k != "realized_allocation"}, indent=2))


if __name__ == "__main__":
    main()
