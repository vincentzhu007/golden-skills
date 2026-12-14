#!/usr/bin/env python3
"""Write a Chinese Markdown decode report from profiling.py and a per-token model."""
import argparse
import json
import os
from pathlib import Path
from urllib.parse import quote

from profiling import positive, summarize


def load(path):
    data = json.loads(path.read_text(encoding='utf-8-sig'))
    if not isinstance(data, dict):
        raise ValueError(f'{path}: expected a JSON object')
    return data


def label(text):
    if not isinstance(text, str) or not text.strip() or len(text.splitlines()) != 1:
        raise ValueError('expected nonempty single-line text')
    return text.strip().replace('|', r'\|')


def evidence_link(text, output):
    if text.startswith(('https://', 'http://')):
        target = text
    else:
        target = quote(os.path.relpath(text, output.parent))
    return f'- [{label(text)}](<{target}>)'


def render(args):
    model = load(args.model)
    for key in ('prefill', 'steps'):
        if type(model.get(key)) is not int or model[key] < (1 if key == 'steps' else 0):
            raise ValueError(f'invalid model.{key}')
    ops = positive(model.get('ops'), 'model.ops')
    size = positive(model.get('bytes'), 'model.bytes')
    profile = load(args.profile)
    summary = summarize(profile.get('ops'), profile.get('total_us'))
    steps = profile.get('steps')
    if steps is not None and (type(steps) is not int or steps != model['steps']):
        raise ValueError(f"profile steps {steps} disagree with model steps {model['steps']}")
    accuracy = profile.get('accuracy', [])
    if not isinstance(accuracy, list):
        raise ValueError('profile.accuracy must be a list')
    accuracy = accuracy + args.accuracy
    ref = args.ref_gbps
    if ref is not None:
        positive(ref, '--ref-gbps')

    stages = ([args.baseline] if args.baseline else []) + args.ablation + [(args.stage, args.rate)]
    anchor = args.baseline or (args.stage, args.rate)
    base = positive(float(anchor[1]), 'reference rate')
    lines = [f'# {label(args.title)}', '',
             f"预填充 {model['prefill']} token，解码 {model['steps']} 步。每 token 按 {ops:,} 次运算、{size:,} 字节计。",
             '', '## 解码吞吐', '',
             f'以 {label(anchor[0])} 为对照。有效带宽和算力按模型工作量乘以吞吐量估算，不代表实测 DDR 流量或芯片峰值。']
    if ref is not None:
        lines.append(f'参考带宽为 {ref:g} GB/s。')
    lines.extend(['', '| 阶段 | tok/s | ms/token | 相对变化 | 有效 GB/s | 有效 GOP/s |' + (' 带宽占比 |' if ref else ''),
                  '|---|---:|---:|---:|---:|---:|' + ('---:|' if ref else '')])
    seen = set()
    for stage, raw in stages:
        name = label(stage)
        if name in seen:
            raise ValueError(f'duplicate stage: {name}')
        seen.add(name)
        rate = positive(float(raw), f'{name} rate')
        bw = positive(size * rate / 1e9, 'effective GB/s')
        compute = positive(ops * rate / 1e9, 'effective GOP/s')
        change = '基准' if stage == anchor[0] else f'{rate / base - 1:+.2%}'
        lines.append(f'| {name} | {rate:.3f} | {1000 / rate:.4f} | {change} | {bw:.3f} | {compute:.3f} |'
                     + (f' {bw / ref:.2%} |' if ref else ''))

    lines.extend(['', f'## {label(args.stage)} 算子优先级', '',
                  f"每步调用 {summary['calls_per_step']} 次，算子累计 {summary['total_us']:.2f} µs。"
                  '按累计耗时排序，占比以算子时间之和为分母，不等于端到端耗时占比。'])
    if steps is not None:
        skip = profile.get('skip_rows')
        if type(skip) is not int or skip < 0:
            raise ValueError('invalid profile.skip_rows')
        lines.append(f"CSV 跳过 {skip} 行，按 {steps} 步求均值。")
    for key, description in [('median', '日志纯跑中位数'), ('profile_rate', '开启采样时')]:
        if profile.get(key) is not None:
            lines.append(f'{description} {positive(profile[key], key):.3f} tok/s。')
    if any('mega' in op['type'].lower() for op in summary['ops']):
        lines.append('融合算子只显示整体时间，内部阶段需要单独测量。')
    lines.extend(['', '| 算子类型 | 次/步 | µs/步 | 占比 |', '|---|---:|---:|---:|'])
    for op in summary['ops']:
        lines.append(f"| {label(op['type'])} | {int(op['calls'])} | {op['us']:.2f} | {op['pct']:.2f}% |")
    lines.extend(['', f'## {label(args.stage)} 精度', ''])
    lines.extend(f'- {label(item)}' for item in accuracy or ['未提供精度结果。'])
    lines.extend(['', '## 证据', ''])
    evidence = [str(args.model), str(args.profile)]
    if 'source' in profile:
        evidence.append(profile['source'])
    if not all(isinstance(item, str) and item.strip() for item in evidence + args.evidence):
        raise ValueError('expected evidence paths or URLs')
    for item in dict.fromkeys(evidence + args.evidence):
        lines.append(evidence_link(item, args.output))
    if args.note:
        lines.extend(['', '## 备注', ''])
        lines.extend(f'- {label(note)}' for note in args.note)
    return '\n'.join(lines) + '\n'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--title', required=True)
    parser.add_argument('--stage', required=True, help='stage represented by --profile and --rate')
    parser.add_argument('--profile', required=True, type=Path, help='profiling.py JSON')
    parser.add_argument('--rate', required=True, type=float, help='unprofiled tok/s')
    parser.add_argument('--model', required=True, type=Path, help='JSON with ops, bytes per token, prefill, steps')
    parser.add_argument('--output', required=True, type=Path, help='Markdown path')
    parser.add_argument('--baseline', nargs=2, metavar=('NAME', 'RATE'), help='reference stage and tok/s (default: current stage)')
    parser.add_argument('--ablation', nargs=2, metavar=('NAME', 'RATE'), action='append', default=[])
    parser.add_argument('--ref-gbps', type=float, help='reference bandwidth in decimal GB/s')
    parser.add_argument('--accuracy', action='append', default=[], help='accuracy result, repeatable')
    parser.add_argument('--evidence', action='append', default=[], help='local path or HTTP(S) URL, repeatable')
    parser.add_argument('--note', action='append', default=[], help='report note, repeatable')
    args = parser.parse_args()
    try:
        if args.output.resolve() in (args.model.resolve(), args.profile.resolve()):
            parser.error('output must differ from input JSON paths')
        args.output.write_text(render(args), encoding='utf-8')
    except (OSError, ValueError, OverflowError) as error:
        parser.error(str(error))


if __name__ == '__main__':
    main()
