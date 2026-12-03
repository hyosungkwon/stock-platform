import urllib3
import xml.etree.ElementTree as ET

def fetch_rss_news(url, count=5):
    try:
        headers = {
            'User-Agent': (
                'Mozilla/5.0 (Windows NT 10.0; Win64; x64) '
                'AppleWebKit/537.36 (KHTML, like Gecko) '
                'Chrome/91.0.4472.124 Safari/537.36'
            )
        }
        http = urllib3.PoolManager(cert_reqs='CERT_NONE')
        r = http.request('GET', url, headers=headers, timeout=5.0)
        if r.status == 200:
            root = ET.fromstring(r.data)
            items = []
            for item in root.findall('.//item')[:count]:
                title_el = item.find('title')
                link_el = item.find('link')
                title = title_el.text if title_el is not None else "제목 없음"
                link = link_el.text if link_el is not None else "#"
                items.append({"title": title, "link": link})
            return items
    except Exception:
        return []
    return []
