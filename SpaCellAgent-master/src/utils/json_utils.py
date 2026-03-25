# src/utils/json_utils.py

import json
from src.utils.response_utils import extract_response_content

def extract_and_parse_json(response):
    """从 LLM 响应中提取并解析 JSON
    
    支持多种响应类型：
    - AIMessage 对象（来自 ChatOpenAI）
    - 字符串（来自 Ollama 等 BaseLLM）
    """
    try:
        # 统一提取响应内容
        response_str = extract_response_content(response)
        
        # 移除可能的代码块标记（如 ```json 或 ```）
        response_str = response_str.strip()
        if response_str.startswith('```json'):
            response_str = response_str[7:].strip()  # 移除 ```json
        elif response_str.startswith('```'):
            response_str = response_str[3:].strip()  # 移除 ```
        if response_str.endswith('```'):
            response_str = response_str[:-3].strip()  # 移除结尾的 ```
        
        # 尝试找到 JSON 的起始和结束位置
        start = response_str.index('{')
        end = response_str.rindex('}')
        json_str = response_str[start:end+1]
        
        # 解析 JSON 字符串
        return json.loads(json_str)
    except ValueError as e:
        print(f"未能找到有效的 JSON 部分: {str(e)}")
        if 'response_str' in locals():
            print(f"响应内容前500字符: {response_str[:500]}...")
    except json.JSONDecodeError as e:
        print(f"JSON 解析错误: {str(e)}")
        if 'json_str' in locals():
            print(f"尝试解析的 JSON 字符串前500字符: {json_str[:500]}...")
    except Exception as e:
        print(f"提取 JSON 时发生错误: {str(e)}")
        print(f"响应类型: {type(response)}")
    return None
