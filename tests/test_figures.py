"""
Tests de les figures de la memòria (`src/figures/`), amb el magatzem de la
fixture sintètica: cada figura es dibuixa, es desa a 300 ppp i diu quina
pregunta respon i de quin mart surt.
"""

import inspect
import os

import numpy as np
import pytest
from PIL import Image

from figures import common, make_all


@pytest.fixture
def con(warehouse):
    connection = common.connect(warehouse)
    yield connection
    connection.close()


@pytest.mark.parametrize("module", make_all.FIGURES, ids=lambda m: m.NAME)
def test_every_figure_is_drawn_and_saved_at_300_dpi(module, con, tmp_path):
    path = common.save(module.draw(con), module.NAME, str(tmp_path))

    with Image.open(path) as image:
        assert image.format == "PNG"
        assert [round(d) for d in image.info["dpi"]] == [common.DPI, common.DPI]
        assert image.width > 1000


@pytest.mark.parametrize("module", make_all.FIGURES, ids=lambda m: m.NAME)
def test_every_figure_says_its_question_and_source_mart(module):
    header = inspect.getdoc(module)
    assert "Pregunta:" in header and ("Mart:" in header)


def test_figure_names_are_unique():
    names = [module.NAME for module in make_all.FIGURES]
    assert len(names) == len(set(names))


def test_make_all_writes_every_figure(warehouse, tmp_path):
    paths = make_all.make(warehouse=warehouse, out_dir=str(tmp_path))

    assert sorted(os.path.basename(p) for p in paths) == sorted(f"{m.NAME}.png" for m in make_all.FIGURES)


def test_make_all_refuses_unknown_names_and_a_missing_warehouse(warehouse, tmp_path):
    with pytest.raises(ValueError, match="nope"):
        make_all.make(["nope"], warehouse=warehouse, out_dir=str(tmp_path))
    assert make_all.main(["--warehouse", str(tmp_path / "missing.duckdb")]) == 1
    assert make_all.main(["nope", "--warehouse", warehouse, "--out", str(tmp_path)]) == 1


def _tall_figure():
    """Una figura alta com la de les versions: una fila amb nom per dataset."""
    fig, ax = common.new_figure(5, 12)
    rows = list(range(80))
    ends = [row % 7 + 1 for row in rows]
    ax.hlines(rows, 0, ends, color=common.COLORS["deemphasis"])
    ax.scatter(ends, rows, s=40, color=common.COLORS["series"][0])
    ax.set_yticks(rows, [f"owner/dataset_{row}" for row in rows])
    return fig


def test_a_figure_saved_in_strips_is_the_same_image(tmp_path):
    normal = common.save(_tall_figure(), "normal", str(tmp_path))
    strips = common.save(_tall_figure(), "strips", str(tmp_path), max_pixels=1, strip_rows=500)

    with Image.open(normal) as a, Image.open(strips) as b:
        assert b.height > 5 * 500
        assert a.size == b.size
        assert [round(d) for d in b.info["dpi"]] == [common.DPI, common.DPI]
        assert np.array_equal(np.asarray(a.convert("RGBA")), np.asarray(b.convert("RGBA")))


def test_only_a_figure_too_large_for_memory_is_saved_in_strips(monkeypatch, tmp_path):
    used = []
    monkeypatch.setattr(common, "_save_in_strips", lambda fig, path, rows: used.append(path))

    common.save(_tall_figure(), "small", str(tmp_path))
    common.save(_tall_figure(), "large", str(tmp_path), max_pixels=1)

    assert [os.path.basename(path) for path in used] == ["large.png"]
