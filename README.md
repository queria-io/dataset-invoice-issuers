# 適格請求書発行事業者

国税庁の[適格請求書発行事業者公表サイト](https://www.invoice-kohyo.nta.go.jp/)が公開する全件・差分データのうち、法人と人格のない社団等を SQL で検索できるテーブルにしたデータセットです。登録番号・名称・所在地と、登録・失効・取消の年月日を収録し、平日に更新を確認します。

## 出典と利用条件

[全件データのダウンロード](https://www.invoice-kohyo.nta.go.jp/download/zenken)と[差分データのダウンロード](https://www.invoice-kohyo.nta.go.jp/download/sabun)（国税庁）から CSV を取得して加工しています。列の定義は国税庁の[リソース定義書](https://www.invoice-kohyo.nta.go.jp/files/k-resource-dl.pdf)に従います。

- 公表サイトのコンテンツは[公共データ利用規約（第1.0版）](https://www.digital.go.jp/resources/open_data/public_data_license_v1.0)に準拠した利用条件で提供されています（[利用規約](https://www.invoice-kohyo.nta.go.jp/terms-of-use.html)）
- 使うときは「国税庁適格請求書発行事業者公表サイト（国税庁）（https://www.invoice-kohyo.nta.go.jp/download/zenken、https://www.invoice-kohyo.nta.go.jp/download/sabun）を加工して作成」のように、出典と加工したことを明記してください
- 取引先の登録が有効かどうかの最終確認は、公表サイトで行ってください

## テーブル

| テーブル | 内容 |
| --- | --- |
| `invoices.issuers` | 1 行が 1 登録番号。法人と人格のない社団等。失効・取消になった事業者も含みます |
| `invoices.issuer_locations` | 法人番号の順に並べた、法人番号と所在地のコードの索引。`issuers` は所在地のコードの順に並んでいます |

- 法人の登録番号は「T + 法人番号」です。`legal_entity_number` で法人番号のデータセットと結合できます
- 地方公共団体の特別会計など、法人番号を持たない事業者の登録番号は「T + 登録のために付く 13 桁」です。この 13 桁は 2〜5 桁目が 8000 で、法人番号ではないので `legal_entity_number` は NULL です
- 人格のない社団等は法人番号を持たないこともあり、登録番号から区別できないので `legal_entity_number` は NULL です
- 全件データではファイルごとに法人と社団等が分かれます。差分ではどちらも人格区分が 2 なので、全件データに無い事業者は法人専用の本店所在地、社団等専用の申出所在地の順に確認します。両方が空欄なら `entity_type` は `unclassified`、`legal_entity_number` は NULL です。次の全件データで区分を確認できます
- 個人事業者は含みません。個人の全件ファイルは取得しません。日次の差分 ZIP はメモリで読み、個人の行を直ちに破棄します
- `source_sha256` はその行の取得元の ZIP を示します。`invoices.source_files` で取得日時と原典の URL を確認できます

## 使い方

法人番号から登録番号と登録の状態を引く:

```sql
SELECT registration_number, name, is_registered, registration_date, expire_date
FROM invoice_issuers.invoices.issuers
WHERE legal_entity_number = '7000012050002';
```

都道府県別の登録中の法人数:

```sql
SELECT prefecture_code, count(*) AS issuers
FROM invoice_issuers.invoices.issuers
WHERE entity_type = 'corporation' AND is_registered
GROUP BY prefecture_code
ORDER BY prefecture_code;
```

## 収録範囲の注意

- `file_date` は反映した最後の差分の作成日です。差分がなければ全件データの基準日です。`is_registered` は全行についてその日の状態を表します。登録日から有効で、取消日や失効日を迎えると無効です。登録予定日などが基準日より後になることがあります
- 国税庁は原則として翌稼働日の朝 6 時以降に差分を公開します。取得できない稼働日があれば更新を止めます。最新の公開日と基準日は異なることがあります
- この表には最新の履歴だけが入ります。名称や所在地を変更した事業者は、変更前の値を持ちません
- 人格のない社団等の所在地は、公表を申し出た事業者だけに入ります

## ライセンス

このリポジトリのコードのライセンスは [MIT](LICENSE.md) です。データには適用されません。データの利用条件は、出典の説明を確認してください。

## 更新の確認

[月次の照合手順](CONTRIBUTING.md#月替わりの照合)では、前月の全件と日次差分から作った状態を、次の全件と同じ基準日で比較できます。登録番号の過不足、登録状態、登録日・更新日・取消日・失効日の違いを件数で返します。差分で未確定だった法人・社団等の区分が全件で判明した件数も別に確認できます。データの基準日と、取得・公開・API で確認できた時刻は別です。
