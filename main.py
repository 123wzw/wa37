import io
import json
import uuid
import yaml
import os
from typing import Dict, Any, List, Optional, Tuple
from pathlib import Path
from urllib.parse import urlparse

from fastapi import FastAPI, File, UploadFile, HTTPException
from fastapi.responses import HTMLResponse, FileResponse
from openapi_core import OpenAPI
from openapi_spec_validator import validate_spec
from openapi_spec_validator.exceptions import OpenAPISpecValidatorError

from openai import OpenAI
from jinja2 import Template

from config import settings

app = FastAPI(title="OpenAPI 规范校验与反模式分析服务", version="1.0.0")

storage: Dict[str, Dict[str, Any]] = {}
resolved_refs_cache: Dict[str, Any] = {}


def resolve_local_refs(
    spec_dict: Dict[str, Any],
    base_path: Path
) -> Tuple[Dict[str, Any], List[Dict[str, str]]]:
    resolved_refs = []
    ref_content_cache = {}
    resolved_spec = _resolve_refs_recursive(spec_dict, base_path, resolved_refs, ref_content_cache, set())
    return resolved_spec, resolved_refs


def _resolve_refs_recursive(
    node: Any,
    base_path: Path,
    resolved_refs: List[Dict[str, str]],
    ref_content_cache: Dict[str, Any],
    visited_files: set
) -> Any:
    if isinstance(node, dict):
        if "$ref" in node:
            ref_value = node["$ref"]
            if is_local_file_ref(ref_value):
                ref_path, ref_pointer = parse_ref(ref_value)
                abs_ref_path = (base_path / ref_path).resolve()
                cache_key = str(abs_ref_path)
                
                try:
                    if cache_key in ref_content_cache:
                        ref_content = ref_content_cache[cache_key]
                    else:
                        if cache_key in visited_files:
                            return node
                        visited_files.add(cache_key)
                        
                        with open(abs_ref_path, "r", encoding="utf-8") as f:
                            if abs_ref_path.suffix in (".yaml", ".yml"):
                                ref_content = yaml.safe_load(f)
                            else:
                                ref_content = json.load(f)
                        ref_content_cache[cache_key] = ref_content
                    
                    already_recorded = any(r["path"] == str(abs_ref_path) for r in resolved_refs)
                    if not already_recorded:
                        resolved_refs.append({
                            "ref": ref_value,
                            "path": str(abs_ref_path)
                        })
                    
                    target_content = ref_content
                    if ref_pointer:
                        target_content = _resolve_pointer(ref_content, ref_pointer)
                    
                    resolved_content = _resolve_refs_recursive(
                        target_content, abs_ref_path.parent, resolved_refs, ref_content_cache, visited_files
                    )
                    
                    if len(node) == 1:
                        return resolved_content
                    else:
                        result = {k: v for k, v in node.items() if k != "$ref"}
                        if isinstance(resolved_content, dict):
                            result.update(resolved_content)
                        return result
                        
                except Exception as e:
                    return node
            elif ref_value.startswith("#"):
                return node
        
        return {k: _resolve_refs_recursive(v, base_path, resolved_refs, ref_content_cache, visited_files) for k, v in node.items()}
    
    elif isinstance(node, list):
        return [_resolve_refs_recursive(item, base_path, resolved_refs, ref_content_cache, visited_files) for item in node]
    
    else:
        return node


def is_local_file_ref(ref: str) -> bool:
    if not ref or ref.startswith("#"):
        return False
    parsed = urlparse(ref)
    if parsed.scheme in ("http", "https", "file"):
        return False
    return True


def parse_ref(ref: str) -> Tuple[str, str]:
    if "#" in ref:
        file_part, pointer_part = ref.split("#", 1)
        return file_part, pointer_part
    return ref, ""


def _resolve_pointer(content: Any, pointer: str) -> Any:
    if not pointer:
        return content
    
    parts = pointer.strip("/").split("/")
    current = content
    
    for part in parts:
        part = part.replace("~1", "/").replace("~0", "~")
        if isinstance(current, dict):
            if part in current:
                current = current[part]
            else:
                return content
        elif isinstance(current, list):
            try:
                idx = int(part)
                current = current[idx]
            except (ValueError, IndexError):
                return content
        else:
            return content
    
    return current


def save_uploaded_file_temp(
    content: bytes,
    filename: str,
    original_base_path: Optional[Path] = None
) -> Path:
    session_id = str(uuid.uuid4())
    temp_dir = Path("temp/uploads") / session_id
    temp_dir.mkdir(parents=True, exist_ok=True)
    
    if original_base_path and original_base_path.exists():
        import shutil
        for item in original_base_path.iterdir():
            if item.is_file():
                shutil.copy2(item, temp_dir / item.name)
            elif item.is_dir():
                shutil.copytree(item, temp_dir / item.name)
        file_path = temp_dir / filename
        if not file_path.exists():
            with open(file_path, "wb") as f:
                f.write(content)
    else:
        file_path = temp_dir / filename
        with open(file_path, "wb") as f:
            f.write(content)
    
    return file_path

SYSTEM_PROMPT = """你是一位专业的OpenAPI(Swagger)规范架构师。你的任务是分析OpenAPI规范文件，找出其中的"反模式"问题，并提供修正后的规范文件。

请重点检查以下反模式：
1. 不一致的响应码：相同类型操作使用不同的HTTP状态码
2. 缺少安全认证(Security Scheme)：整个API或敏感端点没有定义安全方案
3. 参数定义缺少examples或description：路径参数、查询参数、请求体缺少示例或描述
4. 响应体缺少描述或示例
5. 命名不一致：使用不一致的命名风格（如驼峰和下划线混用）
6. 错误响应格式不一致
7. 缺少版本控制策略
8. 端点命名不符合RESTful最佳实践

请以JSON格式输出分析结果，结构如下：
{
  "issues": [
    {
      "type": "问题类型",
      "severity": "critical|high|medium|low",
      "location": "问题位置，如paths./users.get",
      "description": "问题详细描述",
      "suggestion": "修复建议"
    }
  ],
  "summary": {
    "total_issues": 总数,
    "critical_count": 严重问题数,
    "high_count": 高优先级问题数,
    "medium_count": 中优先级问题数,
    "low_count": 低优先级问题数
  },
  "fixed_spec": "修正后的完整OpenAPI规范（YAML格式字符串）",
  "fix_changelog": [
    {
      "path": "修改的JSON/YAML路径，如info.description或paths./users.get.responses.200",
      "original_value": "修改前的值（字符串形式）",
      "new_value": "修改后的值（字符串形式）",
      "change_type": "修改类型，如added|modified|removed",
      "description": "修改说明"
    }
  ]
}

重要要求：
1. fix_changelog 必须详细记录每一处具体的修改
2. 对于新增的内容（如添加Security Scheme），change_type为"added"
3. 对于修改的内容（如修改响应码描述），change_type为"modified" 
4. 对于删除的内容，change_type为"removed"
5. path必须使用点分路径格式，准确指向修改的位置
6. 请确保fixed_spec中的每一处修改都在fix_changelog中有对应的记录
7. 如果没有任何修改，fix_changelog返回空数组[]"""


def parse_openapi_file(content: str, filename: str) -> Dict[str, Any]:
    if filename.endswith((".yaml", ".yml")):
        return yaml.safe_load(content)
    elif filename.endswith(".json"):
        return json.loads(content)
    else:
        try:
            return yaml.safe_load(content)
        except Exception:
            return json.loads(content)


def validate_with_openapi_core(spec_dict: Dict[str, Any]) -> List[Dict[str, Any]]:
    errors = []
    try:
        validate_spec(spec_dict)
    except OpenAPISpecValidatorError as e:
        errors.append({
            "type": "语法错误",
            "severity": "critical",
            "location": "全局",
            "description": str(e),
            "suggestion": "请参考OpenAPI规范修正语法错误"
        })
    except Exception as e:
        errors.append({
            "type": "解析错误",
            "severity": "critical",
            "location": "全局",
            "description": str(e),
            "suggestion": "请检查文件格式是否正确"
        })
    
    try:
        OpenAPI.from_dict(spec_dict)
    except Exception as e:
        errors.append({
            "type": "规范验证错误",
            "severity": "high",
            "location": "全局",
            "description": str(e),
            "suggestion": "请确保规范符合OpenAPI 3.x标准"
        })
    
    return errors


def analyze_with_llm(spec_content: str, original_spec: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    if not settings.OPENAI_API_KEY:
        return {
            "issues": [],
            "summary": {
                "total_issues": 0,
                "critical_count": 0,
                "high_count": 0,
                "medium_count": 0,
                "low_count": 0
            },
            "fixed_spec": spec_content,
            "fix_changelog": [],
            "note": "未配置OpenAI API Key，跳过AI反模式分析"
        }
    
    client = OpenAI(
        api_key=settings.OPENAI_API_KEY,
        base_url=settings.OPENAI_BASE_URL
    )
    
    user_prompt = f"""请分析以下OpenAPI规范文件，找出反模式问题并提供修正版本：

```yaml
{spec_content}
```

请严格按照要求的JSON格式输出，不要包含任何额外的解释文字。"""
    
    response = client.chat.completions.create(
        model=settings.OPENAI_MODEL,
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_prompt}
        ],
        temperature=0.3,
        response_format={"type": "json_object"}
    )
    
    result = json.loads(response.choices[0].message.content)
    
    if not result.get("fix_changelog") and original_spec:
        try:
            fixed_spec_str = result.get("fixed_spec", spec_content)
            if fixed_spec_str.strip():
                try:
                    fixed_spec = yaml.safe_load(fixed_spec_str)
                except Exception:
                    fixed_spec = json.loads(fixed_spec_str)
                result["fix_changelog"] = generate_changelog_from_diff(original_spec, fixed_spec)
        except Exception:
            result["fix_changelog"] = []
    
    return result


def generate_changelog_from_diff(
    original: Dict[str, Any],
    modified: Dict[str, Any],
    base_path: str = ""
) -> List[Dict[str, Any]]:
    changelog = []
    
    def compare_dicts(orig: Any, mod: Any, path: str):
        if isinstance(orig, dict) and isinstance(mod, dict):
            all_keys = set(orig.keys()) | set(mod.keys())
            for key in all_keys:
                current_path = f"{path}.{key}" if path else key
                if key not in orig:
                    changelog.append({
                        "path": current_path,
                        "original_value": "",
                        "new_value": yaml.dump(mod[key], allow_unicode=True, sort_keys=False).strip() if isinstance(mod[key], (dict, list)) else str(mod[key]),
                        "change_type": "added",
                        "description": f"新增 {key}"
                    })
                elif key not in mod:
                    changelog.append({
                        "path": current_path,
                        "original_value": yaml.dump(orig[key], allow_unicode=True, sort_keys=False).strip() if isinstance(orig[key], (dict, list)) else str(orig[key]),
                        "new_value": "",
                        "change_type": "removed",
                        "description": f"删除 {key}"
                    })
                else:
                    compare_dicts(orig[key], mod[key], current_path)
        elif isinstance(orig, list) and isinstance(mod, list):
            if orig != mod:
                orig_str = yaml.dump(orig, allow_unicode=True, sort_keys=False).strip()
                mod_str = yaml.dump(mod, allow_unicode=True, sort_keys=False).strip()
                if orig_str != mod_str:
                    changelog.append({
                        "path": path,
                        "original_value": orig_str,
                        "new_value": mod_str,
                        "change_type": "modified",
                        "description": f"修改 {path.split('.')[-1] if path else '内容'}"
                    })
        else:
            if orig != mod:
                changelog.append({
                    "path": path,
                    "original_value": str(orig),
                    "new_value": str(mod),
                    "change_type": "modified",
                    "description": f"修改 {path.split('.')[-1] if path else '值'}"
                })
    
    compare_dicts(original, modified, base_path)
    return changelog


def generate_html_report(
    syntax_errors: List[Dict[str, Any]],
    ai_analysis: Dict[str, Any],
    filename: str,
    resolved_refs: List[Dict[str, str]] = None
) -> str:
    all_issues = syntax_errors + ai_analysis.get("issues", [])
    summary = ai_analysis.get("summary", {})
    fix_changelog = ai_analysis.get("fix_changelog", [])
    
    total_syntax = len(syntax_errors)
    total_ai = summary.get("total_issues", 0)
    total_issues = total_syntax + total_ai
    resolved_refs = resolved_refs or []
    
    html_template = """
<!DOCTYPE html>
<html lang="zh-CN">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>OpenAPI 规范校验报告</title>
    <style>
        * { margin: 0; padding: 0; box-sizing: border-box; }
        body {
            font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
            background: #f5f7fa;
            color: #333;
            line-height: 1.6;
        }
        .container { max-width: 1200px; margin: 0 auto; padding: 40px 20px; }
        .header {
            background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
            color: white;
            padding: 40px;
            border-radius: 12px;
            margin-bottom: 30px;
        }
        .header h1 { font-size: 28px; margin-bottom: 10px; }
        .header p { opacity: 0.9; }
        .summary-grid {
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(200px, 1fr));
            gap: 20px;
            margin-bottom: 30px;
        }
        .summary-card {
            background: white;
            padding: 24px;
            border-radius: 10px;
            box-shadow: 0 2px 8px rgba(0,0,0,0.08);
            text-align: center;
        }
        .summary-card .number {
            font-size: 36px;
            font-weight: bold;
            margin-bottom: 8px;
        }
        .summary-card .label { color: #666; font-size: 14px; }
        .critical { color: #dc2626; }
        .high { color: #ea580c; }
        .medium { color: #ca8a04; }
        .low { color: #16a34a; }
        .section {
            background: white;
            border-radius: 10px;
            padding: 30px;
            margin-bottom: 24px;
            box-shadow: 0 2px 8px rgba(0,0,0,0.08);
        }
        .section h2 {
            font-size: 20px;
            margin-bottom: 20px;
            padding-bottom: 12px;
            border-bottom: 2px solid #e5e7eb;
        }
        .issue {
            padding: 16px;
            border-radius: 8px;
            margin-bottom: 12px;
            border-left: 4px solid;
        }
        .issue-critical { background: #fef2f2; border-color: #dc2626; }
        .issue-high { background: #fff7ed; border-color: #ea580c; }
        .issue-medium { background: #fefce8; border-color: #ca8a04; }
        .issue-low { background: #f0fdf4; border-color: #16a34a; }
        .issue-header {
            display: flex;
            justify-content: space-between;
            align-items: center;
            margin-bottom: 8px;
        }
        .issue-type { font-weight: 600; }
        .issue-severity {
            padding: 2px 8px;
            border-radius: 4px;
            font-size: 12px;
            font-weight: 500;
            text-transform: uppercase;
        }
        .severity-critical { background: #dc2626; color: white; }
        .severity-high { background: #ea580c; color: white; }
        .severity-medium { background: #ca8a04; color: white; }
        .severity-low { background: #16a34a; color: white; }
        .issue-location {
            font-family: monospace;
            background: rgba(0,0,0,0.05);
            padding: 2px 6px;
            border-radius: 4px;
            font-size: 13px;
            margin-bottom: 8px;
            display: inline-block;
        }
        .issue-desc { margin-bottom: 8px; }
        .issue-suggestion {
            background: rgba(0,0,0,0.03);
            padding: 10px;
            border-radius: 6px;
            font-size: 14px;
        }
        .issue-suggestion strong { color: #16a34a; }
        .footer {
            text-align: center;
            color: #999;
            padding: 20px;
            font-size: 14px;
        }
        .ref-item {
            padding: 10px;
            background: #f0f9ff;
            border-radius: 6px;
            margin-bottom: 8px;
            font-family: monospace;
            font-size: 13px;
        }
        .ref-path { color: #0369a1; }
        .ref-arrow { color: #64748b; margin: 0 8px; }
        .changelog-item {
            padding: 16px;
            background: #faf5ff;
            border-radius: 8px;
            margin-bottom: 12px;
            border-left: 4px solid #8b5cf6;
        }
        .changelog-header {
            display: flex;
            justify-content: space-between;
            align-items: center;
            margin-bottom: 10px;
        }
        .changelog-path {
            font-family: monospace;
            font-size: 14px;
            font-weight: 600;
            color: #6b21a8;
        }
        .changelog-type {
            padding: 3px 10px;
            border-radius: 12px;
            font-size: 12px;
            font-weight: 600;
            text-transform: uppercase;
        }
        .type-added { background: #dcfce7; color: #166534; }
        .type-modified { background: #fef3c7; color: #92400e; }
        .type-removed { background: #fee2e2; color: #991b1b; }
        .changelog-compare {
            display: grid;
            grid-template-columns: 1fr 1fr;
            gap: 12px;
            margin-bottom: 10px;
        }
        .changelog-block {
            padding: 10px;
            border-radius: 6px;
            font-family: monospace;
            font-size: 12px;
            white-space: pre-wrap;
            word-break: break-all;
        }
        .changelog-original {
            background: #fef2f2;
            border: 1px solid #fecaca;
        }
        .changelog-new {
            background: #f0fdf4;
            border: 1px solid #bbf7d0;
        }
        .changelog-label {
            font-size: 11px;
            font-weight: 600;
            margin-bottom: 4px;
            text-transform: uppercase;
            letter-spacing: 0.5px;
        }
        .changelog-original .changelog-label { color: #dc2626; }
        .changelog-new .changelog-label { color: #16a34a; }
        .changelog-desc {
            font-size: 14px;
            color: #555;
            margin-top: 8px;
            padding-top: 8px;
            border-top: 1px dashed #ddd;
        }
    </style>
</head>
<body>
    <div class="container">
        <div class="header">
            <h1>🔍 OpenAPI 规范校验报告</h1>
            <p>文件名: {{ filename }} | 检测时间: {{ timestamp }}</p>
        </div>

        <div class="summary-grid">
            <div class="summary-card">
                <div class="number">{{ total_issues }}</div>
                <div class="label">问题总数</div>
            </div>
            <div class="summary-card">
                <div class="number critical">{{ summary.critical_count + syntax_critical }}</div>
                <div class="label">严重问题</div>
            </div>
            <div class="summary-card">
                <div class="number high">{{ summary.high_count + syntax_high }}</div>
                <div class="label">高优先级</div>
            </div>
            <div class="summary-card">
                <div class="number medium">{{ summary.medium_count }}</div>
                <div class="label">中优先级</div>
            </div>
            <div class="summary-card">
                <div class="number low">{{ summary.low_count }}</div>
                <div class="label">低优先级</div>
            </div>
        </div>

        {% if resolved_refs %}
        <div class="section">
            <h2>📂 本地文件引用解析 ({{ resolved_refs|length }} 个)</h2>
            {% for ref in resolved_refs %}
            <div class="ref-item">
                <span class="ref-path">{{ ref.ref }}</span>
                <span class="ref-arrow">→</span>
                <span>{{ ref.path }}</span>
            </div>
            {% endfor %}
        </div>
        {% endif %}

        <div class="section">
            <h2>📋 语法校验结果 ({{ total_syntax }} 个问题)</h2>
            {% if syntax_errors %}
                {% for issue in syntax_errors %}
                <div class="issue issue-{{ issue.severity }}">
                    <div class="issue-header">
                        <span class="issue-type">{{ issue.type }}</span>
                        <span class="issue-severity severity-{{ issue.severity }}">{{ issue.severity }}</span>
                    </div>
                    <span class="issue-location">{{ issue.location }}</span>
                    <p class="issue-desc">{{ issue.description }}</p>
                    <div class="issue-suggestion">
                        <strong>💡 建议:</strong> {{ issue.suggestion }}
                    </div>
                </div>
                {% endfor %}
            {% else %}
                <p style="color: #16a34a; font-weight: 500;">✅ 语法校验通过，未发现问题</p>
            {% endif %}
        </div>

        <div class="section">
            <h2>🤖 AI 反模式分析结果 ({{ total_ai }} 个问题)</h2>
            {% if note %}
                <p style="background: #fef3c7; padding: 12px; border-radius: 6px; margin-bottom: 16px;">
                    ⚠️ {{ note }}
                </p>
            {% endif %}
            {% if ai_issues %}
                {% for issue in ai_issues %}
                <div class="issue issue-{{ issue.severity }}">
                    <div class="issue-header">
                        <span class="issue-type">{{ issue.type }}</span>
                        <span class="issue-severity severity-{{ issue.severity }}">{{ issue.severity }}</span>
                    </div>
                    <span class="issue-location">{{ issue.location }}</span>
                    <p class="issue-desc">{{ issue.description }}</p>
                    <div class="issue-suggestion">
                        <strong>💡 建议:</strong> {{ issue.suggestion }}
                    </div>
                </div>
                {% endfor %}
            {% else %}
                <p style="color: #16a34a; font-weight: 500;">✅ AI分析未发现反模式问题</p>
            {% endif %}
        </div>

        {% if fix_changelog %}
        <div class="section">
            <h2>📝 AI 修正变更日志 ({{ fix_changelog|length }} 处修改)</h2>
            {% for change in fix_changelog %}
            <div class="changelog-item">
                <div class="changelog-header">
                    <span class="changelog-path">{{ change.path }}</span>
                    <span class="changelog-type type-{{ change.change_type }}">{{ change.change_type }}</span>
                </div>
                {% if change.change_type != 'removed' %}
                <div class="changelog-compare">
                    {% if change.original_value %}
                    <div class="changelog-block changelog-original">
                        <div class="changelog-label">原始值</div>
                        {{ change.original_value }}
                    </div>
                    {% endif %}
                    {% if change.new_value %}
                    <div class="changelog-block changelog-new">
                        <div class="changelog-label">修正值</div>
                        {{ change.new_value }}
                    </div>
                    {% endif %}
                </div>
                {% else %}
                <div class="changelog-block changelog-original">
                    <div class="changelog-label">已删除</div>
                    {{ change.original_value }}
                </div>
                {% endif %}
                {% if change.description %}
                <div class="changelog-desc">
                    <strong>说明:</strong> {{ change.description }}
                </div>
                {% endif %}
            </div>
            {% endfor %}
        </div>
        {% endif %}

        <div class="footer">
            <p>由 OpenAPI 规范校验服务生成 | Powered by FastAPI + GPT-4o</p>
        </div>
    </div>
</body>
</html>
    """
    
    from datetime import datetime
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    
    syntax_critical = sum(1 for e in syntax_errors if e["severity"] == "critical")
    syntax_high = sum(1 for e in syntax_errors if e["severity"] == "high")
    
    template = Template(html_template)
    return template.render(
        filename=filename,
        timestamp=timestamp,
        total_issues=total_issues,
        total_syntax=total_syntax,
        total_ai=total_ai,
        summary=summary,
        syntax_critical=syntax_critical,
        syntax_high=syntax_high,
        syntax_errors=syntax_errors,
        ai_issues=ai_analysis.get("issues", []),
        note=ai_analysis.get("note", ""),
        resolved_refs=resolved_refs,
        fix_changelog=fix_changelog
    )


@app.post("/analyze", response_class=HTMLResponse)
async def analyze_openapi(file: UploadFile = File(...)):
    if not file.filename:
        raise HTTPException(status_code=400, detail="请上传文件")
    
    allowed_extensions = (".yaml", ".yml", ".json")
    if not file.filename.lower().endswith(allowed_extensions):
        raise HTTPException(status_code=400, detail="仅支持YAML或JSON格式的OpenAPI文件")
    
    try:
        content = await file.read()
        content_str = content.decode("utf-8")
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"文件读取失败: {str(e)}")
    
    try:
        spec_dict = parse_openapi_file(content_str, file.filename)
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"文件解析失败: {str(e)}")
    
    temp_file_path = save_uploaded_file_temp(content, file.filename)
    base_path = temp_file_path.parent
    
    resolved_spec, resolved_refs = resolve_local_refs(spec_dict, base_path)
    
    if resolved_refs:
        if file.filename.endswith((".yaml", ".yml")):
            resolved_content_str = yaml.dump(resolved_spec, allow_unicode=True, sort_keys=False)
        else:
            resolved_content_str = json.dumps(resolved_spec, ensure_ascii=False, indent=2)
    else:
        resolved_content_str = content_str
    
    syntax_errors = validate_with_openapi_core(resolved_spec)
    ai_analysis = analyze_with_llm(resolved_content_str, resolved_spec)
    
    report_html = generate_html_report(syntax_errors, ai_analysis, file.filename, resolved_refs)
    
    task_id = str(uuid.uuid4())
    storage[task_id] = {
        "fixed_spec": ai_analysis.get("fixed_spec", resolved_content_str),
        "original_filename": file.filename
    }
    
    html_with_download = report_html.replace(
        '<div class="footer">',
        f'<div class="section" style="text-align: center;">'
        f'<h2>📥 下载修正后的规范</h2>'
        f'<p>点击下方按钮下载AI修正后的OpenAPI规范文件</p>'
        f'<a href="/download/fixed/{task_id}" style="display: inline-block; padding: 12px 32px; '
        f'background: linear-gradient(135deg, #667eea 0%, #764ba2 100%); color: white; '
        f'text-decoration: none; border-radius: 8px; font-weight: 500; margin-top: 16px;">'
        f'下载修正后的文件</a>'
        f'</div><div class="footer">'
    )
    
    return HTMLResponse(content=html_with_download)


@app.get("/download/fixed/{task_id}")
async def download_fixed(task_id: str):
    if task_id not in storage:
        raise HTTPException(status_code=404, detail="任务不存在或已过期")
    
    task_data = storage[task_id]
    fixed_spec = task_data["fixed_spec"]
    original_filename = task_data["original_filename"]
    
    if original_filename.endswith((".yaml", ".yml")):
        new_filename = original_filename.replace(".yaml", "_fixed.yaml").replace(".yml", "_fixed.yml")
        media_type = "application/x-yaml"
    else:
        new_filename = original_filename.replace(".json", "_fixed.json")
        media_type = "application/json"
    
    temp_dir = Path("temp")
    temp_dir.mkdir(exist_ok=True)
    
    file_path = temp_dir / f"{task_id}_{new_filename}"
    with open(file_path, "w", encoding="utf-8") as f:
        f.write(fixed_spec)
    
    return FileResponse(
        path=file_path,
        filename=new_filename,
        media_type=media_type
    )


@app.get("/")
async def root():
    return {
        "name": "OpenAPI 规范校验与反模式分析服务",
        "version": "1.0.0",
        "endpoints": {
            "POST /analyze": "上传OpenAPI文件进行分析",
            "GET /download/fixed/{task_id}": "下载修正后的文件",
            "GET /docs": "API文档"
        }
    }


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
