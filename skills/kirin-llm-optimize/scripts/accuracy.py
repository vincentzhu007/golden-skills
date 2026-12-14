#!/usr/bin/env python3
"""Compare decode outputs, byte for byte unless an FP16 tolerance is explicit."""

import argparse
import hashlib
import json
import math
import re
from pathlib import Path


CHUNK_BYTES = 1024 * 1024


def shape_arg(text):
    dims = tuple(int(part) for part in text.split(","))
    if min(dims) < 1:
        raise argparse.ArgumentTypeError("shape dimensions must be positive")
    return dims


def manifest(path):
    with path.open(encoding="utf-8") as stream:
        text = stream.read(65537)
    if len(text) > 65536:
        raise ValueError(f"{path}: expected a single SHA256 record, not an artifact")
    lines = text.strip().splitlines()
    if lines and lines[0].startswith("exit="):
        if (not re.fullmatch(r"exit=0 timedOut=false timeoutSec=\d+", lines[0])
                or lines[1:2] != ["--- stdout ---"] or lines[-1] != "--- stderr ---"):
            raise ValueError(f"{path}: incomplete or unsuccessful hash command")
        lines = [line for line in lines[2:-1] if line.strip()]
    record = re.fullmatch(r"([0-9a-fA-F]{64}) [ *](.+)", lines[0]) if len(lines) == 1 else None
    if not record:
        raise ValueError(f"{path}: expected one sha256sum record")
    digest, name = record.groups()
    if digest.lower() == hashlib.sha256(b"").hexdigest():
        raise ValueError(f"{path}: digest of an empty artifact")
    return Path(name).name, digest.lower()


def compare_manifests(reference, candidate):
    name, expected = manifest(reference)
    other, actual = manifest(candidate)
    if name != other:
        raise ValueError(f"manifest artifact names differ: {name!r} and {other!r}")
    return {"ok": expected == actual, "mode": "sha256", "name": name,
            "reference_sha256": expected, "candidate_sha256": actual}


def chunks(reference, candidate, size):
    with reference.open("rb") as left, candidate.open("rb") as right:
        for offset in range(0, size, CHUNK_BYTES):
            count = min(CHUNK_BYTES, size - offset)
            a, b = left.read(count), right.read(count)
            if len(a) != count or len(b) != count:
                raise ValueError(f"short read at byte {offset}; files changed during comparison")
            yield offset, a, b
        if left.read(1) or right.read(1):
            raise ValueError("files grew during comparison")


def compare_fp16(blocks, atol, size):
    try:
        import numpy as np
    except ImportError as exc:
        raise ValueError("numeric comparison requires NumPy; strict comparison does not") from exc
    maximum = total = 0.0
    above = 0
    for offset, a, b in blocks:
        # Promote before subtraction: finite FP16 extrema can overflow FP16.
        with np.errstate(invalid="ignore"):
            error = np.subtract(np.frombuffer(a, "<f2"), np.frombuffer(b, "<f2"), dtype=np.float64)
        np.abs(error, out=error)
        peak = float(error.max())
        if not math.isfinite(peak):
            raise ValueError(f"non-finite FP16 value in chunk starting at byte {offset}")
        maximum = max(maximum, peak)
        total += float(error.sum())
        above += int(np.count_nonzero(error > atol))
    return {"ok": above == 0, "mode": "fp16", "atol": atol, "above_atol": above,
            "max_abs_error": maximum, "mean_abs_error": total / (size // 2)}


def compare_files(kind, reference, candidate, shape, atol):
    size, actual = reference.stat().st_size, candidate.stat().st_size
    if not size or not actual:
        raise ValueError(f"{kind}: empty artifact")
    if size != actual:
        return {"ok": False, "reference_bytes": size, "candidate_bytes": actual}
    if kind == "logits" and size % 2:
        raise ValueError("logits: incomplete FP16 element")
    result = {"bytes": size}
    if shape is not None:
        expected = 2 * math.prod(shape)
        if size != expected:
            raise ValueError(f"{kind}: FP16 shape {shape} requires {expected} bytes, got {size}")
        result["shape"] = shape
    blocks = chunks(reference, candidate, size)
    if atol is not None:
        return result | compare_fp16(blocks, atol, size)
    for offset, a, b in blocks:
        if a != b:
            first = next(i for i, (x, y) in enumerate(zip(a, b)) if x != y)
            return result | {"ok": False, "mode": "bytes", "first_mismatch_byte": offset + first}
    return result | {"ok": True, "mode": "bytes"}


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False,
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""Select one or more pairs. Only supplied pairs are checked. Tokens always
require exact bytes. Logits are raw little-endian FP16. KV is opaque unless
an FP16 shape is given. A shape checks both file sizes against the declared
layout; raw files have no embedded dimensions. Numeric mode needs NumPy and
rejects non-finite values. Each element must satisfy abs(test - ref) <= atol.

--manifests compares trusted, single-entry sha256sum records for the same
basename, including successful BinRunner wrappers. It compares recorded hashes
only, not the original files. No shape or tolerance options in this mode.
Exit 0 for match, 1 for mismatch, 2 for invalid input.""")
    for kind in ("tokens", "logits", "kv"):
        parser.add_argument(f"--{kind}", nargs=2, type=Path, action="append", metavar=("REF", "TEST"),
                            help=f"one pair of reference and candidate {kind} files")
        if kind != "tokens":
            parser.add_argument(f"--{kind}-shape", type=shape_arg, metavar="DIMS",
                                help="expected FP16 shape, comma-separated, e.g. 127,151936")
            parser.add_argument(f"--{kind}-atol", type=float, metavar="T",
                                help=f"permit absolute error <= T for {kind}; requires --{kind}-shape")
    parser.add_argument("--manifests", action="store_true", help="use SHA256 records for every pair")
    args = parser.parse_args()
    artifacts = {}
    try:
        for kind in ("tokens", "logits", "kv"):
            pairs = getattr(args, kind)
            shape = getattr(args, f"{kind}_shape", None)
            atol = getattr(args, f"{kind}_atol", None)
            if atol is not None and (shape is None or not math.isfinite(atol) or atol < 0):
                parser.error(f"--{kind}-atol requires --{kind}-shape and a finite, nonnegative tolerance")
            if shape is not None and (not pairs or args.manifests):
                parser.error(f"--{kind}-shape requires raw --{kind} files")
            if not pairs:
                continue
            if len(pairs) != 1:
                parser.error(f"compare each --{kind} pair in a separate invocation")
            if args.manifests:
                artifacts[kind] = compare_manifests(*pairs[0])
            else:
                artifacts[kind] = compare_files(kind, *pairs[0], shape, atol)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    if not artifacts:
        parser.error("supply at least one pair: --tokens, --logits or --kv")
    ok = all(item["ok"] for item in artifacts.values())
    print(json.dumps({"ok": ok, "artifacts": artifacts}, allow_nan=False))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
