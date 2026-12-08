"""FastAPI application entry point."""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1 import (
    accounts,
    auth,
    categories,
    categorization_rules,
    dev,
    health,
    health_score,
    insights,
    transactions,
)
from app.api.v1.transactions import MAX_UPLOAD_BYTES
from app.config import settings
from app.core.limits import UploadSizeLimit
from app.core.rate_limit import RateLimitMiddleware
from app.core.request_log import RequestLogMiddleware, configure_logging, unhandled_error_handler

configure_logging(settings.LOG_LEVEL)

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


# Cut off oversized CSV uploads while they are being received, before the body is parsed or spooled.
# The extra 64 KiB allows for multipart framing around a file of up to MAX_UPLOAD_BYTES.
app.add_middleware(
    UploadSizeLimit,
    path="/api/v1/transactions/import",
    max_bytes=MAX_UPLOAD_BYTES + 64 * 1024,
)

app.add_exception_handler(Exception, unhandled_error_handler)
app.add_middleware(RateLimitMiddleware)
# Added last so it is the outermost layer: every response, including 413 and 429, gets an
# X-Request-ID and an access log line.
app.add_middleware(RequestLogMiddleware)

# Include routers
app.include_router(auth.router, prefix="/api/v1/auth", tags=["Authentication"])
app.include_router(health.router, prefix="/api/v1", tags=["Health"])
app.include_router(accounts.router, prefix="/api/v1/accounts", tags=["Accounts"])
app.include_router(categories.router, prefix="/api/v1/categories", tags=["Categories"])
app.include_router(health_score.router, prefix="/api/v1/health-score", tags=["Health score"])
app.include_router(insights.router, prefix="/api/v1/insights", tags=["Insights"])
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
