-- Els intervals k-means són ordenats: tots els valors d'un interval són més
-- petits o iguals que els de l'interval següent. La primera i l'última versió
-- comparteixen els límits (T-78): s'hi miren juntes. Retorna les mesures on dos
-- intervals es trepitgen.

with binned as (
    select 'downloads' as measure, measures.downloads as value, bins.downloads_bin as bin
    from {{ ref('int_dataset_measures') }} as measures
    inner join {{ ref('int_dataset_bins') }} as bins on bins.dataset_id = measures.dataset_id
    union all
    select 'size', measures.initial_size_bytes, bins.initial_size_bin
    from {{ ref('int_dataset_measures') }} as measures
    inner join {{ ref('int_dataset_bins') }} as bins on bins.dataset_id = measures.dataset_id
    union all
    select 'n_versions', measures.n_versions, bins.n_versions_bin
    from {{ ref('int_dataset_measures') }} as measures
    inner join {{ ref('int_dataset_bins') }} as bins on bins.dataset_id = measures.dataset_id
    union all
    select 'size', measures.final_size_bytes, bins.final_size_bin
    from {{ ref('int_dataset_measures') }} as measures
    inner join {{ ref('int_dataset_bins') }} as bins on bins.dataset_id = measures.dataset_id
    union all
    select 'rows', measures.initial_n_rows, bins.initial_rows_bin
    from {{ ref('int_dataset_measures') }} as measures
    inner join {{ ref('int_dataset_bins') }} as bins on bins.dataset_id = measures.dataset_id
    union all
    select 'rows', measures.final_n_rows, bins.final_rows_bin
    from {{ ref('int_dataset_measures') }} as measures
    inner join {{ ref('int_dataset_bins') }} as bins on bins.dataset_id = measures.dataset_id
    union all
    select 'columns', measures.initial_n_columns, bins.initial_columns_bin
    from {{ ref('int_dataset_measures') }} as measures
    inner join {{ ref('int_dataset_bins') }} as bins on bins.dataset_id = measures.dataset_id
    union all
    select 'columns', measures.final_n_columns, bins.final_columns_bin
    from {{ ref('int_dataset_measures') }} as measures
    inner join {{ ref('int_dataset_bins') }} as bins on bins.dataset_id = measures.dataset_id
),

ranges as (
    select
        measure,
        case bin when 'Few' then 1 when 'Low' then 1 when 'Medium' then 2 else 3 end as bin_rank,
        min(value) as low,
        max(value) as high
    from binned
    where bin is not null
    group by measure, bin
)

select a.measure, a.bin_rank, a.high, b.bin_rank as next_rank, b.low as next_low
from ranges as a
inner join ranges as b
    on b.measure = a.measure and b.bin_rank > a.bin_rank
where a.high > b.low
