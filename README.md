# discordチャンネル自動変換bot

指定したDiscordチャンネルに投稿されたリンクから画像・動画・音声を取得し、元リンクと一緒にDiscordへ再投稿する、Windows 11向けのローカルBotです。

- 対応サイト:**X** / **FixupX系** / **X Spaces**、**Pixiv**、**Fantia**、**pixivFANBOX**、**Misskey.io**、**Bluesky**、**Instagram**、**Danbooru**
- メディアが11個以上ある場合は、10個ずつ複数メッセージに分割して送信します
- サーバー間の履歴複製（clone）と、新規投稿の継続同期（sync）もできます
- 無料のPythonライブラリ（yt-dlp / gallery-dl / discord.py）を使用します。外部ストレージや動画共有サイトへの再アップロードは行いません

> **注意:** 取得できるのは、利用者がアクセス権を持ち、yt-dlp / gallery-dlで取得できる投稿だけです。非公開・削除済み・認証が必要な投稿のアクセス制限は回避しません。著作権、サービス規約、投稿者の権利、所属サーバーのルールを確認し、取得・再投稿が許可されたものだけを扱ってください。

## 目次

- [対応サイト](#対応サイト)
- [クイックスタート](#クイックスタート)
- [必要なもの](#必要なもの)
- [セットアップ](#セットアップ)
- [使い方](#使い方)
- [コマンド一覧](#コマンド一覧)
- [cloneとsync（サーバー複製）](#cloneとsyncサーバー複製)
- [表示設定](#表示設定)
- [重複スキップ](#重複スキップ)
- [設定ファイル](#設定ファイル)
- [CookieとPixivトークン](#cookieとpixivトークン)
- [FFmpegとFFprobe](#ffmpegとffprobe)
- [起動・停止・更新](#起動停止更新)
- [トラブルシューティング](#トラブルシューティング)
- [セキュリティと注意事項](#セキュリティと注意事項)
- [テストと制限](#テストと制限)
- [ライセンス](#ライセンス)

## 対応サイト

監視チャンネルに次のリンクが投稿されると、メディア種別を自動判定して取得します。通常ユーザーの投稿に加え、Webhookが送信したメッセージ本文・Embed内のリンクも検出します。

| サイト | 対応リンク | 取得方法・備考 |
|---|---|---|
| **X / Twitter** | `x.com` / `twitter.com` の投稿、FixupX/FxTwitter系（`fixupx.com`、`xfixup.com`、`fxtwitter.com`、`twittpr.com`） | 動画・音声は主にyt-dlp、画像はgallery-dl。FixupX系は元の `x.com` 投稿URLに正規化します |
| **X Spaces** | `https://x.com/i/spaces/スペースID`（`twitter.com` も可） | 録音公開済みのSpacesのみ。配信中・録音未公開・認証が必要なものは取得できない場合があります |
| **Pixiv** | `https://www.pixiv.net/artworks/作品ID`、小説リンク | gallery-dl。うごイラはFFmpeg検出時にMP4変換を試みます。小説は表紙画像のみで、本文の転送はしません。OAuthトークンが必要です（[CookieとPixivトークン](#cookieとpixivトークン)） |
| **Fantia** | `https://fantia.jp/posts/投稿ID` | gallery-dl。有料プラン限定投稿は、ブラウザーでログイン＋プラン加入している場合のみ取得できます |
| **pixivFANBOX** | `https://www.fanbox.cc/@クリエイターID/posts/投稿ID` | 同上。一覧ページ（ファンクラブ／クリエイターのトップ）は対象外で、個別投稿リンクだけを処理します |
| **Danbooru** | `https://danbooru.donmai.us/posts/投稿ID` | 旧形式 `/post/show/投稿ID` も可。タグ検索・一覧ページは対象外で、個別投稿リンクだけを処理します |
| **Misskey.io** | `misskey.io` のノート | 添付メディアを取得します |
| **Bluesky** | `bsky.app` の投稿 | 添付メディアを取得します |
| **Instagram** | `instagram.com` の投稿・リール（`/p/`、`/reel/`） | 添付メディアを取得します |

URLは厳格に検証します。HTTPSで、対応ホストの決まったパス形式のものだけを処理し、他ドメイン、ユーザー情報付きURL、ポート付きURL、不正な投稿パスは拒否します。Bot自身や他のBotのメッセージは処理しません（Webhook投稿は除く）。

### 投稿される内容

- Discordのリンク埋め込みプレビューは抑制し、メディアファイルとテキストを同じメッセージで投稿します
- テキストには、取得できた範囲で投稿者名・アカウント名・投稿本文と「ソース: URL」を含めます。プロフィールURLと投稿日・時刻は表示しません。長い本文はDiscordの文字数制限に収まるよう末尾を省略します。いいね数などの数値は取得結果次第のため必須項目にしていません
- 表示項目はチャンネルごとに変更できます（[表示設定](#表示設定)）
- アップロード成功後、元のリンクメッセージを自動削除します（Botに「メッセージを管理」権限が必要。複数URLを1メッセージに貼った場合は、すべて成功したときだけ削除します。失敗した場合は元投稿を残し、再試行できます）

### サイズ制限と圧縮

- Discordの1メッセージに添付できるのは最大10個のため、11個以上のメディアは10個ずつ複数メッセージに分割します（投稿情報は最初のメッセージ、続きにはソースリンク付きの続き表示）。途中の送信に失敗した場合は失敗扱いになり、元リンクは削除されません
- 上限を超える動画は、FFmpeg/FFprobeがある場合にH.264/AAC MP4へ圧縮します（元ファイルは上書きしません）。圧縮しても収まらない動画は、ストリームコピーで複数のMP4パートへ分割します（既定最大100パート）
- 上限を超える音声はAAC/M4Aへの圧縮を試みます。画像の自動圧縮・分割は未対応で、上限を超える画像はエラーになります
- Discordのアップロード上限はアカウントやサーバーの状態で異なります。2026年10月時点のDiscord公式FAQでは標準の無料上限は20MBです（[Discord公式FAQ](https://support.discord.com/hc/ja/articles/25444343291031-%E6%B7%BB%E4%BB%98%E3%83%95%E3%82%A1%E3%82%A4%E3%83%AB-FAQ)）。Botはサーバーの上限も参照しますが、標準上限を20MiB未満にはしません。実際のAPIが拒否した場合は失敗を通知し、無制限に再試行しません

## クイックスタート

最短の手順です。詳しい説明は[セットアップ](#セットアップ)を参照してください。

1. Python 3.11 64bitとPython Launcher（`py.exe`）をインストールする
2. [Discord Developer Portal](https://discord.com/developers/applications)でBotを作成し、**Message Content Intent**を有効化して、Botを自分のサーバーへ招待する（権限は[セットアップ](#セットアップ)参照）
3. ZIPを展開し、`setup.bat`をダブルクリックする（`.venv`作成、パッケージ導入、構文チェックとテスト、`.env`作成まで自動）
4. `.env`を開き、`PASTE_YOUR_DISCORD_BOT_TOKEN_HERE`を自分のBotトークンに書き換える
5. `config.json`の`monitored_channel_ids`に監視チャンネルIDを書く（または起動後に`/convert_channel_add`で登録）
6. `start.bat`で起動し、監視チャンネルに対象リンクを投稿して確認する

## 必要なもの

| 項目 | 内容 |
|---|---|
| OS | Windows 11 64bit |
| Python | **3.11 64bit**とPython Launcher（`py.exe`） |
| Discord | アカウントと、自分が管理するサーバー。Developer Portalで作成したBot |
| FFmpeg / FFprobe | 動画・音声の結合や圧縮を使う場合に必要（[FFmpegとFFprobe](#ffmpegとffprobe)） |

Pythonの確認:

```bat
py -0p
py -3.11 --version
```

`py -3.11 --version`が失敗する場合、`setup.bat`は別のPythonバージョンへ勝手に切り替えません。Python 3.11 64bitをインストールしてから再実行してください。Python Install Managerのバージョンによっては`py install 3.11`が使えます。公式サイト: https://www.python.org/downloads/release/python-311/

## セットアップ

### Discord Botを作成する

1. https://discord.com/developers/applications を開き、**New Application**でアプリを作成します
2. 左側の**Bot**でBotを作成し、Bot Tokenをコピーします。トークンはパスワードと同じ秘密情報です。誰にも送らないでください
3. **Bot > Privileged Gateway Intents**の**Message Content Intent**を有効にして保存します（投稿本文からURLを読むために必要）
4. **OAuth2 > URL Generator**で`bot`と`applications.commands`の両方を選択し、Bot権限は最低限、次を選びます
   - View Channels（チャンネルを見る）
   - Read Message History（メッセージ履歴を読む）
   - Send Messages（メッセージを送信）
   - Attach Files（ファイルを添付）
   - Manage Messages（メッセージを管理：元リンク投稿の削除に必要）
   - Manage Webhooks（Webhookの管理：clone / syncを使う場合のみ、コピー先チャンネルで必要）
5. 生成されたURLから、自分が管理するサーバーへBotを招待します

管理者権限を付与する必要はありません。権限不足の場合は起動時にログへ警告します。「メッセージを管理」が無い場合はメディア投稿自体は行いますが、元投稿は残り、理由をDiscordにも通知します。

### setup.batを実行する

1. ZIPを展開します。例: `C:\DiscordXVideoBot\`
2. フォルダー内の`setup.bat`をダブルクリックします。コマンド画面は終了後も開いたままになるため、エラー表示を確認できます
3. セットアップが最後まで成功したことを確認します

`setup.bat`は`setup_main.bat`を開いたまま実行します。`setup_main.bat`は`.venv`という専用Python仮想環境を作り、`requirements.txt`のパッケージをインストールし、構文チェックとユニットテストを実行します。`.env`が無い場合は同梱の`.env.example`（プレースホルダー入り）をコピーして作成し、既存の`.env`は上書きしません。

### トークンを設定する

作成された`.env`をメモ帳で開き、プレースホルダーを自分のBotトークンに書き換えます。

```dotenv
DISCORD_BOT_TOKEN=PASTE_YOUR_DISCORD_BOT_TOKEN_HERE
PIXIV_REFRESH_TOKEN=
```

- `=`の前後に余計な引用符は付けないでください。トークン値をログやDiscordへ投稿しないでください
- プレースホルダーのまま起動・`--check`すると「未設定」と案内されます
- `.env`は`.gitignore`に登録済みです。GitやZIPに含めないでください
- Pixivを使う場合は`PIXIV_REFRESH_TOKEN`も設定します（[CookieとPixivトークン](#cookieとpixivトークン)）

### 監視チャンネルを設定する

方法は2つあります。どちらでも、監視対象は登録したチャンネルだけです。全チャンネルを自動監視することはありません。

**方法A: `config.json`に書く**

```json
"monitored_channel_ids": [123456789012345678, 234567890123456789]
```

チャンネルIDの取得: Discordの**ユーザー設定 > 詳細設定 > 開発者モード**を有効化し、対象チャンネルを右クリックして**チャンネルIDをコピー**します。IDの前後に`< >`は不要です。設定を変えたらBotを再起動してください。チャンネルIDを空のまま起動した場合、設定不足のエラーで終了します。

**方法B: スラッシュコマンドで登録する**

Bot起動後、監視したいチャンネルで`/convert_channel_add`を実行します。追加・削除は即時反映され、`config.json`に自動保存されます（[コマンド一覧](#コマンド一覧)）。

### 起動する

`start.bat`をダブルクリックします。停止・更新・設定診断は[起動・停止・更新](#起動停止更新)を参照してください。

## 使い方

1. 監視チャンネルに対象サイトのリンクを投稿します
2. Botがメディアを取得し、投稿情報付きで再投稿します（取得中は進捗メッセージを表示し、成功時に削除します）
3. 成功すると元のリンクメッセージが削除されます

補足:

- 同時ダウンロード数と待機キューには上限があります（既定: 同時2件、キュー20件）。キューが満杯の場合は通知して受け付けません
- 成功済みの同一投稿は再アップロードしません（[重複スキップ](#重複スキップ)）。失敗した投稿は再投稿で再試行できます
- 一時ファイルは投稿ごとの専用サブフォルダーに保存し、処理終了時に削除します

## コマンド一覧

全15件です。いずれも「サーバー管理（Manage Server）」または「管理者」権限を持つユーザーだけが実行できます。変更は`config.json`に自動保存され、再起動は不要です。

| 分類 | コマンド | 動作 |
|---|---|---|
| 変換チャンネル | `/convert_channel_add` | 実行したチャンネルを監視対象に追加。`channel`で別チャンネルも指定可 |
| 変換チャンネル | `/convert_channel_remove` | 実行したチャンネルを対象から外す。`channel`で別チャンネルも指定可 |
| 変換チャンネル | `/convert_channel_list` | このサーバーの監視対象チャンネルを表示 |
| 表示設定 | `/display_profile_list` | 指定チャンネルの現在の設定と利用可能なプロファイルを表示 |
| 表示設定 | `/display_profile_create` | 表示項目を選んで独自プロファイルを作成・更新 |
| 表示設定 | `/display_profile_set` | プロファイル（`archive`、`links_only`など）をチャンネルに適用 |
| 表示設定 | `/display_items_set` | チャンネルの表示項目だけを個別に変更 |
| 重複スキップ | `/duplicate_skip_set` | 指定チャンネルの重複投稿スキップを有効／無効にする |
| 重複スキップ | `/duplicate_skip_status` | 指定チャンネルの重複スキップ設定を確認 |
| 重複スキップ | `/duplicate_skip_reset` | 指定チャンネルの設定を全体の既定値に戻す |
| clone | `/clone_channel` | 指定チャンネルの履歴をこのチャンネルへ複製（`limit`で直近件数、0=全件） |
| clone | `/clone_server` | 元サーバーの同名チャンネルから履歴を一括複製 |
| sync | `/sync_add` | 元サーバーの新規投稿を同名チャンネルへ自動複製し続ける |
| sync | `/sync_remove` | 指定した元サーバーからの継続同期を解除 |
| sync | `/sync_list` | このサーバーに関係する継続同期の設定を表示 |

スラッシュコマンドが見えない場合は、Botを再起動して数分待ち、サーバーのアプリ連携・コマンド権限と、招待時の`applications.commands`スコープを確認してください。最後の監視チャンネルを削除して対象が0件になった場合、Botはどのチャンネルも監視しません。再び使う場合は`/convert_channel_add`を実行してください。

## cloneとsync（サーバー複製）

Botが両サーバーに参加している必要があります。コピー先サーバーで実行します。投稿はWebhookで複製され、元の投稿者名・アカウントが表示されます。コピー先チャンネルではBotに「Webhookの管理」権限が必要です。

| 機能 | コマンド | 内容 |
|---|---|---|
| 履歴複製 | `/clone_channel source_channel_id` | 指定チャンネルの履歴を、実行チャンネル（または`target`）へ複製。`limit`は直近件数（0=全件） |
| 履歴複製 | `/clone_server source_server_id` | カテゴリ名＋チャンネル名が一致するチャンネル同士で履歴を一括複製。先にサーバーテンプレートで構造を複製しておくと揃います |
| 継続同期 | `/sync_add source_server_id` | 同名チャンネルを対応付けし、`config.json`の`sync_mappings`に保存。以後の新規投稿を自動複製 |
| 継続同期 | `/sync_remove source_server_id` | 継続同期を解除（複製済みメッセージは残ります） |
| 継続同期 | `/sync_list` | 同期設定の一覧表示 |

### 権限仕様（重要）

- 複製できるのは、**コマンド実行者がコピー元サーバーのメンバーで、そのチャンネルを表示でき、メッセージ履歴を読める**チャンネルだけです（`/clone_channel`・`/clone_server`・`/sync_add`共通。コピー元サーバーのオーナー・管理者は全チャンネル対象）
- `/clone_channel`で読めないチャンネルを指定すると拒否されます。`/clone_server`・`/sync_add`では読めないチャンネルだけが対象外になり、**件数だけ**が表示されます（チャンネル名は表示されません）
- 継続同期の権限確認は`/sync_add`実行時の1回だけです。その後に実行者のコピー元へのアクセス権が外れても、同期は`/sync_remove`するか`/sync_add`を再実行するまで続きます
- 既存の同期設定はそのまま引き継がれます。読めないチャンネルを含む古い対応付けが残っている場合は、`/sync_add`を再実行して作り直してください

### 同期の挙動

- 対象は設定後の新規投稿だけです。過去の投稿は`/clone_server`を使ってください
- 対応付けは設定時点のチャンネル構成で固定されます。チャンネルを追加・改名・削除した場合は`/sync_add`を再実行してください
- 他のBotやWebhookの投稿も複製します。複製先への投稿は転送しないため、往復・連鎖はしません
- 監視チャンネルへの変換対象リンクは、変換が終わるまで同期を保留します。変換成功時は変換済み投稿だけを、失敗時は元リンク（と成功した変換済み投稿）を同期します。Bot自身の進捗・失敗通知は同期しません
- 編集・削除・リアクション・ピン留め・スレッド・元の投稿日時は複製されません（日時は複製した日時になります）
- 添付ファイルはコピー先のアップロード上限以内なら再アップロードし、超える場合は元ファイルへのリンク行に置き換えます

## 表示設定

投稿テキストに含める項目を、チャンネルごとに変更できます。コマンドでの変更は即時反映されます。

使い方の例:

1. `#保存先`で`/display_profile_list`を実行し、既存の`archive`と`links_only`の内容を確認
2. `/display_profile_set profile_name: links_only`で元リンクだけの表示にする
3. 個別調整は`/display_items_set show_author_name: false show_account_name: false show_post_text: true show_original_link: true`のように指定（指定しなかった項目は維持）
4. 独自プリセットは`/display_profile_create`で作成し、`/display_profile_set`で適用。既存名を指定するとそのプロファイルを更新でき、割り当て済みチャンネルにも反映されます。`/display_items_set`はそのチャンネルだけの個別設定として保存されます

### config.jsonで設定する

`display_settings`では名前付きの`groups`（表示グループ）を定義し、複数チャンネルに同じグループを割り当てられます。1か所変更すれば割り当てた全チャンネルに反映されます。

```json
"display_settings": {
  "default": {
    "show_author_name": true,
    "show_account_name": true,
    "show_post_text": true,
    "show_original_link": true,
    "heading": "X投稿情報"
  },
  "groups": {
    "archive": {
      "show_author_name": true,
      "show_account_name": true,
      "show_post_text": true,
      "show_original_link": true,
      "heading": "動画アーカイブ"
    },
    "links_only": {
      "show_author_name": false,
      "show_account_name": false,
      "show_post_text": false,
      "show_original_link": true,
      "heading": "リンク一覧"
    }
  },
  "channels": {
    "111111111111111111": "archive",
    "222222222222222222": "links_only"
  }
}
```

- `groups`は表示設定の名前と内容、`channels`はチャンネルIDからグループ名への割り当てです（IDは例なので自分のものに置き換えてください）
- `channels`の値をオブジェクトにしてチャンネル固有の項目を直接指定することも、`{ "group": "archive", "show_post_text": false }`のようにグループ＋一部上書きもできます。チャンネル固有の設定がグループより優先されます
- `default`は全監視チャンネルに適用され、`channels`指定分だけ上書きされます
- `monitored_channel_ids`に入っていないチャンネルは、表示設定を書いても監視されません
- `config.json`を直接編集した場合はBotを再起動してください

| 項目 | `true` / 値を指定 | `false` / 空文字 |
|---|---|---|
| `show_author_name` | 投稿者の表示名を表示 | 表示しない |
| `show_account_name` | `@ユーザー名`を表示 | 表示しない |
| `show_post_text` | 投稿本文を表示 | 表示しない |
| `show_original_link` | 元リンクを表示 | 表示しない |
| `heading` | メッセージ冒頭に見出しを表示 | `""`なら見出しなし |

これらは添付メッセージのテキスト表示設定で、メディア取得・元投稿削除・埋め込み抑制の動作は変わりません。

## 重複スキップ

SQLiteの`state.sqlite3`に投稿IDと状態を記録し、同時処理中・キュー内・成功済みの同一投稿をスキップします。失敗した投稿は再投稿で再試行できます。

- 全体の既定は`config.json`の`deduplicate_posts`（既定`true`）
- チャンネルごとに`/duplicate_skip_set`で有効／無効を切り替え、`/duplicate_skip_status`で確認、`/duplicate_skip_reset`で全体の既定に戻せます
- チャンネル別の設定は`config.json`の`deduplicate_posts_by_channel`に保存されます

## 設定ファイル

`config.json`の主な項目です。直接編集した場合はBotを再起動してください（コマンドで変更できる項目は即時反映されます）。

| 設定 | 説明 |
|---|---|
| `monitored_channel_ids` | 監視対象のチャンネルID。空配列`[]`は全チャンネル監視ではなく監視停止。コマンドからも変更可 |
| `temp_dir` | 一時保存先。安全のためプロジェクト内の相対パスのみ許可 |
| `max_concurrent_downloads` | 同時ダウンロード数（既定2、最大8） |
| `max_queue_size` | 待機キューの最大件数（既定20、最大500）。満杯なら通知して受け付けません |
| `max_download_size_mb` | ダウンロードする各メディアファイルの上限MiB相当値（既定8192＝約8GB）。超過は失敗扱い |
| `cookies_from_browsers` | 既定`["firefox", "brave"]`。順番にブラウザーCookieを試します。Cookie値そのものは保存しません |
| `cookies_from_browser` | 旧設定との互換用。`cookies_from_browsers`が無い古い設定でのみ使用 |
| `cookies_file` | Cookieファイルの相対パス。空欄でも同フォルダーの`cookies.txt`を自動検出します |
| `max_upload_size_mb` | Bot側の追加上限。`0`はDiscordのサーバー情報に基づく上限を優先 |
| `fallback_upload_limit_mb` | Discordの上限情報が取れない場合の代替上限（既定20） |
| `compress_if_too_large` | 上限超過時の動画・音声のFFmpeg圧縮を有効にするか（画像は自動圧縮しません） |
| `use_gpu_decode` | 動画圧縮時にD3D11VA GPUデコードを先に試す（既定`true`）。失敗時はCPUへ自動フォールバック。エンコードはCPUの`libx264`で、GPUエンコードではありません |
| `compression_attempts` | 圧縮を試す回数（既定8、最大12）。圧縮後も大きい動画は複数パートに分割 |
| `max_split_parts` | 長い動画の分割最大パート数（既定100、最大500）。10ファイルずつ複数メッセージで送信 |
| `compression_audio_bitrate_kbps` | 圧縮後の音声ビットレート（既定96） |
| `compression_min_video_bitrate_kbps` | 圧縮後の映像ビットレートの下限（既定100kbps） |
| `ffmpeg_path` / `ffprobe_path` | 実行ファイルのパス。空ならPATHから検索 |
| `log_level` | `DEBUG` / `INFO` / `WARNING` / `ERROR` / `CRITICAL` |
| `deduplicate_posts` | 成功済みの同一投稿を再アップロードしない（既定`true`） |
| `deduplicate_posts_by_channel` | チャンネル別の重複スキップ設定。コマンドが自動保存します |
| `display_settings` | 表示プロファイルとチャンネル割り当て（[表示設定](#表示設定)） |
| `reply_with_progress` | ダウンロード中の進捗を一時的に返信する（成功時は削除） |
| `delete_source_message_on_success` | 成功時に元リンクメッセージを削除する（既定`true`）。全リンク成功時のみ削除 |
| `shutdown_drain_timeout_seconds` | 停止時にキューを待つ上限秒数（既定60） |
| `sync_mappings` | 継続同期の対応付け。`/sync_add`が自動保存します。手で編集する必要はありません |

大きな動画の圧縮について: Windowsでは既定でD3D11VAによるGPUデコードを先に試し、非対応コーデック・ドライバー・FFmpegビルドなどで失敗した場合はCPUデコードへ自動で切り替えます。圧縮は画質を下げる場合があります。分割できない場合や設定上限を超える場合は失敗を通知します。

## CookieとPixivトークン

### ブラウザCookie

認証が必要な投稿（年齢制限、ログイン必須、有料プラン限定など）の取得には、ログイン済みブラウザーのCookieを使います。

- 既定設定ではFirefoxのCookieを試し、年齢制限・ログイン・Cookie関連のエラー時にはBraveを試します。両方のブラウザーで自分のアカウントにログインしておいてください
- `config.json`の`cookies_from_browsers`で変更できます。Firefoxのみなら`["firefox"]`、Braveのみなら`["brave"]`、Cookieを使わない場合は`[]`です
- Cookieは処理時にブラウザーから直接読み込み、値そのものを設定ファイルやログへ保存しません。ブラウザーのプロファイルが複数ある場合やロック中の場合、読み込めないことがあります
- Cookieを他人に送らないでください

**Brave／ChromeのCookieエラー:** `Could not copy Chrome cookie database`または`Failed to decrypt with DPAPI`と表示される場合、yt-dlpがブラウザーのCookieを直接読み取れない状態です。特にDPAPIエラーはブラウザーを終了するだけでは直らない場合があります。Botとブラウザーを同じWindowsユーザーの通常権限で実行していることを確認し、それでも解消しない場合は次のCookieファイル方式を使ってください。

### Cookieファイルを使う

ブラウザーDBの読み取りに失敗する場合の代替手段です。

1. FirefoxでXにログインし、対象の投稿がブラウザーで見られることを確認します
2. [yt-dlp Wikiが案内するFirefox用`cookies.txt`拡張機能](https://addons.mozilla.org/en-US/firefox/addon/cookies-txt/)など、信頼できる拡張機能でNetscape形式のCookieファイルをエクスポートします（拡張機能には保存済みCookieを読む権限が必要です。ドメインを絞れる場合はX関連ドメインに限定してください）
3. ファイルをBotの`bot.py`と同じフォルダーに置き、名前を`cookies.txt`にします
4. Botを再起動して同じリンクを再試行します。`cookies_file`が空欄でも同フォルダーの`cookies.txt`を自動検出して最初に使います。別の場所・名前を使う場合だけ`cookies_file`にBotフォルダー内の相対パスを指定してください

> `cookies.txt`はログイン状態そのものの秘密情報です。ZIPに入れない、Discordやチャットへアップロードしない、Gitへ登録しない、スクリーンショットに写さないでください。不要になったら削除し、ログイン状態が変わったらFirefoxから再エクスポートしてください。

### Pixivトークン

Pixivのgallery-dl抽出器はOAuth refresh tokenが必要です（[gallery-dl公式ドキュメント](https://gdl-org.github.io/docs/configuration.html#extractor-pixiv-refresh-token)）。

1. 初期セットアップ完了後、Botを停止して`pixiv_oauth.bat`を実行します
2. gallery-dlの認可手順に従い、表示されたrefresh tokenを`.env`の`PIXIV_REFRESH_TOKEN=`の右側に貼り付けて保存します
3. `start.bat`で再起動します

Pixivを使わない場合は空欄のままで構いません。トークンは`config.json`に書かず、ログにも記録しません。処理時は一時的なジョブ用設定ファイルに限って使用し、終了後に削除します。認可できない・失効した場合は再認可してください。

## FFmpegとFFprobe

FFmpegはyt-dlpが映像・音声ストリームを結合するときや、大きな動画・音声を圧縮するときに使います。FFprobeはメディアの長さを取得し、圧縮ビットレートを計算するために使います。圧縮には両方が必要です。

1. Windows用FFmpegビルドを入手します: https://ffmpeg.org/download.html#build-windows
2. `ffmpeg.exe`と`ffprobe.exe`の場所を確認します
3. そのフォルダーをPATHに追加するか、`config.json`でパスを指定します

```json
"ffmpeg_path": "C:/tools/ffmpeg/bin/ffmpeg.exe",
"ffprobe_path": "C:/tools/ffmpeg/bin/ffprobe.exe"
```

空文字`""`の場合はPATHから探します。バックスラッシュを使う場合は`\\`と二重にするか、`/`を使ってください。FFmpegがなくても取得できるメディアはありますが、結合・圧縮ができず、品質や形式が制限される場合があります。

確認コマンド:

```bat
ffmpeg -version
ffprobe -version
```

## 起動・停止・更新

| 操作 | 方法 |
|---|---|
| 起動 | `start.bat`をダブルクリック |
| 停止 | 別のウィンドウから`stop.bat`を実行。新規受付を止め、キューの処理終了を待ってから停止します。`shutdown_drain_timeout_seconds`を超えた場合も、実行中のダウンロード／圧縮と一時ファイルの後始末が終わるまで待機します |
| キーボードで停止 | 起動中のウィンドウで`Ctrl+C`（停止要求を出し、キューの処理終了を待ちます） |
| 更新 | Botを停止してから`update.bat`を実行。discord.py / gallery-dl / python-dotenvに加え、仕様変更の多いサイト対応のためyt-dlpのnightly版へ更新します（yt-dlp公式も通常利用者にnightlyを推奨: https://github.com/yt-dlp/yt-dlp#update-channels） |
| 設定診断 | `.venv\Scripts\python.exe bot.py --check` |

Botは多重起動をOSのファイルロックで防止します。`.bot.lock`ファイルが残っていても、プロセス終了後はロックが解放されます。ログは`logs\bot.log`に保存し、一定サイズでローテーションします。エラー詳細はログに記録されますが、Bot TokenやCookie値は記録しません。チャンネルへ出すエラーメッセージでは、トークン類とローカルパスが伏せ字になります。

更新版zipを上書き適用する場合は、同梱の`check_before_overwrite.py`を先に実行すると、現在の`bot.py` / `bot_core.py` / `config.json`のバックアップと、消えるコマンドが無いかの確認ができます。ただしスクリプトは安全網であり証明ではないため、適用後はDiscordで`/`を打って15件のコマンドが候補に出るか手動でも確認してください。適用手順の詳細は同梱の`SETUP_NOTES.md`を参照してください。

## トラブルシューティング

### 「Python 3.11が見つかりません」

`py -0p`でインストール済みPythonを確認します。`py -3.11 --version`が通らない場合はPython 3.11 64bitをインストールしてください。このセットアップは違うバージョンへ自動切替しません。

### Botがすぐ終了する / 設定エラー

`config.json`のJSON記法、`monitored_channel_ids`、`.env`のトークン（プレースホルダーのままになっていないか）を確認します。エラー全文は起動ウィンドウと`logs\bot.log`を見てください。スラッシュコマンドが出ない場合は`applications.commands`スコープ、コマンド同期ログ、サーバー側のアプリコマンド権限を確認してください。

### Botはオンラインだがリンクに反応しない

- Developer PortalでMessage Content Intentが有効か
- Botが正しいサーバーにいて、投稿先チャンネルが監視対象か（監視対象外には反応しません）
- View Channels / Read Message History権限があるか
- Webhook投稿の場合、メッセージ本文／Embed内に対象URLが含まれているか（含まれていない場合は処理できません）

### ファイル取得エラー

1. Botを停止し、`update.bat`でyt-dlp（nightly）とgallery-dlを更新して再起動します。サイト側のAPI変更や一時制限により、更新済みでも失敗することがあります
2. ログイン済みブラウザーでは見えるのに匿名で取得できない場合は、Cookie設定を確認します（[CookieとPixivトークン](#cookieとpixivトークン)）
3. エラー表示の原因概要と、`logs\bot.log`の`yt-dlpで動画/音声を取得できませんでした` / `gallery-dl`に続く行を確認します

削除済み・非公開・アクセス権のない投稿の制限は回避できません。

### Pixivの取得に失敗する / PIXIV_REFRESH_TOKENがない

Botを停止し、`pixiv_oauth.bat`で認可をやり直して、refresh tokenを`.env`に貼り直してください。トークンを`config.json`やDiscordに貼らないでください。

### FFmpeg / FFprobeが見つからない

PATH、`config.json`の実行ファイルパス、EXEが実際に存在するかを確認してください。圧縮には両方が必要です。

### アップロード上限を超える

`max_upload_size_mb`、サーバー側の上限、FFmpeg/FFprobe、`compress_if_too_large`、`max_download_size_mb`、`max_split_parts`を確認します。Discordの1ファイル上限自体は設定値だけでは突破できません。動画は圧縮後も大きい場合に複数パートへ分割します。画像の自動圧縮・分割は未対応です。

### 権限不足

監視チャンネルでView Channels / Read Message History / Send Messages / Attach Filesを許可してください。元リンクの自動削除にはManage Messages、clone / syncにはコピー先でManage Webhooksが追加で必要です。clone / syncで「対象外」になる場合は、実行者がコピー元チャンネルを表示でき、履歴を読めるか確認してください（[cloneとsync（サーバー複製）](#cloneとsyncサーバー複製)）。

### 一時ファイルが残っている

プロセス異常終了やWindowsのファイルロックで削除できなかった場合は、`temp`フォルダーを確認して残ったファイルを手動削除してください。

## セキュリティと注意事項

- **Botトークン、Pixiv refresh token、`cookies.txt`、`.env`は秘密情報です。** 他人に送らない、Discordやチャットに投稿しない、ZIPやGitに含めない、スクリーンショットに写さないでください。漏れた場合はトークンを再発行し、Cookieは再エクスポートしてください
- Botを利用してよいチャンネルと投稿だけに限定し、管理者権限は付与しないでください
- Discordメッセージから任意のシェルコマンドを実行しません。外部サイトへメディアを転送しません
- ローカルログにエラー詳細を記録しますが、Bot TokenやCookie値は記録しません
- Fantia / pixivFANBOXなどの有料・クリエイター作品をDiscordへ再アップロードする運用は、サービスの規約や権利者の意向に触れる可能性があります。複数人が入るサーバーで使う場合は特に注意してください
- 利用するメディアの著作権、サービス規約、投稿者の権利、所属サーバーのルールを確認し、取得・再投稿が許可されたものだけを扱ってください

## テストと制限

`setup.bat`はPython構文チェックと、標準ライブラリだけで動くユニットテストを実行します（URL検証、重複管理、表示設定、clone / syncの権限判定、エラー伏せ字など）。手動で実行する場合:

```bat
.venv\Scripts\python.exe -m unittest discover -s tests -v
```

制限事項:

- ローカルテストの成功は、本番接続を保証するものではありません。実際のDiscordサーバーへのログイン、各サイトの実取得、Webhook検出、Discordへの本番アップロードは、利用者自身のBot Token、監視チャンネルID、ネットワーク、Discord側の権限、取得対象へのアクセス可否に依存します
- 分割送信の途中で失敗した場合、送信済みメッセージは残り、再投稿すると最初から送り直すため重複する場合があります
- サイト側の仕様変更により、yt-dlp / gallery-dlの更新まで取得できなくなることがあります

関連リンク:

- yt-dlp: https://github.com/yt-dlp/yt-dlp
- gallery-dl: https://github.com/mikf/gallery-dl
- gallery-dl Pixiv OAuth設定: https://gdl-org.github.io/docs/configuration.html#extractor-pixiv-refresh-token
- discord.py: https://discordpy.readthedocs.io/

## ライセンス

This project is licensed under the MIT License - see the [LICENSE](LICENSE) file for details.

本プロジェクトのコードはMITライセンスです。yt-dlp、gallery-dl、discord.py、FFmpegなど依存する外部ツール・ライブラリには、それぞれのライセンスが適用されます。
