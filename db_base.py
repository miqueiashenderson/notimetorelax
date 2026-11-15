"""Base declarativa compartilhada pelos modelos.

Fica em um módulo separado para que ``models_projects`` possa declarar tabelas
sem importar ``database`` (evitando import circular). ``database`` reexporta
``Base`` para manter compatibilidade com o restante do projeto e com os testes.
"""

from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    pass
