"""Format dels números a la interfície, a l'anglesa (1,868; 0.42%)."""

import pandas as pd
from pandas.io.formats.style import Styler


def num(value: float, decimals: int = 0) -> str:
    """
    :param value: el número.
    :param decimals: decimals.
    :return: amb coma de milers i punt decimal.
    """
    return f"{value:,.{decimals}f}"


def pct(share: float, decimals: int = 2) -> str:
    """
    :param share: proporció entre 0 i 1.
    :param decimals: decimals.
    :return: el percentatge (p.e. 0.42%).
    """
    return f"{num(share * 100, decimals)}%"


def size(n_bytes: float) -> str:
    """
    :param n_bytes: mida en bytes.
    :return: en KB, MB, GB o TB (1 MB = 1024² bytes, com `--max-dataset-mb`), amb un decimal (p.e. 5.8 GB).
    """
    for unit, power in (("TB", 4), ("GB", 3), ("MB", 2), ("KB", 1)):
        if n_bytes >= 1024**power:
            return f"{num(n_bytes / 1024**power, 1)} {unit}"
    return f"{num(n_bytes)} B"


def file_size(n_bytes: float) -> str:
    """
    :param n_bytes: mida d'un fitxer per descarregar.
    :return: en MB de 10⁶ bytes, com la veu qui el baixa a l'explorador de fitxers (p.e. 7.2 MB).
    """
    return f"{num(n_bytes / 10**6, 1)} MB"


def compact(value: float) -> str:
    """
    :param value: el número.
    :return: sencer fins a 10.000; més enllà, en K, M o B (p.e. 1.2M).
    """
    for unit, power in (("B", 9), ("M", 6), ("K", 3)):
        if abs(value) >= 10**power and abs(value) >= 10_000:
            return f"{num(value / 10**power, 1)}{unit}"
    return num(value) if float(value).is_integer() else num(value, 1)


def measure(value: float | None, unit: str) -> str:
    """
    :param value: el valor d'una mesura, o buit.
    :param unit: `count`, `size` o `days` (`star.Measure.unit`).
    :return: el valor amb la unitat; un guió si és buit.
    """
    if value is None or pd.isna(value):  # també pd.NA, que no es pot comparar (value != value peta)
        return "–"
    return {"size": size, "days": lambda days: f"{num(days, 1)} days"}.get(unit, compact)(value)


def table(df: pd.DataFrame) -> Styler:
    """
    Prepara una taula per a `st.dataframe`: els números amb coma de milers (el format de Streamlit depèn de
    l'idioma del navegador) i un guió on no hi ha valor. Es continua ordenant pel número.

    :param df: la taula.
    :return: la taula amb format.
    """
    return df.style.format(lambda v: num(v) if float(v).is_integer() else num(v, 1), na_rep="–",
                           subset=list(df.select_dtypes("number").columns))
