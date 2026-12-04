"""
学术文献访问工具 - 教育和研究目的

⚠️ 重要法律声明和免责条款：

1. 教育目的：本代码仅用于技术学习和研究方法展示
2. 合法优先：强烈建议优先使用以下合法渠道获取文献：
   - 机构图书馆订阅资源
   - 开放获取期刊和仓储
   - 作者个人网站或ResearchGate
   - 官方出版商的免费内容
3. 使用限制：
   - 仅限个人学术研究使用
   - 禁止商业用途
   - 禁止二次分发或传播下载内容
4. 法律责任：
   - 用户须确保拥有合法的文献访问权限
   - 用户须遵守所在地区的法律法规
   - 用户须遵守相关服务条款和版权法
   - 作者不承担任何因使用本工具产生的法律责任
5. 版权尊重：请尊重学术出版商的版权和知识产权

技术说明：
- 本工具通过公开可用的网络服务进行文献检索
- 域名可能会变更，请控制使用频率以免对服务器造成压力
- 建议配合合法的API工具（如Elsevier API）使用

如不同意以上条款，请勿使用本工具。
"""

from datetime import datetime
import os
import re
import time
import random
import argparse
import logging
import requests
from bs4 import BeautifulSoup
from urllib.parse import urljoin
from tqdm import tqdm

# 配置日志
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler("doi_download.log"),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

# Sci-Hub可能的域名列表（需要定期更新）
SCIHUB_DOMAINS = [
    "https://sci-hub.se",
    "https://sci-hub.st",
    "https://sci-hub.ru",
    "https://sci-hub.wf",
    "https://sci-hub.ee",
    # 添加其他可能的域名
]

# 随机用户代理
USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/14.1.1 Safari/605.1.15",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:89.0) Gecko/20100101 Firefox/89.0",
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/92.0.4515.107 Safari/537.36"
]

def get_random_user_agent():
    """返回一个随机的用户代理字符串"""
    return random.choice(USER_AGENTS)

def check_scihub_domains():
    """检查可用的Sci-Hub域名"""
    working_domains = []
    
    for domain in SCIHUB_DOMAINS:
        try:
            headers = {'User-Agent': get_random_user_agent()}
            response = requests.get(domain, headers=headers, timeout=10)
            if response.status_code == 200:
                working_domains.append(domain)
                logger.info(f"域名 {domain} 可用")
        except Exception as e:
            logger.debug(f"域名 {domain} 不可用: {str(e)}")
    
    if not working_domains:
        logger.error("没有可用的Sci-Hub域名!")
        return None
    
    return working_domains

def clean_doi(doi):
    """清理DOI字符串"""
    # 移除DOI中的URL部分
    doi = doi.strip()
    if doi.startswith("https://doi.org/"):
        doi = doi[len("https://doi.org/"):]
    elif doi.startswith("http://doi.org/"):
        doi = doi[len("http://doi.org/"):]
    elif doi.startswith("doi.org/"):
        doi = doi[len("doi.org/"):]
    elif doi.startswith("doi:"):
        doi = doi[len("doi:"):]
    
    # 只保留有效的DOI部分
    match = re.search(r'10\.\d{4,}\/[^\s]+', doi)
    if match:
        return match.group()
    return doi

def download_paper(doi, output_dir, domains):
    """下载特定DOI的论文"""
    if not domains:
        logger.error("没有可用的域名来下载论文")
        return False
    
    # 清理DOI
    clean_doi_str = clean_doi(doi)
    if not clean_doi_str:
        logger.error(f"无效的DOI: {doi}")
        return False
    
    # 确定输出文件名
    filename = clean_doi_str.replace('/', '_') + '.pdf'
    output_path = os.path.join(output_dir, filename)
    
    # 如果文件已存在，跳过下载
    if os.path.exists(output_path):
        logger.info(f"文件已存在，跳过: {output_path}")
        return True
    
    # 尝试每个域名
    for domain in domains:
        try:
            # 构建URL
            url = f"{domain}/{clean_doi_str}"
            
            # 发送请求
            headers = {'User-Agent': get_random_user_agent()}
            logger.info(f"尝试从 {url} 下载")
            response = requests.get(url, headers=headers, timeout=30)
            
            if response.status_code != 200:
                logger.warning(f"从 {domain} 获取 {clean_doi_str} 失败，状态码: {response.status_code}")
                continue
            
            # 解析HTML
            soup = BeautifulSoup(response.text, 'html.parser')
            
            # 尝试查找PDF链接
            pdf_link = None
            
            # 方法1: 寻找iframe (Sci-Hub通常在iframe中显示PDF)
            iframe = soup.find('iframe')
            if iframe and iframe.get('src'):
                pdf_link = iframe.get('src')
                if pdf_link.startswith('//'):
                    pdf_link = 'https:' + pdf_link
                elif not pdf_link.startswith(('http://', 'https://')):
                    pdf_link = urljoin(domain, pdf_link)
            
            # 方法2: 寻找具有特定属性的链接
            if not pdf_link:
                for a in soup.find_all('a'):
                    href = a.get('href', '')
                    if href and href.endswith('.pdf'):
                        pdf_link = href
                        if not pdf_link.startswith(('http://', 'https://')):
                            pdf_link = urljoin(domain, pdf_link)
                        break
            
            if not pdf_link:
                logger.warning(f"在 {domain} 上找不到PDF链接")
                continue
            
            # 下载PDF
            logger.info(f"开始下载PDF: {pdf_link}")
            pdf_response = requests.get(pdf_link, headers=headers, stream=True, timeout=30)
            
            if pdf_response.status_code != 200:
                logger.warning(f"下载PDF失败，状态码: {pdf_response.status_code}")
                continue
            
            # 保存PDF
            with open(output_path, 'wb') as f:
                for chunk in pdf_response.iter_content(chunk_size=8192):
                    if chunk:
                        f.write(chunk)
            
            logger.info(f"成功下载: {output_path}")
            return True
            
        except Exception as e:
            logger.error(f"从 {domain} 下载 {clean_doi_str} 时发生错误: {str(e)}")
    
    logger.error(f"无法从任何域名下载DOI: {clean_doi_str}")
    return False

def process_dois_from_file(file_path, output_dir, domains):
    """从文件中处理多个DOI，并保存无法下载的DOI"""
    if not os.path.exists(file_path):
        logger.error(f"文件不存在: {file_path}")
        return
    
    try:
        with open(file_path, 'r', encoding='utf-8') as f:
            dois = [line.strip() for line in f if line.strip()]
    except Exception as e:
        logger.error(f"读取文件 {file_path} 失败: {str(e)}")
        return
    
    logger.info(f"从文件 {file_path} 中读取了 {len(dois)} 个DOI")
    
    success_count = 0
    failed_dois = []  # 存储下载失败的DOI
    
    for i, doi in enumerate(tqdm(dois, desc="下载进度")):
        if i > 0:  # 第一个请求之后添加随机延迟
            time.sleep(random.uniform(2, 5))  # 随机延迟2-5秒，避免被检测为爬虫
        
        if download_paper(doi, output_dir, domains):
            success_count += 1
        else:
            failed_dois.append(doi)  # 添加到失败列表
    
    # 保存失败的DOI到文件
    if failed_dois:
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        failed_file = os.path.join(output_dir, f"failed_dois_{timestamp}.txt")
        try:
            with open(failed_file, 'w', encoding='utf-8') as f:
                for doi in failed_dois:
                    f.write(f"{doi}\n")
            logger.info(f"已将 {len(failed_dois)} 个下载失败的DOI保存到: {failed_file}")
        except Exception as e:
            logger.error(f"保存失败DOI列表时出错: {str(e)}")
    
    logger.info(f"共处理 {len(dois)} 个DOI，成功下载 {success_count} 个文献，失败 {len(failed_dois)} 个")
    return success_count, len(failed_dois)

def main():
    parser = argparse.ArgumentParser(description='通过DOI从Sci-Hub下载学术文献')
    parser.add_argument('--doi', type=str, help='单个DOI')
    parser.add_argument('--file', type=str, help='包含DOI的文件，每行一个')
    parser.add_argument('--output', type=str, default='./downloads', help='下载文件保存目录')
    
    args = parser.parse_args()
    
    if not args.doi and not args.file:
        parser.error("请提供DOI (--doi) 或DOI文件 (--file)")
        return
    
    # 创建输出目录
    os.makedirs(args.output, exist_ok=True)
    
    # 检查可用的Sci-Hub域名
    domains = check_scihub_domains()
    if not domains:
        logger.error("没有找到可用的Sci-Hub域名，请稍后再试或更新域名列表")
        return
    
    # 处理单个DOI
    if args.doi:
        result = download_paper(args.doi, args.output, domains)
        if not result:
            # 如果单个DOI下载失败，也将其保存
            failed_file = os.path.join(args.output, "failed_dois_single.txt")
            try:
                with open(failed_file, 'w', encoding='utf-8') as f:
                    f.write(f"{args.doi}\n")
                logger.info(f"下载失败的DOI已保存到: {failed_file}")
            except Exception as e:
                logger.error(f"保存失败DOI时出错: {str(e)}")
    
    # 处理文件中的DOI列表
    if args.file:
        process_dois_from_file(args.file, args.output, domains)

if __name__ == "__main__":
    main()