import yaml
import json
from pathlib import Path
import sys
sys.path.insert(0, '.')

from main import resolve_local_refs, is_local_file_ref, parse_ref

print("=== 测试1: 本地引用判断 ===")
test_refs = [
    ("./models/user.yaml", True),
    ("models/error.yaml", True),
    ("#/components/schemas/User", False),
    ("https://example.com/schema.yaml", False),
    ("./models/user.yaml#/properties/id", True),
]
all_pass = True
for ref, expected in test_refs:
    result = is_local_file_ref(ref)
    status = "✅" if result == expected else "❌"
    if result != expected:
        all_pass = False
    print(f"{status} {ref}: {result} (期望: {expected})")
print(f"测试1 {'通过' if all_pass else '失败'}\n")

print("=== 测试2: 引用解析 ===")
test_parse_refs = [
    ("./models/user.yaml", ("./models/user.yaml", "")),
    ("./models/user.yaml#/properties/id", ("./models/user.yaml", "/properties/id")),
    ("file.yaml#/definitions/Item", ("file.yaml", "/definitions/Item")),
]
all_pass = True
for ref, expected in test_parse_refs:
    result = parse_ref(ref)
    status = "✅" if result == expected else "❌"
    if result != expected:
        all_pass = False
    print(f"{status} {ref}: {result} (期望: {expected})")
print(f"测试2 {'通过' if all_pass else '失败'}\n")

print("=== 测试3: 递归解析本地引用 ===")
test_file = Path("test_refs/api_with_refs.yaml")
with open(test_file, "r", encoding="utf-8") as f:
    spec_dict = yaml.safe_load(f)

base_path = test_file.parent
resolved_spec, resolved_refs = resolve_local_refs(spec_dict, base_path)

print(f"解析到的引用数量: {len(resolved_refs)}")
for ref in resolved_refs:
    print(f"  - {ref['ref']} -> {ref['path']}")

print("\n验证引用是否被内联:")
user_schema = resolved_spec["paths"]["/users"]["get"]["responses"]["200"]["content"]["application/json"]["schema"]["items"]
print(f"用户Schema类型: {user_schema.get('type')}")
print(f"用户Schema属性: {list(user_schema.get('properties', {}).keys())}")

error_schema = resolved_spec["paths"]["/users"]["get"]["responses"]["500"]["content"]["application/json"]["schema"]
print(f"错误Schema类型: {error_schema.get('type')}")
print(f"错误Schema属性: {list(error_schema.get('properties', {}).keys())}")

if "properties" in user_schema and "name" in user_schema["properties"]:
    print("✅ 本地引用成功内联到主文件")
else:
    print("❌ 本地引用未正确内联")

print("\n=== 测试4: 转换为字符串验证完整规范 ===")
resolved_yaml = yaml.dump(resolved_spec, allow_unicode=True, sort_keys=False)
print(f"解析后的规范长度: {len(resolved_yaml)} 字符")
if "$ref" not in resolved_yaml or "./models" not in resolved_yaml:
    print("✅ 所有本地文件引用已被内联")
else:
    print("⚠️  可能还有未解析的引用")

print("\n=== 测试完成 ===")
