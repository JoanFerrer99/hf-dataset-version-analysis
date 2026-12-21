"""
Figura: canvis per trimestre i dimensió de la taxonomia.
Pregunta: com evolucionen els canvis al llarg del temps, per dimensió?
Mart: mart_changes_by_quarter.
"""

import matplotlib.pyplot as plt

from figures import common

NAME = "fig_changes_by_quarter"


def draw(con) -> plt.Figure:
    """
    Una columna per trimestre (de la versió nova), apilada per dimensió, amb
    el total a sobre.

    :param con: connexió al magatzem.
    """
    df = common.query(con, """
        select year, quarter, year_quarter, dimension, n_changes
        from mart_changes_by_quarter
        order by year, quarter
    """)
    table = df.pivot_table(index=["year", "quarter", "year_quarter"], columns="dimension", values="n_changes",
                           aggfunc="sum", fill_value=0).reset_index()
    fig, ax = common.new_figure(7.5, 4.0)
    x = range(len(table))
    bottom = [0] * len(table)
    for dimension, color in zip(common.DIMENSIONS, common.COLORS["series"]):
        if dimension not in table:
            continue
        values = table[dimension].tolist()
        ax.bar(x, values, bottom=bottom, width=0.45, color=color, edgecolor=common.COLORS["surface"], linewidth=1.5,
               label=common.DIMENSION_LABELS[dimension])
        bottom = [b + v for b, v in zip(bottom, values)]
    for position, total in zip(x, bottom):
        ax.annotate(common.fmt.num(total), (position, total), xytext=(0, 3), textcoords="offset points",
                    ha="center", fontsize=9, color=common.COLORS["text"])
    # L'any només al primer trimestre de cada any (o al primer de la figura): amb molts trimestres no es trepitgen.
    first = table["year"].ne(table["year"].shift())
    ax.set_xticks(list(x), [f"T{q}\n{y}" if f else f"T{q}" for q, y, f in zip(table["quarter"], table["year"], first)])
    ax.yaxis.set_major_formatter(common.thousands())
    ax.grid(axis="x", visible=False)
    ax.set_xlabel("Trimestre de la versió nova")
    ax.set_ylabel("Canvis")
    common.legend(ax, ncol=2)
    return fig
