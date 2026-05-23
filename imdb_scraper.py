from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.chrome.service import Service
from webdriver_manager.chrome import ChromeDriverManager
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from concurrent.futures import ThreadPoolExecutor, as_completed
from queue import Queue
import pandas as pd
import time

WORKERS = 5  # Number of persistent browsers

# ── Create a pool of reusable drivers ───────────────────────────────────────
def create_driver():
    options = webdriver.ChromeOptions()
    options.add_argument("--headless=new")
    options.add_argument("--no-sandbox")
    options.add_argument("--disable-dev-shm-usage")
    options.add_argument("--window-size=1920,1080")
    options.add_argument("--disable-blink-features=AutomationFlag")
    options.add_argument(
        "user-agent=Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    )
    driver = webdriver.Chrome(
        service=Service(ChromeDriverManager().install()),
        options=options
    )
    driver.execute_script(
        "Object.defineProperty(navigator, 'webdriver', {get: () => undefined})"
    )
    return driver

# ── Step 1: Scrape Top 250 List ──────────────────────────────────────────────
print("Scraping Top 250 list...")
main_driver = create_driver()
wait = WebDriverWait(main_driver, 30)

main_driver.get("https://www.imdb.com/chart/top/")
wait.until(
    EC.presence_of_all_elements_located(
        (By.CSS_SELECTOR, "li.ipc-metadata-list-summary-item")
    )
)
time.sleep(5)

rows = main_driver.find_elements(By.CSS_SELECTOR, "li.ipc-metadata-list-summary-item")
print(f"Movies found: {len(rows)}")

movies = []
for row in rows:
    try:
        title = row.find_element(By.TAG_NAME, "h3").text
        metadata_items = row.find_elements(
            By.CSS_SELECTOR, "div.cli-title-metadata li.ipc-inline-list__item"
        )
        year        = metadata_items[0].text if len(metadata_items) > 0 else "N/A"
        duration    = metadata_items[1].text if len(metadata_items) > 1 else "N/A"
        certificate = metadata_items[2].text if len(metadata_items) > 2 else "N/A"
        imdb_rating = row.find_element(By.CSS_SELECTOR, "span.ipc-rating-star--rating").text
        movie_url   = row.find_element(By.CSS_SELECTOR, "a.ipc-title-link-wrapper").get_attribute("href")

        movies.append({
            "Title": title, "Year": year, "Duration": duration,
            "Certificate": certificate, "IMDB_Rating": imdb_rating, "URL": movie_url,
        })
    except Exception as e:
        print("Skipped:", e)

main_driver.quit()

# ── Step 2: Build persistent driver pool ────────────────────────────────────
print(f"\nStarting {WORKERS} persistent browsers...")
driver_pool = Queue()
for _ in range(WORKERS):
    driver_pool.put(create_driver())  # All browsers start ONCE and stay alive

# ── Step 3: Scrape detail pages — borrow/return driver from pool ─────────────
def scrape_movie_details(movie):
    driver = driver_pool.get()  # Borrow a browser from pool
    wait   = WebDriverWait(driver, 15)

    try:
        driver.get(movie["URL"])
        wait.until(
            EC.presence_of_element_located(
                (By.CSS_SELECTOR, "section.ipc-page-section")
            )
        )

        # ── Genre ──────────────────────────────────────────────────────────
        try:
            genre_elements = driver.find_elements(
                By.XPATH,
                "//div[contains(@class,'ipc-chip-list')]//span[contains(@class,'ipc-chip__text')]"
            )
            genres = ", ".join([g.text for g in genre_elements if g.text.strip()]) or "N/A"
        except:
            genres = "N/A"

        # ── Director ───────────────────────────────────────────────────────
        try:
            director_section = driver.find_element(
                By.XPATH, "//li[@data-testid='title-pc-principal-credit'][1]"
            )
            director = director_section.find_element(By.CSS_SELECTOR, "a").text
        except:
            director = "N/A"

        # ── Top Cast ───────────────────────────────────────────────────────
        try:
            cast_elements = driver.find_elements(
                By.CSS_SELECTOR, "a[data-testid='title-cast-item__actor']"
            )
            cast = ", ".join([c.text for c in cast_elements[:5] if c.text.strip()]) or "N/A"
        except:
            cast = "N/A"

        movie.update({"Genre": genres, "Director": director, "Cast": cast})

    except Exception as e:
        print(f"Failed: {movie['Title']} — {e}")
        movie.update({"Genre": "N/A", "Director": "N/A", "Cast": "N/A"})

    finally:
        driver_pool.put(driver)  # ✅ Return browser to pool (not destroyed)

    return movie


# ── Run parallel scraping ────────────────────────────────────────────────────
print(f"Scraping {len(movies)} movie detail pages...\n")
results   = [None] * len(movies)
completed = 0

with ThreadPoolExecutor(max_workers=WORKERS) as executor:
    future_to_index = {
        executor.submit(scrape_movie_details, movie): i
        for i, movie in enumerate(movies)
    }
    for future in as_completed(future_to_index):
        i          = future_to_index[future]
        results[i] = future.result()
        completed += 1
        print(f"[{completed}/{len(movies)}] {results[i]['Title']}")

# ── Shut down all browsers ───────────────────────────────────────────────────
print("\nClosing browsers...")
while not driver_pool.empty():
    driver_pool.get().quit()

# ── Export ───────────────────────────────────────────────────────────────────
df = pd.DataFrame(results)
df.to_csv("imdb_top_250.csv", index=False)
print("\n", df[["Title", "Year", "Genre", "Director", "Cast"]].head(10))
print("\nScraping completed!")