import yaml
import sys
sys.path.insert(0, '.')

from main import generate_changelog_from_diff

print("=== 测试1: 自动diff生成变更日志 ===")

original_spec = {
    "openapi": "3.0.0",
    "info": {
        "title": "测试API",
        "version": "1.0.0"
    },
    "paths": {
        "/users": {
            "get": {
                "summary": "获取用户列表",
                "responses": {
                    "200": {
                        "description": "成功"
                    }
                }
            }
        }
    }
}

modified_spec = {
    "openapi": "3.0.0",
    "info": {
        "title": "用户管理API",
        "version": "1.0.0",
        "description": "新增描述"
    },
    "paths": {
        "/users": {
            "get": {
                "summary": "获取用户列表",
                "parameters": [
                    {
                        "name": "page",
                        "in": "query",
                        "schema": {"type": "integer"}
                    }
                ],
                "responses": {
                    "200": {
                        "description": "成功返回用户列表"
                    },
                    "400": {
                        "description": "请求错误"
                    }
                }
            }
        }
    },
    "components": {
        "securitySchemes": {
            "bearerAuth": {
                "type": "http",
                "scheme": "bearer"
            }
        }
    }
}

changelog = generate_changelog_from_diff(original_spec, modified_spec)

print(f"生成的变更日志数量: {len(changelog)}")
for i, change in enumerate(changelog, 1):
    print(f"\n{i}. [{change['change_type']}] {change['path']}")
    print(f"   说明: {change['description']}")
    if change['original_value']:
        print(f"   原始值: {change['original_value'][:80]}..." if len(change['original_value']) > 80 else f"   原始值: {change['original_value']}")
    if change['new_value']:
        print(f"   新值: {change['new_value'][:80]}..." if len(change['new_value']) > 80 else f"   新值: {change['new_value']}")

print("\n=== 测试2: 模拟完整AI分析流程 ===")

from main import analyze_with_llm

original_yaml = yaml.dump(original_spec, allow_unicode=True, sort_keys=False)
result = analyze_with_llm(original_yaml, original_spec)

print(f"返回的fix_changelog数量: {len(result.get('fix_changelog', []))}")
print(f"是否有note: {'note' in result}")
print(f"note内容: {result.get('note', '')}")

print("\n=== 测试3: 验证HTML报告渲染包含变更日志 ===")
from main import generate_html_report

test_ai_analysis = {
    "issues": [
        {
            "type": "缺少安全认证",
            "severity": "high",
            "location": "全局",
            "description": "API缺少安全认证方案",
            "suggestion": "添加Security Scheme"
        }
    ],
    "summary": {
        "total_issues": 1,
        "critical_count": 0,
        "high_count": 1,
        "medium_count": 0,
        "low_count": 0
    },
    "fix_changelog": changelog
}

html_report = generate_html_report([], test_ai_analysis, "test.yaml")
if "📝 AI 修正变更日志" in html_report:
    print("✅ HTML报告包含变更日志标题")
else:
    print("❌ HTML报告缺少变更日志标题")

if "changelog-item" in html_report:
    print("✅ HTML报告包含变更日志项样式")
else:
    print("❌ HTML报告缺少变更日志项样式")

if "type-added" in html_report:
    print("✅ HTML报告包含新增类型样式")
else:
    print("❌ HTML报告缺少新增类型样式")

print("\n=== 测试完成 ===")
