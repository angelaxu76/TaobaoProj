import re
import sys
import time
from pathlib import Path

from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC

from config import ECCO, ensure_all_dirs
from selenium.webdriver.chrome.service import Service

# 解决 Windows 控制台中文输出问题
try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

# 童鞋目前没有做：False = 抓商品信息时识别为 kids 的不写 TXT（下面的入口本身也不含童鞋）
INCLUDE_KIDS = False

# === 需要抓取的类目页面 ===
# 2026-12-30 逐个入口比对过商品编码：women + men 两个总页已包含鞋类、户外、高尔夫、折扣、
# 包袋配件的全部成人商品，原来的鞋类 / outdoor / golf / sale 子类目都没有独有商品。
# 折扣页和新品页只作兜底（抓取过程中刚补货或刚上架的商品）。
# 没有用 /sale 和 /new 总页：/sale 里混有童鞋（89 个），分男女的页面已经覆盖。
TARGET_URLS = [
    ("https://gb.ecco.com/women", "Women"),
    ("https://gb.ecco.com/men", "Men"),
    ("https://gb.ecco.com/sale/women", "Women sale"),
    ("https://gb.ecco.com/sale/men", "Men sale"),
    ("https://gb.ecco.com/women/featured/new-arrivals", "Women new"),
    ("https://gb.ecco.com/men/featured/new-arrivals", "Men new"),
]

OUTPUT_FILE: Path = ECCO["BASE"] / "publication" / "product_links.txt"


# ================== 通用小工具 ==================


def build_driver() -> webdriver.Chrome:
    """
    创建统一配置的 Chrome driver：
    - 禁用通知弹窗（不会再出现 Allow / Block）
    - 最大化窗口
    - 版本不匹配时主动下载匹配驱动，并更新本地驱动目录供下次直接使用
    """
    import re, shutil, subprocess
    from pathlib import Path as _Path

    options = Options()
    # 如需无头模式可以打开下一行：
    # options.add_argument("--headless=new")
    options.add_argument("--disable-gpu")
    options.add_argument("--start-maximized")

    # ⭐ 禁用通知弹窗 = 自动等于 Block，Selenium 点不到系统弹窗，所以从根源关闭
    prefs = {
        "profile.default_content_setting_values.notifications": 2
    }
    options.add_experimental_option("prefs", prefs)

    from cfg.settings import _resolve_chromedriver_path

    def _driver_major(path: str) -> int | None:
        try:
            out = subprocess.check_output([path, "--version"], timeout=5).decode("utf-8", "ignore")
            m = re.search(r"\b(\d+)\b", out)
            return int(m.group(1)) if m else None
        except Exception:
            return None

    def _chrome_major() -> int | None:
        try:
            import winreg
            for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
                try:
                    key = winreg.OpenKey(root, r"SOFTWARE\Google\Chrome\BLBeacon")
                    ver, _ = winreg.QueryValueEx(key, "version")
                    m = re.match(r"(\d+)", ver)
                    if m:
                        return int(m.group(1))
                except OSError:
                    pass
        except Exception:
            pass
        exe = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
        try:
            out = subprocess.check_output([exe, "--version"], timeout=5).decode("utf-8", "ignore")
            m = re.search(r"\b(\d+)\b", out)
            if m:
                return int(m.group(1))
        except Exception:
            pass
        return None

    driver_path = _resolve_chromedriver_path()
    chrome_v = _chrome_major()
    driver_v = _driver_major(driver_path) if driver_path else None

    # 版本匹配（或无法检测），直接使用本地 driver
    if driver_path and (not chrome_v or not driver_v or chrome_v == driver_v):
        return webdriver.Chrome(service=Service(driver_path), options=options)

    # 版本不符：主动下载匹配驱动
    from webdriver_manager.chrome import ChromeDriverManager
    print(f"[ecco] 本地 driver(v{driver_v}) 与 Chrome(v{chrome_v})不符，获取匹配驱动…")
    new_path = ChromeDriverManager().install()

    # 按候选目录顺序尝试写入，谁先可写谁就是目标
    # VM上：先写 VMware 共享目录（惠及所有VM）；本机：共享目录不通则写 D:\TB\drivers
    from cfg.settings import _DRIVER_DIR_CANDIDATES
    for _target_dir in _DRIVER_DIR_CANDIDATES:
        _dest = _target_dir / "chromedriver.exe"
        try:
            _target_dir.mkdir(parents=True, exist_ok=True)
            shutil.copy2(new_path, _dest)
            print(f"[ecco] ✅ 已更新驱动 → {_dest}，下次将直接使用")
            break
        except Exception:
            pass

    return webdriver.Chrome(service=Service(new_path), options=options)


def try_accept_cookies(driver: webdriver.Chrome, timeout: int = 12) -> bool:
    """
    自动处理 ECCO 网站的 Cookie 弹窗：
    - 优先点击 “Accept all cookies”
    - 兼容其他 Accept / Allow / OK 文案
    - 同时尝试主页面和 iframe 内的按钮
    """
    # 常见 cookie 按钮 XPATH 列表（从最精确到最模糊）
    button_xpaths = [
        "//button[normalize-space()='Accept all cookies']",
        "//button[contains(., 'Accept all cookies')]",
        "//button[contains(., 'Accept All Cookies')]",
        "//button[contains(., 'Accept all')]",
        "//button[contains(., 'Accept All')]",
        "//button[contains(., 'ACCEPT ALL')]",
        "//button[contains(., 'Accept')]",
        "//button[contains(., 'ALLOW')]",
        "//button[contains(., 'Allow')]",
        "//button[contains(., 'I Agree')]",
        "//button[contains(., 'OK')]",
        "//button[contains(@id, 'accept')]",
        "//button[contains(@class, 'accept')]",
    ]

    # ---------- 先在主页面找 ----------
    for xp in button_xpaths:
        try:
            btn = WebDriverWait(driver, timeout).until(
                EC.element_to_be_clickable((By.XPATH, xp))
            )
            driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", btn)
            time.sleep(0.2)
            btn.click()
            print("🍪 已自动点击 Cookie 按钮（主页面）")
            return True
        except Exception:
            # 没找到该 xpath 就继续尝试下一个
            continue

    # ---------- 再尝试 iframe 内部 ----------
    try:
        iframes = driver.find_elements(By.TAG_NAME, "iframe")
    except Exception:
        iframes = []

    for frame in iframes:
        try:
            driver.switch_to.frame(frame)
            for xp in button_xpaths:
                try:
                    btn = WebDriverWait(driver, 3).until(
                        EC.element_to_be_clickable((By.XPATH, xp))
                    )
                    btn.click()
                    print("🍪 已自动点击 Cookie 按钮（iframe 内）")
                    driver.switch_to.default_content()
                    return True
                except Exception:
                    continue
            driver.switch_to.default_content()
        except Exception:
            driver.switch_to.default_content()
            continue

    print("ℹ️ 未发现 Cookie 弹窗或无需处理")
    return False


def click_show_more_until_end(
    driver: webdriver.Chrome,
    timeout: int = 10,
    max_rounds: int = 200,
):
    """
    反复点击 “Show more” 按钮直到按钮消失或达到上限。
    ECCO 列表页按钮特征：
      data-testid="pagination-results-button"
    """
    rounds = 0
    while rounds < max_rounds:
        try:
            btn = WebDriverWait(driver, timeout).until(
                EC.element_to_be_clickable(
                    (By.CSS_SELECTOR, '[data-testid="pagination-results-button"]')
                )
            )
            driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", btn)
            time.sleep(0.2)
            btn.click()
            rounds += 1
            print(f"   🔁 第 {rounds} 次点击 Show more")
            # 等待新商品加载（简单等一下）
            time.sleep(1.0)
        except Exception:
            print("   ⛳ 未找到更多 Show more 按钮，认为已到底")
            break


def collect_links_from_page(driver: webdriver.Chrome) -> set[str]:
    """
    从当前列表页提取所有商品链接，适配 ECCO GB 新版结构：
    - 列表容器：data-testid="product-list-grid"
    - 商品卡片：data-testid="ProductTile"
    - 链接：a.chakra-link[href*='/product/']
    """
    # 等待列表区域出现
    try:
        WebDriverWait(driver, 15).until(
            EC.visibility_of_element_located(
                (By.CSS_SELECTOR, '[data-testid="product-list-grid"]')
            )
        )
    except Exception:
        print("⚠️ 列表网格等待超时，仍尝试继续")

    # 自动点 “Show more” 把所有商品加载出来
    click_show_more_until_end(driver, timeout=10)

    links: set[str] = set()

    # 优先：从 ProductTile 中找
    try:
        anchors = driver.find_elements(
            By.CSS_SELECTOR,
            '[data-testid="ProductTile"] a.chakra-link[href*="/product/"]',
        )
        for a in anchors:
            href = a.get_attribute("href")
            if href and "/product/" in href:
                links.add(href)
    except Exception as e:
        print(f"⚠️ ProductTile 链接获取失败（超时/连接断开），跳过主选: {e}")

    # 兜底：整个商品网格里任意 /product/ 链接
    if not links:
        try:
            fallback = driver.find_elements(
                By.CSS_SELECTOR,
                '[data-testid="product-list-grid"] a[href*="/product/"]',
            )
            for a in fallback:
                href = a.get_attribute("href")
                if href and "/product/" in href:
                    links.add(href)
        except Exception as e:
            print(f"⚠️ 兜底链接获取也失败，返回空集: {e}")

    return links


def expected_count(driver: webdriver.Chrome) -> int | None:
    """官网给出的该类目商品总数；读不到返回 None"""
    try:
        m = re.search(r'nbHits\\*":\s*(\d+)', driver.page_source)
        return int(m.group(1)) if m else None
    except Exception:
        return None


def scrape_category(driver: webdriver.Chrome, url: str, accept_cookies: bool) -> tuple[set[str], int | None]:
    """打开一个类目页，返回 (商品链接, 官网商品总数)"""
    driver.get(url)
    time.sleep(5)
    if accept_cookies:
        try_accept_cookies(driver)
    total = expected_count(driver)   # 点 Show more 之前读，避免页面变大后再取一遍源码
    return collect_links_from_page(driver), total


# ================== 主流程 ==================


def ecco_get_links():
    ensure_all_dirs(OUTPUT_FILE.parent)

    driver = build_driver()

    try:
        all_links: set[str] = set()
        is_first_page = True

        incomplete = []

        for url, label in TARGET_URLS:
            print(f"\n🔍 正在打开 [{label}]: {url}")
            links: set[str] = set()
            total = None

            # 入口少，单页没抓全影响很大：数量不足或异常时换新浏览器重试一次
            for attempt in range(2):
                try:
                    if attempt:
                        print(f"🔄 [{label}] 重启浏览器重试")
                        try:
                            driver.quit()
                        except Exception:
                            pass
                        driver = build_driver()
                        is_first_page = True
                    got, total = scrape_category(driver, url, is_first_page)
                    is_first_page = False
                    links |= got
                except Exception as e:
                    print(f"⚠️ [{label}] 抓取异常: {e}")
                    continue
                if links and len(links) >= (total or 0):
                    break
                print(f"⚠️ [{label}] 只抓到 {len(links)} 条，官网显示 {total} 个商品")
            else:
                incomplete.append(label)

            before = len(all_links)
            all_links.update(links)
            print(f"✅ [{label}] 本类目抓取 {len(links)} 条（官网 {total}），新增 {len(all_links) - before} 条，累计 {len(all_links)} 条")

        if incomplete:
            print(f"\n⚠️ 以下类目重试后仍未抓全: {', '.join(incomplete)}")

        # 写入 TXT
        with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
            for link in sorted(all_links):
                f.write(link + "\n")

        print("\n🎉 所有类目抓取完成")
        print(f"📦 共采集到产品链接 {len(all_links)} 条")
        print(f"📄 已保存到: {OUTPUT_FILE}")

    finally:
        try:
            driver.quit()
        except Exception:
            pass


if __name__ == "__main__":
    ecco_get_links()
