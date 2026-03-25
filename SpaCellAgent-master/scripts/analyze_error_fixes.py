#!/usr/bin/env python3
"""
离线分析脚本：从 error_fix_events.jsonl 中统计错误修复模式
生成报告和建议的 error_patterns.json 更新

用法：
    python scripts/analyze_error_fixes.py
    python scripts/analyze_error_fixes.py --input ./error_fix_events.jsonl --report ./error_analysis_report.md
"""

import json
import os
import sys
import argparse
from collections import Counter, defaultdict
from pathlib import Path
from datetime import datetime
from typing import List, Dict, Any
import difflib

# 添加项目路径
sys.path.insert(0, str(Path(__file__).parent.parent))

def load_fix_events(jsonl_path: str) -> List[Dict[str, Any]]:
    """加载修复事件记录"""
    events = []
    if not os.path.exists(jsonl_path):
        print(f"警告：文件不存在：{jsonl_path}")
        return events
    
    with open(jsonl_path, 'r', encoding='utf-8') as f:
        for line_num, line in enumerate(f, 1):
            line = line.strip()
            if not line:
                continue
            try:
                event = json.loads(line)
                events.append(event)
            except json.JSONDecodeError as e:
                print(f"警告：第 {line_num} 行 JSON 解析失败：{e}")
                continue
    
    return events

def analyze_error_types(events: List[Dict]) -> Dict[str, Any]:
    """分析错误类型分布"""
    error_type_counter = Counter()
    error_description_counter = Counter()
    
    for event in events:
        error_match = event.get('error_match', {})
        if error_match:
            error_type = error_match.get('error_type', 'Unknown')
            description = error_match.get('description', 'Unknown')
            error_type_counter[error_type] += 1
            error_description_counter[description] += 1
    
    return {
        'error_types': dict(error_type_counter.most_common()),
        'error_descriptions': dict(error_description_counter.most_common())
    }

def analyze_fix_patterns(events: List[Dict]) -> Dict[str, Any]:
    """分析修复模式"""
    fix_strategy_counter = Counter()
    fix_hint_counter = Counter()
    
    # 按错误类型分组，统计修复策略
    error_to_fixes = defaultdict(list)
    
    for event in events:
        error_match = event.get('error_match', {})
        if error_match:
            error_type = error_match.get('error_type', 'Unknown')
            fix_strategy = error_match.get('fix_strategy', 'Unknown')
            fix_hint = error_match.get('fix_hint', '')
            
            fix_strategy_counter[fix_strategy] += 1
            if fix_hint:
                fix_hint_counter[fix_hint[:100]] += 1  # 只取前100字符
            
            error_to_fixes[error_type].append({
                'strategy': fix_strategy,
                'hint': fix_hint
            })
    
    # 找出最常见的修复策略（按错误类型）
    common_fixes_by_error = {}
    for error_type, fixes in error_to_fixes.items():
        strategy_counter = Counter(f['strategy'] for f in fixes)
        common_fixes_by_error[error_type] = dict(strategy_counter.most_common(3))
    
    return {
        'fix_strategies': dict(fix_strategy_counter.most_common()),
        'common_fixes_by_error': common_fixes_by_error
    }

def analyze_code_diffs(events: List[Dict]) -> Dict[str, Any]:
    """分析代码差异模式"""
    diff_patterns = defaultdict(int)
    common_changes = []
    
    for event in events:
        failed_code = event.get('failed_code_snippet', '')
        success_code = event.get('success_code_snippet', '')
        
        if failed_code and success_code:
            # 简单的差异分析：找出添加的行和删除的行
            failed_lines = failed_code.split('\n')
            success_lines = success_code.split('\n')
            
            diff = list(difflib.unified_diff(
                failed_lines, success_lines,
                lineterm='', n=0
            ))
            
            # 提取添加的行（以 + 开头，但不是 +++）
            added_lines = [line[1:] for line in diff if line.startswith('+') and not line.startswith('+++')]
            removed_lines = [line[1:] for line in diff if line.startswith('-') and not line.startswith('---')]
            
            # 统计常见的添加模式
            for line in added_lines[:5]:  # 只取前5行
                line_stripped = line.strip()
                if line_stripped and not line_stripped.startswith('#'):
                    # 提取关键操作（如 import、函数调用）
                    if 'import' in line_stripped or 'from' in line_stripped:
                        diff_patterns['添加导入'] += 1
                    elif 'sc.' in line_stripped or 'adata.' in line_stripped:
                        diff_patterns['添加函数调用'] += 1
                    elif '=' in line_stripped:
                        diff_patterns['添加赋值'] += 1
            
            # 统计常见的删除模式
            for line in removed_lines[:5]:
                line_stripped = line.strip()
                if line_stripped and not line_stripped.startswith('#'):
                    diff_patterns['删除代码'] += 1
            
            # 保存一个示例差异
            if len(common_changes) < 5:
                common_changes.append({
                    'error_type': event.get('error_match', {}).get('error_type', 'Unknown'),
                    'added_lines': added_lines[:3],
                    'removed_lines': removed_lines[:3]
                })
    
    return {
        'diff_patterns': dict(diff_patterns),
        'example_changes': common_changes
    }

def generate_suggested_patterns(events: List[Dict], existing_patterns_path: str) -> List[Dict]:
    """生成建议的新错误模式"""
    suggestions = []
    
    # 加载现有模式（避免重复）
    existing_patterns = {}
    if os.path.exists(existing_patterns_path):
        with open(existing_patterns_path, 'r', encoding='utf-8') as f:
            existing_data = json.load(f)
            patterns = existing_data.get('patterns', [])
            for pattern in patterns:
                error_type = pattern.get('error_type', '')
                pattern_regex = pattern.get('pattern', '')
                existing_patterns[(error_type, pattern_regex)] = True
    
    # 按错误类型分组
    error_groups = defaultdict(list)
    for event in events:
        error_match = event.get('error_match', {})
        if error_match:
            error_type = error_match.get('error_type', 'Unknown')
            error_groups[error_type].append(event)
    
    # 为每个错误类型生成建议
    for error_type, group_events in error_groups.items():
        if len(group_events) < 2:  # 至少需要2个样本才建议
            continue
        
        # 提取常见的错误消息模式
        error_messages = []
        for event in group_events:
            exec_result = event.get('execution_result_summary', '')
            if exec_result:
                # 尝试提取错误消息（简单模式）
                lines = exec_result.split('\n')
                for line in lines:
                    if error_type in line or 'Error' in line:
                        error_messages.append(line.strip())
                        break
        
        if error_messages:
            # 找出最常见的错误消息模式
            msg_counter = Counter(error_messages)
            common_msg = msg_counter.most_common(1)[0][0] if msg_counter else ''
            
            # 提取修复策略
            fix_strategies = [e.get('error_match', {}).get('fix_strategy', '') for e in group_events]
            common_strategy = Counter(fix_strategies).most_common(1)[0][0] if fix_strategies else ''
            
            # 提取修复提示
            fix_hints = [e.get('error_match', {}).get('fix_hint', '') for e in group_events if e.get('error_match', {}).get('fix_hint')]
            common_hint = Counter(fix_hints).most_common(1)[0][0] if fix_hints else ''
            
            # 生成正则表达式模式（简化版）
            pattern_regex = generate_regex_pattern(common_msg, error_type)
            
            # 检查是否已存在
            if (error_type, pattern_regex) not in existing_patterns:
                suggestions.append({
                    'error_type': error_type,
                    'pattern': pattern_regex,
                    'description': f"基于 {len(group_events)} 个修复样本",
                    'fix_strategy': common_strategy,
                    'fix_hint': common_hint,
                    'sample_count': len(group_events),
                    'example_error': common_msg[:200]
                })
    
    return suggestions

def generate_regex_pattern(error_msg: str, error_type: str) -> str:
    """从错误消息生成正则表达式模式（简化版）"""
    # 简单的模式生成：转义特殊字符，提取关键部分
    pattern = error_msg
    
    # 转义特殊字符
    special_chars = r'[](){}.*+?^$|\''  # 添加单引号
    for char in special_chars:
        pattern = pattern.replace(char, f'\\{char}')
    
    # 提取变量部分（用 .*? 替换）
    # 例如：KeyError: 'X_pca' -> KeyError.*?'X_pca'
    if error_type in pattern:
        # 保留错误类型，其他部分用 .*? 替换
        parts = pattern.split(error_type, 1)
        if len(parts) > 1:
            pattern = f"{error_type}.*?{parts[1][:50]}"
    
    return pattern[:200]  # 限制长度

def generate_markdown_report(
    events: List[Dict],
    error_stats: Dict,
    fix_stats: Dict,
    diff_stats: Dict,
    suggestions: List[Dict],
    output_path: str
):
    """生成 Markdown 格式的报告"""
    total_events = len(events)
    
    report_lines = [
        "# 错误修复模式分析报告",
        "",
        f"**生成时间**：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        f"**分析样本数**：{total_events} 个修复事件",
        "",
        "## 1. 错误类型分布",
        ""
    ]
    
    # 错误类型统计
    if error_stats['error_types']:
        report_lines.append("### Top 错误类型")
        report_lines.append("")
        report_lines.append("| 错误类型 | 出现次数 |")
        report_lines.append("|---------|---------|")
        for error_type, count in list(error_stats['error_types'].items())[:10]:
            report_lines.append(f"| {error_type} | {count} |")
        report_lines.append("")
    
    # 修复策略统计
    report_lines.extend([
        "## 2. 修复策略分布",
        ""
    ])
    
    if fix_stats['fix_strategies']:
        report_lines.append("### 常见修复策略")
        report_lines.append("")
        report_lines.append("| 修复策略 | 使用次数 |")
        report_lines.append("|---------|---------|")
        for strategy, count in list(fix_stats['fix_strategies'].items())[:10]:
            report_lines.append(f"| {strategy} | {count} |")
        report_lines.append("")
    
    # 代码差异模式
    report_lines.extend([
        "## 3. 代码修改模式",
        ""
    ])
    
    if diff_stats['diff_patterns']:
        report_lines.append("### 常见代码修改类型")
        report_lines.append("")
        report_lines.append("| 修改类型 | 出现次数 |")
        report_lines.append("|---------|---------|")
        for change_type, count in list(diff_stats['diff_patterns'].items())[:10]:
            report_lines.append(f"| {change_type} | {count} |")
        report_lines.append("")
    
    # 建议的新模式
    report_lines.extend([
        "## 4. 建议新增的错误模式",
        "",
        "以下模式基于历史修复样本自动生成，**需要人工审核**后再添加到 error_patterns.json：",
        ""
    ])
    
    if suggestions:
        for i, suggestion in enumerate(suggestions[:10], 1):  # 最多显示10个
            report_lines.extend([
                f"### 建议 {i}",
                "",
                f"- **错误类型**：{suggestion['error_type']}",
                f"- **样本数**：{suggestion['sample_count']}",
                f"- **正则模式**：`{suggestion['pattern'][:100]}...`",
                f"- **修复策略**：{suggestion['fix_strategy']}",
                f"- **修复提示**：{suggestion['fix_hint'][:200]}...",
                f"- **示例错误**：`{suggestion['example_error'][:150]}...`",
                ""
            ])
    else:
        report_lines.append("暂无建议（所有错误模式已覆盖或样本不足）")
        report_lines.append("")
    
    # 写入文件
    with open(output_path, 'w', encoding='utf-8') as f:
        f.write('\n'.join(report_lines))
    
    print(f"报告已生成：{output_path}")

def generate_suggested_json(suggestions: List[Dict], output_path: str, existing_patterns_path: str):
    """生成建议的 error_patterns.json 更新"""
    # 加载现有配置
    if os.path.exists(existing_patterns_path):
        with open(existing_patterns_path, 'r', encoding='utf-8') as f:
            existing_data = json.load(f)
    else:
        existing_data = {'patterns': [], 'version': '1.0'}
    
    # 添加建议的模式
    suggested_patterns = []
    for suggestion in suggestions:
        suggested_patterns.append({
            'error_type': suggestion['error_type'],
            'pattern': suggestion['pattern'],
            'description': suggestion['description'],
            'fix_strategy': suggestion['fix_strategy'],
            'fix_hint': suggestion['fix_hint']
        })
    
    # 生成建议文件
    suggested_data = {
        'version': existing_data.get('version', '1.0'),
        'last_updated': datetime.now().isoformat(),
        'note': '此文件包含建议新增的错误模式，需要人工审核后合并到 error_patterns.json',
        'suggested_patterns': suggested_patterns
    }
    
    with open(output_path, 'w', encoding='utf-8') as f:
        json.dump(suggested_data, f, ensure_ascii=False, indent=2)
    
    print(f"建议的 JSON 配置已生成：{output_path}")
    print(f"包含 {len(suggested_patterns)} 个建议的模式")

def main():
    parser = argparse.ArgumentParser(description='分析错误修复模式并生成报告')
    parser.add_argument(
        '--input',
        type=str,
        default='./error_fix_events.jsonl',
        help='输入的 error_fix_events.jsonl 文件路径（默认：./error_fix_events.jsonl）'
    )
    parser.add_argument(
        '--report',
        type=str,
        default='./error_analysis_report.md',
        help='输出的 Markdown 报告路径（默认：./error_analysis_report.md）'
    )
    parser.add_argument(
        '--suggestions',
        type=str,
        default='./error_patterns_suggestions.json',
        help='输出的建议 JSON 配置路径（默认：./error_patterns_suggestions.json）'
    )
    parser.add_argument(
        '--existing-patterns',
        type=str,
        default='./error_patterns.json',
        help='现有的 error_patterns.json 路径（用于避免重复建议，默认：./error_patterns.json）'
    )
    
    args = parser.parse_args()
    
    print("=" * 80)
    print("错误修复模式分析工具")
    print("=" * 80)
    print(f"输入文件：{args.input}")
    print(f"输出报告：{args.report}")
    print(f"输出建议：{args.suggestions}")
    print("=" * 80)
    print()
    
    # 加载修复事件
    print("正在加载修复事件...")
    events = load_fix_events(args.input)
    
    if not events:
        print("错误：没有找到修复事件记录")
        print(f"请确保文件存在：{args.input}")
        return
    
    print(f"已加载 {len(events)} 个修复事件")
    print()
    
    # 分析
    print("正在分析错误类型...")
    error_stats = analyze_error_types(events)
    
    print("正在分析修复模式...")
    fix_stats = analyze_fix_patterns(events)
    
    print("正在分析代码差异...")
    diff_stats = analyze_code_diffs(events)
    
    print("正在生成建议的模式...")
    suggestions = generate_suggested_patterns(events, args.existing_patterns)
    
    # 生成报告
    print("正在生成报告...")
    generate_markdown_report(
        events, error_stats, fix_stats, diff_stats,
        suggestions, args.report
    )
    
    # 生成建议的 JSON
    if suggestions:
        print("正在生成建议的 JSON 配置...")
        generate_suggested_json(suggestions, args.suggestions, args.existing_patterns)
    else:
        print("没有生成建议的模式（所有错误已覆盖或样本不足）")
    
    print()
    print("=" * 80)
    print("分析完成！")
    print("=" * 80)
    print()
    print("下一步：")
    print("1. 查看报告：", args.report)
    if suggestions:
        print("2. 审核建议：", args.suggestions)
        print("3. 将建议的模式合并到：", args.existing_patterns)

if __name__ == '__main__':
    main()
















