# getsomevocabulary

免注册的雅思词汇学习网站。填写称呼后选择每天学习的词数，依次完成单词卡片、词汇测试、阅读理解和巩固练习，最后自动打卡。日历可回看每天的词汇、文章和答题记录。

[打开网站](https://getsomevocabulary.yitu-hardware.workers.dev) · [线上词库与例句来源](https://getsomevocabulary.yitu-hardware.workers.dev/vocabulary-sources.txt)

## 项目结构

| 目录 | 用途 |
| --- | --- |
| `frontend/` | Vue 3、TypeScript 和 Vite 前端 |
| `backend/` | FastAPI 学习流程、词库和 SQLite 迁移 |
| `cloudflare/` | Worker 入口、Workers AI 和部署打包 |
| `data/` | 示例词库、补充材料和[数据来源](data/SOURCES.md) |
| `tests/` | 词库、学习流程和访客隔离测试 |

访客进度按浏览器独立保存。线上用 Cloudflare SQLite Durable Object 保存进度，用 Workers AI 的 Gemma 4 生成一篇双语文章和五道阅读题。保存后的材料可重复阅读。词汇测试和巩固练习由本地规则生成。AI 请求失败时，页面会提示并使用本地阅读材料。 [Workers AI 免费额度](https://developers.cloudflare.com/workers-ai/platform/pricing/)

## 本地运行

需要 Python 3.11+ 和 Node 22.12+。在仓库根目录启动后端。默认使用本地材料，首次启动载入 60 个示例词。

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m uvicorn backend.main:app --host 127.0.0.1 --port 8786
```

另开终端启动前端，再打开 [本地学习页](http://127.0.0.1:5186/)。

```sh
cd frontend
npm ci --include=optional --ignore-scripts --no-audit
npm run dev
```

本机数据保存在 `data/vocabulary.sqlite`。备份时先停止后端。词表导入和例句补充的参数分别见 `.venv/bin/python -m backend.import_words --help` 与 `.venv/bin/python -m backend.enrich_words --help`。

## 检查

从仓库根目录运行。

```sh
.venv/bin/python -m unittest discover -s tests
npm --prefix frontend run build
```

## Cloudflare 部署

需要 Wrangler 登录、`uvx` 和 Python 3.13+。从仓库根目录构建并准备发布目录。

```sh
npm --prefix frontend run build
release_dir=$(mktemp -d)
.venv/bin/python cloudflare/prepare.py "$release_dir/site" --vocabulary-db data/vocabulary.sqlite
cd "$release_dir/site"
uvx --from workers-py==1.17.9 pywrangler sync
mv .venv-workers ../worker-build-venv
WRANGLER_SEND_METRICS=false npx wrangler@4.169.1 deploy
```

`--vocabulary-db` 只读导出词条和来源署名，省略时打包示例词。发布包不包含本机数据库、访客记录或密钥。首次启动初始化词库，重新发布保留线上进度。

部署后先在 `workers.dev` 验收，再在 Worker 的 **Settings → Domains & Routes → Add → Custom Domain** 绑定已激活的 `getsomevocabulary.com`，检查 HTTPS、首次进入、AI 阅读和日历回顾。 [Cloudflare 自定义域名](https://developers.cloudflare.com/workers/configuration/routing/custom-domains/)

访客凭证按域名保存。已在 `workers.dev` 学习的访客可继续用原地址访问原进度，首次打开自定义域名会建立独立档案。
