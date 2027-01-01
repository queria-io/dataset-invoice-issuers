{# 月次全件に、その後の登録番号ごとの最終差分を反映する。
   削除 (99) は全件から除外するためにだけ使う。 #}

with changed as (
    select registration_number as replaced_number
    from {{ ref('raw_issuers') }}
    where contains(parse_filename(filename), '_diff_')
), typed as (
    select
        registration_number,
        left(parse_filename(filename), 1) as file_kind,
        (select file_date from {{ ref('raw_reference_date') }}) as file_date,
        process,
        country,
        cast(nullif(registration_date, '') as date) as registration_date,
        cast(nullif(update_date, '') as date) as update_date,
        cast(nullif(disposal_date, '') as date) as disposal_date,
        cast(nullif(expire_date, '') as date) as expire_date,
        name,
        nullif(kana, '') as name_kana,
        -- 法人は本店の所在地 (項番 18〜20)、人格のない社団等は公表を申し出た所在地 (項番 21〜23)
        coalesce(nullif(address, ''), nullif(address_request, '')) as address,
        coalesce(nullif(address_prefecture_code, ''), nullif(address_request_prefecture_code, '')) as prefecture_code,
        coalesce(nullif(address_city_code, ''), nullif(address_request_city_code, '')) as city_code,
        nullif(address_inside, '') as domestic_office_address,
        nullif(address_inside_prefecture_code, '') || nullif(address_inside_city_code, '') as domestic_office_city_code,
        filename as source_path
    from {{ ref('raw_issuers') }}
    left join changed on registration_number = replaced_number
    where latest = '1' and process <> '99'
      and (replaced_number is null or contains(parse_filename(filename), '_diff_'))
)

select
    registration_number,
    -- 法人の登録番号は T + 法人番号。人格のない社団等は法人番号を持たないこともあり、区別できないので入れない。
    -- 13 桁の 2〜5 桁目が 8000 の番号は、法人番号を持たない事業者 (地方公共団体の特別会計など) に
    -- 登録のために付く番号で、法人番号ではないので入れない
    case
        when file_kind = 'h' and substr(registration_number, 3, 4) <> '8000' then substr(registration_number, 2)
    end as legal_entity_number,
    case file_kind when 'h' then 'corporation' when 'j' then 'association' else 'unclassified' end as entity_type,
    country,
    process,
    registration_date,
    update_date,
    disposal_date,
    expire_date,
    registration_date <= file_date
        and (disposal_date is null or disposal_date > file_date)
        and (expire_date is null or expire_date > file_date) as is_registered,
    name,
    name_kana,
    address,
    prefecture_code,
    city_code,
    {{ local_government_code('prefecture_code || city_code') }} as local_government_code,
    domestic_office_address,
    {{ local_government_code('domestic_office_city_code') }} as domestic_office_local_government_code,
    file_date,
    source_path
from typed
