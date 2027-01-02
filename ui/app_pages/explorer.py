"""
Pàgina Explorer: cerca un dataset i mostra tot el que se'n sap. La cerca és al
magatzem i paginada (`data.search_datasets`): la pàgina no carrega mai la llista
sencera. El dataset triat és a l'adreça (`?dataset=`), i es pot compartir.
"""

import pandas as pd
import streamlit as st

import charts
import data
import palette
import star
from fmt import measure, num, table
from star import CRITERIA, ELIGIBILITY, EXCLUSION, RESULTS, VERSION_KINDS

# El "?" de les xifres d'un dataset que es poden confondre.
TILE_HELP = {
    "Tabular commits": star.DATASETS.measure("num_tabular_commits").help,
    "Versions": "The versions kept: the 10 most recent at most.",
    "Versions found": "All the versions found in the repository. Only the 10 most recent are kept and compared.",
}


def search() -> str | None:
    """
    Dibuixa la cerca i una pàgina de resultats.

    :return: el dataset de la fila triada, si se n'ha triat cap.
    """
    with st.container(horizontal=True, vertical_alignment="bottom"):
        text = st.text_input("Search by name or owner", type="search", live="300ms", placeholder="e.g. lerobot",
                             key="explorer_text")
        sort = st.selectbox("Sort by", list(data.SORTS), key="explorer_sort", width=160)
        reverse = st.checkbox("Reverse order", key="explorer_reverse")
        size = st.selectbox("Rows per page", data.PAGE_SIZES, key="explorer_page_size", width=130)
        everything = st.toggle("Include datasets without versions", key="explorer_all")
    # La pàgina és d'una cerca, i la fila triada, d'una pàgina: si canvien, es torna a començar.
    searched = f"{text}_{sort}_{reverse}_{size}_{everything}"
    page = st.session_state.get(f"explorer_page_{searched}", 1)
    found = data.search_datasets(text, not everything, sort, page, size, reverse)
    if found.total == 0:
        st.info("No dataset matches this search.")
        return None
    rows = found.rows.assign(
        eligibility=found.rows["eligibility"].map(ELIGIBILITY),
        comparisons=[None if pd.isna(made) else f"{num(made)} of {num(units)}"
                     for made, units in zip(found.rows["n_compared_units"], found.rows["n_units"])])
    event = st.dataframe(
        table(rows[["dataset_id", "eligibility", "n_versions", "comparisons", "n_changes", "codes", "downloads"]]),
        hide_index=True, on_select="rerun", selection_mode="single-row", placeholder="–",
        key=f"explorer_rows_{searched}_{page}",
        column_config={"dataset_id": st.column_config.TextColumn("Dataset", width="large"),
                       "eligibility": "Eligibility", "n_versions": "Versions",
                       "comparisons": st.column_config.TextColumn(
                           "Pair-wise comparisons", help="Comparisons made, of all the pairs of consecutive versions."),
                       "n_changes": "Differences", "codes": "Codes", "downloads": "Downloads"})
    with st.container(horizontal=True, vertical_alignment="center", horizontal_alignment="distribute"):
        st.caption(f"{num(found.total)} datasets. Select a row to see its details.")
        st.pagination(-(-found.total // size), key=f"explorer_page_{searched}")
    selected = event.selection.rows
    return rows["dataset_id"].iloc[selected[0]] if selected else None


def detail(dataset_id: str) -> None:
    """
    Dibuixa tot el que se sap d'un dataset.

    :param dataset_id: el dataset.
    """
    found = data.dataset_detail(dataset_id)
    if found is None:
        st.warning(f"{dataset_id} is not in the sample.")
        return
    st.subheader(dataset_id)
    facts = [ELIGIBILITY[found["eligibility"]]]
    if found["eligibility_criterion"]:
        facts.append(f"Kind of version: {CRITERIA[found['eligibility_criterion']].lower()}")
    elif found["exclusion_reason"] not in (None, "eligible", "restricted"):
        facts.append(f"Why: {EXCLUSION.get(found['exclusion_reason'], found['exclusion_reason']).lower()}")
    if found["created_at"] is not None:
        facts.append(f"Created {found['created_at']:%d %b %Y}")
    facts += [f"License {found['license'] or 'not declared'}",
              f"Seen on {found['run_date']:%d %b %Y}"]
    st.markdown(" · ".join(facts) + f" · [Open on Hugging Face]({data.HF}{dataset_id})")

    tiles = {"Downloads": found["downloads"], "Git tags": found["num_tags"], "Branches": found["num_branches"],
             "Commits": found["num_commits"], "Tabular commits": found["num_tabular_commits"]}
    if found["n_versions"]:
        tiles |= {"Versions": found["n_versions"],
                  "Pair-wise comparisons with differences": found["n_units_with_change"],
                  "Differences": found["n_changes"]}
        if (found["num_versions_found"] or 0) > found["n_versions"]:
            tiles["Versions found"] = found["num_versions_found"]
    with st.container(horizontal=True):
        for label, value in tiles.items():
            st.metric(label, measure(value, "count"), border=True, help=TILE_HELP.get(label))
    if not found["n_versions"]:
        st.info("This dataset has no versions to compare, so there is nothing else to show.")
        return
    bins = {"downloads": "downloads_bin", "size (oldest version kept)": "initial_size_bin",
            "rows (oldest version kept)": "initial_rows_bin", "columns (oldest version kept)": "initial_columns_bin",
            "versions": "n_versions_bin",
            "tabular commits": "n_tabular_commits_bin"}
    st.caption("Compared with the other datasets: "
               + ", ".join(f"{found[b].lower()} {label}" for label, b in bins.items() if found[b]) + ".")

    versions = data.dataset_versions(dataset_id)
    st.markdown("**Versions**")
    drawn = [(key, label, unit) for key, label, unit in (("data_size_bytes", "Data size", "size"),
                                                         ("n_rows", "Rows", "count"), ("n_columns", "Columns", "count"))
             if versions[key].notna().sum() > 1]
    for column, (key, label, unit) in zip(st.columns(len(drawn)) if drawn else [], drawn):
        df = versions[["version_label"]].assign(date=versions["commit_date"], value=versions[key]).dropna()
        df["text"] = [measure(v, unit) for v in df["value"]]
        with column, st.container(border=True, height="stretch"):
            st.altair_chart(charts.history(df, label, unit, palette.current()), width="stretch")
    sized = versions.assign(version_kind=versions["version_kind"].map(VERSION_KINDS),
                            differences=versions["differences"].replace(RESULTS),
                            data_size=[measure(v, "size") for v in versions["data_size_bytes"]],
                            metadata_size=[measure(v, "size") for v in versions["metadata_size_bytes"]])
    st.dataframe(
        table(sized[["commit_date", "version_label", "version_kind", "n_metadata_files", "metadata_size",
                     "n_data_files", "data_size", "n_rows", "n_columns", "session_commit_count", "conception_days",
                     "lifespan_days", "differences", "commit_url"]]),
        hide_index=True, placeholder="–",
        column_config={
            "version_label": "Version", "version_kind": "Kind of version",
            "commit_date": st.column_config.DatetimeColumn("Date (UTC)", format="DD MMM YYYY, HH:mm"),
            "differences": "Differences", "n_rows": "Rows", "n_columns": "Columns", "data_size": "Data size", "metadata_size": "Metadata size",
            "n_data_files": "Data files", "n_metadata_files": "Metadata files", "session_commit_count": "Commits",
            "conception_days": "Days since previous", "lifespan_days": "Days until next",
            "commit_url": st.column_config.LinkColumn("Commit", display_text=r"commit/([0-9a-f]{7})")})

    st.markdown("**Pair-wise comparisons**")
    comparisons = data.dataset_comparisons(dataset_id)
    if comparisons.empty:
        st.info("This dataset has a single version: there is nothing to compare.")
        return
    st.dataframe(
        table(comparisons.assign(size=[measure(v, "size") for v in comparisons["size_bytes"]])[
            ["date_to", "label_from", "label_to", "format_to", "n_files_from", "n_files_to", "size", "status_label",
             "codes"]]),
        hide_index=True, placeholder="–",
        column_config={"label_from": "From", "label_to": "To",
                       "date_to": st.column_config.DatetimeColumn("Date (UTC)", format="DD MMM YYYY"),
                       "status_label": "Result", "codes": "Codes", "format_to": "Format",
                       "n_files_from": "Files before", "n_files_to": "Files after",
                       "size": st.column_config.TextColumn(
                           "Data size of the pair",
                           help="The data files of the two versions, added up. A pair of more than 500 MB is "
                                "not compared.")})
    changes = data.dataset_changes(dataset_id)
    if not changes.empty:
        st.markdown("**Differences**")
        st.dataframe(changes if changes["evidence"].notna().any() else changes.drop(columns="evidence"),
                     hide_index=True, placeholder="–", column_config={
                         "version_label": "Version", "dimension": "Dimension", "code": "Code", "name_en": "Difference",
                         "evidence": st.column_config.TextColumn("Evidence", width="large")})
    evidence = data.dataset_evidence(dataset_id)
    if not evidence.empty:
        counted = int(evidence["counts"].sum())
        with st.expander(f"Metadata differences found by the MLEvol tool: {counted} of {len(evidence)} count"):
            st.caption("Each difference the tool found in the metadata and storage files, and why it counts or not. "
                       "A code like C000/C100 is still undecided.")
            st.dataframe(evidence, hide_index=True, placeholder="–", column_config={
                "label_to": "Version", "code": "Code", "element": "Element", "description": "Description",
                "evidence": st.column_config.TextColumn("Evidence", width="large"), "file": "File",
                "counts": st.column_config.CheckboxColumn("Counts"), "interest": "Why"})


picked = search()
if picked:
    st.query_params["dataset"] = picked
opened = picked or st.query_params.get("dataset")
if opened:
    detail(opened)
