"""Recorrido opcional de navegador para los flujos principales del almacén."""

from __future__ import annotations

import os
import shutil
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path

os.environ["INVENTORY_HOST"] = "127.0.0.1"
os.environ["INVENTORY_PORT"] = "8000"

import app


class QuietHandler(app.Handler):
    def log_message(self, fmt: str, *args: object) -> None:
        pass

try:
    from selenium import webdriver
    from selenium.webdriver.chrome.options import Options
    from selenium.webdriver.chrome.service import Service
    from selenium.webdriver.common.by import By
    from selenium.webdriver.support import expected_conditions as expected
    from selenium.webdriver.support.ui import Select, WebDriverWait
except ImportError:
    webdriver = None


CHROME_CANDIDATES = [
    Path(os.environ.get("PROGRAMFILES", r"C:\Program Files")) / "Google/Chrome/Application/chrome.exe",
    Path(os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)")) / "Google/Chrome/Application/chrome.exe",
    Path(os.environ.get("LOCALAPPDATA", "")) / "Google/Chrome/Application/chrome.exe",
    Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"),
    Path.home() / "Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
]
CHROME_BINARY = next(
    (Path(binary) for name in ("chrome", "google-chrome", "chromium", "chromium-browser", "msedge")
     if (binary := shutil.which(name))),
    next((candidate for candidate in CHROME_CANDIDATES if candidate.is_file()), None),
)
CHROMEDRIVER_BINARY = os.environ.get("SELENIUM_CHROMEDRIVER") or shutil.which("chromedriver")
SKIP_REASON = "Instala requirements-browser.txt, Google Chrome y ChromeDriver en PATH para ejecutar esta prueba."


@unittest.skipUnless(webdriver is not None and CHROME_BINARY and CHROMEDRIVER_BINARY, SKIP_REASON)
class InventoryBrowserFlowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.temporary_directory = tempfile.TemporaryDirectory(prefix="almacen-browser-test-")
        cls.original_db_path = app.DB_PATH
        cls.original_host = app.HOST
        cls.original_port = app.PORT
        cls.server = None
        cls.server_thread = None
        cls.driver = None
        try:
            app.DB_PATH = Path(cls.temporary_directory.name) / "inventory.sqlite"
            app.HOST = "127.0.0.1"
            app.initialize()
            cls.server = app.create_http_server(app.HOST, 0, QuietHandler)
            app.PORT = cls.server.server_address[1]
            cls.server_thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
            cls.server_thread.start()

            options = Options()
            options.binary_location = str(CHROME_BINARY)
            options.add_argument("--headless=new")
            options.add_argument("--disable-gpu")
            cls.driver = webdriver.Chrome(
                service=Service(executable_path=CHROMEDRIVER_BINARY),
                options=options,
            )
        except Exception:
            if cls.driver is not None:
                cls.driver.quit()
            if cls.server is not None:
                cls.server.shutdown()
                cls.server.server_close()
            if cls.server_thread is not None:
                cls.server_thread.join(timeout=5)
            app.DB_PATH = cls.original_db_path
            app.HOST = cls.original_host
            app.PORT = cls.original_port
            cls.temporary_directory.cleanup()
            raise

        cls.wait = WebDriverWait(cls.driver, 10)
        cls.base_url = f"http://127.0.0.1:{app.PORT}/"

    @classmethod
    def tearDownClass(cls) -> None:
        try:
            if cls.driver is not None:
                cls.driver.quit()
        finally:
            try:
                cls.server.shutdown()
                cls.server.server_close()
                cls.server_thread.join(timeout=5)
            finally:
                app.DB_PATH = cls.original_db_path
                app.HOST = cls.original_host
                app.PORT = cls.original_port
                cls.temporary_directory.cleanup()

    def test_create_item_record_movement_and_open_history_detail(self) -> None:
        self.driver.get(self.base_url)
        self.wait.until(expected.visibility_of_element_located((By.ID, "inventory-heading")))
        self.driver.find_element(By.ID, "new-item-button").click()

        self.wait.until(expected.visibility_of_element_located((By.ID, "item-dialog")))
        self.driver.find_element(By.NAME, "sku").send_keys("BROWSER-01")
        self.driver.find_element(By.NAME, "name").send_keys("Artículo navegador")
        self.driver.find_element(By.NAME, "location").send_keys("ESTANTERIA-B")
        self.driver.find_element(By.ID, "save-item").click()
        self.wait.until(expected.text_to_be_present_in_element((By.ID, "inventory-body"), "Artículo navegador"))

        item_select = Select(self.driver.find_element(By.ID, "movement-item"))
        self.wait.until(lambda _driver: len(item_select.options) > 1)
        item_select.select_by_value("1")
        self.driver.find_element(By.ID, "movement-quantity").send_keys("7")
        self.driver.find_element(By.ID, "movement-reason").send_keys("Compra de prueba de navegador")
        self.driver.find_element(By.CSS_SELECTOR, "#movement-form button[type='submit']").click()
        self.wait.until(
            expected.text_to_be_present_in_element((By.ID, "inventory-body"), "7")
        )
        self.wait.until(
            expected.text_to_be_present_in_element((By.ID, "history-list"), "Compra de prueba de navegador")
        )

        self.driver.find_element(By.CSS_SELECTOR, "#history-list [data-event-details]").click()
        self.wait.until(expected.visibility_of_element_located((By.ID, "event-dialog")))
        self.wait.until(
            expected.text_to_be_present_in_element((By.ID, "event-detail-reason"), "Compra de prueba de navegador")
        )
        self.assertIn("BROWSER-01", self.driver.find_element(By.ID, "event-detail-sku").text)

        self.driver.switch_to.active_element.send_keys("\ue00c")
        self.wait.until(lambda driver: not driver.find_element(By.ID, "event-dialog").get_attribute("open"))
        inventory_search = self.driver.find_element(By.ID, "inventory-search")
        inventory_search.send_keys("ARTICULO-INEXISTENTE")
        self.wait.until(
            expected.text_to_be_present_in_element((By.ID, "inventory-body"), "No hay artículos que coincidan")
        )
        inventory_search.send_keys("\ue00c")
        self.wait.until(
            expected.text_to_be_present_in_element((By.ID, "inventory-body"), "Artículo navegador")
        )


if __name__ == "__main__":
    unittest.main()
