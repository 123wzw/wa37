import yaml
from openapi_spec_validator import validate_spec
from openapi_spec_validator.exceptions import OpenAPISpecValidatorError
from openapi_core import OpenAPI

test_yaml = """
openapi: "3.0.0"
info:
  title: 测试API
  version: 1.0.0
paths:
  /users:
    get:
      summary: 获取用户列表
      responses:
        '200':
          description: 成功
"""

spec_dict = yaml.safe_load(test_yaml)

print("=== 测试1: 基础语法校验 ===")
try:
    validate_spec(spec_dict)
    print("✅ 语法校验通过")
except OpenAPISpecValidatorError as e:
    print(f"❌ 语法错误: {e}")
except Exception as e:
    print(f"❌ 其他错误: {type(e).__name__}: {e}")

print("\n=== 测试2: openapi-core 加载 ===")
try:
    api = OpenAPI.from_dict(spec_dict)
    print(f"✅ OpenAPI对象创建成功")
except Exception as e:
    print(f"❌ 加载失败: {type(e).__name__}: {e}")

print("\n=== 测试3: 导入main模块 ===")
try:
    import sys
    sys.path.insert(0, '.')
    from main import parse_openapi_file, validate_with_openapi_core
    print("✅ main模块导入成功")
    
    errors = validate_with_openapi_core(spec_dict)
    print(f"✅ 语法校验函数调用成功，发现 {len(errors)} 个错误")
except Exception as e:
    print(f"❌ 导入失败: {type(e).__name__}: {e}")
    import traceback
    traceback.print_exc()

print("\n=== 测试完成 ===")
