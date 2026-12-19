"""Lectura exacta del texto derivado: líneas numeradas, búsqueda, páginas y citas con localizador.

Este módulo no interpreta el contenido ni lo modifica; solo ordena para mostrar el texto derivado tal como está guardado.
Las líneas se cuentan como lo hacen ``sed -n 'Np'`` y ``nl``: solo el salto ``\\n`` separa líneas, de modo que un número
de línea de la pantalla se puede comprobar en la terminal con ``sed -n '120,128p' archivo.txt``.
"""
from __future__ import annotations
import re
import unicodedata

PAGE_MARKER = re.compile(r"^\[\[PAGE:(\d+)\]\]$")
MAX_QUERY_CHARS = 500
MAX_QUOTE_CHARS = 4000
_COMBINING = re.compile("[\u0300-\u036f\u1ab0-\u1aff\u1dc0-\u1dff\u20d0-\u20ff\ufe20-\ufe2f]")


def split_lines(text: str) -> list[str]:
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    return lines


def page_index(lines: list[str]) -> list[int | None]:
    """Página de cada línea según los marcadores ``[[PAGE:n]]`` que deja la extracción de PDF (None si no hay)."""
    current: int | None = None
    result: list[int | None] = []
    for line in lines:
        match = PAGE_MARKER.match(line)
        if match:
            current = int(match.group(1))
        result.append(current)
    return result


def blocks(lines: list[str]) -> list[tuple[int, int]]:
    """Bloques de texto separados por líneas en blanco, como (primera, última) línea, contando desde 1."""
    found: list[tuple[int, int]] = []
    start: int | None = None
    for number, line in enumerate(lines, 1):
        if line.strip():
            if start is None:
                start = number
        elif start is not None:
            found.append((start, number - 1))
            start = None
    if start is not None:
        found.append((start, len(lines)))
    return found


def numbered_view(lines: list[str], start: int, count: int) -> tuple[str, int, int]:
    """Texto con número de línea para las líneas ``start``…``start+count-1``. Devuelve (texto, primera, última)."""
    if not lines:
        return "", 0, 0
    first = min(max(1, start), len(lines))
    last = min(len(lines), first + max(1, count) - 1)
    width = len(str(last))
    body = "\n".join(f"{n:>{width}} | {lines[n - 1]}" for n in range(first, last + 1))
    return body, first, last


def search_lines(lines: list[str], query: str, max_hits: int = 500) -> dict:
    """Busca la frase línea por línea, sin distinguir mayúsculas pero sí tildes (``tambien`` no encuentra ``también``).
    No encuentra frases partidas entre dos líneas. Para avisar de una coincidencia que solo difiere en las tildes, ver ``accent_hint``."""
    needle = query.strip().casefold()
    if not needle:
        return {"query": query, "total_occurrences": 0, "lines_with_matches": 0, "hits": [], "truncated": False}
    if len(query) > MAX_QUERY_CHARS:
        raise ValueError(f"La búsqueda supera {MAX_QUERY_CHARS} caracteres.")
    hits: list[dict] = []
    total = 0
    matching_lines = 0
    for number, line in enumerate(lines, 1):
        count = line.casefold().count(needle)
        if count:
            matching_lines += 1
            total += count
            if len(hits) < max_hits:
                hits.append({"line": number, "occurrences": count, "text": line})
    return {"query": query, "total_occurrences": total, "lines_with_matches": matching_lines,
            "hits": hits, "truncated": matching_lines > len(hits)}


def fold_accents(text: str) -> str:
    """Minúsculas y sin tildes ni diéresis (la ñ cuenta como n). Solo sirve para avisar; nunca se muestra ni se cita."""
    return _COMBINING.sub("", unicodedata.normalize("NFD", text)).casefold()


def accent_hint(lines: list[str], query: str) -> dict | None:
    """Para usar cuando la búsqueda exacta no halló nada: cuenta las coincidencias que habría ignorando las tildes (y si el
    acento está compuesto o descompuesto). Devuelve None si tampoco así hay ninguna. Es solo un aviso: no cambia los resultados."""
    if len(query) > MAX_QUERY_CHARS:
        raise ValueError(f"La búsqueda supera {MAX_QUERY_CHARS} caracteres.")
    needle = fold_accents(query.strip())
    if not needle:
        return None
    total = matching = 0
    for line in lines:
        count = fold_accents(line).count(needle)
        if count:
            matching += 1
            total += count
    return {"total_occurrences": total, "lines_with_matches": matching} if total else None


def _range_label(start: int, end: int) -> str:
    return f"línea {start}" if start == end else f"líneas {start}–{end}"


def _page_label(pages: list[int | None], start: int, end: int) -> str:
    chosen = [p for p in pages[start - 1:end] if p is not None]
    if not chosen:
        return ""
    low, high = min(chosen), max(chosen)
    return f"página {low}" if low == high else f"páginas {low}–{high}"


def locator(lines: list[str], start: int, end: int, derived_sha256: str) -> str:
    """Localizador exacto: líneas (y página si hay) del texto derivado, más el prefijo del SHA-256 de esa versión."""
    if not 1 <= start <= end <= len(lines):
        raise ValueError("Rango de líneas fuera del texto.")
    page = _page_label(page_index(lines), start, end)
    return f"Texto derivado, {_range_label(start, end)}{', ' + page if page else ''} [derivado SHA-256 {derived_sha256[:16]}…]"


def quote(lines: list[str], start: int, end: int, limit: int = MAX_QUOTE_CHARS) -> tuple[str, int]:
    """Texto literal de las líneas elegidas. Devuelve (texto, caracteres omitidos); si se recorta, se avisa en la cita."""
    if not 1 <= start <= end <= len(lines):
        raise ValueError("Rango de líneas fuera del texto.")
    text = "\n".join(lines[start - 1:end])
    if len(text) <= limit:
        return text, 0
    return text[:limit], len(text) - limit


def citation_text(original_name: str, original_sha256: str, derived_sha256: str, lines: list[str], start: int, end: int) -> str:
    text, omitted = quote(lines, start, end)
    cut = f"\n[cita recortada: se omiten {omitted} caracteres; usa el localizador]" if omitted else ""
    where = locator(lines, start, end, derived_sha256)
    return (f"«{text}»{cut}\n— {original_name} · SHA-256 del original {original_sha256}\n"
            f"  {where} · SHA-256 completo del derivado {derived_sha256}")
