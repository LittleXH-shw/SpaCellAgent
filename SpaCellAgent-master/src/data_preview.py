import json
import scanpy as sc
import numpy as np
import pandas as pd
from src.utils.path_utils import normalize_path_slashes
import os


def _summarize_series(s: pd.Series, max_categories: int = 10):
    """概括一个 obs/var 列，用于放进 prompt。"""
    if pd.api.types.is_numeric_dtype(s):
        if len(s) == 0:
            return {
                "dtype": str(s.dtype),
                "min": None,
                "max": None,
                "mean": None,
            }
        return {
            "dtype": str(s.dtype),
            "min": float(np.nanmin(s.values)),
            "max": float(np.nanmax(s.values)),
            "mean": float(np.nanmean(s.values)),
        }
    else:
        vc = s.astype("str").value_counts().head(max_categories)
        return {
            "dtype": "category_or_str",
            "n_unique": int(s.nunique()),
            "top_categories": vc.to_dict(),
        }


def build_data_structure_str(
    adata,
    max_obs_cols: int = 15,
    max_var_cols: int = 10,
    max_categories: int = 8,
) -> str:
    """
    从 AnnData 对象中构建一个简洁的 data_struc 字符串，用于 LLM prompt.
    """
    info = {}

    # 基本形状
    info["shape"] = {
        "n_cells": int(adata.n_obs),
        "n_genes": int(adata.n_vars),
    }

    # obs 信息
    obs_cols = list(adata.obs.columns)
    info["obs"] = {
        "n_obs_columns": len(obs_cols),
        "obs_columns_preview": obs_cols[:max_obs_cols],
        "columns_detail": {},
    }
    for col in obs_cols[:max_obs_cols]:
        info["obs"]["columns_detail"][col] = _summarize_series(
            adata.obs[col], max_categories=max_categories
        )

    # var 信息
    var_cols = list(adata.var.columns)
    info["var"] = {
        "n_var_columns": len(var_cols),
        "var_columns_preview": var_cols[:max_var_cols],
    }

    # layers 信息
    info["layers"] = list(adata.layers.keys()) if adata.layers else []

    # uns 信息（只列 key，避免太大）
    info["uns_keys"] = list(adata.uns.keys())

    # obsm / varm
    info["obsm_keys"] = list(adata.obsm.keys())
    info["varm_keys"] = list(adata.varm.keys())

    # 转成字符串，供 prompt 使用
    data_struc = json.dumps(info, ensure_ascii=False)
    return data_struc


def preview_data_file(data_file_path: str) -> str:
    """
    读取用户输入的数据文件，打印并返回 data_struc 字符串。
    目前仅对 h5ad（AnnData）文件进行详细预览；
    如果是 rds 或其他格式，则跳过结构解析，返回一个简单占位描述字符串，避免中断主流程。
    """
    data_file_path = normalize_path_slashes(data_file_path)
    ext = os.path.splitext(data_file_path)[1].lower()

    if ext == ".h5ad":
        adata = sc.read_h5ad(data_file_path)
        data_struc = build_data_structure_str(adata)
        print("数据结构预览 data_struc：")
        print(data_struc)
        return data_struc

    # 对于 rds 或其他非 h5ad 格式：跳过详细预览，返回占位信息，避免报错中断
    info = {
        "format": ext.lstrip(".") or "unknown",
        "file_path": data_file_path,
        "note": "preview_data_file 仅对 .h5ad 做结构解析；当前格式将跳过预览，此信息仅作为占位描述传入 LLM。",
    }
    data_struc = json.dumps(info, ensure_ascii=False)
    print("数据结构预览（占位） data_struc：")
    print(data_struc)
    return data_struc


if __name__ == "__main__":
    import sys

    if len(sys.argv) < 2:
        print("用法: python data_preview.py <path_to_h5ad>")
        raise SystemExit(1)

    path = sys.argv[1]
    preview_data_file(path)



