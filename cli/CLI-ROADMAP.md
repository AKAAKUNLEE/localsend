# CLI 化改造路线图

本文描述 `localsend-cli` 从"交互式终端客户端"扩展为脚本与自动化场景可用的命令行工具的
改造方案。现状与代码结构以 `feature/cli` 分支为准。

## 现状梳理

- 入口 `src/main.rs`：clap derive 定义，目前唯一的子命令是 `send`（`--to`、`--text`、路径参数）。
  不带子命令时进入交互模式（事件日志 UI + 热键 + 文件选择器 / 设备列表 overlay）。
- 无头发送在 `src/app/headless.rs`：`send --to` 发现目标设备 → 建立传输 → 按传输结果退出，
  期间收到入站请求一律拒绝。
- 设备发现：`src/app/discovery.rs` + `packages/core` 的 discovery store；设备列表目前
  只以交互 overlay（`src/device_list.rs`）呈现，没有非交互的 `devices` 子命令。
- 输出全部是人类可读的日志行（`src/ui.rs`），没有机器可读格式。

## 改造目标

1. 非交互无头收发：所有子命令不依赖 TTY 即可完成。
2. 脚本友好输出：`--json` 输出稳定的 JSON 结构，人类输出保持不变。
3. 规范退出码：shell 脚本能只靠退出码判断结果。
4. 服务模式：后台监听、自动接收，配合脚本或 systemd/计划任务常驻。

## 阶段一：`--json` 机器可读输出（本阶段已实现）

在 clap derive 风格下为相关命令增加 `--json` flag，用 `serde_json` 输出：

- `send --json`：传输结束后在 stdout 输出一行 JSON：
  `{"success":true,"alias":"…","files":3,"bytes":12345,"duration_secs":4.2}`；
  失败时 `{"success":false,"error":"…"}`。人类可读日志继续走 stderr，保证
  `localsend-cli send … --json | jq .success` 之类的管道只看到 JSON。
- `devices --json`：输出 `{"paired":[…],"discovered":[…]}`，每台设备含
  `fingerprint`、`alias`、`slot`、`paired`、`hosts`（地址 + 可达性状态）。
- 约定：`--json` 模式下进度条与横幅一律关闭，所有诊断信息走 stderr；
  JSON 始终是单行（jq 友好），字段为新增兼容（只加不改名）。

## 阶段二：退出码规范

| 退出码 | 含义 |
|--------|------|
| 0 | 成功 |
| 1 | 参数错误（clap 解析失败、路径不存在、目标别名无法解析/歧义） |
| 2 | 网络错误（无法发现设备、连接被拒绝、超时、多播不可用导致无法发送） |
| 3 | 传输失败（对端拒绝、取消、校验失败、会话被对端终止） |
| 4 | 本地错误（无法读写配置/身份文件、保存目录不可写） |

实现要点：在 `main.rs` 用一个 `CliError` 枚举承载错误类别，`main()` 将其映射为
`std::process::exit`；`headless::run` 返回的 `anyhow::Error` 用 `downcast` 按
类别归类。参数错误已由 clap 默认以非零码退出，统一为 1。

## 阶段三：非交互接收与 `receive` 子命令

- `receive [--once] [--timeout SECS] [--accept {all,paired}] [--json]`：
  启动 HTTP 服务器监听入站请求。
  - 默认（无 `--to` 的现有行为）保持交互确认；`receive` 子命令总是无头。
  - `--once`：接收完成一个会话后退出。
  - `--accept all` 自动接受一切请求（风险自担），`--accept paired` 只自动接受
    已配对设备（现状 headless 模式是拒绝一切，`receive` 是它的对偶）。
  - `--json`：每个事件（`request`/`file`/`done`）输出一行 JSON 事件流，
    `done` 事件携带 `{"event":"done","success":bool,"files":n,"bytes":n,"failed":n}`。
  - `--timeout`：无人请求时最长等待时间，超时退出码 2。

## 阶段四：服务模式（监听后台接收）

- `serve [--json]`：前台常驻服务，等同 `receive` 但永不退出（除非 SIGTERM/Ctrl+C），
  自动接受策略同 `--accept`；适合包成 systemd unit / Windows 计划任务。
- 事件输出：`--json` 时逐行输出 JSON 事件（NDJSON），供 `journalctl` 或日志管道消费；
  无 `--json` 时输出带时间戳的日志行。
- 健康检查：`serve` 就绪后在 `state` 子命令（规划中）里暴露当前监听端口与已配对设备，
  供脚本探测；必要时可加 `--pid-file`。

## 阶段五（远期）

- `pair` / `unpair` 子命令：非交互配对管理。
- `send --pin`：支持对端要求 PIN 的场景。
- `--output-format {text,json}`：若标志位继续增多，将 `--json` 泛化。

## 兼容性原则

- 不带子命令的调用保持交互模式不变；`send` 现有参数与输出不变。
- 人类可读输出永不写进 stdout 的 JSON 通道；stdout 只承载结果数据（JSON 或纯结果行），
  日志一律 stderr。
- 新增字段只增不改名；破坏性 schema 变更需升 `paired-v2.json` 同等的版本化处理。
