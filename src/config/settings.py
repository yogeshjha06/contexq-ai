"""
Configuration Management for Agentic Data Intelligence Platform
Handles environment-specific settings (dev/int/uat/prod)
"""

from pydantic_settings import BaseSettings
from pydantic import Field
from typing import Literal
import os


class Settings(BaseSettings):
    """Application settings with environment-based configuration"""
    
    # Environment
    environment: Literal["dev", "int", "uat", "prod"] = Field(
        default="dev",
        description="Deployment environment"
    )
    
    # LLM Configuration (environment-dependent)
    @property
    def use_local_llm(self) -> bool:
        """Always use Groq"""
        return False
    
    # Ollama fields removed as functionality is deprecated
    
    # Groq (cloud LLM for uat/prod)
    groq_api_key: str = Field(
        default="",
        description="Groq API key"
    )
    groq_model: str = Field(
        default="llama-3.1-8b-instant",
        description="Groq model name"
    )
    
    # Tavily (web search API)
    tavily_api_key: str = Field(
        default="",
        description="Tavily API key for web search"
    )

    # Alpha Vantage (financial data API)
    alpha_vantage_api_key: str = Field(
        default="",
        alias="ALPHAVANTAGE_API_KEY",
        description="Alpha Vantage API key for financial history"
    )
    
    # MinIO / S3
    minio_endpoint: str = Field(
        default="http://localhost:9000",
        description="MinIO endpoint"
    )
    minio_access_key: str = Field(
        default="admin",
        description="MinIO access key"
    )
    minio_secret_key: str = Field(
        default="password123",
        description="MinIO secret key"
    )
    minio_bucket: str = Field(
        default="iceberg-warehouse",
        description="MinIO bucket for Iceberg"
    )
    
    # Apache Iceberg
    iceberg_rest_uri: str = Field(
        default="http://localhost:8181",
        description="Iceberg REST catalog URI"
    )
    iceberg_warehouse: str = Field(
        default="s3://iceberg-warehouse/",
        description="Iceberg warehouse location"
    )
    
    # Milvus (Vector Database)
    milvus_host: str = Field(
        default="localhost",
        description="Milvus host"
    )
    milvus_port: int = Field(
        default=19530,
        description="Milvus port"
    )
    milvus_collection: str = Field(
        default="corporate_entities",
        description="Milvus collection name"
    )
    
    # Data paths
    data_dir: str = Field(
        default="./data",
        description="Directory containing CSV files"
    )
    supply_chain_csv: str = Field(
        default="supply_chain.csv",
        description="Supply chain CSV filename"
    )
    financial_csv: str = Field(
        default="financial_data.csv",
        description="Financial data CSV filename"
    )
    
    # Processing settings
    batch_size: int = Field(
        default=10,
        description="Batch size for processing"
    )
    confidence_threshold: float = Field(
        default=0.5,
        description="Minimum confidence score for entity matches"
    )
    
    class Config:
        env_file = ".env"
        env_file_encoding = "utf-8"
        case_sensitive = False
        extra = "ignore"  # Ignore extra fields from .env


# Global settings instance
settings = Settings()


def get_llm_config():
    """Get LLM configuration based on environment"""
    if settings.use_local_llm:
        return {
            "type": "ollama",
            "base_url": settings.ollama_base_url,
            "model": settings.ollama_model,
        }
    else:
        return {
            "type": "groq",
            "api_key": settings.groq_api_key,
            "model": settings.groq_model,
        }


def get_iceberg_config():
    """Get Iceberg catalog configuration based on environment"""
    catalog_type = os.getenv("ICEBERG_CATALOG_TYPE", "rest")
    
    if catalog_type == "rest":
        return {
            "uri": settings.iceberg_rest_uri,
            "s3.endpoint": settings.minio_endpoint,
            "s3.access-key-id": settings.minio_access_key,
            "s3.secret-access-key": settings.minio_secret_key,
            "s3.path-style-access": "true",
        }
    else:
        # Fallback to local SQL catalog
        warehouse_path = os.path.join(os.getcwd(), "warehouse")
        if not os.path.exists(warehouse_path):
            os.makedirs(warehouse_path)
            
        return {
            "type": "sql",
            "uri": f"sqlite:///{os.path.join(os.getcwd(), 'iceberg_catalog.db')}",
            "warehouse": f"file://{warehouse_path}",
        }


def get_milvus_config():
    """Get Milvus connection configuration"""
    return {
        "host": settings.milvus_host,
        "port": settings.milvus_port,
    }

