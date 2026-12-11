# localsend-cli 用法参考

以下内容依据 `cli/src/main.rs`（clap 定义）整理。

## 程序名与版本

- 程序名：`localsend-cli`
- 查看版本：`localsend-cli --version`
- 查看帮助：`localsend-cli --help`

## 全局选项

| 选项 | 环境变量 | 默认值 | 说明 |
| --- | --- | --- | --- |
| `--alias <NAME>` | `LOCALSEND_ALIAS` | config.toml 中的值，否则为主机名 | 本机在其他设备上显示的设备名 |
| `--port <PORT>` | `LOCALSEND_PORT` | config.toml 中的值，否则为 53317 | HTTP 服务器端口 |
| `--destination <DIR>` | `LOCALSEND_DESTINATION` | config.toml 中的值，否则为系统"下载"目录 | 接收文件的保存目录 |

另外，配置目录受 `XDG_CONFIG_HOME` 环境变量影响。

## 子命令

### `send` — 发送文件、目录或文本

```text
localsend-cli [全局选项] send [--to <TARGET>] [--text <TEXT>] [PATH...]
```

参数与选项：

- `--to <TARGET>`（可选）：目标设备。为以下二者之一：
  - 精确别名，如 `Cute Tomato`（含空格需加引号）；
  - IP 地址，如 `192.168.27.26`。
  - 省略时进入交互模式，程序发现周边设备后按数字键（1-9）选择发送。
- `--text <TEXT>`（可选）：发送文本消息代替文件。特殊值 `-` 表示从 stdin 读取文本。约束：
  - 必须与 `--to` 同时使用（`requires = "to"`）；
  - 不能与位置参数 PATH 同时使用（`conflicts_with = "paths"`）。
- `PATH...`（可选，可多个）：要发送的文件或目录。目录会被递归收集其中所有文件。约束：未提供 `--text` 时必须至少给一个路径（`required_unless_present = "text"`）。

退出行为：发送过程中界面会显示进度（S = 发送文件，R = 接收文件，D = 发现）；`Ctrl+C` 取消当前传输，空闲时退出程序。

### 无子命令 — 交互模式

直接运行 `localsend-cli`（不带任何子命令）进入交互模式：

- 自动开始设备发现并监听接收请求；
- 可在交互中完成发送（选择设备）与接收（接受来波请求）。

## 热键（交互模式内）

| 热键 | 功能 |
| --- | --- |
| `1-9` | 向对应编号的设备发送文件 |
| `D` | 显示已配对和已发现的设备 |
| `W+S` | 切换"通过链接分享"：以纯 HTTP 把文件提供给浏览器下载 |
| `W+R` | 切换"通过链接接收"：允许浏览器通过纯 HTTP 上传文件 |
| `Y` / `N` / `P` | 接受 / 拒绝 / 接受并配对来波请求 |
| `Ctrl+C` | 取消当前传输或请求；空闲时退出程序 |

## 界面事件标记

| 标记 | 含义 |
| --- | --- |
| `D` | Discovery（设备发现） |
| `S` | Sending files（发送文件） |
| `R` | Receiving files（接收文件） |

## 环境变量汇总

- `LOCALSEND_ALIAS`：设备别名
- `LOCALSEND_PORT`：HTTP 端口
- `LOCALSEND_DESTINATION`：接收目录
- `XDG_CONFIG_HOME`：配置文件目录

## 参数校验规则（来自单元测试）

- `send` 后必须至少有一个路径，除非使用 `--text`；
- `--text` 与文件路径互斥，同时给出会报参数错误；
- `--text` 必须配合 `--to`，否则报参数错误；
- `--to` 既接受别名也接受 IP。

## 示例

```bash
# 指定 IP 发送单文件
localsend-cli send --to 192.168.27.26 report.pdf

# 指定别名发送（空格需引号）
localsend-cli send --to "Cute Tomato" report.pdf

# 多文件 + 目录（递归）
localsend-cli send --to 192.168.27.26 photo.jpg notes.txt ./backup

# 发送文本
localsend-cli send --to Phone --text "hello"

# 从 stdin 发送多行文本
printf 'line1\nline2\n' | localsend-cli send --to Phone --text -

# 交互发送（发现设备后按键选择）
localsend-cli send

# 交互接收，自定义别名与保存目录
localsend-cli --alias My-PC --destination D:/Downloads
```
