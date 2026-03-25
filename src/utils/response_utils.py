# src/utils/response_utils.py

def extract_response_content(response):
    """
    统一提取 LLM 响应的文本内容
    
    支持多种响应类型：
    - AIMessage 对象（来自 ChatOpenAI）
    - 字符串（来自 Ollama 等 BaseLLM）
    
    参数:
        response: LLM 响应对象或字符串
        
    返回:
        str: 提取的文本内容
    """
    if hasattr(response, 'content'):
        # 如果是 AIMessage 对象，提取 content 属性
        return str(response.content)
    elif isinstance(response, str):
        # 如果已经是字符串
        return response
    else:
        # 其他情况，转换为字符串
        return str(response)


