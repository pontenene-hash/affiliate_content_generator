# Geminiの短い応答1回による接続確認（2026-12-03）

ユーザーの画面で、Gemini-apikey / gen-lang-client-0934706935が無料枠であること、
既存キーの末尾と、GitHubのGEMINI_API_KEY更新時刻がnowになったことを確認。
無料プロジェクトのキーをGitHubへ再登録する案内に続くユーザー操作として扱う。
キー末尾の一致は補助確認であり、キー全文やCloud Billing APIを照合した証明ではない。

## 1回の接続確認

アプリ共通のprovider_client.gemini_clientを使用し、SDK自動再試行は1試行のみ。
モデルはgemini-3.5-flash-lite固定。短い固定入力に対するOKのみ、最大出力32トークン。
thinkingはminimal、候補数1。モデル一覧取得・代替モデル・検索ツール・キャッシュ・記事生成・WP接続は使わない。
通常の運用キー確認とは別に、この診断だけに無料キー確認を適用する。
全体の定期実行やPONTE_FREE_API_CONFIRMEDは有効化しない。

## 一度だけの実行条件

V2、親cfbfb3c、厳密なコミットメッセージPONTE_ONE_GEMINI_REPLY_20261203、初回attemptのみ。
通常push・main・PR・再実行ではGeminiを呼び出さない。
接続ステップにはGeminiキーだけを渡し、Brave/WordPress資格情報は渡さない。
先にオフライン回帰を通す。キー末尾が画面と異なる場合も接続前に停止する。

## オフライン検証と限界

追加20件で、キー/無料確認不足、末尾相違、HTTP400/401/403/404/429/500/503、
空/不正応答、使用トークン不明、クライアント作成失敗、試行・トークン上限を検証。
実接続の結果は非機密のJSONに残す。キー全文・応答本文・例外本文は残さない。
無料枠表示はユーザー画面と再登録操作に基づく。請求履歴は自動検証しない。
この小さな応答の成功は、長文5記事の品質・5件完遂・無料割当残量・実運用の完成を保証しない。

公式価格確認: https://ai.google.dev/gemini-api/docs/pricing#gemini-3.5-flash-lite
2026-12-03確認時点でStandardの入力/出力はFree Tierともに無料と記載。

## 実接続結果

2026-12-03、実行47111149652 / job144269978582で短い固定応答1回が成功。
Gemini 3.5 Flash-Liteを使用。キー末尾の補助確認と応答一致がともにtrue。
報告使用量は入力8・出力1・合計9トークン。記事生成・検索・WordPress通信は0回。
追加20件を含む1,181件と、同ソースのオフラインCI全5ジョブが合格。
詳細はvalidation_evidence/gemini_one_reply_20261203.json。
実行: https://github.com/pontenene-hash/affiliate_content_generator/actions/runs/47111149652
画面とキー再登録操作による無料枠対応確認とAPI応答確認を完了。請求履歴自体は取得していない。
mainマージ・定期実行開始・記事の実生成・本番WordPress書込みは今回実施していない。
