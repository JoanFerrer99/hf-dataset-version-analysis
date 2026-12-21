"""
El que comparteixen les figures: la connexió de només lectura al magatzem,
l'estil (la mateixa paleta que la interfície, `ui/palette.py`) i com es desen
(PNG a 300 ppp).
"""

import io
import os
import struct
import sys
import zlib

import duckdb
import matplotlib
import numpy as np

matplotlib.use("Agg")

import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402
from matplotlib.backends.backend_agg import RendererAgg  # noqa: E402
from matplotlib.ticker import FuncFormatter  # noqa: E402
from matplotlib.transforms import Bbox  # noqa: E402

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
FIGURES_DIR = os.path.join(REPO_ROOT, "docs", "figures")
# El magatzem compartit, el mateix que la interfície (decisió T-51); un altre amb WAREHOUSE_PATH.
DEFAULT_WAREHOUSE = os.path.join("data", "warehouse", "hf_changes.duckdb")
DPI = 300
# Una figura més gran es desa per franges (T-66): 100 Mpx en RGBA són 400 MB per buffer.
MAX_PIXELS = 100_000_000
STRIP_ROWS = 20_000

sys.path.insert(0, os.path.join(REPO_ROOT, "ui"))
import palette as palettes  # noqa: E402

from figures import fmt  # noqa: E402

COLORS = palettes.LIGHT
DIMENSIONS = palettes.DIMENSIONS
DIMENSION_LABELS = palettes.DIMENSION_LABELS
LEVEL_1 = palettes.LEVEL_1


def warehouse_path() -> str:
    """
    :return: la ruta absoluta del magatzem (`WAREHOUSE_PATH`, o el compartit).
    """
    path = os.environ.get("WAREHOUSE_PATH", DEFAULT_WAREHOUSE)
    return path if os.path.isabs(path) else os.path.join(REPO_ROOT, path)


def connect(path: str | None = None) -> duckdb.DuckDBPyConnection:
    """
    :param path: fitxer del magatzem; per defecte, `warehouse_path()`.
    :return: una connexió de només lectura.
    """
    return duckdb.connect(path or warehouse_path(), read_only=True)


def query(con: duckdb.DuckDBPyConnection, sql: str) -> pd.DataFrame:
    """
    :param con: connexió al magatzem.
    :param sql: consulta.
    :return: el resultat.
    """
    return con.execute(sql).df()


def new_figure(width: float = 7.0, height: float = 4.0) -> tuple[plt.Figure, plt.Axes]:
    """
    Una figura amb l'estil comú: fons blanc, eixos i quadrícula discrets, text en gris.

    :param width: amplada en polzades.
    :param height: alçada en polzades.
    :return: `(figura, eixos)`.
    """
    fig, ax = plt.subplots(figsize=(width, height))
    fig.patch.set_facecolor(COLORS["surface"])
    ax.set_facecolor(COLORS["surface"])
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color(COLORS["axis"])
    ax.tick_params(colors=COLORS["muted"], labelsize=9)
    ax.xaxis.label.set_color(COLORS["muted"])
    ax.yaxis.label.set_color(COLORS["muted"])
    ax.grid(color=COLORS["grid"], linewidth=0.6)
    ax.set_axisbelow(True)
    return fig, ax


def legend(ax: plt.Axes, ncol: int = 4, **kwargs) -> None:
    """Llegenda a dalt, sense marc, amb el text del color principal."""
    leg = ax.legend(frameon=False, loc="lower left", bbox_to_anchor=(0, 1.0), ncol=ncol, fontsize=9, **kwargs)
    for text in leg.get_texts():
        text.set_color(COLORS["text"])


def thousands() -> FuncFormatter:
    """Format dels eixos amb punt de milers (1.868)."""
    return FuncFormatter(lambda value, _: fmt.num(value))


def percent(decimals: int = 0) -> FuncFormatter:
    """Format dels eixos en percentatge amb coma decimal (0,4 %)."""
    return FuncFormatter(lambda value, _: fmt.pct(value, decimals))


def save(fig: plt.Figure, name: str, out_dir: str = FIGURES_DIR, max_pixels: int = MAX_PIXELS,
         strip_rows: int = STRIP_ROWS) -> str:
    """
    Desa la figura en PNG a 300 ppp i la tanca. Si passa de `max_pixels`, la
    desa per franges (decisió T-66).

    :param fig: la figura.
    :param name: nom del fitxer, sense extensió.
    :param out_dir: carpeta de sortida (per defecte, `docs/figures/`).
    :param max_pixels: mida a partir de la qual es desa per franges.
    :param strip_rows: files de cada franja.
    :return: la ruta del PNG.
    """
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, f"{name}.png")
    width, height = fig.get_size_inches() * DPI
    if width * height > max_pixels:
        _save_in_strips(fig, path, strip_rows)
    else:
        fig.savefig(path, dpi=DPI, bbox_inches="tight", facecolor=fig.get_facecolor())
    plt.close(fig)
    return path


def _save_in_strips(fig: plt.Figure, path: str, strip_rows: int) -> None:
    """
    Desa la figura com `bbox_inches="tight"`, però dibuixant-la per franges
    horitzontals i escrivint el PNG fila a fila: mai no hi ha la imatge sencera
    a la memòria. El resultat és el mateix, píxel a píxel.

    :param fig: la figura.
    :param path: el PNG de sortida.
    :param strip_rows: files de cada franja.
    """
    face = fig.get_facecolor()
    # El requadre de "tight", amb un renderer de 8x8 px: el de savefig ocuparia tota la imatge.
    fig.dpi = DPI
    renderer = RendererAgg(8, 8, DPI)
    with renderer._draw_disabled():
        fig.draw(renderer)
    tight = fig.get_tightbbox(renderer).padded(matplotlib.rcParams["savefig.pad_inches"])
    total = int(tight.height * DPI)
    n = -(-total // strip_rows)
    skip = n * strip_rows - total  # files de sobre de la franja de dalt que queden fora del requadre
    with open(path, "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n")
        compressor = zlib.compressobj(6)
        prev = None
        for k in reversed(range(n)):  # de dalt a baix
            bottom = tight.y0 + k * strip_rows / DPI
            # Mig píxel de més perquè int() en doni strip_rows exactes.
            box = Bbox([[tight.x0, bottom], [tight.x1, bottom + (strip_rows + 0.5) / DPI]])
            buffer = io.BytesIO()
            fig.savefig(buffer, format="rgba", dpi=DPI, bbox_inches=box, facecolor=face)
            rows = np.frombuffer(buffer.getbuffer(), np.uint8).reshape(strip_rows, -1)
            if prev is None:
                _png_chunk(f, b"IHDR", struct.pack(">IIBBBBB", rows.shape[1] // 4, total, 8, 6, 0, 0, 0))
                ppm = round(DPI / 0.0254)
                _png_chunk(f, b"pHYs", struct.pack(">IIB", ppm, ppm, 1))
                rows = rows[skip:]
                prev = np.zeros((1, rows.shape[1]), np.uint8)
            # Filtre "Up" del PNG: cada fila menys l'anterior (uint8, mòdul 256).
            up = np.diff(np.vstack([prev, rows]), axis=0)
            prev = rows[-1:].copy()
            lines = np.hstack([np.full((len(up), 1), 2, np.uint8), up])
            _png_chunk(f, b"IDAT", compressor.compress(lines.tobytes()))
        _png_chunk(f, b"IDAT", compressor.flush())
        _png_chunk(f, b"IEND", b"")


def _png_chunk(f, tag: bytes, data: bytes) -> None:
    """Escriu un bloc del PNG: mida, tipus, dades i CRC."""
    f.write(struct.pack(">I", len(data)) + tag + data)
    f.write(struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))
