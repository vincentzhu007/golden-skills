#!/usr/bin/env python3
"""Run a decode series or replay archived timings without timing process startup."""

import argparse
import json
import shlex
import subprocess
from pathlib import Path
from statistics import median


def unique_object(items):
    obj = dict(items)
    if len(obj) != len(items):
        raise ValueError("duplicate variant in a pair")
    return obj


def archive(path, baseline):
    with path.open(encoding="utf-8") as stream:
        rows = json.load(stream, object_pairs_hook=unique_object)
    if not isinstance(rows, list) or not rows:
        raise ValueError("expected a nonempty JSON array of timing rows")
    if isinstance(rows[0], list):
        if baseline is not None:
            raise ValueError("--baseline requires paired data")
        return ["A"], ({"A": row} for row in rows)
    if not isinstance(rows[0], dict) or len(rows[0]) != 2 or not all(rows[0]):
        raise ValueError("each paired row must name two variants")
    variants = list(rows[0])
    if baseline is not None:
        if baseline not in variants:
            raise ValueError(f"unknown baseline {baseline!r}; expected one of {variants}")
        if variants[1] == baseline:
            variants.reverse()
    return variants, rows


def measure(commands, runs):
    variants = list(commands)
    for i in range(runs):
        row = {}
        for name in variants if i % 2 == 0 else reversed(variants):
            result = subprocess.run(commands[name], stdout=subprocess.PIPE, encoding="utf-8")
            if result.returncode:
                raise ValueError(f"run {i + 1} {name}: command exited with {result.returncode}")
            try:
                row[name] = json.loads(result.stdout)
            except json.JSONDecodeError as exc:
                raise ValueError(f"run {i + 1} {name}: expected a JSON timing array: {exc}") from exc
        yield row


def workload(sample, label):
    if not isinstance(sample, list) or len(sample) < 4 or any(type(x) is not int for x in sample):
        raise ValueError(f"{label}: expected [block, steps, elapsed_ns, rss_kib, ...] integers")
    block, steps, elapsed, rss, *batches = sample
    if min(block, steps, elapsed) <= 0 or rss < 0:
        raise ValueError(f"{label}: block, steps and elapsed_ns must be positive; rss_kib cannot be negative")
    if batches and (len(batches) != (steps + block - 1) // block or min(batches) <= 0 or sum(batches) != elapsed):
        raise ValueError(f"{label}: batch count or durations disagree with block, steps or elapsed_ns")
    return block, steps


def summarize(variants, block, steps, samples):
    stats = {}
    for name in variants:
        rates = [steps * 1_000_000_000 / row[name][2] for row in samples]
        stats[name] = {"count": len(rates), "median_tok_s": median(rates),
                       "min_tok_s": min(rates), "max_tok_s": max(rates)}
    series = {"block": block, "steps": steps, "stats": stats, "samples": samples}
    if len(variants) == 2:
        a, b = variants
        deltas = [(row[b][2] - row[a][2]) / (steps * 1000) for row in samples]
        series["paired"] = {
            "count": len(deltas), "median_delta_us_per_token": median(deltas),
            "deltas_us_per_token": deltas, "ties": deltas.count(0),
            "wins": {a: sum(d > 0 for d in deltas), b: sum(d < 0 for d in deltas)},
        }
    return series


def report(variants, rows, *, allow_block_sweep):
    groups = {}
    names = set(variants)
    expected = None
    for i, row in enumerate(rows, 1):
        if not isinstance(row, dict) or row.keys() != names:
            raise ValueError(f"run {i}: expected variants {variants}")
        for name, sample in row.items():
            block, steps = workload(sample, f"run {i} {name}")
            if expected is None:
                expected = block, steps
            if steps != expected[1] or (not allow_block_sweep and block != expected[0]):
                raise ValueError(f"run {i} {name}: inconsistent workload, got block={block}, steps={steps}")
        groups.setdefault(block, []).append(row)
    return {"variants": variants, "series": [summarize(variants, block, expected[1], samples)
                                            for block, samples in groups.items()]}


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False,
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""Commands must exit 0 after checking the workload and print exactly one JSON array:
  [block, steps, elapsed_ns, rss_kib]  or  [block, steps, elapsed_ns, rss_kib, batch_ns, ...]
Use decode time only, actual generated steps, integer fields and stderr for logs.
If supplied, include one duration per batch; their sum must equal elapsed_ns.
Commands are split with shlex, not passed through a shell. A pair runs AB, then BA.

Offline input: a JSON list of arrays (times.json, grouped by block), or a list
of {"base": [...], "candidate": [...]} pairs. The first key of the first pair
is A unless --baseline is given. All paired workloads must have the same block
and step count. Output preserves row order. A negative paired delta (B minus A)
means B took fewer microseconds per token. No samples are discarded.""")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--input", type=Path, help="replay a JSON timing archive")
    source.add_argument("--a", metavar="CMD", help="baseline or single command")
    parser.add_argument("--b", metavar="CMD", help="candidate command for paired runs")
    parser.add_argument("--runs", type=int, help="runs per command (default: 8)")
    parser.add_argument("--baseline", help="baseline key in a paired archive")
    args = parser.parse_args()
    try:
        if args.input:
            if args.b is not None or args.runs is not None:
                parser.error("--b and --runs require --a")
            variants, rows = archive(args.input, args.baseline)
        else:
            if args.baseline is not None:
                parser.error("--baseline requires --input")
            runs = args.runs if args.runs is not None else 8
            if runs < 1:
                parser.error("--runs must be positive")
            commands = {"A": shlex.split(args.a)}
            if args.b is not None:
                commands["B"] = shlex.split(args.b)
            if not all(commands.values()):
                parser.error("commands cannot be empty")
            variants, rows = list(commands), measure(commands, runs)
        data = report(variants, rows, allow_block_sweep=args.input is not None and len(variants) == 1)
        print(json.dumps(data, allow_nan=False))
    except (ValueError, OSError, OverflowError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
