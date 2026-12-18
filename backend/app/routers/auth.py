"""访问口令相关接口：查询状态、首次设置、登录、修改口令。"""

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from app.services.auth import AuthManager, validate_passcode

router = APIRouter(prefix="/api/auth", tags=["auth"])


class AuthStatus(BaseModel):
    configured: bool  # 是否已经设置过口令
    authenticated: bool  # 当前请求带的令牌是否有效
    disabled: bool  # 开发/测试时可关闭口令（ANIPLAY_AUTH_DISABLED）
    from_env: bool  # 口令是否来自环境变量（此时不能在页面里修改）
    open_mode: bool = False  # 用户选了“不设口令”：任何人都能直接用


class PasscodeBody(BaseModel):
    passcode: str


class ChangePasscodeBody(BaseModel):
    current_passcode: str
    new_passcode: str


class TokenResponse(BaseModel):
    token: str


def _auth(request: Request) -> AuthManager:
    return request.app.state.auth


def extract_bearer_token(request: Request) -> str | None:
    header = request.headers.get("authorization", "")
    scheme, _, value = header.partition(" ")
    if scheme.lower() == "bearer" and value.strip():
        return value.strip()
    return None


def _client_id(request: Request) -> str:
    return request.client.host if request.client else "unknown"


@router.get("/status", response_model=AuthStatus, summary="口令状态（无需登录）")
async def auth_status(request: Request) -> AuthStatus:
    auth = _auth(request)
    return AuthStatus(
        configured=auth.configured,
        authenticated=auth.disabled or auth.check_token(extract_bearer_token(request)),
        disabled=auth.disabled,
        from_env=auth.from_env,
        open_mode=auth.open_mode and not auth.configured,
    )


@router.post("/setup", response_model=TokenResponse, summary="第一次设置口令（仅在未设置时可用）")
async def setup(request: Request, body: PasscodeBody) -> TokenResponse:
    auth = _auth(request)
    if auth.configured:
        raise HTTPException(status_code=409, detail="口令已经设置过了，请直接登录")
    problem = validate_passcode(body.passcode)
    if problem:
        raise HTTPException(status_code=422, detail=problem)
    return TokenResponse(token=await auth.set_passcode(body.passcode))


@router.post("/skip", response_model=AuthStatus, summary="不设口令（仅在还没设置口令时可用）")
async def skip_passcode(request: Request) -> AuthStatus:
    auth = _auth(request)
    if auth.configured:
        raise HTTPException(status_code=409, detail="已经设置过口令了，不能跳过")
    await auth.enable_open_mode()
    return await auth_status(request)


@router.post("/login", response_model=TokenResponse, summary="用口令登录，返回令牌")
async def login(request: Request, body: PasscodeBody) -> TokenResponse:
    auth = _auth(request)
    if not auth.configured:
        raise HTTPException(status_code=409, detail="还没有设置口令，请先设置")
    client_id = _client_id(request)
    if auth.is_locked(client_id):
        raise HTTPException(status_code=429, detail="输错次数太多，请 1 分钟后再试")
    if not await auth.check_passcode(body.passcode):
        auth.record_failure(client_id)
        raise HTTPException(status_code=401, detail="口令不正确")
    auth.clear_failures(client_id)
    token = auth.current_token()
    assert token is not None
    return TokenResponse(token=token)


@router.put("/passcode", response_model=TokenResponse, summary="修改口令（需要已登录）")
async def change_passcode(request: Request, body: ChangePasscodeBody) -> TokenResponse:
    auth = _auth(request)
    if auth.from_env:
        raise HTTPException(
            status_code=409, detail="口令由环境变量 ANIPLAY_PASSCODE 设置，请修改环境变量后重启"
        )
    client_id = _client_id(request)
    if auth.is_locked(client_id):
        raise HTTPException(status_code=429, detail="输错次数太多，请 1 分钟后再试")
    if not await auth.check_passcode(body.current_passcode):
        auth.record_failure(client_id)
        raise HTTPException(status_code=401, detail="当前口令不正确")
    problem = validate_passcode(body.new_passcode)
    if problem:
        raise HTTPException(status_code=422, detail=problem)
    auth.clear_failures(client_id)
    return TokenResponse(token=await auth.set_passcode(body.new_passcode))
