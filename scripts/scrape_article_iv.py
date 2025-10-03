#!/usr/bin/env python3
"""
IMF Article IV Staff Reports Scraper
Downloads Article IV consultation reports from IMF eLibrary for specified date range
"""

import os
import sys
import time
import csv
import re
from datetime import datetime, timedelta
from pathlib import Path
import argparse
import logging

from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.chrome.options import Options
from webdriver_manager.chrome import ChromeDriverManager
from bs4 import BeautifulSoup
import requests
from tqdm import tqdm
import pandas as pd
from urllib.parse import urlencode

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler('logs/scraper.log'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

class IMFArticleIVScraper:
    def __init__(self, output_dir='./data/pdfs/', headless=True):
        self.base_url = "https://www.elibrary.imf.org/search"
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.headless = headless
        self.download_log = []
        self.session = requests.Session()
        self.session.headers.update({
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'
        })

    def _parse_date_string(self, date_text):
        """Parse various 'Publication Date' formats into datetime or return None"""
        if not date_text:
            return None
        text = date_text.strip().replace(',', '')
        # Try specific formats first
        for fmt in ['%d %b %Y', '%d %B %Y', '%b %d %Y', '%B %d %Y', '%Y-%m-%d']:
            try:
                return datetime.strptime(text, fmt)
            except Exception:
                pass
        # Regex fallback like "29 Sep 2025" anywhere in string
        m = re.search(r'(\d{1,2})\s+([A-Za-z]{3,})\s+(\d{4})', text)
        if m:
            try:
                return datetime.strptime(m.group(0), '%d %b %Y')
            except Exception:
                try:
                    return datetime.strptime(m.group(0), '%d %B %Y')
                except Exception:
                    return None
        return None

    def _try_click(self, driver, element):
        try:
            driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", element)
            element.click()
            return True
        except Exception:
            try:
                driver.execute_script("arguments[0].click();", element)
                return True
            except Exception:
                return False

    def _go_to_next_page(self, driver):
        """Attempt to navigate to the next search results page. Returns True if navigated."""
        selectors = [
            "//a[@aria-label='Next page' and not(contains(@class,'disabled'))]",
            "//a[@aria-label='Next' and not(contains(@class,'disabled'))]",
            "//nav[contains(@class,'pagination')]//a[contains(@aria-label,'Next') and not(contains(@class,'disabled'))]",
            "//a[contains(@class,'next') and not(contains(@class,'disabled'))]",
        ]

        for xpath in selectors:
            try:
                next_button = driver.find_element(By.XPATH, xpath)
                if next_button and self._try_click(driver, next_button):
                    time.sleep(3)
                    return True
            except Exception:
                continue

        # Fallback: click the next numeric page after the active one
        try:
            active_li = driver.find_element(By.XPATH, "//ul[contains(@class,'pagination')]//li[contains(@class,'active')]")
            next_link = active_li.find_element(By.XPATH, "following-sibling::li[1]/a")
            if next_link and self._try_click(driver, next_link):
                time.sleep(3)
                return True
        except Exception:
            pass

        return False

    def _build_search_url(self, page_num=1):
        params = {
            'pageSize': '50',
            'q2': 'staff report',
            'sort': 'datedescending',
            't': '002',
            'type_0': 'journalissue',
            'page': str(page_num)
        }
        return f"{self.base_url}?{urlencode(params)}"

    def setup_driver(self):
        """Set up Selenium Chrome driver with appropriate options"""
        chrome_options = Options()
        if self.headless:
            chrome_options.add_argument('--headless=new')
        chrome_options.add_argument('--no-sandbox')
        chrome_options.add_argument('--disable-dev-shm-usage')
        chrome_options.add_argument('--disable-blink-features=AutomationControlled')
        chrome_options.add_experimental_option("excludeSwitches", ["enable-automation", "enable-logging"])
        chrome_options.add_experimental_option('useAutomationExtension', False)
        chrome_options.add_argument('--log-level=3')  # Suppress info/warning messages
        chrome_options.add_argument('--disable-logging')
        chrome_options.add_argument('--silent')

        # Persist profile to help pass WAF and keep cookies between navigations
        user_data_dir = Path('scripts') / 'chrome_profile'
        user_data_dir.mkdir(parents=True, exist_ok=True)
        chrome_options.add_argument(f"--user-data-dir={str(user_data_dir.resolve())}")

        # Configure direct download preferences
        download_dir = str(self.output_dir.resolve())
        prefs = {
            "download.default_directory": download_dir,
            "download.prompt_for_download": False,
            "download.directory_upgrade": True,
            "safebrowsing.enabled": True,
            "profile.default_content_setting_values.automatic_downloads": 1,
            # Force PDFs to download instead of opening in viewer
            "plugins.always_open_pdf_externally": True,
        }
        chrome_options.add_experimental_option("prefs", prefs)

        # Check for local ChromeDriver first to avoid network issues
        local_driver = Path(__file__).parent / "chromedriver.exe"

        if local_driver.exists():
            logger.info(f"Using local ChromeDriver: {local_driver}")
            service = Service(str(local_driver))
        else:
            # Try to use ChromeDriverManager if no local driver
            try:
                logger.info("No local ChromeDriver found, attempting to download...")
                service = Service(ChromeDriverManager().install())
            except Exception as e:
                logger.warning(f"ChromeDriverManager failed: {e}")
                logger.info("Attempting to use ChromeDriver from system PATH...")
                try:
                    # Try using ChromeDriver from PATH
                    service = Service()
                except Exception as e2:
                    logger.error(f"ChromeDriver not found in PATH or scripts folder: {e2}")
                    logger.error("Please run: python download_chromedriver.py")
                    logger.error("Or download ChromeDriver manually from:")
                    logger.error("https://googlechromelabs.github.io/chrome-for-testing/")
                    logger.error("Download version 140 and place chromedriver.exe in the scripts folder")
                    raise

        driver = webdriver.Chrome(service=service, options=chrome_options)
        driver.execute_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined})")

        # Allow downloads in headless mode via DevTools
        try:
            driver.execute_cdp_cmd(
                "Page.setDownloadBehavior",
                {"behavior": "allow", "downloadPath": download_dir}
            )
        except Exception as e:
            logger.debug(f"Could not set CDP download behavior: {e}")

        return driver

    def get_country_code(self, country_name):
        """Map country name to ISO 3-letter code"""
        # Basic mapping - can be expanded
        country_codes = {
            'brazil': 'BRA', 'argentina': 'ARG', 'mexico': 'MEX', 'colombia': 'COL',
            'chile': 'CHL', 'peru': 'PER', 'india': 'IND', 'china': 'CHN',
            'indonesia': 'IDN', 'thailand': 'THA', 'philippines': 'PHL', 'vietnam': 'VNM',
            'south africa': 'ZAF', 'nigeria': 'NGA', 'egypt': 'EGY', 'kenya': 'KEN',
            'germany': 'DEU', 'france': 'FRA', 'italy': 'ITA', 'spain': 'ESP',
            'united kingdom': 'GBR', 'canada': 'CAN', 'australia': 'AUS', 'japan': 'JPN',
            'korea': 'KOR', 'saudi arabia': 'SAU', 'turkey': 'TUR', 'poland': 'POL',
            'russia': 'RUS', 'ukraine': 'UKR', 'pakistan': 'PAK', 'bangladesh': 'BGD',
            'malaysia': 'MYS', 'singapore': 'SGP', 'netherlands': 'NLD', 'belgium': 'BEL',
            'sweden': 'SWE', 'norway': 'NOR', 'denmark': 'DNK', 'finland': 'FIN',
            'greece': 'GRC', 'portugal': 'PRT', 'austria': 'AUT', 'switzerland': 'CHE',
            'new zealand': 'NZL', 'israel': 'ISR', 'uae': 'ARE', 'qatar': 'QAT',
            'kuwait': 'KWT', 'morocco': 'MAR', 'tunisia': 'TUN', 'algeria': 'DZA',
            'costa rica': 'CRI', 'panama': 'PAN', 'uruguay': 'URY', 'paraguay': 'PRY',
            'ecuador': 'ECU', 'bolivia': 'BOL', 'venezuela': 'VEN', 'guatemala': 'GTM',
            'honduras': 'HND', 'el salvador': 'SLV', 'nicaragua': 'NIC',
            'dominican republic': 'DOM', 'jamaica': 'JAM', 'trinidad and tobago': 'TTO',
            'sri lanka': 'LKA', 'myanmar': 'MMR', 'cambodia': 'KHM', 'laos': 'LAO',
            'mongolia': 'MNG', 'nepal': 'NPL', 'bhutan': 'BTN', 'papua new guinea': 'PNG',
            'fiji': 'FJI', 'ghana': 'GHA', 'ethiopia': 'ETH', 'uganda': 'UGA',
            'tanzania': 'TZA', 'zambia': 'ZMB', 'zimbabwe': 'ZWE', 'mozambique': 'MOZ',
            'botswana': 'BWA', 'namibia': 'NAM', 'mauritius': 'MUS', 'rwanda': 'RWA',
            'senegal': 'SEN', 'mali': 'MLI', 'burkina faso': 'BFA', 'benin': 'BEN',
            'togo': 'TGO', 'niger': 'NER', 'chad': 'TCD', 'cameroon': 'CMR',
            'gabon': 'GAB', 'congo': 'COG', 'angola': 'AGO', 'madagascar': 'MDG',
            'malawi': 'MWI', 'lesotho': 'LSO', 'eswatini': 'SWZ', 'albania': 'ALB',
            'armenia': 'ARM', 'azerbaijan': 'AZE', 'belarus': 'BLR', 'bosnia': 'BIH',
            'bulgaria': 'BGR', 'croatia': 'HRV', 'czech': 'CZE', 'estonia': 'EST',
            'georgia': 'GEO', 'hungary': 'HUN', 'kazakhstan': 'KAZ', 'kosovo': 'XKX',
            'kyrgyz': 'KGZ', 'latvia': 'LVA', 'lithuania': 'LTU', 'moldova': 'MDA',
            'montenegro': 'MNE', 'north macedonia': 'MKD', 'romania': 'ROU', 'serbia': 'SRB',
            'slovakia': 'SVK', 'slovenia': 'SVN', 'tajikistan': 'TJK', 'turkmenistan': 'TKM',
            'uzbekistan': 'UZB', 'bahrain': 'BHR', 'jordan': 'JOR', 'lebanon': 'LBN',
            'oman': 'OMN', 'syria': 'SYR', 'yemen': 'YEM', 'iraq': 'IRQ', 'iran': 'IRN',
            'cyprus': 'CYP', 'malta': 'MLT', 'iceland': 'ISL', 'luxembourg': 'LUX',
            'ireland': 'IRL', 'hong kong': 'HKG', 'macao': 'MAC', 'taiwan': 'TWN'
        }

        # Try to find country code
        country_lower = country_name.lower()
        for key, code in country_codes.items():
            if key in country_lower:
                return code

        # If not found, create a code from first 3 letters
        clean_name = re.sub(r'[^a-zA-Z]', '', country_name)[:3].upper()
        return clean_name if clean_name else 'UNK'

    def wait_for_page_load(self, driver, timeout=30, max_retries=3):
        """Wait for the page to fully load after AWS WAF challenge"""
        for retry in range(max_retries):
            try:
                # First, wait a bit for initial page load
                time.sleep(3)

                # Check current URL and title
                logger.info(f"Current URL: {driver.current_url}")
                logger.info(f"Page title: {driver.title}")

                # Try multiple possible indicators that page has loaded
                selectors_to_try = [
                    (By.CLASS_NAME, "search-results"),
                    (By.CLASS_NAME, "searchResultItem"),
                    (By.TAG_NAME, "article"),
                    (By.CLASS_NAME, "item-title"),
                    (By.XPATH, "//div[contains(@class, 'result')]"),
                    (By.XPATH, "//a[contains(text(), 'Article IV')]")
                ]

                for selector_type, selector_value in selectors_to_try:
                    try:
                        element = WebDriverWait(driver, 5).until(
                            EC.presence_of_element_located((selector_type, selector_value))
                        )
                        logger.info(f"Found element: {selector_type} = {selector_value}")
                        time.sleep(2)  # Additional wait for dynamic content
                        return True
                    except:
                        continue

                # If no elements found, check page source
                page_text = driver.page_source[:500]

                if "challenge" in page_text.lower() or "just a moment" in page_text.lower():
                    logger.info(f"WAF challenge still present (retry {retry + 1}/{max_retries}), waiting...")
                    time.sleep(10)  # Longer wait for WAF
                    continue

                # Check if we have any content that looks like search results
                if "staff report" in driver.page_source.lower() or "article iv" in driver.page_source.lower():
                    logger.info("Found Article IV content in page, proceeding...")
                    return True

            except Exception as e:
                logger.warning(f"Error during page load wait: {e}")

        # Last resort - save screenshot for debugging
        try:
            driver.save_screenshot("debug_screenshot.png")
            logger.error("Failed to load page properly. Screenshot saved as debug_screenshot.png")
            logger.error(f"Final URL: {driver.current_url}")
            logger.error(f"Page source preview: {driver.page_source[:1000]}")
        except:
            pass

        return False

    def parse_search_results(self, driver):
        """Parse search results from current page"""
        results = []

        try:
            # Wait for results to be present
            WebDriverWait(driver, 10).until(
                EC.presence_of_element_located((By.PARTIAL_LINK_TEXT, "Article IV"))
            )

            # Find all Article IV links directly
            article_links = driver.find_elements(By.PARTIAL_LINK_TEXT, "Article IV")
            logger.info(f"Found {len(article_links)} Article IV links")

            for title_link in article_links:
                try:
                    title = title_link.text.strip()

                    # Filter for Article IV reports (exclude Selected Issues)
                    if 'selected issues' in title.lower():
                        logger.debug(f"Skipping Selected Issues: {title}")
                        continue

                    # Strict filter: must include "staff report" in the title
                    if 'staff report' not in title.lower():
                        logger.debug(f"Skipping non-staff report item: {title}")
                        continue

                    # Extract country name (usually first part before colon)
                    country_match = re.match(r'^([^:]+):', title)
                    if country_match:
                        country_name = country_match.group(1).strip()
                    else:
                        # Sometimes format is different
                        country_name = title.split('-')[0].strip() if '-' in title else title.split()[0]

                    # Get the article URL
                    article_url = title_link.get_attribute('href')

                    # Navigate to the article's container to get metadata
                    # Go up the DOM tree to find the containing search result div
                    container = None
                    try:
                        # Try to find the parent search result container
                        container = title_link.find_element(By.XPATH, "./ancestor::div[contains(@class, 'layout') and contains(@class, 'type-search-result')]")
                    except:
                        try:
                            # Alternative: go up to find any container with flex layout
                            container = title_link.find_element(By.XPATH, "./ancestor::div[contains(@class, 'display-flex')]")
                        except:
                            logger.debug(f"Could not find container for {country_name}")

                    # Extract publication date and language from the metadata section
                    pub_date = None
                    language = None
                    if container:
                        try:
                            # Parse the container HTML with BeautifulSoup for robust dt/dd pairing
                            html = container.get_attribute('innerHTML')
                            soup = BeautifulSoup(html, 'html.parser')
                            # Try to find dt that says Publication Date (case-insensitive)
                            dt_nodes = [dt for dt in soup.find_all('dt') if 'publication date' in dt.get_text(strip=True).lower()]
                            date_text = None
                            if dt_nodes:
                                dd = dt_nodes[0].find_next('dd')
                                if dd:
                                    date_text = dd.get_text(strip=True)
                            # Fallback: look for text like "29 Sep 2025" near labels
                            if not date_text:
                                text_content = soup.get_text(" ", strip=True)
                                m = re.search(r'(\d{1,2}\s+[A-Za-z]{3,}\s+\d{4})', text_content)
                                if m:
                                    date_text = m.group(1)
                            # Parse to datetime
                            pub_date = self._parse_date_string(date_text)
                            if pub_date:
                                logger.debug(f"Found date: {pub_date} for {country_name}")

                            # Extract Language
                            lang_dt_nodes = [dt for dt in soup.find_all('dt') if 'language' in dt.get_text(strip=True).lower()]
                            if lang_dt_nodes:
                                lang_dd = lang_dt_nodes[0].find_next('dd')
                                if lang_dd:
                                    language = (lang_dd.get_text(strip=True) or '').strip()
                        except Exception as e:
                            logger.debug(f"Could not extract date: {e}")

                        # Get the PDF URL - look for Download PDF button in the same container
                        pdf_url = None
                        try:
                            pdf_link = container.find_element(By.LINK_TEXT, "Download PDF")
                            pdf_url = pdf_link.get_attribute('href')
                        except:
                            pass

                    # If no PDF URL found yet, convert view URL to download URL
                    if not pdf_url and article_url:
                        pdf_url = article_url.replace('/view/', '/downloadpdf/')

                    # Ensure URL is absolute
                    if pdf_url and not pdf_url.startswith('http'):
                        pdf_url = f"https://www.elibrary.imf.org{pdf_url}"

                    # Language filter: skip if explicitly not English
                    if language and language.lower() != 'english':
                        logger.debug(f"Skipping non-English item ({language}): {title}")
                        continue

                    # Add to results
                    if pdf_url:
                        result = {
                            'title': title,
                            'country': country_name,
                            'country_code': self.get_country_code(country_name),
                            'date': pub_date,
                            'pdf_url': pdf_url,
                            'article_url': article_url,
                            'language': language or ''
                        }
                        results.append(result)
                        logger.info(f"Found: {country_name} - {pub_date.strftime('%Y-%m-%d') if pub_date else 'No date'}")

                except Exception as e:
                    logger.error(f"Error processing article: {e}")
                    continue

            logger.info(f"Successfully parsed {len(results)} Article IV reports on this page")

        except Exception as e:
            logger.error(f"Error parsing search results: {e}")

        return results

    def _sync_cookies_from_driver(self, driver):
        """Copy cookies from Selenium driver into requests session"""
        try:
            self.session.cookies.clear()
            for c in driver.get_cookies():
                # requests' cookie jar accepts name/value; domain/path improve matching
                self.session.cookies.set(
                    c.get('name'),
                    c.get('value'),
                    domain=c.get('domain'),
                    path=c.get('path', '/')
                )
        except Exception as e:
            logger.debug(f"Failed to sync cookies: {e}")

    def _looks_like_pdf_headers(self, response):
        content_type = (response.headers.get('Content-Type') or '').lower()
        if 'application/pdf' in content_type:
            return True
        # Some servers don't set proper content-type; check Content-Disposition
        cd = (response.headers.get('Content-Disposition') or '').lower()
        if 'pdf' in cd:
            return True
        return False

    def _download_pdf_direct(self, url, filepath, referer=None, max_retries=3):
        """Attempt direct HTTP download using requests session"""
        headers = {
            'Accept': 'application/pdf,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8',
            'Accept-Language': 'en-US,en;q=0.9',
            'Upgrade-Insecure-Requests': '1',
        }
        if referer:
            headers['Referer'] = referer

        last_status = None
        for attempt in range(max_retries):
            try:
                response = self.session.get(url, timeout=30, stream=True, headers=headers, allow_redirects=True)
                last_status = response.status_code
                if response.status_code == 200 and self._looks_like_pdf_headers(response):
                    with open(filepath, 'wb') as f:
                        for chunk in response.iter_content(chunk_size=8192):
                            if chunk:
                                f.write(chunk)
                    return True, last_status

                # AWS WAF often returns 202 for challenge; also block on 403/429
                if response.status_code in (202, 403, 429) or not self._looks_like_pdf_headers(response):
                    logger.warning(f"Direct download attempt {attempt + 1} returned HTTP {response.status_code} or non-PDF headers for {url}")
                    time.sleep(5)
                    continue
            except Exception as e:
                logger.error(f"Direct download attempt {attempt + 1} failed: {e}")
                time.sleep(2)

        return False, last_status

    def _download_pdf_via_browser(self, driver, url, target_path, timeout=120):
        """Use Selenium-driven Chrome to download the PDF to default dir and then move it"""
        download_dir = Path(self.output_dir)
        before = {p.name for p in download_dir.glob('*')}

        try:
            driver.get(url)
        except Exception as e:
            logger.error(f"Browser navigation to PDF failed: {e}")
            return False

        # Wait for a new file to appear and .crdownload to finish
        end_time = time.time() + timeout
        newest_file = None
        while time.time() < end_time:
            current_files = list(download_dir.glob('*'))
            new_files = [p for p in current_files if p.name not in before]
            # Prefer PDFs and .crdownload
            crdownloads = [p for p in new_files if p.suffix == '.crdownload']
            pdfs = [p for p in new_files if p.suffix.lower() == '.pdf']

            # If a .pdf exists and no corresponding .crdownload remains, consider complete
            if pdfs and not crdownloads:
                # Choose the most recent PDF
                newest_file = max(pdfs, key=lambda p: p.stat().st_mtime)
                break

            # If only .crdownload exists, keep waiting
            if crdownloads:
                time.sleep(1)
                continue

            # If nothing new yet, wait briefly
            time.sleep(1)

        if not newest_file:
            # As a fallback, check the most recent PDF in directory changed after start
            candidates = [p for p in download_dir.glob('*.pdf') if p.name not in before]
            if candidates:
                newest_file = max(candidates, key=lambda p: p.stat().st_mtime)

        if not newest_file or not newest_file.exists():
            logger.error("Browser download did not produce a PDF file in time")
            return False

        try:
            Path(newest_file).rename(target_path)
            return True
        except Exception as e:
            logger.error(f"Failed to move downloaded file: {e}")
            return False

    def _open_article_and_get_pdf(self, driver, article_url):
        """Navigate to article page, return resolved pdf_url and the link element if present."""
        try:
            driver.get(article_url)
            # Lightweight wait for a "Download PDF" link
            link = WebDriverWait(driver, 10).until(
                EC.presence_of_element_located((By.LINK_TEXT, "Download PDF"))
            )
            pdf_url = link.get_attribute('href')
            if pdf_url and not pdf_url.startswith('http'):
                pdf_url = f"https://www.elibrary.imf.org{pdf_url}"
            return pdf_url, link
        except Exception:
            # Try a partial-text fallback
            try:
                link = WebDriverWait(driver, 5).until(
                    EC.presence_of_element_located((By.XPATH, "//a[contains(., 'Download PDF')]") )
                )
                pdf_url = link.get_attribute('href')
                if pdf_url and not pdf_url.startswith('http'):
                    pdf_url = f"https://www.elibrary.imf.org{pdf_url}"
                return pdf_url, link
            except Exception:
                return None, None

    def _download_pdf_by_click(self, driver, link_element, target_path, timeout=120):
        """Click the Download PDF link in the article page and wait for file to finish downloading."""
        download_dir = Path(self.output_dir)
        before = {p.name for p in download_dir.glob('*')}
        try:
            driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", link_element)
            try:
                link_element.click()
            except Exception:
                driver.execute_script("arguments[0].click();", link_element)
        except Exception as e:
            logger.error(f"Click on Download PDF failed: {e}")
            return False

        end_time = time.time() + timeout
        newest_file = None
        while time.time() < end_time:
            current_files = list(download_dir.glob('*'))
            new_files = [p for p in current_files if p.name not in before]
            crdownloads = [p for p in new_files if p.suffix == '.crdownload']
            pdfs = [p for p in new_files if p.suffix.lower() == '.pdf']
            if pdfs and not crdownloads:
                newest_file = max(pdfs, key=lambda p: p.stat().st_mtime)
                break
            time.sleep(1)

        if not newest_file:
            return False

        try:
            Path(newest_file).rename(target_path)
            return True
        except Exception as e:
            logger.error(f"Failed to move downloaded file after click: {e}")
            return False

    def download_pdf(self, url, filepath, driver=None, referer=None, max_retries=3):
        """Download PDF with cookie-aware direct request and browser fallback"""
        # First, try syncing cookies from driver if available
        if driver is not None:
            self._sync_cookies_from_driver(driver)

        ok, status = self._download_pdf_direct(url, filepath, referer=referer, max_retries=max_retries)
        if ok:
            return True, 'requests', status

        # If direct failed, try browser-based download
        if driver is not None:
            browser_ok = self._download_pdf_via_browser(driver, url, filepath)
            if browser_ok:
                return True, 'browser', status or 200

        return False, 'none', status or -1

    def scrape_reports(self, start_date, end_date):
        """Main scraping function"""
        driver = self.setup_driver()
        all_results = []

        try:
            # Process multiple pages by direct URL navigation with page parameter
            page_num = 1
            while True:
                page_url = self._build_search_url(page_num)
                logger.info(f"Processing page {page_num}: {page_url}")
                driver.get(page_url)

                # Wait for page to load (handles AWS WAF per navigation)
                if not self.wait_for_page_load(driver):
                    logger.error("Failed to load search results page")
                    break

                # Parse current page
                results = self.parse_search_results(driver)

                # Filter by date and detect threshold crossing
                filtered_results = []
                reached_threshold = False
                for result in results:
                    if not result['date']:
                        logger.warning(f"No date for {result['country']}, including it")
                        filtered_results.append(result)
                        continue
                    if start_date <= result['date'] <= end_date:
                        filtered_results.append(result)
                    elif result['date'] < start_date:
                        logger.info(f"Reached reports older than {start_date.date()} on this page; will stop after downloads")
                        reached_threshold = True
                        break

                # Accumulate for final log and download immediately for visibility
                all_results.extend(filtered_results)

                if filtered_results:
                    logger.info(f"Downloading {len(filtered_results)} PDF(s) from page {page_num}")
                for result in tqdm(filtered_results, desc="Downloading PDFs", leave=False):
                    try:
                        date_str = result['date'].strftime('%Y-%m-%d') if result['date'] else 'unknown'
                        filename = f"{result['country_code']}_{date_str}_ArticleIV.pdf"
                        filepath = self.output_dir / filename

                        if filepath.exists():
                            logger.info(f"Skipping {filename} - already exists")
                            result['status'] = 'exists'
                            result['filepath'] = str(filepath)
                            self.download_log.append(result)
                            continue

                        # Visit the article page first to ensure cookies/tokens, and resolve the latest PDF URL
                        article_url = result.get('article_url')
                        link_element = None
                        if article_url:
                            resolved_pdf_url, link_element = self._open_article_and_get_pdf(driver, article_url)
                            if resolved_pdf_url:
                                result['pdf_url'] = resolved_pdf_url
                            # Sync cookies after visiting the article page
                            self._sync_cookies_from_driver(driver)

                        logger.info(f"Downloading {filename}")
                        success, method, http_status = self.download_pdf(
                            result['pdf_url'], filepath, driver=driver, referer=result.get('article_url')
                        )
                        result['download_method'] = method
                        result['http_status'] = http_status
                        if success:
                            result['status'] = 'success'
                            result['filepath'] = str(filepath)
                            logger.info(f"Successfully downloaded {filename} via {method}")
                        else:
                            # As a last resort, click the Download PDF link in-page if we have it
                            clicked_ok = False
                            if link_element is not None:
                                clicked_ok = self._download_pdf_by_click(driver, link_element, filepath)
                            if clicked_ok:
                                result['status'] = 'success'
                                result['download_method'] = 'browser-click'
                                result['filepath'] = str(filepath)
                                logger.info(f"Successfully downloaded {filename} via browser click")
                            else:
                                result['status'] = 'failed'
                                result['filepath'] = ''
                                logger.error(f"Failed to download {filename}; last HTTP status {http_status}")

                        self.download_log.append(result)
                        time.sleep(2)
                    except Exception as e:
                        logger.error(f"Error processing {result.get('title','')} : {e}")
                        result['status'] = 'error'
                        result['filepath'] = ''
                        self.download_log.append(result)

                # If no results on this page, or we've crossed threshold, stop
                if not results or reached_threshold:
                    break

                page_num += 1

                # Safety limit
                if page_num > 100:
                    logger.warning("Reached maximum page limit")
                    break

            logger.info(f"Found {len(all_results)} Article IV reports within date window")

        finally:
            driver.quit()

    def save_log(self):
        """Save download log to CSV"""
        log_file = Path('data') / 'download_log.csv'
        df = pd.DataFrame(self.download_log)
        df.to_csv(log_file, index=False)
        logger.info(f"Download log saved to {log_file}")

def main():
    parser = argparse.ArgumentParser(description='Scrape IMF Article IV Staff Reports')
    parser.add_argument('--start-date', type=str,
                       help='Start date (YYYY-MM-DD). Default: 12 months ago')
    parser.add_argument('--end-date', type=str,
                       help='End date (YYYY-MM-DD). Default: today')
    parser.add_argument('--output-dir', type=str, default='./data/pdfs/',
                       help='Output directory for PDFs')
    parser.add_argument('--headless', action='store_true', default=True,
                       help='Run browser in headless mode')
    parser.add_argument('--months', type=int, default=12,
                       help='Number of months to look back (if no start date given)')

    args = parser.parse_args()

    # Set dates
    if args.end_date:
        end_date = datetime.strptime(args.end_date, '%Y-%m-%d')
    else:
        end_date = datetime.now()

    if args.start_date:
        start_date = datetime.strptime(args.start_date, '%Y-%m-%d')
    else:
        start_date = end_date - timedelta(days=args.months * 30)

    logger.info(f"Scraping Article IV reports from {start_date.date()} to {end_date.date()}")

    # Create logs directory
    Path('logs').mkdir(exist_ok=True)

    # Run scraper
    scraper = IMFArticleIVScraper(output_dir=args.output_dir, headless=args.headless)
    scraper.scrape_reports(start_date, end_date)
    scraper.save_log()

    # Summary
    successful = sum(1 for item in scraper.download_log if item.get('status') == 'success')
    failed = sum(1 for item in scraper.download_log if item.get('status') == 'failed')
    existed = sum(1 for item in scraper.download_log if item.get('status') == 'exists')

    logger.info(f"\nSummary:")
    logger.info(f"  Successfully downloaded: {successful}")
    logger.info(f"  Already existed: {existed}")
    logger.info(f"  Failed: {failed}")

if __name__ == "__main__":
    main()