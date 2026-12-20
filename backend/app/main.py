import os

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app import models
from app.routers import auth, suppliers, products, invoices, chat, admin, commerce, storefront_chat


def cors_origins():
    origins = [
        "http://localhost:3000",
        "http://127.0.0.1:3000",
        "http://localhost:3001",
        "http://127.0.0.1:3001",
        "http://localhost:8000",
        "http://127.0.0.1:8000",
        "https://inventory-invoicing-app.vercel.app",
    ]
    extra = os.getenv("CORS_ORIGINS", "") + "," + os.getenv("FRONTEND_URL", "")
    for part in extra.split(","):
        origin = part.strip().rstrip("/")
        if origin:
            origins.append(origin)
    shopify_shop = (os.getenv("SHOPIFY_SHOP") or "").strip().replace("https://", "").replace("http://", "").strip("/")
    if shopify_shop:
        origins.append(f"https://{shopify_shop}")
    return list(dict.fromkeys(origins))


app = FastAPI(
    title="Inventory Store API"
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins(),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router)
app.include_router(suppliers.router)
app.include_router(products.router)
app.include_router(invoices.router)
app.include_router(chat.router)
app.include_router(admin.router)
app.include_router(commerce.router)
app.include_router(storefront_chat.router)


@app.get("/")
def root():
    return {
        "message": "Inventory Store API is running"
    }
