"""访问口令：保护所有 /api 接口，防止局域网或 Tailscale 里的其他人操控下载。

设计要点（刻意保持简单）：
- 口令有两种来源：环境变量 ANIPLAY_PASSCODE（适合 Docker），或第一次打开页面时设置（存 SQLite）。
- 数据库里只存口令的 PBKDF2 哈希，不存明文。
- 登录成功后返回一个“会话令牌”，之后每个请求带上 `Authorization: Bearer <令牌>`。
  令牌由口令哈希派生：改了口令，旧令牌自动失效；不需要额外的会话表。
- 连续输错口令会被暂时拦住，防止暴力猜测。
"""

import asyncio
import hashlib
import hmac
import secrets
import time

import aiosqlite

from app.database import connect

HASH_KEY = "auth_passcode_hash"
OPEN_KEY = "auth_open_mode"  # 用户选择“不设口令”，值为 "1"
MIN_PASSCODE_LENGTH = 6
MAX_PASSCODE_LENGTH = 128
_PBKDF2_ITERATIONS = 200_000
_TOKEN_CONTEXT = b"aniplay-session-v1"

# 登录限速：每个来源地址 60 秒内最多失败 5 次
_FAIL_WINDOW_SECONDS = 60.0
_FAIL_LIMIT = 5


def hash_passcode(passcode: str, *, salt: bytes | None = None) -> str:
    salt = salt if salt is not None else secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256", passcode.encode("utf-8"), salt, _PBKDF2_ITERATIONS
    )
    return f"pbkdf2_sha256${_PBKDF2_ITERATIONS}${salt.hex()}${digest.hex()}"


def verify_passcode(passcode: str, stored: str) -> bool:
    try:
        scheme, iterations, salt_hex, digest_hex = stored.split("$")
        if scheme != "pbkdf2_sha256":
            return False
        digest = hashlib.pbkdf2_hmac(
            "sha256", passcode.encode("utf-8"), bytes.fromhex(salt_hex), int(iterations)
        )
        return hmac.compare_digest(digest.hex(), digest_hex)
    except (ValueError, TypeError):
        return False


def validate_passcode(passcode: str) -> str | None:
    """口令不合格时返回给用户看的中文原因，合格返回 None。"""
    if len(passcode) < MIN_PASSCODE_LENGTH:
        return f"口令至少需要 {MIN_PASSCODE_LENGTH} 个字符"
    if len(passcode) > MAX_PASSCODE_LENGTH:
        return f"口令最多 {MAX_PASSCODE_LENGTH} 个字符"
    return None


class AuthManager:
    """保存当前口令状态并校验令牌。每个 FastAPI 应用持有一个，放在 app.state.auth。"""

    def __init__(self, db_path, *, env_passcode: str | None = None, disabled: bool = False):
        self._db_path = db_path
        self._env_passcode = env_passcode
        self._stored_hash: str | None = None
        self._disabled = disabled
        self.open_mode = False  # 用户在首次打开时选了“不设口令（只在家里用）”
        self._failures: dict[str, list[float]] = {}

    async def load(self) -> None:
        """应用启动时从数据库读取已保存的口令哈希。"""
        db = await connect(self._db_path)
        try:
            self._stored_hash = await _read_hash(db)
            self.open_mode = (await _read_value(db, OPEN_KEY)) == "1"
        finally:
            await db.close()

    @property
    def disabled(self) -> bool:
        """不校验口令：开发/测试开关，或用户选了开放模式（已设口令时开放模式不生效）。"""
        return self._disabled or (self.open_mode and not self.configured)

    @property
    def from_env(self) -> bool:
        return self._env_passcode is not None

    @property
    def configured(self) -> bool:
        return self.from_env or self._stored_hash is not None

    def _token_secret(self) -> bytes | None:
        if self._env_passcode is not None:
            return b"env:" + self._env_passcode.encode("utf-8")
        if self._stored_hash is not None:
            return b"db:" + self._stored_hash.encode("utf-8")
        return None

    def current_token(self) -> str | None:
        secret = self._token_secret()
        if secret is None:
            return None
        return hmac.new(secret, _TOKEN_CONTEXT, hashlib.sha256).hexdigest()

    def check_token(self, token: str | None) -> bool:
        expected = self.current_token()
        if expected is None or not token:
            return False
        return hmac.compare_digest(expected, token)

    def issue_play_token(self, task_id: int, ttl_seconds: int = 21600) -> str | None:
        """为外部播放器签发短时效签名（只授权单个任务的视频流）。开放模式返回 None。"""
        if self.disabled:
            return None
        secret = self._token_secret()
        if secret is None:
            return None
        exp = int(time.time()) + max(60, int(ttl_seconds))
        payload = f"aniplay-play-v1:{task_id}:{exp}".encode("utf-8")
        sig = hmac.new(secret, payload, hashlib.sha256).hexdigest()
        return f"{exp}.{sig}"

    def verify_play_token(self, task_id: int, token: str | None) -> bool:
        """校验短时效播放签名。"""
        if self.disabled:
            return True
        secret = self._token_secret()
        if secret is None or not token or "." not in token:
            return False
        exp_text, _, sig = token.partition(".")
        if not exp_text.isdigit() or not sig:
            return False
        exp = int(exp_text)
        if int(time.time()) > exp:
            return False
        payload = f"aniplay-play-v1:{task_id}:{exp}".encode("utf-8")
        expected = hmac.new(secret, payload, hashlib.sha256).hexdigest()
        return hmac.compare_digest(expected, sig)

    async def check_passcode(self, passcode: str) -> bool:
        if self._env_passcode is not None:
            return hmac.compare_digest(
                passcode.encode("utf-8"), self._env_passcode.encode("utf-8")
            )
        if self._stored_hash is None:
            return False
        # PBKDF2 比较慢，放到线程里算，避免卡住其他请求
        return await asyncio.to_thread(verify_passcode, passcode, self._stored_hash)

    async def set_passcode(self, passcode: str) -> str:
        """保存新口令（只存哈希），返回新的会话令牌。"""
        new_hash = await asyncio.to_thread(hash_passcode, passcode)
        db = await connect(self._db_path)
        try:
            await _write_value(db, HASH_KEY, new_hash)
            await _write_value(db, OPEN_KEY, "0")
            await db.commit()
        finally:
            await db.close()
        self._stored_hash = new_hash
        self.open_mode = False
        token = self.current_token()
        assert token is not None
        return token

    async def enable_open_mode(self) -> None:
        """不设口令：所有 /api 接口不再要求登录。之后随时可以在设置页设置口令。"""
        db = await connect(self._db_path)
        try:
            await _write_value(db, OPEN_KEY, "1")
            await db.commit()
        finally:
            await db.close()
        self.open_mode = True

    # ---- 登录限速 ----
    def is_locked(self, client_id: str) -> bool:
        now = time.monotonic()
        recent = [t for t in self._failures.get(client_id, []) if now - t < _FAIL_WINDOW_SECONDS]
        if recent:
            self._failures[client_id] = recent
        else:
            self._failures.pop(client_id, None)
        return len(recent) >= _FAIL_LIMIT

    def record_failure(self, client_id: str) -> None:
        self._failures.setdefault(client_id, []).append(time.monotonic())

    def clear_failures(self, client_id: str) -> None:
        self._failures.pop(client_id, None)


async def _read_value(db: aiosqlite.Connection, key: str) -> str | None:
    async with db.execute("SELECT value FROM settings WHERE key = ?", (key,)) as cursor:
        row = await cursor.fetchone()
    if row is None:
        return None
    value = str(row["value"]).strip()
    return value or None


async def _read_hash(db: aiosqlite.Connection) -> str | None:
    return await _read_value(db, HASH_KEY)


async def _write_value(db: aiosqlite.Connection, key: str, value: str) -> None:
    await db.execute(
        """
        INSERT INTO settings (key, value, updated_at)
        VALUES (?, ?, CURRENT_TIMESTAMP)
        ON CONFLICT(key) DO UPDATE SET
            value = excluded.value,
            updated_at = CURRENT_TIMESTAMP
        """,
        (key, value),
    )
