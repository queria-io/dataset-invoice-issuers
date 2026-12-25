-- 法人番号 (legal_entity_number) が、国税庁の法人番号の台帳にある。
--
-- 台帳は houjin_bangou の現在の法人の表と変更履歴の表を合わせて見る。閉鎖した法人は
-- 変更履歴の表にある。台帳に無い番号を返す。
--
-- 国外の事業者などの番号には、国税庁が公表する法人番号のデータに無いものがあるので、
-- 0 行にはならない。無い番号があってもビルドは止めず、件数を警告として残す。
-- 2026-11-30 時点の全件データでは 1,705 件。
{{ config(severity='warn') }}

with registry as (
    select legal_entity_number from houjin_bangou.legal_entities.legal_entity_numbers
    union
    select legal_entity_number from houjin_bangou.legal_entities.legal_entity_number_changes
)

select i.registration_number, i.legal_entity_number, i.name, i.country
from {{ ref('issuers') }} as i
left join registry as r on i.legal_entity_number = r.legal_entity_number
where i.legal_entity_number is not null
  and r.legal_entity_number is null
