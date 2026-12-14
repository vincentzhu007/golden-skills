#!/usr/bin/env python3
"""Account for one sequence of dense, gated S16S4 decode with FP16 KV."""

import argparse
import json
from pathlib import Path


def geometry(config):
    if not isinstance(config, dict):
        raise ValueError('expected a Hugging Face config object')
    if any(config.get(key) for key in ('num_experts', 'num_local_experts', 'n_routed_experts')):
        raise ValueError('expert routing is not supported by this dense model')
    layers = config.get('layer_types')
    if layers is not None and (not isinstance(layers, list) or
                               len(layers) != config.get('num_hidden_layers') or
                               any(kind != 'full_attention' for kind in layers)):
        raise ValueError('expected one full_attention entry per layer in layer_types')
    if config.get('use_sliding_window', config.get('sliding_window')):
        raise ValueError('sliding-window attention is not supported')

    def dimension(name, default=None):
        value = config.get(name, default)
        if type(value) is not int or value <= 0:
            raise ValueError(f'{name} must be a positive integer')
        return value

    hidden = dimension('hidden_size')
    heads = dimension('num_attention_heads')
    kv_heads = dimension('num_key_value_heads', heads)
    if heads % kv_heads:
        raise ValueError('num_attention_heads must be divisible by num_key_value_heads')
    if 'head_dim' not in config and hidden % heads:
        raise ValueError('head_dim required when hidden_size is not divisible by num_attention_heads')
    return dict(hidden_size=hidden, intermediate_size=dimension('intermediate_size'),
                num_attention_heads=heads, num_key_value_heads=kv_heads,
                head_dim=dimension('head_dim', hidden // heads),
                num_hidden_layers=dimension('num_hidden_layers'), vocab_size=dimension('vocab_size'))


def analyze(g, prefill, steps, group_size):
    hidden, intermediate = g['hidden_size'], g['intermediate_size']
    layers, dim = g['num_hidden_layers'], g['head_dim']
    q_width = g['num_attention_heads'] * dim
    kv_width = g['num_key_value_heads'] * dim
    # Decode attends to the current key too. Keep the half-key for even step counts.
    twice_mean = 2 * prefill + steps + 1
    mean = twice_mean / 2
    kv_stride = 2 * layers * kv_width * 2
    kv_read = kv_stride * twice_mean // 2
    stages = []

    def linear(name, k, n, calls=layers):
        if k % group_size or k % 2:
            raise ValueError(f'{name}: K={k} must be even and divisible by group size {group_size}')
        macs = calls * k * n
        groups = macs // group_size
        # Packed W4, compact S0, then 8-byte channel scale and FP16 bias.
        size = macs // 2 + groups * 2 + calls * n * 10
        stages.append(dict(name=name, m=1, k=k, n=n, calls=calls, ops=2 * macs,
                           bytes=size, precompact_bytes=size + groups * 6))

    linear('qkv', hidden, q_width + 2 * kv_width)
    # Calls describe logical head products, not launches. GQA reads each K/V head once.
    for name, k, n in [('qk', dim, mean), ('pv', mean, dim)]:
        stages.append(dict(name=name, m=1, k=k, n=n, calls=layers * g['num_attention_heads'],
                           ops=layers * q_width * twice_mean, bytes=kv_read // 2))
    linear('o', q_width, hidden)
    linear('gate_up', hidden, 2 * intermediate)
    linear('down', intermediate, hidden)
    linear('lm_head', hidden, g['vocab_size'], 1)
    total = sum(s['bytes'] for s in stages)
    return dict(
        geometry=g, group_size=group_size, prefill=prefill, steps=steps, mean_keys=mean,
        ops=sum(s['ops'] for s in stages), bytes=total, stages=stages,
        kv=dict(bytes_per_token=kv_stride, prefill_bytes=prefill * kv_stride,
                final_bytes=(prefill + steps) * kv_stride, mean_read_bytes=kv_read),
        storage=dict(compact_linear_bytes=total - kv_read,
                     precompact_linear_bytes=sum(s.get('precompact_bytes', 0) for s in stages)),
        accounting='Mean per decode step, 2 ops/MAC. Useful linear reads with 2-byte S0 plus '
                   'FP16 KV reads. Precompact uses 8-byte S0. Excludes padding, writes, '
                   'activation traffic and vector work. Not measured DDR traffic.',
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('config', type=Path)
    parser.add_argument('--prefill', type=int, required=True, help='prompt tokens already cached')
    parser.add_argument('--steps', type=int, required=True, help='decode calls, excluding prefill')
    parser.add_argument('--group-size', type=int, default=128, help='K elements per S0 scale (default 128)')
    args = parser.parse_args()
    if args.prefill < 0 or args.steps <= 0 or args.group_size <= 0:
        parser.error('prefill must be nonnegative; steps and group size must be positive')
    try:
        config = json.loads(args.config.read_text(encoding='utf-8'))
        model = analyze(geometry(config), args.prefill, args.steps, args.group_size)
        print(json.dumps(model, indent=2, allow_nan=False))
    except (OSError, ValueError, OverflowError) as exc:
        parser.error(str(exc))


if __name__ == '__main__':
    main()
