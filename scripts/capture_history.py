"""从 Flux Realism Studio 的真实历史记录重新抓图（不发起新的 Space 调用）。"""
import time
from pathlib import Path

from selenium import webdriver
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait

ROOT = Path(__file__).resolve().parents[1]
CHROME = r"C:\Users\Arvvhan\Documents\deepseek-harness\default-workspace\sw_makeup\chrome_for_testing\chrome-win64\chrome.exe"
DRIVER = r"C:\Users\Arvvhan\Documents\deepseek-harness\default-workspace\sw_makeup\chrome_for_testing\chromedriver-win64\chromedriver.exe"
opts = Options()
opts.binary_location = CHROME
opts.add_argument("--headless=new")
opts.add_argument("--no-sandbox")
opts.add_argument("--disable-gpu")
opts.add_argument("--disable-dev-shm-usage")
opts.add_argument("--window-size=1440,1400")
opts.add_argument("--hide-scrollbars")
opts.add_argument("--user-data-dir=" + str(ROOT / "capture_profile_history"))
driver = webdriver.Chrome(service=Service(DRIVER), options=opts)
wait = WebDriverWait(driver, 25)
try:
    driver.get("http://127.0.0.1:5001/")
    # fetchLogs 会自动加载最近一次成功记录并调用 showHistoryRecord
    wait.until(lambda d: d.find_element(By.ID, "result-image").get_attribute("src"))
    time.sleep(2)
    print("HISTORY_STATUS", driver.find_element(By.ID, "result-status").text, flush=True)
    print("META", driver.find_element(By.ID, "result-meta").text.replace("\n", " | ")[:500], flush=True)
    driver.execute_script("window.scrollTo(0, 0);")
    time.sleep(0.5)
    driver.save_screenshot(str(ROOT / "docs" / "screenshots" / "01_studio.png"))
    print("saved 01_studio.png", flush=True)
    # 滚动到调用记录区域，并把内部日志框滚到 Space 成功尝试的位置
    driver.execute_script("document.getElementById('log').scrollIntoView({block:'start'});")
    time.sleep(0.5)
    driver.execute_script("const el=document.getElementById('log'); el.scrollTop = 260;")
    time.sleep(0.5)
    driver.save_screenshot(str(ROOT / "docs" / "screenshots" / "02_api_log.png"))
    print("saved 02_api_log.png", flush=True)
finally:
    driver.quit()
