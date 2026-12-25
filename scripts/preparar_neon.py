"""Executar na raiz com python -m scripts.preparar_neon e DATABASE_URL direta."""
import os
if not os.environ.get("DATABASE_URL","").startswith(("postgresql://","postgresql+psycopg://","postgres://")):
    raise SystemExit("Informe DATABASE_URL do PostgreSQL.")
from app.database import Base, engine
from app import models
from app.services.schema_sync import sync_schema
report = sync_schema(engine, Base.metadata, force=True)
print(report.summary())
if report.warnings:
    raise SystemExit("Revise os avisos antes de publicar.")
