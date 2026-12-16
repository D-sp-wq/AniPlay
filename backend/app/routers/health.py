"""健康检查接口：确认服务和数据库都正常。"""

from fastapi import APIRouter, Request
from pydantic import BaseModel

from app import __version__
from app.database import connect, get_schema_version

router = APIRouter(prefix="/api", tags=["health"])


class HealthResponse(BaseModel):
    status: str
    version: str
    schema_version: int


@router.get("/health", response_model=HealthResponse)
async def health(request: Request) -> HealthResponse:
    db = await connect(request.app.state.settings.db_path)
    try:
        schema_version = await get_schema_version(db)
    finally:
        await db.close()
    return HealthResponse(status="ok", version=__version__, schema_version=schema_version)
