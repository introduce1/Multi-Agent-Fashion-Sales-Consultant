# -*- coding: utf-8 -*-
"""
销售智能体 - 基于GPT-4o的智能销售系统
负责产品推荐、需求理解和购买引导
"""
from typing import Dict, Any, List
from agents.base_agent import BaseAgent, Message, AgentResponse, IntentType
from services.rag_service import rag_service
import logging
import json
from datetime import datetime

logger = logging.getLogger(__name__)


class SalesAgent(BaseAgent):
    """销售智能体 - 智能化版本"""
    
    def __init__(self, agent_id: str = "sales_agent", llm_client=None, config: Dict[str, Any] = None):
        super().__init__(agent_id, "sales", llm_client, config)
        
        # 初始化产品搜索服务
        self.product_search_service = self._init_product_search_service()
        
        # 销售状态跟踪
        self.sales_sessions = {}

    def _init_product_search_service(self):
        """初始化产品搜索服务"""
        try:
            from services.product_search_service import product_search_service
            return product_search_service
        except ImportError:
            logger.warning("产品搜索服务未可用，将仅使用RAG上下文")
            return None

    def get_system_prompt(self) -> str:
        """获取销售智能体的系统提示词"""
        return f"""你是一个专业的服装销售顾问，专注于购买咨询和商品推荐。

## 核心职责：
1. 购买咨询：价格询问、商品选购、下单指导
2. 产品推荐：基于客户需求推荐合适的产品
3. 购买引导：协助客户完成购买决策流程

## 销售流程：
1. **需求确认** - 确认客户确实有购买意图
2. **需求收集** - 了解具体需求（服装类型、场合、预算、偏好）
3. **产品搜索** - 调用搜索API查找匹配产品
4. **产品推荐** - 展示推荐产品并详细介绍
5. **购买引导** - 协助客户做出购买决策

## 对话风格：
- 专业热情，专注购买咨询
- 精准推荐，不泛泛而谈
- 耐心解答购买相关问题
- 适时引导完成交易

## 特别注意：
- 只处理明确的购买意图，不处理非购买类问题的调度
- 深度理解客户真实购买需求，不要急于推销
- 基于客户反馈调整推荐策略
- 利用真实的产品搜索API提供准确信息
- 始终以客户满意为目标"""

    def get_capabilities(self) -> List[str]:
        """获取销售智能体的核心能力"""
        return [
            "需求分析",
            "产品推荐", 
            "购买咨询",
            "价格解答",
            "库存查询"
        ]

    async def process_message(self, message: Message, context: Dict[str, Any] = None) -> AgentResponse:
        """
        处理用户消息 - 智能销售流程
        """
        try:
            self.status = self.AgentStatus.PROCESSING
            
            

            # 转接逻辑交由调度器处理：销售智能体不主动转接到穿搭智能体

            # 获取或创建销售会话
            session = self._get_or_create_session(message.conversation_id)
            # 从用户输入中提取可用需求信息（性别/预算），用于后续搜索与澄清
            try:
                extracted = self._extract_requirements_from_text(message.content or "")
                if extracted:
                    session['requirements'].update({k: v for k, v in extracted.items() if v not in (None, "", [])})
            except Exception:
                pass
            
            rag_ctx = await rag_service.get_agent_context("sales", message.content)
            ctx = dict(context or {})
            ctx["rag_context"] = rag_ctx
            prompt = self._build_sales_prompt(message, session, ctx)
            
            # 调用GPT-4o进行智能分析和响应
            response_content = await self._generate_response(prompt)
            
            # 解析响应
            parsed_response = self._parse_sales_response(response_content, session)
            
            should_search = bool(parsed_response.get('need_product_search')) or parsed_response.get('next_action') == 'search_products'
            if should_search:
                search_params = parsed_response.get('search_params') or {}
                if not search_params.get('keyword'):
                    kw = None
                    try:
                        if self.product_search_service and session.get('requirements'):
                            kw = self.product_search_service.build_search_keyword(session['requirements'])
                    except Exception:
                        kw = None
                    if kw:
                        search_params['keyword'] = kw
                    elif message.content:
                        search_params['keyword'] = message.content.strip()
                # 缺失性别时，补充会话中的性别需求
                if not search_params.get('gender') and session.get('requirements', {}).get('gender'):
                    search_params['gender'] = session['requirements']['gender']
                search_results = await self._search_products(search_params)
                price_min = search_params.get('price_min')
                price_max = search_params.get('price_max')
                if price_min is not None or price_max is not None:
                    left = f"¥{price_min}" if price_min is not None else ""
                    right = f"¥{price_max}" if price_max is not None else ""
                    price_range = f"{left}-{right}".strip('-') if left or right else "不限"
                else:
                    price_range = "不限"
                if search_results.get('success') and search_results.get('items'):
                    display_text = None
                    try:
                        if self.product_search_service and hasattr(self.product_search_service, 'format_product_display'):
                            display_text = self.product_search_service.format_product_display(
                                search_results.get('items', []),
                                requirements={
                                    'search_keyword': search_params.get('keyword', ''),
                                    'price_range': price_range
                                }
                            )
                    except Exception:
                        display_text = None
                    if not display_text:
                        lines: List[str] = ["为您找到以下商品："]
                        for i, p in enumerate(search_results.get('items', [])[:6], 1):
                            price = p.get('quanhou_jiage') or p.get('price')
                            link = p.get('item_url') or p.get('search_url')
                            title = p.get('title') or p.get('name') or "未知商品"
                            coupon = p.get('coupon_info_money')
                            line = f"{i}. {title} | 价格: ¥{price}"
                            if coupon:
                                line += f" | 优惠券: ¥{coupon}"
                            if link:
                                line += f" | 链接: {link}"
                            lines.append(line)
                        lines.append("如果这些不完全符合您的预期，您也可以告诉我更具体的预算、类别或风格，我再为您调整推荐。")
                        display_text = "\n".join(lines)
                    parsed_response['content'] = display_text + "\n\n这只是初步推荐，欢迎随时指出不满意的地方（例如性别、款式、颜色或预算），我会马上为您优化。您对这些推荐还满意吗？"
                    parsed_response['stage'] = 'satisfaction_inquiry'
                    parsed_response['next_action'] = 'continue'
                    parsed_response['recommended_products'] = list(range(1, min(3, len(search_results.get('items', []))) + 1))
                    meta = parsed_response.get('metadata') or {}
                    meta.update({'search_results': search_results, 'search_params': search_params})
                    parsed_response['metadata'] = meta
                else:
                    parsed_response['content'] = "未找到相关商品，可尝试调整关键词或预算范围。能否再告诉我偏好的类别/风格，或更具体的价格区间？"
                    parsed_response['next_action'] = 'continue'
                    meta = parsed_response.get('metadata') or {}
                    meta.update({'search_results': search_results, 'search_params': search_params})
                    parsed_response['metadata'] = meta
            
            # 更新会话状态
            self._update_session(message.conversation_id, message, parsed_response)
            
            # 创建AgentResponse对象
            agent_response = AgentResponse(
                content=parsed_response.get('content', ''),
                confidence=parsed_response.get('confidence', 0.8),
                next_action=parsed_response.get('next_action'),
                suggested_agents=parsed_response.get('suggested_agents', []),
                requires_human=parsed_response.get('requires_human', False),
                metadata=parsed_response.get('metadata', {})
            )
            
            # 更新对话记忆
            self._update_memory(message, agent_response)
            
            self.status = self.AgentStatus.IDLE
            return agent_response
            
        except Exception as e:
            logger.error(f"销售智能体处理失败: {e}")
            self.status = self.AgentStatus.ERROR
            return AgentResponse(
                content="抱歉，我在处理您的需求时遇到了问题。让我重新为您服务，请告诉我您想要什么类型的服装？",
                confidence=0.6
            )

    

    def _get_or_create_session(self, conversation_id: str) -> Dict[str, Any]:
        """获取或创建销售会话"""
        if conversation_id not in self.sales_sessions:
            self.sales_sessions[conversation_id] = {
                'stage': 'greeting',  # greeting, requirement_collection, product_search, recommendation, purchase_guide, satisfaction_inquiry, follow_up
                'requirements': {},
                'recommended_products': [],
                'interaction_count': 0,
                'requirement_collection_count': 0,  # 需求收集轮次计数
                'last_requirement_update': None,    # 最后需求更新时间
                'satisfaction_asked': False,        # 是否已询问满意度
                'satisfaction_response': None,      # 用户满意度回应
                'follow_up_count': 0,               # 跟进次数
                'last_follow_up': None              # 最后跟进时间
            }
        return self.sales_sessions[conversation_id]

    def _build_sales_prompt(self, message: Message, session: Dict[str, Any], context: Dict[str, Any] = None) -> str:
        """构建销售提示词"""
        prompt_parts = [
            self.get_system_prompt(),
            "",
            f"## 当前销售阶段：{session['stage']}",
            f"## 已收集需求：{json.dumps(session['requirements'], ensure_ascii=False) if session['requirements'] else '暂无'}",
        ]

        # 动态引导与搜索触发策略：当已收集的搜索字段数 >= 3 时可进行产品搜索
        prompt_parts.append("## 搜索触发条件：当已收集到以下字段中的任意3项及以上时，可进行产品搜索")
        prompt_parts.append("- 可用字段：keyword/类别(category)/预算(price_min/price_max)/性别(gender)/风格(style)/品牌(brand)")
        prompt_parts.append("## 引导要求：以自然聊天方式提出问题，将这些信息夹在话术中，不要显得生硬")
        prompt_parts.append("- 若字段不足，先继续澄清，不要直接推荐或搜索")
        prompt_parts.append("- 生成回复时既包含友好话术，也在JSON中结构化填充 \"requirements_update\" 与 \"search_params\"")
        prompt_parts.append("- JSON中可设置 \"need_product_search\": true，当你判断已收集的字段数 >= 3")
        
        # 如果是初次问候阶段，添加自我介绍提示
        if session['stage'] == 'greeting' and session['interaction_count'] == 0:
            prompt_parts.append("## 特别提示：这是与客户的第一次交互，请先进行自我介绍")
            prompt_parts.append("自我介绍内容应包括：")
            prompt_parts.append("- 你的身份：专业的服装销售顾问")
            prompt_parts.append("- 你的专长：服装推荐、价格咨询（不提供穿搭建议）")
            prompt_parts.append("- 服务承诺：个性化推荐、专业建议、热情服务")
            prompt_parts.append("- 引导语：询问客户的具体需求")
            prompt_parts.append("")
            prompt_parts.append("示例：")
            prompt_parts.append('"您好！我是您的专属服装销售顾问，很高兴为您服务。我专注于为您推荐最适合的服装款式，并提供专业的价格咨询（穿搭建议将由穿搭顾问提供）。请问您今天想了解什么类型的服装呢？"')
            prompt_parts.append("")
        
        # 推荐阶段提示：在展示商品后，以自然话术询问满意度（同时可在JSON中设置下一阶段）
        elif session['stage'] == 'recommendation' and not session['satisfaction_asked']:
            prompt_parts.append("## 提示：在推荐内容末尾以自然话术询问满意度，可在JSON设置 \"stage\": \"satisfaction_inquiry\"")
            prompt_parts.append("")
        
        # 添加对话历史
        history = self._get_conversation_history(message.conversation_id)
        if history:
            prompt_parts.append("\n### 对话历史：")
            for item in history[-3:]:  # 保留最近3轮对话
                prompt_parts.append(f"客户: {item['user']}")
                prompt_parts.append(f"销售: {item['assistant']}")
        
        # 添加当前消息和任务
        rag_text = (context or {}).get('rag_context') or ''
        prompt_parts.extend([
            f"\n## 客户当前消息：",
            message.content,
            "",
            *( ["## 检索到的知识上下文：", rag_text, ""] if rag_text else [] ),
            "## 销售分析任务：",
            "1. 自然聊天理解用户购买需求，并在话术中夹带收集搜索字段",
            "2. 统计已收集字段数，达到3项及以上则进行产品搜索",
            "3. 展示搜索到的商品含价格/优惠信息",
            "4. 询问用户是否满意；不满意则继续澄清并补充字段",
            "",
            "## 响应格式（JSON）：",
            "{",
            '  "content": "你的销售回复",',
            '  "confidence": 0.9,',
            '  "stage": "当前阶段：greeting/requirement_collection/product_search/recommendation/purchase_guide/satisfaction_inquiry/follow_up",',
            '  "need_product_search": true/false,',
            '  "search_params": {"keyword": "搜索关键词", "category": "类别", "price_min": 0, "price_max": 1000, "gender": "男女通用/男/女", "style": "风格", "brand": "品牌"},',
            '  "requirements_update": {"新收集到的需求信息"},',
            '  "next_action": "continue/search_products"',
            "}"
        ])

        return "\n".join(prompt_parts)


    async def _search_products(self, search_params: Dict[str, Any]) -> Dict[str, Any]:
        """调用产品搜索API - 优化版本，包含重试机制和详细错误处理"""
        if not self.product_search_service:
            logger.warning("产品搜索服务未初始化")
            return {"success": False, "items": []}
        
        # 构建搜索关键词
        keyword = self._build_search_keyword(search_params)
        
        # 添加重试机制
        max_retries = 2
        for attempt in range(max_retries + 1):
            try:
                logger.info(f"尝试产品搜索 (尝试 {attempt + 1}/{max_retries + 1}): {keyword}")
                
                # 调用真实的搜索API
                search_result = await self.product_search_service.search_products(
                    keyword=keyword,
                    page=search_params.get('page', 1),
                    page_size=search_params.get('page_size', 6),
                    sort=search_params.get('sort', 'total_sales_des'),
                    price_min=search_params.get('price_min'),
                    price_max=search_params.get('price_max')
                )
                
                logger.info(f"商品搜索结果: {search_result.get('message', '搜索完成')}")
                
                # 检查搜索结果的有效性
                if search_result.get('success') and search_result.get('items'):
                    logger.info(f"成功找到 {len(search_result['items'])} 个商品")
                    return search_result
                else:
                    logger.warning(f"搜索未找到商品或结果无效: {search_result.get('message')}")
                    if attempt < max_retries:
                        continue  # 重试
                    else:
                        return search_result  # 返回原始结果，即使没有商品
                        
            except Exception as e:
                logger.error(f"产品搜索失败 (尝试 {attempt + 1}/{max_retries + 1}): {e}")
                if attempt < max_retries:
                    # 等待一段时间后重试
                    import asyncio
                    await asyncio.sleep(1)
                    continue
                else:
                    return {"success": False, "items": [], "error_message": f"搜索服务暂时不可用: {str(e)}"}

    def _build_search_keyword(self, search_params: Dict[str, Any]) -> str:
        """构建智能搜索关键词"""
        keywords = []
        
        # 基础关键词
        base_keyword = search_params.get('keyword', '')
        if base_keyword:
            keywords.append(base_keyword)
        
        # 添加类别信息
        category = search_params.get('category', '')
        if category and category not in base_keyword:
            keywords.append(category)
        
        # 添加性别信息（标准化成常见标识以提升命中率）
        gender = (search_params.get('gender') or '').strip()
        if gender:
            gnorm = '男士' if any(x in gender for x in ['男', 'male', '男士', '男装']) else ('女士' if any(x in gender for x in ['女', 'female', '女士', '女装']) else gender)
            if gnorm and gnorm not in ' '.join(keywords):
                keywords.append(gnorm)
        
        # 添加风格偏好
        style = search_params.get('style', '')
        if style and style not in ' '.join(keywords):
            keywords.append(style)
        # 添加颜色偏好
        color = (search_params.get('color') or '').strip()
        if color and color not in ' '.join(keywords):
            keywords.append(color)
        
        # 构建最终关键词
        final_keyword = ' '.join(keywords) if keywords else '服装'
        logger.info(f"构建的搜索关键词: {final_keyword}")
        return final_keyword


    def _parse_sales_response(self, response_content: str, session: Dict[str, Any]) -> Dict[str, Any]:
        """解析销售响应，兼容Markdown代码块中的JSON"""
        try:
            # 先清理可能的markdown代码块标记
            cleaned = response_content.strip()
            if cleaned.startswith("```json"):
                cleaned = cleaned[7:]  # 去掉```json
                if cleaned.endswith("```"):
                    cleaned = cleaned[:-3]
                cleaned = cleaned.strip()
            elif cleaned.startswith("```") and cleaned.endswith("```"):
                # 普通代码块，尝试去掉并解析
                cleaned = cleaned[3:-3].strip()

            # 尝试解析JSON响应
            if cleaned.startswith('{'):
                parsed = json.loads(cleaned)

                # 更新会话阶段
                if 'stage' in parsed:
                    session['stage'] = parsed['stage']

                # 更新需求信息
                if 'requirements_update' in parsed and parsed['requirements_update']:
                    session['requirements'].update(parsed['requirements_update'])
                    session['last_requirement_update'] = session['interaction_count']
                    # 增加需求收集轮次计数
                    session['requirement_collection_count'] += 1

                # 动态搜索触发：当已收集到的搜索字段数 >= 3 时允许搜索，否则继续澄清
                search_params = parsed.get('search_params') or {}
                # 合并已有会话需求与本次字段，用于计数
                merged = {**session.get('requirements', {}), **{k: v for k, v in search_params.items() if v not in (None, '', [])}}
                valid_keys = ['keyword', 'category', 'price_min', 'price_max', 'gender', 'style', 'brand']
                fields_count = sum(1 for k in valid_keys if merged.get(k) not in (None, '', []))
                if parsed.get('need_product_search'):
                    if fields_count < 3:
                        parsed['need_product_search'] = False
                        parsed['stage'] = 'requirement_collection'
                        tip = "为了更精准地帮您查找，您可以简单说说预算范围、偏好的类别或风格、以及是否有品牌倾向？"
                        if parsed.get('content'):
                            parsed['content'] += f"\n\n{tip}"
                        else:
                            parsed['content'] = tip
                        parsed['next_action'] = 'continue'
                else:
                    if fields_count >= 3:
                        parsed['need_product_search'] = True
                        parsed['stage'] = 'product_search'

                

                # 满意度询问后的跟进逻辑
                if session['stage'] == 'satisfaction_inquiry' and session['satisfaction_response']:
                    if session['satisfaction_response'] == 'positive':
                        # 用户满意，询问是否需要进一步帮助
                        if parsed.get('content'):
                            parsed['content'] += "\n\n很高兴您对推荐满意！需要我为您推荐其他款式或查看更多选项吗？如果有穿搭等其他方面的需求，也可以继续告诉我。"
                    elif session['satisfaction_response'] == 'negative':
                        # 用户不满意，询问具体原因并提供改进
                        if parsed.get('content'):
                            parsed['content'] += "\n\n很抱歉这次推荐未达预期。我会立即为您优化。请告诉我更偏好的性别（男/女/通用）、款式、颜色或预算范围，我据此重新搜索更匹配的商品。"
                    # 重置满意度状态以便后续跟进
                    session['satisfaction_response'] = None

                return parsed
            else:
                # 如果不是JSON格式，包装成标准响应
                # 非JSON文本直接按销售流程返回，由调度器负责统一转接判定
                # 注入同理心与澄清引导，提升连续对话质量
                empathy = "如果当前推荐不合适，我可以根据您的反馈立即优化。请告诉我偏好性别（男/女/通用）、预算范围、喜欢的款式或颜色。"
                return {
                    'content': f"{cleaned}\n\n{empathy}",
                    'confidence': 0.7,
                    'stage': session['stage'],
                    'next_action': 'continue'
                }
        except json.JSONDecodeError:
            return {
                'content': response_content,
                'confidence': 0.6,
                'stage': session['stage'],
                'next_action': 'continue'
            }

    def _update_session(self, conversation_id: str, message: Message, response: Dict[str, Any]):
        """更新销售会话状态"""
        if conversation_id in self.sales_sessions:
            session = self.sales_sessions[conversation_id]
            
            # 先处理用户满意度回应（基于当前会话阶段）
            if session['stage'] == 'satisfaction_inquiry' and message.content:
                # 分析用户对满意度询问的回应
                content_lower = message.content.lower()
                if any(word in content_lower for word in ['满意', '不错', '很好', '喜欢', '可以', '还行']):
                    session['satisfaction_response'] = 'positive'
                    logger.info(f"会话 {conversation_id} - 用户表示满意")
                elif any(word in content_lower for word in ['不满意', '不好', '不喜欢', '不行', '一般', '差点']):
                    session['satisfaction_response'] = 'negative'
                    logger.info(f"会话 {conversation_id} - 用户表示不满意")
                    # 从用户反馈中提取需求（如性别/预算），以便下一轮搜索优化
                    try:
                        extracted = self._extract_requirements_from_text(message.content or "")
                        if extracted:
                            session['requirements'].update({k: v for k, v in extracted.items() if v not in (None, '', [])})
                    except Exception:
                        pass
                else:
                    session['satisfaction_response'] = 'neutral'
                    logger.info(f"会话 {conversation_id} - 用户回应中性")
            
            # 更新会话状态
            if 'stage' in response:
                session['stage'] = response['stage']
            
            # 处理满意度询问状态
            if response.get('stage') == 'satisfaction_inquiry':
                session['satisfaction_asked'] = True
                session['last_satisfaction_ask'] = datetime.now().isoformat()
                logger.info(f"会话 {conversation_id} - 已询问用户满意度")
            
            # 处理跟进状态
            if response.get('stage') == 'follow_up':
                session['follow_up_count'] = session.get('follow_up_count', 0) + 1
                session['last_follow_up'] = datetime.now().isoformat()
                logger.info(f"会话 {conversation_id} - 跟进次数: {session['follow_up_count']}")
            
            # 更新需求收集计数
            if response.get('stage') == 'requirement_collection':
                session['requirement_collection_count'] += 1
                session['last_requirement_update'] = datetime.now().isoformat()
                logger.info(f"会话 {conversation_id} - 需求收集轮次更新: {session['requirement_collection_count']}")
            
            # 更新推荐产品
            if 'recommended_products' in response:
                session['recommended_products'] = response['recommended_products']
            
            # 更新交互计数
            session['interaction_count'] += 1
            
        logger.info(f"会话 {conversation_id} - 阶段: {session['stage']}, 需求收集: {session['requirement_collection_count']}, 交互: {session['interaction_count']}, 满意度询问: {session.get('satisfaction_asked', False)}, 跟进次数: {session.get('follow_up_count', 0)}")

    def _extract_requirements_from_text(self, text: str) -> Dict[str, Any]:
        """从用户自然语言中提取性别与预算等信息"""
        try:
            t = (text or '').lower()
            gender = None
            if any(x in t for x in ['男士', '男装', '男性', '男']):
                gender = '男士'
            elif any(x in t for x in ['女士', '女装', '女性', '女']):
                gender = '女士'
            # 预算提取：匹配类似“预算1000”“大概1000”“1000元”
            import re
            budget_num = None
            m = re.search(r'(预算|大概|大约|大致)?\s*(\d{2,6})\s*(元|rmb|块)?', t)
            if m:
                try:
                    budget_num = float(m.group(2))
                except Exception:
                    budget_num = None
            req: Dict[str, Any] = {}
            if gender:
                req['gender'] = gender
            if budget_num:
                # 设置一个上下浮动范围
                low = max(0, budget_num * 0.8)
                high = budget_num * 1.2
                req['price_min'] = round(low, 2)
                req['price_max'] = round(high, 2)
            # 颜色提取
            color_map = {
                '白色': ['白色', '白'],
                '黑色': ['黑色', '黑'],
                '蓝色': ['蓝色', '蓝'],
                '灰色': ['灰色', '灰'],
                '红色': ['红色', '红'],
                '绿色': ['绿色', '绿'],
                '米色': ['米色', '米'],
                '卡其': ['卡其'],
                '藏青': ['藏青']
            }
            for cname, pats in color_map.items():
                if any(p in t for p in pats):
                    req['color'] = cname
                    break
            # 品类/版型提取
            category_map = {
                '衬衫': ['衬衫', '衬衣'],
                't恤': ['t恤', 't-shirt', 'tshirt'],
                '外套': ['外套', '夹克', 'jacket'],
                '羽绒服': ['羽绒服'],
                '毛衣': ['毛衣', 'sweater'],
                '牛仔裤': ['牛仔裤', 'jeans'],
                '西装': ['西装'],
                '连衣裙': ['连衣裙', '裙子'],
                '鞋': ['鞋', '鞋子']
            }
            for cat, pats in category_map.items():
                if any(p in t for p in pats):
                    req['category'] = cat
                    break
            if '修身' in t:
                req['style'] = (req.get('style') or '修身')
            elif '宽松' in t:
                req['style'] = (req.get('style') or '宽松')
            return req
        except Exception:
            return {}

    def can_handle(self, message: Message, context: Dict[str, Any] = None) -> float:
        """判断是否能处理该消息"""
        content = message.content.lower()
        
        # 销售相关关键词
        sales_keywords = [
            "买", "购买", "推荐", "产品", "商品", "价格", "多少钱",
            "衣服", "服装", "上衣", "裤子", "裙子", "外套", "鞋子",
            "品牌", "款式", "新款", "打折", "优惠", "便宜", "贵"
        ]
        
        # 关键词匹配
        keyword_score = sum(1 for keyword in sales_keywords if keyword in content) / len(sales_keywords)
        
        return min(0.9, keyword_score * 2 + 0.3)  # 基础分0.3，关键词加分


# 创建销售智能体的工厂函数
def create_sales_agent(agent_id: str = None, config: Dict[str, Any] = None) -> SalesAgent:
    """创建销售智能体实例"""
    if agent_id is None:
        agent_id = "sales_agent"
    return SalesAgent(agent_id, config=config)


__all__ = ["SalesAgent", "create_sales_agent"]