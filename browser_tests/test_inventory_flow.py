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
    from selenium.webdriver.common.action_chains import ActionChains
    from selenium.webdriver.common.keys import Keys
    from selenium.common.exceptions import NoSuchElementException, StaleElementReferenceException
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

    def visible_skus(self) -> list[str]:
        try:
            return sorted(
                element.get_attribute("data-copy-sku")
                for element in self.driver.find_elements(By.CSS_SELECTOR, "#inventory-body [data-copy-sku]")
            )
        except StaleElementReferenceException:
            return []

    def wait_for_skus(self, expected_skus: set[str]) -> None:
        self.wait.until(
            lambda _driver: self.visible_skus() == sorted(expected_skus),
            message=f"Se esperaban los SKU {sorted(expected_skus)} y se vieron {self.visible_skus()}",
        )

    def crud_stock_value(self, item_id: int) -> str | None:
        try:
            return self.driver.find_element(By.ID, f"item-crud-stock-{item_id}").get_attribute("value")
        except (NoSuchElementException, StaleElementReferenceException):
            return None

    def clear_inventory_filters(self) -> None:
        clear_button = self.driver.find_element(By.ID, "clear-inventory-filters")
        if clear_button.is_displayed():
            clear_button.click()

    def add_filter_fixtures(self) -> None:
        db = app.connect()
        try:
            low_stock = app.create_item(db, {
                "sku": "BAJO-01", "name": "Artículo bajo", "location": "ESTANTERIA-A", "minimum_stock": 5,
            })
            app.record_event(db, low_stock["id"], "RECEIPT", 2, "Entrada de fixture")
            no_movements = app.create_item(db, {
                "sku": "SINMOV-01", "name": "Artículo sin movimientos", "location": "ESTANTERIA-B",
            })
            db.execute("UPDATE items SET crud_stock=4 WHERE id=?", (no_movements["id"],))
            db.commit()
        finally:
            db.close()

    def test_inventory_filters_history_filters_and_keyboard_shortcuts(self) -> None:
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
        self.wait.until(expected.text_to_be_present_in_element((By.ID, "inventory-body"), "7"))
        self.wait.until(
            expected.text_to_be_present_in_element((By.ID, "history-list"), "Compra de prueba de navegador")
        )

        db = app.connect()
        try:
            app.record_event(db, 1, "CONSUMPTION", 2, "Consumo de prueba de navegador")
        finally:
            db.close()
        self.driver.find_element(By.ID, "refresh-data-button").click()
        self.wait.until(
            expected.text_to_be_present_in_element((By.ID, "history-list"), "Consumo de prueba de navegador")
        )
        self.wait.until(lambda _driver: self.crud_stock_value(1) == "0")

        crud_input = self.driver.find_element(By.ID, "item-crud-stock-1")
        crud_input.clear()
        crud_input.send_keys("99")
        crud_input.send_keys(Keys.ESCAPE)
        self.wait.until(lambda _driver: self.crud_stock_value(1) == "0")
        crud_input = self.driver.find_element(By.ID, "item-crud-stock-1")
        crud_input.clear()
        crud_input.send_keys("5")
        crud_input.send_keys(Keys.TAB)
        self.wait.until(expected.text_to_be_present_in_element((By.ID, "toast"), "Stock CRUD sobrescrito"))
        self.wait.until(lambda _driver: self.crud_stock_value(1) == "5")

        self.add_filter_fixtures()
        self.driver.find_element(By.ID, "refresh-data-button").click()
        self.wait_for_skus({"BROWSER-01", "BAJO-01", "SINMOV-01"})

        location_filter = Select(self.driver.find_element(By.ID, "inventory-location-filter"))
        location_filter.select_by_value("loc:estanteria-a")
        self.wait_for_skus({"BAJO-01"})
        location_filter = Select(self.driver.find_element(By.ID, "inventory-location-filter"))
        location_filter.select_by_value("loc:estanteria-b")
        self.wait_for_skus({"BROWSER-01", "SINMOV-01"})
        self.clear_inventory_filters()
        self.wait_for_skus({"BROWSER-01", "BAJO-01", "SINMOV-01"})

        self.driver.find_element(By.ID, "inventory-differences-only").click()
        self.wait_for_skus({"BAJO-01", "SINMOV-01"})
        Select(self.driver.find_element(By.ID, "inventory-difference-direction")).select_by_value("crud-more")
        self.wait_for_skus({"SINMOV-01"})
        Select(self.driver.find_element(By.ID, "inventory-difference-direction")).select_by_value("events-more")
        self.wait_for_skus({"BAJO-01"})
        self.clear_inventory_filters()

        self.driver.find_element(By.ID, "inventory-low-stock-only").click()
        self.wait_for_skus({"BAJO-01"})
        self.clear_inventory_filters()
        self.driver.find_element(By.ID, "inventory-no-minimum-only").click()
        self.wait_for_skus({"BROWSER-01", "SINMOV-01"})
        self.clear_inventory_filters()
        self.driver.find_element(By.ID, "inventory-zero-stock-only").click()
        self.wait_for_skus({"SINMOV-01"})
        self.clear_inventory_filters()
        self.driver.find_element(By.ID, "inventory-crud-zero-only").click()
        self.wait_for_skus({"BAJO-01"})
        self.clear_inventory_filters()
        self.driver.find_element(By.ID, "inventory-no-movements-only").click()
        self.wait_for_skus({"SINMOV-01"})

        self.driver.find_element(By.ID, "inventory-search").send_keys("NO EXISTE")
        self.wait.until(expected.text_to_be_present_in_element((By.ID, "inventory-body"), "No hay artículos que coincidan"))
        self.driver.find_element(By.ID, "inventory-search").send_keys(Keys.ESCAPE)
        self.wait_for_skus({"SINMOV-01"})
        self.driver.execute_script("document.getElementById('inventory-heading').focus()")
        ActionChains(self.driver).send_keys("/").perform()
        self.wait.until(lambda _driver: self.driver.switch_to.active_element.get_attribute("id") == "inventory-search")
        self.clear_inventory_filters()
        self.wait_for_skus({"BROWSER-01", "BAJO-01", "SINMOV-01"})

        history_type = Select(self.driver.find_element(By.ID, "event-type-filter"))
        history_type.select_by_value("CONSUMPTION")
        Select(self.driver.find_element(By.ID, "event-direction-filter")).select_by_value("out")
        history_range = Select(self.driver.find_element(By.ID, "history-range"))
        history_range.select_by_value("90")
        self.wait.until(expected.text_to_be_present_in_element((By.ID, "history-list"), "Consumo de prueba de navegador"))
        self.wait.until(lambda _driver: len(self.driver.find_elements(By.CSS_SELECTOR, "#history-list .event-row")) == 1)
        history_search = self.driver.find_element(By.ID, "history-search")
        history_search.send_keys("SIN COINCIDENCIAS")
        self.wait.until(expected.text_to_be_present_in_element((By.ID, "history-list"), "No hay movimientos que coincidan"))
        history_search.send_keys(Keys.ESCAPE)
        self.wait.until(lambda _driver: len(self.driver.find_elements(By.CSS_SELECTOR, "#history-list .event-row")) == 1)

        self.driver.execute_script("document.querySelector('.history-heading').scrollIntoView({block:'center'})")
        self.driver.execute_script("document.getElementById('history-heading-title').focus()")
        ActionChains(self.driver).send_keys("/").perform()
        self.wait.until(lambda _driver: self.driver.switch_to.active_element.get_attribute("id") == "history-search")

        self.driver.find_element(By.ID, "clear-history-filters").click()
        Select(self.driver.find_element(By.ID, "history-filter")).select_by_value("1")
        self.wait.until(lambda _driver: len(self.driver.find_elements(By.CSS_SELECTOR, "#history-list .event-row")) == 2)
        self.driver.find_element(By.CSS_SELECTOR, "#history-list [data-event-details]").click()
        self.wait.until(expected.visibility_of_element_located((By.ID, "event-dialog")))
        self.wait.until(
            expected.text_to_be_present_in_element((By.ID, "event-detail-reason"), "Consumo de prueba de navegador")
        )
        self.assertIn("BROWSER-01", self.driver.find_element(By.ID, "event-detail-sku").text)

        self.driver.switch_to.active_element.send_keys(Keys.ARROW_RIGHT)
        self.wait.until(expected.text_to_be_present_in_element((By.ID, "event-detail-reason"), "Compra de prueba de navegador"))
        self.driver.switch_to.active_element.send_keys(Keys.ARROW_LEFT)
        self.wait.until(expected.text_to_be_present_in_element((By.ID, "event-detail-reason"), "Consumo de prueba de navegador"))
        self.driver.switch_to.active_element.send_keys(Keys.ESCAPE)
        self.wait.until(lambda driver: not driver.find_element(By.ID, "event-dialog").get_attribute("open"))


if __name__ == "__main__":
    unittest.main()
