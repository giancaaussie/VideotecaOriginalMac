#!/usr/bin/env python3
"""Reglas de género Mac ↔ YouTube Music (cuenta Videoteca Original).

Este es el único lugar con las reglas. Las importan el inventario, la comparación
Mac/YTM y la descarga al Mac, y aplican solas en cada corrida.

Reglas (Gianca, 18 nov 2026):
- Las playlists de género de YouTube Music son la fuente de verdad.
- Si un tema está en 🚪 Del Baúl Y en otra playlist de género, gana la otra
  (p. ej. Emmanuel — La Chica de Humo va a Latino, no a Del Baúl).
- 🌕 Indies se guarda en la carpeta Indie.
- La etiqueta de la carpeta Spinetta es «Spinettiano», nunca «Spinetta».
- El género Alternativa nunca se escribe «Alternative».
- 🌌 Videoteca, Rolling Sets 🎪 y 🔎 To Check no son géneros
  ni mandan la carpeta del Mac.
- 🔎 To Check nunca se sincroniza ni se descarga al MacBook
  (PLAYLISTS_SIN_DESCARGA). Solo se inventaría. Si un tema está solo ahí
  (o ahí más Videoteca/Liked), no entra al plan de descarga.
- Rolling Sets 🎪 se ignora por completo en el inventario, el
  cruce Mac/YTM y bajar_audio_ytm.py (no se empareja, no se cuenta como
  faltante, no se baja a la carpeta de género). Se baja por separado con
  bajar_playlists_especiales.py, con duplicados permitidos.
- J. Cole 🧢 (PLdE6T_mOmMU0) se archivó el 26 nov 2026: las keepers pasaron a Hip-Hop 🧯 y se borraron la playlist de YouTube Music, la de Music.app y la carpeta ~/Music/🧢 J. Cole The Fall Off/. Ya no se descarga aparte.
"""
from __future__ import annotations

# playlistId → (nombre de la playlist, carpeta en ~/Music)
PLAYLISTS_GENERO: dict[str, tuple[str, str]] = {
    "PLOCVy4eziYPQ": ("🌃 Urbano", "🌃 Urbano"),
    "PLJfPV-RGDPPk": ("🎴 Alternativa", "🎴 Alternativa"),
    "PLOeFUQ__8CO8": ("🌕 Indies", "🌕 Indie"),
    "PLGBg1uNCzhpg": ("🧯 Hip-Hop", "🧯 Hip-Hop"),
    "PLN4kG8LSFtbg": ("🎤 Rap", "🎤 Rap"),
    "PLbQSGgJbo8Ko": ("🏞 Latino", "🏞 Latino"),
    "PLRH3UVWC3upo": ("🎸 Rock", "🎸 Rock"),
    "PLQc12X8zrdRo": ("🌴 Reggae", "🌴 Reggae"),
    "PLSDJKJveO2fQ": ("📼 New Wave", "📼 New Wave"),
    "PLJGY3MsvrFhI": ("⚡ Electro", "⚡ Electro"),
    "PLVTnQlrjwCGClcMKGdAxfvVwGzZYYCwYP": ("🪷 Ambient", "🪷 Ambient"),
    "PLVTnQlrjwCGBeTGkJN6NQwOqTwYfk5d4_": ("🎧 Beats", "🎧 Beats"),
    "PLCbg5W6OFf50": ("🚪 Del Baúl", "🚪 Del Baúl"),
    "PLYBtIrJkoYBU": ("🌞 Spinetta", "🌞 Spinetta"),
    "PLOG56VilIaLU": ("🌙 Lo-Fi", "🌙 Lo-Fi"),
}

# Listas que se pueden repetir y no definen género ni carpeta.
# Los nombres canónicos siguen el título vivo en YouTube Music.
PLAYLISTS_ESPECIALES: dict[str, str] = {
    "PLMhayPdDwPYs": "🌌 Videoteca",
    "PLUnY8Wt2KAkM": "Rolling Sets 🎪",
    # PLdE6T_mOmMU0 J. Cole 🧢: archivada 26 nov 2026 (keepers en Hip-Hop 🧯).
    "PLXDl-GkUSDAo": "🔎 To Check",
}

# Alias de título (emoji al otro lado, nombre viejo, etc.) para filtrar por nombre.
ALIAS_PLAYLISTS_ESPECIALES: dict[str, tuple[str, ...]] = {
    "PLMhayPdDwPYs": ("🌌 Videoteca", "Videoteca 🌌"),
    "PLUnY8Wt2KAkM": ("Rolling Sets 🎪", "🎪 Rolling Sets", "🎪 Rolling Sets 2026"),
    "PLXDl-GkUSDAo": ("🔎 To Check", "To Check 🔎"),
}

# Gianca, 18 nov 2026: Rolling Sets 🎪 se baja con un script aparte
# (bajar_playlists_especiales.py). Duplicados permitidos: el tema también
# puede vivir en su carpeta de género. Artista = la playlist; el título lleva
# el artista real entre paréntesis.
# J. Cole 🧢 se dejó de descargar aparte el 26 nov 2026 (playlist y carpeta borradas).
PLAYLISTS_DESCARGA_APARTE: dict[str, dict[str, str]] = {
    "PLUnY8Wt2KAkM": {
        "artista": "Rolling Sets",
        "album": "Rolling Sets 🎪",
        "carpeta": "🎪 Rolling Sets",
    },
}

ID_VIDEOTECA = "PLMhayPdDwPYs"
ID_LIKED = "LM"
ID_TO_CHECK = "PLXDl-GkUSDAo"
# Videoteca y Liked no cuentan al decidir si un tema «solo» está en una lista de descarga aparte.
IDS_AUXILIARES_CRUCE = frozenset({ID_VIDEOTECA, ID_LIKED})
# Gianca, 22 nov 2026: To Check no se sincroniza ni se descarga al MacBook.
PLAYLISTS_SIN_DESCARGA: frozenset[str] = frozenset({ID_TO_CHECK})
CARPETA_MUSIC_APP = "Music"  # ~/Music/Music es la biblioteca de Music.app; no es un género y no se borra.
CARPETA_LOFI = "🌙 Lo-Fi"  # se conserva si quedan canciones sin playlist de género.

# 24 nov 2026 (Gianca): las carpetas de ~/Music llevan el emoji de su playlist de YTM.
CARPETA_CON_EMOJI: dict[str, str] = {
    'Alternativa': '🎴 Alternativa',
    'Ambient': '🪷 Ambient',
    'Beats': '🎧 Beats',
    'Del Baúl': '🚪 Del Baúl',
    'Electro': '⚡ Electro',
    'Hip-Hop': '🧯 Hip-Hop',
    'Indie': '🌕 Indie',
    'Latino': '🏞 Latino',
    'Lo-Fi': '🌙 Lo-Fi',
    'New Wave': '📼 New Wave',
    'Rap': '🎤 Rap',
    'Reggae': '🌴 Reggae',
    'Rock': '🎸 Rock',
    'Spinetta': '🌞 Spinetta',
    'Urbano': '🌃 Urbano',
    'Rolling Sets': '🎪 Rolling Sets',
}

# Etiqueta `genre` del archivo, cuando no coincide con el nombre de la carpeta.
ETIQUETA_POR_CARPETA: dict[str, str] = {
    "Spinetta": "Spinettiano",
}
TAG_ALTERNATIVA = "Alternativa"
TAG_ALTERNATIVA_PROHIBIDO = "Alternative"


def es_playlist_genero(playlist_id: str) -> bool:
    return playlist_id in PLAYLISTS_GENERO


def es_playlist_descarga_aparte(playlist_id: str) -> bool:
    return playlist_id in PLAYLISTS_DESCARGA_APARTE


def ids_descarga_aparte() -> frozenset[str]:
    return frozenset(PLAYLISTS_DESCARGA_APARTE)


def es_playlist_sin_descarga(playlist_id: str) -> bool:
    """True para 🔎 To Check: no se sincroniza ni se baja al Mac."""
    return playlist_id in PLAYLISTS_SIN_DESCARGA


def ids_sin_descarga() -> frozenset[str]:
    return PLAYLISTS_SIN_DESCARGA


def ids_para_descarga() -> list[str]:
    """Playlists que el job del Mac puede listar y bajar. Nunca incluye To Check."""
    return [
        pid
        for pid in list(PLAYLISTS_GENERO) + list(PLAYLISTS_DESCARGA_APARTE)
        if pid not in PLAYLISTS_SIN_DESCARGA
    ]


def solo_en_sin_descarga(playlist_ids: list[str] | tuple[str, ...] | set[str]) -> bool:
    """True si, sin contar Videoteca ni Liked, el tema solo está en To Check (no se baja)."""
    ids = [p for p in playlist_ids if p and p not in IDS_AUXILIARES_CRUCE]
    return bool(ids) and all(p in PLAYLISTS_SIN_DESCARGA for p in ids)


def ids_omitidas_en_inventario() -> frozenset[str]:
    """Videoteca (duplica géneros) + las dos de descarga aparte."""
    return frozenset({ID_VIDEOTECA, *PLAYLISTS_DESCARGA_APARTE})


def nombres_omitidos_en_inventario() -> frozenset[str]:
    """Títulos canónicos y alias de las playlists que el inventario no lista."""
    nombres: set[str] = set()
    for pid in ids_omitidas_en_inventario():
        if pid in PLAYLISTS_ESPECIALES:
            nombres.add(PLAYLISTS_ESPECIALES[pid])
        nombres.update(ALIAS_PLAYLISTS_ESPECIALES.get(pid, ()))
    return frozenset(nombres)


def especiales_en_inventario() -> list[tuple[str, str]]:
    """(nombre, playlistId) de especiales que sí se inventarian (hoy: To Check)."""
    omitidas = ids_omitidas_en_inventario()
    return [(nombre, pid) for pid, nombre in PLAYLISTS_ESPECIALES.items() if pid not in omitidas]


def solo_en_descarga_aparte(playlist_ids: list[str] | tuple[str, ...] | set[str]) -> bool:
    """True si, sin contar Videoteca ni Liked, el tema solo está en Rolling Sets (u otra lista de descarga aparte).

    Esos temas no entran al cruce ni se cuentan como faltantes del inventario principal.
    Si también está en una playlist de género o en To Check, se mantiene.
    """
    ids = [p for p in playlist_ids if p and p not in IDS_AUXILIARES_CRUCE]
    return bool(ids) and all(p in PLAYLISTS_DESCARGA_APARTE for p in ids)


def titulo_con_artista_real(titulo: str, artista_real: str) -> str:
    """«Canción (Artista real)», sin repetir el paréntesis si ya está al final."""
    t = (titulo or "").strip()
    a = (artista_real or "").strip()
    if not a:
        return t
    suf = f"({a})"
    if t.casefold().endswith(suf.casefold()):
        return t
    return f"{t} {suf}"


def carpeta_de_playlist(playlist_id: str) -> str | None:
    """Carpeta Mac de una playlist de género, o None si es especial/desconocida."""
    info = PLAYLISTS_GENERO.get(playlist_id)
    return info[1] if info else None


def carpeta_mac_destino(playlist_ids: list[str] | tuple[str, ...] | set[str]) -> str | None:
    """Carpeta Mac según las playlists de género en las que está el tema.

    Si está en Del Baúl y en otra playlist de género, gana la otra.
    Si solo está en Del Baúl, va a Del Baúl.
    Si queda más de un género (sin contar Del Baúl), no se elige sola (None).
    Las listas especiales se ignoran.
    """
    carpetas: list[str] = []
    for pid in playlist_ids:
        folder = carpeta_de_playlist(pid)
        if folder and folder not in carpetas:
            carpetas.append(folder)
    otros = [c for c in carpetas if c != "🚪 Del Baúl"]
    if len(otros) == 1:
        return otros[0]
    if len(otros) > 1:
        return None
    if carpetas == ["🚪 Del Baúl"]:
        return "🚪 Del Baúl"
    return None


def nombre_base(carpeta: str) -> str:
    """Nombre de la carpeta sin el emoji inicial (24 nov 2026: carpetas con emoji)."""
    c = (carpeta or "").strip()
    for base, conemoji in CARPETA_CON_EMOJI.items():
        if c in (base, conemoji):
            return base
    return c


def carpeta_disco(carpeta: str) -> str:
    """Nombre real en disco (con emoji) de una carpeta, venga con o sin emoji."""
    return CARPETA_CON_EMOJI.get(nombre_base(carpeta), carpeta)


def etiqueta_genero(carpeta: str) -> str:
    """Etiqueta `genre` que debe llevar un archivo en esa carpeta."""
    carpeta = nombre_base(carpeta)
    if carpeta == "Alternativa":
        return TAG_ALTERNATIVA
    return ETIQUETA_POR_CARPETA.get(carpeta, carpeta)


def normalizar_etiqueta(tag: str) -> str:
    """Corrige grafías: 'Alternative' → 'Alternativa'. El resto se deja igual."""
    if (tag or "").strip().casefold() == TAG_ALTERNATIVA_PROHIBIDO.casefold():
        return TAG_ALTERNATIVA
    return tag


def ruta_mac(carpeta: str, music_root: str = "/Users/aussiehygge/Music") -> str:
    from pathlib import Path
    return str(Path(music_root) / carpeta_disco(carpeta))
