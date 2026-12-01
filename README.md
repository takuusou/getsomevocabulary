# getsomevocabulary

免注册的雅思词汇练习网站。 [在线使用](https://getsomevocabulary.com/)

## 本地运行

需要 Python 3.11+ 和 Node.js 22.12+。

克隆仓库并启动后端：

```sh
git clone https://github.com/takuusou/getsomevocabulary.git
cd getsomevocabulary
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m uvicorn backend.main:app --host 127.0.0.1 --port 8786
```

另开终端，从仓库根目录启动前端：

```sh
cd frontend
npm ci --include=optional --ignore-scripts --no-audit
npm run dev
```

## 使用

打开 [http://127.0.0.1:5186](http://127.0.0.1:5186/)，填写称呼，选择词数后点击「学习今日词汇」。完成练习后自动打卡，可从首页日历回顾。

首次本地启动载入 60 个示例词，使用本地阅读材料。 [词库与例句来源](data/SOURCES.md)
