# GitHub → Gitee 中继 → MI9

MI9 侧 4.py v38 已跑通本链路的消费端。本仓库只负责**产生一条命令并精确追加到
Gitee `cmd_queue.json`**，不镜像整仓、不 force push。

## 一次性配置（GitHub 网页，手机可做）
Settings → Secrets and variables → Actions → New repository secret
- `GITEE_USER` = `wagziqag`
- `GITEE_TOKEN` = 有该仓库写权限的 Gitee 私人令牌

## 两种投递方式
1. Actions → Relay command to Gitee → Run workflow，填 `command`
2. 提交/修改 `commands/*.json`（含 `command` 字段），push 到 main 自动触发

## 回执
`scripts/gitee_relay.py` 把本次 `id` 写进 Step Summary；
MI9 上用 `relay_probe.py parse-result --file result_queue.json --id <id>` 比对。

## 安全边界
- 缺 secrets 时脚本 exit 0 且**不写任何东西**
- PUT 必带 sha，400/409 刷新 sha 重试，与 4.py 并发写同文件不打架
- 绝不执行 `git push --force gitee HEAD:master`（main 曾是空树，会清空 Gitee）
