#!/usr/bin/env python3
"""Rank observed decode operators by mean cumulative time per step."""
import argparse
import csv
import json
import math
import re
from collections import Counter
from pathlib import Path


def positive(value, field, *, allow_zero=False):
    if (type(value) not in (int, float) or not math.isfinite(value)
            or value < 0 or (not allow_zero and value == 0)):
        domain = 'nonnegative' if allow_zero else 'positive'
        raise ValueError(f'{field} must be a finite {domain} number')
    return value


def summarize(ops, total_us):
    positive(total_us, 'total_us')
    if not isinstance(ops, list) or not ops:
        raise ValueError('expected a nonempty operator list')
    seen = set()
    for op in ops:
        if not isinstance(op, dict):
            raise ValueError('expected operator objects')
        name = op.get('type')
        if not isinstance(name, str) or not name.strip() or name in seen:
            raise ValueError(f'invalid or duplicate operator type: {name!r}')
        seen.add(name)
        calls = positive(op.get('calls'), f'{name} calls')
        if calls != int(calls):
            raise ValueError(f'{name}: expected integer calls per step')
        us = positive(op.get('us'), f'{name} us', allow_zero=True)
        pct = positive(op.get('pct'), f'{name} pct', allow_zero=True)
        if not math.isclose(pct, us / total_us * 100, abs_tol=0.005):
            raise ValueError(f'{name}: percentage disagrees with total_us')
    if not math.isclose(sum(op['us'] for op in ops), total_us, abs_tol=0.005):
        raise ValueError('operator times disagree with total_us')
    ops.sort(key=lambda op: (-op['us'], op['type']))
    return dict(total_us=total_us, calls_per_step=int(sum(op['calls'] for op in ops)),
                ops=ops, priority=[op['type'] for op in ops])


def board_profile(path):
    text = path.read_text(encoding='utf-8-sig')
    decoder = json.JSONDecoder()
    for match in re.finditer(r'(?m)^[ \t]*\{', text):
        try:
            data, _ = decoder.raw_decode(text, match.end() - 1)
        except json.JSONDecodeError:
            continue
        if 'ops' in data:
            break
    else:
        raise ValueError('no board JSON object with ops found')
    if not isinstance(data['ops'], dict):
        raise ValueError('expected ops keyed by operator type')
    ops = []
    for name, values in data['ops'].items():
        if not isinstance(values, list) or len(values) != 3:
            raise ValueError(f'{name}: expected [calls, us, pct]')
        ops.append(dict(type=name, calls=values[0], us=values[1], pct=values[2]))
    total = data['total_us'] if 'total_us' in data else sum(
        positive(op['us'], 'us', allow_zero=True) for op in ops)
    result = summarize(ops, total)
    for key in ('median', 'profile_rate'):
        result[key] = positive(data[key], key) if key in data else None
    result['accuracy'] = [line.strip() for line in text[:match.start()].splitlines() if ' RESULT ' in line]
    return result


def csv_profile(path, skip, steps):
    with path.open(encoding='utf-8-sig', newline='') as stream:
        rows = csv.reader(stream, skipinitialspace=True, strict=True)
        header = [s.strip() for s in next(rows, [])]
        required = ['op name', 'total time(us)', 'device type']
        if not set(required).issubset(header) or len(set(header)) != len(header):
            raise ValueError(f'expected unique CSV columns including {required}')
        name_col, time_col, device_col = map(header.index, required)
        count = sum(1 for _ in rows) - skip
        if count <= 0 or count % steps:
            raise ValueError(f'{count} rows after --skip-rows {skip}; expected a positive multiple of {steps}')
        width = count // steps
        # Retain one full step, not every repeated, potentially long layer name.
        stream.seek(0)
        rows = csv.reader(stream, skipinitialspace=True, strict=True)
        next(rows)
        signature = []
        times = Counter()
        for index, row in enumerate(rows):
            if len(row) != len(header) or row[device_col].strip() != 'npu_aicore':
                raise ValueError(f'CSV row {index + 1}: malformed or foreign device row')
            name = row[name_col].strip()
            try:
                us = float(row[time_col])
            except ValueError:
                raise ValueError(f'CSV row {index + 1}: invalid duration') from None
            if not math.isfinite(us) or us < 0:
                raise ValueError(f'CSV row {index + 1}: invalid duration')
            if index < skip:
                continue
            step, slot = divmod(index - skip, width)
            if step == 0:
                match = re.fullmatch(r'.+\(([^()]+)\)', name)
                if not match:
                    raise ValueError(f'CSV row {index + 1}: expected name(type), got {name!r}')
                signature.append((name, match[1].strip()))
            expected, kind = signature[slot]
            if name != expected:
                raise ValueError(f'CSV row {index + 1}, step {step + 1}: expected {expected!r}, got {name!r}')
            times[kind] += us
    total = sum(times.values())
    positive(total, 'sum of decode times')
    calls = Counter(kind for _, kind in signature)
    ops = [dict(type=kind, calls=calls[kind], us=us / steps, pct=us / total * 100)
           for kind, us in times.items()]
    return dict(summarize(ops, total / steps), median=None, profile_rate=None, accuracy=[])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path, help='board.log or *_op.csv')
    parser.add_argument('--skip-rows', type=int, help='CSV data rows before decode, excluding header (default 0)')
    parser.add_argument('--steps', type=int, help='expected decode steps (required for CSV)')
    args = parser.parse_args()
    try:
        if args.source.suffix.lower() == '.csv':
            if not args.steps or args.steps < 1 or (args.skip_rows or 0) < 0:
                parser.error('CSV requires --steps > 0 and --skip-rows >= 0')
            args.skip_rows = args.skip_rows or 0
            result = csv_profile(args.source, args.skip_rows, args.steps)
        else:
            if args.steps is not None or args.skip_rows is not None:
                parser.error('--steps and --skip-rows apply only to raw CSV')
            result = board_profile(args.source)
        result.update(source=str(args.source), steps=args.steps, skip_rows=args.skip_rows)
        print(json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2))
    except (OSError, ValueError, OverflowError, csv.Error) as error:
        parser.error(f'{args.source}: {error}')


if __name__ == '__main__':
    main()
