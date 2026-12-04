# WordPress本体・DB・実HTTPによる下書き連携検証

2026-12-01。V2限定。本番main・実サイト・実際のAPIキー/料金設定は変更していない。
WordPressの関数を置き換える従来のPHP67ケースに加え、WordPress本体とDBを使う検証を追加した。
PONTEプラグインの配備候補は0.4.4のまま。実サイトの配備を確認したものではない。

## 実行した範囲

- WordPress 6.9.12の公式アーカイブを取得。公式SHA-1と照合し、再現用にSHA-256も固定。
- 手元の新しい検証場所へ、WordPress本体・SQLite Integration 3.1.3・0.4.4候補を設置。
  SQLiteは検証用のみ。実サイトのDBを変更・移行していない。
- PHP8.4.28でWordPress本体のREST処理・権限・保存・読み戻し・サニタイズを実行。
  **23項目合格**。主な内容は次の通り。
  - 専用投稿者の実際のcapabilitiesと確認ゲート。
  - 引用符やバックスラッシュを含む本文の保存とraw読み戻し。
  - 承認した題名/本文/要約を変更して公開/予約公開/非公開を要求した場合の下書き化。
  - 最終本文の再承認。RESTからの承認注入の拒否。旧承認の照合値欠落時の停止。
  - 投稿キー再送、pendingキー、投稿者不一致、メタ情報書込み失敗。
- PHPのHTTPサーバーを127.0.0.1にだけ起動し、アプリの実際の`DraftClient`を接続。
  - テスト原稿5件を順番に下書き保存し、各件を読み戻して確認。
  - 各件の再実行はGETだけで確認し、新しいPOSTを行わない。
  - 人による本文編集後も、元の原稿で上書きしない。
  - WordPressが保存した後に応答を意図的に失わせ、ID不明時の自動再送停止を確認。
  - 実際のWordPressがscript要素を除いた場合、本文差異を検出して保存確認を停止。
  - HTTP検証は正常5件に障害確認2件を加えた7件の下書きPOST。
    **実記事の追加生成5件を行ったという意味ではない**。生成API呼出しは0回。
- Python回帰テストは1,010件合格。
- GitHub CIには、使い捨てMySQL8.0＋Ubuntu24.04/PHP環境で同じ本体/HTTP検証を行うジョブを追加。
  実行結果は該当コミットのActionsログと`wordpress-core-http-verification`成果物で確認する。

## 検証環境だけに限定する仕組み

準備コマンドは新しい場所だけを作成し、既存フォルダーを上書きしない。
DB名・接続先・テーブル接頭辞は検証用に固定。既存のインストール済みサイトにはセットアップしない。
PHPスクリプトは明示的な環境フラグと、検証用マーカー・設定ファイルのハッシュを
**wp-config.phpの読込み前**に確認する。さらに読込み後もlocal環境・DB名・固定URLを確認。

生成する投稿者/パスワードは検証用だけで、認証情報は表示せず、CI成果物にも含めない。
メール・WordPressの外向きHTTP・自動更新・cronを止める。データベースやサイト一式は公開しない。
HTTP検証は起動したローカルサーバーを最後に終了し、認証情報・DBは使い捨て作業場所にだけ残す。
CIの環境はジョブ終了時に破棄される。

テスト専用アダプターで、固定のテスト用HTTPS名をloopback HTTPへ変換する。
アプリ本体のHTTPS・公開ホスト・リダイレクト検査は緩めていない。

## 未完了の確認

実サイトの配備版・専用投稿者・TLS・セキュリティ設定・テーマ/他プラグイン・編集画面での操作は未確認。
本体を使う検証でも、実サイト固有の状態、並列要求、長期運用、別runnerへの確認記録復旧を
実証したことにはしない。人による承認画面の操作・医学/価格/口コミの最終確認も残る。

この作業環境にはGemini/検索APIのキーや実サイトの認証情報がなく、料金設定の確認は未完了。
以前のWorkspace Standardの画像を、別のGemini APIプロジェクトの無料枠確認として流用しない。
追加の実生成は、実際のAPIプロジェクトの無料設定を確認してから進める。

## 再現用コマンド（新しい使い捨て場所のみ）

```sh
python wordpress/tests/prepare_core_fixture.py --work-dir /new/ponte-test --database sqlite
PONTE_WP_FIXTURE=1 php wordpress/tests/core_integration.php /new/ponte-test/wordpress
PONTE_WP_FIXTURE=1 python wordpress/tests/http_integration.py --root /new/ponte-test/wordpress
```

SQLiteの場合はPHPのPDO/SQLite拡張が必要。MySQLの場合はCI定義の専用サービスを使用する。
実サイトのフォルダーや実データベースを指定する手順ではない。

参照した公式配布・仕様:
- https://wordpress.org/documentation/wordpress-version/version-6-9-12/
- https://wordpress.org/plugins/sqlite-database-integration/
- https://developer.wordpress.org/reference/functions/wp_is_application_passwords_supported/
