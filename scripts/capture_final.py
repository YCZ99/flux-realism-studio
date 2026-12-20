"""在 Flux Realism Studio 已配置 HF_TOKEN 的情况下，真实调用一次并截图。

前置条件：
    1. 已设置 HF_TOKEN（以及需要的 HF_PROXY），并已启动 python app.py；
    2. 服务运行在 http://127.0.0.1:5001。

输出：
    docs/screenshots/01_studio.png   生成成功后的主界面
    docs/screenshots/02_api_log.png  API 调用记录/历史
    outputs/final.png                最终生成图像
    outputs/final_call.txt           页面显示的真实调用记录文本
"""
from __future__ import annotations

import base64
import os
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
URL = "http://127.0.0.1:5001/"

opts = Options()
opts.binary_location = CHROME
opts.add_argument("--headless=new")
opts.add_argument("--no-sandbox")
opts.add_argument("--disable-gpu")
opts.add_argument("--disable-dev-shm-usage")
opts.add_argument("--window-size=1440,1400")
opts.add_argument("--hide-scrollbars")
opts.add_argument("--user-data-dir=" + str(ROOT / "capture_profile"))
opts.set_capability("goog:loggingPrefs", {"browser": "ALL"})

driver = webdriver.Chrome(service=Service(DRIVER), options=opts)
wait = WebDriverWait(driver, 20)
try:
    driver.get(URL)
    wait.until(lambda d: d.find_element(By.ID, "prompt").get_attribute("value"))
    prompt = driver.find_element(By.ID, "prompt").get_attribute("value")
    print("prompt length:", len(prompt))
    driver.find_element(By.ID, "generate-btn").click()

    deadline = time.time() + 300
    result = None
    while time.time() < deadline:
        status = driver.find_element(By.ID, "result-status").text
        if status == "完成":
            result = "ok"
            break
        error_state = driver.find_element(By.ID, "error-state")
        if not error_state.get_attribute("hidden"):
            result = "error"
            break
        time.sleep(2)
    if result is None:
        print("timeout waiting for result")
        driver.save_screenshot(str(ROOT / "probe_timeout.png"))
        raise SystemExit(2)
    if result == "error":
        print("generation failed:", driver.find_element(By.ID, "error-message").text)
        driver.save_screenshot(str(ROOT / "probe_final_error.png"))
        raise SystemExit(1)

    time.sleep(2)
    result_image = driver.find_element(By.ID, "result-image")
    src = result_image.get_attribute("src")
    if not src:
        raise RuntimeError("result image has no src")
    if src.startswith("data:image/"):
        header, payload = src.split(",", 1)
        data = base64.b64decode(payload)
        (ROOT / "outputs").mkdir(exist_ok=True)
        (ROOT / "outputs" / "final.png").write_bytes(data)
        print("saved outputs/final.png", len(data), "bytes")
    else:
        print("result image src:", src)

    (ROOT / "docs" / "screenshots").mkdir(parents=True, exist_ok=True)
    driver.save_screenshot(str(ROOT / "docs" / "screenshots" / "01_studio.png"))
    print("saved docs/screenshots/01_studio.png")

    log_text = driver.find_element(By.ID, "log").text
    (ROOT / "outputs" / "final_call.txt").write_text(log_text, encoding="utf-8")
    print("saved outputs/final_call.txt")
    print("log status:", driver.find_element(By.ID, "log-status").text)
    print("model used in UI text:", driver.find_element(By.ID, "result-meta").text[:300])
    print("download href:", driver.find_element(By.ID, "download-btn").get_attribute("href")[:160])

    driver.execute_script("document.getElementById('log').scrollIntoView({block:'start'});")
    time.sleep(1)
    driver.save_screenshot(str(ROOT / "docs" / "screenshots" / "02_api_log.png"))
    print("saved docs/screenshots/02_api_log.png")

    for entry in driver.get_log("browser"):
        message = entry.get("message", "")
        if "file://" not in message and "chrome-extension" not in message:
            print("LOG", entry.get("level"), message[:400])
finally:
    driver.quit()
