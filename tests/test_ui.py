"""
Tests de la interfície (`ui/`), amb un magatzem construït amb dbt a partir de la
fixture sintètica (`tests/fixtures/run_sample/`). Les pàgines es renderitzen amb
`streamlit.testing.v1.AppTest`, sense navegador ni xarxa.

La fixture té 12 datasets, 3 d'elegibles (org/tags-a i org/tags-c pel Criteri A,
org/sessions-b pel B), 7 versions i 4 comparacions: 3 de fetes, totes amb
canvis, i la d'org/tags-c, massa gran.
"""

import json
import os

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

import build_warehouse as bw

UI = os.path.join(bw.REPO_ROOT, "ui")
APP = os.path.join(UI, "app.py")
PAGES = ["app_pages/home.py", "app_pages/datasets.py", "app_pages/versions.py", "app_pages/explorer.py"]


@pytest.fixture
def ui(warehouse, monkeypatch):
    """Els mòduls de `ui/` importables, apuntant al magatzem de la fixture; la memòria cau es buida a cada test."""
    monkeypatch.setenv("WAREHOUSE_PATH", warehouse)
    monkeypatch.syspath_prepend(UI)
    st.cache_resource.clear()
    st.cache_data.clear()
    yield
    st.cache_resource.clear()
    st.cache_data.clear()


@pytest.fixture
def app(ui):
    """L'aplicació."""
    return AppTest.from_file(APP, default_timeout=30)


@pytest.fixture
def data(ui):
    import data
    return data


@pytest.fixture
def star(ui):
    import star
    return star


@pytest.fixture
def shell(ui):
    import shell
    return shell


def _page(app, page, **state):
    """Obre una pàgina amb els filtres (o altres valors de `st.session_state`) ja triats."""
    for key, value in state.items():
        app.session_state[key] = value
    app.switch_page(page).run()
    assert not app.exception, [e.value for e in app.exception]
    return app


def _metrics(app) -> dict:
    return {m.label: m.value for m in app.metric}


def _components(app) -> dict:
    """Els components HTML (CCv2) dibuixats al cos de la pàgina: nom -> les dades que ha rebut cada un, en ordre."""
    found = {}
    for element in app.main.children.values():
        if getattr(element, "type", None) == "bidi_component":
            found.setdefault(element.proto.component_name, []).append(json.loads(element.proto.json))
    return found


# ---------------------------------------------------------------------------
# L'aplicació i la pàgina d'inici
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("page", PAGES)
def test_every_page_renders_without_errors(app, page):
    app.run()
    _page(app, page)


def test_the_shell_draws_the_navigation_and_the_page_header(app):
    # Una execució normal (no `switch_page`) passa per app.py: navegació i capçalera.
    app.run()

    assert not app.exception
    nav, header = _components(app)["hf_nav"][0], _components(app)["hf_header"][0]
    assert [page["title"] for page in nav["pages"]] == ["Home", "Datasets", "Versions", "Explorer"]
    assert nav["active"] == "Home" and header["title"] == "How tabular datasets on Hugging Face change"
    assert "run_sample" in nav["badge"]
    assert not app.sidebar.children  # sense barra lateral: la navegació nativa està amagada


def test_home_explains_what_a_version_is_before_using_the_word(app, shell, data):
    """El resum és per a qui no coneix el projecte (T-80): problema, mètode i resultats, amb les xifres del magatzem."""
    from fmt import num, pct

    app.run()
    home, text = shell.PAGES[0], app.markdown[0].value
    assert text == shell.abstract(data.key_figures(), data.code_counts(), num, pct)
    assert "version" not in (home["heading"] + home["subtitle"]).lower()
    assert "version" not in text.partition("**versions**")[0].lower() and "A version is" in text
    assert "**12 datasets**" in text and "**3 datasets**" in text and "have differences**" in text
    nothing = {**data.key_figures(), "compared": 0, "changed": 0}
    assert "have differences" not in shell.abstract(nothing, data.code_counts(), num, pct)


def test_home_shows_only_the_key_figures(app):
    app.run()

    (cards,) = _components(app)["hf_cards"]
    assert {card["label"]: card["value"] for card in cards["cards"]} == {
        "Datasets sampled": "12", "Eligible datasets": "3", "Versions": "7",
        "Pair-wise comparisons with differences": "3"}
    assert not app.dataframe


def test_home_shows_every_code_of_the_taxonomy_also_the_ones_never_found(app, data):
    codes = data.code_counts()
    assert len(codes) == 22 and codes["n_units"].is_monotonic_decreasing and codes["n_units"].iloc[-1] == 0

    app.run()

    (note,) = [c.value for c in app.caption if "looked for and not found" in c.value]
    assert "C323" in note and "C221" not in note


def test_a_missing_warehouse_shows_how_to_build_it(app, monkeypatch, tmp_path):
    monkeypatch.setenv("WAREHOUSE_PATH", str(tmp_path / "missing.duckdb"))

    app.run()

    assert not app.exception
    assert "build_warehouse.py --rebuild" in app.error[0].value


def test_the_published_site_links_to_the_data_files(app, monkeypatch):
    import downloads

    monkeypatch.setattr(downloads, "is_published", lambda: True)
    app.run()

    assert not app.exception
    assert [element.proto.url for element in app.get("link_button")] == list(downloads.FILES.values())
    assert all(" MB" in element.proto.label for element in app.get("link_button"))


def test_the_zip_says_its_size_once_extracted(ui):
    import downloads

    sizes = {"hf_star_schema.duckdb": 24_391_680, "versions.csv": 2_753_099, "datasets.csv": 7_241_789}
    assert downloads.labels(sizes) == {"DuckDB file": "DuckDB file (24.4 MB)", "CSV files": "CSV files (10.0 MB unzipped)"}
    assert downloads.labels({}) == {"DuckDB file": "DuckDB file", "CSV files": "CSV files"}


def test_versions_and_datasets_open_with_how_versions_are_found(app, star):
    """A Datasets també: hi ha xifres de les versions. Diu què és elegible i quines versions són la més antiga i l'última."""
    for page in ("versions", "datasets"):
        _page(app, f"app_pages/{page}.py")
        (about,) = app.expander
        assert about.label == "How versions are found"
        assert about.markdown[0].value == star.ABOUT_VERSIONS
    assert all(text in star.ABOUT_VERSIONS for text in (star.HOW_VERSIONS, "Eligible", star.OLDEST, star.LATEST))


def test_no_help_talks_about_the_first_or_the_last_version(star):
    """La més antiga que es guarda pot no ser la primera, i la més recent pot deixar de ser l'última (T-79)."""
    for s in (star.VERSIONS, star.DATASETS):
        texts = [t for a in s.attributes.values() for t in (a.label, a.help, a.missing, *map(str, a.labels.values()))]
        texts += [t for m in s.measures for t in (m.label, m.title, m.help)]
        assert not [t for t in texts if "first version" in t.lower() or "last version" in t.lower()]
        assert not [m.title for m in s.measures if not m.title.startswith(("Total ", "Mean "))]


# ---------------------------------------------------------------------------
# Versions i Datasets: la taula de fets, els filtres i els grups
# ---------------------------------------------------------------------------

def test_versions_page_adds_up_the_counts_and_averages_the_large_measures(app):
    _page(app, "app_pages/versions.py")

    metrics = _metrics(app)
    assert metrics["Versions"] == "7"
    assert metrics["Data files"] == "14"  # 2 a cada versió
    assert metrics["Rows"] == "268"  # (100 + 120 + 120 + 500 + 500) / 5: org/tags-c no s'ha pogut llegir
    assert metrics["Columns"] == "6.4"
    rows = next(m for m in app.metric if m.label == "Rows")
    assert rows.delta == "Median 120 · 5 versions"  # la mediana i de quantes surt es veuen a la targeta
    assert "**mean 268**, **median 120**, minimum 100, maximum 500" in rows.help
    assert "Known for 5 of the 7 versions selected." in rows.help
    files = next(m for m in app.metric if m.label == "Data files")
    assert "**Total: 14.** Per version: **mean 2**, **median 2**" in files.help
    assert any("Mean per version, with the median below" in m.value for m in app.markdown)
    assert any("Totals of the 7 versions selected" in m.value for m in app.markdown)


def test_datasets_page_adds_up_the_counts(app):
    _page(app, "app_pages/datasets.py")

    metrics = _metrics(app)
    assert metrics["Datasets"] == "12"
    assert metrics["Versions kept"] == "7"
    assert metrics["Git tags"] == "8"  # 3 + 2 + 2, i 1 d'org/same-day


def test_each_help_says_how_many_eligible_datasets_it_is_about(data, star, app):
    """Versions found surt de més datasets que els elegibles, i les files, de menys: l'ajuda ho explica (T-79)."""
    values, eligible = data.star_measures(star.DATASETS, {}), data.star_eligible(star.DATASETS, {})
    assert eligible == data.star_count(star.DATASETS, {"eligibility": ("Si",)})
    assert all(v["n_eligible"] <= min(v["n"], eligible) for v in values.values())
    _page(app, "app_pages/datasets.py")
    helps = {m.label: m.help for m in app.metric}
    found = values["num_versions_found"]
    others = int(found["n"] - found["n_eligible"])
    assert others > 0
    assert f"Known for all {eligible} eligible datasets, and for {others} that are not eligible" in helps[
        "Versions found"]
    assert helps["Oldest version kept: rows"].endswith(f" of the {eligible} eligible datasets.")
    assert all("**mean " in helps[m.label] and "**median " in helps[m.label] for m in star.DATASETS.measures)


def test_the_filters_of_several_dimensions_combine_with_and(app):
    _page(app, "app_pages/versions.py", filter_versions_version_kind=["tag"],
          filter_versions_differences_status=["changed"])

    assert _metrics(app)["Versions"] == "2"  # v1.1 i v2.0 d'org/tags-a
    assert "AND" in app.caption[0].value


def test_the_values_of_one_attribute_combine_with_or(app):
    _page(app, "app_pages/datasets.py", filter_datasets_eligibility=["Si", "Restringit"])

    assert _metrics(app)["Datasets"] == "4"


def test_filters_without_results_say_so(app):
    _page(app, "app_pages/datasets.py", filter_datasets_owner="nobody")

    assert "No datasets match" in app.info[0].value


def test_there_is_one_filter_per_dimension(app, star):
    _page(app, "app_pages/versions.py")

    assert [element.proto.popover.label for element in app.get("popover")] == [
        d.label for d in star.VERSIONS.dimensions]


def test_a_filter_loads_its_options_when_it_opens_and_keeps_its_values_closed(app, data, monkeypatch):
    asked = []
    options = data.star_options
    monkeypatch.setattr(data, "star_options", lambda star, key, *args: asked.append(key) or options(star, key, *args))
    _page(app, "app_pages/versions.py", filter_versions_version_kind=["tag"])
    assert asked == [] and _metrics(app)["Versions"] == "5"

    app.session_state["popover_versions_Kind of version"] = True
    app.run()
    assert asked == ["version_kind"] and not app.exception

    app.session_state["popover_versions_Kind of version"] = False
    app.run()
    assert _metrics(app)["Versions"] == "5"


def test_a_filter_button_does_not_change_while_it_is_open(app):
    """Streamlit tanca un desplegable obert si li canvia el text o el color."""
    def button(is_open):
        app.session_state["popover_versions_Kind of version"] = is_open
        app.run()
        proto = next(e.proto.popover for e in app.get("popover") if e.proto.popover.label.startswith("Kind of version"))
        return proto.label, proto.type

    _page(app, "app_pages/versions.py")
    opened = button(True)
    app.session_state["filter_versions_version_kind"] = ["tag"]
    assert button(True) == opened == ("Kind of version", "secondary")
    assert _metrics(app)["Versions"] == "5"
    assert button(False) == ("Kind of version · 1", "primary")


def test_a_filter_says_all_until_a_value_is_picked(app, star):
    """La pastilla "All" es treu en triar un valor i torna en treure'ls tots o en clicar-la (T-80)."""
    key = "filter_versions_version_kind"
    _page(app, "app_pages/versions.py", **{"popover_versions_Kind of version": True})

    def pick(values):
        next(e for e in app.get("button_group") if e.key == key).set_value(values).run()
        assert not app.exception
        return app.session_state[key], _metrics(app)["Versions"]

    assert (app.session_state[key], _metrics(app)["Versions"]) == ([star.ALL], "7")
    assert pick([star.ALL, "tag"]) == (["tag"], "5")
    assert pick(["tag", "commit"]) == (["tag", "commit"], "7")
    assert pick([star.ALL, "tag", "commit"]) == ([star.ALL], "7")
    assert pick(["tag"]) == (["tag"], "5")
    assert pick([]) == ([star.ALL], "7")


def test_only_the_long_lists_of_values_are_hidden_in_a_dropdown(app, data, star):
    """Els altres valors es veuen tots; i cap desplegable no ofereix "Select all", que és el mateix que no triar res."""
    import star_view

    state = {f"popover_{s.key}_{d.label}": True for s in (star.VERSIONS, star.DATASETS) for d in s.dimensions}
    for s in (star.VERSIONS, star.DATASETS):
        _page(app, f"app_pages/{s.key}.py", **state)
        long = {a.label for a in s.attributes.values()
                if a.kind != "text" and len(data.star_options(s, a.key)) > star_view.PILLS}
        assert {m.label for m in app.multiselect} == long
        assert all(m.proto.placeholder.startswith("All ") for m in app.multiselect)


def test_the_groups_without_a_value_are_counted_and_left_out(app, data, star):
    """Al roll-up, ni el gràfic ni la taula porten els grups a 0 o sense dades, si no es demanen (T-80)."""
    _page(app, "app_pages/datasets.py", group_datasets="Eligibility: Why not eligible",
          measure_datasets="Total versions kept")
    counts = data.star_groups(star.DATASETS, {}, "exclusion_reason", "n_versions").attrs
    valued = counts["groups"] - counts["zero"] - counts["empty"]
    assert 0 < valued < counts["groups"]
    assert any(c.value.startswith(f"**Why not eligible: {valued} of {counts['groups']} have a value") for c in app.caption)
    assert len(app.dataframe[0].value) == valued

    app.toggle(key="without_datasets").set_value(True).run()
    assert len(app.dataframe[0].value) == counts["groups"]


def test_the_rows_of_a_star_are_its_fact_table(data, star):
    for s, table in ((star.VERSIONS, "fact_version"), (star.DATASETS, "fact_dataset")):
        assert data.star_count(s, {}) == data._query(f"select count(*) as n from {table}")["n"].iloc[0]


def test_every_attribute_and_measure_of_the_model_works(data, star):
    for s in (star.VERSIONS, star.DATASETS):
        assert set(data.star_measures(s, {})) == {m.key for m in s.measures}
        for key, attribute in s.attributes.items():
            assert data.star_groups(s, {}, key)["n_rows_in_group"].sum() > 0, key
            if attribute.kind != "text":
                values = data.star_options(s, key)
                assert values, key
                assert data.star_count(s, {key: values[:1]}) > 0, key
        for date in s.dates:
            for m in s.measures:
                stats = data.star_quarter_stats(s, {}, date, m.key)
                assert list(stats.columns) == ["quarter", "color", "low", "mid", "high", "n"], m.key


def test_quarter_stats_use_the_mean_for_counts_and_skip_small_quarters(data, star, monkeypatch):
    """Les mesures que se sumen (comptes) fan la mitjana; les altres, la mediana i el 50 % central."""
    monkeypatch.setattr(data, "MIN_PER_QUARTER", 1)
    tags = data.star_quarter_stats(star.DATASETS, {}, "created_at", "num_tags")
    facts = data._query("select cast(date_trunc('quarter', created_at) as date) as quarter, "
                        f"coalesce(eligibility_criterion, '{star.MISSING}') as color, avg(num_tags) as mid "
                        f"from ({star.DATASETS.rows}) where num_tags is not null group by all")
    merged = tags.merge(facts, on=["quarter", "color"], suffixes=("", "_expected"))
    assert len(merged) == len(tags) == len(facts) and (merged["mid"] - merged["mid_expected"]).abs().max() < 1e-9
    assert (tags["low"] <= tags["high"]).all()
    monkeypatch.setattr(data, "MIN_PER_QUARTER", 1000)
    assert data.star_quarter_stats(star.DATASETS, {}, "created_at", "num_tags").empty


def _chart_rows(data, star) -> int:
    """El màxim de files que rep un gràfic temporal, per a totes les dates i mesures de les dues estrelles."""
    largest = 0
    for s in (star.VERSIONS, star.DATASETS):
        for date in s.dates:
            largest = max(largest, len(data.star_by_quarter(s, {}, date)))
            for m in s.measures:
                largest = max(largest, len(data.star_quarter_stats(s, {}, date, m.key)))
    return largest


def test_no_chart_gets_more_than_200_rows(data, star):
    """Els gràfics temporals dibuixen un punt per trimestre i color, i no un per fila (T-67)."""
    assert 0 < _chart_rows(data, star) <= 200


@pytest.mark.skipif(not os.path.exists(os.path.join(bw.REPO_ROOT, "web", "data", "hf_star_schema.duckdb")),
                    reason="no hi ha el magatzem publicat")
def test_no_chart_of_the_published_warehouse_gets_more_than_200_rows(ui, monkeypatch):
    """El mateix amb el magatzem publicat a la web, que té desenes de milers de files."""
    monkeypatch.setenv("WAREHOUSE_PATH", os.path.join(bw.REPO_ROOT, "web", "data", "hf_star_schema.duckdb"))
    import data
    import star
    assert 0 < _chart_rows(data, star) <= 200


def test_a_version_counts_in_each_of_its_codes(data, star):
    groups = data.star_groups(star.VERSIONS, {}, "codes")
    coded = groups[groups["value"] != star.MISSING]

    assert len(coded) == coded["n_rows_in_group"].sum() == 7
    # les 4 versions sense cap codi (primeres versions i la massa gran) són un grup més; va de més a menys files
    assert groups["n_rows_in_group"].is_monotonic_decreasing
    assert groups.set_index("value")["n_rows_in_group"][star.MISSING] == 4


def test_the_groups_are_ordered_and_cut_by_the_measure_shown(data, star, monkeypatch):
    monkeypatch.setattr(data, "MAX_GROUPS", 2)
    s = star.DATASETS
    by_tags = data.star_groups(s, {}, "codes", "num_tags")
    everything = data._query(f"select unnest(case when len(coalesce(codes, [])) = 0 then [null] else codes end) as code, "
                             f"num_tags from ({s.rows})").groupby("code", dropna=False)["num_tags"].sum()
    assert by_tags["num_tags"].tolist() == everything.nlargest(2).tolist()
    assert by_tags.attrs == {"groups": len(everything), "zero": int((everything == 0).sum()), "empty": 0}


def test_the_groups_do_not_use_window_functions(data, star, monkeypatch):
    """Al navegador, una finestra sobre tots els propietaris aturava la pàgina mig minut (T-75)."""
    asked = []
    query = data._query
    monkeypatch.setattr(data, "_query", lambda sql, params=None: asked.append(sql) or query(sql, params))
    data.star_groups(star.DATASETS, {}, "owner", "num_tags")
    assert asked and not any(" over (" in sql for sql in asked)


def test_the_owners_with_most_git_tags_come_first(ui, monkeypatch):
    """Amb les dades publicades: `risaleinur` té un sol dataset, i ordenant per nombre de datasets no hi sortia."""
    monkeypatch.setenv("WAREHOUSE_PATH", os.path.join(bw.REPO_ROOT, "web", "data", "hf_star_schema.duckdb"))
    import data
    import star
    groups = data.star_groups(star.DATASETS, {}, "owner", "num_tags")
    assert list(zip(groups["value"], groups["num_tags"]))[:3] == [
        ("stefanocarrera", 80), ("risaleinur", 79), ("ankile", 62)]
    assert groups.attrs["groups"] > len(groups) and groups.attrs["zero"] > 0


def test_picking_every_value_of_an_attribute_gives_the_total(data, star):
    """Les files sense valor (el membre Unknown) també es poden triar: cap total no es perd pel camí."""
    for s in (star.VERSIONS, star.DATASETS):
        total = data.star_count(s, {})
        for key, attribute in s.attributes.items():
            if attribute.kind == "choice":
                assert data.star_count(s, {key: tuple(data.star_options(s, key))}) == total, key
    criteria = data.star_options(star.DATASETS, "eligibility_criterion")
    assert criteria == ["A", "B", star.MISSING]  # els que no són elegibles no en tenen
    assert star.DATASETS.attributes["eligibility_criterion"].text(criteria[-1]) == "Not applicable (not eligible)"


def test_a_child_attribute_only_offers_the_values_under_its_parent(data, star):
    quarters = data.star_options(star.DATASETS, "created_quarter", {"created_year": (2024,)})
    assert quarters == [4]  # org/... creat el 2024 T4: no surten els trimestres dels altres anys
    assert data.star_options(star.DATASETS, "created_quarter") == [1, 2, 4]
    criteria = data.star_options(star.DATASETS, "eligibility_criterion", {"eligibility": ("NoElegible",)})
    assert criteria == [star.MISSING]
    level_2 = data.star_options(star.VERSIONS, "level_2", {"level_1": ("C200 Columns Set",)})
    assert level_2 and all(value.startswith("C2") for value in level_2)
    assert data.star_options(star.VERSIONS, "codes", {"dimensions": ("Schema",)}) == [
        v for v in data.star_options(star.VERSIONS, "codes") if v[1] in "23"]


def test_a_dataset_counts_in_the_differences_of_any_of_its_versions(data, star):
    """El filtre de diferències de Datasets: tants datasets com en té `mart_version_codes`, i la resta, `None`."""
    for code in ("C221", "C421"):
        found = data._query("select count(distinct dataset_key) as n from mart_version_codes where code = ?", [code])
        assert found["n"].iloc[0] >= 1
        value = next(v for v in data.star_options(star.DATASETS, "codes") if v.startswith(code))
        assert data.star_count(star.DATASETS, {"codes": (value,)}) == found["n"].iloc[0]
    without = data.star_count(star.DATASETS, {"dimensions": (star.MISSING,)})
    assert without + data._query("select count(distinct dataset_key) as n from mart_version_codes")["n"].iloc[0] == 12
    assert all(v.startswith("C2") for v in data.star_options(
        star.DATASETS, "level_2", {"level_1": ("C200 Columns Set",)}))


def test_a_dataset_counts_in_each_of_its_licenses(data, star):
    assert star.DATASETS.attributes["license"].kind == "list"
    assert all("," not in value for value in data.star_options(star.DATASETS, "license"))
    assert data.star_conditions(star.DATASETS, {"license": ("mit",)}) == ("list_has_any(license, [?])", ["mit"])


def test_every_k_means_bin_says_its_range(data, star):
    ranges = data.bin_ranges()
    assert set(ranges) == set(star.BIN_SOURCES)
    for bin_, found in ranges.items():
        lows = sorted(found.values())
        assert all(low <= high for low, high in lows), bin_
        assert all(a[1] < b[0] for a, b in zip(lows, lows[1:])), bin_  # no es trepitgen


def test_every_measure_says_what_it_is(star):
    assert all(m.help for s in (star.VERSIONS, star.DATASETS) for m in s.measures)


def test_versions_with_changes_are_as_many_as_comparisons_with_changes(app, shell):
    """L'enllaç "See versions with differences" de la pàgina d'inici dona el mateix nombre que la targeta."""
    app.run()
    (cards,) = _components(app)["hf_cards"]
    expected = next(card["value"] for card in cards["cards"] if card["target"] == "Versions:changed")

    _page(app, "app_pages/versions.py", **shell.PRESETS["changed"])

    assert _metrics(app)["Versions"] == expected


def test_every_hour_gives_every_version_with_a_known_hour(app, data, star):
    hours = data.star_options(star.VERSIONS, "commit_hour")
    _page(app, "app_pages/versions.py", filter_versions_commit_hour=hours)

    assert _metrics(app)["Versions"] == "7"


def test_filter_values_are_always_parameters(data, star):
    where, params = data.star_conditions(star.VERSIONS, {
        "owner": "100%_!", "version_kind": ("tag", "commit"), "dimensions": ("Instances",)})

    assert where == ("owner ilike ? escape '!' and list_has_any(dimensions, [?]) "
                     "and version_kind in (?, ?)")
    assert params == ["%100!%!_!!%", "Instances", "tag", "commit"]
    assert data.star_conditions(star.VERSIONS, {}) == ("true", [])


def _interface_texts():
    """Els textos del codi de la interfície (sense els docstrings) i de la pàgina de càrrega: `(fitxer, text)`."""
    import ast
    import glob

    for path in glob.glob(os.path.join(UI, "**", "*.py"), recursive=True):
        tree = ast.parse(open(path, encoding="utf-8").read())
        docs = {id(node.body[0].value) for node in ast.walk(tree)
                if isinstance(node, (ast.Module, ast.FunctionDef, ast.ClassDef)) and ast.get_docstring(node)}
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docs:
                yield os.path.basename(path), node.value
    yield "index.html", open(os.path.join(bw.REPO_ROOT, "web", "index.html"), encoding="utf-8").read()


def test_the_interface_does_not_use_internal_names():
    """Ni les fases, ni els criteris A i B, ni qui va fer cada execució: noms nostres, que qui la llegeix no coneix."""
    import re

    found = [(name, text) for name, text in _interface_texts()
             if re.search(r"Phase \d|Criterion|\bJoan\b|[Ww]ith changes|[Nn]o changes", text)]
    assert not found


def test_the_kind_of_version_has_the_same_values_on_both_pages(star):
    datasets, versions = star.DATASETS.attributes["eligibility_criterion"], star.VERSIONS.attributes["version_kind"]
    assert datasets.label == versions.label == "Kind of version"
    assert list(datasets.labels.values()) == list(versions.labels.values()) == ["Tag", "Commit session"]
    assert "eligibility_criterion" not in star.VERSIONS.attributes


def test_quarters_without_rows_are_shown_as_zero(data, star):
    quarters = data.star_by_quarter(star.DATASETS, {"owner": "org", "eligibility": ("Si",)}, "created_at")

    assert quarters.values.tolist() == [["2024 Q4", 1], ["2025 Q1", 1], ["2025 Q2", 1]]
    ends = data.star_by_quarter(star.DATASETS, {"license": ("mit",), "eligibility_criterion": ("A",)}, "created_at")
    assert ends.values.tolist() == [["2024 Q4", 1]]


# ---------------------------------------------------------------------------
# Explorer
# ---------------------------------------------------------------------------

def test_the_search_filters_sorts_and_pages_in_the_warehouse(data):
    found = data.search_datasets("ORG/", only_eligible=False, sort="Name", page=2, page_size=5)
    assert (found.total, len(found.rows)) == (12, 5)
    assert found.rows["dataset_id"].is_monotonic_increasing

    assert data.search_datasets().rows["dataset_id"].tolist() == ["org/tags-a", "org/sessions-b", "org/tags-c"]
    assert data.search_datasets("%").total == 0  # el text es busca tal qual


def test_explorer_lists_one_page_of_the_matching_datasets(app):
    _page(app, "app_pages/explorer.py", explorer_text="tags")

    assert app.dataframe[0].value["dataset_id"].tolist() == ["org/tags-a", "org/tags-c"]
    assert app.caption[0].value.startswith("2 datasets")


def test_explorer_shows_everything_about_the_dataset_of_the_address(app):
    app.query_params["dataset"] = "org/tags-a"
    _page(app, "app_pages/explorer.py")

    _, versions, comparisons, changes = (element.value for element in app.dataframe)
    assert versions["differences"].tolist() == ["Oldest version kept", "C221+C421", "C222+C223+C510"]
    assert versions["version_kind"].tolist() == ["Tag"] * 3
    assert versions["n_rows"].tolist() == [100, 120, 120]
    assert versions["commit_url"].str.startswith("https://huggingface.co/datasets/org/tags-a/commit/").all()
    assert comparisons["status_label"].tolist() == ["Compared", "Compared"]
    assert changes["code"].tolist() == ["C221", "C421", "C222", "C223", "C510"]
    assert _metrics(app)["Differences"] == "5"


def test_explorer_says_why_a_comparison_was_not_made(app):
    app.query_params["dataset"] = "org/tags-c"
    _page(app, "app_pages/explorer.py")

    assert app.dataframe[2].value["status_label"].tolist() == ["Too large to compare"]


def test_explorer_handles_datasets_without_versions_or_out_of_the_sample(app):
    app.query_params["dataset"] = "org/images"
    _page(app, "app_pages/explorer.py")
    assert "no versions" in app.info[0].value

    app.query_params["dataset"] = "org/unknown"
    _page(app, "app_pages/explorer.py")
    assert "not in the sample" in app.warning[0].value


def test_explorer_says_why_a_dataset_is_not_eligible(app):
    app.query_params["dataset"] = "org/same-data"
    _page(app, "app_pages/explorer.py")

    assert any("Why: tabular data never changes" in element.value for element in app.markdown)
    assert _metrics(app)["Commits"] == "7"


def test_the_datasets_can_be_filtered_by_why_they_are_not_eligible(app):
    _page(app, "app_pages/datasets.py", filter_datasets_exclusion_reason=["one_session", "too_many_commits"])

    assert _metrics(app)["Datasets"] == "3"  # org/one-commit, org/same-day i org/bot-updates


def test_every_exclusion_reason_of_the_warehouse_has_a_label():
    """Els valors de `dim_dataset.exclusion_reason` tenen una etiqueta a la interfície."""
    import yaml

    from star import EXCLUSION

    with open(os.path.join(bw.REPO_ROOT, "warehouse", "models", "marts", "core", "_core.yml"), encoding="utf-8") as f:
        models = {m["name"]: m for m in yaml.safe_load(f)["models"]}
    reason = next(c for c in models["dim_dataset"]["columns"] if c["name"] == "exclusion_reason")
    accepted = next(t["accepted_values"]["arguments"]["values"] for t in reason["data_tests"]
                    if isinstance(t, dict) and "accepted_values" in t)
    assert set(accepted) | {"unknown"} == set(EXCLUSION)  # `unknown`: el membre Unknown de dim_eligibility


def test_every_comparison_status_of_the_warehouse_has_a_label(data):
    """Els estats de `stg_comparison_status` (també `mixed_columns`, T-44) tenen una etiqueta a la interfície."""
    import yaml

    with open(os.path.join(bw.REPO_ROOT, "warehouse", "models", "staging", "_staging.yml"), encoding="utf-8") as f:
        models = {m["name"]: m for m in yaml.safe_load(f)["models"]}
    status = next(c for c in models["stg_comparison_status"]["columns"] if c["name"] == "status")
    accepted = next(t["accepted_values"]["arguments"]["values"] for t in status["data_tests"]
                    if isinstance(t, dict) and "accepted_values" in t)
    assert set(accepted) == set(data.COMPARISON_STATUSES)


# ---------------------------------------------------------------------------
# Format, colors i dades dels components, sense navegador
# ---------------------------------------------------------------------------

def test_numbers_are_written_in_english(ui):
    import fmt

    assert fmt.num(1868) == "1,868" and fmt.pct(0.0042) == "0.42%"
    assert fmt.size(5.8 * 1024**3) == "5.8 GB" and fmt.size(12) == "12 B"
    assert fmt.compact(9_999) == "9,999" and fmt.compact(1_250_000) == "1.2M" and fmt.compact(7.5) == "7.5"
    assert fmt.measure(None, "count") == fmt.measure(float("nan"), "size") == "–"
    assert fmt.measure(2.25, "days") == "2.2 days"


def test_every_dimension_of_the_taxonomy_has_its_own_color(ui):
    import pandas as pd

    import palette

    seed = pd.read_csv(os.path.join(bw.REPO_ROOT, "warehouse", "seeds", "taxonomy.csv"))
    for theme in (palette.LIGHT, palette.DARK):
        names, colors = palette.dimension_scale(theme)
        assert set(names) == set(seed["dimension"])
        assert len(names) == len(colors) == len(set(colors))


def test_no_page_contains_sql():
    folder = os.path.join(UI, "app_pages")
    for name in os.listdir(folder):
        if name.endswith(".py"):
            source = open(os.path.join(folder, name), encoding="utf-8").read()
            assert "select " not in source and "duckdb" not in source, name


def test_every_page_of_the_navigation_exists_once(shell):
    titles = [entry["title"] for entry in shell.PAGES]
    assert len(titles) == len(set(titles))
    for entry in shell.PAGES:
        assert os.path.exists(os.path.join(UI, entry["path"])), entry["path"]
    with pytest.raises(KeyError):
        shell.page("Missing")


def test_nav_data_marks_the_open_page(shell):
    data = shell.nav_data(shell.PAGES, "Versions", "13 runs")

    assert data["active"] == "Versions"
    assert {page["id"] for page in data["pages"]} == {entry["title"] for entry in shell.PAGES}


def test_every_level_1_category_has_a_catalan_name_for_the_figures(ui):
    import pandas as pd

    import palette

    seed = pd.read_csv(os.path.join(bw.REPO_ROOT, "warehouse", "seeds", "taxonomy.csv"))
    assert set(palette.LEVEL_1) == set(seed["level_1_code"])


def test_every_card_opens_an_existing_page(shell):
    from fmt import num, pct

    figures = {"sampled": 23648, "classified": 22000, "eligible": 44, "eligible_share": 0.002, "eligible_low": 0.0015,
               "eligible_high": 0.0026, "versions": 118, "units": 75, "compared": 0, "changed": 0}

    cards = shell.figure_cards_data(figures, num, pct)

    assert [card["value"] for card in cards] == ["23,648", "44", "118", "0"]
    assert "0.20% of the 22,000 datasets that could be read" in cards[1]["hint"]  # no de tots els de la mostra
    assert cards[-1]["hint"] == "No comparison yet"
    assert all(shell.page(card["target"].partition(":")[0]) for card in cards)
    assert {card["target"].partition(":")[2] for card in cards} - {""} <= set(shell.PRESETS)


def test_compiled_tailwind_has_every_class_the_components_use():
    """Si es canvia una classe a ui/components/*.js sense tornar a compilar (ui/styles), aquest test falla."""
    import glob
    import re

    css = open(os.path.join(UI, "static", "tailwind.css"), encoding="utf-8").read()
    missing = set()
    for path in glob.glob(os.path.join(UI, "components", "*.js")):
        source = open(path, encoding="utf-8").read()
        for classes in re.findall(r'className\s*=\s*(?:[^"]*\?\s*)?"([^"]+)"', source) + re.findall(r'^\s*: "([^"]+)"', source, re.M):
            for name in classes.split():
                selector = "." + re.sub(r"([:.\[\]/%])", r"\\\1", name)
                if selector not in css:
                    missing.add(name)
    assert not missing, f"classes sense compilar (cal npm run build a ui/styles): {sorted(missing)}"
