"""Exportação tardia da aplicação FastAPI.

O carregamento tardio evita um ciclo quando serviços em ``app.services`` são
importados pelo módulo ``main`` durante a inicialização.
"""


def __getattr__(name):
    resultado = None
    if name == "app":
        from main import app as aplicacao
        resultado = aplicacao
    if resultado is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    return resultado


__all__ = ["app"]
