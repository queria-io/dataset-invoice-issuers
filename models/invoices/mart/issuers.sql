{# 最新情報の行だけを残し、1 行を 1 登録番号にする。市区町村ごとに続けて置く (法人番号からは issuer_locations で市区町村を引く) #}

select s.* exclude (is_latest, source_path), f.sha256 as source_sha256
from {{ ref('stg_issuers') }} as s
left join {{ ref('stg_source_file') }} as f on list_contains(f.paths, s.source_path)
where s.is_latest
order by s.local_government_code, s.legal_entity_number
