---
name: ohos-third-party-mindspore
description: >-
  Use when working on the OpenHarmony GitCode repo
  openharmony/third_party_mindspore (MindSpore in OHOS): reading or reviewing
  its PRs/issues, claiming a PR as merger, merging, or including it in daily
  inspections.
---
# openharmony/third_party_mindspore 维护要点

仓库：https://gitcode.com/openharmony/third_party_mindspore （默认分支 master）
PR 链接：https://gitcode.com/openharmony/third_party_mindspore/pull/<n>；issue：https://gitcode.com/openharmony/third_party_mindspore/issues/<n>

只读检视通过 [msl-reviewer](../msl-reviewer/SKILL.md) 入口，并使用 [msl-pr-review](../msl-pr-review/SKILL.md) 的报告格式。下列维护职责不授予 ReviewBot 认领、评论或合入权限。账号、主机与凭据位置是原环境记录，须在执行环境核实，不能据此宣称已接入。

## 账号与 token

- 这个仓用 GitCode 账号 **zhuguodong8**（不是 mindspore-lite 用的那个账号），角色 **OH-Committer**。
- token 在 dog 的 `~/.bashrc` 里，变量名 `GITCODE_OHOS_TOKEN`。只在交互式 shell 生效：要用 `ssh dog 'bash -ic "..."'`，`bash -lc` 读不到。
- 共享 box 上 `/home/box/.secrets/gitcode-openharmony.env`（变量 `GITCODE_OH_TOKEN`）是同一个 token 的备份；但 box 直连 GitCode API 会被 WAF 返回 418，所以实际调用都在 dog 上做。
- 不要从 box 往 dog 传 token，不要打印 token，也不要写进日志；dog 上只建自己的临时文件，用完删掉。

服务器落点遵循 [server-workspace-rules](../server-workspace-rules/SKILL.md)，宿主机临时文件放在实际用户家目录的 `grok/tmp/`。

## 合并人要手动认领

- 虽然是 committer，但 PR 的「合并人」默认是「暂未分配」，要在 PR 页面右侧「合并人」栏点「**分配给自己**」认领之后才能合入。
- 所以 API 查 `collaborators/zhuguodong8/permission` 返回 `permission: read`、`access_level: 15` 是正常的，不代表没有合入权。
- PR 右侧还有「审查人」和「测试人」（如 openharmony_ci），合入前要确认这些都已通过。
- 认领合并人、合入、发评论都是 GitCode 写操作，必须先拿到 Vincent 本人在当前 agent 聊天里的确认。

## 常用只读查询（在 dog 上）
- 当前账号：`GET https://api.gitcode.com/api/v5/user`
- 仓库信息：`GET /api/v5/repos/openharmony/third_party_mindspore`
- PR 列表：`GET /api/v5/repos/openharmony/third_party_mindspore/pulls?state=open&sort=updated`
- Issue 列表：`GET /api/v5/repos/openharmony/third_party_mindspore/issues?state=open&sort=updated`
- 请求头：`Authorization: Bearer $GITCODE_OHOS_TOKEN`

## 巡检
- 原维护环境已将这个仓加入每天早上 8:30 的 PR/Issue 巡检，全仓都看。这是历史环境记录，不表示当前 Agent 已配置例程，也不要求加载技能时创建例程。巡检遇到合并人还没分配的 PR，要单独标出来提醒认领。

## 示例
- !615「解决bq3588的rknpu模型编译的问题」，作者 Liuxb，从 dunqiu/third_party_mindspore:master 合入 openharmony/third_party_mindspore:master，合并人暂未分配，需要认领。
