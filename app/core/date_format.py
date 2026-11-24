"""Formatadores de data para exibição: sempre dia/mês/ano (DD/MM/AAAA)."""

from datetime import date


def _data_valida(valor):
    texto = str(valor).strip() if valor is not None else ""
    resultado = None
    if len(texto) >= 10:
        try:
            resultado = date.fromisoformat(texto[:10])
        except ValueError:
            resultado = None
    return resultado


def formatar_data_br(valor):
    data = _data_valida(valor)
    texto = ""
    if data is not None:
        texto = data.strftime("%d/%m/%Y")
    return texto


def formatar_data_hora_br(valor):
    texto = formatar_data_br(valor)
    if texto and isinstance(valor, str) and len(valor) >= 16:
        texto += " " + valor[11:13] + ":" + valor[14:16]
    return texto
