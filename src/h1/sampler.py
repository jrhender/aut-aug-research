"""Stratified draw over the OEI corpus, with nesting batches."""

import argparse
import hashlib
import json
import random
from collections import Counter, defaultdict
from collections.abc import Iterable
from datetime import UTC, datetime
from pathlib import Path

import pyarrow.parquet as pq

import h1
from h1.onet import Crosswalk, load_crosswalk

SEED = 20260805
PER_STRATUM = 8

# Everything the sampling frame needs. Deliberately excludes `conversation`,
# which is ~97% of the corpus on disk and is fetched in pass 2 for the ~320
# selected rows only.
FRAME_COLUMNS = [
    "conversation_hash",
    "turn",
    "model",
    "timestamp",
    "toxic",
    "redacted",
    "matched_tasks_filtered",
]


def draw(rows: list[dict], per_stratum: int, seed: int) -> list[dict]:
    """Draw up to per_stratum rows from each GWA stratum.

    Short strata contribute everything they have and are never backfilled
    from larger ones, because backfilling would reintroduce frequency
    weighting. draw_order round-robins across strata by within-stratum rank,
    so any prefix is itself a roughly balanced stratified sample.
    """
    strata: dict[str, list[dict]] = defaultdict(list)
    for row in rows:
        strata[row["gwa_id"]].append(row)

    rng = random.Random(seed)
    selected: dict[str, list[dict]] = {}
    for gwa_id in sorted(strata):
        pool = list(strata[gwa_id])
        rng.shuffle(pool)
        selected[gwa_id] = pool[:per_stratum]

    ordered: list[dict] = []
    for rank in range(per_stratum):
        for gwa_id in sorted(selected):
            if rank < len(selected[gwa_id]):
                ordered.append(dict(selected[gwa_id][rank]))

    for i, row in enumerate(ordered):
        row["draw_order"] = i
    return ordered


def project_conversation(raw: list[dict]) -> list[dict]:
    """Keep only role and content from each message.

    The corpus stores hashed_ip, user-agent, per-message token usage and
    moderation scores alongside the text. The classifier prompt receives the
    conversation only, so nothing else belongs in the rating store.
    """
    return [
        {"role": m.get("role"), "content": m.get("content")} for m in (raw or [])
    ]


def build_rows(records: list[dict], cw: Crosswalk, shard: str) -> tuple[list[dict], dict]:
    """Turn one shard's frame rows into stratum-tagged candidates.

    matched_tasks_filtered is a list of {task_id, task_text} structs. The
    first entry is the primary task; the count of all matches is kept as a
    covariate. Conversations whose primary task has no GWA are dropped, but
    counted in stats rather than hidden. Each row is tagged with its shard so
    pass 2 knows which file to reopen.
    """
    rows: list[dict] = []
    stats = Counter({"total": 0, "no_matched_task": 0, "unmappable_task": 0})
    for record in records:
        stats["total"] += 1
        matched = list(record["matched_tasks_filtered"] or [])
        if not matched:
            stats["no_matched_task"] += 1
            continue
        primary = str(matched[0]["task_id"])
        gwa_id = cw.task_to_gwa.get(primary)
        if gwa_id is None:
            stats["unmappable_task"] += 1
            continue
        rows.append(
            {
                "conversation_hash": record["conversation_hash"],
                "shard": shard,
                "n_turns": int(record["turn"]),
                "primary_task_id": primary,
                "primary_task_statement": cw.task_statements.get(
                    primary, matched[0].get("task_text", "")
                ),
                "gwa_id": gwa_id,
                "gwa_name": cw.gwa_names.get(gwa_id, gwa_id),
                "n_matched_tasks": len(matched),
                "model": record["model"],
                "timestamp": str(record["timestamp"]),
                "toxic": bool(record["toxic"]),
                "redacted": bool(record["redacted"]),
            }
        )
    stats["mapped"] = len(rows)
    return rows, dict(stats)


def dedupe_by_conversation_hash(rows: list[dict]) -> tuple[list[dict], int]:
    """Keep the first occurrence of each conversation_hash, in input order.

    Duplicates span shards (the same conversation content can be resubmitted
    at different times and land in different shards), so this must run once
    over the full assembled frame, never per-shard or per-batch. A duplicate
    left in the frame gives that conversation N times the selection
    probability of a unique one within its stratum -- exactly the
    frequency-weighting the design refuses when it bans backfill. Pure: does
    not mutate its input.
    """
    seen: set = set()
    deduped: list[dict] = []
    n_dropped = 0
    for row in rows:
        h = row["conversation_hash"]
        if h in seen:
            n_dropped += 1
            continue
        seen.add(h)
        deduped.append(row)
    return deduped, n_dropped


def build_frame(
    shard_records: Iterable[tuple[str, list[dict]]], cw: Crosswalk
) -> tuple[list[dict], dict]:
    """Assemble the full candidate frame from (shard_name, records) batches.

    This is the seam between I/O and logic: it accumulates rows across
    EVERY item of shard_records -- which may be several batches per shard,
    spanning all shards -- via build_rows, and only once that accumulation
    is complete does it call dedupe_by_conversation_hash. Calling dedupe any
    earlier (per shard or per batch) would only catch collisions within
    that one slice and let the vast majority of cross-shard duplicates
    through silently.
    """
    rows: list[dict] = []
    totals: Counter = Counter()
    for shard_name, records in shard_records:
        got, stats = build_rows(records, cw, shard_name)
        rows.extend(got)
        totals.update(stats)

    rows, n_dropped = dedupe_by_conversation_hash(rows)
    totals["duplicate_rows_dropped"] = n_dropped
    return rows, dict(totals)


def write_sample(path: Path, rows: list[dict], header: dict) -> None:
    """Write the frozen sample file. Refuses to clobber an existing draw."""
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


def _pass_one(shards: list[Path], cw: Crosswalk) -> tuple[list[dict], dict]:
    """Stream cheap columns from every shard and hand them to build_frame.

    Pure I/O: opens shards in the given (sorted()) order, streams batches in
    file order, and yields (shard_name, records) to build_frame, which owns
    all frame-assembly and dedupe logic. Shard order and in-file batch order
    are unchanged from before, so "first occurrence" during dedupe stays
    deterministic and reproducible.
    """

    def _stream() -> Iterable[tuple[str, list[dict]]]:
        for i, shard in enumerate(shards, 1):
            pf = pq.ParquetFile(shard)
            for batch in pf.iter_batches(batch_size=8192, columns=FRAME_COLUMNS):
                yield shard.name, batch.to_pylist()
            print(f"  pass 1: {i}/{len(shards)} shards streamed", flush=True)

    rows, stats = build_frame(_stream(), cw)
    print(
        f"  pass 1: dropped {stats['duplicate_rows_dropped']} duplicate-conversation rows, "
        f"{len(rows)} distinct candidates remain",
        flush=True,
    )
    return rows, stats


def _pass_two(oei_dir: Path, selected: list[dict]) -> None:
    """Fetch conversation text for the selected rows only, in place."""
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
        raise RuntimeError(f"no conversation text found for {len(missing)} rows: {missing[:5]}")


def main() -> None:
    ap = argparse.ArgumentParser(description="Draw the H1 stratified sample.")
    ap.add_argument("--oei-dir", type=Path, required=True)
    ap.add_argument("--onet-dir", type=Path, default=Path("data/onet"))
    ap.add_argument("--out", type=Path, default=Path("out/sample.jsonl"))
    ap.add_argument("--per-stratum", type=int, default=PER_STRATUM)
    ap.add_argument("--seed", type=int, default=SEED)
    args = ap.parse_args()

    cw = load_crosswalk(args.onet_dir)
    shards = sorted(args.oei_dir.rglob("*.parquet"))
    if not shards:
        raise SystemExit(f"no parquet under {args.oei_dir}")

    print(f"pass 1: building frame from {len(shards)} shards")
    rows, stats = _pass_one(shards, cw)

    selected = draw(rows, per_stratum=args.per_stratum, seed=args.seed)
    print(f"selected {len(selected)} rows; pass 2: fetching conversation text")
    _pass_two(args.oei_dir, selected)

    for row in selected:
        row["sample_id"] = hashlib.sha256(
            f"{row['conversation_hash']}:{args.seed}".encode()
        ).hexdigest()[:16]

    allocation = Counter(r["gwa_id"] for r in selected)
    header = {
        "seed": args.seed,
        "per_stratum": args.per_stratum,
        "sampler_version": h1.__version__,
        "oei_dir": str(args.oei_dir),
        "drawn_at": datetime.now(UTC).isoformat(),
        "frame_stats": stats,
        "realized_allocation": dict(sorted(allocation.items())),
        "n_selected": len(selected),
        "n_strata": len(allocation),
    }
    write_sample(args.out, selected, header)
    print(json.dumps(header, indent=2))


if __name__ == "__main__":
    main()
