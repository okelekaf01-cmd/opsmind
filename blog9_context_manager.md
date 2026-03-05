# OpsMind 会话上下文管理器：多轮对话的"记忆中枢"

**发布日期**: 2026-02-27  
**作者**: OpsMind 技术团队  
**标签**: #上下文管理 #多轮对话 #LLM应用 #架构设计

---

## 目录

1. [背景与问题](#一背景与问题)
2. [设计目标](#二设计目标)
3. [核心数据结构](#三核心数据结构)
4. [核心功能实现](#四核心功能实现)
5. [上下文压缩机制](#五上下文压缩机制)
6. [缓存策略](#六缓存策略)
7. [实际应用场景](#七实际应用场景)
8. [总结与展望](#八总结与展望)

---

## 一、背景与问题

### 1.1 为什么需要上下文管理？

在 LLM 应用中，多轮对话是一个核心场景。用户往往会在一个会话中进行连续的提问，后一个问题可能依赖于前一个问题的上下文。

```
┌─────────────────────────────────────────────────────────────────────────┐
│                        多轮对话示例                                      │
├─────────────────────────────────────────────────────────────────────────┤
│                                                                          │
│   用户: 帮我分析这份销售数据                                              │
│   助手: 好的，请先上传文件...                                            │
│                                                                          │
│   用户: [上传 sales.xlsx]                                                │
│   助手: 已加载 1000 行数据，发现以下趋势...                               │
│                                                                          │
│   用户: 按地区拆分看看                    ← 依赖上下文：知道是销售数据    │
│   助手: 各地区销售分布如下...                                            │
│                                                                          │
│   用户: 华东地区为什么这么低？            ← 依赖上下文：知道华东数据      │
│   助手: 分析华东地区数据发现...                                          │
│                                                                          │
└─────────────────────────────────────────────────────────────────────────┘
```

### 1.2 面临的挑战

| 挑战 | 说明 |
|------|------|
| **上下文窗口限制** | LLM 有 token 限制，无法无限保留历史 |
| **会话隔离** | 不同会话的消息不能混淆 |
| **文件关联** | 上传的文件需要与会话绑定 |
| **意图追踪** | 需要记录历史意图，用于上下文增强 |
| **持久化** | 会话数据需要持久化存储 |

---

## 二、设计目标

### 2.1 核心职责

```
┌─────────────────────────────────────────────────────────────────────────┐
│                     ContextManager 核心职责                              │
├─────────────────────────────────────────────────────────────────────────┤
│                                                                          │
│   ┌─────────────────┐   ┌─────────────────┐   ┌─────────────────┐      │
│   │  会话生命周期   │   │  上下文构建     │   │  上下文压缩     │      │
│   │                 │   │                 │   │                 │      │
│   │ • 创建会话      │   │ • 构建 LLM 上下文│   │ • 智能摘要      │      │
│   │ • 切换会话      │   │ • 增强查询      │   │ • Token 优化    │      │
│   │ • 删除会话      │   │ • 意图追踪      │   │ • 长对话处理    │      │
│   │ • 重命名会话    │   │ • 文件关联      │   │                 │      │
│   └─────────────────┘   └─────────────────┘   └─────────────────┘      │
│                                                                          │
└─────────────────────────────────────────────────────────────────────────┘
```

### 2.2 设计原则

1. **单一职责**：只负责上下文管理，不涉及业务逻辑
2. **缓存优先**：内存缓存 + 数据库持久化双层存储
3. **延迟加载**：按需加载会话数据，减少内存占用
4. **自动压缩**：超过阈值自动压缩历史对话

---

## 三、核心数据结构

### 3.1 SessionContext 数据类

```python
@dataclass
class SessionContext:
    """会话上下文数据结构"""
    
    session_id: str                         # 会话唯一标识
    title: str                              # 会话标题
    messages: List[Dict] = field(default_factory=list)  # 消息历史
    uploaded_file: Optional[str] = None     # 关联的文件路径
    intent_history: List[str] = field(default_factory=list)  # 意图历史
    context_summary: Optional[str] = None   # 上下文摘要（压缩后）
    metadata: Dict[str, Any] = field(default_factory=dict)   # 扩展元数据
    created_at: Optional[str] = None        # 创建时间
    updated_at: Optional[str] = None        # 更新时间
```

### 3.2 数据关系图

```
┌─────────────────────────────────────────────────────────────────────────┐
│                        数据关系模型                                      │
├─────────────────────────────────────────────────────────────────────────┤
│                                                                          │
│   ┌─────────────────────────────────────────────────────────────────┐   │
│   │                      SessionContext                              │   │
│   ├─────────────────────────────────────────────────────────────────┤   │
│   │                                                                  │   │
│   │   session_id ─────────────────────────────────────────────────┐ │   │
│   │       │                                                        │ │   │
│   │       ▼                                                        │ │   │
│   │   ┌─────────────────────────────────────────────────────────┐ │ │   │
│   │   │                    messages                              │ │ │   │
│   │   │                                                         │ │ │   │
│   │   │  [0] {role: "user", content: "...", intent: null}       │ │ │   │
│   │   │  [1] {role: "assistant", content: "...", intent: "RAG"} │ │ │   │
│   │   │  [2] {role: "user", content: "...", intent: null}       │ │ │   │
│   │   │  [3] {role: "assistant", content: "...", intent: "DATA"}│ │ │   │
│   │   │  ...                                                    │ │ │   │
│   │   └─────────────────────────────────────────────────────────┘ │ │   │
│   │       │                                                        │ │   │
│   │       ▼                                                        │ │   │
│   │   intent_history = ["RAG", "DATA", ...]                        │ │   │
│   │                                                                  │ │   │
│   │   uploaded_file = "./data/uploads/sales.xlsx"                   │ │   │
│   │                                                                  │ │   │
│   │   context_summary = "用户询问了销售趋势，分析了华东地区数据..."   │ │   │
│   │                                                                  │ │   │
│   └─────────────────────────────────────────────────────────────────┘   │
│                                                                          │
└─────────────────────────────────────────────────────────────────────────┘
```

---

## 四、核心功能实现

### 4.1 会话生命周期管理

```python
class ContextManager:
    
    def create_session(self, title: str = None) -> str:
        """创建新会话"""
        session_id = self.db.create_session(title)
        self._session_cache.pop(session_id, None)  # 清除可能的旧缓存
        logger.info(f"创建会话: {session_id}")
        return session_id
    
    def switch_session(self, session_id: str) -> bool:
        """切换到指定会话"""
        session = self.db.get_session(session_id)
        if session is None:
            logger.warning(f"会话不存在: {session_id}")
            return False
        
        self._current_session_id = session_id
        self._session_cache.pop(session_id, None)  # 清除缓存，下次重新加载
        logger.info(f"切换到会话: {session_id}")
        return True
    
    def delete_session(self, session_id: str) -> bool:
        """删除会话"""
        # 如果删除的是当前会话，自动切换到其他会话
        if session_id == self._current_session_id:
            sessions = self.db.list_sessions()
            if len(sessions) <= 1:
                self.db.create_session("新会话")
        
        result = self.db.delete_session(session_id)
        self._session_cache.pop(session_id, None)
        
        # 重新设置当前会话
        if session_id == self._current_session_id:
            sessions = self.db.list_sessions(limit=1)
            if sessions:
                self._current_session_id = sessions[0]["session_id"]
        
        return result
```

### 4.2 消息管理

```python
def add_message(self, role: str, content: str, intent: str = None,
                session_id: str = None, metadata: Dict = None, 
                timestamp: str = None) -> int:
    """
    添加消息到会话
    
    Args:
        role: 角色（user/assistant/info/error）
        content: 消息内容
        intent: 意图类型（RAG/DATA/MIXED）
        session_id: 会话ID，默认当前会话
        metadata: 额外元数据（如图表文件、来源等）
        timestamp: 时间戳，默认自动生成
    
    Returns:
        消息ID
    """
    if session_id is None:
        session_id = self.current_session_id
    
    if timestamp is None:
        timestamp = datetime.now().strftime("%H:%M")
    
    message_id = self.db.add_message(
        role=role,
        content=content,
        timestamp=timestamp,
        intent=intent,
        session_id=session_id,
        metadata=metadata
    )
    
    # 清除缓存，下次加载时重新读取
    self._session_cache.pop(session_id, None)
    
    return message_id
```

### 4.3 上下文构建

```python
def build_context_for_llm(self, session_id: str = None, 
                          max_messages: int = None) -> List[Dict]:
    """
    构建 LLM 上下文消息
    
    将历史对话转换为 LLM 可接受的格式
    
    Returns:
        LLM 消息格式列表 [{"role": "user/assistant", "content": "..."}]
    """
    if session_id is None:
        session_id = self.current_session_id
    if max_messages is None:
        max_messages = self.MAX_CONTEXT_MESSAGES  # 默认 20 条
    
    context = self.get_session_context(session_id)
    
    llm_messages = []
    
    # 1. 如果有摘要，先添加摘要作为 system 消息
    if context.context_summary:
        llm_messages.append({
            "role": "system",
            "content": f"之前的对话摘要：{context.context_summary}"
        })
    
    # 2. 添加最近的消息
    recent_messages = self.db.get_recent_messages(
        session_id, 
        limit=max_messages
    )
    
    for msg in recent_messages:
        llm_messages.append({
            "role": msg["role"],
            "content": msg["content"]
        })
    
    return llm_messages
```

### 4.4 增强查询

```python
def build_enhanced_query(self, query: str, session_id: str = None) -> str:
    """
    构建增强查询（包含上下文信息）
    
    用于意图识别等场景，将上下文信息融入查询
    """
    if session_id is None:
        session_id = self.current_session_id
    
    context = self.get_session_context(session_id)
    
    context_hints = []
    
    # 1. 添加意图历史
    if context.intent_history:
        recent_intents = context.intent_history[-3:]
        if recent_intents:
            context_hints.append(f"最近对话类型: {', '.join(recent_intents)}")
    
    # 2. 添加文件状态
    if context.uploaded_file:
        context_hints.append(f"已上传数据文件")
    
    # 3. 组装增强查询
    if context_hints:
        enhanced = f"[上下文: {'; '.join(context_hints)}] {query}"
        return enhanced
    
    return query
```

**增强查询示例**：

```
原始查询: "帮我分析一下"

增强后: "[上下文: 最近对话类型: RAG, DATA; 已上传数据文件] 帮我分析一下"
```

---

## 五、上下文压缩机制

### 5.1 为什么需要压缩？

```
┌─────────────────────────────────────────────────────────────────────────┐
│                        Token 限制问题                                    │
├─────────────────────────────────────────────────────────────────────────┤
│                                                                          │
│   LLM 上下文窗口限制：                                                   │
│   ├── GPT-3.5: 4K tokens                                                │
│   ├── GPT-4: 8K / 32K tokens                                            │
│   └── DeepSeek: 64K tokens                                              │
│                                                                          │
│   长对话问题：                                                           │
│   ┌─────────────────────────────────────────────────────────────────┐   │
│   │ 消息 1: 500 tokens                                              │   │
│   │ 消息 2: 800 tokens                                              │   │
│   │ 消息 3: 600 tokens                                              │   │
│   │ ...                                                             │   │
│   │ 消息 50: 700 tokens                                             │   │
│   │ ─────────────────────                                           │   │
│   │ 总计: 30,000+ tokens → 超出限制！                               │   │
│   └─────────────────────────────────────────────────────────────────┘   │
│                                                                          │
│   解决方案：压缩历史对话为摘要                                           │
│   ┌─────────────────────────────────────────────────────────────────┐   │
│   │ 摘要: 用户询问了销售趋势，分析了华东地区数据，发现... (500 tokens)│   │
│   │ 最近消息: 消息 45-50 (3500 tokens)                              │   │
│   │ ─────────────────────                                           │   │
│   │ 总计: 4000 tokens → 在限制内！                                  │   │
│   └─────────────────────────────────────────────────────────────────┘   │
│                                                                          │
└─────────────────────────────────────────────────────────────────────────┘
```

### 5.2 压缩实现

```python
def compress_context(self, session_id: str = None) -> str:
    """
    压缩会话上下文
    
    将长对话压缩为摘要，减少 token 使用
    """
    if session_id is None:
        session_id = self.current_session_id
    
    messages = self.db.get_recent_messages(session_id, limit=50)
    
    # 消息数量不足，无需压缩
    if len(messages) < self.COMPRESS_THRESHOLD:  # 默认 15 条
        logger.debug("消息数量不足，无需压缩")
        return None
    
    # 构建对话文本
    conversation_text = "\n".join([
        f"{msg['role']}: {msg['content']}" 
        for msg in messages
    ])
    
    # 调用 LLM 生成摘要
    summary = self._generate_summary(conversation_text)
    
    if summary:
        # 保存摘要到数据库
        self.db.update_context_summary(session_id, summary)
        # 清除缓存
        self._session_cache.pop(session_id, None)
        logger.info(f"会话 {session_id} 上下文已压缩")
    
    return summary

def _generate_summary(self, conversation_text: str) -> Optional[str]:
    """使用 LLM 生成对话摘要"""
    try:
        client = OpenAI(
            api_key=Config.DEEPSEEK_API_KEY,
            base_url=Config.DEEPSEEK_API_BASE
        )
        
        response = client.chat.completions.create(
            model="deepseek-chat",
            messages=[
                {
                    "role": "system",
                    "content": "你是一个对话摘要助手。请将以下对话内容压缩为简洁的摘要，保留关键信息和上下文。摘要长度不超过500字。"
                },
                {
                    "role": "user",
                    "content": f"请总结以下对话：\n\n{conversation_text}"
                }
            ],
            max_tokens=500,
            temperature=0.3
        )
        
        return response.choices[0].message.content
        
    except Exception as e:
        logger.error(f"生成摘要失败: {str(e)}")
        return None
```

### 5.3 压缩策略

```
┌─────────────────────────────────────────────────────────────────────────┐
│                        压缩策略流程                                      │
├─────────────────────────────────────────────────────────────────────────┤
│                                                                          │
│   ┌─────────────────┐                                                    │
│   │ 检查消息数量    │                                                    │
│   │ < 15 条？       │                                                    │
│   └────────┬────────┘                                                    │
│            │                                                             │
│      ┌─────┴─────┐                                                       │
│      ▼           ▼                                                       │
│   [是]          [否]                                                     │
│      │           │                                                       │
│      ▼           ▼                                                       │
│   ┌───────┐   ┌─────────────────┐                                       │
│   │ 跳过  │   │ 获取最近 50 条  │                                       │
│   └───────┘   └────────┬────────┘                                       │
│                        │                                                 │
│                        ▼                                                 │
│               ┌─────────────────┐                                        │
│               │ 构建对话文本    │                                        │
│               └────────┬────────┘                                        │
│                        │                                                 │
│                        ▼                                                 │
│               ┌─────────────────┐                                        │
│               │ LLM 生成摘要    │                                        │
│               │ (max 500 tokens)│                                        │
│               └────────┬────────┘                                        │
│                        │                                                 │
│                        ▼                                                 │
│               ┌─────────────────┐                                        │
│               │ 保存摘要        │                                        │
│               │ 清除缓存        │                                        │
│               └─────────────────┘                                        │
│                                                                          │
└─────────────────────────────────────────────────────────────────────────┘
```

---

## 六、缓存策略

### 6.1 双层存储架构

```
┌─────────────────────────────────────────────────────────────────────────┐
│                        双层存储架构                                      │
├─────────────────────────────────────────────────────────────────────────┤
│                                                                          │
│   ┌─────────────────────────────────────────────────────────────────┐   │
│   │                     内存缓存层                                   │   │
│   │                                                                  │   │
│   │   _session_cache: Dict[str, SessionContext] = {                 │   │
│   │       "session_001": SessionContext(...),                       │   │
│   │       "session_002": SessionContext(...),                       │   │
│   │       ...                                                       │   │
│   │   }                                                             │   │
│   │                                                                  │   │
│   │   优点：读取速度快，减少数据库查询                               │   │
│   │   缺点：内存占用，需要手动失效                                   │   │
│   └─────────────────────────────────────────────────────────────────┘   │
│                              │                                           │
│                              │ 缓存未命中时从数据库加载                  │
│                              ▼                                           │
│   ┌─────────────────────────────────────────────────────────────────┐   │
│   │                     数据库持久层                                 │   │
│   │                                                                  │   │
│   │   SQLite 数据库 (opsmind.db)                                    │   │
│   │   ├── sessions 表：会话元数据                                   │   │
│   │   ├── messages 表：消息记录                                     │   │
│   │   └── 索引：session_id, created_at                              │   │
│   │                                                                  │   │
│   │   优点：数据持久化，支持复杂查询                                 │   │
│   │   缺点：读取速度较慢                                             │   │
│   └─────────────────────────────────────────────────────────────────┘   │
│                                                                          │
└─────────────────────────────────────────────────────────────────────────┘
```

### 6.2 缓存失效策略

```python
def get_session_context(self, session_id: str) -> SessionContext:
    """获取指定会话的完整上下文"""
    
    # 1. 检查缓存
    if session_id in self._session_cache:
        return self._session_cache[session_id]
    
    # 2. 缓存未命中，从数据库加载
    session_info = self.db.get_session(session_id)
    if session_info is None:
        raise ValueError(f"会话不存在: {session_id}")
    
    messages = self.db.get_messages(session_id)
    
    # 3. 构建 SessionContext
    context = SessionContext(
        session_id=session_id,
        title=session_info.get("title", "未命名会话"),
        messages=messages,
        uploaded_file=session_info.get("file_path"),
        intent_history=[...],
        context_summary=session_info.get("context_summary"),
        ...
    )
    
    # 4. 写入缓存
    self._session_cache[session_id] = context
    
    return context
```

### 6.3 缓存失效时机

| 操作 | 缓存处理 | 原因 |
|------|----------|------|
| `add_message()` | 清除缓存 | 消息列表变化 |
| `switch_session()` | 清除缓存 | 切换后数据可能变化 |
| `set_session_file()` | 清除缓存 | 文件关联变化 |
| `compress_context()` | 清除缓存 | 摘要变化 |
| `rename_session()` | 清除缓存 | 标题变化 |
| `delete_session()` | 清除缓存 | 会话删除 |

---

## 七、实际应用场景

### 7.1 场景一：多轮数据分析

```python
# 初始化
cm = ContextManager()

# 用户提问 1
cm.add_message("user", "帮我分析销售数据")
cm.add_message("assistant", "请先上传文件", intent="DATA")

# 用户上传文件
cm.set_session_file(session_id, "sales.xlsx")

# 用户提问 2（依赖上下文）
cm.add_message("user", "按地区拆分")
# 系统知道：当前有销售数据文件，之前是 DATA 意图

# 构建增强查询
enhanced = cm.build_enhanced_query("按地区拆分")
# 输出: "[上下文: 最近对话类型: DATA; 已上传数据文件] 按地区拆分"
```

### 7.2 场景二：长对话压缩

```python
# 假设已有 20 轮对话
stats = cm.get_session_stats()
print(f"消息数: {stats['message_count']}")  # 输出: 40

# 触发压缩
summary = cm.compress_context()
print(f"摘要: {summary}")

# 后续 LLM 调用
llm_context = cm.build_context_for_llm()
# 输出: [{"role": "system", "content": "之前的对话摘要：..."}, ...]
```

### 7.3 场景三：会话统计

```python
stats = cm.get_session_stats()

# 输出示例
{
    "session_id": "session_001",
    "title": "销售数据分析",
    "message_count": 15,
    "user_message_count": 7,
    "assistant_message_count": 8,
    "rag_query_count": 2,
    "data_query_count": 5,
    "has_file": True,
    "has_summary": False,
    "created_at": "2026-02-27 10:00:00",
    "updated_at": "2026-02-27 11:30:00"
}
```

---

## 八、总结与展望

### 8.1 设计亮点

| 方面 | 设计 | 说明 |
|------|------|------|
| **数据结构** | SessionContext | 统一的会话上下文数据结构 |
| **存储架构** | 双层存储 | 内存缓存 + 数据库持久化 |
| **压缩机制** | LLM 摘要 | 智能压缩长对话 |
| **缓存策略** | 写时失效 | 数据变更时清除缓存 |
| **上下文增强** | 意图追踪 | 将历史意图融入查询 |

### 8.2 配置参数

```python
MAX_CONTEXT_MESSAGES = 20      # LLM 上下文最大消息数
MAX_SUMMARY_LENGTH = 2000      # 摘要最大长度
COMPRESS_THRESHOLD = 15        # 压缩阈值（消息数）
```

### 8.3 后续规划

| 功能 | 说明 | 优先级 |
|------|------|--------|
| 增量压缩 | 只压缩新增消息，保留最近消息 | 🟡 中 |
| 多模态支持 | 支持图片、文件等非文本消息 | 🟡 中 |
| 会话导出 | 导出会话为 Markdown/JSON | 🟢 低 |
| 会话搜索 | 按内容搜索历史会话 | 🟢 低 |

---

## 总结

ContextManager 是 OpsMind 项目的"记忆中枢"，负责：

1. **会话管理**：创建、切换、删除、重命名
2. **上下文构建**：为 LLM 准备多轮对话历史
3. **上下文压缩**：智能摘要长对话，优化 token 使用
4. **文件关联**：管理上传文件与会话的绑定关系

通过双层存储架构和智能压缩机制，实现了高效、可靠的上下文管理，为多轮对话提供了坚实的基础设施。

---

*本文由 OpsMind 技术团队撰写，转载请注明出处。*
