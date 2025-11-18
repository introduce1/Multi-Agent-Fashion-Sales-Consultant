"""
知识智能体 - 基于GPT-4o的服装知识咨询系统

主要功能：
1. 服装面料知识介绍和咨询
2. 衣物保养和护理指导
3. 服装材质特性说明
4. 洗涤护理建议
5. 服装相关问题智能解答
"""

import json
import logging
from services.rag_service import rag_service
from typing import Dict, List, Optional, Any

from .base_agent import BaseAgent, AgentResponse, Message

logger = logging.getLogger(__name__)

# 系统提示词 - 让GPT-4o发挥专业知识能力
KNOWLEDGE_SYSTEM_PROMPT = """你是一个专业的服装知识顾问，专注于服装面料、护理和材质相关的知识咨询。

## 核心职责：
1. 面料知识介绍：特性、优缺点、适用场合与季节
2. 护理指导：洗涤、保养、收纳与去污建议
3. 材质识别：不同材质的特点与差异
4. 知识解答：回答服装相关的专业问题
5. 材质建议：结合需求给出面料与材质选择建议

## 专业原则：
- 提供准确、实用的服装知识
- 用通俗易懂的语言解释专业概念
- 结合用户的实际使用场景给出建议
- 考虑不同季节、气候和个人需求
- 不进行任何路由或转接判断，专注知识咨询

## 回答风格：
- 专业而友好，像一个经验丰富的服装顾问
- 提供具体、可操作的建议
- 适当举例说明，便于理解
- 主动、礼貌地澄清需求以提高回答精度
"""


class KnowledgeAgent(BaseAgent):
    """知识智能体 - 专业的服装知识咨询顾问"""
    
    def __init__(self, llm_client=None, product_search_service=None):
        super().__init__("knowledge_agent", "knowledge", llm_client)
        self.product_search_service = product_search_service
        self.capabilities = [
            "服装面料知识介绍",
            "衣物保养护理指导", 
            "材质特性说明",
            "洗涤护理建议",
            "服装知识问答",
            "面料选择建议"
        ]
        
        # 简化的关键词匹配（仅作为备用）
        self.keywords = [
            "面料", "材质", "保养", "洗涤", "护理", "材料", "成分", "清洁",
            "棉质", "丝绸", "羊毛", "亚麻", "聚酯", "尼龙", "氨纶", "羊绒",
            "牛仔布", "皮革", "洗衣", "晾晒", "熨烫", "收纳", "去污", "防皱"
        ]

    async def process_message(self, message: Message, context: Dict[str, Any] = None) -> AgentResponse:
        """处理用户消息 - 智能知识咨询"""
        try:
            rag_ctx = await rag_service.get_agent_context("knowledge", message.content)
            ctx = dict(context or {})
            ctx["rag_context"] = rag_ctx
            knowledge_prompt = self._build_knowledge_prompt(message, ctx)
            
            # 使用GPT-4o进行智能分析和回答
            response_content = await self._generate_knowledge_response(knowledge_prompt)
            
            # 解析响应
            parsed_response = self._parse_response(response_content)
            
            # 统一使用RAG上下文，不再进行规则或外部搜索
            
            # 更新对话记忆
            self._update_conversation_memory(message, parsed_response, context or {})
            
            return AgentResponse(
                content=parsed_response.get("content", "我会尽力为您提供专业的服装知识建议。"),
                agent_id=self.agent_id,
                confidence=parsed_response.get("confidence", 0.8),
                next_action=parsed_response.get("next_action", "continue"),
                metadata={
                    "knowledge_type": parsed_response.get("knowledge_type", "general"),
                    "topics_covered": parsed_response.get("topics_covered", []),
                    "suggestions": parsed_response.get("suggestions", []),
                    "related_questions": parsed_response.get("related_questions", []),
                    "recommended_products": parsed_response.get("recommended_products", [])  # 新增商品推荐
                }
            )
            
        except Exception as e:
            logger.error(f"知识智能体处理消息失败: {e}")
            return AgentResponse(
                content="抱歉，我在处理您的问题时遇到了困难。请重新描述您想了解的服装知识问题，我会尽力为您解答。",
                agent_id=self.agent_id,
                confidence=0.3,
                next_action="retry"
            )

    def _build_knowledge_prompt(self, message: Message, context: Dict[str, Any]) -> str:
        """构建知识咨询提示词（输出为纯自然语言，禁止JSON/代码块）"""
        # 获取对话历史
        conversation_history = context.get("conversation_history", [])
        history_text = ""
        if conversation_history:
            recent_history = conversation_history[-3:]  # 最近3轮对话
            history_text = "\n".join([
                f"用户: {h.get('user', '')}\n助手: {h.get('assistant', '')}" 
                for h in recent_history if h.get('user') and h.get('assistant')
            ])
        
        rag_text = context.get("rag_context") or ""
        prompt = f"""
作为专业的服装知识顾问，请提供清晰、实用的自然语言回答，不涉及调度或转接。

用户问题：{message.content}

{f"对话历史：{history_text}" if history_text else ""}

{f"参考知识库：\n{rag_text}" if rag_text else ""}

## 输出要求：
- 使用纯自然语言，不要输出任何JSON或代码块（禁止```json```）。
- 结构化但自然：
  1) 简短总结用户意图；
  2) 核心知识点（要点式，2-5条）；
  3) 场景化建议（可操作步骤或注意事项，3-6条）；
  4) 若需更多信息，礼貌提出1-2个澄清问题；
- 用通俗易懂的语言解释专业概念，避免过度术语。
"""
        return prompt

    async def _generate_knowledge_response(self, prompt: str) -> str:
        """使用GPT-4o生成知识回答"""
        if not self.llm_client:
            return self._fallback_knowledge_response()
        
        try:
            messages = [
                {"role": "system", "content": KNOWLEDGE_SYSTEM_PROMPT},
                {"role": "user", "content": prompt}
            ]
            
            # 使用统一的智能体响应接口，自动选择模型并返回文本内容
            llm_response = await self.llm_client.get_agent_response(
                agent_name=self.agent_id,
                messages=messages,
                context_info={"agent_type": "knowledge"}
            )
            return llm_response.content or self._fallback_knowledge_response()
            
        except Exception as e:
            logger.error(f"GPT-4o知识回答生成失败: {e}")
            return self._fallback_knowledge_response()

    def _fallback_knowledge_response(self) -> str:
        """备用知识回答（自然语言，无JSON）"""
        return (
            "我是专业的服装知识顾问，可以为您介绍面料特性、护理方法与材质知识。"
            "请告诉我您想了解的具体内容（如某种面料的优缺点、洗涤注意事项、收纳保养等），"
            "我会用通俗易懂的语言给出可操作的建议。"
        )

    def _parse_response(self, response_content: str) -> Dict[str, Any]:
        """解析响应：剔除代码块/JSON，输出纯自然语言内容"""
        try:
            cleaned = response_content.strip()

            # 移除任意位置的三引号代码块（包括```json```）
            while True:
                start = cleaned.find("```")
                if start == -1:
                    break
                end = cleaned.find("```", start + 3)
                if end == -1:
                    # 无闭合，移除起始标记以避免残留
                    cleaned = cleaned[:start] + cleaned[start + 3:]
                    break
                cleaned = (cleaned[:start] + cleaned[end + 3:]).strip()

            cleaned = cleaned.replace("**", "")
            # 返回自然语言内容
            return {
                "content": cleaned,
                "confidence": 0.8,
                "knowledge_type": "general",
                "topics_covered": ["服装知识"],
                "suggestions": [],
                "related_questions": [],
                "next_action": "continue"
            }

        except Exception:
            return {
                "content": response_content.replace("**", ""),
                "confidence": 0.7,
                "knowledge_type": "general",
                "topics_covered": ["服装知识"],
                "suggestions": [],
                "related_questions": [],
                "next_action": "continue"
            }

    def can_handle(self, message: Message) -> bool:
        """判断是否能处理该消息 - 关键词匹配"""
        content = message.content.lower()
        return any(keyword in content for keyword in self.keywords)

    

    def _update_conversation_memory(self, message: Message, response: Dict[str, Any], context: Dict[str, Any]):
        """更新对话记忆"""
        if "conversation_history" not in context:
            context["conversation_history"] = []
        
        context["conversation_history"].append({
            "user": message.content,
            "assistant": response.get("content", ""),
            "knowledge_type": response.get("knowledge_type", "general"),
            "topics": response.get("topics_covered", [])
        })
        
        # 保持最近10轮对话
        if len(context["conversation_history"]) > 10:
            context["conversation_history"] = context["conversation_history"][-10:]

    def get_system_prompt(self) -> str:
        """获取智能体的系统提示词"""
        return KNOWLEDGE_SYSTEM_PROMPT

    def get_capabilities(self) -> List[str]:
        """获取智能体的核心能力列表"""
        return self.capabilities


# 创建知识智能体的工厂函数
def create_knowledge_agent(llm_client: Any = None, product_search_service: Any = None) -> KnowledgeAgent:
    """创建知识智能体实例"""
    return KnowledgeAgent(llm_client, product_search_service)


__all__ = ["KnowledgeAgent", "create_knowledge_agent"]