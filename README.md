# getsomevocabulary · 雅思词汇练习

自选每日词数，用卡片、词汇测试和阅读练习备考雅思。填写称呼即可开始。

[在线体验：getsomevocabulary.com](https://getsomevocabulary.com/)

## 安装与启动

需要 Python 3.11+ 和 Node.js 22.12+。

克隆仓库，在第一个终端启动后端：

```sh
git clone https://github.com/takuusou/getsomevocabulary.git
cd getsomevocabulary
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m uvicorn backend.main:app --host 127.0.0.1 --port 8786
```

在第二个终端进入仓库，启动前端：

```sh
cd getsomevocabulary/frontend
npm ci --include=optional --ignore-scripts --no-audit
npm run dev
```

## 使用方法

浏览器打开 [http://127.0.0.1:5186](http://127.0.0.1:5186/)，填写称呼，选择词数，点击「学习今日词汇」。完成后自动打卡，点击首页日历可回顾。

首次本地启动载入 60 个示例词，使用本地阅读材料。 [词库与例句来源](data/SOURCES.md)
