import sys
sys.path.insert(0, '.')
from src.feishu_publisher import create_feishu_doc

with open('output/report_Attention_Is_All_You_Need.md', 'r', encoding='utf-8') as f:
    md = f.read()

url = create_feishu_doc('Attention Is All You Need', md)
print(url)
