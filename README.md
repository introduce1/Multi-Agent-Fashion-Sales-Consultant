# 多智能体的服装销售顾问

一个基于多智能体的服装销售顾问系统，核心围绕“对话协作 + 智能调度”，支持 WebSocket 实时会话、商品搜索与 RAG 知识检索。本文档仅描述当前真实功能与代码结构，不包含未注册或未使用的模块。

## 目录
- 功能特性
- 系统组件
- 项目结构
- 安装与启动
- 配置说明
- API（已注册）
- 常见问题

## 功能特性

- 创新调度架构：融合 LLM 意图分与轻量特征，采用配置化动态门控（阈值/边界/支持数）自动选择主代理与支持代理，支持并行与顺序协作；完全取消强意图硬规则
- 会话内监督：调度器持续检测意图漂移与会话粘性，按阈值自适应切换或保留主代理，提供可靠的回退代理
- 多智能体协同：主/辅角色清晰，支持最多 2 个支持代理；内置穿搭→销售的顺序链路以提升选品体验
- 销售连续对话：推荐后进入满意度询问，加入同理心与澄清引导；自动从用户话语中抽取性别/预算/颜色等需求并二次优化搜索
- 性别/预算感知搜索：对“男士/女士/中性”进行标准化并做结果级过滤，支持价格区间过滤；需求从会话动态注入到搜索参数
- RAG 知识检索：使用本地 JSON 知识库与向量索引，知识智能体即时检索与回答，不依赖后台 CRUD 路由
- 配置驱动演进：`config/settings.py` 中的 `intent_routing` 可调整融合权重、支持阈值与顺序偏好；新增智能体只需在配置与门控中扩展即可
- 实时通信与容错：WebSocket 流式输出，LLM 不可用时降级为基础建议与安全兜底
- 轻量观测：记录协作模式与每代理响应耗时/成功率，便于后续优化

## 部署

### 环境要求
- Python 3.8+
- PostgreSQL 12+ (可选，默认使用SQLite)
- Redis 6+ (可选，用于缓存)

### 快速开始

1. **克隆项目**
```bash
git clone <repository-url>
cd 多智能体的服装销售顾问
```

2. **创建虚拟环境**
```bash
python -m venv venv
source venv/bin/activate  # Linux/Mac
# 或
venv\Scripts\activate     # Windows
```

3. **安装依赖**
```bash
pip install -r requirements.txt
```

4. **配置环境变量**
```bash
cp .env.example .env
# 编辑 .env 文件，配置数据库连接等信息
```

5. **启动后端服务**
```bash
python main.py
# 或使用uvicorn
uvicorn main:app --host 0.0.0.0 --port 8000 --reload
```

6. **访问后端服务**
- API文档: http://localhost:8000/docs
- 健康检查: http://localhost:8000/api/health
- WebSocket: ws://localhost:8000/ws



