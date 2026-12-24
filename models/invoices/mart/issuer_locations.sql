{# 法人番号の順に並べた、issuers の市区町村を引くための索引 #}

select legal_entity_number, local_government_code
from {{ ref('issuers') }}
where legal_entity_number is not null
order by legal_entity_number
