# src/tools/tool_registry.py

class ToolRegistry:
    """
    工具注册表，管理所有可用的工具。
    """
    def __init__(self):
        # 定义可用的工具及其描述 + 语言标签（python / r）
        # 说明：language 用于在选择工具时过滤，避免“选了 R 工具却生成 Python 代码”或反之。
        self.tools = {
            # Python 栈
            "Scanpy": {
                "description": "An open-source Python toolkit for analyzing single-cell gene expression data.",
                "language": "python",
            },
            "Squidpy": {
                "description": "A Python framework for spatial transcriptomics/omics analysis built on top of Scanpy.",
                "language": "python",
            },
            "PAGA": {
                "description": "A Python algorithm for inferring developmental trajectories and cellular population topology from single-cell data.",
                "language": "python",
            },
            "DPT": {
                "description": "A Python algorithm (Diffusion Pseudotime) for inferring developmental trajectories from single-cell data.",
                "language": "python",
            },
            "slingshot": {
                "description": "An Python package for trajectory inference using principal curves (slingshot).",
                "language": "python",
            },
            # R 栈（用于整体 R 流程）
            "Seurat": {
                "description": "An R toolkit for single-cell genomics (QC, normalization, clustering, visualization).",
                "language": "r",
            },
            "monocle3": {
                "description": "An R package for trajectory inference and pseudotime analysis (monocle3).",
                "language": "r",
            },
            
            
        }

    def get_available_tools(self, language=None):
        """
        获取可用工具列表。

        参数:
            language: 'python' / 'r'；若为 None 则返回全部
        """
        tools = []
        for name, meta in self.tools.items():
            if isinstance(meta, str):
                # 兼容旧格式
                meta = {"description": meta, "language": "python"}
            if language and meta.get("language") != language:
                continue
            tools.append({"name": name, "description": meta.get("description", ""), "language": meta.get("language", "python")})
        return tools

    def get_tools_docs(self, tool_names):
        # 返回选定工具的名称和描述
        docs = []
        for name in tool_names:
            meta = self.tools.get(name, {"description": "", "language": "python"})
            if isinstance(meta, str):
                meta = {"description": meta, "language": "python"}
            docs.append({"name": name, "description": meta.get("description", ""), "language": meta.get("language", "python")})
        return docs
