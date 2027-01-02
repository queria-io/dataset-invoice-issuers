-- 月次と差分の全行を同じ日で判定し、法人と特定できない行から法人番号を作らない。
select registration_number
from {{ ref('issuers') }}
where file_date <> (select file_date from {{ ref('raw_reference_date') }})
   or (entity_type <> 'corporation' and legal_entity_number is not null)
   or (process = '03' and expire_date is null)
   or (process = '04' and disposal_date is null)
