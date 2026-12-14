---
name: kirin-llm-optimize
description: 在 Kirin 9030 / 9050 真机上分析和优化 Dense LLM 的 decode，适用于 Qwen3 S16S4、GEMV、算子耗时分布、Roofline、非 MegaKernel 基线与跨算子流水收益验证。先独立优化单算子和局部融合，再分离单步 MegaKernel 与多步调用窗口的贡献。
---

# Kirin Dense LLM 解码优化

先回答两个问题：现有多算子方案还能快多少？换成 MegaKernel 后，收益来自算子间流水，还是少调了几次图？若只要求分析或测基线，完成对应阶段就停。

## 确定实验边界

1. 读取模型配置、导出器、运行时和实际算子实现。记录两仓版本、未提交差异、输入与产物摘要、DDK、系统版本、核数、功耗模式和可用内存。用同一台空闲设备，确认型号并独占设备锁。凡涉及构建、导出、omg、opc、ccec 一律进容器。宿主机只编辑、传输、运行和归档。
2. 每个模型和芯片组合独立建工作区：两仓 worktree、`baseline0/`、`baseline1/`、`baseline2/`、`megakernel/mk0…mk4/`、`experiments/`、`reports/`。不改已提交评审的分支。模型、私有路径、连接信息和原始日志不进 Skill。
3. 读对应的 [9050](references/hardware-9050.md) 或 [9030](references/hardware-9030.md) 约束。默认 batch=1、S16S4 Group128、FP16 KV、greedy、不绑核、1024 token 输入，首 token 计入 prefill，后续 127 步计入 decode。用户另定协议时重测对照。更换量化、KV 精度或采样算法要单开实验。
4. 先读[精度协议](references/accuracy-validation.md)。仅计完成全部步数且输出正确的样本；记录无效次数和原因。不要把稳定输出等同于数值正确。

## 阶段与暂停点

阶段内自主试验。每个检查点报告证据、风险、下一步及预期可省时间，暂停等确认。已确认的阶段可从冻结产物继续。

| 检查点 | 必须交付 |
|---|---|
| G0 | Baseline 0：原方案开箱实测、形状/流量、硬件参考、Roofline、算子排序与阶段目标。保留已有融合，标出继承项。 |
| G1 | [Baseline 1](references/baseline-optimization.md)：只改算子内部，冻结单算子最优组合。 |
| G2 | Baseline 2：允许局部融合和运行时优化，冻结最快正确的非 MegaKernel 整网与复现命令。 |
| G3 | [MK0–MK3](references/megakernel-optimization.md)：每次调用只生成一步，与 Baseline 2 配对，拆出调度、片上数据、预取、同步的净变化。 |
| G4 | MK4：只改调用窗口，比较 W=1/4/8/16/32，补充首包、尾块和停止行为。 |

每次改动都输出：改了什么、保留或淘汰、端到端 tok/s 与 ms/token、逐类型次数/耗时/占比、图内空隙与图外流程、有效 GB/s 与 GOP/s、内存、精度、原始证据位置。不可观测项写明缺什么；不能拿纯跑时长减另一次 profile 作为 CPU 耗时。见 [0.6B 的实测案例](references/case-qwen3-0.6b.md)。

## 工具调用

在模型工作区运行，`S` 指向本技能的 `scripts/` 绝对路径。使用 Python 3.10+，仅 FP16 容差比较需要 NumPy。先看各脚本 `--help`。下列变量从实际输入取得，不能套用别的模型的数据。

```bash
python3 "$S/model_analysis.py" config.json --prefill 1024 --steps 127 > model.json
python3 "$S/benchmark.py" --input timings.json > bench.json
python3 "$S/profiling.py" "$CSV" --skip-rows "$PREFILL_ROWS" --steps 127 > profile.json
python3 "$S/accuracy.py" --tokens ref.ids test.ids --logits ref.logits test.logits --kv ref.kv test.kv
python3 "$S/roofline.py" model.json --bandwidth "$GBPS" --point "G0=$TPS" --svg roofline.svg > roofline.json
python3 "$S/report.py" --title "$MODEL" --stage G0 --model model.json --rate "$TPS" \
  --profile profile.json --ref-gbps "$GBPS" --evidence bench.json --evidence roofline.svg --output G0.md
```

- `model_analysis.py` 只对全注意力、门控 FFN 的 Dense S16S4 路径计数。显式 `head_dim` 优先。其他结构先按实际算子重建流量和运算模型，不能硬套。`roofline.py` 仅在有匹配的有效算力参照时加 `--compute`，否则只画带宽界。
- `benchmark.py` 读取单组数组或配对数组，也可用 `--a '命令' --b '命令' --runs 8` 交替执行。每条命令输出一行 JSON `[窗口,步数,decode纳秒,RSS_KiB]`，可追加各窗口耗时。只传实际解码耗时。先预热，纯跑取八次中位数；另跑 profile。
- `profiling.py` 的跳过行数不含表头，由真实 prefill 结束边界确定；也能读含 `ops` 汇总的 `board.log`。`report.py` 支持 `--baseline 名称 速率`、多个 `--ablation 名称 速率`、`--accuracy`、`--note`、`--evidence`。附上同一计时域的分解，别让自动排序替代归因。
