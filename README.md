# getsomevocabulary

免注册的雅思词汇练习应用。首次填写称呼后，学习进度与当前浏览器绑定。首页可选择每日新词数，完成卡片、词义测试、阅读理解和巩固练习后自动打卡。

## 本地启动

在项目根目录打开两个终端。后端使用 Python 3.11 或以上（本机验证为 3.14），前端可用 Node 22.12 或以上的 22.x 版本。已有可用依赖时可直接运行对应的启动命令。

第一个终端运行后端。首次启动会在 data/vocabulary.sqlite 创建 SQLite 数据库，并载入 60 个示例词。

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m uvicorn backend.main:app --host 127.0.0.1 --port 8786
```

第二个终端运行前端。

```sh
cd frontend
npm ci --include=optional --ignore-scripts --no-audit
npm run dev
```

在浏览器打开 [学习首页](http://127.0.0.1:5186)。两个终端分别按 Ctrl+C 即可停止。备份学习记录时，先停止后端，再复制 data/vocabulary.sqlite。

## 学习材料

默认 demo 模式使用本地材料，可离线学习。要使用真实生成，在启动后端的终端中按 .env.example 设置并导出 IELTS_CONTENT_MODE、DEEPSEEK_API_KEY 和 DEEPSEEK_MODEL，默认模型为 deepseek-flash。可复制 .env.example 为 .env，在本机填好密钥后，在项目根目录执行下方命令重启后端。服务读取进程环境变量。新建学习日时保存模式。进入 DeepSeek 模式的阅读阶段时，如果材料尚未生成，应用会请求 DeepSeek，可能产生费用。已保存的材料会在重试时复用。

```sh
set -a
. ./.env
set +a
.venv/bin/python -m uvicorn backend.main:app --host 127.0.0.1 --port 8786
```

模型与结构化输出参见 [DeepSeek API 文档](https://api-docs.deepseek.com/) 和 [JSON Output](https://api-docs.deepseek.com/guides/json_mode/)。

将授权使用的编号 PDF 放入 data/imports，再运行以下命令。导入会更新词库并在 PDF 同目录写入报告。成功导入的词形、词性和释义可直接参与抽词。音标和双语例句可继续补充。

```sh
.venv/bin/python -m backend.import_words 'data/imports/雅思常用8000词（乱序版）.pdf'
```

可通过 --reviewed 提供校对 JSON 数组来更新已有词条及补充资料。每项包含 word、pos、meaning、ipa、example、example_zh 和授权来源 source。示例数据的来源与许可见 [词库说明](data/SOURCES.md)。

导入报告中的 `pending` 和 `ready_entries` 统计补充资料的校对状态。`anomalies` 记录未能识别为完整词条的原文。

## 补充音标和例句

在项目根目录运行 `.venv/bin/python -m backend.enrich_words` 可写入已经核对的补充词。批量补充同样在本地运行，提供下载好的源文件即可。替换下面命令中的文件名为本机路径。用语料文件导入的例句署名可在 data/imports/例句来源.tsv 查看，原 PDF 编号仍保存在 SQLite 的来源记录中。

该命令也会从缺项补充表导入已经保存的音标和双语例句。补充表本身记录例句署名，可以离线导入。现有音标和完整双语例句优先保留。已有英文单句时，只有和表中的原句一致才会补入译文。[缺项补充表](data/filled-vocabulary.tsv)

```sh
.venv/bin/python -m backend.enrich_words \
  --ipa en_UK.txt \
  --wikipron eng_latn_uk_broad.tsv \
  --english eng_sentences_detailed.tsv.bz2 \
  --mandarin cmn_sentences_detailed.tsv.bz2 \
  --links cmn-en.xml.gz
```

语料来源和许可见 [词库来源](data/SOURCES.md)。批量补充优先选择约 7 词的短句，候选最多 10 词、80 个字符。有符合长度的替代例句时，长语料例句及其署名会一并更新。人工补充表的例句可覆盖同源且内容未被编辑的例句。学习记录和历史卡片快照仍按原记录保存。

## 题量与恢复

每日可选 1 到 100 个新词，上限同时受可用新词数限制。阅读理解固定为一篇文章和 5 道题。本地示例把缺少已核对双语例句的词列在文中的词汇笔记里，词汇测试和巩固练习使用原表释义出题。词义测试取总词数的一半并向上取整。巩固题按主题每 10 词一组计算，每组取词数的一半并向上取整。旧学习日继续使用已保存的材料。新词一经分配就从可用池移除。展开例句、切换卡片或进入词汇测试时，会记录对应单词的学习进度，反复查看只计一次。

学习日按浏览器提供的时区记录。同一天内可以继续学习。跨天后，从首页按选定词数开始新一课。未完成的学习日保留单词、已生成的文章和已提交的答案，可从原日期的日历记录查看。首页的「词汇复习」打开最近一个可回顾的学习日。当日打卡后可以反复查看回顾。

## 数据库升级

每个有序 SQL 迁移保存在 backend/migrations。启动时按 SQLite 的 user_version 在事务中应用后续迁移。升级前停止服务并备份数据库。恢复时同时还原相应代码版本和备份。后续迁移请新增编号文件并验证旧库升级，保留已经发布的迁移及历史快照。

## Cloudflare

一个 Worker 托管静态网页和同域 `/api`。学习进度保存在 Cloudflare SQLite Durable Object。使用 Cloudflare Workers 免费计划时，Workers AI 的免费额度用完会拒绝请求，程序会明确提示并使用本地材料。AI 只尝试生成文章和阅读题，词义测试和巩固练习按本地规则出题。真实模型结果需在登录后检查。

在仓库根目录运行以下命令。需要 Node 22、Python 3.13+ 和官方 Python Workers 工具（由 `uvx` 临时运行）。`--vocabulary-db` 只读提取词汇及适用的例句署名；省略时带 60 个示例词。上线用包含正式词库的准备目录。种子只在新的 Durable Object 初始化时导入。重新发布代码会保留已写入的档案。

```sh
(cd frontend && npm run build)
worker_dir=$(mktemp -d)
.venv/bin/python cloudflare/prepare.py "$worker_dir" --vocabulary-db data/vocabulary.sqlite
cd "$worker_dir"
WRANGLER_SEND_METRICS=false uvx --from workers-py==1.17.9 pywrangler dev --local --var IELTS_CONTENT_MODE:demo
```

本地验证后，在准备目录用官方 Wrangler 登录并部署，先在分配的 `workers.dev` 地址测试。部署命令会上传准备目录中的代码、网页和词汇数据。它没有本机数据库、原始 PDF 或任何访客记录。

```sh
npx wrangler login
WRANGLER_SEND_METRICS=false uvx --from workers-py==1.17.9 pywrangler deploy
```

确认账户使用 Free 计划。在 Worker 的域名设置里绑定 `getsomevocabulary.com`，需该域名已在同一个 Cloudflare 账户中成为活动区域。词库来源可通过 `/vocabulary-sources.txt` 访问。 [Cloudflare 自定义域名](https://developers.cloudflare.com/workers/configuration/routing/custom-domains/) · [Workers AI 免费额度](https://developers.cloudflare.com/workers-ai/platform/pricing/)

## 检查

```sh
.venv/bin/python -m unittest discover -s tests -v
cd frontend
npm run build
```

后端测试使用临时数据库。前端构建先检查 Vue 和 TypeScript，再将静态资源写入 frontend/dist。
