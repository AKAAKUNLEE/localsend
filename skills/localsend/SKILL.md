---
name: localsend
description: 当用户要求用 LocalSend 发送或接收文件、在局域网内跨设备传文件/传文本时触发；基于 localsend-cli 命令行完成发送、接收与排错。
---

# LocalSend 局域网传文件

通过 `localsend-cli` 命令行工具，在同一局域网内的设备之间发送文件、目录或文本消息（兼容 LocalSend 协议，可与手机/桌面版 LocalSend App 互传）。

## 触发条件

- 用户要求用 LocalSend 发送/接收文件或文本。
- 用户要求在局域网内把文件传到手机、另一台电脑等设备。
- 用户提到"局域网传文件""隔壁设备互传"且环境中装有 localsend-cli。

## 前置条件

- 已安装 `localsend-cli`（可用 `localsend-cli --version` 验证；未安装时提示用户按仓库 README 构建：`cargo build -p localsend-cli` 或使用发布包）。
- 发送方与接收方位于同一局域网（同网段），接收方已运行 LocalSend（CLI 直接运行 `localsend-cli` 进入交互接收模式，或使用 LocalSend App）。
- 防火墙未拦截 UDP/TCP 53317 端口（发现与传输默认端口）。

## 命令与参数

### 全局选项（放在子命令之前）

| 选项 | 说明 |
| --- | --- |
| `--alias <NAME>` | 本机在其他设备上显示的设备名（默认取 config.toml，否则为主机名）；也可用环境变量 `LOCALSEND_ALIAS` |
| `--port <PORT>` | HTTP 服务器端口（默认 53317）；也可用环境变量 `LOCALSEND_PORT` |
| `--destination <DIR>` | 接收文件保存目录（默认为"下载"目录）；也可用环境变量 `LOCALSEND_DESTINATION` |

### `send` 子命令

```text
localsend-cli [全局选项] send [--to <TARGET>] [--text <TEXT>] [PATH...]
```

- `--to <TARGET>`：目标设备，为目标设备的精确别名（如 `Cute Tomato`）或 IP 地址（如 `192.168.27.26`）。省略时进入交互模式，从发现到的设备中选择（按数字键 1-9 发送）。
- `--text <TEXT>`：发送文本消息而非文件；`-` 表示从 stdin 读取。必须与 `--to` 同用，且不能与文件路径同时使用。
- `PATH...`：要发送的一个或多个文件或目录，目录会被递归收集。`send` 时必须至少提供一个路径（除非用 `--text`）。

### 接收

不带子命令直接运行 `localsend-cli` 即进入交互模式：同时监听发现与接收请求，热键 `Y/N/P` 接受/拒绝/接受并配对来波请求，`Ctrl+C` 取消或退出。

## 完整示例

```bash
# 发送单个文件到指定 IP 的设备
localsend-cli send --to 192.168.27.26 report.pdf

# 发送单个文件到指定别名（别名含空格需加引号）
localsend-cli send --to "Cute Tomato" report.pdf

# 发送多个文件和整个目录（目录递归）
localsend-cli send --to 192.168.27.26 photo.jpg notes.txt ./backup

# 发送文本消息
localsend-cli send --to Phone --text "会议改到下午三点"

# 从 stdin 读取多行文本发送
echo "第一行
第二行" | localsend-cli send --to Phone --text -

# 交互模式：发现设备后按数字键发送；不带参数运行则同时可接收
localsend-cli send

# 接收文件（交互模式），并指定保存目录与本机别名
localsend-cli --alias My-PC --destination D:/Downloads
```

## 排错

- **发现不到设备**：确认双方在同一网段（路由器下同一 LAN，注意访客网络/AP 隔离会屏蔽组播）；检查防火墙是否放行 UDP 53317（发现）与 TCP 53317（传输）；对方必须正在运行 LocalSend。发现失败时可直接用 `--to <IP>` 指定对方 IP 绕过发现。
- **传输失败/超时**：先重试一次；确认 TCP 53317 未被拦截；端口被占用时用 `--port` 换端口；文件较大时保持双方网络稳定。
- **别名不匹配**：`--to` 需要精确别名，建议直接使用对方 IP。
- **收到的文件找不到**：检查 `--destination` 或 `LOCALSEND_DESTINATION` 设置，默认在系统"下载"目录。
- **文本发送报错**：`--text` 必须配合 `--to`，且不能与文件路径混用。

更多子命令细节参见 [references/usage.md](references/usage.md)。
