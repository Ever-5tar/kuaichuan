#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
快传 (kuaichuan) · macOS 单文件版
===============================================================================

一、文件类型与格式
------------------
纯 Python 3 源码，单个 UTF-8 文本文件，无二进制、无第三方依赖、无外部资源。
原先分成 protocol / identity / discovery / store / client / server / transfer /
progress / gui / cli 十个模块，已按依赖顺序全部内联在这一个文件里。
可以直接用任何编辑器打开阅读、用 diff 比对、用 grep 检索。

二、功能与任务内容
------------------
在两台电脑之间通过局域网直传文件，不经过任何云服务器。本文件同时包含
「发送端」和「接收端」两种角色，最典型的用法是把这台 Mac 当收件箱：

    · 启动接收端后，本机监听 TCP 47564，并在 UDP 47563 上响应局域网发现；
    · 对方（Windows 上的快传发送端）会发现这台设备，输入本机屏幕上的
      6 位配对码，即可把文件传过来；
    · 传输走 TLS 加密 + 分块上传（4 MiB/块），支持断点续传和 SHA-256 校验。

核心能力：
    · 设备自动发现（UDP 广播 + 组播）
    · 6 位配对码授权，配对一次长期有效
    · 分块传输、断点续传（跨进程有效）、失败自动重试
    · 端到端 SHA-256 校验，传完自动比对
    · 多文件并发、终端实时进度
    · 图形界面（需要 tkinter，macOS 上通常要额外安装）

三、运行方式
------------
推荐命令行调用，三种角色：

    python3 kuaichuan-mac.py serve                 # 当接收端（主用法）
    python3 kuaichuan-mac.py serve --dir ~/收件箱   # 指定保存目录
    python3 kuaichuan-mac.py send 文件 --to MacBook # 当发送端
    python3 kuaichuan-mac.py gui                   # 图形界面（需 tkinter）
    python3 kuaichuan-mac.py --help                # 查看全部命令

双击执行：
    不推荐。chmod +x 之后在 Finder 双击会被 Python Launcher 接管，但不传参数，
    等于只启动、屏幕上看不到配对码。请在「终端」里执行上面的命令。

后台常驻（关掉终端也继续收）：
    nohup python3 kuaichuan-mac.py serve --dir ~/收件箱 > ~/kuaichuan.log 2>&1 &

四、输入参数与数据
------------------
命令行的参数见 `--help`。与运行环境相关的输入有三类：

    1. 配置文件目录：默认 ~/.kuaichuan/，可用环境变量 KUAICHUAN_HOME 覆盖。
       首次运行会自动生成：
           device.json    本机设备 ID 和设备名
           cert.pem/key.pem  自签证书（10 年有效）
           peers.json     我信任的对方设备
           tokens.json    我授权给谁上传
           pair_code.txt  当前配对码与过期时间

    2. 接收目录：`--dir` 指定，默认 ~/Downloads/KuaiChuan，不存在会自动创建。
       未完成的传输暂存在该目录下的 .kuaichuan.parts/。

    3. 网络：不需要任何输入。两台机器在同一局域网即可；
       端口 UDP 47563（发现）、TCP 47564（传输）。

五、预期输出
------------
接收端启动后打印一段状态，关键是配对码：

      kuaichuan 接收端已启动  (macOS)
      设备名   MacBook-Pro    id=3f8a1c22d9e04b17
      地址     192.168.1.7:47564
      保存到   /Users/you/Downloads/KuaiChuan
      加密     TLS 已启用
      指纹     sha256:9c1f...
      配对码   418302   （299 秒内有效）

之后每收到一个文件打印一行：
      [接收] demo.mov (1.8 GB) 来自 192.168.1.7:52144
      [完成] demo.mov  1.8 GB  28.4s  62.1 MB/s

发送端的输出是进度条 + 结果清单，成功/失败逐条列出。

六、错误与提示
--------------
所有错误都打到 stderr 并以非零码退出，便于脚本判断：

    · 端口被占用        OSError: [Errno 48] Address already in use
      → 已有实例在跑；先 `pkill -f kuaichuan-mac.py`，或加 --port 换端口。
    · 打不开图形界面    这个 Python 没有装 tkinter
      → `brew install python-tk`，或改用 serve 命令。
    · 证书生成失败      自签证书生成失败，将使用明文模式
      → 装 `pip3 install cryptography` 可解决；明文模式下传输仍可用，
         但内容不加密（有 token 鉴权）。
    · 未授权 / 配对失败  未授权：需要配对码才能连接该设备
      → 对方需要输入本机显示的 6 位配对码；连续错 5 次会锁定 60 秒。
    · 指纹不一致        对端证书指纹不一致
      → 可能是中间人，也可能是对方重装了系统。确认后 `kc forget <设备>`。
    · macOS 首次运行弹窗  "是否允许 Python 接受传入网络连接"
      → 必须点「允许」，否则对方发现不了这台机器。

七、环境要求
------------
    · Python 3.9 及以上（macOS 自带的 python3 即可；若提示缺少开发者工具，
      按弹窗提示装一次 Xcode Command Line Tools）。
    · 端口 47563/47564 未被占用。
    · 图形界面额外需要 tkinter（`brew install python-tk`）。
    · 可选：`cryptography`，用于生成自签证书；没有则回退调用系统 openssl。

八、安全与隐私
--------------
    · 全程点对点，不经过任何服务器，无账号、无遥测、无上传。
    · TLS 加密，自签证书按指纹校验（首次配对时记住，之后变了直接拒绝）。
    · 未配对的设备只能 ping，不能传文件。
    · 接收端只写 --dir 指定的目录，文件名会被收成单层名，防止目录穿越。

===============================================================================
以下为合并后的实现代码，按依赖顺序排列：protocol、identity、progress、store、client、discovery、server、transfer、gui、cli
===============================================================================
"""


from __future__ import annotations


# =============================================================================
# 模块：protocol
# =============================================================================

"""协议层：常量定义、极简 HTTP/1.1 编解码、错误类型。

设计取舍
--------
* 传输走 TCP + 自实现的极简 HTTP/1.1，不引入任何第三方依赖：
  - HTTP 语义清晰（方法/状态码/Range 式偏移），方便抓包排错；
  - keep-alive 长连接，避免每个 1 MiB 数据块都重新握手（TLS 握手代价高）；
  - 请求体统一按 Content-Length 读取，块大小固定，落盘逻辑简单可靠。
* 发现走 UDP 广播 + 组播，只在局域网内有效，不依赖任何中心服务器。
"""

import json
import urllib.parse
from dataclasses import dataclass, field
from typing import Any

# ---------------------------------------------------------------- 基础常量

APP_NAME = "kuaichuan"
APP_VERSION = "2.0.2"
PROTO_VERSION = 1

#: 发现报文里的魔法字，用于过滤无关的 UDP 流量
DISCOVERY_MAGIC = "kuaichuan"
DISCOVERY_PORT = 47563
DEFAULT_PORT = 47564

#: 单个数据块大小。4 MiB 是吞吐与内存占用、重传粒度的平衡点：
#: 1 MiB 时每块的往返延迟成了瓶颈（回环只能跑到 ~35 MB/s），4 MiB 能跑到网卡上限；
#: 而 4 MiB 在千兆网络上的重传代价只有约 30 ms，断点续传的粒度依然足够细。
CHUNK_SIZE = 4 << 20

#: 单个 HTTP 请求体上限（块大小 * 3 足够，防止恶意超大 body 打爆内存）
MAX_BODY = 3 * CHUNK_SIZE
MAX_HEADER_LINES = 64
MAX_LINE = 8192

#: 普通请求 / 数据块请求的超时
HTTP_TIMEOUT = 30.0
CHUNK_TIMEOUT = 180.0

#: 发现时依次尝试的目标（全局广播 + 回环，回环用于本机自测）
BROADCAST_TARGETS = ("255.255.255.255", "127.0.0.1")
MULTICAST_GROUP = "239.255.43.21"

#: 已知设备超过这么久没联系，视为离线
PEER_STALE_SECONDS = 60 * 60 * 24 * 7

# ---------------------------------------------------------------- 错误类型

class ProtocolError(Exception):
    """报文不符合协议。"""

class HttpError(Exception):
    """业务层要返回给对端的错误。"""

    def __init__(self, status: int, message: str, **extra: Any) -> None:
        super().__init__(message)
        self.status = status
        self.message = message
        self.extra = extra

    def payload(self) -> dict[str, Any]:
        body = {"ok": False, "error": self.message}
        body.update(self.extra)
        return body

class RemoteError(Exception):
    """对端返回了非 2xx 响应。"""

    def __init__(self, status: int, payload: dict[str, Any]) -> None:
        self.status = status
        self.payload = payload
        msg = payload.get("error") or f"HTTP {status}"
        super().__init__(f"{msg} (status={status})")

# ---------------------------------------------------------------- HTTP 编解码

REASON = {
    200: "OK",
    201: "Created",
    204: "No Content",
    400: "Bad Request",
    401: "Unauthorized",
    403: "Forbidden",
    404: "Not Found",
    409: "Conflict",
    413: "Payload Too Large",
    422: "Unprocessable Entity",
    429: "Too Many Requests",
    500: "Internal Server Error",
}

@dataclass
class Request:
    method: str
    target: str
    path: str
    query: dict[str, str] = field(default_factory=dict)
    headers: dict[str, str] = field(default_factory=dict)
    body: bytes = b""
    keep_alive: bool = True

    def header(self, name: str, default: str = "") -> str:
        return self.headers.get(name.lower(), default)

    def json(self) -> dict[str, Any]:
        if not self.body:
            return {}
        try:
            data = json.loads(self.body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise HttpError(400, "invalid_json") from exc
        if not isinstance(data, dict):
            raise HttpError(400, "json_object_expected")
        return data

def parse_target(target: str) -> tuple[str, dict[str, str]]:
    parsed = urllib.parse.urlsplit(target)
    path = urllib.parse.unquote(parsed.path) or "/"
    query = dict(urllib.parse.parse_qsl(parsed.query, keep_blank_values=True))
    return path, query

async def read_request(reader, max_body: int = MAX_BODY) -> Request | None:
    """读一个完整请求。连接正常关闭时返回 None。"""
    line = await reader.readline()
    if not line:
        return None
    if len(line) > MAX_LINE:
        raise ProtocolError("request line too long")

    try:
        text = line.decode("latin-1").strip()
    except UnicodeDecodeError as exc:  # pragma: no cover - latin-1 不会失败
        raise ProtocolError("bad request line") from exc

    parts = text.split()
    if len(parts) < 2:
        raise ProtocolError(f"bad request line: {text!r}")
    method, target = parts[0].upper(), parts[1]

    headers: dict[str, str] = {}
    for _ in range(MAX_HEADER_LINES):
        raw = await reader.readline()
        if not raw:
            raise ProtocolError("unexpected eof in headers")
        if raw in (b"\r\n", b"\n"):
            break
        try:
            key, value = raw.decode("latin-1").split(":", 1)
        except ValueError as exc:
            raise ProtocolError("bad header line") from exc
        headers[key.strip().lower()] = value.strip()
    else:
        raise ProtocolError("too many headers")

    try:
        length = int(headers.get("content-length", "0") or "0")
    except ValueError as exc:
        raise ProtocolError("bad content-length") from exc
    if length < 0 or length > max_body:
        raise HttpError(413, "body_too_large", limit=max_body)

    body = await reader.readexactly(length) if length else b""

    path, query = parse_target(target)
    connection = headers.get("connection", "").lower()
    http11 = len(parts) > 2 and parts[2].upper() == "HTTP/1.1"
    keep_alive = connection != "close" if connection else http11

    return Request(method, target, path, query, headers, body, keep_alive)

async def write_response(
    writer,
    status: int = 200,
    payload: Any = None,
    keep_alive: bool = True,
) -> None:
    if isinstance(payload, (bytes, bytearray)):
        body = bytes(payload)
        ctype = "application/octet-stream"
    elif payload is None:
        body = b""
        ctype = "application/json; charset=utf-8"
    else:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        ctype = "application/json; charset=utf-8"

    head = (
        f"HTTP/1.1 {status} {REASON.get(status, 'OK')}\r\n"
        f"Content-Type: {ctype}\r\n"
        f"Content-Length: {len(body)}\r\n"
        f"Server: {APP_NAME}/{APP_VERSION}\r\n"
        f"Connection: {'keep-alive' if keep_alive else 'close'}\r\n"
        "\r\n"
    )
    writer.write(head.encode("latin-1") + body)
    await writer.drain()

async def read_response(reader) -> tuple[int, dict[str, str], bytes]:
    line = await reader.readline()
    if not line:
        raise ConnectionError("connection closed by peer")
    parts = line.decode("latin-1").strip().split()
    if len(parts) < 2:
        raise ProtocolError(f"bad status line: {line!r}")
    try:
        status = int(parts[1])
    except ValueError as exc:
        raise ProtocolError("bad status code") from exc

    headers: dict[str, str] = {}
    for _ in range(MAX_HEADER_LINES):
        raw = await reader.readline()
        if not raw:
            raise ConnectionError("eof in response headers")
        if raw in (b"\r\n", b"\n"):
            break
        key, _, value = raw.decode("latin-1").partition(":")
        headers[key.strip().lower()] = value.strip()

    length = int(headers.get("content-length", "0") or "0")
    body = await reader.readexactly(length) if length else b""
    return status, headers, body

def decode_json(body: bytes) -> dict[str, Any]:
    if not body:
        return {}
    try:
        data = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return {"raw": body[:200].decode("latin-1", "replace")}
    return data if isinstance(data, dict) else {"data": data}

# ---------------------------------------------------------------- 格式化助手

def human_size(num: float) -> str:
    units = ("B", "KB", "MB", "GB", "TB")
    value = float(num)
    for unit in units:
        if value < 1024 or unit == units[-1]:
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} TB"

def human_speed(bps: float) -> str:
    return f"{human_size(bps)}/s"

def set_nodelay(writer) -> None:
    """关掉 Nagle 算法。

    这是请求-响应严格交替的协议：客户端发完一块必须等响应才发下一块。Nagle 会把
    小包攒着等 ACK，再叠加对端的延迟 ACK，在真实网络（RTT 较大的 Wi-Fi）上很容易
    出现几十毫秒的固定卡顿。本机回环测不出差异，但跨设备时值得默认打开。
    """
    import socket as _socket

    try:
        sock = writer.get_extra_info("socket")
        if sock is not None:
            sock.setsockopt(_socket.IPPROTO_TCP, _socket.TCP_NODELAY, 1)
    except (OSError, AttributeError):
        pass


# =============================================================================
# 模块：identity
# =============================================================================

"""设备身份、自签证书与信任关系（TOFU + 配对码）。

安全模型
--------
1. 每台设备首次运行时生成一个稳定的 device_id（随机 128 bit）和一张自签证书。
2. 握手用 TLS（自签证书无法走 CA 校验），客户端改为校验 **证书指纹**（TOFU）：
   首次配对时把对端指纹记下来，之后每次连接都比对，指纹变了直接拒绝。
3. 配对需要人工输入 6 位配对码（带有效期 + 失败限速），成功后签发长期 token。
   未持有 token 的设备只能 ping，不能上传。
"""

import hashlib
import json
import os
import platform
import secrets
import shutil
import socket
import ssl
import subprocess
import sys
import time
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Any

def _chmod_600(path: Path) -> None:
    try:
        if os.name != "nt":
            path.chmod(0o600)
    except OSError:
        pass

def default_base_dir() -> Path:
    env = os.environ.get("KUAICHUAN_HOME")
    if env:
        return Path(env).expanduser()
    return Path.home() / ".kuaichuan"

def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()

@dataclass
class DeviceInfo:
    """一台设备的公开名片，用于发现与展示。"""

    device_id: str
    name: str
    platform: str
    port: int = DEFAULT_PORT
    tls: bool = True
    fp: str = ""
    addr: str = ""
    version: str = APP_VERSION

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "DeviceInfo":
        known = {f for f in cls.__dataclass_fields__}
        return cls(**{k: v for k, v in data.items() if k in known})

    def short_fp(self) -> str:
        return self.fp.replace("sha256:", "")[:16]

def _identity_locked(method):
    def locked(self, *args, **kwargs):
        with self._identity_lock:
            return method(self, *args, **kwargs)
    return locked


class Identity:
    """本机身份的持久化封装。"""

    def __init__(self, base: Path | None = None) -> None:
        import threading
        self._identity_lock = threading.RLock()
        self.base = Path(base).expanduser() if base else default_base_dir()
        self.base.mkdir(parents=True, exist_ok=True)
        self._device_file = self.base / "device.json"
        self._peers_file = self.base / "peers.json"
        self._tokens_file = self.base / "tokens.json"
        self.cert_path = self.base / "cert.pem"
        self.key_path = self.base / "key.pem"

        self._device = self._load_device()
        self._peers: dict[str, dict[str, Any]] = self._load_json(self._peers_file, {})
        self._tokens: dict[str, dict[str, Any]] = self._load_json(self._tokens_file, {})
        self._fp: str | None = None

    # ------------------------------------------------------------ 基础属性

    @property
    def device_id(self) -> str:
        return self._device["device_id"]

    @property
    def name(self) -> str:
        return self._device["name"]

    @property
    def platform(self) -> str:
        return sys.platform

    @_identity_locked
    def rename(self, name: str) -> None:
        name = name.strip()
        if not name:
            raise ValueError("设备名不能为空")
        self._device["name"] = name[:64]
        self._save_json(self._device_file, self._device)

    def info(self) -> DeviceInfo:
        return DeviceInfo(
            device_id=self.device_id,
            name=self.name,
            platform=self.platform,
            port=getattr(self, "_listen_port", DEFAULT_PORT),
            tls=self.cert_ready,
            fp=self.fingerprint or "",
        )

    # ------------------------------------------------------------ 设备档案

    def _load_device(self) -> dict[str, Any]:
        data = self._load_json(self._device_file, {})
        if not data.get("device_id"):
            data = {
                "device_id": secrets.token_hex(8),
                "name": self._default_name(),
                "created": int(time.time()),
            }
            self._save_json(self._device_file, data)
        return data

    @staticmethod
    def _default_name() -> str:
        host = socket.gethostname()
        # 去掉 .local / .lan 之类的后缀，只留主机名前段
        host = host.split(".")[0][:32] or "device"
        return host

    # ------------------------------------------------------------ 证书

    @property
    def cert_ready(self) -> bool:
        return self.cert_path.exists() and self.key_path.exists()

    @property
    def fingerprint(self) -> str | None:
        """本机证书的 SHA-256 指纹，格式 `sha256:<hex>`。"""
        if self._fp is not None:
            return self._fp
        if not self.cert_ready:
            return None
        try:
            pem = self.cert_path.read_text(encoding="ascii")
            der = ssl.PEM_cert_to_DER_cert(pem)
        except (OSError, ValueError):
            return None
        self._fp = "sha256:" + sha256_hex(der)
        return self._fp

    @_identity_locked
    def ensure_cert(self) -> bool:
        """确保证书存在。生成失败返回 False（调用方降级为明文模式）。"""
        if self.cert_ready and self.fingerprint:
            return True
        try:
            self._generate_cert()
        except Exception as exc:  # 生成失败不应让程序崩溃
            print(f"[warn] 自签证书生成失败，将使用明文模式：{exc}", file=sys.stderr)
            return False
        self._fp = None
        return self.cert_ready and self.fingerprint is not None

    def _generate_cert(self) -> None:
        try:
            self._generate_cert_cryptography()
        except ImportError:
            self._generate_cert_openssl()

    def _generate_cert_cryptography(self) -> None:
        import datetime

        from cryptography import x509
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import rsa
        from cryptography.x509.oid import NameOID

        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        common_name = f"kuaichuan-{self.device_id}"
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, common_name)])
        now = datetime.datetime.now(datetime.timezone.utc)

        cert = (
            x509.CertificateBuilder()
            .subject_name(name)
            .issuer_name(name)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(days=1))
            .not_valid_after(now + datetime.timedelta(days=3650))
            .add_extension(
                x509.BasicConstraints(ca=False, path_length=None), critical=True
            )
            .add_extension(
                x509.SubjectAlternativeName(
                    [
                        x509.DNSName("localhost"),
                        x509.DNSName(socket.gethostname() or "localhost"),
                        x509.IPAddress(__import__("ipaddress").ip_address("127.0.0.1")),
                    ]
                ),
                critical=False,
            )
            .sign(key, hashes.SHA256())
        )

        self.key_path.write_bytes(
            key.private_bytes(
                encoding=serialization.Encoding.PEM,
                format=serialization.PrivateFormat.TraditionalOpenSSL,
                encryption_algorithm=serialization.NoEncryption(),
            )
        )
        self.cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
        _chmod_600(self.key_path)

    def _generate_cert_openssl(self) -> None:
        """没有 cryptography 时退回 openssl CLI。"""
        openssl = shutil.which("openssl")
        if not openssl:
            raise RuntimeError("既没有 cryptography 也没有 openssl，无法建立加密通道")

        conf = self.base / "openssl.cnf"
        conf.write_text(
            "[req]\n"
            "distinguished_name = dn\n"
            "x509_extensions = v3\n"
            "prompt = no\n"
            "[dn]\n"
            f"CN = kuaichuan-{self.device_id}\n"
            "[v3]\n"
            "basicConstraints = critical,CA:FALSE\n"
            "keyUsage = critical,digitalSignature,keyEncipherment\n"
            "extendedKeyUsage = serverAuth\n"
            "subjectAltName = DNS:localhost,IP:127.0.0.1\n",
            encoding="utf-8",
        )
        cmd = [
            openssl, "req", "-x509", "-newkey", "rsa:2048", "-sha256",
            "-nodes", "-days", "3650",
            "-keyout", str(self.key_path),
            "-out", str(self.cert_path),
            "-config", str(conf),
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True)
        if proc.returncode != 0:
            raise RuntimeError(proc.stderr.strip() or "openssl 生成证书失败")
        conf.unlink(missing_ok=True)
        _chmod_600(self.key_path)

    def server_ssl_context(self) -> ssl.SSLContext | None:
        if not self.cert_ready:
            return None
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.minimum_version = ssl.TLSVersion.TLSv1_2
        ctx.load_cert_chain(certfile=str(self.cert_path), keyfile=str(self.key_path))
        return ctx

    # ------------------------------------------------------------ 已知设备（客户端侧）

    @property
    def peers(self) -> dict[str, dict[str, Any]]:
        return self._peers

    def get_peer(self, device_id: str) -> dict[str, Any] | None:
        return self._peers.get(device_id)

    @_identity_locked
    def remember_peer(self, info: DeviceInfo, token: str | None = None) -> None:
        record = self._peers.get(info.device_id, {})
        record.update(
            {
                "name": info.name,
                "platform": info.platform,
                "fp": info.fp or record.get("fp", ""),
                "addr": info.addr or record.get("addr", ""),
                "port": info.port,
                "last_seen": int(time.time()),
            }
        )
        if token:
            record["token"] = token
            record["paired_at"] = int(time.time())
        self._peers[info.device_id] = record
        self._save_json(self._peers_file, self._peers)

    def peer_token(self, device_id: str) -> str | None:
        peer = self._peers.get(device_id) or {}
        return peer.get("token")

    def forget_peer(self, device_id: str) -> bool:
        if device_id in self._peers:
            del self._peers[device_id]
            self._save_json(self._peers_file, self._peers)
            return True
        return False

    # ------------------------------------------------------------ 已授权设备（服务端侧）

    @_identity_locked
    def issue_token(self, device_id: str, name: str, fp: str = "") -> str:
        token = secrets.token_urlsafe(32)
        self._tokens[device_id] = {
            "token": token,
            "name": name,
            "fp": fp,
            "issued_at": int(time.time()),
        }
        self._save_json(self._tokens_file, self._tokens)
        return token

    @_identity_locked
    def reply_token(self, info: DeviceInfo) -> str:
        record = self._tokens.get(info.device_id, {})
        if record.get("token") and record.get("fp") == info.fp:
            return record["token"]
        return self.issue_token(info.device_id, info.name, info.fp)

    def check_token(self, device_id: str, token: str) -> bool:
        record = self._tokens.get(device_id)
        if not record:
            return False
        return secrets.compare_digest(record.get("token", ""), token or "")

    @_identity_locked
    def revoke_token(self, device_id: str) -> bool:
        if device_id in self._tokens:
            del self._tokens[device_id]
            self._save_json(self._tokens_file, self._tokens)
            return True
        return False

    @property
    def authorized_devices(self) -> dict[str, dict[str, Any]]:
        return self._tokens

    # ------------------------------------------------------------ 小工具

    @staticmethod
    def _load_json(path: Path, default: Any) -> Any:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return dict(default) if isinstance(default, dict) else default
        return data if isinstance(data, type(default)) else default

    @staticmethod
    def _save_json(path: Path, data: Any) -> None:
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, path)
        _chmod_600(path)

def platform_name(code: str) -> str:
    """把 sys.platform 一类的代号翻译成人话，用于发现列表展示。"""
    return {"win32": "Windows", "darwin": "macOS", "linux": "Linux"}.get(
        code or "", code or "unknown"
    )

def platform_label() -> str:
    """当前平台的可读名称。"""
    return platform_name(sys.platform)


# =============================================================================
# 模块：progress
# =============================================================================

"""终端进度显示：多文件并行时的总览 + 每文件进度条。

只用标准库和 ANSI 转义（Windows 10+ 的 conhost / Windows Terminal、macOS 的
Terminal / iTerm 都支持）。非 TTY 环境（重定向到文件、CI）自动降级为纯日志。
"""

import shutil
import sys
import time
from collections import deque
from dataclasses import dataclass, field
from typing import IO

BAR_WIDTH = 22
MAX_FILE_ROWS = 4

def make_bar(fraction: float, width: int = BAR_WIDTH) -> str:
    fraction = max(0.0, min(1.0, fraction))
    filled = int(fraction * width)
    if filled >= width:
        return "[" + "=" * width + "]"
    if filled == 0:
        return "[" + " " * width + "]"
    return "[" + "=" * (filled - 1) + ">" + " " * (width - filled) + "]"

class SpeedMeter:
    """滑动窗口测速，避免瞬时抖动导致数字乱跳。"""

    def __init__(self, window: float = 3.0) -> None:
        self.window = window
        self._samples: deque[tuple[float, int]] = deque()
        self._total = 0

    def add(self, nbytes: int) -> None:
        now = time.monotonic()
        self._total += nbytes
        self._samples.append((now, self._total))
        while len(self._samples) > 2 and now - self._samples[0][0] > self.window:
            self._samples.popleft()

    def speed(self) -> float:
        if len(self._samples) < 2:
            return 0.0
        (t0, b0), (t1, b1) = self._samples[0], self._samples[-1]
        dt = t1 - t0
        return (b1 - b0) / dt if dt > 0 else 0.0

@dataclass
class Row:
    key: str
    name: str
    size: int
    done: int = 0
    status: str = "waiting"  # waiting / running / done / failed
    detail: str = ""
    meter: SpeedMeter = field(default_factory=SpeedMeter)

class ProgressUI:
    def __init__(self, stream: IO[str] | None = None, enabled: bool | None = None) -> None:
        self.stream = stream or sys.stdout
        if enabled is None:
            enabled = bool(getattr(self.stream, "isatty", lambda: False)())
        self.enabled = enabled and shutil.get_terminal_size((80, 24)).columns >= 50
        self.rows: dict[str, Row] = {}
        self.total_size = 0
        self.started = time.monotonic()
        self._drawn_lines = 0
        self._log_queue: list[str] = []
        self._last_render = 0.0
        self._closed = False

    # ------------------------------------------------------------ 注册

    def add(self, key: str, name: str, size: int) -> Row:
        row = Row(key=key, name=name, size=size)
        self.rows[key] = row
        self.total_size += size
        return row

    def begin(self, key: str, resumed_from: int = 0) -> None:
        row = self.rows.get(key)
        if row:
            row.status = "running"
            row.done = max(row.done, resumed_from)
            if resumed_from:
                row.detail = f"续传自 {human_size(resumed_from)}"

    def advance(self, key: str, nbytes: int) -> None:
        row = self.rows.get(key)
        if row:
            row.done += nbytes
            row.meter.add(nbytes)

    def note(self, key: str, message: str) -> None:
        row = self.rows.get(key)
        if row:
            row.status = "running"
            row.detail = message

    def finish(self, key: str, ok: bool, detail: str = "") -> None:
        row = self.rows.get(key)
        if row:
            row.status = "done" if ok else "failed"
            row.detail = detail
            if ok:
                row.done = row.size

    def log(self, message: str) -> None:
        """在进度区上方插入一行不会被刷掉的输出。"""
        if self.enabled and not self._closed:
            self._erase()
            self.stream.write(message + "\n")
            self.stream.flush()
            self._drawn_lines = 0
        else:
            self.stream.write(message + "\n")
            self.stream.flush()

    # ------------------------------------------------------------ 渲染

    def _totals(self) -> tuple[int, int, int]:
        done = sum(r.done for r in self.rows.values())
        total = sum(r.size for r in self.rows.values())
        finished = sum(1 for r in self.rows.values() if r.status in ("done", "failed"))
        return done, total, finished

    def _lines(self) -> list[str]:
        done, total, finished = self._totals()
        frac = (done / total) if total else 1.0
        elapsed = max(time.monotonic() - self.started, 0.001)
        speed = done / elapsed
        head = (
            f"{make_bar(frac)} {frac * 100:5.1f}%  "
            f"{human_size(done)} / {human_size(total)}  "
            f"{human_speed(speed)}  {finished}/{len(self.rows)} 个文件"
        )
        lines = [head]

        active = [r for r in self.rows.values() if r.status in ("running", "failed")]
        active.sort(key=lambda r: (r.status != "running", r.name))
        for row in active[:MAX_FILE_ROWS]:
            sub = (row.done / row.size) if row.size else 1.0
            speed = row.meter.speed() if row.status == "running" else 0.0
            tail = row.detail or (human_speed(speed) if speed > 0 else "")
            name = row.name if len(row.name) <= 28 else row.name[:12] + "..." + row.name[-13:]
            lines.append(
                f"  {'x' if row.status == 'failed' else '-'} {name:<30} "
                f"{make_bar(sub, 14)} {sub * 100:5.1f}%  "
                f"{human_size(row.done)}/{human_size(row.size)}  {tail}"
            )

        hidden = len(active) - MAX_FILE_ROWS
        if hidden > 0:
            lines.append(f"  ... 还有 {hidden} 个进行中")

        while len(lines) < 1 + MAX_FILE_ROWS:
            lines.append("")
        return lines

    def _erase(self) -> None:
        if self._drawn_lines:
            self.stream.write(f"\x1b[{self._drawn_lines}A")
        for _ in range(self._drawn_lines):
            self.stream.write("\x1b[2K\n")
        if self._drawn_lines:
            self.stream.write(f"\x1b[{self._drawn_lines}A")

    def render(self, force: bool = False) -> None:
        if not self.enabled or self._closed:
            return
        now = time.monotonic()
        if not force and now - self._last_render < 0.1:
            return
        self._last_render = now

        lines = self._lines()
        buf: list[str] = []
        if self._drawn_lines:
            buf.append(f"\x1b[{self._drawn_lines}A")
        for line in lines:
            buf.append("\x1b[2K" + line + "\n")
        self._drawn_lines = len(lines)
        self.stream.write("".join(buf))
        self.stream.flush()

    def close(self) -> None:
        if self._closed:
            return
        self.render(force=True)
        if self.enabled and self._drawn_lines:
            self.stream.write(f"\x1b[{self._drawn_lines}A")
            for _ in range(self._drawn_lines):
                self.stream.write("\x1b[2K\n")
            self.stream.write(f"\x1b[{self._drawn_lines}A")
            self.stream.flush()
        self._closed = True

class NullUI(ProgressUI):
    """完全静默，用于 --quiet 或测试。"""

    def __init__(self) -> None:
        super().__init__(stream=sys.stdout, enabled=False)

    def log(self, message: str) -> None:
        pass


# =============================================================================
# 模块：store
# =============================================================================

"""接收端存储层：分块落盘、断点续传、完整性校验、重名去重。

断点续传的核心
--------------
服务端不记录"我到哪了"这种东西在内存里 —— 而是用**磁盘上的 .part 文件长度**作为
唯一的真相来源。进程崩溃、断电、重启之后，长度依然准确，所以续传天然是跨会话的。

为了让偏移可预测，每次 init/append 结束后都把 part 长度对齐到 CHUNK_SIZE 的整数倍：
如果上次在块中途断开（只写了一半），就把这半块截掉，客户端从未对齐处重发。
这样"已确认偏移"永远是块的边界，客户端只需 seek 后再传。
"""

import hashlib
import json
import os
import re
import shutil
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

#: 断点文件超过这个时间没动静，启动时清理
STALE_PART_SECONDS = 7 * 24 * 3600

_ILLEGAL = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED_WIN = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}

def safe_name(name: str) -> str:
    """把对端传来的文件名收敛成安全的单层文件名。

    防目录穿越是这里的第一优先级：无论对端发什么，最终都只能落在接收目录之下。
    """
    raw = (name or "").replace("\\", "/")
    base = raw.rsplit("/", 1)[-1]
    base = _ILLEGAL.sub("_", base).strip().rstrip(". ")
    if not base:
        base = f"file-{int(time.time())}"
    if os.name == "nt":
        stem = base.split(".", 1)[0].upper()
        if stem in _RESERVED_WIN:
            base = f"_{base}"
    if len(base) > 180:
        stem, dot, ext = base.rpartition(".")
        if dot and len(ext) <= 16:
            base = stem[: 180 - len(ext) - 1] + "." + ext
        else:
            base = base[:180]
    return base

def unique_path(directory: Path, name: str) -> Path:
    """处理重名：foo.zip -> foo (1).zip -> foo (2).zip"""
    candidate = directory / name
    if not candidate.exists():
        return candidate
    stem, dot, ext = name.rpartition(".")
    if not dot or len(ext) > 16:
        stem, ext, dot = name, "", ""
    suffix = f".{ext}" if dot else ""
    for index in range(1, 10000):
        candidate = directory / f"{stem} ({index}){suffix}"
        if not candidate.exists():
            return candidate
    raise HttpError(500, "too_many_duplicates", name=name)

def hash_file(path: Path, bufsize: int = 1 << 20) -> tuple[str, int, float]:
    """流式算 SHA-256，顺便返回字节数和耗时。大文件不吃内存。"""
    digest = hashlib.sha256()
    total = 0
    start = time.perf_counter()
    with path.open("rb") as fh:
        while True:
            block = fh.read(bufsize)
            if not block:
                break
            digest.update(block)
            total += len(block)
    return digest.hexdigest(), total, time.perf_counter() - start

@dataclass
class SessionInfo:
    upload_id: str
    name: str
    size: int
    offset: int

def safe_relative_name(name: str) -> str:
    """允许相对目录层级，拒绝绝对路径、上级跳转和内部续传目录。"""
    raw = str(name).replace("\\", "/")
    parts = raw.split("/")
    if (not raw or raw.startswith("/") or re.match(r"^[A-Za-z]:", raw)
            or any(part in ("", ".", "..") or part.casefold() == ".kuaichuan.parts" for part in parts)):
        raise HttpError(400, "invalid_relative_path")
    clean = [safe_name(part) for part in parts]
    if any(part.casefold() == ".kuaichuan.parts" for part in clean):
        raise HttpError(400, "invalid_relative_path")
    return "/".join(clean)


class ReceiveStore:
    def __init__(self, root: Path) -> None:
        self.root = Path(root).expanduser()
        self.parts = self.root / ".kuaichuan.parts"
        self.stopped = threading.Event()
        self._sessions_lock = threading.RLock()
        self.root.mkdir(parents=True, exist_ok=True)
        self.parts.mkdir(parents=True, exist_ok=True)

    def destination(self, name: str) -> Path:
        relative = safe_relative_name(name)
        root = self.root.resolve()
        target = (root / relative).resolve()
        if root not in target.parents:
            raise HttpError(400, "path_outside_receive_directory")
        return target

    def mkdir(self, name: str) -> dict[str, Any]:
        target = self.destination(name)
        target.mkdir(parents=True, exist_ok=True)
        return {"ok": True, "path": str(target), "name": target.relative_to(self.root.resolve()).as_posix(), "size": 0, "dir": True}

    # ------------------------------------------------------------ 会话标识

    @staticmethod
    def make_upload_id(device_id: str, name: str, size: int, mtime_ns: int) -> str:
        """用「来源设备 + 文件名 + 大小 + 修改时间」派生 ID。

        这四者任一变化都会得到不同的 ID，因此"发送中被修改的文件"不会被错误续传。
        故意**不**用文件内容哈希：几十 GB 的文件在开传前先读一遍算哈希，体验太差。
        """
        key = f"{device_id}\n{name}\n{size}\n{mtime_ns}".encode("utf-8")
        return hashlib.sha256(key).hexdigest()[:20]

    def _part_path(self, upload_id: str) -> Path:
        if not re.fullmatch(r"[0-9a-f]{20}", upload_id or ""):
            raise HttpError(400, "invalid_upload_id")
        return self.parts / f"{upload_id}.part"

    def _meta_path(self, upload_id: str) -> Path:
        return self.parts / f"{upload_id}.json"

    # ------------------------------------------------------------ 生命周期

    def init(
        self, device_id: str, name: str, size: int, mtime_ns: int
    ) -> SessionInfo:
        with self._sessions_lock:
            return self._init(device_id, name, size, mtime_ns)

    def _init(self, device_id: str, name: str, size: int, mtime_ns: int) -> SessionInfo:
        clean = safe_relative_name(name)
        self.destination(clean)
        if size < 0:
            raise HttpError(400, "invalid_size")
        # 目录可能在运行期被外部清理掉，每次进来都补一次
        self.root.mkdir(parents=True, exist_ok=True)
        self.parts.mkdir(parents=True, exist_ok=True)
        upload_id = self.make_upload_id(device_id, clean, size, mtime_ns)
        part = self._part_path(upload_id)
        meta_path = self._meta_path(upload_id)

        # 每次恢复都从本次请求重建说明，避免异常退出后只剩分块。
        current = part.stat().st_size if part.exists() else 0
        if current > size:
            part.unlink()
            current = 0
        Identity._save_json(meta_path, {
            "name": clean, "size": size, "mtime_ns": mtime_ns,
            "device_id": device_id, "created": int(time.time()),
        })
        part.touch(exist_ok=True)

        # 把可能存在的半块截掉，让偏移回到块边界
        aligned = current - (current % CHUNK_SIZE)
        if aligned != current:
            with part.open("r+b") as fh:
                fh.truncate(aligned)
            current = aligned

        return SessionInfo(upload_id, clean, size, current)

    def append(self, upload_id: str, offset: int, data: bytes) -> int:
        part = self._part_path(upload_id)
        if not part.exists():
            raise HttpError(404, "session_not_found", upload_id=upload_id)

        size = part.stat().st_size
        if offset != size:
            # 偏移不一致：告诉对端服务端的真实位置，让它从那继续（这是重试的关键）
            raise HttpError(409, "offset_mismatch", offset=size)

        with part.open("ab") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        return size + len(data)

    def finish(self, upload_id: str, expect_sha256: str | None = None) -> dict[str, Any]:
        part = self._part_path(upload_id)
        meta_path = self._meta_path(upload_id)
        if not part.exists():
            raise HttpError(404, "session_not_found", upload_id=upload_id)

        meta = Identity._load_json(meta_path, {})
        try:
            name = safe_relative_name(meta["name"])
            expected_size = int(meta["size"])
            expected_id = self.make_upload_id(meta["device_id"], name, expected_size, int(meta["mtime_ns"]))
        except (KeyError, TypeError, ValueError):
            raise HttpError(409, "invalid_session_metadata")
        if expected_id != upload_id or expected_size < 0:
            raise HttpError(409, "invalid_session_metadata")
        actual_size = part.stat().st_size

        if actual_size != expected_size:
            raise HttpError(
                422,
                "size_mismatch",
                expected=expected_size,
                actual=actual_size,
            )

        if expect_sha256:
            digest, _, _ = hash_file(part)
            if digest.lower() != expect_sha256.lower():
                part.unlink(missing_ok=True)
                meta_path.unlink(missing_ok=True)
                raise HttpError(
                    422,
                    "checksum_mismatch",
                    expected=expect_sha256.lower(),
                    actual=digest,
                )

        destination = self.destination(name)
        destination.parent.mkdir(parents=True, exist_ok=True)
        # 用独占创建预留文件名，避免并发完成时覆盖另一个刚收到的文件。
        while True:
            target = unique_path(destination.parent, destination.name)
            try:
                with target.open("xb"):
                    pass
                break
            except FileExistsError:
                continue
        try:
            if self.stopped.is_set():
                raise HttpError(503, "receiver_stopped")
            os.replace(part, target)
        except BaseException:
            target.unlink(missing_ok=True)
            raise
        meta_path.unlink(missing_ok=True)

        try:
            mtime_ns = int(meta.get("mtime_ns") or 0)
            if mtime_ns > 0:
                os.utime(target, ns=(mtime_ns, mtime_ns))
        except OSError:
            pass

        return {
            "ok": True,
            "path": str(target),
            "name": target.relative_to(self.root.resolve()).as_posix(),
            "size": actual_size,
        }

    def abort(self, upload_id: str) -> bool:
        part = self._part_path(upload_id)
        existed = part.exists()
        part.unlink(missing_ok=True)
        self._meta_path(upload_id).unlink(missing_ok=True)
        return existed

    # ------------------------------------------------------------ 维护

    def pending_sessions(self) -> list[dict[str, Any]]:
        """列出可以续传的会话，用于 `serve --list-pending` 之类的展示。"""
        out: list[dict[str, Any]] = []
        for meta_path in sorted(self.parts.glob("*.json")):
            try:
                meta = json.loads(meta_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            upload_id = meta_path.stem
            part = self._part_path(upload_id)
            if not part.exists():
                continue
            out.append(
                {
                    "upload_id": upload_id,
                    "name": meta.get("name"),
                    "size": meta.get("size"),
                    "received": part.stat().st_size,
                }
            )
        return out

    def purge_stale(self, max_age: float = STALE_PART_SECONDS) -> int:
        cutoff = time.time() - max_age
        removed = 0
        with self._sessions_lock:
            ids = {p.stem for p in self.parts.iterdir()
                   if p.suffix in (".part", ".json") and re.fullmatch(r"[0-9a-f]{20}", p.stem)}
            for uid in ids:
                files = [self._part_path(uid), self._meta_path(uid)]
                try:
                    if any(p.exists() and p.stat().st_mtime >= cutoff for p in files):
                        continue
                    for path in files:
                        if path.exists():
                            path.unlink()
                            removed += 1
                except OSError:
                    continue
        return removed


# =============================================================================
# 模块：client
# =============================================================================

"""发送端：TLS 长连接、配对握手、单文件分块上传（含断点续传与重试）。

断点续传由**服务端**驱动：客户端每次（包括重连后）都先调 init 问到 `offset`，
再从该位置读文件继续传。这样即使 sender 进程被杀掉重启，重新执行同一条命令也能接着传。
"""

import asyncio
import hashlib
import json
import ssl
import time
from pathlib import Path
from typing import Any, Callable

class FingerprintMismatch(Exception):
    """对端证书指纹与首次配对时记录的不一致（可能是中间人，也可能重装了系统）。"""

class NotAuthorized(Exception):
    """设备未配对。"""

# ---------------------------------------------------------------- 连接

class Connection:
    """一条到接收端的 HTTP keep-alive 连接。"""

    def __init__(
        self,
        host: str,
        port: int,
        *,
        tls: bool = True,
        expected_fp: str = "",
        token: str = "",
        device_id: str = "",
    ) -> None:
        self.host = host
        self.port = port
        self.tls = tls
        self.expected_fp = expected_fp
        self.token = token
        self.device_id = device_id
        self.peer_fp = ""
        self._reader: asyncio.StreamReader | None = None
        self._writer: asyncio.StreamWriter | None = None

    async def open(self, timeout: float = 10.0) -> "Connection":
        ctx = None
        if self.tls:
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            ctx.check_hostname = False
            ctx.verify_mode = ssl.CERT_NONE  # 自签证书，改为手工比对指纹
            ctx.minimum_version = ssl.TLSVersion.TLSv1_2

        self._reader, self._writer = await asyncio.wait_for(
            asyncio.open_connection(
                self.host, self.port, ssl=ctx, server_hostname="kuaichuan"
            ),
            timeout=timeout,
        )
        set_nodelay(self._writer)

        if ctx is not None:
            ssl_object = self._writer.get_extra_info("ssl_object")
            der = ssl_object.getpeercert(binary_form=True) if ssl_object else None
            if not der:
                await self.close()
                raise ConnectionError("TLS 握手未取得对端证书")
            self.peer_fp = "sha256:" + sha256_hex(der)
            if self.expected_fp and self.peer_fp != self.expected_fp:
                await self.close()
                raise FingerprintMismatch(
                    f"对端证书指纹不一致\n  期望 {self.expected_fp}\n  实际 {self.peer_fp}"
                )
        return self

    async def close(self) -> None:
        if self._writer is not None:
            try:
                self._writer.close()
                await self._writer.wait_closed()
            except (OSError, ConnectionError):
                pass
        self._reader = None
        self._writer = None

    async def call(
        self,
        method: str,
        path: str,
        data: dict[str, Any] | None = None,
        raw: bytes | None = None,
        timeout: float = HTTP_TIMEOUT,
    ) -> tuple[int, dict[str, Any]]:
        if self._writer is None or self._reader is None:
            raise ConnectionError("连接未建立")

        body = raw if raw is not None else (
            json.dumps(data, ensure_ascii=False).encode("utf-8") if data is not None else b""
        )
        ctype = "application/octet-stream" if raw is not None else "application/json"

        head = [
            f"{method} {path} HTTP/1.1",
            f"Host: {self.host}:{self.port}",
            f"Content-Type: {ctype}",
            f"Content-Length: {len(body)}",
            "X-KC-Device: " + (self.device_id or ""),
            "X-KC-Token: " + (self.token or ""),
            "Connection: keep-alive",
        ]
        payload = ("\r\n".join(head) + "\r\n\r\n").encode("latin-1") + body

        try:
            self._writer.write(payload)
            await asyncio.wait_for(self._writer.drain(), timeout=timeout)
            status, _headers, resp_body = await asyncio.wait_for(
                read_response(self._reader), timeout=timeout
            )
        except (asyncio.TimeoutError, asyncio.IncompleteReadError) as exc:
            raise ConnectionError(f"请求超时或连接中断：{exc}") from exc

        return status, decode_json(resp_body)

    async def call_ok(
        self,
        method: str,
        path: str,
        data: dict[str, Any] | None = None,
        raw: bytes | None = None,
        timeout: float = HTTP_TIMEOUT,
    ) -> dict[str, Any]:
        status, payload = await self.call(method, path, data, raw, timeout)
        if status >= 400:
            raise RemoteError(status, payload)
        return payload

# ---------------------------------------------------------------- 增量哈希

class PrefixHasher:
    """能在任意偏移上"接着算"的 SHA-256。

    断点续传时必须知道"已传部分的哈希"，否则 finish 阶段没法做端到端校验。
    重试时大多数情况偏移不变，这里靠缓存位置避免重复读盘。
    """

    def __init__(self, path: Path) -> None:
        self.path = path
        self.pos = 0
        self._hash = hashlib.sha256()

    def reset(self) -> None:
        self.pos = 0
        self._hash = hashlib.sha256()

    def seek(self, offset: int) -> None:
        if offset == self.pos:
            return
        if offset < self.pos:
            self.reset()
        if offset > self.pos:
            with self.path.open("rb") as fh:
                fh.seek(self.pos)
                remaining = offset - self.pos
                while remaining > 0:
                    block = fh.read(min(1 << 20, remaining))
                    if not block:
                        raise IOError("计算哈希时遇到文件末尾，文件可能被修改")
                    self._hash.update(block)
                    remaining -= len(block)
                    self.pos += len(block)

    def update(self, data: bytes) -> None:
        self._hash.update(data)
        self.pos += len(data)

    def hexdigest(self) -> str:
        return self._hash.hexdigest()

# ---------------------------------------------------------------- 单文件上传

class SourceChanged(Exception):
    """源文件变化后不能沿用已发送的分块。"""


def source_version(stat):
    return (stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)


class Reporter:
    """进度回调的空实现，调用方可按需覆盖。"""

    def begin(self, size: int, resumed_from: int) -> None: ...
    def advance(self, nbytes: int) -> None: ...
    def retry(self, attempt: int, reason: str, delay: float) -> None: ...
    def finished(self, result: dict[str, Any]) -> None: ...

async def upload_file(
    connector: Callable[[], Any],
    path: Path,
    *,
    remote_name: str | None = None,
    verify: bool = True,
    reporter: Reporter | None = None,
    max_attempts: int = 4,
    transfer_id: str | None = None,
) -> dict[str, Any]:
    """把单个文件传到对端。

    connector: 无参可等待函数，返回已就绪的 Connection（重连时会被反复调用）。
    """
    reporter = reporter or Reporter()
    stat = path.stat()
    size = stat.st_size
    mtime_ns = stat.st_mtime_ns
    name = remote_name or path.name

    transfer_id = transfer_id or secrets.token_hex(16)

    def check_source(fh=None):
        try:
            if (source_version(path.stat()) == source_version(stat)
                    and (fh is None or source_version(os.fstat(fh.fileno())) == source_version(stat))):
                return
        except OSError:
            pass
        raise SourceChanged("源文件在传输期间已改变，请保存后重试")

    hasher = PrefixHasher(path)
    attempt = 0
    total_sent = 0

    while True:
        conn: Connection | None = None
        try:
            conn = await connector()
            init = await conn.call_ok(
                "POST",
                "/api/upload/init",
                {"name": name, "size": size, "mtime_ns": mtime_ns, "transfer_id": transfer_id},
            )
            if init.get("completed"):
                reporter.finished(init["completed"])
                return init["completed"]
            upload_id = init["upload_id"]
            check_source()
            chunk_size = int(init.get("chunk_size") or CHUNK_SIZE)
            offset = int(init.get("offset") or 0)

            await asyncio.to_thread(hasher.seek, offset)
            reporter.begin(size, offset)

            with path.open("rb") as fh:
                check_source(fh)
                fh.seek(offset)
                pos = offset
                while pos < size:
                    block = fh.read(min(chunk_size, size - pos))
                    if not block:
                        raise SourceChanged("源文件在传输期间变短，请保存后重试")
                    try:
                        resp = await conn.call_ok(
                            "POST",
                            f"/api/upload/chunk?upload_id={upload_id}&offset={pos}",
                            raw=block,
                            timeout=CHUNK_TIMEOUT,
                        )
                    except RemoteError as exc:
                        if exc.status == 409 and "offset" in exc.payload:
                            # 服务端说它的位置和我不同（极端情况：连接错乱/重复请求）
                            # 不去重传整个文件，直接把游标搬过去接着传
                            pos = int(exc.payload["offset"])
                            fh.seek(pos)
                            await asyncio.to_thread(hasher.seek, pos)
                            continue
                        raise

                    new_pos = int(resp.get("offset") or (pos + len(block)))
                    sent = new_pos - pos
                    pos = new_pos
                    hasher.update(block[:sent] if sent <= len(block) else block)
                    if sent > len(block):  # pragma: no cover - 服务端不应超额
                        await asyncio.to_thread(hasher.seek, pos)
                    reporter.advance(max(sent, 0))
                    total_sent += max(sent, 0)
                check_source(fh)

            result = await conn.call_ok(
                "POST",
                "/api/upload/finish",
                {
                    "upload_id": upload_id,
                    "sha256": hasher.hexdigest() if verify else None,
                },
                timeout=CHUNK_TIMEOUT,
            )
            reporter.finished(result)
            return result

        except SourceChanged:
            try:
                await conn.call_ok("POST", "/api/upload/abort", {"upload_id": upload_id}, timeout=3)
            except (ConnectionError, OSError, asyncio.TimeoutError, RemoteError):
                pass
            raise
        except FingerprintMismatch:
            raise
        except (ConnectionError, OSError, asyncio.TimeoutError, RemoteError) as exc:
            attempt += 1
            if attempt >= max_attempts:
                raise
            delay = min(0.5 * (2 ** (attempt - 1)), 8.0)
            reporter.retry(attempt, _short(exc), delay)
            await asyncio.sleep(delay)
        finally:
            if conn is not None:
                await conn.close()

def _short(exc: Exception) -> str:
    text = (str(exc).strip().splitlines() or [exc.__class__.__name__])[0]
    return text[:120]

# ---------------------------------------------------------------- 连接管理

async def connect_peer(
    info: DeviceInfo,
    identity: Identity,
    *,
    token: str | None = None,
) -> Connection:
    """建立到对端的连接，并做指纹校验（TOFU）。"""
    record = identity.get_peer(info.device_id) or {}
    expected = record.get("fp") or info.fp or ""
    conn = Connection(
        info.addr.rsplit(":", 1)[0] if info.addr else info.name,
        info.port,
        tls=info.tls,
        expected_fp=expected,
        token=token if token is not None else identity.peer_token(info.device_id) or "",
        device_id=identity.device_id,
    )
    return await conn.open()

async def ping(conn: Connection) -> dict[str, Any]:
    status, payload = await conn.call("GET", "/api/ping")
    if status != 200 or not payload.get("ok"):
        raise RemoteError(status, payload)
    return payload

async def pair(conn: Connection, identity: Identity, code: str, info: DeviceInfo) -> str:
    """用配对码换取长期 token，并记住对端身份。"""
    payload = await conn.call_ok(
        "POST",
        "/api/pair",
        {
            "code": code,
            "device_id": identity.device_id,
            "name": identity.name,
            "platform": identity.platform,
            "fp": identity.fingerprint or "",
        },
    )
    token = payload["token"]
    conn.token = token
    identity.remember_peer(info, token=token)
    return token

async def enable_reply(conn: Connection, identity: Identity, peer: DeviceInfo, capabilities: list) -> None:
    if "mutual" not in capabilities or not getattr(identity, "_listen_port", 0):
        return
    await conn.call_ok("POST", "/api/pair/reciprocal", {
        "device": identity.info().to_dict(), "token": identity.reply_token(peer),
    })


async def ensure_authorized(
    info: DeviceInfo,
    identity: Identity,
    code_provider: Callable[[str], str] | None = None,
) -> Connection:
    """连接 → ping → （必要时）配对 → 返回可用连接。

    code_provider(提示语) 由 CLI 注入，用于在终端里问用户要配对码。
    """
    conn = await connect_peer(info, identity)
    try:
        state = await ping(conn)
    except RemoteError:
        await conn.close()
        raise

    server_info = DeviceInfo.from_dict(state.get("device", {}))
    saved_peer = identity.get_peer(server_info.device_id) or {}
    expected_fp = saved_peer.get("fp") or info.fp
    if info.tls and ((expected_fp and conn.peer_fp != expected_fp)
                     or (server_info.fp and conn.peer_fp != server_info.fp)):
        await conn.close()
        raise FingerprintMismatch("对端证书与已保存的身份不一致，已中止")
    if server_info.fp and info.fp and server_info.fp != info.fp:
        await conn.close()
        raise FingerprintMismatch("对端指纹在发现与握手之间发生了变化，已中止")

    # ping 回来的设备卡片里没有地址，用刚连上的地址补上，方便以后 --addr 复用
    if not server_info.addr:
        server_info.addr = info.addr or f"{conn.host}:{conn.port}"
    if not server_info.port:
        server_info.port = info.port or conn.port

    # 用 --addr 直连时，进来时还不知道 device_id；握手后补查一次已保存的 token
    if (
        server_info.device_id
        and server_info.device_id != info.device_id
        and not state.get("authorized")
    ):
        saved = identity.peer_token(server_info.device_id)
        if saved:
            conn.token = saved
            state = await ping(conn)

    # 用 --addr 直连且是首次配对时，传进来的 info 还没有 device_id。
    # 这里把握手得到的真实身份回填进调用方的对象：send_files 之后的所有并发连接
    # 都靠 info.device_id 查 token，不回填就会带着空 token 去连，一律 401。
    if not info.device_id and server_info.device_id:
        info.device_id = server_info.device_id
        info.name = server_info.name or info.name
        info.fp = info.fp or server_info.fp

    if state.get("authorized"):
        identity.remember_peer(server_info)
        try:
            await enable_reply(conn, identity, server_info, state.get("capabilities", []))
        except BaseException:
            await conn.close()
            raise
        return conn

    if not state.get("pairing_enabled", True):
        await conn.close()
        raise NotAuthorized("对端已关闭配对功能，需要对方在接收端授权本机")

    if code_provider is None:
        await conn.close()
        raise NotAuthorized("需要配对码才能连接该设备")

    last_error: Exception | None = None
    for _ in range(3):
        try:
            code = code_provider(f"请输入 {server_info.name} 屏幕上显示的 6 位配对码：")
        except BaseException:
            await conn.close()
            raise
        try:
            await pair(conn, identity, code, server_info)
            identity.remember_peer(server_info, token=conn.token)
            await enable_reply(conn, identity, server_info, state.get("capabilities", []))
            return conn
        except RemoteError as exc:
            last_error = exc
            if exc.status == 429:
                await conn.close()
                raise NotAuthorized(f"尝试次数过多：{exc.payload.get('error')}") from exc
    await conn.close()
    raise NotAuthorized(f"配对失败：{last_error}")


# =============================================================================
# 模块：discovery
# =============================================================================

"""局域网设备发现：UDP 广播 + 组播，一次问询收集多个应答。

之所以不用 mDNS/zeroconf：
* 需要额外依赖（zeroconf / avahi），Windows 上还要装 Bonjour；
* 我们的场景只需要"我这台机器上跑一个客户端，问一句局域网里有谁在收文件"，
  自己定义的 who/hello 报文足够，且跨平台行为一致。

回环地址也会发一份，这样同一台机器上跑两个进程就能自测，不依赖网卡广播。
"""

import asyncio
import json
import socket
import sys
from dataclasses import dataclass

@dataclass
class Peer:
    """发现到的对端。"""

    device_id: str
    name: str
    platform: str
    host: str
    port: int
    tls: bool
    fp: str
    version: str = ""

    def to_info(self) -> DeviceInfo:
        return DeviceInfo(
            device_id=self.device_id,
            name=self.name,
            platform=self.platform,
            port=self.port,
            tls=self.tls,
            fp=self.fp,
            addr=f"{self.host}:{self.port}",
            version=self.version,
        )

def _hello_payload(info: DeviceInfo) -> bytes:
    body = {
        "kc": DISCOVERY_MAGIC,
        "proto": PROTO_VERSION,
        "cmd": "hello",
        **info.to_dict(),
    }
    return json.dumps(body, ensure_ascii=False).encode("utf-8")

class _Responder(asyncio.DatagramProtocol):
    """服务端：收到 who 就单播回 hello。"""

    def __init__(self, info_provider) -> None:
        self._info_provider = info_provider
        self.transport: asyncio.DatagramTransport | None = None

    def connection_made(self, transport) -> None:  # type: ignore[override]
        self.transport = transport

    def datagram_received(self, data: bytes, addr) -> None:  # type: ignore[override]
        try:
            msg = json.loads(data.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return
        if msg.get("kc") != DISCOVERY_MAGIC or msg.get("cmd") != "who":
            return
        if msg.get("device_id") and msg["device_id"] == self._info_provider().device_id:
            return  # 自己发的广播，忽略
        if self.transport is not None:
            try:
                self.transport.sendto(_hello_payload(self._info_provider()), addr)
            except OSError:
                pass

    def error_received(self, exc: Exception) -> None:  # pragma: no cover
        pass

class DiscoveryResponder:
    """在后台常驻的发现应答器。"""

    def __init__(self, info_provider, port: int = DISCOVERY_PORT) -> None:
        self._info_provider = info_provider
        self._port = port
        self._transport: asyncio.DatagramTransport | None = None

    async def start(self) -> bool:
        loop = asyncio.get_running_loop()
        last_error: Exception | None = None
        for reuse in (True, False):
            try:
                transport, _ = await loop.create_datagram_endpoint(
                    lambda: _Responder(self._info_provider),
                    local_addr=("0.0.0.0", self._port),
                    reuse_port=reuse,
                    allow_broadcast=True,
                )
                self._transport = transport
                self._join_multicast(transport)
                return True
            except (OSError, ValueError) as exc:
                # Windows 不支持 SO_REUSEPORT 时会抛 ValueError，退回独占绑定
                last_error = exc
                continue
        print(
            f"[warn] 发现服务绑定 UDP {self._port} 失败（{last_error}），"
            "不影响手动 --addr 直连",
            file=sys.stderr,
        )
        return False

    @staticmethod
    def _join_multicast(transport) -> None:
        """加入组播组，部分网络环境会禁止广播但允许组播。"""
        try:
            sock = transport.get_extra_info("socket")
            if sock is None:
                return
            group = socket.inet_aton(MULTICAST_GROUP)
            mreq = group + socket.inet_aton("0.0.0.0")
            sock.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, mreq)
        except OSError:
            pass

    def close(self) -> None:
        if self._transport is not None:
            try:
                self._transport.close()
            except Exception:
                pass
            self._transport = None

class _Collector(asyncio.DatagramProtocol):
    def __init__(self) -> None:
        self.results: dict[str, Peer] = {}

    def datagram_received(self, data: bytes, addr) -> None:  # type: ignore[override]
        try:
            msg = json.loads(data.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return
        if msg.get("kc") != DISCOVERY_MAGIC or msg.get("cmd") != "hello":
            return
        device_id = msg.get("device_id")
        if not device_id:
            return
        host = addr[0]
        if host.startswith("::ffff:"):
            host = host[7:]
        self.results[device_id] = Peer(
            device_id=device_id,
            name=msg.get("name") or device_id,
            platform=msg.get("platform") or "",
            host=host,
            port=int(msg.get("port") or 0),
            tls=bool(msg.get("tls")),
            fp=msg.get("fp") or "",
            version=msg.get("version") or "",
        )

async def discover(
    timeout: float = 2.0,
    rounds: int = 3,
    port: int = DISCOVERY_PORT,
    device_id: str = "",
) -> list[Peer]:
    """广播问询局域网内所有在收文件的设备。

    重复发送 `rounds` 轮，是因为 UDP 会丢包，且部分网卡对首个广播包有延迟。
    """
    loop = asyncio.get_running_loop()
    collector = _Collector()
    try:
        transport, _ = await loop.create_datagram_endpoint(
            lambda: collector,
            local_addr=("0.0.0.0", 0),
            allow_broadcast=True,
        )
    except OSError:
        return []

    payload = json.dumps(
        {
            "kc": DISCOVERY_MAGIC,
            "proto": PROTO_VERSION,
            "cmd": "who",
            "device_id": device_id,
        }
    ).encode("utf-8")

    targets: list[tuple[str, int]] = [(ip, port) for ip in BROADCAST_TARGETS]
    targets.append((MULTICAST_GROUP, port))

    interval = max(timeout / max(rounds, 1), 0.05)
    try:
        for _ in range(rounds):
            for target in targets:
                try:
                    transport.sendto(payload, target)
                except OSError:
                    continue  # 某些网卡/系统禁止组播，忽略即可
            await asyncio.sleep(interval)
    finally:
        transport.close()

    return sorted(collector.results.values(), key=lambda p: p.name.lower())


# =============================================================================
# 模块：server
# =============================================================================

"""接收端：TLS 长连接服务 + 配对 + 分块上传 + 断点续传。

并发模型是单进程 asyncio：每个 TCP 连接一个协程，块写入/哈希计算丢到线程池，
所以多个大文件同时进来时事件循环不会被磁盘 IO 卡住。
"""

import asyncio
import json
import secrets
import socket
import ssl
import sys
import threading
import time
import traceback
from pathlib import Path
from typing import Any, Callable

LogFn = Callable[[str], None]

# 系统解析器没有可靠的跨平台取消机制。只允许一个后台查询，
# 调用方不等待；过期的结果不覆盖当前出口地址。
_ip_lock = threading.Lock()
_ip_pending = False
_ip_candidates: list[str] = []
_ip_expires = 0.0
_IP_LOOKUP_BUDGET = 2.0
_IP_CACHE_TTL = 30.0


def _refresh_addresses() -> None:
    global _ip_pending, _ip_candidates, _ip_expires
    started = time.monotonic()
    addresses = []
    try:
        addresses = [item[4][0] for item in socket.getaddrinfo(
            socket.gethostname(), None, socket.AF_INET)]
    except OSError:
        pass
    finally:
        with _ip_lock:
            now = time.monotonic()
            _ip_candidates = addresses if now - started <= _IP_LOOKUP_BUDGET else []
            _ip_expires = now + (_IP_CACHE_TTL if _ip_candidates else 5.0)
            _ip_pending = False


def local_ip() -> str:
    """优先显示局域网地址。查询期间直接使用数字 IP 的路由结果。"""
    global _ip_pending
    with _ip_lock:
        fresh = time.monotonic() < _ip_expires
        candidates = list(_ip_candidates) if fresh else []
        if not fresh and not _ip_pending:
            _ip_pending = True
            try:
                threading.Thread(target=_refresh_addresses, daemon=True,
                                 name="kc-address").start()
            except RuntimeError:
                _ip_pending = False

    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(("8.8.8.8", 80))
            candidates.append(sock.getsockname()[0])
    except OSError:
        pass

    best, best_score = "", -1
    for addr in candidates:
        if addr.startswith("127.") or addr.startswith("169.254."):
            continue
        if addr.startswith("192.168."):
            score = 100
        elif addr.startswith("10."):
            score = 90
        elif addr.startswith("172."):
            try:
                second = int(addr.split(".")[1])
            except (IndexError, ValueError):
                second = 0
            score = 60 if 16 <= second <= 31 else 30
        else:
            score = 20
        if score > best_score:
            best, best_score = addr, score
    return best or "127.0.0.1"

class PairingGate:
    """6 位配对码 + 有效期 + 失败限速。

    局域网内 6 位数字理论上可被穷举，所以必须限速：连续失败 5 次锁定 60 秒，
    并且配对码本身 5 分钟过期、用一次即换。
    """

    def __init__(
        self,
        enabled: bool = True,
        ttl: float = 300.0,
        max_failures: int = 5,
        lock_seconds: float = 60.0,
    ) -> None:
        self.enabled = enabled
        self.ttl = ttl
        self.max_failures = max_failures
        self.lock_seconds = lock_seconds
        self._code = ""
        self._expires = 0.0
        self._failures = 0
        self._locked_until = 0.0
        self._rotate()

    def _rotate(self) -> str:
        self._code = f"{secrets.randbelow(1_000_000):06d}"
        self._expires = time.monotonic() + self.ttl
        self._failures = 0
        return self._code

    @property
    def code(self) -> str:
        return self._code

    def seconds_left(self) -> int:
        return max(int(self._expires - time.monotonic()), 0)

    def refresh_if_expired(self) -> str | None:
        if time.monotonic() >= self._expires:
            return self._rotate()
        return None

    def verify(self, code: str) -> None:
        if not self.enabled:
            raise HttpError(403, "pairing_disabled")
        now = time.monotonic()
        if now < self._locked_until:
            raise HttpError(
                429, "too_many_attempts", retry_after=int(self._locked_until - now)
            )
        if now >= self._expires:
            self._rotate()
            raise HttpError(403, "pairing_code_expired")

        if not code or not secrets.compare_digest(str(code).strip(), self._code):
            self._failures += 1
            if self._failures >= self.max_failures:
                self._locked_until = now + self.lock_seconds
                self._failures = 0
                raise HttpError(
                    429, "too_many_attempts", retry_after=int(self.lock_seconds)
                )
            raise HttpError(403, "bad_pairing_code")

        self._rotate()  # 一次性使用

class Receiver:
    def __init__(
        self,
        identity: Identity,
        dest_dir: Path,
        *,
        host: str = "0.0.0.0",
        port: int = DEFAULT_PORT,
        allow_pairing: bool = True,
        log: LogFn | None = None,
        on_event: Callable[[dict[str, Any]], None] | None = None,
        message_handler: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
    ) -> None:
        self._message_handler = message_handler
        self._on_event = on_event or (lambda event: None)
        self.identity = identity
        self.dest_dir = Path(dest_dir).expanduser()
        self.host = host
        self.port = port
        self.store = ReceiveStore(self.dest_dir)
        self.gate = PairingGate(enabled=allow_pairing)
        self._log = log or (lambda msg: print(msg, flush=True))
        # 关键事件（配对码 / 授权）走 stderr：--quiet 下 stdout 留给脚本解析，
        # 但配对码轮换这种必须让人看到的信息不能吞掉
        self._notice = lambda msg: print(msg, file=sys.stderr, flush=True)
        self._server: asyncio.AbstractServer | None = None
        self._discovery = DiscoveryResponder(self._advertise)
        self._active: dict[str, dict[str, Any]] = {}
        self._writers = set()
        self._receipts = {}
        # 同一断点的重连必须等上一轮写盘或校验结束。
        self._upload_locks = [asyncio.Lock() for _ in range(64)]

    def _emit(self, event: dict[str, Any]) -> None:
        # 界面或历史记录故障不能把已完成的传输变成网络错误。
        try:
            self._on_event(event)
        except Exception:
            pass

    def _advertise(self) -> DeviceInfo:
        """对外播报的设备名片，端口必须是实际监听端口。

        Identity.info() 里的 port 是默认值 47564；一旦用 --port 换过端口，
        广播出去的端口就对不上，对方按发现结果连接会直接失败。
        """
        info = self.identity.info()
        info.port = self.port
        return info

    # ------------------------------------------------------------ 启动

    async def start(self) -> int:
        ssl_ctx: ssl.SSLContext | None = None
        if self.identity.ensure_cert():
            ssl_ctx = self.identity.server_ssl_context()
        else:
            self._log("[warn] 未启用 TLS，配对码与文件内容将在局域网中明文传输")

        self._server = await asyncio.start_server(
            self._handle_client,
            host=self.host,
            port=self.port,
            ssl=ssl_ctx,
            backlog=64,
        )
        self.port = self._server.sockets[0].getsockname()[1]
        self.identity._listen_port = self.port
        await self._discovery.start()

        # 清理过期断点不能 await：目录一旦受系统隐私保护（如 ~/Downloads）或挂在
        # 网络盘上，遍历会卡到授权弹窗被点掉为止，把接收端的启动一起拖死。
        try:
            import threading
            threading.Thread(target=self._purge_stale_quiet, daemon=True,
                             name="kc-purge").start()
        except Exception:
            pass

        self._publish_code()
        self._banner(ssl_ctx is not None)
        return self.port

    def _purge_stale_quiet(self) -> None:
        """后台清理过期断点，任何异常都只影响清理本身。"""
        try:
            purged = self.store.purge_stale()
        except Exception:
            return
        if purged:
            try:
                self._log(f"[清理] 移除 {purged} 个过期断点文件")
            except Exception:
                pass

    def _publish_code(self) -> None:
        """把当前配对码写到文件，方便脚本 / --quiet 模式取用。"""
        if not self.gate.enabled:
            return
        try:
            path = self.identity.base / "pair_code.txt"
            path.write_text(
                json.dumps(
                    {
                        "code": self.gate.code,
                        "expires_at": int(time.time()) + self.gate.seconds_left(),
                    }
                ),
                encoding="utf-8",
            )
        except OSError:
            pass

    def _banner(self, tls: bool) -> None:
        info = self.identity.info()
        self._log("")
        self._log(f"  {APP_NAME} 接收端已启动  ({platform_label()})")
        self._log(f"  设备名   {info.name}    id={info.device_id}")
        self._log(f"  地址     {local_ip()}:{self.port}")
        self._log(f"  保存到   {self.dest_dir}")
        self._log(f"  加密     {'TLS 已启用' if tls else '明文（不推荐）'}")
        self._log(f"  指纹     {info.fp or '-'}")
        if self.gate.enabled:
            self._log(f"  配对码   {self.gate.code}   （{self.gate.seconds_left()} 秒内有效）")
        else:
            self._log("  配对码   已关闭（仅允许已授权设备）")
        self._log("")

    async def serve_forever(self) -> None:
        assert self._server is not None
        ticker = asyncio.create_task(self._ticker())
        try:
            async with self._server:
                await self._server.serve_forever()
        except asyncio.CancelledError:  # pragma: no cover
            pass
        finally:
            ticker.cancel()
            self._discovery.close()

    async def _ticker(self) -> None:
        """定期刷新过期的配对码，避免用陈旧配对码的困惑。"""
        while True:
            await asyncio.sleep(5)
            new_code = self.gate.refresh_if_expired()
            if new_code:
                self._publish_code()
                self._notice(f"[配对] 新配对码 {new_code}（{int(self.gate.ttl)} 秒内有效）")

    async def stop(self) -> None:
        """让 serve_forever 退出（GUI 的「停止接收」按钮用）。"""
        self.close()
        if self._server is not None:
            self._server.close()
            try:
                await self._server.wait_closed()
            except Exception:
                pass
        self._discovery.close()
        if getattr(self.identity, "_listen_port", None) == self.port:
            self.identity._listen_port = 0

    def close(self) -> None:
        self.store.stopped.set()
        for writer in tuple(self._writers):
            try:
                writer.close()
            except (RuntimeError, OSError):
                pass
        # 事件循环可能已经关闭（KeyboardInterrupt 之后），这里必须容错
        try:
            if self._server is not None:
                self._server.close()
        except Exception:
            pass
        self._discovery.close()
        if getattr(self.identity, "_listen_port", None) == self.port:
            self.identity._listen_port = 0

    # ------------------------------------------------------------ 连接处理

    async def _handle_client(self, reader, writer) -> None:
        peer = writer.get_extra_info("peername") or ("?", 0)
        addr = f"{peer[0]}:{peer[1]}"
        set_nodelay(writer)
        self._writers.add(writer)
        try:
            while not self.store.stopped.is_set():
                try:
                    request = await asyncio.wait_for(
                        read_request(reader), timeout=CHUNK_TIMEOUT
                    )
                except (asyncio.TimeoutError, asyncio.IncompleteReadError, ConnectionError):
                    break
                except ProtocolError as exc:
                    await write_response(
                        writer, 400, {"ok": False, "error": str(exc)}, keep_alive=False
                    )
                    break
                except HttpError as exc:
                    await write_response(
                        writer, exc.status, exc.payload(), keep_alive=False
                    )
                    break

                if request is None or self.store.stopped.is_set():
                    break

                started = time.perf_counter()
                try:
                    status, payload = await self._dispatch(request, addr)
                except HttpError as exc:
                    status, payload = exc.status, exc.payload()
                except Exception as exc:  # 单请求异常不影响后续请求
                    traceback.print_exc()
                    status, payload = 500, {"ok": False, "error": f"internal: {exc}"}

                keep_alive = request.keep_alive and status != 500
                await write_response(writer, status, payload, keep_alive=keep_alive)

                if status >= 500:
                    self._log(
                        f"[error] {request.method} {request.path} "
                        f"{time.perf_counter() - started:.2f}s -> {status}"
                    )
                if not keep_alive:
                    break
        except (ConnectionError, OSError):
            pass
        finally:
            self._writers.discard(writer)
            for upload_id, info in list(self._active.items()):
                if info.get("addr") == addr:
                    self._active.pop(upload_id, None)
                    try:
                        received = self.store._part_path(upload_id).stat().st_size
                    except OSError:
                        received = 0
                    self._emit({"type": "recv_file", "id": upload_id, "name": info["name"],
                                "size": info["size"], "done": received, "state": "paused"})
            try:
                writer.close()
                await writer.wait_closed()
            except (OSError, ConnectionError):
                pass

    # ------------------------------------------------------------ 路由

    async def _dispatch(self, req: Request, addr: str) -> tuple[int, dict[str, Any]]:
        path = req.path

        if path == "/api/ping":
            return 200, self._ping(req)

        if path == "/api/pair" and req.method == "POST":
            return 200, self._pair(req, addr)

        # 以下接口全部需要 token
        self._authenticate(req)

        if path == "/api/pair/reciprocal" and req.method == "POST":
            data = req.json()
            info = DeviceInfo.from_dict(data.get("device", {}))
            authorized = self.identity.authorized_devices.get(req.header("x-kc-device"), {})
            token = data.get("token")
            if (info.device_id != req.header("x-kc-device") or not isinstance(token, str)
                    or not 16 <= len(token) <= 256 or not 1 <= int(info.port) <= 65535
                    or not info.tls or not info.fp or info.fp != authorized.get("fp")):
                raise HttpError(400, "invalid_reciprocal_identity")
            info.addr = f"{addr.rsplit(':', 1)[0]}:{info.port}"
            self.identity.remember_peer(info, token=token)
            self._emit({"type": "peers_changed"})
            return 200, {"ok": True}

        if path == "/api/message" and req.method == "POST":
            if self._message_handler is None:
                raise HttpError(404, "messages_not_supported")
            data = req.json()
            text, message_id = data.get("text"), data.get("id")
            if (not isinstance(text, str) or not text.strip() or len(text) > 4000
                    or not isinstance(message_id, str) or not re.fullmatch(r"[A-Za-z0-9-]{1,64}", message_id)):
                raise HttpError(400, "invalid_message")
            peer_id = req.header("x-kc-device")
            peer = self.identity.get_peer(peer_id) or {}
            message = {"id": message_id, "text": text, "peerId": peer_id,
                       "peerName": self.identity.authorized_devices[peer_id].get("name", "对方"),
                       "peerAddr": peer.get("addr", ""), "direction": "in", "status": "sent",
                       "time": time.time()}
            return 200, await asyncio.to_thread(self._message_handler, message)

        if path == "/api/directory" and req.method == "POST":
            result = await asyncio.to_thread(self.store.mkdir, str(req.json().get("name") or ""))
            self._emit({"type": "recv_file", "id": "dir:" + result["name"],
                        "state": "done", "done": 0, "addr": addr, **result})
            return 200, result

        if req.method == "POST" and path.startswith("/api/upload/"):
            if path == "/api/upload/init":
                data = req.json()
                uid = self.store.make_upload_id(
                    req.header("x-kc-device"), safe_relative_name(data.get("name") or ""),
                    int(data.get("size") or 0), int(data.get("mtime_ns") or 0))
            elif path == "/api/upload/chunk":
                uid = req.query.get("upload_id", "")
            else:
                uid = str(req.json().get("upload_id") or "")
            async with self._upload_locks[hash(uid) % len(self._upload_locks)]:
                if self.store.stopped.is_set():
                    raise HttpError(503, "receiver_stopped")
                if path == "/api/upload/init":
                    return 200, await self._upload_init(req, addr, uid)
                if path == "/api/upload/chunk":
                    return 200, await self._upload_chunk(req)
                if path == "/api/upload/finish":
                    return 200, await self._upload_finish(req, addr)
                if path == "/api/upload/abort":
                    return 200, await self._upload_abort(req)
        if path == "/api/devices" and req.method == "GET":
            return 200, {
                "ok": True,
                "devices": [
                    {"device_id": k, "name": v.get("name"), "issued_at": v.get("issued_at")}
                    for k, v in self.identity.authorized_devices.items()
                ],
            }

        raise HttpError(404, "not_found", path=path)

    def _ping(self, req: Request) -> dict[str, Any]:
        device_id = req.header("x-kc-device")
        token = req.header("x-kc-token")
        authorized = bool(device_id and token and self.identity.check_token(device_id, token))
        return {
            "ok": True,
            "app": APP_NAME,
            "version": APP_VERSION,
            "proto": PROTO_VERSION,
            "device": self._advertise().to_dict(),
            "pairing_enabled": self.gate.enabled,
            "authorized": authorized,
            "chunk_size": CHUNK_SIZE,
            "capabilities": ["directories", "mutual"] + (["messages"] if self._message_handler else []),
        }

    def _pair(self, req: Request, addr: str) -> dict[str, Any]:
        data = req.json()
        device_id = str(data.get("device_id") or "").strip()
        name = str(data.get("name") or "unknown")[:64]
        fp = str(data.get("fp") or "")
        if not device_id:
            raise HttpError(400, "device_id_required")

        # 先校验配对码（内含限速），再看是否需要覆盖已有授权
        self.gate.verify(str(data.get("code") or ""))

        token = self.identity.issue_token(device_id, name, fp)
        self._publish_code()  # 配对码用一次即换，文件也要跟着更新
        self._notice(f"[配对] 新设备已授权：{name} ({device_id}) 来自 {addr}")
        return {
            "ok": True,
            "token": token,
            "server": self.identity.info().to_dict(),
            "chunk_size": CHUNK_SIZE,
        }

    def _authenticate(self, req: Request) -> None:
        device_id = req.header("x-kc-device")
        token = req.header("x-kc-token")
        if not device_id or not token:
            raise HttpError(401, "token_required")
        if not self.identity.check_token(device_id, token):
            raise HttpError(401, "token_invalid")

    # ------------------------------------------------------------ 上传

    async def _upload_init(self, req: Request, addr: str, uid: str) -> dict[str, Any]:
        data = req.json()
        name = str(data.get("name") or "")
        size = int(data.get("size") or 0)
        mtime_ns = int(data.get("mtime_ns") or 0)
        device_id = req.header("x-kc-device")

        # 一次用户发送对应一个随机编号。断线重试复用，新发送重新生成。
        request_id = data.get("transfer_id")
        receipt = (uid, request_id) if isinstance(request_id, str) and request_id else None
        if receipt in self._receipts:
            return {"ok": True, "completed": self._receipts[receipt]}

        session = await asyncio.to_thread(
            self.store.init, device_id, name, size, mtime_ns
        )
        self._active[session.upload_id] = {
            "receipt": receipt,
            "name": session.name,
            "size": size,
            "started": time.perf_counter(),
            "addr": addr,
            "resumed_from": session.offset,
        }
        self._emit({"type": "recv_file", "id": session.upload_id, "name": session.name,
                    "size": size, "done": session.offset, "state": "sending", "addr": addr})
        if session.offset:
            self._log(
                f"[续传] {session.name} 从 {human_size(session.offset)} 处继续"
                f"（共 {human_size(size)}）"
            )
        else:
            self._log(f"[接收] {session.name} ({human_size(size)}) 来自 {addr}")

        return {
            "ok": True,
            "upload_id": session.upload_id,
            "offset": session.offset,
            "chunk_size": CHUNK_SIZE,
            "name": safe_name(session.name),
        }

    async def _upload_chunk(self, req: Request) -> dict[str, Any]:
        upload_id = req.query.get("upload_id", "")
        try:
            offset = int(req.query.get("offset", "0"))
        except ValueError as exc:
            raise HttpError(400, "invalid_offset") from exc
        if not req.body:
            raise HttpError(400, "empty_chunk")

        # 写盘丢线程池：4 MiB 落盘 + fsync 在机械盘上可能几十毫秒，
        # 放在事件循环里会卡住其他并发连接的收包
        new_offset = await asyncio.to_thread(self.store.append, upload_id, offset, req.body)
        info = self._active.get(upload_id, {})
        self._emit({"type": "recv_file", "id": upload_id, "name": info.get("name", ""),
                    "size": info.get("size", 0), "done": new_offset, "state": "sending"})
        return {"ok": True, "offset": new_offset}

    async def _upload_finish(self, req: Request, addr: str) -> dict[str, Any]:
        data = req.json()
        upload_id = str(data.get("upload_id") or "")
        sha256 = data.get("sha256") or None

        result = await asyncio.to_thread(self.store.finish, upload_id, sha256)
        info = self._active.pop(upload_id, None)

        elapsed = time.perf_counter() - (info or {}).get("started", time.perf_counter())
        size = int(result.get("size") or 0)
        speed = size / elapsed if elapsed > 0 else 0.0
        self._log(
            f"[完成] {result['name']}  {human_size(size)}  "
            f"{elapsed:.1f}s  {human_size(speed)}/s"
        )
        self._emit({"type": "recv_file", "id": upload_id, "name": result["name"],
                    "size": size, "done": size, "state": "done", "verified": bool(sha256),
                    "addr": addr, "path": result["path"]})
        result = {**result, "elapsed": round(elapsed, 3), "verified": bool(sha256)}
        receipt = (info or {}).get("receipt")
        if receipt:
            self._receipts[receipt] = result
            if len(self._receipts) > 2048:
                self._receipts.pop(next(iter(self._receipts)))
        return result

    async def _upload_abort(self, req: Request) -> dict[str, Any]:
        data = req.json()
        upload_id = str(data.get("upload_id") or "")
        removed = await asyncio.to_thread(self.store.abort, upload_id)
        self._active.pop(upload_id, None)
        return {"ok": True, "removed": removed}


# =============================================================================
# 模块：transfer
# =============================================================================

"""批量传输编排：并发队列、单文件进度上报、结果汇总。

并发策略
--------
默认 3 个文件并行。TCP 在单连接上受拥塞窗口限制，单个大文件往往吃不满千兆带宽；
开 3 路能明显提升小文件密集型任务的吞吐。同时并行度不设太高，是因为接收端要
落盘 + 算哈希，机械硬盘或低端 SSD 上并发过高反而变慢。
"""

import asyncio
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable, Sequence

#: macOS 生成的资源叉和元数据文件，传输时跳过
SKIP_NAMES = {".DS_Store", "Thumbs.db", "desktop.ini"}

@dataclass
class TransferJob:
    path: Path
    name: str
    size: int
    directory: bool = False
    status: str = "pending"  # pending / running / done / failed / cancelled
    done: int = 0
    attempts: int = 0
    error: str = ""
    result: dict[str, Any] = field(default_factory=dict)

    @property
    def key(self) -> str:
        return str(self.path)

def scan_paths(paths: Iterable[str | Path], recursive: bool = True) -> list[Path]:
    """展开目录、过滤垃圾文件、去重，保持输入顺序。"""
    out: list[Path] = []
    seen: set[Path] = set()

    def _add(p: Path) -> None:
        try:
            resolved = p.resolve()
        except OSError:
            resolved = p
        if resolved in seen or not p.is_file():
            return
        if p.name in SKIP_NAMES or p.name.startswith("._"):
            return
        seen.add(resolved)
        out.append(p)

    for raw in paths:
        path = Path(raw).expanduser()
        if path.is_dir():
            if recursive:
                for child in sorted(path.rglob("*")):
                    if child.is_file():
                        _add(child)
            else:
                for child in sorted(path.iterdir()):
                    if child.is_file():
                        _add(child)
        elif path.is_file():
            _add(path)
        else:
            raise FileNotFoundError(f"找不到文件或目录：{raw}")
    return out

def scan_manifest(paths: Iterable[str | Path], recursive: bool = True) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    seen: set[Path] = set()
    sources = [Path(raw).expanduser().absolute() for raw in paths]
    roots = {p for p in sources if p.is_dir() and not p.is_symlink() and p.name != ".kuaichuan.parts"}
    directories = {}
    for source in sources:
        if not source.exists():
            raise FileNotFoundError(f"找不到文件或目录：{source}")
        if source.is_symlink() or source.name == ".kuaichuan.parts":
            continue
        if recursive and any(parent in roots for parent in source.parents):
            continue
        children = [source]
        if source.is_dir():
            children.extend(sorted(source.rglob("*") if recursive else
                                   (p for p in source.iterdir() if p.is_file())))
        for child in children:
            if ".kuaichuan.parts" in child.relative_to(source).parts:
                continue
            if (child.is_symlink() or child.name in SKIP_NAMES or child.name.startswith("._")
                    or not (child.is_file() or child.is_dir())):
                continue
            resolved = child.resolve()
            if resolved in seen:
                continue
            seen.add(resolved)
            remote = (Path(source.name) / child.relative_to(source)).as_posix() if source.is_dir() else source.name
            name = safe_relative_name(remote)
            if child.is_dir():
                if name in directories:
                    raise ValueError(f"文件夹名称冲突，请分开发送：{directories[name]} 和 {child}")
                directories[name] = child
            entries.append({"path": str(child), "name": name,
                            "dir": child.is_dir(), "size": 0 if child.is_dir() else child.stat().st_size})
    return entries


class _JobReporter(Reporter):
    def __init__(self, job: TransferJob, ui: ProgressUI) -> None:
        self.job = job
        self.ui = ui

    def begin(self, size: int, resumed_from: int) -> None:
        self.job.status = "running"
        self.ui.begin(self.job.key, resumed_from)

    def advance(self, nbytes: int) -> None:
        self.job.done += nbytes
        self.ui.advance(self.job.key, nbytes)

    def retry(self, attempt: int, reason: str, delay: float) -> None:
        self.job.attempts = attempt
        self.ui.note(self.job.key, f"重试 {attempt} ({delay:.1f}s 后) {reason}")

    def finished(self, result: dict[str, Any]) -> None:
        self.job.result = result

async def send_files(
    target: DeviceInfo,
    identity: Identity,
    files: Sequence[Path],
    *,
    jobs: int = 3,
    verify: bool = True,
    ui: ProgressUI | None = None,
    code_provider: Callable[[str], str] | None = None,
    reporter_factory: Callable[[TransferJob, int], Reporter] | None = None,
    manifest: Sequence[dict[str, Any]] | None = None,
) -> list[TransferJob]:
    """把一组文件发到对端。

    reporter_factory 让调用方接管进度回调（GUI 用它把进度画到窗口里，
    命令行则用默认的终端进度条）。
    """
    ui = ui or NullUI()
    entries = list(manifest) if manifest is not None else scan_manifest(files)
    queue = [TransferJob(path=Path(entry["path"]), name=entry["name"], size=entry["size"],
                         directory=bool(entry.get("dir"))) for entry in entries]
    if not queue:
        raise ValueError("没有可发送的文件或目录")
    for job in queue:
        ui.add(job.key, job.name, job.size)

    # 先用一条连接完成配对/鉴权，之后的并发连接都复用这个 token
    first: Connection = await ensure_authorized(target, identity, code_provider)
    try:
        if any(job.directory or "/" in job.name for job in queue):
            capabilities = (await ping(first)).get("capabilities", [])
            if "directories" not in capabilities:
                raise NotAuthorized("对方版本不支持文件夹结构，请先更新接收端")
    finally:
        await first.close()

    semaphore = asyncio.Semaphore(max(1, jobs))
    # 同名、大小和时间相同的源文件会派生相同续传 ID，须逐个完成。
    name_locks = {safe_name(job.name): asyncio.Lock() for job in queue}
    aborted = asyncio.Event()

    async def connector() -> Connection:
        return await connect_peer(target, identity)

    async def run(index: int, job: TransferJob) -> None:
        if aborted.is_set():
            job.status = "failed"
            job.error = "批次已中止"
            ui.finish(job.key, False, job.error)
            return
        async with semaphore, name_locks[safe_name(job.name)]:
            if reporter_factory is not None:
                reporter: Reporter = reporter_factory(job, index)
            else:
                reporter = _JobReporter(job, ui)
            try:
                if job.directory:
                    ui.begin(job.key)
                    conn = await connector()
                    try:
                        job.result = await conn.call_ok("POST", "/api/directory", {"name": job.name})
                    finally:
                        await conn.close()
                else:
                    await upload_file(connector, job.path, remote_name=job.name,
                                      verify=verify, reporter=reporter,
                                      transfer_id=entries[index].get("transfer_id"))
                job.status = "done"
                ui.finish(job.key, True, "完成")
            except asyncio.CancelledError:
                job.status = "cancelled"
                ui.finish(job.key, False, "已取消")
                raise
            except FingerprintMismatch as exc:
                aborted.set()
                job.status = "failed"
                job.error = str(exc)
                ui.finish(job.key, False, "指纹不一致，已中止")
            except RemoteError as exc:
                job.status = "failed"
                if exc.status == 401:
                    aborted.set()
                    job.error = "授权失效，请重新配对"
                elif exc.status == 422 and exc.payload.get("error") == "checksum_mismatch":
                    job.error = "校验和不一致（文件可能在传输中被修改）"
                else:
                    job.error = str(exc)
                ui.finish(job.key, False, job.error)
            except SourceChanged as exc:
                job.status = "failed"
                job.error = str(exc)
                ui.finish(job.key, False, job.error)
            except NotAuthorized as exc:
                aborted.set()
                job.status = "failed"
                job.error = str(exc)
                ui.finish(job.key, False, job.error)
            except (OSError, ConnectionError, asyncio.TimeoutError) as exc:
                job.status = "failed"
                job.error = f"网络异常：{exc}"[:160]
                ui.finish(job.key, False, job.error)

    async def ticker() -> None:
        while True:
            await asyncio.sleep(0.15)
            ui.render()

    render_task = asyncio.create_task(ticker())
    ui.render(force=True)
    tasks = [asyncio.create_task(run(i, job)) for i, job in enumerate(queue)]
    try:
        await asyncio.gather(*tasks)
    finally:
        for task in tasks:
            if not task.done():
                task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        render_task.cancel()
        try:
            await render_task
        except asyncio.CancelledError:
            pass
        ui.render(force=True)
        ui.close()

    return queue

def summarize(jobs: Sequence[TransferJob]) -> dict[str, Any]:
    done = [j for j in jobs if j.status == "done"]
    failed = [j for j in jobs if j.status != "done"]
    total_bytes = sum(j.size for j in done)
    return {
        "total": len(jobs),
        "done": len(done),
        "failed": len(failed),
        "bytes": total_bytes,
        "failed_items": [(j.name, j.error) for j in failed],
    }

def describe_results(jobs: Sequence[TransferJob]) -> list[str]:
    """把结果整理成几行人话，交给 UI 打印。"""
    stats = summarize(jobs)
    lines = [
        "",
        f"传输结束：成功 {stats['done']} / {stats['total']} 个文件，"
        f"共 {human_size(stats['bytes'])}",
    ]
    for job in jobs:
        if job.status == "done":
            dest = job.result.get("name") or job.name
            lines.append(f"  OK   {dest}  ({human_size(job.size)})")
        else:
            lines.append(f"  FAIL {job.name}  {job.error}")
    return lines


# =============================================================================
# 模块：gui（tkinter 缺失时整体跳过，不影响命令行功能）
# =============================================================================

try:
    import tkinter as tk
    import tkinter.font as tkfont
    from tkinter import filedialog, messagebox, ttk

    _TK_OK = True
except ImportError:
    _TK_OK = False

if _TK_OK:

    """图形界面：把命令行操作包成「发送 / 接收」两个页面。

    设计原则
    --------
    * 能不让人打的都不让人打：设备自动发现、目录默认给好、文件用系统选择器。
    * 唯一必须手动输入的是配对码——这是安全设计的一部分，不能省。
    * 布局全部用 grid + weight，窗口拉大拉小都由内容自适应，不写死像素坐标。
    * 所有耗时操作跑在后台线程的 asyncio 事件循环里，界面线程只负责渲染。
    """

    import asyncio
    import concurrent.futures
    import os
    import queue
    import sys
    import threading
    import time
    import traceback
    from pathlib import Path
    from typing import Any, Callable

    from tkinter import filedialog, messagebox, ttk

    WINDOW_W, WINDOW_H = 980, 780
    MIN_W, MIN_H = 840, 700

    MUTED = "#6b6b6b"
    OK_COLOR = "#1a7f37"
    ERR_COLOR = "#c0392b"
    ACCENT = "#0b6bcb"

    # ---------------------------------------------------------------- 异步桥

    def _set_result(fut: asyncio.Future, value: Any) -> None:
        if not fut.done():
            fut.set_result(value)

    class AsyncBridge:
        """后台线程跑 asyncio 事件循环，UI 线程通过队列收结果。

        tkinter 只能在主线程操作，所以后台线程一律用 post() 把回调排进队列，
        由主线程的 pump() 定时排空。反过来（主线程 → loop）用 resolve()。
        """

        def __init__(self) -> None:
            self.loop = asyncio.new_event_loop()
            self._queue: queue.Queue[tuple[Callable, tuple]] = queue.Queue()
            self._thread = threading.Thread(target=self._run, name="kc-async", daemon=True)
            self._thread.start()

        def _run(self) -> None:
            asyncio.set_event_loop(self.loop)
            self.loop.run_forever()

        def submit(self, coro) -> concurrent.futures.Future:
            return asyncio.run_coroutine_threadsafe(coro, self.loop)

        def post(self, fn: Callable, *args: Any) -> None:
            self._queue.put((fn, args))

        def resolve(self, fut: asyncio.Future, value: Any) -> None:
            self.loop.call_soon_threadsafe(_set_result, fut, value)

        def pump(self, root: tk.Misc, interval: int = 40) -> None:
            def tick() -> None:
                for _ in range(300):
                    try:
                        fn, args = self._queue.get_nowait()
                    except queue.Empty:
                        break
                    try:
                        fn(*args)
                    except Exception:
                        traceback.print_exc()
                root.after(interval, tick)

            root.after(interval, tick)

        def shutdown(self) -> None:
            try:
                self.loop.call_soon_threadsafe(self.loop.stop)
            except RuntimeError:
                pass

    # ---------------------------------------------------------------- 主题

    class Fonts:
        def __init__(self, root: tk.Misc) -> None:
            base = tkfont.nametofont("TkDefaultFont")
            size = abs(int(base.actual("size") or 10))
            size = max(9, min(size, 11))
            self.body = base.copy()
            self.body.configure(size=size + 1)
            self.small = base.copy()
            self.small.configure(size=max(size - 1, 8))
            self.title = base.copy()
            self.title.configure(size=size + 4, weight="bold")
            self.button = base.copy()
            self.button.configure(size=size + 1)
            self.code = base.copy()
            self.code.configure(size=size + 16, weight="bold")
            self.mono = tkfont.nametofont("TkFixedFont").copy()
            self.mono.configure(size=size)

    def setup_styles(root: tk.Misc, fonts: Fonts) -> None:
        style = ttk.Style(root)
        style.configure("Title.TLabel", font=fonts.title)
        style.configure("Body.TLabel", font=fonts.body)
        style.configure("Small.TLabel", font=fonts.small)
        style.configure("Muted.TLabel", font=fonts.small, foreground=MUTED)
        style.configure("Ok.TLabel", font=fonts.small, foreground=OK_COLOR)
        style.configure("Err.TLabel", font=fonts.small, foreground=ERR_COLOR)
        style.configure("Code.TLabel", font=fonts.code)
        style.configure("Primary.TButton", font=fonts.button, padding=(12, 9))
        style.configure("Treeview", font=fonts.body, rowheight=30)
        style.configure("Treeview.Heading", font=fonts.small)
        try:
            style.map(
                "Primary.TButton",
                background=[("active", ACCENT)],
            )
        except tk.TclError:
            pass

    # ---------------------------------------------------------------- 配对对话框

    class PairDialog(tk.Toplevel):
        """唯一需要用户手动输入的地方。"""

        def __init__(self, parent: tk.Misc, device_name: str, fonts: Fonts) -> None:
            super().__init__(parent)
            self.title("配对")
            self.result: str | None = None
            self.fonts = fonts
            self.resizable(False, False)
            self.configure(padx=24, pady=20)
            self.transient(parent)

            ttk.Label(self, text=f"连接 {device_name}", style="Title.TLabel").grid(
                row=0, column=0, sticky="w"
            )
            ttk.Label(
                self,
                text="请打开对方屏幕上显示的 6 位配对码，输入后即可长期免密连接。",
                style="Muted.TLabel",
                wraplength=340,
                justify="left",
            ).grid(row=1, column=0, sticky="w", pady=(6, 16))

            vcmd = (self.register(self._validate), "%P")
            self.entry = ttk.Entry(
                self,
                font=fonts.code,
                justify="center",
                width=8,
                validate="key",
                validatecommand=vcmd,
            )
            self.entry.grid(row=2, column=0, sticky="ew")
            self.entry.bind("<Return>", lambda _e: self._ok())
            self.entry.bind("<KeyRelease>", lambda _e: self._sync_state())

            self.hint = ttk.Label(self, text="", style="Muted.TLabel", wraplength=340)
            self.hint.grid(row=3, column=0, sticky="w", pady=(8, 0))

            btns = ttk.Frame(self)
            btns.grid(row=4, column=0, sticky="e", pady=(18, 0))
            ttk.Button(btns, text="取消", command=self._cancel).grid(row=0, column=0, padx=(0, 8))
            self.ok_btn = tk.Button(
                btns,
                text="连接",
                command=self._ok,
                font=self.fonts.button,
                bg=ACCENT,
                fg="white",
                activebackground="#0957a6",
                activeforeground="white",
                disabledforeground="#e6e6e6",
                relief="flat",
                bd=0,
                highlightthickness=0,
                cursor="hand2",
                padx=22,
                pady=6,
            )
            self.ok_btn.grid(row=0, column=1)

            self.bind("<Escape>", lambda _e: self._cancel())
            self.protocol("WM_DELETE_WINDOW", self._cancel)

            self.update_idletasks()
            self._center(parent)
            self._sync_state()
            self.grab_set()
            self.entry.focus_set()

        def _center(self, parent: tk.Misc) -> None:
            px, py = parent.winfo_rootx(), parent.winfo_rooty()
            pw, ph = parent.winfo_width(), parent.winfo_height()
            w, h = self.winfo_width(), self.winfo_height()
            self.geometry(f"+{px + (pw - w) // 2}+{py + (ph - h) // 3}")

        @staticmethod
        def _validate(proposed: str) -> bool:
            return len(proposed) <= 6 and (proposed == "" or proposed.isdigit())

        def _sync_state(self) -> None:
            self.ok_btn.configure(state="normal" if len(self.entry.get()) == 6 else "disabled")

        def _ok(self) -> None:
            value = self.entry.get()
            if len(value) != 6:
                self.hint.configure(text="配对码是 6 位数字", style="Err.TLabel")
                return
            self.result = value
            self.destroy()

        def _cancel(self) -> None:
            self.result = None
            self.destroy()

    # ---------------------------------------------------------------- 发送页

    class SendPanel(ttk.Frame):
        def __init__(self, master: tk.Misc, app: "App") -> None:
            super().__init__(master, padding=(18, 14, 18, 14))
            self.app = app
            self.bridge = app.bridge
            self.identity = app.identity
            self.fonts = app.fonts

            self.files: list[Path] = []
            self.peers: list[DeviceInfo] = []
            self.busy = False
            self.total_bytes = 0
            self.progress_map: dict[int, tuple[int, int]] = {}
            self._started_at = 0.0

            self._build()
            self._sync_buttons()

        # ------------------------------------------------------------ 构建

        def _build(self) -> None:
            self.columnconfigure(0, weight=1)
            self.rowconfigure(1, weight=2, minsize=110)
            self.rowconfigure(3, weight=3, minsize=140)
            self.rowconfigure(6, weight=0, minsize=125)

            # 目标设备
            head = ttk.Frame(self)
            head.grid(row=0, column=0, sticky="ew", pady=(0, 6))
            head.columnconfigure(1, weight=1)
            ttk.Label(head, text="目标设备", style="Title.TLabel").grid(row=0, column=0, sticky="w")
            self.device_count = ttk.Label(head, text="", style="Muted.TLabel")
            self.device_count.grid(row=0, column=1, sticky="w", padx=(10, 0))
            self.scan_btn = ttk.Button(head, text="刷新", width=6, command=self.scan)
            self.scan_btn.grid(row=0, column=2, sticky="e")

            dev_box = ttk.Frame(self)
            dev_box.grid(row=1, column=0, sticky="nsew")
            dev_box.columnconfigure(0, weight=1)
            dev_box.rowconfigure(0, weight=1)

            self.device_tree = ttk.Treeview(
                dev_box,
                columns=("name", "plat", "state", "addr"),
                show="headings",
                height=4,
                selectmode="browse",
            )
            for col, text, width, stretch, anchor in (
                ("name", "设备", 200, True, "w"),
                ("plat", "系统", 90, False, "center"),
                ("state", "状态", 90, False, "center"),
                ("addr", "地址", 180, True, "w"),
            ):
                self.device_tree.heading(col, text=text)
                self.device_tree.column(col, width=width, minwidth=70, stretch=stretch, anchor=anchor)
            self.device_tree.grid(row=0, column=0, sticky="nsew")
            self.device_tree.bind("<<TreeviewSelect>>", lambda _e: self._sync_buttons())

            dev_sb = ttk.Scrollbar(dev_box, orient="vertical", command=self.device_tree.yview)
            self.device_tree.configure(yscrollcommand=dev_sb.set)
            dev_sb.grid(row=0, column=1, sticky="ns")

            # 待发送文件
            head2 = ttk.Frame(self)
            head2.grid(row=2, column=0, sticky="ew", pady=(14, 6))
            head2.columnconfigure(1, weight=1)
            ttk.Label(head2, text="待发送文件", style="Title.TLabel").grid(row=0, column=0, sticky="w")
            self.file_count = ttk.Label(head2, text="", style="Muted.TLabel")
            self.file_count.grid(row=0, column=1, sticky="w", padx=(10, 0))
            ttk.Button(head2, text="添加文件", command=self.add_files).grid(row=0, column=2, padx=(0, 6))
            ttk.Button(head2, text="添加文件夹", command=self.add_folder).grid(row=0, column=3, padx=(0, 6))
            ttk.Button(head2, text="清空", width=6, command=self.clear_files).grid(row=0, column=4)

            file_box = ttk.Frame(self)
            file_box.grid(row=3, column=0, sticky="nsew")
            file_box.columnconfigure(0, weight=1)
            file_box.rowconfigure(0, weight=1)

            self.file_tree = ttk.Treeview(
                file_box,
                columns=("name", "size", "where"),
                show="headings",
                selectmode="extended",
            )
            for col, text, width, stretch, anchor in (
                ("name", "文件名", 280, True, "w"),
                ("size", "大小", 100, False, "e"),
                ("where", "所在目录", 220, True, "w"),
            ):
                self.file_tree.heading(col, text=text)
                self.file_tree.column(col, width=width, minwidth=60, stretch=stretch, anchor=anchor)
            self.file_tree.grid(row=0, column=0, sticky="nsew")
            self.file_tree.bind("<Delete>", lambda _e: self.remove_selected())
            self.file_tree.bind("<<TreeviewSelect>>", lambda _e: self._sync_buttons())

            file_sb = ttk.Scrollbar(file_box, orient="vertical", command=self.file_tree.yview)
            self.file_tree.configure(yscrollcommand=file_sb.set)
            file_sb.grid(row=0, column=1, sticky="ns")

            self.empty_hint = ttk.Label(
                self,
                text="点「添加文件」或「添加文件夹」开始；文件夹会递归展开，系统垃圾文件自动跳过。",
                style="Muted.TLabel",
            )
            self.empty_hint.grid(row=4, column=0, sticky="w", pady=(6, 0))

            # 发送按钮
            self.send_btn = tk.Button(
                self,
                text="发送",
                command=self.start_send,
                font=self.fonts.button,
                bg=ACCENT,
                fg="white",
                activebackground="#0957a6",
                activeforeground="white",
                disabledforeground="#e6e6e6",
                relief="flat",
                bd=0,
                highlightthickness=0,
                cursor="hand2",
                pady=10,
            )
            self.send_btn.grid(row=5, column=0, sticky="ew", pady=(12, 10))

            # 进度
            prog = ttk.LabelFrame(self, text=" 进度 ", padding=(14, 10))
            prog.grid(row=6, column=0, sticky="ew")
            prog.columnconfigure(0, weight=1)

            self.prog_text = ttk.Label(prog, text="尚未开始", style="Body.TLabel")
            self.prog_text.grid(row=0, column=0, sticky="w")
            self.prog_speed = ttk.Label(prog, text="", style="Muted.TLabel")
            self.prog_speed.grid(row=0, column=1, sticky="e")

            self.prog_bar = ttk.Progressbar(prog, mode="determinate", maximum=100)
            self.prog_bar.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(8, 6))

            self.prog_detail = ttk.Label(prog, text="", style="Muted.TLabel")
            self.prog_detail.grid(row=2, column=0, columnspan=2, sticky="w")

        # ------------------------------------------------------------ 设备发现

        def scan(self) -> None:
            if self.busy:
                return
            self.scan_btn.configure(state="disabled", text="搜索中")
            self.device_count.configure(text="正在搜索局域网…")
            self.bridge.submit(self._scan_task())

        async def _scan_task(self) -> None:
            try:
                peers = await discover(timeout=2.0, device_id=self.identity.device_id)
            except Exception as exc:  # 网络异常不应该让界面卡住
                self.bridge.post(self._scan_done, [], str(exc))
                return
            self.bridge.post(self._scan_done, peers, "")

        def _scan_done(self, peers: list[Peer], error: str) -> None:
            self.scan_btn.configure(state="normal", text="刷新")
            self.peers = [p.to_info() for p in peers]

            selected = self.selected_device_id()
            self.device_tree.delete(*self.device_tree.get_children())

            for info in self.peers:
                paired = bool(self.identity.peer_token(info.device_id))
                self.device_tree.insert(
                    "",
                    "end",
                    iid=info.device_id,
                    values=(
                        f"  {info.name}",
                        platform_name(info.platform),
                        "已配对" if paired else "未配对",
                        f"  {info.addr or '-'}",
                    ),
                )

            if selected and self.device_tree.exists(selected):
                self.device_tree.selection_set(selected)
            elif self.peers:
                self.device_tree.selection_set(self.peers[0].device_id)

            if error:
                self.device_count.configure(text=f"搜索失败：{error}", style="Err.TLabel")
            elif not self.peers:
                self.device_count.configure(
                    text="没有发现设备。确认对方已开启接收，且两台机器在同一 Wi-Fi。",
                    style="Muted.TLabel",
                )
            else:
                self.device_count.configure(text=f"发现 {len(self.peers)} 台", style="Muted.TLabel")
            self._sync_buttons()

        def selected_device_id(self) -> str | None:
            selection = self.device_tree.selection()
            return selection[0] if selection else None

        def selected_peer(self) -> DeviceInfo | None:
            device_id = self.selected_device_id()
            if not device_id:
                return None
            for info in self.peers:
                if info.device_id == device_id:
                    return info
            return None

        # ------------------------------------------------------------ 文件管理

        def add_files(self) -> None:
            paths = filedialog.askopenfilenames(parent=self, title="选择要发送的文件")
            if paths:
                self._add([Path(p) for p in paths])

        def add_folder(self) -> None:
            folder = filedialog.askdirectory(parent=self, title="选择要发送的文件夹")
            if folder:
                self._add([Path(folder)])

        def _add(self, paths: list[Path]) -> None:
            try:
                found = scan_paths(paths, recursive=True)
            except FileNotFoundError as exc:
                messagebox.showerror("找不到文件", str(exc), parent=self)
                return

            existing = {p.resolve() for p in self.files}
            added = 0
            for path in found:
                if path.resolve() in existing:
                    continue
                self.files.append(path)
                existing.add(path.resolve())
                added += 1

            if not added and found:
                self.app.set_status("这些文件已经在列表里了")
            self._refresh_file_tree()

        def remove_selected(self) -> None:
            selection = set(self.file_tree.selection())
            if not selection:
                return
            self.files = [
                f for i, f in enumerate(self.files) if str(i) not in selection
            ]
            self._refresh_file_tree()

        def clear_files(self) -> None:
            self.files.clear()
            self._refresh_file_tree()

        def _refresh_file_tree(self) -> None:
            self.file_tree.delete(*self.file_tree.get_children())
            self.total_bytes = 0

            for index, path in enumerate(self.files):
                try:
                    size = path.stat().st_size
                except OSError:
                    size = 0
                self.total_bytes += size
                self.file_tree.insert(
                    "",
                    "end",
                    iid=str(index),
                    values=(f"  {path.name}", f"{human_size(size)}   ", f"   {path.parent}"),
                )

            if self.files:
                self.file_count.configure(
                    text=f"{len(self.files)} 个文件 · {human_size(self.total_bytes)}",
                    style="Muted.TLabel",
                )
                self.empty_hint.grid_remove()
            else:
                self.file_count.configure(text="", style="Muted.TLabel")
                self.empty_hint.grid()
            self._sync_buttons()

        # ------------------------------------------------------------ 状态联动

        def _sync_buttons(self) -> None:
            ready = bool(self.selected_device_id()) and bool(self.files) and not self.busy
            self.send_btn.configure(state="normal" if ready else "disabled")
            if self.busy:
                label = "正在发送…"
            elif not self.files:
                label = "发送（先添加文件）"
            elif not self.selected_device_id():
                label = "发送（先选一台设备）"
            else:
                label = f"发送 {len(self.files)} 个文件 · {human_size(self.total_bytes)}"
            self.send_btn.configure(text=label)

        def set_busy(self, busy: bool) -> None:
            self.busy = busy
            self.scan_btn.configure(state="disabled" if busy else "normal")
            self._sync_buttons()

        # ------------------------------------------------------------ 发送流程

        def start_send(self) -> None:
            if self.busy:
                return
            target = self.selected_peer()
            if target is None:
                messagebox.showinfo("还没选设备", "请先在上面的设备列表里选一台。", parent=self)
                return
            if not self.files:
                messagebox.showinfo("还没选文件", "先点「添加文件」或「添加文件夹」。", parent=self)
                return

            self.set_busy(True)
            self.progress_map = {i: (0, p.stat().st_size if p.exists() else 0) for i, p in enumerate(self.files)}
            self._started_at = time.monotonic()
            self.prog_bar["value"] = 0
            self.prog_text.configure(text="正在连接…", style="Body.TLabel")
            self.prog_speed.configure(text="")
            self.prog_detail.configure(text="", style="Muted.TLabel")

            self.bridge.submit(self._send_task(target, list(self.files)))

        async def _send_task(self, target: DeviceInfo, files: list[Path]) -> None:
            try:
                state = await self._probe(target)
            except Exception as exc:
                self.bridge.post(self._finish, f"连不上 {target.name}：{exc}", True)
                return

            code: str | None = None
            if not state.get("authorized"):
                if not state.get("pairing_enabled", True):
                    self.bridge.post(
                        self._finish,
                        f"{target.name} 已关闭配对功能，需要对方在本机授权后才能连接",
                        True,
                    )
                    return
                code = await self._ask_code(target.name)
                if code is None:
                    self.bridge.post(self._finish, "已取消", False)
                    return

            self.bridge.post(self.set_progress_text, "发送中…")

            try:
                jobs = await send_files(
                    target,
                    self.identity,
                    files,
                    jobs=3,
                    ui=NullUI(),
                    code_provider=(lambda _prompt: code) if code else None,
                    reporter_factory=lambda job, index: GuiReporter(self, index, job),
                )
            except Exception as exc:
                self.bridge.post(self._finish, f"发送失败：{exc}", True)
                return
            self.bridge.post(self._send_done, jobs)

        async def _probe(self, target: DeviceInfo) -> dict[str, Any]:
            conn = await connect_peer(target, self.identity)
            try:
                return await ping(conn)
            finally:
                await conn.close()

        async def _ask_code(self, device_name: str) -> str | None:
            fut = asyncio.get_running_loop().create_future()
            self.bridge.post(self._show_pair_dialog, device_name, fut)
            return await fut

        def _show_pair_dialog(self, device_name: str, fut: asyncio.Future) -> None:
            dialog = PairDialog(self, device_name, self.fonts)
            self.wait_window(dialog)
            self.bridge.resolve(fut, dialog.result)

        # ------------------------------------------------------------ 进度回调

        def update_file(self, index: int, done: int, size: int) -> None:
            self.progress_map[index] = (done, size)
            total_done = sum(min(d, s) for d, s in self.progress_map.values())
            total = sum(s for _d, s in self.progress_map.values()) or 1
            pct = total_done / total * 100

            self.prog_bar["value"] = pct
            self.prog_text.configure(
                text=f"{pct:.1f}%    {human_size(total_done)} / {human_size(total)}"
            )
            elapsed = max(time.monotonic() - self._started_at, 0.001)
            self.prog_speed.configure(text=human_speed(total_done / elapsed))

        def set_progress_text(self, text: str) -> None:
            self.prog_text.configure(text=text, style="Body.TLabel")

        def set_detail(self, text: str, error: bool = False) -> None:
            self.prog_detail.configure(text=text, style="Err.TLabel" if error else "Muted.TLabel")

        def _finish(self, message: str, error: bool = False) -> None:
            self.set_busy(False)
            self.prog_text.configure(text=message, style="Err.TLabel" if error else "Body.TLabel")
            self.prog_speed.configure(text="")

        def _send_done(self, jobs: list[TransferJob]) -> None:
            self.set_busy(False)
            stats = summarize(jobs)
            if stats["failed"] == 0:
                self.prog_bar["value"] = 100
                self.prog_text.configure(
                    text=f"完成：{stats['done']} 个文件，{human_size(stats['bytes'])}",
                    style="Body.TLabel",
                )
                self.prog_detail.configure(
                    text=f"已校验并保存到 {self._target_name()}", style="Ok.TLabel"
                )
                self.app.set_status("发送完成")
            else:
                failed = "；".join(f"{n}（{e}）" for n, e in stats["failed_items"][:3])
                self.prog_text.configure(
                    text=f"有 {stats['failed']} 个文件没发出去", style="Err.TLabel"
                )
                self.prog_detail.configure(text=failed, style="Err.TLabel")
                self.app.set_status("部分文件发送失败")

        def _target_name(self) -> str:
            peer = self.selected_peer()
            return peer.name if peer else "对方"

    class GuiReporter(Reporter):
        """把单文件进度回灌到界面，带节流，避免消息队列堆积。"""

        def __init__(self, panel: SendPanel, index: int, job: TransferJob) -> None:
            self.panel = panel
            self.index = index
            self.job = job
            self.done = 0
            self.size = job.size
            self._last = 0.0

        def begin(self, size: int, resumed_from: int) -> None:
            self.size = size
            self.done = resumed_from
            self._push(force=True)

        def advance(self, nbytes: int) -> None:
            self.done += nbytes
            now = time.monotonic()
            if now - self._last >= 0.08:
                self._last = now
                self._push()

        def retry(self, attempt: int, reason: str, delay: float) -> None:
            self.panel.bridge.post(
                self.panel.set_detail,
                f"{self.job.name} 连接中断，第 {attempt} 次重试（{delay:.1f}s 后）",
                False,
            )

        def finished(self, result: dict[str, Any]) -> None:
            self.done = self.size
            self._push(force=True)

        def _push(self, force: bool = False) -> None:
            if force:
                self._last = time.monotonic()
            self.panel.bridge.post(self.panel.update_file, self.index, self.done, self.size)

    # ---------------------------------------------------------------- 接收页

    class ReceivePanel(ttk.Frame):
        def __init__(self, master: tk.Misc, app: "App") -> None:
            super().__init__(master, padding=(18, 14, 18, 14))
            self.app = app
            self.bridge = app.bridge
            self.identity = app.identity
            self.fonts = app.fonts
            self.receiver: Receiver | None = None

            self._build()
            self._refresh_devices()
            self._tick()

        # ------------------------------------------------------------ 构建

        def _build(self) -> None:
            self.columnconfigure(0, weight=1)
            self.rowconfigure(4, weight=1, minsize=96)
            self.rowconfigure(6, weight=3, minsize=150)

            # 保存目录
            row = ttk.Frame(self)
            row.grid(row=0, column=0, sticky="ew")
            row.columnconfigure(1, weight=1)
            ttk.Label(row, text="保存到", style="Title.TLabel").grid(row=0, column=0, sticky="w")
            self.dir_var = tk.StringVar(value=str(Path.home() / "Downloads" / "KuaiChuan"))
            self.dir_label = ttk.Label(
                row, textvariable=self.dir_var, style="Body.TLabel", anchor="w"
            )
            self.dir_label.grid(row=0, column=1, sticky="ew", padx=(10, 10))
            self.dir_btn = ttk.Button(row, text="更改", width=6, command=self.choose_dir)
            self.dir_btn.grid(row=0, column=2)

            # 状态卡片
            card = ttk.LabelFrame(self, text=" 接收状态 ", padding=(16, 12))
            card.grid(row=1, column=0, sticky="ew", pady=(14, 0))
            card.columnconfigure(1, weight=1)

            self.state_label = ttk.Label(card, text="未启动", style="Title.TLabel")
            self.state_label.grid(row=0, column=0, columnspan=2, sticky="w")

            self.state_hint = ttk.Label(
                card,
                text="点下面的按钮开始接收，之后本机的配对码会显示在这里。",
                style="Muted.TLabel",
                wraplength=680,
                justify="left",
            )
            self.state_hint.grid(row=1, column=0, columnspan=2, sticky="w", pady=(4, 12))

            ttk.Label(card, text="配对码", style="Small.TLabel").grid(row=2, column=0, sticky="w")
            self.code_label = ttk.Label(card, text="------", style="Code.TLabel")
            self.code_label.grid(row=2, column=1, sticky="w", padx=(16, 0))

            ttk.Label(card, text="本机地址", style="Small.TLabel").grid(row=3, column=0, sticky="w", pady=(8, 0))
            self.addr_label = ttk.Label(card, text="-", style="Body.TLabel")
            self.addr_label.grid(row=3, column=1, sticky="w", padx=(16, 0), pady=(8, 0))

            self.toggle_btn = tk.Button(
                self,
                text="启动接收",
                command=self.toggle,
                font=self.fonts.button,
                bg=ACCENT,
                fg="white",
                activebackground="#0957a6",
                activeforeground="white",
                disabledforeground="#e6e6e6",
                relief="flat",
                bd=0,
                highlightthickness=0,
                cursor="hand2",
                pady=10,
            )
            self.toggle_btn.grid(row=2, column=0, sticky="ew", pady=(12, 12))

            # 已授权设备
            head = ttk.Frame(self)
            head.grid(row=3, column=0, sticky="ew")
            head.columnconfigure(1, weight=1)
            ttk.Label(head, text="已授权设备", style="Title.TLabel").grid(row=0, column=0, sticky="w")
            self.dev_count = ttk.Label(head, text="", style="Muted.TLabel")
            self.dev_count.grid(row=0, column=1, sticky="w", padx=(10, 0))
            ttk.Button(head, text="撤销选中", command=self.revoke_selected).grid(row=0, column=2)

            list_box = ttk.Frame(self)
            list_box.grid(row=4, column=0, sticky="nsew", pady=(6, 0))
            list_box.columnconfigure(0, weight=1)
            list_box.rowconfigure(0, weight=1)

            self.dev_tree = ttk.Treeview(
                list_box,
                columns=("name", "id", "when"),
                show="headings",
                height=2,
                selectmode="browse",
            )
            for col, text, width, stretch, anchor in (
                ("name", "设备", 230, True, "w"),
                ("id", "设备 ID", 200, True, "w"),
                ("when", "授权时间", 170, False, "w"),
            ):
                self.dev_tree.heading(col, text=text)
                self.dev_tree.column(col, width=width, minwidth=80, stretch=stretch, anchor=anchor)
            self.dev_tree.grid(row=0, column=0, sticky="nsew")

            dev_sb = ttk.Scrollbar(list_box, orient="vertical", command=self.dev_tree.yview)
            self.dev_tree.configure(yscrollcommand=dev_sb.set)
            dev_sb.grid(row=0, column=1, sticky="ns")

            # 日志
            ttk.Label(self, text="接收记录", style="Title.TLabel").grid(
                row=5, column=0, sticky="nw", pady=(14, 6)
            )
            log_box = ttk.Frame(self)
            log_box.grid(row=6, column=0, sticky="nsew")
            log_box.columnconfigure(0, weight=1)
            log_box.rowconfigure(0, weight=1)

            self.log = tk.Text(
                log_box,
                height=6,
                wrap="word",
                font=self.fonts.small,
                relief="solid",
                borderwidth=1,
                state="disabled",
                padx=8,
                pady=6,
            )
            self.log.grid(row=0, column=0, sticky="nsew")
            log_sb = ttk.Scrollbar(log_box, orient="vertical", command=self.log.yview)
            self.log.configure(yscrollcommand=log_sb.set)
            log_sb.grid(row=0, column=1, sticky="ns")

        # ------------------------------------------------------------ 启停

        def choose_dir(self) -> None:
            folder = filedialog.askdirectory(
                parent=self, title="选择接收目录", initialdir=self.dir_var.get()
            )
            if folder:
                self.dir_var.set(folder)

        def toggle(self) -> None:
            if self.receiver is None:
                self.start_receive()
            else:
                self.stop_receive()

        def start_receive(self) -> None:
            target = Path(self.dir_var.get()).expanduser()
            try:
                target.mkdir(parents=True, exist_ok=True)
            except OSError as exc:
                messagebox.showerror("目录不可用", f"无法使用 {target}：{exc}", parent=self)
                return

            self.toggle_btn.configure(state="disabled", text="启动中…")
            self.state_label.configure(text="启动中…")
            self.bridge.submit(self._run_receiver(target))

        async def _run_receiver(self, target: Path) -> None:
            try:
                receiver = Receiver(
                    self.identity,
                    target,
                    log=lambda msg: self.bridge.post(self.append_log, msg),
                )
                await receiver.start()
            except OSError as exc:
                self.bridge.post(self._start_failed, f"端口被占用或没有权限：{exc}")
                return
            except Exception as exc:
                self.bridge.post(self._start_failed, str(exc))
                return

            self.bridge.post(self._on_started, receiver)
            try:
                await receiver.serve_forever()
            except asyncio.CancelledError:
                pass
            finally:
                self.bridge.post(self._on_stopped)

        def _start_failed(self, message: str) -> None:
            self.toggle_btn.configure(
                state="normal",
                text="启动接收",
                bg=ACCENT,
                fg="white",
                activebackground="#0957a6",
                activeforeground="white",
                relief="flat",
                bd=0,
            )
            self.state_label.configure(text="启动失败", style="Title.TLabel")
            self.state_hint.configure(text=message, style="Err.TLabel")
            self.app.set_status("接收端启动失败")

        def _on_started(self, receiver: Receiver) -> None:
            self.receiver = receiver
            self.toggle_btn.configure(
                state="normal",
                text="停止接收",
                bg="#ffffff",
                fg="#333333",
                activebackground="#f0f0f0",
                activeforeground="#333333",
                relief="solid",
                bd=1,
            )
            self.state_label.configure(text="正在接收", style="Title.TLabel")
            self.state_hint.configure(
                text="在另一台电脑上运行发送端，输入下面的配对码即可连接。"
                "这个窗口不要关，关了对方就传不进来。",
                style="Muted.TLabel",
            )
            self.addr_label.configure(text=f"{local_ip()}:{receiver.port}")
            self.append_log(f"接收端已启动，保存到 {receiver.dest_dir}")
            self.app.set_status("接收端已启动")

        def _on_stopped(self) -> None:
            self.receiver = None
            self.toggle_btn.configure(
                state="normal",
                text="启动接收",
                bg=ACCENT,
                fg="white",
                activebackground="#0957a6",
                activeforeground="white",
                relief="flat",
                bd=0,
            )
            self.state_label.configure(text="未启动", style="Title.TLabel")
            self.state_hint.configure(
                text="点下面的按钮开始接收，之后本机的配对码会显示在这里。",
                style="Muted.TLabel",
            )
            self.code_label.configure(text="------")
            self.addr_label.configure(text="-")
            self.app.set_status("接收端已停止")

        def stop_receive(self) -> None:
            receiver = self.receiver
            if receiver is None:
                return
            self.toggle_btn.configure(state="disabled", text="停止中…")
            self.bridge.submit(self._stop_task(receiver))
            self.append_log("正在停止接收端…")

        async def _stop_task(self, receiver: Receiver) -> None:
            await receiver.stop()

        # ------------------------------------------------------------ 展示

        def _tick(self) -> None:
            if self.receiver is not None:
                gate = self.receiver.gate
                if gate.enabled:
                    left = gate.seconds_left()
                    self.code_label.configure(text=gate.code)
                    self.state_hint.configure(
                        text=f"配对码 {left} 秒后自动刷新。对方输入一次就会记住，之后不用再输。",
                        style="Muted.TLabel",
                    )
                else:
                    self.code_label.configure(text="已关闭")
                    self.state_hint.configure(
                        text="配对功能已关闭，只接受已授权设备。", style="Muted.TLabel"
                    )
            self.after(1000, self._tick)

        def append_log(self, message: str) -> None:
            stamp = time.strftime("%H:%M:%S")
            self.log.configure(state="normal")
            self.log.insert("end", f"[{stamp}] {message}\n")
            self.log.see("end")
            self.log.configure(state="disabled")
            if "新设备已授权" in message:
                self._refresh_devices()

        def _refresh_devices(self) -> None:
            self.dev_tree.delete(*self.dev_tree.get_children())
            devices = self.identity.authorized_devices
            for device_id, record in devices.items():
                issued = record.get("issued_at")
                when = time.strftime("%Y-%m-%d %H:%M", time.localtime(issued)) if issued else "-"
                self.dev_tree.insert(
                    "",
                    "end",
                    iid=device_id,
                    values=(f"  {record.get('name') or '未知设备'}", f"  {device_id}", f"  {when}"),
                )
            self.dev_count.configure(text=f"{len(devices)} 台" if devices else "暂无", style="Muted.TLabel")

        def revoke_selected(self) -> None:
            selection = self.dev_tree.selection()
            if not selection:
                messagebox.showinfo("没选设备", "先在列表里选一台设备。", parent=self)
                return
            device_id = selection[0]
            if device_id not in self.identity.authorized_devices:
                self._refresh_devices()
                return
            if not messagebox.askyesno(
                "撤销授权",
                "撤销后这台设备不能再往本机传文件，需要重新配对。确定吗？",
                parent=self,
            ):
                return
            self.identity.revoke_token(device_id)
            self._refresh_devices()
            self.append_log(f"已撤销 {device_id} 的上传权限")

    # ---------------------------------------------------------------- 主窗口

    class App(tk.Tk):
        def __init__(self, home: str | None = None) -> None:
            super().__init__()
            self.title("快传 · 局域网文件传输")
            self.minsize(MIN_W, MIN_H)
            self._center(WINDOW_W, WINDOW_H)

            self.identity = Identity(home)
            self.fonts = Fonts(self)
            setup_styles(self, self.fonts)
            self.bridge = AsyncBridge()

            self._build()
            self.bridge.pump(self)
            self.protocol("WM_DELETE_WINDOW", self._on_close)
            self.after(250, self.send_panel.scan)

        def _center(self, width: int, height: int) -> None:
            sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
            width = min(width, sw - 80)
            height = min(height, sh - 120)
            x = max((sw - width) // 2, 0)
            y = max((sh - height) // 3, 0)
            self.geometry(f"{width}x{height}+{x}+{y}")

        def _build(self) -> None:
            self.columnconfigure(0, weight=1)
            self.rowconfigure(1, weight=1)

            header = ttk.Frame(self, padding=(18, 14, 18, 8))
            header.grid(row=0, column=0, sticky="ew")
            header.columnconfigure(1, weight=1)

            ttk.Label(header, text="快传", style="Title.TLabel").grid(row=0, column=0, sticky="w")
            self.header_info = ttk.Label(
                header, text=self._header_text(), style="Muted.TLabel"
            )
            self.header_info.grid(row=0, column=1, sticky="w", padx=(12, 0))
            ttk.Button(header, text="本机设置", command=self.show_settings).grid(row=0, column=2)

            self.notebook = ttk.Notebook(self)
            self.notebook.grid(row=1, column=0, sticky="nsew", padx=14, pady=(0, 8))

            self.send_panel = SendPanel(self.notebook, self)
            self.receive_panel = ReceivePanel(self.notebook, self)
            self.notebook.add(self.send_panel, text="  发送  ")
            self.notebook.add(self.receive_panel, text="  接收  ")
            self.notebook.bind("<<NotebookTabChanged>>", self._on_tab)

            self.status = ttk.Label(
                self, text="就绪", style="Muted.TLabel", padding=(18, 4, 18, 8)
            )
            self.status.grid(row=2, column=0, sticky="ew")

        def _header_text(self) -> str:
            return f"本机：{self.identity.name} · {platform_label()}"

        def app_refresh_header(self) -> None:
            self.header_info.configure(text=self._header_text())
            self.title(f"快传 · {self.identity.name}")

        def _on_tab(self, _event: object) -> None:
            if self.notebook.index("current") == 1:
                self.receive_panel._refresh_devices()
            elif not self.send_panel.peers:
                self.send_panel.scan()

        def set_status(self, text: str) -> None:
            self.status.configure(text=text)

        def show_settings(self) -> None:
            dialog = SettingsDialog(self, self.identity, self.fonts)
            self.wait_window(dialog)
            if dialog.renamed:
                self.app_refresh_header()

        def _on_close(self) -> None:
            try:
                if self.receive_panel.receiver is not None:
                    self.bridge.submit(self.receive_panel._stop_task(self.receive_panel.receiver))
            except Exception:
                pass
            self.bridge.shutdown()
            self.destroy()

    class SettingsDialog(tk.Toplevel):
        def __init__(self, parent: tk.Misc, identity: Identity, fonts: Fonts) -> None:
            super().__init__(parent)
            self.title("本机设置")
            self.resizable(False, False)
            self.configure(padx=24, pady=20)
            self.transient(parent)
            self.identity = identity
            self.renamed = False

            ttk.Label(self, text="设备名", style="Title.TLabel").grid(row=0, column=0, sticky="w")
            ttk.Label(
                self,
                text="对方在设备列表里看到的就是这个名字。",
                style="Muted.TLabel",
            ).grid(row=1, column=0, sticky="w", pady=(2, 8))

            self.name_var = tk.StringVar(value=identity.name)
            entry = ttk.Entry(self, textvariable=self.name_var, font=fonts.body, width=32)
            entry.grid(row=2, column=0, sticky="ew")
            entry.focus_set()
            entry.select_range(0, "end")

            ttk.Separator(self, orient="horizontal").grid(
                row=3, column=0, sticky="ew", pady=14
            )

            ttk.Label(self, text="设备 ID", style="Small.TLabel").grid(row=4, column=0, sticky="w")
            ttk.Label(self, text=identity.device_id, style="Body.TLabel").grid(row=5, column=0, sticky="w")

            ttk.Label(self, text="证书指纹", style="Small.TLabel").grid(row=6, column=0, sticky="w", pady=(8, 0))
            ttk.Label(
                self,
                text=identity.fingerprint or "未生成",
                style="Body.TLabel",
                wraplength=420,
                justify="left",
            ).grid(row=7, column=0, sticky="w")

            ttk.Label(
                self,
                text="指纹可以和对方屏幕上的值核对，不一致说明连接可能被劫持。",
                style="Muted.TLabel",
                wraplength=420,
                justify="left",
            ).grid(row=8, column=0, sticky="w", pady=(4, 0))

            btns = ttk.Frame(self)
            btns.grid(row=9, column=0, sticky="e", pady=(18, 0))
            ttk.Button(btns, text="取消", command=self.destroy).grid(row=0, column=0, padx=(0, 8))
            ttk.Button(btns, text="保存", style="Primary.TButton", command=self._save).grid(
                row=0, column=1
            )

            self.bind("<Return>", lambda _e: self._save())
            self.bind("<Escape>", lambda _e: self.destroy())

            self.update_idletasks()
            px, py = parent.winfo_rootx(), parent.winfo_rooty()
            pw, ph = parent.winfo_width(), parent.winfo_height()
            self.geometry(
                f"+{px + (pw - self.winfo_width()) // 2}+{py + (ph - self.winfo_height()) // 3}"
            )
            self.grab_set()

        def _save(self) -> None:
            name = self.name_var.get().strip()
            if not name:
                return
            if name != self.identity.name:
                self.identity.rename(name)
                self.renamed = True
            self.destroy()

    def run_gui(home: str | None = None) -> int:
        """入口：被 cli 调用。缺 tkinter 时给出可操作的提示。"""
        if sys.stdout is None:
            sys.stdout = open(os.devnull, "w")
        if sys.stderr is None:
            sys.stderr = open(os.devnull, "w")

        try:
            app = App(home)
        except tk.TclError as exc:
            print(f"无法打开窗口：{exc}", file=sys.stderr)
            print("如果没有图形环境，可以继续用命令行：kc --help", file=sys.stderr)
            return 1

        app.mainloop()
        return 0


# =============================================================================
# 模块：cli
# =============================================================================

"""命令行入口：serve / discover / send / peers / info / pending。

示例
----
  kc serve --dir ~/Downloads/快传        # 接收端（Mac 上跑这个）
  kc discover                            # 看看局域网里有谁在收文件
  kc send ./video.mov ./photos --to MacBook
"""

import argparse
import asyncio
import sys
import time
from pathlib import Path
from typing import Sequence

# ---------------------------------------------------------------- 输出助手

def _supports_color() -> bool:
    return sys.stdout.isatty()

def _bold(text: str) -> str:
    return f"\x1b[1m{text}\x1b[0m" if _supports_color() else text

def _dim(text: str) -> str:
    return f"\x1b[2m{text}\x1b[0m" if _supports_color() else text

def _ask(prompt: str) -> str:
    try:
        return input(prompt)
    except (EOFError, KeyboardInterrupt):
        return ""

def _peer_line(peer: Peer, identity: Identity, index: int | None = None) -> str:
    known = identity.get_peer(peer.device_id)
    state = "已配对" if (known and known.get("token")) else "未配对"
    prefix = f"{index}. " if index else ""
    fp = peer.fp.replace("sha256:", "")[:12] or "-"
    mode = "TLS" if peer.tls else "明文"
    return (
        f"  {prefix}{peer.name:<22} {platform_name(peer.platform):<8} "
        f"{peer.host}:{peer.port:<6} {mode:<5} "
        f"指纹 {fp:<14} {state}"
    )

def _print_peers(peers: Sequence[Peer], identity: Identity, numbered: bool = False) -> None:
    if not peers:
        print("  没有发现设备。确认对方已运行 `kc serve`，且两台机器在同一局域网。")
        return
    for i, peer in enumerate(peers, 1):
        print(_peer_line(peer, identity, i if numbered else None))

# ---------------------------------------------------------------- 目标解析

def _split_addr(addr: str) -> tuple[str, int]:
    if addr.startswith("["):  # [ipv6]:port
        host, _, rest = addr[1:].partition("]")
        port = rest.lstrip(":")
        return host, int(port) if port else DEFAULT_PORT
    if addr.count(":") == 1:
        host, port = addr.split(":")
        return host, int(port)
    return addr, DEFAULT_PORT

async def _resolve_target(identity: Identity, args) -> DeviceInfo | None:
    if args.addr:
        host, port = _split_addr(args.addr)
        # 如果以前和这个地址配对过，把 device_id/token 带回来
        for device_id, record in identity.peers.items():
            if record.get("addr") == f"{host}:{port}":
                return DeviceInfo(
                    device_id=device_id,
                    name=record.get("name") or host,
                    platform=record.get("platform") or "",
                    port=port,
                    tls=not args.plain,
                    fp=record.get("fp") or "",
                    addr=f"{host}:{port}",
                )
        return DeviceInfo(
            device_id="",
            name=host,
            platform="",
            port=port,
            tls=not args.plain,
            fp="",
            addr=f"{host}:{port}",
        )

    print(f"正在搜索局域网设备（{args.timeout:.0f}s）...")
    peers = await discover(timeout=args.timeout, device_id=identity.device_id)
    if not peers:
        print("没有发现任何接收端。")
        print(_dim("  - 确认对方运行了 `kc serve --dir <目录>`"))
        print(_dim("  - 确认两台机器连的是同一个 Wi-Fi / 热点"))
        print(_dim("  - 防火墙放行 UDP 47563 与 TCP 47564"))
        print(_dim("  - 也可以直接指定地址：kc send 文件 --addr 192.168.1.7:47564"))
        return None

    candidates = peers
    if args.to:
        needle = args.to.strip().lower()
        candidates = [
            p
            for p in peers
            if needle in p.name.lower() or p.device_id.lower().startswith(needle)
        ]
        if not candidates:
            print(f"没有匹配 '{args.to}' 的设备。当前发现：")
            _print_peers(peers, identity)
            return None

    if len(candidates) == 1:
        chosen = candidates[0]
    else:
        print("发现多台设备，请选择：")
        _print_peers(candidates, identity, numbered=True)
        if not sys.stdin.isatty():
            print("非交互环境下请用 --to <名称> 指定目标。")
            return None
        raw = _ask("输入序号（回车取消）：").strip()
        if not raw.isdigit() or not (1 <= int(raw) <= len(candidates)):
            print("已取消。")
            return None
        chosen = candidates[int(raw) - 1]

    print(f"目标：{_bold(chosen.name)}  {chosen.host}:{chosen.port}  "
          f"{'TLS' if chosen.tls else '明文'}")
    return chosen.to_info()

# ---------------------------------------------------------------- 子命令

def cmd_serve(args) -> int:
    identity = Identity(args.home)
    dest = Path(args.dir).expanduser() if args.dir else Path.home() / "Downloads" / "KuaiChuan"
    receiver = Receiver(
        identity,
        dest,
        host=args.host,
        port=args.port,
        allow_pairing=not args.no_pair,
        log=(lambda _m: None) if args.quiet else None,
    )

    async def runner() -> None:
        await receiver.start()
        if args.quiet:
            print(
                f"listening {local_ip()}:{receiver.port} dir={dest} "
                f"code={receiver.gate.code} pair_code={identity.base / 'pair_code.txt'}",
                flush=True,
            )
        try:
            await receiver.serve_forever()
        except asyncio.CancelledError:
            pass

    try:
        asyncio.run(runner())
    except KeyboardInterrupt:
        print("\n接收端已停止。")
    finally:
        receiver.close()
    return 0

def cmd_discover(args) -> int:
    identity = Identity(args.home)

    async def runner() -> list[Peer]:
        return await discover(timeout=args.timeout, device_id=identity.device_id)

    peers = asyncio.run(runner())
    print(f"发现 {len(peers)} 台设备：")
    _print_peers(peers, identity)
    return 0

def cmd_send(args) -> int:
    identity = Identity(args.home)
    try:
        manifest = scan_manifest(args.files, recursive=not args.no_recursive)
        paths = [Path(entry["path"]) for entry in manifest]
    except (OSError, ValueError, HttpError) as exc:
        print(f"错误：{exc}")
        return 2

    if not paths:
        print("没有可发送的文件（目录为空，或只包含系统垃圾文件）。")
        return 2

    total = sum(entry["size"] for entry in manifest)
    print(f"待发送 {len(paths)} 项，共 {human_size(total)}")

    code_provider = None
    if args.code:
        preset = args.code

        def code_provider(_prompt: str) -> str:  # type: ignore[misc]
            return preset
    elif not args.no_pair and sys.stdin.isatty():
        code_provider = _ask

    async def runner() -> int:
        target = await _resolve_target(identity, args)
        if target is None:
            return 3

        ui = NullUI() if args.quiet else ProgressUI()
        ui.log(
            f"发送到 {target.name}（{target.addr}）  {len(paths)} 个文件 / "
            f"{human_size(total)}  并发 {args.jobs}"
        )
        try:
            jobs = await send_files(
                target,
                identity,
                paths,
                jobs=args.jobs,
                manifest=manifest,
                verify=not args.no_verify,
                ui=ui,
                code_provider=code_provider,
            )
        except NotAuthorized as exc:
            print(f"\n未授权：{exc}")
            return 4
        except FingerprintMismatch as exc:
            print(f"\n安全告警：{exc}")
            print("如果对方重装了系统或重新生成了证书，可先 `kc forget <设备id>` 再配对。")
            return 5
        except (ConnectionError, OSError) as exc:
            print(f"\n连接失败：{exc}")
            print("若对端没有启用 TLS，可加 --plain 重试。")
            return 6

        for line in describe_results(jobs):
            print(line)
        return 0 if summarize(jobs)["failed"] == 0 else 1

    return asyncio.run(runner())

def cmd_peers(args) -> int:
    identity = Identity(args.home)
    if not identity.peers:
        print("还没有配对过的设备。")
        return 0
    print(f"已配对设备（{len(identity.peers)}）：")
    for device_id, record in identity.peers.items():
        last = record.get("last_seen")
        when = time.strftime("%Y-%m-%d %H:%M", time.localtime(last)) if last else "-"
        fp = (record.get("fp") or "").replace("sha256:", "")[:16] or "-"
        print(
            f"  {record.get('name', '?'):<22} {device_id:<18} "
            f"{record.get('addr', '-'):<20} 指纹 {fp:<18} 最近 {when}"
        )
    return 0

def cmd_forget(args) -> int:
    identity = Identity(args.home)
    targets = [
        device_id
        for device_id, record in identity.peers.items()
        if device_id.startswith(args.target) or record.get("name") == args.target
    ]
    if not targets:
        print(f"没有找到 '{args.target}' 对应的已配对设备。")
        return 1
    for device_id in targets:
        identity.forget_peer(device_id)
        print(f"已移除对本机对 {device_id} 的信任记录（对方服务端仍保留授权，如需彻底撤销请在对端执行 revoke）。")
    return 0

def cmd_revoke(args) -> int:
    identity = Identity(args.home)
    targets = [
        device_id
        for device_id in identity.authorized_devices
        if device_id.startswith(args.target)
        or identity.authorized_devices[device_id].get("name") == args.target
    ]
    if not targets:
        print(f"没有找到 '{args.target}' 对应的授权设备。")
        return 1
    for device_id in targets:
        identity.revoke_token(device_id)
        print(f"已撤销 {device_id} 的上传权限。")
    return 0

def cmd_info(args) -> int:
    identity = Identity(args.home)
    identity.ensure_cert()  # 顺手把证书准备好，用户才能核对指纹
    info = identity.info()
    print(_bold(f"{APP_NAME} {APP_VERSION}"))
    print(f"  设备名     {info.name}")
    print(f"  设备 ID    {info.device_id}")
    print(f"  平台       {platform_label()}")
    print(f"  配置目录   {identity.base}")
    print(f"  证书       {'已就绪' if identity.cert_ready else '未生成'}")
    print(f"  指纹       {info.fp or '-'}")
    print(f"  本机地址   {local_ip()}")
    print(f"  已配对     {len(identity.peers)} 台")
    print(f"  已授权     {len(identity.authorized_devices)} 台（本机作为接收端时）")
    print(_dim("  接收目录默认 ~/Downloads/KuaiChuan"))
    return 0

def cmd_name(args) -> int:
    identity = Identity(args.home)
    identity.rename(args.value)
    print(f"设备名已改为：{identity.name}")
    return 0

def cmd_pending(args) -> int:
    dest = Path(args.dir).expanduser() if args.dir else Path.home() / "Downloads" / "KuaiChuan"
    store = ReceiveStore(dest)
    sessions = store.pending_sessions()
    if not sessions:
        print(f"{dest} 下没有未完成的传输。")
        return 0
    print(f"{dest} 下可续传的会话（{len(sessions)}）：")
    for item in sessions:
        pct = (item["received"] / item["size"] * 100) if item["size"] else 0
        print(
            f"  {item['name']:<32} {human_size(item['received'])}/{human_size(item['size'])}"
            f"  {pct:.1f}%  id={item['upload_id']}"
        )
    print(_dim("  重新执行原来的发送命令即可从断点继续。"))
    return 0

def cmd_gui(args) -> int:
    """打开图形界面。

    单文件版会把 gui 合并进同一个命名空间，此时直接取全局的 run_gui；
    装在包里的时候才走相对导入。tkinter 缺失时 gui 不会加载，这里给出提示。
    """
    runner = globals().get("run_gui")
    if runner is None:
        try:
            from .gui import run_gui as _run_gui

            runner = _run_gui
        except ImportError:
            runner = None

    if runner is None:
        print("这个 Python 没有装 tkinter，打不开图形界面。")
        print("")
        print("  Windows: 用 python.org 的安装包（默认含 tcl/tk），或双击 start-gui.cmd")
        print("  macOS  : brew install python-tk")
        print("")
        print("命令行方式完全可用，例如：serve --dir ~/Downloads/KuaiChuan")
        return 1
    return runner(args.home)

# ---------------------------------------------------------------- 入口

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="kc",
        description=f"{APP_NAME} {APP_VERSION} · 局域网点对点文件快传",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "常用组合：\n"
            "  kc serve --dir ~/Downloads/快传      在接收方启动（会显示配对码）\n"
            "  kc send 大文件.mov --to MacBook      在发送方执行\n"
            "  kc send 目录 --to MacBook --jobs 4   多文件并发 4 路\n"
        ),
    )
    parser.add_argument("--home", help="配置目录，默认 ~/.kuaichuan", default=None)
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_gui = sub.add_parser("gui", help="打开图形界面（推荐）")
    p_gui.set_defaults(func=cmd_gui)

    p_serve = sub.add_parser("serve", help="启动接收端")
    p_serve.add_argument("--dir", help="接收目录，默认 ~/Downloads/KuaiChuan")
    p_serve.add_argument("--host", default="0.0.0.0")
    p_serve.add_argument("--port", type=int, default=DEFAULT_PORT)
    p_serve.add_argument("--no-pair", action="store_true", help="关闭配对码，仅允许已授权设备")
    p_serve.add_argument("--quiet", action="store_true", help="只输出机器可读的一行启动信息")
    p_serve.set_defaults(func=cmd_serve)

    p_disc = sub.add_parser("discover", help="搜索局域网内的接收端")
    p_disc.add_argument("--timeout", type=float, default=2.0)
    p_disc.set_defaults(func=cmd_discover)

    p_send = sub.add_parser("send", help="发送文件或目录")
    p_send.add_argument("files", nargs="+", help="文件或目录（目录会递归展开）")
    p_send.add_argument("--to", help="目标设备名或 ID 前缀")
    p_send.add_argument("--addr", help="直接指定 host:port，跳过发现")
    p_send.add_argument("--code", help="配对码（非交互环境必填）")
    p_send.add_argument("--jobs", type=int, default=3, help="并发文件数，默认 3")
    p_send.add_argument("--no-verify", action="store_true", help="跳过 SHA-256 校验（更快但不安全）")
    p_send.add_argument("--no-recursive", action="store_true", help="目录只发一层")
    p_send.add_argument("--no-pair", action="store_true", help="不尝试交互式配对")
    p_send.add_argument("--plain", action="store_true", help="强制明文连接（对端未启用 TLS 时）")
    p_send.add_argument("--timeout", type=float, default=2.0, help="发现超时秒数")
    p_send.add_argument("--quiet", action="store_true", help="不显示进度条")
    p_send.set_defaults(func=cmd_send)

    p_peers = sub.add_parser("peers", help="列出已配对设备")
    p_peers.set_defaults(func=cmd_peers)

    p_forget = sub.add_parser("forget", help="删除本机对某设备的信任记录")
    p_forget.add_argument("target", help="设备 ID 前缀或设备名")
    p_forget.set_defaults(func=cmd_forget)

    p_revoke = sub.add_parser("revoke", help="撤销某设备向本机上传的权限")
    p_revoke.add_argument("target", help="设备 ID 前缀或设备名")
    p_revoke.set_defaults(func=cmd_revoke)

    p_info = sub.add_parser("info", help="显示本机身份与信任状态")
    p_info.set_defaults(func=cmd_info)

    p_name = sub.add_parser("name", help="修改本机设备名")
    p_name.add_argument("value")
    p_name.set_defaults(func=cmd_name)

    p_pending = sub.add_parser("pending", help="列出可续传的未完成传输")
    p_pending.add_argument("--dir", help="接收目录")
    p_pending.set_defaults(func=cmd_pending)

    return parser

def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args) or 0)
    except KeyboardInterrupt:
        print("\n已中断。")
        return 130


# =============================================================================
# 入口
# =============================================================================

if __name__ == "__main__":
    raise SystemExit(main())
