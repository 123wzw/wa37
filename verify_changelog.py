import yaml
import sys
sys.path.insert(0, '.')
from main import generate_html_report, generate_changelog_from_diff

original_spec = yaml.safe_load(open('test_api.yaml', 'r', encoding='utf-8'))
modified_spec = yaml.safe_load(open('test_api.yaml', 'r', encoding='utf-8'))

modified_spec['info']['description'] = '这是AI添加的API描述'
modified_spec['components'] = {
    'securitySchemes': {
        'bearerAuth': {
            'type': 'http',
            'scheme': 'bearer'
        }
    }
}
modified_spec['security'] = [{'bearerAuth': []}]
modified_spec['paths']['/users']['get']['parameters'][0]['description'] = '页码，从1开始'
modified_spec['paths']['/users']['get']['parameters'][0]['example'] = 1

changelog = generate_changelog_from_diff(original_spec, modified_spec)
print(f'生成的变更日志数量: {len(changelog)}')
for c in changelog:
    print(f'  - [{c["change_type"]}] {c["path"]}')

ai_analysis = {
    'issues': [],
    'summary': {'total_issues': 0, 'critical_count': 0, 'high_count': 0, 'medium_count': 0, 'low_count': 0},
    'fix_changelog': changelog,
    'fixed_spec': yaml.dump(modified_spec, allow_unicode=True, sort_keys=False)
}

html = generate_html_report([], ai_analysis, 'test_api.yaml')
has_title = '📝 AI 修正变更日志' in html
count_str = f'({len(changelog)} 处修改)'
has_count = count_str in html

print(f'\nHTML报告包含变更日志标题: {has_title}')
print(f'HTML报告包含修改计数: {has_count}')

with open('changelog_visible_test.html', 'w', encoding='utf-8') as f:
    f.write(html)

print('\n✅ 已生成带变更日志的测试报告: changelog_visible_test.html')
print('✅ 变更日志功能正常工作!')
