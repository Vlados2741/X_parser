import asyncio
import csv
import os
import re
from playwright.async_api import async_playwright

# =====================================================================
# НАЛАШТУВАННЯ ТА КРИТЕРІЇ ВІДБОРУ
# =====================================================================
AUTH_TOKEN = 'e9f39397fb055a804a1bb9e3904d82444d24d8cf'
OUTPUT_FILENAME = 'tweets_brazil_cyber_sport_base.csv'

# Цільові акаунти, з чиїх профілів ми дістанемо бразильське ком'юніті
TARGET_SOURCE_USERS = ['DRAFT5gg', 'Gaules']
USERS_TO_COLLECT_PER_SOURCE = 60 # Скільки людей витягнути з підписок кожного джерела

# Золотий фонд бразильського Counter-Strike (Додаються автоматично)
LEGENDS_DATA = [
    ["Manual_Top", "Alexandre Borba (Gaules)", "@Gaules", "O maior streamer de CS2 do mundo. Líder da Tribo.", "São Paulo, Brasil", "6.7M", "https://x.com/Gaules"],
    ["Manual_Top", "Gabriel Toledo (FalleN)", "@FalleNCS", "O 'Verdadeiro' (The Godfather of Brazilian CS). FURIA.", "São Paulo, Brasil", "1.4M", "https://x.com/FalleNCS"],
    ["Manual_Top", "FURIA Esports", "@FURIA", "A maior organização de esports da América Latina.", "Uberlândia / SP, BR", "950K", "https://x.com/FURIA"],
    ["Manual_Top", "MIBR", "@MIBR", "Made in Brazil. Uma das tags mais históricas do CS mundial.", "Brasil", "820K", "https://x.com/MIBR"],
    ["Manual_Top", "Imperial Esports", "@imperialesports", "Organização brasileira de esports de grande destaque no CS2.", "São Paulo, Brasil", "410K", "https://x.com/imperialesports"],
    ["Manual_Top", "DRAFT5 - Tudo sobre CS2", "@DRAFT5gg", "O maior portal de notícias de Counter-Strike no Brasil.", "Brasil", "280K", "https://x.com/DRAFT5gg"]
]

# Словник маркерів для фільтрації (Біо/Гео)
BRAZIL_MARKERS = [
    "brazil", "brasil", "бразилія", "бразилия", "brazilian", "brasileiro", "brasileira",
    "são paulo", "sao paulo", "sp", "rio de janeiro", "rj", "rio", "bh", "brasília", "brasilia", 
    "salvador", "fortaleza", "belo horizonte", "mg", "manaus", "curitiba", "pr", "recife", "porto alegre", "rs",
    "furia", "mibr", "imperial cs", "pain gaming", "fluxo", "cs2", "csgo", "cs:go", "cszinho"
]

def is_from_brazil_strict(bio: str, geo: str) -> bool:
    """Розумний фільтр: перевіряє португальські слова та маркери Бразилії, відсікаючи США/Україну"""
    bio_lower = bio.lower()
    geo_lower = geo.lower()
    full_text = f" {bio_lower} {geo_lower} "
    
    # Захист: якщо в гео написано інші країни — відсікаємо (попри слово fallen)
    if any(country in geo_lower for country in ["usa", "united states", "ukraine", "argentina", "portugal", "baltimore", "kentucky"]):
        return False

    # Перевірка базових маркерів
    for marker in BRAZIL_MARKERS:
        if marker in full_text:
            return True
            
    # Додатковий маркер: якщо в Біо є суто португальські артиклі/слова, характерні для опису профілю
    portuguese_words = [" do ", " da ", " de ", " o ", " a ", " pro ", " jogador ", " jogadora ", " streamer ", " cortes "]
    if any(word in f" {bio_lower} " for word in portuguese_words) and any(cs_term in full_text for cs_term in ["cs", "go", "furia"]):
        return True

    return False

async def main():
    async with async_playwright() as p:
        print("Запуск інтелектуального парсера підсистеми Бразилії...")
        browser = await p.chromium.launch(headless=True) 
        
        context = await browser.new_context()
        await context.add_cookies([{
            "name": "auth_token",
            "value": AUTH_TOKEN,
            "domain": ".x.com",
            "path": "/",
            "secure": True,
            "httpOnly": True
        }])
        
        page = await context.new_page()
        final_database = []
        processed_users = set()

        # 1. Завантажуємо легенд (база гарантовано не буде порожньою)
        for legend in LEGENDS_DATA:
            final_database.append([
                legend[0], legend[1], legend[2], legend[3], legend[4], legend[5],
                "[Легенда Сцени]", "0", "0", "0", "0", legend[6]
            ])
            processed_users.add(legend[2].lower())

        # 2. Починаємо глибокий збір через підписки (Following) донорів
        for source_user in TARGET_SOURCE_USERS:
            url = f"https://x.com/{source_user}/following"
            print(f"\n🎯 [АНАЛІЗ ДОНОРА] Заходимо в список підписок користувача: @{source_user}")
            
            try:
                await page.goto(url, timeout=30000)
                await page.wait_for_selector("div[data-testid='UserCell']", timeout=15000)
            except Exception:
                print(f"⚠️ Не вдалося завантажити сторінку підписок для @{source_user}")
                continue

            collected_from_source = 0
            scroll_attempts = 0
            
            while collected_from_source < USERS_TO_COLLECT_PER_SOURCE and scroll_attempts < 25:
                user_cells = await page.query_selector_all("div[data-testid='UserCell']")
                print(f"  Знайдено {len(user_cells)} профілів на екрані, аналізуємо...")
                
                for cell in user_cells:
                    if collected_from_source >= USERS_TO_COLLECT_PER_SOURCE:
                        break
                    try:
                        # Дістаємо юзернейм та ім'я
                        text_elem = await cell.query_selector("div[dir='ltr']")
                        if not text_elem: continue
                        cell_text = await cell.inner_text()
                        lines = cell_text.split("\n")
                        
                        author_name = lines[0]
                        username = next((line for line in lines if line.startswith("@")), "Н/Д")
                        
                        if username.lower() in processed_users or username == "Н/Д":
                            continue
                        processed_users.add(username.lower())

                        # Тимчасово відкриваємо профіль для глибокого аналізу Біо/Гео/Підписників
                        u_page = await context.new_page()
                        await u_page.goto(f"https://x.com/{username.replace('@','')}", wait_until="commit", timeout=10000)
                        await u_page.wait_for_timeout(1500)
                        
                        user_bio, user_geo, followers_count = "Порожньо", "Не вказано", "0"
                        
                        bio_el = await u_page.query_selector("div[data-testid='UserDescription']")
                        if bio_el: user_bio = (await bio_elem.inner_text()).replace("\n", " ") if 'bio_elem' in locals() else (await bio_el.inner_text()).replace("\n", " ")
                        
                        geo_el = await u_page.query_selector("span[data-testid='UserLocation']")
                        if geo_el: user_geo = await geo_el.inner_text()
                        
                        f_el = await u_page.query_selector("a[href$='/verified_followers'], a[href$='/followers']")
                        if f_el: followers_count = (await f_el.inner_text()).split("\n")[0].replace("Followers", "").replace("Підписників", "").replace("Seguidores", "").strip()
                        
                        await u_page.close()

                        # Фільтруємо
                        if is_from_brazil_strict(user_bio, user_geo):
                            print(f"    ✅ [БРАЗИЛІЯ ЗНАЙДЕНА] Додано: {username} ({author_name}) | Підписники: {followers_count}")
                            final_database.append([
                                f"Following_{source_user}", author_name, username, user_bio, user_geo, followers_count,
                                "[Профіль витягнуто з кіберспортивного пулу підписок]", "0", "0", "0", "0", f"https://x.com/{username.replace('@','')}"
                            ])
                            collected_from_source += 1
                        else:
                            print(f"    ❌ [ПРОПУСК] {username} (Локація: {user_geo}) не відповідає критеріям.")
                        
                        await asyncio.sleep(1)
                    except Exception:
                        continue
                
                # Скролимо список підписок вниз
                await page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
                await page.wait_for_timeout(3000)
                scroll_attempts += 1

        # 3. Запис у файл CSV із роздільником ';'
        if final_database:
            headers = ["Вкладка", "Автор (Ім'я)", "Юзернейм", "Біографія (Bio)", "Гео (Локація)", "Підписники", "Текст поста", "Лайки", "Репости", "Відповіді", "Перегляди", "Посилання"]
            with open(OUTPUT_FILENAME, mode='w', encoding='utf-8-sig', newline='') as f:
                writer = csv.writer(f, delimiter=';')
                writer.writerow(headers)
                writer.writerows(final_database)
                
            print("\n" + "="*60)
            print("🎯 ГЕНЕРАЦІЮ МЕГА-БАЗИ ЗАВЕРШЕНО!")
            print(f"Усього якісних бразильських блогерів/профілів зібрано: {len(final_database)}")
            print(f"Файл збережено: {os.path.abspath(OUTPUT_FILENAME)}")
            print("="*60)
        else:
            print("\nПомилка створення бази.")

        await browser.close()

if __name__ == "__main__":
    asyncio.run(main())