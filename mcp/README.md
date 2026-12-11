# LocalSend MCP Server

本目录包含 LocalSend 的 Model Context Protocol (MCP) 服务器，可将 LocalSend 的
局域网设备发现与文件发送能力暴露为 MCP 工具，供兼容 MCP 的客户端（如
VS Code、Cursor、CodeBuddy 等）调用。

## 功能

- `localsend_discover()`：通过 UDP 53317 广播/组播扫描局域网中运行 LocalSend
  的设备，返回设备 IP、别名、版本等信息。
- `localsend_send(file_path, target_ip, port=53317)`：向目标设备发送文件。优先
  调用本机的 `localsend-cli send --to <ip> <path>`；若未安装 CLI，则回退到
  LocalSend v2 HTTP API 最小实现。

## 依赖

Python 3.10+，`mcp>=1.0`（`pip install -r requirements.txt`）。

## 本地测试

1. 安装依赖：

   ```powershell
   pip install -r mcp/requirements.txt
   ```

2. 语法自检：

   ```powershell
   python -c "import ast; ast.parse(open('mcp/server.py', encoding='utf-8').read())"
   ```

3. 以 stdio 传输启动服务器：

   ```powershell
   python mcp/server.py
   ```

   可配合 MCP Inspector 调用工具：

   ```powershell
   npx @modelcontextprotocol/inspector python mcp/server.py
   ```

4. 调用示例（MCP 客户端）：

   - `localsend_discover()` → 扫描局域网 LocalSend 设备
   - `localsend_send(file_path="C:/tmp/hello.txt", target_ip="192.168.1.42")` → 发送文件

## 注册到 MCP 客户端

在 `C:/Users/AKUNLEE/.codebuddy/mcp.json` 中添加该服务器（示例；将
`<绝对路径>` 替换为本机上 `mcp/server.py` 的真实绝对路径，例如
`I:/01.Portable Application/localsend-mcp-wt/mcp/server.py`）：

```json
{
  "mcpServers": {
    "localsend": {
      "command": "python",
      "args": ["<绝对路径>/mcp/server.py"],
      "env": {}
    }
  }
}
```

- `command` 为 Python 解释器（如 `python` 或 `python3`，或完整路径）；
- `args` 数组中只需一个元素：`mcp/server.py` 的**绝对路径**；
- `env` 可选，可填 `LOCALSEND_CLI` 指向本地 `localsend-cli` 可执行文件。

注册后重启 MCP 客户端，即可在对话中使用 `localsend_discover` 与
`localsend_send` 两个工具。

## 注意事项

- 发现/发送仅在同一局域网且目标设备运行 LocalSend 时有效。
- 发送后，目标设备可能仍会弹窗要求确认接收（除非已配对或开启自动接受）。
- 仅修改 `mcp/` 与根 `README.md`，不改动 `cli/`、`app/`、`packages/`。
