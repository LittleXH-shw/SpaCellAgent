# src/code_programmer.py

from langchain_core.prompts import PromptTemplate
from src.utils.response_utils import extract_response_content
import os
from src.utils.path_utils import normalize_path_slashes

class CodeProgrammer:
    """
    代码生成器，负责根据工具选择器提供的工具，生成完成当前任务的代码。
    """
    def __init__(self, llm, data_file_path, language: str = "python"):
        self.llm = llm
        self.data_file_path = data_file_path
        self.language = (language or "python").lower()
        # 定义 TI 结果导出的统一规范（用于轨迹推断相关步骤）
        # Python / Scanpy 版本
        self.ti_output_requirements_python = """
- 如果当前任务步骤与“轨迹推断 / 伪时间 / trajectory inference / TI 分析 / PAGA / DPT”等相关，
  则在完成该步骤的主要分析后，必须额外导出以下 CSV 文件（假设使用 pandas 和 Scanpy）：
  
  1）cell_info.csv
     - 从 adata.obs 中导出，至少包含：
       - 一列 `cell_id`：等于 adata.obs_names
       - 其它列需要包含 adata.obs 中的聚类标签，如果存在。
     - 保存示例（伪代码）：
       import pandas as pd
       cell_info = adata.obs.copy()
       cell_info["cell_id"] = cell_info.index.astype(str)
       cell_info.reset_index(drop=True, inplace=True)
       cell_info.to_csv(os.path.join(output_dir, "cell_info.csv"), index=False)

  2）milestone_network.csv
     - 表示轨迹拓扑图的边（里程碑/聚类之间的连接），每行一条边：
       - `from`：起始里程碑 ID，例如聚类名（数字标签，0,1,2,...）
       - `to`：终止里程碑 ID，例如聚类名（数字标签，0,1,2,...）
       - `length`：边长，如无特殊信息可设为 1.0
       - `directed`：是否有向（True / False），通常根据 root 方向从根指向其余节点
     - 对于 PAGA 或其它基于聚类的 TI 方法，可以从聚类图或 PAGA 图中构建该表，directed 设为 False。
     - 保存为 CSV，列名必须为 from, to, length, directed。

  3）milestone_percentages.csv
     - 表示每个细胞对各里程碑的归属程度：
       - 列：`cell_id`, `milestone_id`, `percentage`
       - 对于每个 cell_id，所有 milestone_id 的 percentage 之和应为 1。
     - 如果只有硬聚类：
       - 对属于某聚类的细胞，将对应里程碑的 percentage 设为 1，其余为 0。
     - 如果算法能给出软分配，可以使用软分配，但必须保证每个细胞的百分比归一化到 1。
     - 保存为 CSV，列名必须为 cell_id, milestone_id, percentage。

  4）cell_clusters.csv
     - 表示每个细胞对各聚类的归属程度：
        - 目的：提供 cell_id 与聚类标签的明确对应关系，避免只出现数字后无法回溯到细胞。
     - 文件格式（长表 long-form）：
       - 列名必须为：cell_id, cluster_id
       - 其中：
         - cell_id：等于 adata.obs_names
         - cluster_id：聚类标签（0,1,2,...），必须与milestone_network.csv中的cluster_id格式一致，都为int

     - 同时要求：
       - milestone_percentages.csv 的 milestone_id 必须使用上述 cluster_id（数字标签，而不是原始字符串）
       - milestone_network.csv 的 from/to 也必须使用 cluster_id（数字标签）
  5）cluster_pseudotime.csv（按聚类汇总的平均伪时间；不导出每细胞伪时间）
     - cluster_pseudotime.csv：每行一个聚类，至少包含列：
       - `cluster_id`（数字标签，0,1,2,...，必须与 cell_clusters.csv / milestone_network.csv 一致）
       - `pseudotime_mean`（该聚类内细胞伪时间的平均值）
       - `pseudotime_median`（可选：中位数，建议同时输出以增强稳健性）
       - `n_cells`（可选：该聚类内细胞数量）
     - 获取伪时间的优先级（按顺序找第一个存在的列）：
       - adata.obs["dpt_pseudotime"]
       - adata.obs["pseudotime"]
       - adata.obs["latent_time"]
     - 如果以上列都不存在，则必须：
       - 先运行相应算法生成伪时间（例如 DPT），再导出该文件
     - 聚类列（用于汇总）的获取优先级：
       - adata.obs["leiden"]（优先）
       - adata.obs["louvain"]
       - adata.obs["clusters"] / adata.obs["cluster"]
       - 若不存在则必须先聚类
     - 重要：如果聚类列是字符串类别（如 'LT-HSC'），必须映射为 0..K-1 的 cluster_id，并与 cell_clusters.csv 使用相同映射。
     - 保存示例（伪代码，仅导出按聚类汇总结果）：
       import pandas as pd
       import numpy as np

       # 伪时间列
       pt_key_candidates = ["dpt_pseudotime", "pseudotime", "latent_time"]
       pt_key = next((k for k in pt_key_candidates if k in adata.obs.columns), None)
       if pt_key is None:
           raise ValueError("未找到伪时间列，请先运行 DPT/其他方法生成伪时间后再导出 cluster_pseudotime.csv")
       pt = pd.to_numeric(adata.obs[pt_key], errors="coerce")

       # 聚类列（用于按聚类汇总）
       cluster_key_candidates = ["leiden", "louvain", "clusters", "cluster"]
       cluster_key = next((k for k in cluster_key_candidates if k in adata.obs.columns), None)
       if cluster_key is None:
           raise ValueError("未找到聚类列（leiden/louvain/clusters/cluster），请先聚类后再导出 cluster_pseudotime.csv")

       clusters = adata.obs[cluster_key].astype(str)
       cats = pd.Categorical(clusters).categories
       cat_to_id = {c: i for i, c in enumerate(cats)}
       cluster_id = clusters.map(cat_to_id).astype(int)

       # cluster-level pseudotime summary
       cluster_pseudotime_df = (
           pd.DataFrame({"cluster_id": cluster_id.values, "pseudotime": pt.values})
           .dropna(subset=["pseudotime"])
           .groupby("cluster_id", as_index=False)
           .agg(
               pseudotime_mean=("pseudotime", "mean"),
               pseudotime_median=("pseudotime", "median"),
               n_cells=("pseudotime", "size")
           )
           .sort_values("cluster_id")
       )
       cluster_pseudotime_df.to_csv(os.path.join(output_dir, "cluster_pseudotime.csv"), index=False)
  6）（可选）expression.csv
     - 如果实现简单，请导出细胞 × 基因表达矩阵：
       - 行：cell_id（来自 adata.obs_names）
       - 列：gene_id（来自 adata.var_names）
       - 数值：使用 adata.X（可以是 log-normalized 表达）
     - 示例（大数据时注意不要一次性转成密集矩阵）：
       import pandas as pd
       expr = adata.to_df()  # 或者使用 adata.layers[...]，根据实际情况
       expr.insert(0, "cell_id", expr.index.astype(str))
       expr.to_csv(os.path.join(output_dir, "expression.csv"), index=False)

  7）输出目录
     - output_dir 可以设为：
       - 与当前中间结果 h5ad 同一目录，或
       - 在该目录下新建子目录 "ti_results"。
     - 请在代码中明确创建该目录（使用 os.makedirs(output_dir, exist_ok=True)）。
"""
        # R / monocle3 版本：强制通过 monocle3-cds2csv 严格导出 TI 结果
        self.ti_output_requirements_r = """
- 如果当前任务步骤与“轨迹推断 / 伪时间 / trajectory inference / TI 分析”等相关，
  且使用 monocle3，请**强制**按如下方式导出轨迹结果，而不要手写简化版里程碑逻辑。

  0）表达矩阵与细胞 ID 格式（强制）
     - 在 R / monocle3 环境中，**表达矩阵必须是 基因 × 细胞（genes × cells）** 的形式：
       - 行（rownames）= 基因 ID（gene_id / feature_id）
       - 列（colnames）= 细胞 ID（cell_id，例如 A10、A11、GSM...）
     - 对于 monocle3 的 `cell_data_set`：
       - `counts(cds)` / `exprs(cds)` 等同样必须满足：行=基因，列=细胞
       - `reducedDims(cds)[[reduction_method]]` 的**行名必须是细胞 ID**，而不是基因名
     - **严禁**出现以下错误用法：
       - 使用 `cells × genes` 矩阵（行=cell，列=gene）直接传给 `new_cell_data_set(expression_data=...)`，导致行列颠倒
       - 将 `rownames(reducedDims(cds)[[...]] )` 为基因名的对象传给 `convertMonocle3CDSToDynWrap`，使得后续 `cell_id` 变成基因名
       - 在任何 CSV（如 `milestone_percentages.csv`, `dimred.csv`, `cell_metadata.csv`）中，把基因名当作 `cell_id`
     - 如果是从 Seurat 对象转换，请确保：
       - 使用 `GetAssayData(seurat_obj, assay=..., slot='counts' 或 layer='counts')` 得到的矩阵是 行=基因、列=细胞
       - 然后直接作为 `new_cell_data_set(expression_data = expression_matrix, ...)` 的输入，
         不要再做额外的转置；如果输入对象本身是 `cells × genes`，必须先显式 `t()` 纠正。

  1）前置条件：构建并训练好的 monocle3 `cell_data_set` 对象 `cds`
     - `cds` 必须是 monocle3 提供的 `cell_data_set` 对象。
     - 在调用转换函数之前，必须已经完成以下步骤（以 UMAP 为例）：
       - `cds <- preprocess_cds(cds, ...)`
       - `cds <- reduce_dimension(cds, reduction_method = "UMAP")`
       - `cds <- cluster_cells(cds, reduction_method = "UMAP")`
       - `cds <- learn_graph(cds, reduction_method = "UMAP")`
     - 特别重要：在所选的 `reduction_method` 上，以下槽位必须存在：
       - `reducedDims(cds)[[reduction_method]]`               # 细胞在该降维空间的坐标
       - `cds@principal_graph[[reduction_method]]`            # 主图 / MST
       - `cds@principal_graph_aux[[reduction_method]]$dp_mst` # 辅助 MST 坐标

  2）reduction_method 参数
     - 字符串，指定使用哪种降维空间的轨迹（必须与前面 monocle3 分析中使用的名称完全一致）。
     - 典型值：`\"UMAP\"`，对应：
       - `reducedDims(cds)$UMAP`
       - `cds@principal_graph[[\"UMAP\"]]`
       - `cds@principal_graph_aux[[\"UMAP\"]]$dp_mst`

  3）通过 monocle3-cds2csv 脚本导出 dynwrap 兼容结果
     - 假设工作目录为 CellAgent 项目根目录，且 `convertMonocle3CDSToDynWrap` 脚本位于 `src/utils/trans.r`，
       请按如下方式调用该脚本，而不要自己拼接 milestone_network / milestone_percentages：
       ```r
       # 加载转换脚本（相对路径基于 CellAgent 项目根目录；如工作目录不同，请自行调整）
       source(\"src/utils/trans.r\")  # 或使用正确的相对/绝对路径

       # 设置输出目录（建议使用数据目录下的子目录，例如 \"ti_results\"）
       output_dir <- \"ti_results\"
       if (!dir.exists(output_dir)) {
         dir.create(output_dir, recursive = TRUE)
       }

       # 调用转换函数，将 monocle3 CDS 严格转换为 dynwrap 结果
       convertMonocle3CDSToDynWrap(
         cds             = cds,
         reduction_method = \"UMAP\",   # 或者你在上游分析中实际使用的 reduction_method
         output_dir      = output_dir
       )
       ```

  4）转换脚本会自动导出的核心文件（位于 `output_dir` 中）
     - `milestone_percentages.csv`：
       - 每行一个细胞在各里程碑上的归属（可能是 soft assignment），
         列一般包含：`cell_id`, `milestone_id`, `percentage`。
       - **强制要求**：`cell_id` 列必须是细胞 ID（例如 A10、GSM...），不得是基因名；
         这一点由 `convertMonocle3CDSToDynWrap` 根据 `reducedDims(cds)` 的行名自动决定，
         因此必须确保 `reducedDims(cds)[[reduction_method]]` 的行名是细胞，而不是基因。
     - `trajectory_edges.csv`：
       - 里程碑网络（边列表），等价于 dynwrap 中的 `milestone_network`，可以在需要时重命名为 `milestone_network.csv`。
     - `dimred.csv`：
       - 细胞在降维空间中的坐标，列一般包含：`cell_id`, `dim_1`, `dim_2`。
     - `dimred_milestone.csv`：
       - 里程碑在降维空间中的坐标，列一般包含：`milestone_id`, `dim_1`, `dim_2`。
     - `progressions.csv`：
       - 细胞沿边的进度信息，用于更精细的轨迹展示或分析。
     - `cell_metadata.csv`：
       - 细胞元数据，包含原始 `colData(cds)` 信息以及 `cell_id`。

  5）后续使用说明
     - 在后续的 Python/R 评价脚本中，你可以直接使用上述 CSV 文件来构建 dynwrap 轨迹对象，
       而无需在当前步骤“再造一遍” milestone_network/milestone_percentages。
     - 例如，可以读取 `trajectory_edges.csv` 作为 `milestone_network`，
       读取 `milestone_percentages.csv` 作为 `milestone_percentages`，然后传入 dynwrap/dyneval 进行指标计算。
"""
        # 定义代码生成器的系统提示（Python / R）
        self.prompt_template_python = """你是一名专业的生物信息学代码编写专家。
请根据以下信息，编写完成当前任务步骤的 Python 代码。

用户需求：
{user_requirements}

数据描述：
{data_description}

历史代码：
{historical_code}

当前任务步骤：
{step_description}

选定工具及其文档：
{tools_docs}

**重要：数据加载策略**
{data_loading_strategy}

人类专家经验：
- **注意**：Python 中函数参数使用下划线命名，不要使用点号（如 do_scale，不是 do.scale）

要求：
- 使用选定的工具完成任务。
- 代码应包括必要的导入和数据加载。
- **数据加载**：{data_loading_instruction}
- **数据保存**：在代码末尾，必须添加保存中间结果的代码：`adata.write_h5ad('{intermediate_file_path}')`，这样后续步骤可以使用处理后的数据。
- 代码中应使用数据文件路径：{data_file_path}
- **必须使用正确的 Python 语法**
- 如果当前步骤涉及“轨迹推断 / 伪时间 / trajectory inference / TI 分析 / PAGA / DPT”等，请遵循以下额外输出规范：
{ti_output_requirements}
- 请勿添加任何解释或注释，只需提供代码。
- 输出格式为代码块，使用 ```python 和 ``` 包裹。

"""

        self.prompt_template_r = """你是一名专业的生物信息学代码编写专家。
请根据以下信息，编写完成当前任务步骤的 R 代码（Bioconductor/Seurat/monocle3/slingshot 生态）。

用户需求：
{user_requirements}

数据描述：
{data_description}

历史代码：
{historical_code}

当前任务步骤：
{step_description}

选定工具及其文档：
{tools_docs}

**重要：数据加载策略**
{data_loading_strategy}

要求：
- 使用选定的工具完成任务。
- 代码应包括必要的 library() 加载与数据读取。
- **对象命名要求（强制）**：将主要单细胞对象命名为 `seurat_obj`。
- **数据加载**：{data_loading_instruction}
- **数据保存**：在代码末尾，必须添加保存中间结果的代码：`saveRDS(seurat_obj, '{intermediate_file_path}')`，这样后续步骤可以使用处理后的数据。
- 代码中应使用数据文件路径：{data_file_path}
- **必须使用正确的 R 语法**（不要输出 Python 语法）。
- 如果当前步骤涉及“轨迹推断 / 伪时间 / trajectory inference / TI 分析”等，请遵循以下轨迹输出规范：
{ti_output_requirements}
- 请勿添加任何解释或注释，只需提供代码。
- 输出格式为代码块，使用 ```r 和 ``` 包裹。
"""

    def generate_code(self, step_description, user_requirements, data_description, global_memory, tools_docs, local_memory, previous_intermediate_file=None, current_intermediate_file=None):
        """
        生成代码
        
        参数:
            previous_intermediate_file: 前一步的中间结果文件路径（如果存在）
            current_intermediate_file: 当前步骤的中间结果文件路径（用于保存）
        """
        # 路径标准化：将 \ 转为 /，避免 R 字符串转义问题；同时 Python 侧也兼容 /
        data_file_path_norm = normalize_path_slashes(self.data_file_path)
        prev_file_norm = normalize_path_slashes(previous_intermediate_file) if previous_intermediate_file else None
        curr_file_norm = normalize_path_slashes(current_intermediate_file) if current_intermediate_file else None

        # 确定数据加载策略（按语言区分）
        if self.language == "r":
            if prev_file_norm and os.path.exists(previous_intermediate_file):
                data_loading_strategy = f"""
**前一步的中间结果文件存在**：{prev_file_norm}
**重要**：请从中间结果文件加载数据，而不是从原始文件加载。
使用：`seurat_obj <- readRDS("{prev_file_norm}")`
这样可以保留前一步的所有处理结果（如预处理、降维、聚类等）。
"""
                data_loading_instruction = f'从中间结果文件加载：`seurat_obj <- readRDS("{prev_file_norm}")`'
            else:
                data_loading_strategy = """
**这是第一步或前一步没有中间结果文件**：请从原始数据文件加载数据。
"""
                data_loading_instruction = (
                    f'从原始数据文件加载：如果是 RDS 则 `seurat_obj <- readRDS("{data_file_path_norm}")`；'
                    f'如果是 h5ad，则优先使用 zellkonverter：`seurat_obj <- Seurat::as.Seurat(zellkonverter::readH5AD("{data_file_path_norm}"))`。'
                )
        else:
            if prev_file_norm and os.path.exists(previous_intermediate_file):
                data_loading_strategy = f"""
**前一步的中间结果文件存在**：{prev_file_norm}
**重要**：请从中间结果文件加载数据，而不是从原始文件加载。
使用：`adata = sc.read_h5ad('{prev_file_norm}')`
这样可以保留前一步的所有处理结果（如预处理、降维、聚类等）。
"""
                data_loading_instruction = f"从中间结果文件加载：`adata = sc.read_h5ad('{prev_file_norm}')`"
            else:
                data_loading_strategy = """
**这是第一步或前一步没有中间结果文件**：请从原始数据文件加载数据。
"""
                data_loading_instruction = f"从原始数据文件加载：`adata = sc.read_h5ad('{data_file_path_norm}')`"
        
        # 确定中间结果文件路径
        if curr_file_norm:
            intermediate_file_path = curr_file_norm
        else:
            # 如果没有指定，使用默认路径
            base_path = os.path.splitext(data_file_path_norm)[0]
            intermediate_file_path = f"{base_path}_intermediate.h5ad"

        # 根据步骤描述和用户需求判断是否为 TI 相关步骤
        step_text = (step_description or "") + " " + (user_requirements or "")
        step_text_lower = step_text.lower()
        ti_keywords = [
            "trajectory", "pseudotime", "ti 分析", "轨迹", "发育轨迹",
            "paga", "dpt", "trajectory inference", "trajectory analysis"
        ]
        if any(kw in step_text_lower for kw in ti_keywords):
            if self.language == "r":
                ti_output_requirements = self.ti_output_requirements_r
            else:
                ti_output_requirements = self.ti_output_requirements_python
        else:
            ti_output_requirements = "（当前步骤与轨迹推断无关，可忽略 TI 输出要求，不需要导出上述 CSV 文件。）"

        prompt = PromptTemplate(
            input_variables=[
                "user_requirements",
                "data_description",
                "historical_code",
                "step_description",
                "tools_docs",
                "data_file_path",
                "data_loading_strategy",
                "data_loading_instruction",
                "intermediate_file_path",
                "ti_output_requirements",
            ],
            template=(self.prompt_template_r if self.language == "r" else self.prompt_template_python)
        )
        formatted_prompt = prompt.format(
            user_requirements=user_requirements,
            data_description=data_description,
            historical_code=global_memory.get_all_code(),
            step_description=step_description,
            tools_docs=tools_docs,
            data_file_path=data_file_path_norm,
            data_loading_strategy=data_loading_strategy,
            data_loading_instruction=data_loading_instruction,
            intermediate_file_path=intermediate_file_path,
            ti_output_requirements=ti_output_requirements,
        )

        # 使用 LLM 获取响应
        response = self.llm.invoke(formatted_prompt)
        code = self.extract_code(response)
        analysis = self.extract_analysis(response)
        
        # 确保代码末尾包含保存中间结果的逻辑
        if curr_file_norm:
            if self.language == "r":
                if 'saveRDS' not in code:
                    code += f"\n\n# 保存中间结果，供后续步骤使用\nsaveRDS(seurat_obj, '{curr_file_norm}')"
                    print(f"已自动添加保存中间结果的代码: {curr_file_norm}")
            else:
                if 'write_h5ad' not in code:
                    # 如果代码中没有保存逻辑，自动添加
                    code += f"\n\n# 保存中间结果，供后续步骤使用\nadata.write_h5ad('{curr_file_norm}')"
                    print(f"已自动添加保存中间结果的代码: {curr_file_norm}")
        
        return code, analysis

    def optimize_code(self, evaluation_feedback, local_memory, execution_result=None, attempt_number=None, current_intermediate_file=None, error_pattern_library=None):
        """
        根据评估器的反馈和本地内存，优化代码
        
        参数:
            evaluation_feedback: LLM 的评估文本
            local_memory: 之前所有尝试的代码
            execution_result: 代码执行结果（包含完整错误信息）
            attempt_number: 当前尝试次数（用于提示避免重复错误）
        """
        # 构建之前的尝试信息，包括错误信息
        previous_attempts_list = []
        for item in local_memory:
            attempt_info = f"尝试 {item['attempt']} 的代码：\n{item['code']}"
            if item.get('execution_result'):
                attempt_info += f"\n\n尝试 {item['attempt']} 的执行结果：\n{item['execution_result'][:500]}"
            previous_attempts_list.append(attempt_info)
        previous_attempts = "\n\n" + "="*50 + "\n\n".join(previous_attempts_list)
        
        # 提取错误模式（简化版）
        error_type = None
        if execution_result:
            error_types = ['SyntaxError', 'NameError', 'TypeError', 'ValueError', 
                          'ImportError', 'ModuleNotFoundError', 'AttributeError', 
                          'KeyError', 'IndexError', 'FileNotFoundError']
            for et in error_types:
                if et in execution_result:
                    error_type = et
                    break
        
        attempt_info_text = ""
        if attempt_number:
            attempt_info_text = f"\n**当前尝试次数**：第 {attempt_number} 次（共允许最多 3 次）\n"
            if attempt_number >= 2:
                attempt_info_text += f"**警告**：这是第 {attempt_number} 次尝试，如果之前的错误仍然存在，必须采用完全不同的实现方法！\n"
        
        error_type_text = ""
        if error_type:
            error_type_text = f"\n**当前错误类型**：{error_type}\n"
        
        # 错误模式库：命中错误后给出定向修复提示（优先级高于普通 evaluation_feedback）
        error_library_section = ""
        try:
            if error_pattern_library and execution_result:
                m = error_pattern_library.match(execution_result)
                if m and m.fix_hint:
                    error_library_section = f"""
**错误模式库命中（优先执行以下修复策略）**
- 错误类型：{m.error_type}
- 说明：{m.description}
- 修复策略：{m.fix_strategy}

修复提示（请先按此修复，再考虑其它改动）：
{m.fix_hint}

"""
        except Exception:
            # 错误库不应阻断主流程
            error_library_section = ""
        
        if self.language == "r":
            prompt_template = """你是一名专业的生物信息学代码编写专家。
请根据以下信息，优化之前编写的 R 代码：{attempt_info}{error_type}{error_library_section}

**重要：避免重复错误**
- 仔细检查"之前的尝试"部分，确保新代码不会产生相同的错误
- 如果当前错误与之前的错误相同或相似，说明之前的修复方案无效，需要采用完全不同的方法
- 不要只是微调代码，如果错误重复出现，考虑从根本上改变实现方式
- 如果这是第 2 次或第 3 次尝试，且错误与之前相同，必须采用完全不同的实现方法
- 不要重复使用相同的代码模式，即使只是修改参数

评估反馈：
{evaluation_feedback}

执行结果（包含完整错误信息）：
{execution_result}

之前的尝试：
{previous_attempts}

**特别注意**：
- 如果错误信息提到缺少 R 包（例如 “there is no package called …”），请修改实现以避免依赖该包，或改用更常见的替代包（尽量使用 Seurat/monocle3/slingshot 的主流程）。
- 如果数据读取失败，请优先检查输入格式（h5ad vs rds）并使用合适的读取方式。
- 确保最终对象名为 seurat_obj，并在末尾 saveRDS。

请重新编写优化后的代码，输出格式为代码块，使用 ```r 和 ``` 包裹。
"""
        else:
            prompt_template = """你是一名专业的生物信息学代码编写专家。
请根据以下信息，优化之前编写的代码：{attempt_info}{error_type}{error_library_section}

**重要：避免重复错误**
- 仔细检查"之前的尝试"部分，确保新代码不会产生相同的错误
- 如果当前错误与之前的错误相同或相似，说明之前的修复方案无效，需要采用完全不同的方法
- 不要只是微调代码，如果错误重复出现，考虑从根本上改变实现方式
- 如果这是第 2 次或第 3 次尝试，且错误与之前相同，必须采用完全不同的实现方法
- 不要重复使用相同的代码模式，即使只是修改参数

评估反馈：
{evaluation_feedback}

执行结果（包含完整错误信息）：
{execution_result}

之前的尝试：
{previous_attempts}

**错误修复优先级和详细要求**：

1. **语法错误（SyntaxError）** - 最高优先级，必须立即修复：
   - 确保使用正确的 Python 语法
   - 函数参数使用下划线命名（如 do_scale），不要使用点号（如 do.scale）
   - 不要混淆 R 语言和 Python 语法
   - 确保所有括号、引号匹配
   - 仔细阅读完整的 Traceback，找到语法错误的准确位置

2. **导入错误（ImportError、ModuleNotFoundError）** - 使用替代方案：
   - **如果是缺少外部依赖包**（如 ModuleNotFoundError: No module named 'skmisc'、'scikit-misc'）：
     * 不要尝试安装包或添加导入语句
     * 应该修改代码，使用不需要该依赖的替代方案
     * 例如：如果 highly_variable_genes 使用 flavor='seurat_v3' 需要 scikit-misc，改为 flavor='seurat'
     * 例如：如果某个功能需要特定包但未安装，改用不需要该包的替代方法
   - **如果是缺少标准库或已安装包的导入**（如 NameError: name 'scipy' is not defined）：
     * 添加相应的导入语句（如 `import scipy`）

3. **名称错误（NameError）** - 检查变量名和作用域：
   - 检查变量名是否正确拼写
   - 检查变量是否在正确的作用域中定义
   - 检查是否缺少必要的导入

4. **类型错误（TypeError、ValueError）** - 检查数据类型和函数参数：
   - 检查函数参数的类型是否正确
   - 检查函数参数的数量和顺序
   - 检查数据结构的类型（如 DataFrame vs Series）

5. **属性错误（AttributeError）** - 检查对象属性和方法：
   - 检查对象是否有该属性或方法
   - 检查对象类型是否正确

**特别注意**：
- 如果错误信息提到需要安装某个包（如 "Please install skmisc package"、"No module named 'xxx'"），说明该功能需要外部依赖
- 应该修改代码使用不需要该依赖的替代方案，而不是尝试安装包或添加导入
- 例如：highly_variable_genes 的 seurat_v3 flavor 需要 scikit-misc，应该改用 seurat flavor
- 仔细阅读完整的 Traceback，找到错误的根本原因，不要只修复表面症状
- 确保所有函数调用使用正确的参数名和格式
- 确保代码逻辑正确，能够完成当前任务步骤

请重新编写优化后的代码，输出格式为代码块，使用 ```python 和 ``` 包裹。
"""

        # 如果 execution_result 太长，智能截取（保留 Traceback 的关键部分）
        if execution_result and len(execution_result) > 3000:
            # 优先保留 Traceback 的开头（错误类型和位置）和结尾（具体错误消息）
            lines = execution_result.split('\n')
            
            # 找到 Traceback 的关键行
            traceback_start = 0
            error_message_line = len(lines) - 1
            
            for i, line in enumerate(lines):
                if 'Traceback' in line:
                    traceback_start = i
                if any(err in line for err in ['Error:', 'Exception:']):
                    error_message_line = i
            
            # 保留开头（Traceback 开始）和结尾（错误消息）
            if error_message_line - traceback_start < 50:
                # 如果错误信息集中，保留整个区域
                execution_result_short = '\n'.join(lines[traceback_start:])
            else:
                # 如果错误信息分散，保留开头和结尾
                execution_result_short = '\n'.join(lines[traceback_start:traceback_start+30]) + \
                                        "\n\n... [中间部分已省略] ...\n\n" + \
                                        '\n'.join(lines[max(0, error_message_line-10):])
        else:
            execution_result_short = execution_result or "无执行结果"

        prompt = PromptTemplate(
            input_variables=["attempt_info", "error_type", "error_library_section", "evaluation_feedback", "previous_attempts", "execution_result"],
            template=prompt_template
        )
        formatted_prompt = prompt.format(
            attempt_info=attempt_info_text,
            error_type=error_type_text,
            error_library_section=error_library_section,
            evaluation_feedback=evaluation_feedback,
            previous_attempts=previous_attempts,
            execution_result=execution_result_short
        )

        # 使用 LLM 获取响应
        response = self.llm.invoke(formatted_prompt)
        code = self.extract_code(response)
        analysis = self.extract_analysis(response)
        
        # 确保代码末尾包含保存中间结果的逻辑（如果指定了中间文件路径）
        if current_intermediate_file:
            if self.language == "r":
                if 'saveRDS' not in code:
                    code += f"\n\n# 保存中间结果，供后续步骤使用\nsaveRDS(seurat_obj, '{current_intermediate_file}')"
                    print(f"已自动添加保存中间结果的代码: {current_intermediate_file}")
            else:
                if 'write_h5ad' not in code:
                    # 如果代码中没有保存逻辑，自动添加
                    code += f"\n\n# 保存中间结果，供后续步骤使用\nadata.write_h5ad('{current_intermediate_file}')"
                    print(f"已自动添加保存中间结果的代码: {current_intermediate_file}")
        
        return code, analysis

    def extract_code(self, response):
        # 统一提取响应内容（支持 AIMessage 对象和字符串）
        response_str = extract_response_content(response)

        if self.language == "r":
            start = response_str.find('```r')
            end = response_str.find('```', start + 4)
            if start != -1 and end != -1:
                return response_str[start+4:end].strip()
            return response_str.strip()

        start = response_str.find('```python')
        end = response_str.find('```', start + 9)
        if start != -1 and end != -1:
            return response_str[start+9:end].strip()
        return response_str.strip()

    def extract_analysis(self, response):
        # 如果有分析文本，可以在此提取
        return ""
