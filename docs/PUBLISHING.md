# 把圖集放上 GitHub Pages

圖集約 10 MB，不放進主分支。CI 也不能重建它：Geofabrik 的日期檔會輪替，過一陣子就拿不到同一份圖資。所以發布的是在本機驗收過的檔案，放在獨立的 `gh-pages` 分支，每次只留一個 commit。

## 步驟

先確認主程式庫已經公開。頁尾和 `data/README.txt` 依 ODbL 4.6 把讀者帶到這裡看產生方法，程式庫沒公開時，這個義務沒有完成。GitHub Free 的私有程式庫也不能使用 Pages。

1. 從乾淨的 commit 重建，讓 `manifest.json` 記到正確的版本：

```bash
uv run fe build --snapshot tw01 --out build/tw01 --offline
```

```bash
uv run fe analyze --run build/tw01 --sensitivity --offline
```

```bash
uv run fe report --run build/tw01 --out build/tw01/public --offline
```

2. 打包。這一步會先跑 `fe check`，沒過就停。輸出是一個獨立的 git 目錄，沒有設定 remote，不會自己推送：

```bash
uv run fe pages --run build/tw01 --out build/pages
```

3. 在本機用和 Pages 相同的子路徑走過所有連結：

```bash
uv run pytest -q tests/integration/test_pages.py
```

4. 推送。`--force` 只會蓋掉 `gh-pages` 分支，不影響 `main`：

```bash
git -C build/pages push --force https://github.com/jjohnnystwsss/formosa-entropy.git gh-pages
```

5. 第一次發布時啟用 Pages：

```bash
gh api -X POST repos/jjohnnystwsss/formosa-entropy/pages -f "source[branch]=gh-pages" -f "source[path]=/"
```

網址會是 `https://jjohnnystwsss.github.io/formosa-entropy/`，英文摘要在 `/en.html`。

## 撤下

```bash
gh api -X DELETE repos/jjohnnystwsss/formosa-entropy/pages
```

```bash
git push https://github.com/jjohnnystwsss/formosa-entropy.git --delete gh-pages
```

公開過的內容可能已經被快取或封存，撤下不等於收回。
