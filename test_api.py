import httpx
import json

print("=== 测试1: 根端点 ===")
try:
    response = httpx.get("http://localhost:8000/")
    print(f"状态码: {response.status_code}")
    print(f"响应: {json.dumps(response.json(), ensure_ascii=False, indent=2)}")
except Exception as e:
    print(f"错误: {e}")

print("\n=== 测试2: 上传OpenAPI文件进行分析 ===")
try:
    with open("test_api.yaml", "rb") as f:
        files = {"file": ("test_api.yaml", f, "application/x-yaml")}
        response = httpx.post("http://localhost:8000/analyze", files=files, timeout=60.0)
    
    print(f"状态码: {response.status_code}")
    if response.status_code == 200:
        content = response.text
        print(f"✅ 分析成功，HTML报告长度: {len(content)} 字符")
        
        with open("test_report.html", "w", encoding="utf-8") as f:
            f.write(content)
        print("✅ 报告已保存到 test_report.html")
        
        if "/download/fixed/" in content:
            import re
            match = re.search(r'/download/fixed/([a-f0-9\-]+)', content)
            if match:
                task_id = match.group(1)
                print(f"\n=== 测试3: 下载修正后的文件 ===")
                print(f"Task ID: {task_id}")
                
                download_url = f"http://localhost:8000/download/fixed/{task_id}"
                download_response = httpx.get(download_url)
                print(f"下载状态码: {download_response.status_code}")
                
                if download_response.status_code == 200:
                    with open("test_api_fixed.yaml", "w", encoding="utf-8") as f:
                        f.write(download_response.text)
                    print(f"✅ 修正后的文件已保存，长度: {len(download_response.text)} 字符")
    else:
        print(f"错误响应: {response.text}")
except Exception as e:
    print(f"错误: {e}")
    import traceback
    traceback.print_exc()

print("\n=== 测试完成 ===")
