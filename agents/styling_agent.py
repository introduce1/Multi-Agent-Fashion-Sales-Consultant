"""
穿搭智能体 - 基于GPT-4o的智能服装搭配顾问

主要功能：
1. 个性化穿搭建议和搭配方案
2. 身材分析和服装推荐
3. 场合着装指导
4. 色彩搭配建议
5. 风格定位和形象设计
"""

import json
import logging
from typing import Dict, List, Optional, Any

from .base_agent import BaseAgent, AgentResponse, Message
from services.rag_service import rag_service

logger = logging.getLogger(__name__)

# 系统提示词 - 让GPT-4o发挥专业搭配能力
STYLING_SYSTEM_PROMPT = """你是一个专业的服装搭配顾问，专注于通过自然聊天理解用户偏好并给出个性化穿搭建议。

核心职责：
1. 个性化搭配：结合身材、肤色、年龄、职业等特点定制建议
2. 场合着装：针对工作、约会、聚会、旅行等场景提供搭配
3. 风格定位：帮助找到适合的穿衣风格（简约、休闲、职业、复古等）
4. 色彩搭配：考虑肤色与季节，给出配色建议
5. 身材优化：扬长避短的版型与组合

原则：
- 以用户实际情况为出发点，提供实用且可操作的建议
- 通过聊天自然地收集偏好，不进行任何路由或转接判断
- 保持自然语言输出，结合知识检索信息增强专业性
- 鼓励用户发展个人风格，增强自信

回答风格：
- 专业亲切、结构清晰，提供理由与替代选项
- 主动而礼貌地提出澄清问题（性别、场合、季节/气候、预算、面料偏好、色彩、身材关注点、风格喜好）
"""


class StylingAgent(BaseAgent):
    """穿搭智能体 - 专业的服装搭配顾问"""
    
    def __init__(self, agent_id: str = "styling_agent", llm_client=None, product_search_service=None, config: Dict[str, Any] = None):
        super().__init__(agent_id, "styling", llm_client, config)
        self.product_search_service = product_search_service
        self.capabilities = [
            "个性化穿搭建议",
            "场合着装指导",
            "身材分析和优化",
            "色彩搭配建议",
            "风格定位指导",
            "服装单品推荐",
            "整体形象设计"
        ]
        # 简化的关键词匹配（仅作为备用），扩展常见风格/场景偏好
        self.keywords = [
            "搭配", "穿搭", "怎么穿", "穿什么", "搭什么",
            "显瘦", "显高", "身材", "体型", "风格", "时尚", "潮流",
            "约会", "上班", "聚会", "旅行", "婚礼", "面试",
            "颜色", "色彩", "配色", "肤色", "显白", "气质", "形象",
            "休闲", "通勤", "正式", "简约", "复古", "法式", "韩系", "日系",
            "商务", "度假", "户外", "运动", "学院风", "街头", "极简"
        ]

    def get_system_prompt(self) -> str:
        return """你是专业的时尚穿搭顾问，专注通过聊天理解偏好并输出自然语言建议。请在对话中礼貌地询问并整理用户偏好（性别、场合、季节/气候、预算、面料、色彩、身材关注点、风格），结合知识检索结果给出清晰可操作的穿搭方案。"""

    def get_capabilities(self) -> List[str]:
        """获取穿搭智能体的核心能力"""
        return [
            "个性化穿搭建议",
            "场合着装指导", 
            "身材分析和优化",
            "色彩搭配建议",
            "风格定位指导",
            "服装单品推荐",
            "整体形象设计",
            "搭配商品推荐"
        ]
        

    async def process_message(self, message: Message, context: Dict[str, Any] = None) -> AgentResponse:
        """处理用户消息 - 智能穿搭建议"""
        try:
            rag_ctx = await rag_service.get_agent_context("styling", message.content)
            ctx = dict(context or {})
            ctx["rag_context"] = rag_ctx
            styling_prompt = self._build_styling_prompt(message, ctx)
            
            # 使用GPT-4o进行智能分析和建议
            response_content = await self._generate_styling_response(styling_prompt)
            
            # 解析响应
            parsed_response = self._parse_response(response_content)

            # 移除自动商品搜索与附加逻辑，改由销售智能体在顺序协作中完成
            # 现在穿搭智能体仅输出专业的穿搭建议与搭配思路，不再直接追加商品列表。
            
            # 更新对话记忆
            self._update_conversation_memory(message, parsed_response, context or {})
            
            return AgentResponse(
                content=parsed_response.get("content", "我会为您提供专业的穿搭建议，让您更加自信美丽。"),
                agent_id=self.agent_id,
                confidence=parsed_response.get("confidence", 0.8),
                next_action=parsed_response.get("next_action", "continue"),
                metadata={
                    "styling_type": parsed_response.get("styling_type", "general"),
                    "occasion": parsed_response.get("occasion", ""),
                    "style_suggestions": parsed_response.get("style_suggestions", []),
                    "color_recommendations": parsed_response.get("color_recommendations", []),
                    "body_type_tips": parsed_response.get("body_type_tips", []),
                    "outfit_ideas": parsed_response.get("outfit_ideas", []),
                    "recommended_products": parsed_response.get("recommended_products", [])  # 新增商品推荐
                }
            )
            
        except Exception as e:
            logger.error(f"穿搭智能体处理消息失败: {e}")
            return AgentResponse(
                content="抱歉，我在为您提供穿搭建议时遇到了困难。请重新描述您的穿搭需求，我会尽力为您提供专业的搭配建议。",
                agent_id=self.agent_id,
                confidence=0.3,
                next_action="retry"
            )

    def _build_styling_prompt(self, message: Message, context: Dict[str, Any]) -> str:
        """构建穿搭咨询提示词"""
        # 获取对话历史
        conversation_history = context.get("conversation_history", [])
        history_text = ""
        if conversation_history:
            recent_history = conversation_history[-3:]  # 最近3轮对话
            history_text = "\n".join([
                f"用户: {h.get('user', '')}\n助手: {h.get('assistant', '')}" 
                for h in recent_history if h.get('user') and h.get('assistant')
            ])

        # 解析用户偏好信号（风格/场景等），用于提示词定向
        prefs = self._extract_preferences(message.content or "")
        pref_text_parts = []
        if prefs.get("style"):
            pref_text_parts.append(f"风格偏好：{prefs['style']}")
        if prefs.get("occasion"):
            pref_text_parts.append(f"场合：{prefs['occasion']}")
        pref_text = ("\n" + "；".join(pref_text_parts)) if pref_text_parts else ""
        
        rag_text = context.get("rag_context") or ""
        prompt = f"""
作为专业的穿搭顾问，请在自然聊天中理解并整理用户偏好，然后给出清晰可操作的建议。

用户需求：{message.content}{pref_text}

{f"对话历史：{history_text}" if history_text else ""}

{f"参考知识库：\n{rag_text}" if rag_text else ""}

输出要求（自然语言，禁止JSON与代码块）：
- 先用1–2句概述整体穿搭思路；
- 提供3–5条具体可执行的建议（分点列出），每条包含理由；
- 明确适用场合/季节与风格呼应；
- 结合用户的身材关注点给出版型与搭配优化；
- 如涉及色彩，给出配色建议与替代选项；
- 用1–2个问题礼貌地继续澄清：性别、场合、季节/气候、预算范围、面料喜好、色彩偏好、身材关注点、风格倾向。
"""
        return prompt

    def _extract_preferences(self, text: str) -> Dict[str, Any]:
        """轻量解析用户偏好：识别常见风格与场景关键词"""
        t = (text or "").lower()
        styles = [
            ("休闲", "休闲"), ("通勤", "通勤"), ("正式", "正式"), ("简约", "简约"), ("极简", "极简"),
            ("复古", "复古"), ("法式", "法式"), ("韩系", "韩系"), ("日系", "日系"), ("街头", "街头"),
            ("学院风", "学院风"), ("商务", "商务"), ("运动", "运动")
        ]
        occasions = [
            ("上班", "通勤/上班"), ("职场", "通勤/上班"), ("约会", "约会"), ("聚会", "聚会"),
            ("旅行", "旅行"), ("婚礼", "婚礼"), ("面试", "面试"), ("晚宴", "晚宴")
        ]
        style = next((val for key, val in styles if key in t), "")
        occasion = next((val for key, val in occasions if key in t), "")
        return {"style": style, "occasion": occasion}

    async def _generate_styling_response(self, prompt: str) -> str:
        """使用GPT-4o生成穿搭建议"""
        if not self.llm_client:
            return self._fallback_styling_response()
        
        try:
            messages = [
                {"role": "system", "content": STYLING_SYSTEM_PROMPT},
                {"role": "user", "content": prompt}
            ]
            
            # 使用统一的智能体响应接口，自动选择模型并返回文本内容
            llm_response = await self.llm_client.get_agent_response(
                agent_name=self.agent_id,
                messages=messages,
                context_info={"agent_type": "styling"}
            )
            return llm_response.content or self._fallback_styling_response()
            
        except Exception as e:
            logger.error(f"GPT-4o穿搭建议生成失败: {e}")
            return self._fallback_styling_response()

    def _fallback_styling_response(self) -> str:
        """备用穿搭建议"""
        return json.dumps({
            "content": "我是专业的服装搭配顾问，可以为您提供个性化的穿搭建议。请告诉我您的身材特点、喜欢的风格、需要搭配的场合，我会为您量身定制搭配方案！",
            "confidence": 0.6,
            "styling_type": "general",
            "occasion": "",
            "style_suggestions": ["请描述您的具体需求"],
            "color_recommendations": ["根据肤色选择合适颜色"],
            "body_type_tips": ["了解身材特点很重要"],
            "outfit_ideas": ["我会为您提供多种搭配方案"],
            "next_action": "ask_details"
        }, ensure_ascii=False)

    def _parse_response(self, response_content: str) -> Dict[str, Any]:
        """解析GPT-4o的响应，兼容Markdown代码块中的JSON"""
        try:
            cleaned = response_content.strip()
            if cleaned.startswith("```json"):
                cleaned = cleaned[7:]
                if cleaned.endswith("```"):
                    cleaned = cleaned[:-3]
                cleaned = cleaned.strip()
            elif cleaned.startswith("```") and cleaned.endswith("```"):
                cleaned = cleaned[3:-3].strip()
            cleaned = cleaned.replace("**", "")

            # 尝试解析JSON
            if cleaned.startswith('{'):
                return json.loads(cleaned)

            # 如果不是JSON格式，提取内容
            return {
                "content": cleaned,
                "confidence": 0.7,
                "styling_type": "general",
                "occasion": "",
                "style_suggestions": [],
                "color_recommendations": [],
                "body_type_tips": [],
                "outfit_ideas": [],
                "next_action": "continue"
            }

        except json.JSONDecodeError:
            return {
                "content": response_content.replace("**", ""),
                "confidence": 0.7,
                "styling_type": "general",
                "occasion": "",
                "style_suggestions": [],
                "color_recommendations": [],
                "body_type_tips": [],
                "outfit_ideas": [],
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
            "styling_type": response.get("styling_type", "general"),
            "occasion": response.get("occasion", ""),
            "suggestions": response.get("style_suggestions", [])
        })
        
        # 保持最近10轮对话
        if len(context["conversation_history"]) > 10:
            context["conversation_history"] = context["conversation_history"][-10:]


def create_styling_agent(llm_client: Any = None, product_search_service: Any = None) -> StylingAgent:
    """创建穿搭智能体工厂函数"""
    return StylingAgent(llm_client, product_search_service)