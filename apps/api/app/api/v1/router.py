from fastapi import APIRouter, Request

from app.api.v1.auth import router as auth_router
from app.api.v1.employees import router as employees_router
from app.api.v1.entities import router as entities_router
from app.api.v1.exports import router as exports_router
from app.api.v1.health import router as health_router
from app.api.v1.locations import router as locations_router
from app.api.v1.npi import router as npi_router
from app.api.v1.providers import router as providers_router
from app.api.v1.research import router as research_router
from app.api.v1.users import router as users_router
from app.schemas.health import APIInfo

router = APIRouter()


@router.get("/", response_model=APIInfo, tags=["API"])
def api_root() -> APIInfo:
    return APIInfo(name="LeadX Clinical Intelligence API", version="v1", status="ok")


@router.get(
    "/openapi.json",
    include_in_schema=False,
    tags=["API"],
)
def get_public_openapi_spec(request: Request) -> dict:
    """Expose OpenAPI 3.x specification for n8n, Postman, and external tooling import."""
    return request.app.openapi()


router.include_router(health_router, prefix="/health", tags=["Health"])
router.include_router(auth_router)
router.include_router(users_router)
router.include_router(entities_router)
router.include_router(employees_router)
router.include_router(locations_router)
router.include_router(providers_router)
router.include_router(npi_router)
router.include_router(research_router)
router.include_router(exports_router)
