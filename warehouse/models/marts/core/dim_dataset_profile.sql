-- Dimensió brossa (junk) del perfil d'un dataset a l'estrella dels datasets: una fila
-- per combinació dels intervals k-means (`int_dataset_bins`) que surt a la mostra.
-- Les descàrregues tenen interval a tota la mostra; la resta, només als elegibles (els
-- que tenen versions): als altres hi són buits. Un dataset sense cap interval va al
-- membre `Unknown`.

with combinations as (
    select distinct
        downloads_bin,
        initial_size_bin,
        final_size_bin,
        initial_rows_bin,
        final_rows_bin,
        initial_columns_bin,
        final_columns_bin,
        n_versions_bin,
        n_tabular_commits_bin
    from {{ ref('int_dataset_bins') }}
),

members as (
    select
        {{ dimension_key(['downloads_bin', 'initial_size_bin', 'final_size_bin', 'initial_rows_bin',
                          'final_rows_bin', 'initial_columns_bin', 'final_columns_bin', 'n_versions_bin',
                          'n_tabular_commits_bin']) }} as dataset_profile_key,
        downloads_bin,
        initial_size_bin,
        final_size_bin,
        initial_rows_bin,
        final_rows_bin,
        initial_columns_bin,
        final_columns_bin,
        n_versions_bin,
        n_tabular_commits_bin
    from combinations
    where coalesce(downloads_bin, initial_size_bin, final_size_bin, initial_rows_bin, final_rows_bin,
                   initial_columns_bin, final_columns_bin, n_versions_bin, n_tabular_commits_bin) is not null
    union all
    select {{ unknown_key() }}, null, null, null, null, null, null, null, null, null
)

select
    dataset_profile_key,
    downloads_bin,
    initial_size_bin,
    final_size_bin,
    initial_rows_bin,
    final_rows_bin,
    initial_columns_bin,
    final_columns_bin,
    n_versions_bin,
    n_tabular_commits_bin
from members
