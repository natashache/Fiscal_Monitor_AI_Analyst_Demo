"""
Script to download ChromeDriver manually for Chrome version 140
"""

import os
import zipfile
import requests
from pathlib import Path

def download_chromedriver():
    # Chrome version 140 requires ChromeDriver 140
    # Direct download URL for Windows 64-bit
    url = "https://storage.googleapis.com/chrome-for-testing-public/140.0.7339.0/win64/chromedriver-win64.zip"

    print("Downloading ChromeDriver version 140...")
    print(f"URL: {url}")

    try:
        # Download the zip file
        response = requests.get(url, stream=True)
        response.raise_for_status()

        zip_path = Path("chromedriver.zip")
        with open(zip_path, 'wb') as f:
            for chunk in response.iter_content(chunk_size=8192):
                f.write(chunk)

        print("Download complete. Extracting...")

        # Extract the zip file
        with zipfile.ZipFile(zip_path, 'r') as zip_ref:
            zip_ref.extractall(".")

        # Move chromedriver.exe to scripts folder
        driver_source = Path("chromedriver-win64/chromedriver.exe")
        driver_dest = Path("scripts/chromedriver.exe")

        if driver_source.exists():
            driver_source.rename(driver_dest)
            print(f"✅ ChromeDriver installed to: {driver_dest.absolute()}")

            # Clean up
            zip_path.unlink()
            Path("chromedriver-win64").rmdir()

            print("\nNext steps:")
            print("1. The ChromeDriver is now in the scripts folder")
            print("2. You can now run: python scripts/scrape_article_iv.py")
        else:
            print("❌ Error: Could not find chromedriver.exe in extracted files")

    except requests.exceptions.RequestException as e:
        print(f"❌ Download failed: {e}")
        print("\nAlternative: Download manually from:")
        print("https://googlechromelabs.github.io/chrome-for-testing/")
        print("Look for version 140.0.7339.208 or closest match")
        print("Download the win64 version and extract chromedriver.exe to the scripts folder")

if __name__ == "__main__":
    download_chromedriver()