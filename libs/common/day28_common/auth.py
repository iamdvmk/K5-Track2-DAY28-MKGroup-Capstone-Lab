"""JWT dùng chung. Backend VÀ từng MCP server đều gọi verify() (không tin nhau)."""
import os
import time

import jwt

ISSUER = "vin-day28"
ALGORITHM = "HS256"
ROLES = frozenset({"viewer", "analyst", "admin", "research"})


class AuthError(Exception):
    """Token thiếu/sai/hết hạn -> HTTP 401."""
    status_code = 401


class Forbidden(Exception):
    """Token hợp lệ nhưng không đủ quyền -> HTTP 403."""
    status_code = 403


def _secret() -> str:
    secret = os.environ.get("JWT_SECRET", "")
    if len(secret) < 24:
        raise RuntimeError("JWT_SECRET chưa đặt hoặc quá ngắn")
    return secret


def issue(sub: str, role: str, ttl: int = 3600) -> str:
    if role not in ROLES:
        raise ValueError(f"role không hợp lệ: {role}")
    now = int(time.time())
    claims = {"iss": ISSUER, "sub": sub, "role": role, "iat": now, "exp": now + ttl}
    return jwt.encode(claims, _secret(), algorithm=ALGORITHM)


def verify(token: str) -> dict:
    try:
        claims = jwt.decode(
            token,
            _secret(),
            algorithms=[ALGORITHM],          # cố định: không nhận "none" hay thuật toán khác
            issuer=ISSUER,
            options={"require": ["exp", "iat", "iss", "sub", "role"]},
        )
    except jwt.PyJWTError as exc:
        raise AuthError(f"token không hợp lệ: {exc.__class__.__name__}") from None
    if claims.get("role") not in ROLES:
        raise Forbidden("role không được chấp nhận")
    return claims


def verify_header(authorization: str | None) -> dict:
    """Nhận nguyên giá trị header Authorization."""
    if not authorization or not authorization.lower().startswith("bearer "):
        raise AuthError("thiếu Bearer token")
    return verify(authorization.split(" ", 1)[1].strip())
