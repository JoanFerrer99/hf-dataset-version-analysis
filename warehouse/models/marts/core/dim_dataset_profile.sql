-- Dimensió brossa (junk) del perfil d'un dataset a l'estrella dels datasets: una fila
-- per combinació dels intervals k-means (`int_dataset_bands`) que surt a la mostra.
-- Les descàrregues tenen interval a tota la mostra; la resta, només als elegibles (els
-- que tenen versions): als altres hi són buits. Un dataset sense cap interval va al
-- membre `Unknown`.

with combinations as (
    select distinct
        downloads_band,
        initial_size_band,
        initial_rows_band,
        initial_columns_band,
        n_versions_band,
        n_tabular_commits_band
    from {{ ref('int_dataset_bands') }}
),

members as (
    select
        {{ dimension_key(['downloads_band', 'initial_size_band', 'initial_rows_band', 'initial_columns_band',
                          'n_versions_band', 'n_tabular_commits_band']) }} as dataset_profile_key,
        downloads_band,
        initial_size_band,
        initial_rows_band,
        initial_columns_band,
        n_versions_band,
        n_tabular_commits_band
    from combinations
    where coalesce(downloads_band, initial_size_band, initial_rows_band, initial_columns_band, n_versions_band,
                   n_tabular_commits_band) is not null
    union all
    select {{ unknown_key() }}, null, null, null, null, null, null
)

select
    dataset_profile_key,
    downloads_band,
    initial_size_band,
    initial_rows_band,
    initial_columns_band,
    n_versions_band,
    n_tabular_commits_band
from members
