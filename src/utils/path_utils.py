def normalize_path_slashes(path: str) -> str:
    """
    将 Windows 路径中的反斜杠 \\ 转换为 /，避免在 R 字符串中触发转义。
    
    - Python 侧一般也能接受 /（Windows API 兼容）
    - 仅做最小替换与 strip，不做绝对路径解析
    """
    if path is None:
        return ""
    p = str(path).strip()
    # 去掉用户可能输入的外层引号
    if (p.startswith('"') and p.endswith('"')) or (p.startswith("'") and p.endswith("'")):
        p = p[1:-1]
    return p.replace("\\", "/")


