#!/usr/bin/env python3
"""Plot useful decode work against explicit decimal GB/s and GOP/s references."""

import argparse
import json
import math
from pathlib import Path
from xml.sax.saxutils import escape


def positive(name, value):
    if type(value) not in (int, float) or not math.isfinite(value) or value <= 0:
        raise ValueError(f'{name} must be a finite positive number')
    return value


def parse_points(values):
    points = {}
    for value in values:
        label, _, rate = value.rpartition('=')
        label = label.strip()
        if not label or not label.isprintable() or not rate:
            raise ValueError('expected --point LABEL=TOKENS_PER_SECOND')
        if label in points:
            raise ValueError(f'duplicate point label: {label}')
        points[label] = positive(label, float(rate))
    return points


def calculate(ops, size, bandwidth, compute, rates):
    intensity = ops / size
    memory_tps = bandwidth * 1e9 / size
    compute_tps = compute * 1e9 / ops if compute else None
    points = [dict(label=label, tps=rate, ms_per_token=1000 / rate,
                   effective_gbs=size * rate / 1e9, effective_gops=ops * rate / 1e9,
                   bandwidth_pct=100 * rate / memory_tps,
                   compute_pct=100 * rate / compute_tps if compute else None)
              for label, rate in rates.items()]
    return dict(ops=ops, bytes=size, ops_per_byte=intensity, bandwidth_gbs=bandwidth,
                compute_gops=compute, ridge_ops_per_byte=compute / bandwidth if compute else None,
                bandwidth_tps=memory_tps, compute_tps=compute_tps,
                ceiling_tps=min(memory_tps, compute_tps) if compute else memory_tps,
                points=points)


def svg(report):
    intensity, ridge = report['ops_per_byte'], report['ridge_ops_per_byte']
    bandwidth, compute = report['bandwidth_gbs'], report['compute_gops']
    points = report['points']
    # Log axes keep the model and the knee visible across different reference scales.
    low = min(intensity, ridge or intensity) / 2
    high = max(intensity, ridge or intensity) * 2
    top_rate = compute or high * bandwidth
    rates = [min(low * bandwidth, top_rate), top_rate, *(p['effective_gops'] for p in points)]
    bottom, top = min(rates) / 1.4, max(rates) * 1.25

    def x(value):
        return 95 + 790 * math.log(value / low) / math.log(high / low)

    def y(value):
        return 425 - 315 * math.log(value / bottom) / math.log(top / bottom)

    width = max(950, 680 + 16 * max((len(p['label']) for p in points), default=0))
    height = 540 + 26 * len(points)
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" '
             'font-family="sans-serif" font-size="15" fill="#193048">',
             '<title>Decode roofline, effective operations and useful bytes</title>',
             '<rect width="100%" height="100%" fill="white"/>']

    def text(a, b, content, anchor='start'):
        parts.append(f'<text x="{a}" y="{b}" text-anchor="{anchor}">{escape(content)}</text>')

    def line(a, b, c, d, color, stroke=1):
        parts.append(f'<line x1="{a}" y1="{b}" x2="{c}" y2="{d}" '
                     f'stroke="{color}" stroke-width="{stroke}"/>')

    compute_label = f'{compute:g} GOP/s' if compute else 'not supplied'
    text(30, 28, f'Decode roofline   |   Bandwidth {bandwidth:g} GB/s   |   Compute reference: {compute_label}')
    text(30, 55, f"Model: {intensity:.4g} OP/B   |   Reference ceiling: {report['ceiling_tps']:.5g} tok/s")
    text(30, 88, 'Effective GOP/s (log)')
    for i in range(6):
        a, b = 95 + 158 * i, 425 - 63 * i
        line(95, b, 885, b, '#dae2eb')
        line(a, 110, a, 425, '#dae2eb')
        text(85, b + 5, f'{bottom * (top / bottom) ** (i / 5):.4g}', 'end')
        text(a, 448, f'{low * (high / low) ** (i / 5):.4g}', 'middle')
    text(490, 475, 'Arithmetic intensity, OP/B (log)', 'middle')
    line(x(intensity), 110, x(intensity), 425, '#79899a', 2)
    line(95, y(low * bandwidth), x(ridge or high), y(top_rate), '#087b75', 4)
    if compute:
        line(x(ridge), y(compute), 885, y(compute), '#6641b5', 4)
    # One row per point keeps labels readable even for identical or nearly identical rates.
    columns = [(510, 'tok/s', 'tps'), (405, 'GB/s', 'effective_gbs'),
               (300, 'GOP/s', 'effective_gops'), (165, 'Bandwidth %', 'bandwidth_pct')]
    if compute:
        columns.append((45, 'Compute %', 'compute_pct'))
    if points:
        text(30, 507, 'Run')
        for offset, label, _ in columns:
            text(width - offset, 507, label, 'end')
    else:
        text(30, 507, 'Reference only. No measured points supplied.')
    for i, point in enumerate(points):
        color = f'hsl({(15 + 137 * i) % 360},75%,41%)'
        row = 533 + 26 * i
        label = point['label']
        for a, b in [(x(intensity), y(point['effective_gops'])), (39, row - 5)]:
            parts.append(f'<circle cx="{a}" cy="{b}" r="6" fill="{color}" stroke="white">'
                         f'<title>{escape(label)}: {point["tps"]:g} tok/s</title></circle>')
        text(55, row, label)
        for offset, _, field in columns:
            text(width - offset, row, f'{point[field]:.5g}', 'end')
    parts.append('</svg>')
    return '\n'.join(parts) + '\n'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('model', type=Path, help='model_analysis.py JSON')
    parser.add_argument('--bandwidth', type=float, required=True, help='useful bandwidth reference in GB/s')
    parser.add_argument('--compute', type=float, help='same-shape GOP/s reference only; omit if unavailable')
    parser.add_argument('--point', action='append', default=[], metavar='LABEL=TOK/S')
    parser.add_argument('--svg', type=Path, help='write a scalable chart alongside JSON stdout')
    args = parser.parse_args()
    try:
        model = json.loads(args.model.read_text(encoding='utf-8'))
        if not isinstance(model, dict):
            raise ValueError('expected a model_analysis.py JSON object')
        ops = positive('model ops', model.get('ops'))
        size = positive('model bytes', model.get('bytes'))
        bandwidth = positive('bandwidth', args.bandwidth)
        if args.compute is not None:
            positive('compute', args.compute)
        report = calculate(ops, size, bandwidth, args.compute, parse_points(args.point))
        output = json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False)
        if args.svg:
            if args.svg.exists() and args.svg.samefile(args.model):
                raise ValueError('--svg cannot overwrite the model JSON')
            args.svg.write_text(svg(report), encoding='utf-8')
        print(output)
    except (OSError, ValueError, OverflowError, ZeroDivisionError) as exc:
        parser.error(str(exc))


if __name__ == '__main__':
    main()
