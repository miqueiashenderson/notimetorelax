"""
Ponto de exportação da aplicação FastAPI configurada.
Permite rodar tanto `uvicorn main:app` quanto `uvicorn app:app`.
"""

from main import app

__all__ = ["app"]
