{# 取り込んだ最後の差分の作成日。差分が無い場合は全件データの基準日 #}

select content::date as file_date from read_text('data/invoice/as_of.txt')
