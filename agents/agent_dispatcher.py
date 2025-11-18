"""
智能调度器 - 基于GPT-4o的智能体协作和路由系统

主要功能：
1. 智能路由：基于GPT-4o的语义理解进行智能体选择
2. 协作管理：支持多种协作模式的智能体协同工作
3. 会话管理：维护智能化的会话状态和上下文
4. 工作流优化：自动选择最优的协作工作流
5. 性能监控：实时监控和优化智能体性能
"""

import json
import asyncio
import uuid
import logging
from typing import Dict, List, Optional, Any
from dataclasses import dataclass, field
from enum import Enum
from datetime import datetime, timedelta

from .base_agent import BaseAgent, AgentResponse, Message
from .reception_agent import ReceptionAgent
from .sales_agent import SalesAgent
from .order_agent import OrderAgent
from .knowledge_agent import KnowledgeAgent
from .styling_agent import StylingAgent
from services.product_search_service import product_search_service
from config.settings import settings

logger = logging.getLogger(__name__)

# 轻量协作系统：记录简单的性能统计，避免空引用
class _SimpleCollaborationSystem:
    def __init__(self):
        self._agent_perf: Dict[str, Dict[str, Any]] = {}
        self._patterns: Dict[str, int] = {}

    def update_agent_performance(self, agent_id: str, response_time: float, success: bool) -> None:
        perf = self._agent_perf.get(agent_id) or {"count": 0, "avg_response": 0.0, "success": 0}
        c = perf["count"] + 1
        perf["avg_response"] = (perf["avg_response"] * perf["count"] + response_time) / c
        perf["count"] = c
        if success:
            perf["success"] = perf["success"] + 1
        self._agent_perf[agent_id] = perf

    def record_pattern(self, pattern: str) -> None:
        self._patterns[pattern] = self._patterns.get(pattern, 0) + 1

    def get_collaboration_stats(self) -> Dict[str, Any]:
        return {
            "agent_performance": self._agent_perf,
            "patterns": self._patterns,
        }

# 智能体类型枚举
class AgentType(Enum):
    RECEPTION = "reception"
    SALES = "sales"
    ORDER = "order"
    KNOWLEDGE = "knowledge"
    STYLING = "styling"


# 会话状态枚举
class SessionStatus(Enum):
    ACTIVE = "活跃"
    COLLABORATING = "协作中"
    WAITING = "等待中"
    COMPLETED = "已完成"
    ERROR = "异常"


@dataclass
class SmartSession:
    """智能会话管理"""
    user_id: str
    session_id: str
    current_agents: List[str] = field(default_factory=list)
    collaboration_tasks: List[str] = field(default_factory=list)
    task_queue: List[str] = field(default_factory=list)
    context: Dict[str, Any] = field(default_factory=dict)
    conversation_history: List[Dict[str, Any]] = field(default_factory=list)
    start_time: datetime = field(default_factory=datetime.now)
    last_active: datetime = field(default_factory=datetime.now)
    status: SessionStatus = SessionStatus.ACTIVE
    performance_metrics: Dict[str, Any] = field(default_factory=dict)


class SmartAgentDispatcher:
    """智能调度器 - 基于GPT-4o的智能协作系统"""
    
    def __init__(self, llm_client=None):
        # 确保 llm_client 是有效的 LLM 服务对象，否则使用默认服务
        if llm_client is None or not hasattr(llm_client, 'get_agent_response'):
            from agents.base_agent import get_llm_service
            self.llm_client = get_llm_service()
        else:
            self.llm_client = llm_client
        
        self.collaboration_system = _SimpleCollaborationSystem()
        
        # 智能体实例
        self.agents = {
            "reception_agent": ReceptionAgent("reception_agent", llm_client),
            "sales_agent": SalesAgent("sales_agent", llm_client),
            "order_agent": OrderAgent("order_agent", llm_client),
            "knowledge_agent": KnowledgeAgent(llm_client=llm_client, product_search_service=product_search_service),
            "styling_agent": StylingAgent("styling_agent", llm_client, product_search_service=product_search_service)
        }
        
        # 会话管理
        self.sessions: Dict[str, SmartSession] = {}
        
        # 性能统计
        self.stats = {
            "total_messages": 0,
            "successful_collaborations": 0,
            "average_response_time": 0.0,
            "agent_usage": {agent_id: 0 for agent_id in self.agents.keys()},
            "collaboration_patterns": {}
        }
        
        

    async def process_message(self, user_id: str, message: Message) -> AgentResponse:
        """处理用户消息 - 智能协作流程"""
        start_time = datetime.now()
        
        try:
            # 获取或创建会话
            session = self._get_or_create_session(user_id, message.conversation_id)
            
            # 更新会话活跃时间
            session.last_active = datetime.now()
            session.conversation_history.append({
                "timestamp": datetime.now().isoformat(),
                "type": "user_message",
                "content": message.content,
                "metadata": message.metadata
            })
            
            # 分析协作需求
            collaboration_analysis = await self._analyze_collaboration_need(message, session.context)

            collaboration_analysis = self._apply_dynamic_gating(message, collaboration_analysis, session)
            self._update_task_queue(session, collaboration_analysis)
            queue_primary = self._get_next_agent_from_queue(session) or (next((a.get("agent_id") for a in collaboration_analysis.get("recommended_agents", []) if a.get("role") == "primary"), None))
            if queue_primary:
                collaboration_analysis = self._override_primary_with_queue(collaboration_analysis, queue_primary)
            
            collaboration_task = await self._create_collaboration_task(
                analysis=collaboration_analysis,
                message=message,
                session=session
            )
            
            collaboration_result = await self._execute_collaboration_task(collaboration_task)
            
            # 处理协作结果
            self._advance_task_queue(session)
            final_ctx = collaboration_result.get("final_context", {})
            final_ctx["queue_empty"] = len(session.task_queue) == 0
            collaboration_result["final_context"] = final_ctx
            response = self._process_collaboration_result(collaboration_result, session)
            
            # 更新会话状态
            self._update_session_state(session, message, response, collaboration_result)
            
            # 更新性能统计
            response_time = (datetime.now() - start_time).total_seconds()
            self._update_performance_stats(collaboration_result, response_time)
            
            return response
            
        except Exception as e:
            logger.error(f"消息处理失败: {e}")
            return await self._handle_error(user_id, message, str(e))

    def _apply_override_rules(self, message: Message, analysis: Dict[str, Any], session: SmartSession) -> Dict[str, Any]:
        return analysis
        

    def _apply_dynamic_gating(self, message: Message, analysis: Dict[str, Any], session: SmartSession) -> Dict[str, Any]:
        try:
            content = (message.content or "").lower()
            llm_scores = (analysis.get("intent_scores") or {})
            lp = float(llm_scores.get("purchase", 0.0))
            lo = float(llm_scores.get("order", 0.0))
            lk = float(llm_scores.get("knowledge", 0.0))
            ls = float(llm_scores.get("styling", 0.0))

            def local_score(text: str, kws: List[str]) -> float:
                hits = sum(1 for k in kws if k in text)
                return min(1.0, 0.1 + 0.1 * hits)

            sales_core = ["购买", "买", "下单", "价格", "商品", "预算", "链接", "波司登", "羽绒服"]
            styling_core = ["穿搭", "搭配", "风格", "颜色", "场合", "通勤", "约会", "运动", "简约", "复古", "修身", "宽松"]
            order_core = ["订单", "物流", "退货", "退款", "订单号", "发货", "收货", "配送", "售后"]
            knowledge_core = ["材质", "保养", "洗涤", "面料", "质量", "成分", "耐用性"]
            cat_words = ["羽绒服", "外套", "衬衫", "t恤", "卫衣", "毛衣", "牛仔裤", "西装", "连衣裙", "鞋"]
            brand_words = ["波司登", "优衣库", "耐克", "阿迪达斯", "李宁", "北面"]

            has_brand = any(b in content for b in brand_words)
            has_category = any(c in content for c in cat_words) or ("衬衣" in content)
            has_budget = any(w in content for w in ["预算", "价格", "多少钱", "元"])
            has_color = any(w in content for w in ["白色", "黑色", "蓝色", "灰色", "红色", "绿色", "米色", "卡其", "藏青", "白", "黑", "蓝", "灰", "红", "绿"]) 
            has_fit = any(w in content for w in ["修身", "宽松"])
            purchase_markers = ["买", "购买", "想买", "我要买", "下单", "来一件"]
            has_purchase = any(w in content for w in purchase_markers)

            l_sales = 0.4 * local_score(content, sales_core) + 0.2 * (1.0 if has_category else 0.0) + 0.15 * (1.0 if has_brand else 0.0) + 0.25 * (1.0 if has_budget or has_color else 0.0)
            l_styling = 0.6 * local_score(content, styling_core) + 0.1 * (1.0 if has_color else 0.0)
            l_order = 0.8 * local_score(content, order_core)
            l_knowledge = 0.6 * local_score(content, knowledge_core)

            cfg = settings.routing_config.get("intent_routing", {})
            prev_sales_bias = float(cfg.get("prev_agent_bias", {}).get("sales", 0.08))
            prev_styling_bias = float(cfg.get("prev_agent_bias", {}).get("styling", 0.06))
            alpha = float(cfg.get("fusion_alpha", 0.6))
            prev_sales = 1.0 if ("sales_agent" in session.current_agents) else 0.0
            prev_styling = 1.0 if ("styling_agent" in session.current_agents) else 0.0

            purchase_bias = 0.15 if (has_purchase or has_category) else 0.0
            s_sales = min(1.0, alpha * lp + (1 - alpha) * l_sales + prev_sales_bias * prev_sales + purchase_bias)
            s_styling = min(1.0, alpha * ls + (1 - alpha) * l_styling + prev_styling_bias * prev_styling)
            s_order = min(1.0, alpha * lo + (1 - alpha) * l_order)
            s_knowledge = min(1.0, alpha * lk + (1 - alpha) * l_knowledge)

            scores = {
                "sales_agent": s_sales,
                "styling_agent": s_styling,
                "order_agent": s_order,
                "knowledge_agent": s_knowledge,
            }

            primary_id = max(scores.items(), key=lambda x: x[1])[0]
            if primary_id != "order_agent":
                order_hint = local_score(content, order_core) >= 0.2
                if (has_purchase or has_category) and not order_hint:
                    primary_id = "sales_agent"

            support_threshold = float(cfg.get("support_threshold", 0.35))
            support_margin = float(cfg.get("support_margin", 0.25))
            max_support_agents = int(cfg.get("max_support_agents", 2))
            support: List[Dict[str, Any]] = []
            for aid, val in sorted(scores.items(), key=lambda x: x[1], reverse=True):
                if aid == primary_id:
                    continue
                if val >= max(support_threshold, scores[primary_id] - support_margin):
                    support.append({"agent_id": aid, "role": "support", "priority": 2, "parallel": aid != "styling_agent" or primary_id == "sales_agent"})
                if len(support) >= max_support_agents:
                    break
            if any(a.get("agent_id") == "styling_agent" for a in support) is False and (has_color or has_fit):
                support.append({"agent_id": "styling_agent", "role": "support", "priority": 2, "parallel": primary_id == "sales_agent"})

            recommended = [{"agent_id": primary_id, "role": "primary", "priority": 1}] + support
            analysis["recommended_agents"] = recommended
            prefer_seq = bool(cfg.get("prefer_sequential_styling_with_sales", True))
            if prefer_seq and primary_id == "styling_agent" and any(a.get("agent_id") == "sales_agent" for a in support):
                analysis["collaboration_mode"] = "sequential"
                analysis["fallback_agent"] = "sales_agent"
            else:
                analysis["collaboration_mode"] = "consultation"
                analysis["fallback_agent"] = primary_id
            return analysis
        except Exception:
            return analysis

    async def _execute_collaboration_task(self, task: Dict[str, Any]) -> Dict[str, Any]:
        results: List[Dict[str, Any]] = []
        msg_dict = task.get("message", {})
        msg = Message(
            content=msg_dict.get("content"),
            sender_id=msg_dict.get("sender_id"),
            conversation_id=msg_dict.get("conversation_id"),
            message_type=msg_dict.get("message_type"),
            priority=msg_dict.get("priority"),
            metadata=msg_dict.get("metadata"),
        )

        async def _invoke(agent_id: str, role: str) -> Dict[str, Any]:
            agent = self.agents.get(agent_id)
            if not agent:
                return {"agent_id": agent_id, "role": role, "error": "agent_not_found"}
            try:
                resp: AgentResponse = await agent.process_message(msg, context=task.get("context", {}))
                return {
                    "agent_id": agent_id,
                    "role": role,
                    "response": {
                        "content": resp.content,
                        "confidence": resp.confidence,
                        "next_action": resp.next_action,
                        "suggested_agents": resp.suggested_agents,
                        "requires_human": resp.requires_human,
                        "agent_id": resp.agent_id,
                        "metadata": resp.metadata,
                        "intent_type": getattr(resp.intent_type, "value", resp.intent_type),
                        "escalation_reason": resp.escalation_reason,
                        "timestamp": getattr(resp.timestamp, "isoformat", lambda: str(resp.timestamp))()
                    }
                }
            except Exception as e:
                logger.exception(f"代理 {agent_id} 执行失败：{e}")
                return {"agent_id": agent_id, "role": role, "error": str(e)}

        primary_id = task.get("primary_agent")
        support_ids: List[str] = task.get("support_agents", [])
        workflow_type = task.get("workflow_type", "single")

        primary_payload = None
        if primary_id:
            primary_payload = await _invoke(primary_id, role="primary")
            results.append(primary_payload)

        

        if support_ids:
            if workflow_type == "sequential" and primary_payload:
                primary_resp = primary_payload.get("response", {})
                derived_msg = Message(
                    content=primary_resp.get("content", msg.content),
                    sender_id=msg.sender_id,
                    conversation_id=msg.conversation_id,
                    message_type=msg.message_type,
                    priority=msg.priority,
                    metadata={
                        **(msg.metadata or {}),
                        "source_agent": primary_payload.get("agent_id"),
                        "primary_response": primary_resp,
                        "original_message": {
                            "content": msg.content,
                            "sender_id": msg.sender_id,
                            "conversation_id": msg.conversation_id,
                            "message_type": getattr(msg.message_type, "value", msg.message_type),
                            "priority": getattr(msg.priority, "value", msg.priority),
                            "metadata": msg.metadata or {},
                        },
                    },
                )

                async def _invoke_support(aid: str) -> Dict[str, Any]:
                    agent = self.agents.get(aid)
                    if not agent:
                        return {"agent_id": aid, "role": "support", "error": "agent_not_found"}
                    try:
                        resp: AgentResponse = await agent.process_message(derived_msg, context=task.get("context", {}))
                        return {
                            "agent_id": aid,
                            "role": "support",
                            "response": {
                                "content": resp.content,
                                "confidence": resp.confidence,
                                "next_action": resp.next_action,
                                "suggested_agents": resp.suggested_agents,
                                "requires_human": resp.requires_human,
                                "agent_id": resp.agent_id,
                                "metadata": resp.metadata,
                                "intent_type": getattr(resp.intent_type, "value", resp.intent_type),
                                "escalation_reason": resp.escalation_reason,
                                "timestamp": getattr(resp.timestamp, "isoformat", lambda: str(resp.timestamp))()
                            }
                        }
                    except Exception as e:
                        logger.exception(f"支持代理 {aid} 执行失败：{e}")
                        return {"agent_id": aid, "role": "support", "error": str(e)}

                support_results = await asyncio.gather(*[_invoke_support(aid) for aid in support_ids])
                results.extend(support_results)
            else:
                support_results = await asyncio.gather(*[_invoke(aid, role="support") for aid in support_ids])
                results.extend(support_results)

        final_context = task.get("context", {}).copy()
        final_context.update({
            "last_collaboration_results": results,
            "workflow_type": workflow_type,
        })

        return {
            "success": True,
            "task_id": task.get("task_id"),
            "workflow_type": task.get("workflow_type"),
            "results": results,
            "final_context": final_context,
        }

    async def _create_collaboration_task(self, analysis: Dict[str, Any], message: Message, session: SmartSession) -> Dict[str, Any]:
        task_id = f"collab-{uuid.uuid4().hex[:8]}"
        recommended: List[Dict[str, Any]] = analysis.get("recommended_agents", [])
        primary = next((a for a in recommended if a.get("role") == "primary"), None) or {"agent_id": "reception_agent", "role": "primary"}
        supports = [a for a in recommended if a.get("role") == "support" and a.get("agent_id")]
        workflow_type = analysis.get("collaboration_mode") or ("parallel" if supports else "single")
        priority = getattr(message, "priority", None)
        task = {
            "task_id": task_id,
            "workflow_type": workflow_type,
            "primary_agent": primary.get("agent_id") or "reception_agent",
            "support_agents": [a["agent_id"] for a in supports],
            "message": {
                "content": message.content,
                "sender_id": message.sender_id,
                "conversation_id": message.conversation_id,
                "message_type": getattr(message.message_type, "value", message.message_type),
                "priority": getattr(priority, "value", priority) or "medium",
                "metadata": message.metadata or {},
                "timestamp": getattr(message.timestamp, "isoformat", lambda: str(message.timestamp))()
            },
            "context": session.context,
        }
        return task

    async def _analyze_collaboration_need(self, message: Message, context: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        base = {
            "requires_collaboration": False,
            "reason": "",
            "collaboration_mode": "none",
            "recommended_agents": [{"agent_id": "reception_agent", "role": "primary"}],
            "intent_scores": {"purchase": 0.0, "order": 0.0, "knowledge": 0.0, "styling": 0.0},
        }
        if not self.llm_client:
            return base
        try:
            prompt = self._build_collaboration_analysis_prompt(message, context or {})
            resp = await self.llm_client.get_agent_response(
                agent_name="smart_collaboration_system",
                messages=[{"role": "system", "content": "你是负责客户服务协作分析的系统。"}, {"role": "user", "content": prompt}],
                context_info={"agent_type": "system", "task": "collaboration_analysis"}
            )
            content = getattr(resp, "content", None) or (resp["content"] if isinstance(resp, dict) else "")
            if content:
                parsed = self._try_parse_json(content)
                if parsed:
                    return self._validate_collaboration_analysis(parsed, fallback=base)
            return base
        except Exception:
            return base

    def _build_collaboration_analysis_prompt(self, message: Message, context: Dict[str, Any]) -> str:
        ctx = {
            "message": {
                "content": message.content,
                "sender_id": message.sender_id,
                "conversation_id": message.conversation_id,
                "message_type": getattr(message.message_type, "value", message.message_type),
                "priority": getattr(message.priority, "value", message.priority),
                "metadata": message.metadata or {},
            },
            "context": context,
        }
        context_json = json.dumps(ctx, ensure_ascii=False, indent=2)
        return (
            "你是客户服务系统中的协作调度器，任务是判断是否需要让多个代理协作，并给出结构化 JSON 建议。\n\n"
            "请严格输出如下 JSON 结构：\n"
            "{\n"
            "  \"requires_collaboration\": true|false,\n"
            "  \"reason\": \"为什么需要或不需要协作\",\n"
            "  \"collaboration_mode\": \"parallel|sequential|none\",\n"
            "  \"recommended_agents\": [\n"
            "    { \"agent_id\": \"reception_agent|sales_agent|order_agent|knowledge_agent|styling_agent\", \"role\": \"primary|support\" }\n"
            "  ],\n"
            "  \"intent_scores\": { \"purchase\": 0.0-1.0, \"order\": 0.0-1.0, \"knowledge\": 0.0-1.0, \"styling\": 0.0-1.0 }\n"
            "}\n\n"
            f"上下文：\n{context_json}\n"
        )

    def _try_parse_json(self, text: str) -> Optional[Dict[str, Any]]:
        t = text.strip()
        if "{" in t and "}" in t:
            t = t[t.find("{") : t.rfind("}") + 1]
        try:
            return json.loads(t)
        except Exception:
            fixed = self._fix_incomplete_json(t)
            try:
                return json.loads(fixed)
            except Exception:
                return None

    def _fix_incomplete_json(self, text: str) -> str:
        opens = text.count("{") - text.count("}")
        if opens > 0:
            text += "}" * opens
        quotes = text.count('"')
        if quotes % 2 == 1:
            text += '"'
        return text

    def _validate_collaboration_analysis(self, data: Dict[str, Any], fallback: Dict[str, Any]) -> Dict[str, Any]:
        try:
            requires = bool(data.get("requires_collaboration", False))
            mode = data.get("collaboration_mode") or ("parallel" if requires else "none")
            agents = data.get("recommended_agents") or []
            if not isinstance(agents, list):
                agents = []
            normalized = []
            for a in agents:
                if not isinstance(a, dict):
                    continue
                aid = a.get("agent_id") or a.get("id")
                role = a.get("role") or ("primary" if not normalized else "support")
                if aid:
                    normalized.append({"agent_id": str(aid), "role": role})
            intent_raw = data.get("intent_scores") or {}
            intent_scores = {}
            for k in ["purchase", "order", "knowledge", "styling"]:
                try:
                    v = float(intent_raw.get(k, 0.0))
                except Exception:
                    v = 0.0
                intent_scores[k] = max(0.0, min(1.0, v))
            if not normalized:
                normalized = [{"agent_id": "reception_agent", "role": "primary"}]
            return {
                "requires_collaboration": requires,
                "reason": data.get("reason") or "",
                "collaboration_mode": mode,
                "recommended_agents": normalized,
                "intent_scores": intent_scores,
            }
        except Exception:
            return fallback

    def _update_task_queue(self, session: SmartSession, analysis: Dict[str, Any]) -> None:
        try:
            primary = next((a.get("agent_id") for a in (analysis.get("recommended_agents") or []) if a.get("role") == "primary"), None)
            if primary:
                if not session.task_queue or session.task_queue[0] != primary:
                    if primary not in session.task_queue:
                        session.task_queue.append(primary)
        except Exception:
            pass

    def _get_next_agent_from_queue(self, session: SmartSession) -> Optional[str]:
        try:
            return session.task_queue[0] if session.task_queue else None
        except Exception:
            return None

    def _advance_task_queue(self, session: SmartSession) -> None:
        try:
            if session.task_queue:
                session.task_queue.pop(0)
        except Exception:
            pass

    def _override_primary_with_queue(self, analysis: Dict[str, Any], primary_id: str) -> Dict[str, Any]:
        try:
            rec = analysis.get("recommended_agents", []) or []
            others = [a for a in rec if a.get("agent_id") != primary_id]
            new_rec = [{"agent_id": primary_id, "role": "primary", "priority": 1}] + [
                {**a, "role": "support", "priority": max(2, a.get("priority", 2))} for a in others
            ]
            analysis["recommended_agents"] = new_rec
            return analysis
        except Exception:
            return analysis

    def _get_or_create_session(self, user_id: str, session_id: str) -> SmartSession:
        """获取或创建智能会话"""
        session_key = f"{user_id}_{session_id}"
        
        if session_key not in self.sessions:
            self.sessions[session_key] = SmartSession(
                user_id=user_id,
                session_id=session_id
            )
        
        return self.sessions[session_key]

    def _process_collaboration_result(self, collaboration_result: Dict[str, Any], session: SmartSession) -> AgentResponse:
        """处理协作结果"""
        if not collaboration_result.get("success", False):
            return AgentResponse(
                content="抱歉，处理您的请求时遇到了问题，请稍后重试。",
                agent_id="system",
                confidence=0.5,
                next_action="retry",
                metadata={"error": True, "collaboration_result": collaboration_result}
            )
        
        results = collaboration_result.get("results", [])
        if not results:
            return AgentResponse(
                content="抱歉，没有找到合适的处理方式。",
                agent_id="system",
                confidence=0.3,
                next_action="clarify"
            )
        
        # 获取主要结果。默认取 primary 角色；在穿搭→销售的顺序协作中，保持穿搭为主展示，销售作为补充。
        primary_result = None
        for result in results:
            if result.get("role") == "primary":
                primary_result = result
                break

        # 在没有明确primary时，保持默认选择，不再用支持结果覆盖
        
        if not primary_result:
            primary_result = results[-1]  # 使用最后一个结果
        
        # 处理主响应，兼容对象或字典
        primary_resp = primary_result.get("response")
        if isinstance(primary_resp, AgentResponse):
            base_content = primary_resp.content or "处理完成"
            base_confidence = primary_resp.confidence or 0.8
            base_next_action = primary_resp.next_action or "continue"
            base_metadata = primary_resp.metadata or {}
            base_requires_human = primary_resp.requires_human
            base_suggested_agents = getattr(primary_resp, "suggested_agents", []) or []
            base_intent_type = getattr(primary_resp, "intent_type", None)
            base_escalation_reason = getattr(primary_resp, "escalation_reason", None)
        else:
            primary_dict = primary_resp or {}
            base_content = primary_dict.get("content", "处理完成")
            base_confidence = primary_dict.get("confidence", 0.8)
            base_next_action = primary_dict.get("next_action", "continue")
            base_metadata = primary_dict.get("metadata", {})
            base_requires_human = primary_dict.get("requires_human", False)
            base_suggested_agents = primary_dict.get("suggested_agents", [])
            base_intent_type = primary_dict.get("intent_type")
            base_escalation_reason = primary_dict.get("escalation_reason")

        # 如果有多个智能体参与，默认不把辅助智能体内容拼接到主文本中
        # 改为将辅助信息放入 metadata，便于前端按需展示，避免混乱话术
        support_contents = []
        if len(results) > 1:
            for result in results:
                if result != primary_result:
                    resp = result.get("response")
                    if isinstance(resp, AgentResponse):
                        response_content = resp.content or ""
                    else:
                        response_content = (resp or {}).get("content", "")
                    if response_content:
                        support_contents.append({
                            "agent_id": result.get("agent_id", "unknown"),
                            "content": response_content
                        })

        

        response = AgentResponse(
            content=base_content,
            agent_id=primary_result.get("agent_id", "system"),
            confidence=base_confidence,
            next_action=base_next_action,
            requires_human=base_requires_human,
            suggested_agents=base_suggested_agents,
            intent_type=base_intent_type,
            escalation_reason=base_escalation_reason,
            metadata={
                **base_metadata,
                "collaboration_info": {
                    "task_id": collaboration_result.get("task_id"),
                    "workflow_type": collaboration_result.get("workflow_type"),
                    "participating_agents": [r.get("agent_id") for r in results],
                    "collaboration_success": True,
                    "support_contents": support_contents
                }
            }
        )
        
        # 添加 current_agent 属性
        response.current_agent = primary_result.get("agent_id", "system")
        
        # 如果主响应建议转接某智能体，记录到会话上下文以便下轮用户确认时强制路由
        

        try:
            fc = collaboration_result.get("final_context", {})
            qe = bool(fc.get("queue_empty"))
            follow_up = "\n\n如果您还有其他需求，例如购买推荐或订单查询，请直接告诉我。"
            response.content = f"{response.content}{follow_up}"
            if qe:
                response.content = f"{response.content}\n\n感谢光顾，随时欢迎再来咨询。"
        except Exception:
            pass
        return response

    def _update_session_state(self, session: SmartSession, message: Message, response: AgentResponse, collaboration_result: Dict[str, Any]):
        """更新会话状态"""
        # 更新当前活跃的智能体
        participating_agents = [r.get("agent_id") for r in collaboration_result.get("results", [])]
        session.current_agents = participating_agents
        
        # 添加协作任务ID
        task_id = collaboration_result.get("task_id")
        if task_id and task_id not in session.collaboration_tasks:
            session.collaboration_tasks.append(task_id)
        
        # 更新上下文
        final_context = collaboration_result.get("final_context", {})
        session.context.update(final_context)
        
        # 记录响应
        session.conversation_history.append({
            "timestamp": datetime.now().isoformat(),
            "type": "agent_response",
            "agent_id": response.agent_id,
            "content": response.content,
            "collaboration_info": collaboration_result
        })
        
        # 更新性能指标
        if "performance_metrics" not in session.performance_metrics:
            session.performance_metrics = {
                "total_interactions": 0,
                "successful_collaborations": 0,
                "agent_switches": 0,
                "average_satisfaction": 0.0
            }
        
        session.performance_metrics["total_interactions"] += 1
        if collaboration_result.get("success"):
            session.performance_metrics["successful_collaborations"] += 1

    def _update_performance_stats(self, collaboration_result: Dict[str, Any], response_time: float):
        """更新性能统计"""
        self.stats["total_messages"] += 1
        
        # 更新平均响应时间
        total_time = self.stats["average_response_time"] * (self.stats["total_messages"] - 1) + response_time
        self.stats["average_response_time"] = total_time / self.stats["total_messages"]
        
        # 更新智能体使用统计
        for result in collaboration_result.get("results", []):
            agent_id = result.get("agent_id")
            if agent_id in self.stats["agent_usage"]:
                self.stats["agent_usage"][agent_id] += 1
        
        # 更新协作成功率
        if collaboration_result.get("success"):
            self.stats["successful_collaborations"] += 1
        
        # 记录协作模式
        workflow_type = collaboration_result.get("workflow_type", "unknown")
        if workflow_type not in self.stats["collaboration_patterns"]:
            self.stats["collaboration_patterns"][workflow_type] = 0
        self.stats["collaboration_patterns"][workflow_type] += 1
        try:
            self.collaboration_system.record_pattern(workflow_type)
        except Exception:
            pass
        
        # 更新智能体性能
        for result in collaboration_result.get("results", []):
            agent_id = result.get("agent_id")
            if agent_id:
                try:
                    self.collaboration_system.update_agent_performance(
                        agent_id=agent_id,
                        response_time=response_time,
                        success=collaboration_result.get("success", False)
                    )
                except Exception:
                    pass

    async def _handle_error(self, user_id: str, message: Message, error: str) -> AgentResponse:
        """处理错误情况"""
        logger.error(f"用户 {user_id} 消息处理错误: {error}")
        
        # 尝试使用接待智能体作为备用
        try:
            reception_agent = self.agents.get("reception_agent")
            if reception_agent:
                return await reception_agent.process_message(message, {})
        except Exception as e:
            logger.error(f"备用处理也失败: {e}")
        
        return AgentResponse(
            content="抱歉，系统暂时遇到问题，请稍后重试或联系人工客服。",
            agent_id="system",
            confidence=0.1,
            next_action="human_handoff",
            metadata={"error": True, "error_message": error}
        )

    def get_session_info(self, user_id: str, session_id: str) -> Optional[Dict[str, Any]]:
        """获取会话信息"""
        session_key = f"{user_id}_{session_id}"
        session = self.sessions.get(session_key)
        
        if not session:
            return None
        
        return {
            "user_id": session.user_id,
            "session_id": session.session_id,
            "current_agents": session.current_agents,
            "collaboration_tasks": session.collaboration_tasks,
            "status": session.status.value,
            "start_time": session.start_time.isoformat(),
            "last_active": session.last_active.isoformat(),
            "total_interactions": len(session.conversation_history),
            "performance_metrics": session.performance_metrics,
            "context_summary": {
                "keys": list(session.context.keys()),
                "size": len(session.context)
            }
        }

    def get_system_stats(self) -> Dict[str, Any]:
        """获取系统统计信息"""
        collaboration_stats = self.collaboration_system.get_collaboration_stats()
        
        success_rate = 0.0
        if self.stats["total_messages"] > 0:
            success_rate = self.stats["successful_collaborations"] / self.stats["total_messages"]
        
        # 构建智能体信息（供管理与能力路由使用）
        agents_info: Dict[str, Any] = {}
        for agent_id, agent in self.agents.items():
            try:
                capabilities = agent.get_capabilities()
            except Exception:
                capabilities = []
            # 统一为“运行中/异常”状态（空闲与处理中都视为运行中）
            try:
                status_str = "异常" if getattr(agent, "status", None) == getattr(agent, "AgentStatus", None).ERROR else "运行中"
            except Exception:
                status_str = "运行中"
            agents_info[agent_id] = {
                "agent_id": agent_id,
                "name": agent_id.replace("_", " ").title(),
                "type": getattr(agent, "agent_type", "unknown"),
                "status": status_str,
                "capabilities": capabilities,
                "usage_count": self.stats.get("agent_usage", {}).get(agent_id, 0),
                "success_rate": 0.0,
                "average_confidence": 0.0,
                "last_active": None
            }

        routing_info = {
            "rules": []
        }

        return {
            "dispatcher_stats": {
                **self.stats,
                "success_rate": success_rate,
                "active_sessions": len(self.sessions),
                "total_agents": len(self.agents)
            },
            "collaboration_stats": collaboration_stats,
            "agents": agents_info,
            "routing": routing_info,
            "agent_health": {
                agent_id: {
                    "available": agent is not None,
                    "type": type(agent).__name__
                }
                for agent_id, agent in self.agents.items()
            }
        }

    def get_agent_status(self) -> Dict[str, Any]:
        """获取智能体运行状态（供健康与分析接口使用）"""
        status_map: Dict[str, Any] = {}
        for agent_id, agent in self.agents.items():
            try:
                status_str = "异常" if getattr(agent, "status", None) == getattr(agent, "AgentStatus", None).ERROR else "运行中"
            except Exception:
                status_str = "运行中"
            status_map[agent_id] = {
                "状态": status_str,
                "类型": getattr(agent, "agent_type", "unknown")
            }
        return status_map

    def get_performance_report(self) -> Dict[str, Any]:
        """获取性能报告（供统计分析接口使用）"""
        try:
            total_requests = int(self.stats.get("total_messages", 0))
            active_sessions = len(self.sessions)
            agent_usage = dict(self.stats.get("agent_usage", {}))
            # 可扩展的附加指标
            average_response_time = float(self.stats.get("average_response_time", 0.0))
            successful = int(self.stats.get("successful_collaborations", 0))
            success_rate = (successful / total_requests) if total_requests > 0 else 0.0
            return {
                "总请求数": total_requests,
                "活跃会话数": active_sessions,
                "智能体使用统计": agent_usage,
                "平均响应时间": average_response_time,
                "成功率": success_rate
            }
        except Exception:
            # 防御性返回最小结构
            return {
                "总请求数": self.stats.get("total_messages", 0),
                "活跃会话数": len(self.sessions),
                "智能体使用统计": self.stats.get("agent_usage", {})
            }

    async def cleanup_inactive_sessions(self, inactive_hours: int = 24) -> int:
        """清理非活跃会话"""
        cutoff_time = datetime.now() - timedelta(hours=inactive_hours)
        inactive_sessions = []
        
        for session_key, session in self.sessions.items():
            if session.last_active < cutoff_time:
                inactive_sessions.append(session_key)
        
        for session_key in inactive_sessions:
            del self.sessions[session_key]
        
        logger.info(f"清理了 {len(inactive_sessions)} 个非活跃会话")
        return len(inactive_sessions)

    def reset_stats(self):
        """重置统计信息"""
        self.stats = {
            "total_messages": 0,
            "successful_collaborations": 0,
            "average_response_time": 0.0,
            "agent_usage": {agent_id: 0 for agent_id in self.agents.keys()},
            "collaboration_patterns": {}
        }
        logger.info("统计信息已重置")


# 保持向后兼容性
AgentDispatcher = SmartAgentDispatcher

