# 🩻 AI 医学影像报告生成系统

> 小学期课程项目 · 基于 LangGraph 多 Agent 协作 + 通义千问 Qwen-VL 多模态大模型的医学影像结构化报告生成演示系统。

🔗 **在线演示页：** <https://ameng2005yzy.github.io/xiaoxueqi-medical-ai/>

⚠️ **本项目仅用于教学与技术演示，输出结果不构成任何医疗诊断意见，禁止用于临床。**

---

## ✨ 功能特性

- **多 Agent 协作工作流**：影像读取 → 调度 → 多模态诊断 → 报告撰写 → 质控复核，由 LangGraph 编排、可循环退回。
- **一站式 Web 服务**：FastAPI 提供影像上传、报告生成、历史记录、医生审核、报告导出等接口。
- **账号体系**：患者 / 医生双角色注册登录，手机验证码模拟校验，报告状态流转（`pending` → `approved`）。
- **数据持久化**：默认 SQLite 开箱即用，也支持 MySQL。
- **纯前端演示页**：单文件 HTML，无需构建工具即可上传影像并查看结构化报告。

## 🧠 系统架构

```mermaid
flowchart LR
    A[上传影像] --> B[Agent1 影像员<br/>读图 + Base64 编码]
    B --> C[Agent2 调度员]
    C --> D[Agent3 诊断官<br/>Qwen-VL 多模态分析]
    D --> E[Agent4 报告员<br/>生成报告草稿]
    E --> F[Agent5 质控员<br/>风险词审核]
    F -->|不通过| E
    F -->|通过| G[返回结构化报告]
```

每个 Agent 共享一个 `AgentState`（`image_path`、`findings`、`diagnosis`、`draft_report`、`next_step` 等字段），通过条件边决定是继续循环还是结束。

## 📁 目录结构

```
.
├── main.py              # FastAPI 应用 + LangGraph 工作流装配（新增 /api/generate 接口）
├── api.py               # 完整业务接口：注册登录、报告生成、历史、审核、导出、搜索
├── agents.py            # 5 个 Agent 的具体实现（含 Qwen-VL 调用）
├── state.py             # AgentState 类型定义
├── database.py          # SQLAlchemy 模型与数据库初始化
├── frontend/
│   ├── index.html       # 影像上传 / 报告生成演示页
│   └── template.h5.html # uni-app H5 模板（历史文件，需配合 uni-app 工程构建）
├── docs/index.html      # GitHub Pages 演示页
├── requirements.txt
└── .env.example
```

## 🚀 快速开始

```bash
# 1. 安装依赖
python -m venv .venv
# Windows: .venv\Scripts\activate    macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt

# 2. 配置环境变量（二选一）
copy .env.example .env      # 然后填写 DASHSCOPE_API_KEY
# 或 Windows PowerShell：$env:DASHSCOPE_API_KEY="sk-xxxxxx"

# 3. 启动服务（api.py 为完整业务入口）
uvicorn api:api --host 0.0.0.0 --port 8000 --reload
# 只想跑最简生成流程：uvicorn main:app --port 8000
```

启动后打开 `frontend/index.html`，在页面顶部填写后端地址（默认 `http://127.0.0.1:8000`）即可上传影像生成报告。接口文档见 <http://127.0.0.1:8000/docs>。

## ⚙️ 环境变量

| 变量 | 必填 | 说明 |
| --- | --- | --- |
| `DASHSCOPE_API_KEY` | 是 | 阿里云百炼 DashScope 密钥，用于调用 Qwen-VL |
| `DATABASE_URL` | 否 | 默认 `sqlite:///./medical_reports.db`；MySQL 示例 `mysql+pymysql://user:pwd@localhost:3306/medical_reports?charset=utf8mb4` |
| `QWEN_VL_MODEL` | 否 | 视觉模型名，默认 `qwen3-vl-plus` |

## 🔌 主要接口

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| POST | `/api/register` | 患者 / 医生注册 |
| POST | `/api/login` | 登录并返回 token |
| POST | `/api/generate` | Base64 影像 + 病历号 → 生成报告 |
| POST | `/generate_report` | 表单上传影像 → 生成报告（旧版接口，保留兼容） |
| GET | `/api/history` | 患者查看审核通过的报告 |
| GET | `/api/patients` | 医生查看患者列表 |
| POST | `/api/reports/{id}/review` | 医生审核报告 |
| GET | `/api/reports/{id}/export` | 导出报告文件 |
| GET | `/api/search` | 按病历号 / 姓名 / DICOM 序列号搜索 |

## 🧪 演示账号

首次启动会自动写入两个账号（数据为空时）：

- 医生：`13800138000` / `12345678`
- 患者：`13900139000` / `12345678`

## 🔐 安全说明

- 所有密钥与数据库连接串均通过环境变量读取，仓库中不含任何真实密钥。
- **已知待改进**：账号密码目前为明文存储、token 为拼接字符串，仅适合教学演示；若要真实使用，请改为哈希存储（如 `passlib`）+ JWT。

## 📄 免责声明

本项目为课程作业与技术演示，模型输出可能包含错误或幻觉，**不可用于真实医疗诊断、治疗决策**。任何影像数据请勿上传至公开环境。

## 🗺️ 后续计划

- [ ] 密码哈希与 JWT 鉴权
- [ ] 报告模板可配置、支持 PDF 规范化导出
- [ ] 接入 DICOM 解析，支持真实序列读取
- [ ] 增加单元测试与 CI
