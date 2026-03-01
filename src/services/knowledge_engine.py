"""
MaxKB 知识库引擎
通过 HTTP API 与 MaxKB 知识库进行交互
支持文档检索、Q&A 等功能
"""

import os
import logging
import json
from typing import Dict, List, Optional, Any
import requests
from dotenv import load_dotenv

# 加载环境变量
load_dotenv()

# 配置日志
logger = logging.getLogger(__name__)


class MaxKBEngine:
    """
    MaxKB 知识库引擎
    
    功能：
    - 与 MaxKB API 通信
    - 发送知识库查询请求
    - 处理 API 响应
    - 错误处理和日志记录
    """
    
    # MaxKB API 端点
    ENDPOINTS = {
        "chat": "/api/chat",                    # 聊天/QA 接口
        "search": "/api/search",                # 文档搜索接口
        "knowledge_base": "/api/knowledge_base" # 知识库接口
    }
    
    def __init__(self, 
                 base_url: Optional[str] = None,
                 api_key: Optional[str] = None,
                 timeout: int = 30,
                 log_level: str = "INFO"):
        """
        初始化 MaxKB 引擎
        
        Args:
            base_url: MaxKB 服务器地址（默认从 MAXKB_BASE_URL 读取）
            api_key: MaxKB API Key（默认从 MAXKB_API_KEY 读取）
            timeout: 请求超时时间（秒）
            log_level: 日志级别
        """
        # 配置日志
        logging.basicConfig(level=log_level)
        logger.setLevel(log_level)
        
        # 从环境变量读取配置
        self.base_url = base_url or os.getenv("MAXKB_BASE_URL")
        self.api_key = api_key or os.getenv("MAXKB_API_KEY")
        self.timeout = timeout
        
        # 验证配置
        if not self.base_url:
            raise ValueError("MAXKB_BASE_URL 未设置")
        if not self.api_key:
            raise ValueError("MAXKB_API_KEY 未设置")
        
        # 规范化 base_url
        self.base_url = self.base_url.rstrip('/')
        
        logger.info(f"MaxKB 引擎初始化成功, 服务器: {self.base_url}")
    
    def _get_headers(self) -> Dict[str, str]:
        """获取 HTTP 请求头，包含 API Key 验证"""
        return {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
            "User-Agent": "OpsMind/1.0"
        }
    
    def _make_request(self, 
                     method: str,
                     endpoint: str,
                     data: Optional[Dict[str, Any]] = None,
                     params: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """
        发送 HTTP 请求到 MaxKB API
        
        Args:
            method: HTTP 方法（GET, POST, PUT, DELETE）
            endpoint: API 端点
            data: 请求体数据
            params: 查询参数
        
        Returns:
            API 响应字典
        
        Raises:
            requests.RequestException: 网络请求错误
            ValueError: API 响应错误
        """
        url = f"{self.base_url}{endpoint}"
        headers = self._get_headers()
        
        try:
            logger.debug(f"发送请求: {method} {url}")
            
            if method.upper() == "GET":
                response = requests.get(
                    url,
                    headers=headers,
                    params=params,
                    timeout=self.timeout
                )
            elif method.upper() == "POST":
                response = requests.post(
                    url,
                    headers=headers,
                    json=data,
                    params=params,
                    timeout=self.timeout
                )
            elif method.upper() == "PUT":
                response = requests.put(
                    url,
                    headers=headers,
                    json=data,
                    timeout=self.timeout
                )
            elif method.upper() == "DELETE":
                response = requests.delete(
                    url,
                    headers=headers,
                    timeout=self.timeout
                )
            else:
                raise ValueError(f"不支持的 HTTP 方法: {method}")
            
            # 检查响应状态
            if response.status_code == 401:
                raise ValueError("API Key 无效或已过期")
            elif response.status_code == 403:
                raise ValueError("没有权限访问该资源")
            elif response.status_code == 404:
                raise ValueError("API 端点不存在")
            elif response.status_code >= 400:
                raise ValueError(f"API 错误: {response.status_code} - {response.text}")
            
            # 解析响应
            result = response.json()
            logger.debug(f"API 响应成功")
            
            return result
        
        except requests.ConnectionError as e:
            logger.error(f"连接失败: {str(e)}")
            raise
        except requests.Timeout as e:
            logger.error(f"请求超时: {str(e)}")
            raise
        except json.JSONDecodeError as e:
            logger.error(f"JSON 解析错误: {str(e)}")
            raise
        except Exception as e:
            logger.error(f"请求失败: {str(e)}")
            raise
    
    def ask_knowledge_base(self, 
                          query: str,
                          knowledge_base_id: Optional[str] = None,
                          top_k: int = 5) -> Dict[str, Any]:
        """
        向知识库提问
        
        Args:
            query: 问题文本
            knowledge_base_id: 知识库 ID（如果为空则查询所有知识库）
            top_k: 返回的最相关结果数量
        
        Returns:
            包含答案和相关信息的字典
        """
        try:
            logger.info(f"查询知识库: {query}")
            
            # 构建请求数据
            request_data = {
                "query": query,
                "top_k": top_k
            }
            
            if knowledge_base_id:
                request_data["knowledge_base_id"] = knowledge_base_id
            
            # 发送请求到聊天接口
            response = self._make_request(
                method="POST",
                endpoint=self.ENDPOINTS["chat"],
                data=request_data
            )
            
            logger.info("知识库查询成功")
            
            # 处理响应
            return {
                "status": "success",
                "query": query,
                "answer": response.get("answer") or response.get("response", ""),
                "sources": response.get("sources", []),
                "confidence": response.get("confidence", 0),
                "raw_response": response
            }
        
        except Exception as e:
            logger.error(f"知识库查询失败: {str(e)}")
            return {
                "status": "error",
                "query": query,
                "answer": None,
                "error": str(e)
            }
    
    def search_documents(self,
                        keyword: str,
                        knowledge_base_id: Optional[str] = None,
                        limit: int = 10) -> Dict[str, Any]:
        """
        搜索知识库中的文档
        
        Args:
            keyword: 搜索关键词
            knowledge_base_id: 知识库 ID
            limit: 返回的最大结果数
        
        Returns:
            搜索结果字典
        """
        try:
            logger.info(f"搜索文档: {keyword}")
            
            request_data = {
                "keyword": keyword,
                "limit": limit
            }
            
            if knowledge_base_id:
                request_data["knowledge_base_id"] = knowledge_base_id
            
            response = self._make_request(
                method="POST",
                endpoint=self.ENDPOINTS["search"],
                data=request_data
            )
            
            logger.info("文档搜索成功")
            
            return {
                "status": "success",
                "keyword": keyword,
                "results": response.get("results", []),
                "total": response.get("total", 0),
                "raw_response": response
            }
        
        except Exception as e:
            logger.error(f"文档搜索失败: {str(e)}")
            return {
                "status": "error",
                "keyword": keyword,
                "results": [],
                "error": str(e)
            }
    
    def get_knowledge_bases(self) -> Dict[str, Any]:
        """
        获取所有知识库列表
        
        Returns:
            知识库列表
        """
        try:
            logger.info("获取知识库列表")
            
            response = self._make_request(
                method="GET",
                endpoint=self.ENDPOINTS["knowledge_base"]
            )
            
            logger.info("获取知识库列表成功")
            
            return {
                "status": "success",
                "knowledge_bases": response.get("data", []),
                "total": response.get("total", 0),
                "raw_response": response
            }
        
        except Exception as e:
            logger.error(f"获取知识库列表失败: {str(e)}")
            return {
                "status": "error",
                "knowledge_bases": [],
                "error": str(e)
            }
    
    def health_check(self) -> bool:
        """
        检查 MaxKB 服务是否可用
        
        Returns:
            服务是否可用
        """
        try:
            logger.info("检查 MaxKB 服务健康状态")
            
            response = requests.get(
                f"{self.base_url}/api/health",
                timeout=5
            )
            
            is_healthy = response.status_code == 200
            
            if is_healthy:
                logger.info("MaxKB 服务正常")
            else:
                logger.warning(f"MaxKB 服务异常: {response.status_code}")
            
            return is_healthy
        
        except Exception as e:
            logger.error(f"健康检查失败: {str(e)}")
            return False


# 简化使用接口
def ask_knowledge_base(query: str,
                       knowledge_base_id: Optional[str] = None,
                       top_k: int = 5) -> Dict[str, Any]:
    """
    快速查询知识库的便利函数
    
    Args:
        query: 问题
        knowledge_base_id: 知识库 ID
        top_k: 返回结果数
    
    Returns:
        查询结果
    """
    engine = MaxKBEngine()
    return engine.ask_knowledge_base(query, knowledge_base_id, top_k)


def search_documents(keyword: str,
                     knowledge_base_id: Optional[str] = None,
                     limit: int = 10) -> Dict[str, Any]:
    """
    快速搜索文档的便利函数
    
    Args:
        keyword: 搜索关键词
        knowledge_base_id: 知识库 ID
        limit: 返回结果数
    
    Returns:
        搜索结果
    """
    engine = MaxKBEngine()
    return engine.search_documents(keyword, knowledge_base_id, limit)


if __name__ == "__main__":
    # 演示和测试
    print("=" * 70)
    print("OpsMind MaxKB 知识库引擎 - 演示")
    print("=" * 70)
    
    try:
        # 初始化引擎
        engine = MaxKBEngine()
        
        # 1. 健康检查
        print("\n1. 检查 MaxKB 服务健康状态...")
        print("-" * 70)
        is_healthy = engine.health_check()
        if is_healthy:
            print("✓ MaxKB 服务正常")
        else:
            print("✗ MaxKB 服务不可用")
        
        # 2. 获取知识库列表
        print("\n2. 获取知识库列表...")
        print("-" * 70)
        kb_result = engine.get_knowledge_bases()
        if kb_result["status"] == "success":
            print(f"✓ 找到 {kb_result['total']} 个知识库:")
            for kb in kb_result["knowledge_bases"]:
                print(f"  - {kb.get('name', 'N/A')} (ID: {kb.get('id', 'N/A')})")
        else:
            print(f"✗ 获取失败: {kb_result.get('error', 'Unknown error')}")
        
        # 3. 查询知识库
        print("\n3. 查询知识库...")
        print("-" * 70)
        test_queries = [
            "请假流程是什么？",
            "如何申报费用？",
            "公司的保密制度有什么要求？"
        ]
        
        for query in test_queries:
            print(f"\n  Q: {query}")
            result = engine.ask_knowledge_base(query)
            if result["status"] == "success":
                print(f"  A: {result['answer']}")
                if result["sources"]:
                    print(f"  来源: {', '.join(result['sources'])}")
            else:
                print(f"  错误: {result.get('error', 'Unknown error')}")
        
        # 4. 文档搜索
        print("\n4. 搜索文档...")
        print("-" * 70)
        search_result = engine.search_documents("请假")
        if search_result["status"] == "success":
            print(f"✓ 找到 {search_result['total']} 个相关文档:")
            for doc in search_result["results"][:3]:
                print(f"  - {doc.get('title', 'N/A')}")
        else:
            print(f"✗ 搜索失败: {search_result.get('error', 'Unknown error')}")
    
    except ValueError as e:
        print(f"\n✗ 配置错误: {str(e)}")
        print("\n请确保 .env 文件中包含以下配置:")
        print("  MAXKB_BASE_URL=http://your-maxkb-server:8080")
        print("  MAXKB_API_KEY=your_api_key_here")
    
    except Exception as e:
        print(f"\n✗ 发生错误: {str(e)}")
    
    print("\n" + "=" * 70)
    print("演示完成！")
    print("=" * 70)
