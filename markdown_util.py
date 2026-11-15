"""Renderização de Markdown com sanitização no servidor.

O projeto não usa bibliotecas externas de Markdown. Para manter o HTML seguro,
o texto é **escapado primeiro** (nenhuma tag enviada pelo usuário chega ao
navegador) e apenas um subconjunto de Markdown é convertido em tags geradas
pelo próprio servidor. Links só viram âncoras quando usam ``http`` ou
``https`` com host válido.
"""

import html
import re
from urllib.parse import urlparse

_RE_FENCE = re.compile(r"^```(.*)$")
_RE_HEADING = re.compile(r"^(#{1,6})\s+(.*)$")
_RE_OL = re.compile(r"^\s*\d+\.\s+(.*)$")
_RE_UL = re.compile(r"^\s*[-*+]\s+(.*)$")
_RE_HR = re.compile(r"^\s*(?:-{3,}|\*{3,}|_{3,})\s*$")
_RE_QUOTE = re.compile(r"^\s*>\s?(.*)$")
_RE_BARE_URL = re.compile(r"(?<![\"'>])(https?://[^\s<]+)")
_RE_LINK = re.compile(r"\[([^\]]+)\]\(([^)\s]+)\)")
_RE_CODE_SPAN = re.compile(r"`([^`\n]+)`")


def _safe_url(url: str) -> bool:
    try:
        partes = urlparse(url)
    except ValueError:
        return False
    return partes.scheme in {"http", "https"} and bool(partes.netloc)


def _inline(texto: str) -> str:
    """Converte ênfase, código inline e links em um texto já escapado."""
    partes: list[str] = []

    def _guardar_codigo(match):
        indice = len(partes)
        partes.append(f"<code>{match.group(1)}</code>")
        return f"\x00COD{indice}\x00"

    # Código inline primeiro: nada dentro dele deve ser interpretado.
    texto = _RE_CODE_SPAN.sub(_guardar_codigo, texto)

    def _link(match):
        rotulo, url = match.group(1), match.group(2)
        if _safe_url(url):
            return (
                f'<a href="{url}" target="_blank" rel="noopener noreferrer">'
                f"{rotulo}</a>"
            )
        return match.group(0)

    texto = _RE_LINK.sub(_link, texto)

    def _url_solta(match):
        url = match.group(1)
        # Evita duplicar âncoras já criadas pelo padrão [texto](url).
        if _safe_url(url):
            return (
                f'<a href="{url}" target="_blank" rel="noopener noreferrer">{url}</a>'
            )
        return url

    # Só transforma URL solta se não estiver dentro de um href já gerado.
    texto = re.sub(
        r'(?<![="\'])' + _RE_BARE_URL.pattern,
        lambda m: _url_solta(m),
        texto,
    )

    texto = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", texto)
    texto = re.sub(r"__([^_]+)__", r"<strong>\1</strong>", texto)
    texto = re.sub(r"(?<!\*)\*([^*\n]+)\*(?!\*)", r"<em>\1</em>", texto)
    texto = re.sub(r"~~([^~]+)~~", r"<del>\1</del>", texto)

    for indice, trecho in enumerate(partes):
        texto = texto.replace(f"\x00COD{indice}\x00", trecho)
    return texto


def render_markdown(texto: str) -> str:
    """Retorna HTML seguro gerado a partir de um subconjunto de Markdown."""
    if not texto:
        return ""
    # Escapa TODO o conteúdo antes de qualquer conversão: nenhuma tag enviada
    # pelo usuário é interpretada. O HTML resultante é gerado apenas abaixo.
    texto = html.escape(texto, quote=True)
    texto = texto.replace("\r\n", "\n").replace("\r", "\n")
    linhas = texto.split("\n")
    saida: list[str] = []
    paragrafo: list[str] = []
    lista_tipo = None
    em_codigo = False

    def _fechar_paragrafo():
        if paragrafo:
            saida.append("<p>" + "<br>".join(_inline(l) for l in paragrafo) + "</p>")
            paragrafo.clear()

    def _fechar_lista():
        nonlocal lista_tipo
        if lista_tipo:
            saida.append(f"</{lista_tipo}>")
            lista_tipo = None

    for linha in linhas:
        fence = _RE_FENCE.match(linha)
        if fence:
            _fechar_paragrafo()
            _fechar_lista()
            if em_codigo:
                saida.append("</code></pre>")
                em_codigo = False
            else:
                saida.append("<pre><code>")
                em_codigo = True
            continue

        if em_codigo:
            saida.append(linha + "\n")
            continue

        if not linha.strip():
            _fechar_paragrafo()
            _fechar_lista()
            continue

        if _RE_HR.match(linha):
            _fechar_paragrafo()
            _fechar_lista()
            saida.append("<hr>")
            continue

        titulo = _RE_HEADING.match(linha)
        if titulo:
            _fechar_paragrafo()
            _fechar_lista()
            nivel = len(titulo.group(1))
            saida.append(f"<h{nivel}>{_inline(titulo.group(2))}</h{nivel}>")
            continue

        citacao = _RE_QUOTE.match(linha)
        if citacao:
            _fechar_paragrafo()
            _fechar_lista()
            saida.append(f"<blockquote>{_inline(citacao.group(1))}</blockquote>")
            continue

        item_ol = _RE_OL.match(linha)
        item_ul = _RE_UL.match(linha)
        if item_ol or item_ul:
            _fechar_paragrafo()
            tipo = "ol" if item_ol else "ul"
            conteudo = (item_ol or item_ul).group(1)
            if lista_tipo != tipo:
                _fechar_lista()
                saida.append(f"<{tipo}>")
                lista_tipo = tipo
            saida.append(f"<li>{_inline(conteudo)}</li>")
            continue

        _fechar_lista()
        paragrafo.append(linha)

    if em_codigo:
        saida.append("</code></pre>")
    _fechar_paragrafo()
    _fechar_lista()
    return "".join(saida)


def plain_summary(texto: str, limite: int = 140) -> str:
    """Texto simples (sem Markdown) para prévias e eventos."""
    if not texto:
        return ""
    limpo = re.sub(r"[`*_>#~-]+", " ", texto)
    limpo = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", limpo)
    limpo = re.sub(r"\s+", " ", limpo).strip()
    if len(limpo) > limite:
        limpo = limpo[: limite - 1].rstrip() + "…"
    return limpo
