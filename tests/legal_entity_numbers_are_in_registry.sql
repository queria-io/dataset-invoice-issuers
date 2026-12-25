-- 法人番号 (legal_entity_number) が、国税庁の法人番号の台帳にある。
--
-- 台帳は houjin_bangou の legal_entity_numbers (閉鎖した法人を含む)。台帳に無い番号を返す。
--
-- 国外の事業者などの番号には、国税庁が公表する法人番号のデータに無いものがあるので、
-- 0 行にはならない。2026-11-30 時点の全件データでは 2,584,516 件のうち 1,713 件。
-- 無い番号があれば件数を警告として残し、2,600 件 (全体の約 0.1%) を超えたらビルドを止める。
-- 件数が急に増えるのは、番号の読み方か台帳の取得が壊れたときである。
{{ config(severity='error', warn_if='!= 0', error_if='> 2600') }}

select i.registration_number, i.legal_entity_number, i.name, i.country
from {{ ref('issuers') }} as i
left join houjin_bangou.legal_entities.legal_entity_numbers as r
    on i.legal_entity_number = r.legal_entity_number
where i.legal_entity_number is not null
  and r.legal_entity_number is null
