"""Configuration management for ERP MCP Server.

Loads environment variables using Pydantic Settings.
"""

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """MCP Server and ERP integration configuration settings."""

    # MCP Server settings
    mcp_host: str = Field(
        default="127.0.0.1",
        description="Host IP address for the MCP server",
    )
    mcp_port: int = Field(
        default=8001,
        description="Port for the MCP server",
    )

    # Existing ERP Application backend settings
    erp_base_url: str = Field(
        default="http://localhost:8000",
        description="Base URL for the existing ERP FastAPI backend REST API",
    )
    erp_api_key: str = Field(
        default="",
        description="Authentication key/token for the ERP backend (if required)",
    )

    # Shopify integration settings (REST Admin API)
    shopify_shop: str = Field(
        default="",
        description="Shopify store subdomain (e.g., 'my-store')",
    )
    shopify_client_id: str = Field(
        default="",
        description="Shopify private app client ID",
    )
    shopify_client_secret: str = Field(
        default="",
        description="Shopify private app client secret",
    )
    shopify_api_version: str = Field(
        default="2023-07",
        description="Shopify API version to use",
    )

    # Embedding / AI settings (optional)
    gemini_api_key: str = Field(
        default="",
        description="Optional Gemini API key for vector embeddings in semantic search",
    )

    # Fallback preconfigured customer profile when ERP has no /customer/profile endpoint
    default_customer_id: str = Field(
        default="CUST-9921",
        description="Default customer ID for preconfigured checkout",
    )
    default_customer_email: str = Field(
        default="student.tester@example.com",
        description="Default customer email for preconfigured checkout",
    )
    default_shipping_address1: str = Field(
        default="123 Agentic Way",
        description="Default shipping street address",
    )
    default_shipping_city: str = Field(
        default="San Francisco",
        description="Default shipping city",
    )
    default_shipping_province: str = Field(
        default="CA",
        description="Default shipping state/province",
    )
    default_shipping_zip: str = Field(
        default="94103",
        description="Default shipping postal code",
    )
    default_shipping_country: str = Field(
        default="US",
        description="Default shipping country code",
    )

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


settings = Settings()

