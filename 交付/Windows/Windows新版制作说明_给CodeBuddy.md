# 快传 Windows 新版制作说明（交给 CodeBuddy 执行）

基准为同一个仓库版本中的 Mac 版源码。目标：Windows 与此 Mac 版互传文件、互发文字，并在关闭窗口后继续后台运行。

## 1. 给 CodeBuddy 的任务

请在 Windows 环境实际完成开发、测试和打包，不要只输出方案或界面演示。先检查已有 Windows 工程和仓库的 `src/` 源码；能复用的部分优先复用，不要清空已有工程。

**互通协议以仓库源码为准。** `src/kuaichuan-mac.py` 虽然文件名带 mac，但其中的发现、身份、TLS、文件与聊天协议是本次互通的核心参考。不能用旧版 Windows 快传协议替换它，也不要自行设计另一套消息格式。

完成以下内容：

1. Windows 原生桌面入口和系统托盘常驻。
2. 同一个设备会话中收发文件、文件夹与文字消息。
3. 与当前 Mac 双向发现、配对、回传文件和回复聊天。
4. 目录结构、空文件夹、取消、续传、仅重试未完成项。
5. 本机文件在资源管理器中定位。
6. 明暗主题、接收目录、后台接收开关和配对信息持久化。
7. 可直接运行的 Windows 发布包、构建脚本、测试结果和使用说明。

本说明和仓库源码是开发交接材料，不是已制作完成的 Windows 安装程序。当前这份交接材料没有经过 Windows 实机或 Windows—Mac 跨机验收；请如实记录后续测试结果。

## 2. 配套文件与使用顺序

| 仓库位置 | 内容 |
| --- | --- |
| [`src/kuaichuan-mac.py`](../../src/kuaichuan-mac.py) | 网络引擎、配对、目录、续传与聊天协议 |
| [`src/kuaichuan-server.py`](../../src/kuaichuan-server.py) | 本机 HTTP/SSE 适配、状态、历史与聊天持久化 |
| [`src/kuaichuan-web/`](../../src/kuaichuan-web/) | 网页界面 |
| [`src/legacy-tk/kuaichuan-icon.png`](../../src/legacy-tk/kuaichuan-icon.png) | 图标资源 |
| [`tests/`](../../tests/) | 文件、功能与聊天测试 |

建议先阅读这些入口：

| 位置 | 要理解的内容 |
| --- | --- |
| 引擎 `DeviceInfo`、`Identity` | 身份、证书、对端档案与两个方向的授权 token |
| `_hello_payload`、`discover`、`DiscoveryResponder` | UDP 发现格式和真实监听端口 |
| `Connection`、`ensure_authorized`、`enable_reply` | TLS 指纹、首次配对、已配对重连与双向授权 |
| `ReceiveStore`、`scan_manifest`、`upload_file`、`send_files` | 层级目录、路径校验、分块、校验与取消清理 |
| 接收器 `Receiver._dispatch` | 对外协议路由和鉴权边界 |
| 后端 `Bridge` | 三个事件循环、文字状态、请求去重、后台开关 |
| `tests/test_chat.py` | 双向聊天、并发文件传输、离线重试的可执行样例 |

移植前记录所用的 Git 提交。在 Windows 工程中建立工作副本进行适配，便于对照同一版本的协议。

## 3. Windows 实现路线

### 优先复用网络与页面

已有 Windows 工程若能承载仓库中的 Python 后端和网页，保留其成熟外壳；否则建议采用：

- Python 后端：复用仓库引擎与 `Bridge`。
- 窗口：pywebview，使用 Windows WebView2 承载现有网页。
- 托盘：pystray，图标使用 Pillow 加载。
- 证书：将 `cryptography` 一并打包，不能假设用户装有 OpenSSL。
- 发布：先做 PyInstaller `onedir`，稳定后再考虑 `onefile`。

这条路线是为了减少协议重写，而不是要求使用某个未经验证的固定库版本。请在干净的 Windows 虚拟环境选择可兼容版本，完成验证后锁定依赖。pywebview 官方支持使用 PyInstaller 打包 Windows 应用，且提醒避免把无关 GUI 框架一并收进去。[打包说明](https://pywebview.flowrl.com/guide/freezing)

WebView2 Runtime 是需要检查的运行依赖，不能把“安装了 Edge 浏览器”直接当成运行时检查通过；应按 Microsoft 的分发方式检测和处理缺失情况。[运行时分发说明](https://learn.microsoft.com/en-us/microsoft-edge/webview2/concepts/distribution)

pywebview 主窗口循环与托盘循环不能互相阻塞；选择并验证 Windows 下可用的线程分工。pystray 官方明确说明，Windows 专用应用可以在非主线程运行其托盘循环。[托盘用法](https://pystray.readthedocs.io/en/latest/usage.html)

Windows 可执行文件应在 Windows 上构建。不要将 Mac 上生成的产物称为 Windows 可用包。[PyInstaller 平台说明](https://www.pyinstaller.org/en/stable/)

### 必须分清两个服务

1. **本机页面服务**：仅监听 `127.0.0.1`，随机端口。外壳读取 `READY <port>`，再打开 `http://127.0.0.1:<port>/`。
2. **局域网接收服务**：监听可被对方访问的网卡，默认 TCP 47564，使用 TLS。设备发现用 UDP 47563。

页面不能直接加载 `file://.../index.html` 作为正式入口，否则可能落入演示模式。发布版在后端连接失败时必须显示真实错误，不能静默展示假设备、假进度或模拟成功。

## 4. 对外协议：必须与当前 Mac 一致

### 4.1 常量和能力

| 项目 | 当前值/要求 |
| --- | --- |
| `PROTO_VERSION` | `1` |
| 引擎 `APP_VERSION` | 当前仍为 `1.0.0`；不要据此判定是否有聊天功能 |
| UDP 发现端口 | `47563` |
| TCP 默认接收端口 | `47564` |
| UDP 组播地址 | `239.255.43.21` |
| 发现标识 | `kc = "kuaichuan"` |
| 普通分块大小 | `4 * 1024 * 1024` 字节，以接收端响应为准 |
| 请求体上限 | 参考引擎为 12 MiB，不能用无限长度读入内存 |
| 普通请求超时 | 参考引擎为 30 秒 |
| 分块请求超时 | 参考引擎为 180 秒 |
| 新功能协商 | `GET /api/ping` 响应中的 `capabilities` |

必须支持并返回：

```json
["directories", "mutual", "messages"]
```

`messages` 只有在接收器真正接入消息处理与持久化之后才应宣告。单独启动一个没有 `message_handler` 的旧接收器，不能冒充支持聊天。

TCP 47564 已占用时可以回退随机端口，但以下四处必须一致：实际监听端口、UDP hello、ping 的设备名片、双向授权上传的本机名片。不能一边监听随机端口，一边继续向 Mac 播报 47564。

### 4.2 UDP 自动发现

请求，UTF-8 JSON：

```json
{"kc":"kuaichuan","proto":1,"cmd":"who","device_id":"本机稳定设备ID"}
```

向全局广播和组播发送；参考实现也使用回环地址用于本机测试。接收 who 后向请求来源的 IP 和 UDP 源端口**单播** hello：

```json
{
  "kc":"kuaichuan",
  "proto":1,
  "cmd":"hello",
  "device_id":"windows-device-id",
  "name":"我的 Windows",
  "platform":"win32",
  "port":47564,
  "tls":true,
  "fp":"sha256:这里替换为证书DER的64位小写十六进制摘要",
  "addr":"",
  "version":"1.0.0"
}
```

示例 ID、摘要均为占位，不是可使用的真实身份。设备连接地址优先采用 UDP 报文实际来源 IP，不能盲信对端自己填的 `addr`。过滤自己的 device_id。

Windows 的 UDP 端口复用行为与 macOS 不同。按照参考代码处理 `reuse_port` 不支持的情况；绑定失败需要给出诊断，并保留手动地址连接。不要通过改成另一套发现端口来掩盖冲突。

### 4.3 TLS 和 HTTP 编码

- 使用 HTTP/1.1 over TLS，不是 WebSocket，也不是把聊天另开一个不兼容端口。
- TLS 最低 1.2。每台设备生成并持久保存自己的证书与私钥。
- 指纹格式为 `sha256:` 加证书 **DER 字节** SHA-256 的小写十六进制摘要；不是 PEM 文本摘要。
- 自签证书使用设备指纹固定机制，首次配对后保留；已有指纹变化时拒绝并提示重新核实。
- 不要只关闭 CA 校验而遗漏指纹检查；也不要每次打开程序重新生成证书。
- JSON 使用 UTF-8，HTTP 头与行结束符合参考实现；`Content-Length` 必须是编码后字节数。
- 文件分块使用 `application/octet-stream`，不是 JSON/Base64。
- 普通操作使用 JSON，支持参考实现的 keep-alive。
- 所有受保护接口使用这两个请求头：

```http
X-KC-Device: 发起请求这台设备自己的ID
X-KC-Token: 接收请求那台设备发给本机的token
```

### 4.4 ping、首次配对和双向授权

无需配对即可调用：

```http
GET /api/ping
```

响应至少对齐参考字段：`ok`、`app`、`version`、`proto`、`device`、`pairing_enabled`、`authorized`、`chunk_size`、`capabilities`。

首次配对：

```http
POST /api/pair
Content-Type: application/json
```

```json
{
  "code":"对方显示的六位码",
  "device_id":"本机设备ID",
  "name":"本机名称",
  "platform":"win32",
  "fp":"本机证书完整指纹"
}
```

成功响应包含 `ok`、`token`、`server`、`chunk_size`。保存 token 和对端身份。六位码有有效期、使用后轮换，并有错误次数限制；不要把当前码长期写死。

**当前 Mac 的双向配对流程必须完整移植：**

1. Windows A 连接 Mac B，输入 B 的配对码。
2. B 颁发 `T_B`，允许 A 向 B 发文件/文字；A 保存 `T_B`。
3. A 已经启动自己的 TLS 接收器，确认 B 的 `capabilities` 有 `mutual`。
4. A 在刚才已鉴权的连接上调用 `POST /api/pair/reciprocal`，上传 A 的完整设备名片及 **A 颁发给 B** 的 `T_A`。
5. B 保存 A 的 IP、实际接收端口、指纹和 `T_A`；B 回复时使用 `X-KC-Device=B`、`X-KC-Token=T_A`。

双向授权请求体：

```json
{
  "device": {
    "device_id":"A的设备ID",
    "name":"A的名称",
    "platform":"win32",
    "port":47564,
    "tls":true,
    "fp":"A的完整证书指纹",
    "addr":"",
    "version":"1.0.0"
  },
  "token":"A颁发给B的真实随机token"
}
```

注意：这个 token 不能错误地填成前面 B 颁发的 `T_B`。接收 reciprocal 时必须核对请求头中的设备 ID、名片 ID、首次授权时登记的指纹、TLS 状态、端口和 token 格式；IP 采用实际连接来源，端口采用经过校验的名片端口。

已配对连接也要能够补做 reciprocal，支持旧单向授权升级。手动地址第一次连接得到真实设备 ID 后，要回填给后续并发连接；否则文件握手成功后，数据连接可能仍带空 token，全部返回 401。

### 4.5 文件、目录和断点续传

所有下列接口都需要鉴权：

| 接口 | 内容 |
| --- | --- |
| `POST /api/directory` | JSON `{ "name": "根目录/子目录" }`，创建目录，含空目录 |
| `POST /api/upload/init` | JSON `name`、`size`、`mtime_ns` |
| `POST /api/upload/chunk?upload_id=...&offset=...` | 原始二进制分块 |
| `POST /api/upload/finish` | JSON `upload_id`、`sha256`，完整文件校验 |
| `POST /api/upload/abort` | JSON `upload_id`，删除未完成会话；普通取消不要调用它 |

init 例子：

```json
{"name":"课程资料/第一章/笔记.txt","size":12345,"mtime_ns":1794700000000000000}
```

init 响应包含 `ok`、`upload_id`、`offset`、`chunk_size`、`name`。分块响应包含 `ok` 和新的 `offset`。finish 请求形如：

```json
{"upload_id":"接收端返回的ID","sha256":"完整文件的64位SHA-256摘要"}
```

finish 响应包含实际的 `path`、`name`、`size`，以及参考接收器添加的 `elapsed`、`verified`。`path` 是**对方机器**的本地路径，不能拿它在本机资源管理器中定位。

具体要求：

- 使用 `scan_manifest` 的思路保留选中根目录、子目录和空目录。线上路径分隔符统一 `/`，不能发送 `C:\...` 绝对路径作为 name。
- 重试时保留 manifest 里的远端相对名称，不要把失败文件单独取 basename 后发送，否则会丢失目录结构。
- 参考实现 init 响应的 `name` 不是重建 manifest 的依据；目录路径以原始 manifest 为准，最终实际名称以完成结果为准。
- `mtime_ns` 是 Unix epoch 纳秒整数，不能被 JavaScript `Number` 或其他浮点类型截断。保持整数精度和重试时的稳定值。
- 参考续传 ID 使用来源设备 ID、规范化相对名称、大小、mtime_ns 派生；优先直接复用源码，不要自行换算法。
- 接收器会将未完成分块对齐后返回 offset。发送端按返回位置续传，并计算包含已传前缀的**完整文件** SHA-256。
- offset 冲突应按 409 响应里的真实 offset 恢复，不能继续盲目追加。
- 取消应停止当前传输、关闭相关连接并保留 `.kuaichuan.parts`。重试只选择未完成条目；已经完成的条目不重新发送。
- 同一目录中的同名文件不覆盖，采用安全的序号名称。不能通过“先判断不存在，再覆盖写入”实现并发落盘。
- 拒绝绝对路径、`..`、盘符、内部续传目录及通过链接逃出接收根目录的路径。Windows 非法字符和保留名称按安全规则转换，并展示实际结果。
- 支持 0 字节文件。遇到目录/文件同名冲突、磁盘空间不足或无权限时明确报错。

### 4.6 文字消息

接收接口：

```http
POST /api/message
```

请求体：

```json
{"id":"cddc891b-5fbe-4e25-8bb7-333018a4ccea","text":"你好，这是 Windows 发来的消息。"}
```

- id 为 1～64 个字符，只允许 ASCII 字母、数字和 `-`；UUID 字符串可用。
- text 必须是非空白字符串，最多 4000 个 Unicode 字符；保留正文中的换行和正常空格。
- 对端完成本地保存后才返回成功确认：`{"ok":true,"id":"原id"}`。
- 去重键包含来源设备 ID 和消息 ID。相同来源、相同 id、相同正文再次到达，返回成功并可带 `duplicate:true`，不再插入第二条。
- 相同来源与 id 换了正文，返回 HTTP 409。不同来源不能互相覆盖消息。
- 发送失败重试沿用原消息 id；不能每按一次“重试”就生成新 id。
- 聊天记录重启后保留；参考 Mac 保留最近 1000 条，去重也以保留记录为边界。不要宣称无限期全局去重。
- “已送达”表示对方后端确认保存，不是“对方已读”。断网或接收关闭时显示未送达，允许重试。
- 页面正文通过 `textContent` 等纯文本方式展示，不能把聊天文字拼成可执行 HTML。
- 发现对端无 `messages` 能力时提示升级，不要把文本伪装成临时文件冒充聊天。

## 5. 本机页面 API：尽量保持现有前端不变

`kuaichuan-server.py` 提供本机 HTTP/SSE 接口。建议保持这些已有约定，适配 Windows 外壳即可：

| 本机接口 | 用途 |
| --- | --- |
| `GET /api/bootstrap` | 身份、接收状态、偏好、已知设备、消息、历史及任务快照 |
| `GET /api/status` | 托盘轮询使用的精简状态，包含 recv、autoReceive、notices |
| `GET /api/events` | SSE 事件 |
| `POST /api/discover` | 发现设备 |
| `POST /api/send` | 启动文件任务 |
| `POST /api/send/cancel`、`/api/send/retry` | 取消和仅重试未完成项 |
| `POST /api/message/send` | `{text,target,id?}`；异步发送，状态经 SSE 更新 |
| `POST /api/pair-code` | `{code,requestId?}`；必须正确路由到等待中的任务 |
| `POST /api/background` | `{enabled:true/false}`；接收开关与偏好保存 |
| `POST /api/preferences` | 主题、保存目录和 autoReceive 等设置 |
| `POST /api/recv/start`、`/api/recv/stop` | 接收服务控制 |
| `POST /api/pick`、`/api/paste`、`/api/stat` | 原生文件选择、剪贴板文件、路径描述 |
| `POST /api/upload` | 浏览器文件暂存；保留文件组和相对目录 |
| `GET /api/history`、`POST /api/history/clear` | 本机传输历史 |
| `POST /api/reveal` | 定位允许访问的本机历史文件 |

本机 API 的 `target.id` 对应线上名片的 `device_id`，不是要求把线上协议字段改名。目标还包含 addr、name、tls、fp；手动地址条目的 UI ID 可能是合成值，不能将其当成真实设备 ID。

必须保留 Host/Origin 检查和仅回环监听。本机 API 不能开放在 `0.0.0.0`；局域网对等请求应走 TLS 接收器，不应绕过鉴权访问文件选择或任意路径操作。

SSE 事件名称和结构以仓库中 `Bridge`、`native.js`、`app.js` 为准。重要事件包括 `progress`、`send_started`、`send_done`、`need_code`、`code_closed`、`message`、`recv_state`、`recv_file`、`peers_changed`、`history_changed`。

文件任务和聊天可能同时等待配对码，要按 requestId/任务类型处理。取消一个文件任务，不能错误地取消另一条聊天的配对请求。

## 6. 必须替换的 Mac 专用部分

| 当前参考代码 | Windows 适配要求 |
| --- | --- |
| `osascript` 选择文件/文件夹 | Windows 原生对话框或外壳桥；返回真实绝对路径，支持多文件和目录 |
| AppleScript 读取 Finder 剪贴板文件 | Windows 文件剪贴板格式；至少支持 CF_HDROP，不能把普通文字当路径发送 |
| `open -R` | Windows Shell 定位文件，必要时用 `SHOpenFolderAndSelectItems`；正确处理中文、空格和多个文件 |
| Swift/WKWebView 外壳 | Windows 窗口、托盘、主线程调度和关闭/退出生命周期 |
| `SIGUSR1` 栈诊断 | 保留 Windows 可用的日志与故障信息，不依赖该信号 |
| `/tmp/...` 诊断日志 | 用户数据目录下的 logs 或 Windows 临时目录 |
| Finder 的拖放 | 原生文件/文件夹拖入后调用现有 `window.__kcDrop([真实路径])`，或者等价本机接口 |
| `⌘` 快捷键文案 | Windows 显示 Ctrl；聊天 Ctrl+Enter 发送 |

不要用拼接 shell 命令来执行用户文件路径。定位、打开、打包和进程启动应使用结构化参数或 Windows Shell API。

默认数据目录建议为 `%LOCALAPPDATA%\KuaiChuan`，可通过 `--home` 或已有环境变量明确传入后端；下载位置使用 Windows Known Folder 机制，不硬编码本地化的“下载”目录名称。

身份、证书、密钥、授权、偏好、历史和 messages.json 必须在用户数据目录，不写到 Program Files、发布资源目录或 onefile 临时解压目录。版本升级、搬动发布文件夹或重启后身份应保持不变。

如已有 Windows 版身份，先识别旧存储位置，备份并兼容迁移；不要默默覆盖。**不能将 Mac 的身份目录复制给 Windows**，两台机器必须使用各自独立的设备 ID、证书和授权文件。

## 7. 后台运行与进程生命周期

1. 默认按已保存的 autoReceive 设置启动接收器，接收文件和文字共用同一 TLS 服务。
2. 点窗口右上角 X：隐藏到托盘，保留 GUI 宿主、后端和接收器，不调用退出。
3. 托盘提供“打开快传”“后台接收文件与消息”“退出快传”，显示真实接收状态。
4. 隐藏期间收到新文件/消息显示未读数量或明显状态。重新打开后同步快照并清除已查看提示。
5. 只有显式“退出快传”或系统结束会话才结束后端；主动退出尽量清理连接与线程。
6. 后端仍监控宿主异常退出，避免留下占端口的孤儿进程。隐藏窗口不是父进程退出。
7. 实现单实例：第二次双击激活已有窗口，而不是再开一个使用同一身份目录的后端。可使用命名互斥量加本机 IPC。
8. 托盘和 GUI 回调不得阻塞网络循环；文件、消息、接收互不因等待配对码而停摆。
9. 重新打开窗口或 SSE 重连后同步聊天、文件历史、进度与接收状态，不只依靠窗口关闭期间的实时事件。
10. 不要修改系统休眠策略来承诺“永远在线”。睡眠、断网、对方关闭应用时有合理的失败和恢复提示。

登录自启不是本次互通的必要条件；如加开关，默认关闭并由用户选择，不默默写入启动项，也不要把普通桌面应用改装为需要管理员权限的系统服务。

## 8. 打包与依赖要求

- 先交付可运行的 `onedir`，再决定是否做单文件安装包。保留调试日志入口。
- 发布包包含引擎、后端、四个网页文件、图标、必要 Python 依赖和证书生成依赖。
- 安装后运行不能要求用户另装 Python；WebView2 缺失时给出明确的官方安装指引或按正式分发方案处理。
- 使用独立虚拟环境构建，记录精确依赖版本及 Python/Windows 架构。
- 使用冻结程序启动后端时，`sys.executable` 是 EXE，不再是 python.exe。需要在 GUI 入口导入前识别 `--backend` 等参数，转入后端模式，防止递归弹出无数窗口。
- 冻结资源路径与用户数据路径分开解析；保留动态端口 `READY <port>` 握手。
- 正式 GUI 不能依赖有控制台的 stdout/stderr。后端模式若用 stdout 返回 READY，要显式建立有效管道，并将错误写日志。
- 保留 `-B` 或同等禁止往发布资源写入字节码缓存的设置。
- 启动、选择文件和发送时不要调用不存在的 `osascript`、`open`、系统 OpenSSL 或开发机器的绝对路径。
- 防火墙说明按实际网络模式编写；普通运行不默认要求管理员，不以关闭整个防火墙作为解决办法。

期望交付目录示例（可按现有工程调整名称）：

```text
dist/KuaiChuan/KuaiChuan.exe
dist/KuaiChuan/...依赖与资源...
build_windows.ps1
requirements.lock.txt
KuaiChuan.spec
README_Windows.md
TEST_REPORT.md
PROTOCOL_COMPATIBILITY.md
```

## 9. 测试必须实际执行

### 9.1 先跑并移植参考测试

Mac 版自动测试位于 `tests/`。Windows 上需单独执行本机及跨机测试，并记录命令、环境、结果和未通过项。

仓库中测试是迁移起点，并非承诺在 Windows 原样通过。应适配真实的平台差异：

- `Backend.close()` 当前使用 SIGINT；Windows 测试子进程需要采用适当的进程组/控制事件或结束方式。
- 不能把 Mac 的 `open -R` mock 断言直接当作 Windows 定位测试。
- 符号链接测试可能受到 Windows 权限限制；说明前提或明确标记相关子用例跳过，同时保留路径穿越等可执行测试。
- 本机多实例和已运行的旧版可能争用 UDP 端口；隔离测试环境或记录冲突，不要把自动发现断言全部删除。
- JSON 中的路径和 Windows 分隔符、`Path.resolve()`、文件占用释放要按实际行为验证。

### 9.2 Windows—Mac 联机验收表

| 编号 | 必测操作 | 合格标准 |
| --- | --- | --- |
| A1 | Windows 发现 Mac；Mac 发现 Windows | 名称、真实地址、实际端口正确 |
| A2 | 两个方向分别从手动地址首次连接 | 均可成功配对，数据连接不出现空 token 的 401 |
| A3 | 输入错误配对码、取消、再次尝试 | 不冻结接收；可恢复，无错误授权 |
| A4 | 一方首次配对后由另一方直接回传 | 无需再次输入另一份配对码，两个方向 token 正确 |
| F1 | 两个方向发 0 B、1 B、4 MiB 前后边界文件 | 字节数与 SHA-256 相同 |
| F2 | 两个方向发至少一个 100 MiB 以上文件 | 无一次性整文件载入内存，进度与结束态正确 |
| F3 | 中文、空格、子目录、空目录、不同目录下同名文件 | 根目录与层级保留，内容一致，无静默覆盖 |
| F4 | 半途取消、重新打开任务、重试 | 部分数据保留；从接收端 offset 继续 |
| F5 | 批次中一部分完成、一部分失败 | 重试仅处理失败/未完成项，已完成项不重复 |
| F6 | 接收端权限不足/文件被占用/目录冲突 | 给出真实失败信息，可在修复原因后重试 |
| C1 | 双向发送中文、换行和 emoji | 正文无乱码；首次配对后可直接回复 |
| C2 | 在大文件传输过程中双方聊天 | 文件未结束时文字已经到达，接收服务不被阻塞 |
| C3 | 断网或关掉对端后发文字，再恢复重试 | 先未送达、后成功；沿用 id，不重复插入 |
| C4 | 同来源相同 id 重放；同 id 更改正文 | 相同正文确认去重；改变正文返回冲突 |
| C5 | 重启后重放最近已保存的消息 | 记录保留，去重仍生效 |
| C6 | 发送含 HTML 标签的普通文字 | 作为文字展示，不执行脚本 |
| B1 | 点 X 后，从 Mac 向 Windows 发消息和文件 | Windows 无窗口时仍保存，托盘有提示 |
| B2 | Windows 向关闭窗口的 Mac 发消息和文件 | Mac 后台接收，重新打开显示真实记录 |
| B3 | 托盘暂停接收、恢复接收、显式退出 | 行为分别正确；退出后无残留后端占端口 |
| B4 | 重启应用、移动发布目录、再次启动 | 身份/配对/主题/接收目录不丢失 |
| B5 | 第二次双击程序 | 激活原窗口，不重复抢端口或写同一份身份文件 |
| S1 | 未配对请求 message/upload/directory/reciprocal | 拒绝，不写消息或文件 |
| S2 | `..`、绝对路径、盘符、内部 parts 目录、链接逃逸 | 不得写出接收根目录 |
| S3 | 改变已保存对端证书 | 明确拒绝，不能静默信任新证书 |
| U1 | 在资源管理器定位已收到文件、已发源文件 | 路径正确；文件移走后合理提示 |
| U2 | 无开发环境的 Windows 机器启动发布包 | 无 Python/源码路径依赖，无白屏和递归启动 |

每项记录具体结果。没有 Mac 设备可联调时，先完成 Windows 本机双实例与自动测试，把以上跨机项目标为“待 Mac 联调”，不能写“已全部互通”。

## 10. 建议执行顺序与交付报告

1. 盘点旧 Windows 工程，核对参考快照与协议常量，识别旧配置存储位置。
2. 建立 Windows 适配层，先启动真实本机 HTTP 后端并接入现有网页。
3. 确认证书、指纹、UDP 发现、手动地址和双向授权。
4. 验证普通文件、完整目录、取消、续传和仅重试失败项。
5. 接入真正的 message_handler、本地聊天记录和消息去重，完成双向聊天。
6. 实现托盘、隐藏而非退出、后台开关、未读提示和窗口恢复同步。
7. 接入 Windows 文件选择、拖放、剪贴板、定位和持久化目录。
8. 跑自动测试，构建 Windows 发布包，再做打包后测试与 Mac 联调。

最终报告至少说明：做了什么、哪些文件修改过、如何启动和构建、发布物位置、测试命令与结果、跨机验收记录、尚未解决的问题。不要把计划、模拟数据或未执行步骤写成成功结果。

遇到常规实现选择可自行推进；需要外部机器或缺失材料时，先完成不依赖它们的工作，再明确说明剩余验证条件。
