from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1 import admin, channels, conversations, files, internal, me, money, requests, webhooks
from app.config import settings
from app.security import CloudflareOnly

# no public list of our endpoints on the live server
hidden_docs = {"docs_url": None, "redoc_url": None, "openapi_url": None} if settings().environment == "production" else {}
app = FastAPI(title="Event Partner", **hidden_docs)
# only our portal may call the API from a browser
app.add_middleware(
    CORSMiddleware,
    allow_origins=[settings().frontend_url],
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    allow_headers=["Authorization", "Content-Type"],
)
# added last, so it runs first
app.add_middleware(CloudflareOnly)
for part in (webhooks, channels, me, requests, files, conversations, money, admin, internal):
    app.include_router(part.router, prefix="/api/v1")


@app.get("/api/v1")
@app.get("/health")
def health() -> dict:
    return {"ok": True}
