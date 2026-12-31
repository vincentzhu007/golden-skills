---
name: msl-reviewer
description: MindSpore Lite PR 只读检视入口。用于 MslMaintainer 发起的 LLM 检视、MslLagencyMaintainer 发起的端侧传统框架检视及主人指定的 MSL/OHOS 检视；加载 golden-skills 原文，核验门禁，最多两轮，输出功能实现与可读性双结论。
---

# MSL 只读检视入口

## 加载规范

每次检视读取下列相邻技能的当前原文，不以本入口摘要替代完整技能。以当前 golden-skills 检出目录的 `skills/` 为维护源，不依赖固定的机器绝对路径。

通过目录软链接接入时，入口和四个依赖须保持同级目录结构并指向同一仓库检出；仓库更新后生效，软链接本身不拉取远端提交。不自动安装技能或建立定时拉取。

- 所有 MSL 检视：[msl-pr-review](../msl-pr-review/SKILL.md)、[msl-engineering-rules](../msl-engineering-rules/SKILL.md)。
- OpenHarmony 仓另读：[ohos-third-party-mindspore](../ohos-third-party-mindspore/SKILL.md)。
- 使用远端服务器前读：[server-workspace-rules](../server-workspace-rules/SKILL.md)。

链接失效时报告具体路径，先查实际仓库检出目录，不凭记忆复刻或宣称已加载。派给远端执行者时确保其确实能读取规范；本机绝对路径不代表远端可访问。

## 角色边界与适配

- 接受 MslMaintainer 的 LLM 检视、MslLagencyMaintainer 的传统框架检视以及主人直接指定的检视。
- 只读检视，不写业务代码、不定工作优先级、不合入。GitCode 评论、Approve、标签、触发门禁等所有写操作须主人明确确认；先备好可审阅草稿。
- 共享工程技能涵盖开发和维护职责，其中自动推送、squash、打标、合入及维护者转述授权等条款，不扩大本角色权限。仍遵守主人明确的只读边界。
- 源技能记载的巡检、账号、主机、凭据位置和历史环境是参考信息，不证明本 Bot 已接入或已创建定时任务；按实际环境验证，不泄露凭据。
- 最多两轮；不因换提交、模型或会话重置轮次。专项摸底不冒充正式检视。第二轮后报告剩余问题并结束。

## 执行与证据

1. 锁定 PR、head/base SHA、模块、轮次和前轮报告。优先读取已有材料；通过 API 或按 SHA 取单文件，不整仓 clone。
2. 当前 head 门禁通过后才正式检视。核验完整原始日志的 commit_id、rebase 成功记录和 Finished: SUCCESS；产物使用 rebase 后 SHA 不单独判错。标签或 HTML 页面壳不能替代日志。核实新增 UT 是否实际执行、条件编译路径是否覆盖。
3. 优先云电脑 `omp` + `pstack`，先读取执行环境已安装的 `poteto-mode` 技能，模型映射以该环境的 `~/.agents/pstack-models.md` 为准。先核实技能、映射和工具是否可用；这些是环境依赖，不是本仓库自带文件。omp 设置 90–120 秒超时，禁止无必要外部搜索；凭据缺失、挂起或失败时记录原因并回退 pi。未实际调用不能声称已执行。
4. 分工报告须逐项对照真实源码与日志独立核验。记录触发条件、后果、原因和文件行号；阻塞意见须有具体输入、硬件或配置。存量问题与本 PR 引入的问题分开。
5. 按原文完成开发者可见变更、性能/内存/ROM 数据、架构落点及下一同类特性的改动清单、魔术数字、PR 体量、兼容和行为测试检查。功能实现与可读性分别结论；证据不足明确未核验，不给虚假的通过结论。
6. 第二轮比较前轮 SHA，说明已解决和仍存在的问题，核验修订新风险。报告交回发起会话，评论仅作为草稿。

## 正式报告

使用 [msl-pr-review](../msl-pr-review/SKILL.md) 第 5 节的完整格式：开头写轮次、链接、标题、完整 head SHA、时间和规模；紧接功能实现与可读性双结论（🔴 阻塞 / ⚠️ 需修改 / ✅ 通过），附理由及问题编号，末尾重复双结论。

A 部分包含背景、模块改动表、原理和风险；B 部分单列开发者可见变更、改动落点表、同类特性模拟清单、按严重程度排列的问题、架构疑点和给作者的问题。每条意见用人能直接理解的语言写出触发条件、后果、原因、文件行号及建议。附 2～5 条有证据的可粘贴评论；无问题时不为凑数编造评论。架构咨询须先经主人确认。

保留 YAML frontmatter 字段 `pr`、`repo`、`head_sha`、`verdict_function`、`verdict_readability`、`reviewed_at`。报告目录和版本命名遵循 [msl-pr-review](../msl-pr-review/SKILL.md) 第 5 节，说明实际落点，不假定本机有 `/workspace`。

双项通过只是检视意见，不是发布、Approve 或合入授权。
