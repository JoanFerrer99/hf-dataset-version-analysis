"""
Figura: freqüència de cada codi de la taxonomia.
Pregunta: amb quina freqüència surt cada codi, i de quina dimensió de la taxonomia és?
Mart: mart_code_frequency.
"""

import matplotlib.pyplot as plt
from matplotlib.patches import Patch

from figures import common

NAME = "fig_code_frequency"


def draw(con) -> plt.Figure:
    """
    Una barra horitzontal per codi (canvis, un per comparació), en l'ordre de la
    taxonomia i del color de la seva dimensió (taxonomia v0.1). Els codis de metadades i
    emmagatzematge, que no detecta el motor, només hi surten si en tenen algun.

    :param con: connexió al magatzem.
    """
    df = common.query(con, """
        select code, name, dimension, n_changes
        from mart_code_frequency
        where n_changes > 0 or dimension not in ('Related Information', 'Storage')
        order by code
    """)
    colors = dict(zip(common.DIMENSIONS, common.COLORS["series"]))
    labels = df["code"] + " " + df["name"]
    fig, ax = common.new_figure(7.5, 5.2)
    y = range(len(df))[::-1]
    ax.barh(list(y), df["n_changes"], height=0.55, color=df["dimension"].map(colors))
    ax.set_yticks(list(y), labels)
    ax.grid(axis="y", visible=False)
    ax.xaxis.set_major_formatter(common.thousands())
    ax.set_xlabel("Canvis (comparacions amb el codi)")
    present = [d for d in common.DIMENSIONS if d in set(df["dimension"])]
    common.legend(ax, handles=[Patch(color=colors[d], label=common.DIMENSION_LABELS[d]) for d in present], ncol=2)
    return fig
