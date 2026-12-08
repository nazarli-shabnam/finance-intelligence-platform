"""FastAPI application entry point."""

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.middleware.base import RequestResponseEndpoint

from app.api.v1 import accounts, auth, categories, categorization_rules, dev, health, transactions
from app.api.v1.transactions import MAX_UPLOAD_BYTES
from app.config import settings

app = FastAPI(
    title=settings.APP_NAME,
    version=settings.APP_VERSION,
    description="A privacy-first, API-driven personal finance platform",
    docs_url="/docs",
    redoc_url="/redoc",
)

# CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# Reject oversized CSV uploads on the Content-Length header, before the body is parsed or spooled.
@app.middleware("http")
async def limit_import_upload_size(
    request: Request, call_next: RequestResponseEndpoint
) -> Response:
    if request.url.path == "/api/v1/transactions/import":
        declared = request.headers.get("content-length", "")
        if declared.isdigit() and int(declared) > MAX_UPLOAD_BYTES + 64 * 1024:
            return JSONResponse({"detail": "The upload is too large"}, status_code=413)
    return await call_next(request)


# Include routers
app.include_router(auth.router, prefix="/api/v1/auth", tags=["Authentication"])
app.include_router(health.router, prefix="/api/v1", tags=["Health"])
app.include_router(accounts.router, prefix="/api/v1/accounts", tags=["Accounts"])
app.include_router(categories.router, prefix="/api/v1/categories", tags=["Categories"])
app.include_router(dev.router, prefix="/api/v1/dev", tags=["Development"])
app.include_router(
    categorization_rules.router,
    prefix="/api/v1/categorization-rules",
    tags=["Categorization rules"],
)
app.include_router(transactions.router, prefix="/api/v1/transactions", tags=["Transactions"])


@app.get("/")
async def root() -> dict[str, str]:
    """Root endpoint."""
    return {
        "message": "Personal Finance Intelligence Platform API",
        "version": settings.APP_VERSION,
        "docs": "/docs",
    }
