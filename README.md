# 大田区賃貸さがし（独立版）

Muse を経由せず、GitHub Actions で毎晩自動検索し、結果を GitHub Pages の
スマホ向けページで見るための一式です。iPhone の Safari で開いて
「ホーム画面に追加」すれば、アプリのように使えます。

## 仕組み

- 毎晩 02:24（JST）に GitHub Actions が `search.py` を実行
- SUUMO / HOME'S / athome / CHINTAI を確認し、条件に合う物件だけを残す
  - 大田区 / 2階以上 / 20㎡以上 / 1R・ワンルーム除外 / バス・トイレ別 / 木造除外
  - 一人暮らし: 賃料8万円以下 / 同棲向け: 1LDK〜・2K系、賃料14万円以下
  - **家賃と初期費用の両方がカード決済可と詳細ページに明記されていること（必須）**
- 結果は `data/listings.json` に保存され、`docs/index.html` が自動で作り直される
- 読めなかった物件は「掲載終了」と断定せず、そのまま残す（次の晩に再確認）

## セットアップ（最初に1回だけ）

1. GitHub アカウントでログインし、新しいリポジトリを作成
   （名前は例: `ota-rent`。Public を選択）
2. このフォルダの中身をすべてリポジトリにアップロード
   （Web画面の「uploading an existing file」でも、git push でも可）
3. リポジトリの **Settings → Pages** で、公開元を
   「Deploy from a branch」→ Branch: `main` / フォルダ: `/docs` に設定
4. **Settings → Actions → General** の Workflow permissions で
   「Read and write permissions」を選ぶ（結果を自動コミットするため）
5. **Actions** タブで `nightly-rent-search` を選び「Run workflow」で初回実行
6. 数分後、Pages の URL（`https://<ユーザー名>.github.io/ota-rent/`）を
   iPhone の Safari で開き、「ホーム画面に追加」

## 注意点

- このページは URL を知っている人は誰でも見られます（ログインなし）。
  載っているのは公開済みの物件情報と検索条件だけですが、URL の共有は控えてください。
  ページには検索エンジンに載せない設定（noindex）と、リンク先に参照元を
  送らない設定（noreferrer）を入れてあります。
- サイト側の仕様変更やアクセス制限（SUUMO は断続的に 503 を返すことがあります）
  により、一部のサイトが取れない晩があります。その場合も履歴に記録されます。
- 公式 API ではなく公開ページの確認のため、アクセスは1日1回・必要最小限に
  抑えてあります。空室の最終確認は不動産会社への問い合わせ時に行ってください。
- カード可否は詳細ページの文言パターンで判定しています。言い回しによっては
  拾いきれない場合があるため、気になる物件はリンク先で直接確認してください。

## ローカルで試す

```bash
python3 search.py --page-only      # ページ生成だけ
python3 search.py --verify-only    # 既存物件の再確認だけ
python3 search.py                  # フル実行（再確認＋新規探索）
```

Python 3.10 以上、追加ライブラリは不要です。
