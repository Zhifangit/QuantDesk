# basalt 远程访问（Tailscale Funnel + LiteLLM）— 已实测可用

## 云端调用方式（固定地址）

- base_url: `https://desktop-uqaoqeb-2.tailfea84a.ts.net/v1`
- 模型名: `basalt`
- 密钥: `sk-basalt-ff8bc6998f9ca1dcabedd32e`（LiteLLM `master_key`，见 `C:\AI\tools\litellm-config.yaml`）
- 2026-12-13 实测：`/v1/models` 返回 `basalt`，`/v1/chat/completions` 正常对话。

```bash
curl https://desktop-uqaoqeb-2.tailfea84a.ts.net/v1/chat/completions \
  -H "Authorization: Bearer sk-basalt-ff8bc6998f9ca1dcabedd32e" \
  -H "Content-Type: application/json" \
  -d '{"model":"basalt","messages":[{"role":"user","content":"你好"}],"max_tokens":64}'
```

> 在**本机**测试时如果走了本地代理报 502，加 `--noproxy '*'`。云端设备一般不需要。

## 链路与启动

`basalt(127.0.0.1:8080)` → `LiteLLM(127.0.0.1:4000)` → `Tailscale Funnel` → 公网 HTTPS

重启后按顺序确认：

1. Tailscale 已登录并 Connected。**`tailscale-ipn.exe`（托盘 GUI）必须保持运行**，否则 CLI 会卡在 `NoState`，Funnel 也配不上。
   - 现象：GUI 显示 Connected，但 `tailscale status` 报 `NoState` → 重新运行 `C:\Program Files\Tailscale\tailscale-ipn.exe`。
   - 本机当前节点：`desktop-uqaoqeb-2`（100.106.73.27）。
2. basalt 服务（8080）：`C:\AI\basalt\start-basalt.ps1`（约 20 秒加载模型）。
   - 健康检查：`curl --noproxy '*' http://127.0.0.1:8080/v1/models`
3. LiteLLM 网关（4000）：
   `C:\AI\python312\Scripts\litellm.exe --config C:\AI\tools\litellm-config.yaml --host 127.0.0.1 --port 4000`
4. Funnel（配置持久，通常不用重跑）：
   `& "C:\Program Files\Tailscale\tailscale.exe" funnel --bg=true 4000`
   - 查看状态：`tailscale funnel status`，应显示 `https://desktop-uqaoqeb-2.tailfea84a.ts.net` → `proxy http://127.0.0.1:4000`。

## 排错记录（2026-12-13）

- 原 cloudflared 快速隧道地址 `households-competitions-mary-wal.trycloudflare.com` 已失效（Cloudflare 1033）；其 7844 端口被网络阻断，且申请新隧道返回 429。已弃用。
- Tailscale 曾卡 `NoState` 的原因：每用户 GUI 进程 `tailscale-ipn.exe` 没运行；服务单独跑会挂起。拉起后恢复。
- Funnel 必须用 `--bg=true` 才会把配置写进 tailscaled；前台模式 `funnel 4000` 在终端关闭后会丢配置。
- 换密钥：改 `litellm-config.yaml` 的 `master_key` 后重启 LiteLLM；同步更新本文档、桌面副本和 QuantDesk `llm_config.json`。
- 吊销公网入口：`tailscale funnel reset`（不影响 tailnet 内部访问）。

## 安全提示

Funnel 是**公网可达**的。密钥为随机强口令，但仍建议：不要把密钥贴到公开仓库；不用时 `tailscale funnel reset`；定期轮换 master_key。
