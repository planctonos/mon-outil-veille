import os
import re
import html
import json
import time
import asyncio
from datetime import datetime, timezone, timedelta
import requests
import feedparser
from bs4 import BeautifulSoup
from google import genai
from twikit import Client as TwikitClient

# ==========================================
# CONFIGURATION DES SOURCES & QUOTAS
# ==========================================

MAX_PER_FEED = 5          # Maximum d'articles conservés par source RSS
MAX_PER_X_ACCOUNT = 5     # Maximum de posts conservés par compte X
MAX_TOTAL_CATEGORY = 25   # Plafond global par onglet

SOURCES = {
    "Crypto": [
        {"name": "Journal du Coin", "url": "https://journalducoin.com/feed/"},
        {"name": "Cryptoast", "url": "https://cryptoast.fr/feed/"},
        {"name": "CoinDesk", "url": "https://www.coindesk.com/arc/outboundfeeds/rss/"},
        {"name": "The Block", "url": "https://www.theblock.co/rss.xml"}
    ],
    "MultiversX": [
        {"name": "MultiversX Agora", "url": "https://agora.multiversx.com/latest.rss"},
        {"name": "Reddit r/MultiversX", "url": "https://www.reddit.com/r/MultiversX/.rss"},
        {"name": "Medium MultiversX", "url": "https://medium.com/feed/@MultiversX"},
        {"name": "GitHub Releases", "url": "https://github.com/multiversx/mx-chain-go/releases.atom"}
    ],
    "France": [
        {"name": "Le Monde", "url": "https://www.lemonde.fr/rss/une.xml"},
        {"name": "Franceinfo", "url": "https://www.francetvinfo.fr/titres.rss"},
        {"name": "Les Échos", "url": "https://services.lesechos.fr/rss/les-echos-a-la-une.xml"}
    ],
    "International": [
        {"name": "Courrier International", "url": "https://www.courrierinternational.com/feed/all/rss.xml"},
        {"name": "France 24", "url": "https://www.france24.com/fr/rss"},
        {"name": "BBC News World", "url": "https://feeds.bbci.co.uk/news/world/rss.xml"}
    ]
}

# Comptes X ciblés par rubrique
X_ACCOUNTS = {
    "MultiversX": ["MultiversX", "beniaminmincu", "BitcoinCouteau"]
}

# Mots-clés ignorés automatiquement
BLACKLIST = ["price prediction", "prédiction de prix", "x100", "sponsored", "sponsorisé"]

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Accept-Language": "fr-FR,fr;q=0.9,en;q=0.8"
}

# ==========================================
# UTILITAIRES DE NETTOYAGE ET FILTRAGE
# ==========================================

def clean_html(raw_text):
    """Supprime les balises HTML et normalise les espaces."""
    if not raw_text:
        return ""
    no_tags = re.sub(r"<[^>]+>", " ", raw_text)
    return re.sub(r"\s+", " ", html.unescape(no_tags)).strip()

def is_recent(entry, hours=36):
    """Vérifie si une entrée RSS date de moins de X heures."""
    published = entry.get("published_parsed") or entry.get("updated_parsed")
    if not published:
        return True
    pub_dt = datetime.fromtimestamp(time.mktime(published), tz=timezone.utc)
    return (datetime.now(timezone.utc) - pub_dt) <= timedelta(hours=hours)

def is_tweet_recent(created_at_str, hours=48):
    """Vérifie la fraîcheur d'un tweet (format Twitter : 'Wed Oct 10 20:19:24 +0000 2026')."""
    if not created_at_str:
        return True
    try:
        dt = datetime.strptime(created_at_str, "%a %b %d %H:%M:%S %z %Y")
        return (datetime.now(timezone.utc) - dt) <= timedelta(hours=hours)
    except Exception:
        return True

# ==========================================
# COLLECTE X (TWIKIT + SECOURS RECHERCHE)
# ==========================================

async def fetch_x_via_twikit(usernames):
    """Récupère les posts via Twikit avec un plafond par compte."""
    auth_token = os.environ.get("X_AUTH_TOKEN")
    ct0 = os.environ.get("X_CT0")
    if not auth_token or not ct0:
        print("Secrets X_AUTH_TOKEN / X_CT0 absents : passage en mode secours.")
        return []

    client = TwikitClient("fr-FR")
    client.set_cookies({"auth_token": auth_token, "ct0": ct0})
    posts = []

    for username in usernames:
        account_count = 0
        try:
            user = await client.get_user_by_screen_name(username)
            tweets = await user.get_tweets("Tweets", count=10)
            for tweet in tweets:
                if account_count >= MAX_PER_X_ACCOUNT:
                    break
                if getattr(tweet, "retweeted_tweet", None):
                    continue
                if not is_tweet_recent(getattr(tweet, "created_at", ""), hours=48):
                    continue

                clean_text = re.sub(r"\s+", " ", tweet.text).strip()
                posts.append({
                    "source": f"X @{username}",
                    "title": clean_text[:220] + ("..." if len(clean_text) > 220 else ""),
                    "link": f"https://x.com/{username}/status/{tweet.id}",
                    "snippet": clean_text[:300],
                    "date": getattr(tweet, "created_at", "")
                })
                account_count += 1

            print(f"OK via Twikit pour @{username} ({account_count} posts retenus)")
            await asyncio.sleep(3)
        except Exception as e:
            print(f"Erreur Twikit sur @{username} : {e}")

    return posts

def fetch_x_fallback_search(usernames):
    """Secours automatique via flux RSS de recherche indexée si Twikit échoue."""
    posts = []
    seen_links = set()

    for username in usernames:
        account_count = 0
        search_urls = [
            f"https://www.bing.com/search?q=site%3Ax.com%2F{username}%2Fstatus&format=rss",
            f"https://news.google.com/rss/search?q=site:x.com/{username}&hl=en-US&gl=US&ceid=US:en"
        ]
        for url in search_urls:
            try:
                res = requests.get(url, headers=HEADERS, timeout=15)
                parsed = feedparser.parse(res.content)
                for entry in parsed.entries:
                    if account_count >= MAX_PER_X_ACCOUNT:
                        break
                    title = clean_html(entry.get("title", ""))
                    title = re.sub(r"\s+(/ X|on X|sur X).*$", "", title).strip()
                    link = entry.get("link", "").strip()
                    if title and link and link not in seen_links:
                        seen_links.add(link)
                        posts.append({
                            "source": f"X @{username} (Index)",
                            "title": title[:220] + ("..." if len(title) > 220 else ""),
                            "link": link,
                            "snippet": clean_html(entry.get("summary", ""))[:300],
                            "date": entry.get("published", "")
                        })
                        account_count += 1
                if account_count > 0:
                    break
            except Exception as e:
                print(f"Erreur secours recherche pour @{username} : {e}")

    return posts

def get_x_posts(usernames):
    """Orchestre la récupération X : Twikit en priorité, recherche indexée en repli."""
    if not usernames:
        return []
    posts = asyncio.run(fetch_x_via_twikit(usernames))
    if not posts:
        print(f"Bascule sur le secours de recherche indexée pour {usernames}...")
        posts = fetch_x_fallback_search(usernames)
    return posts

# ==========================================
# COLLECTE RSS CLASSIQUE (AVEC QUOTA PAR SOURCE)
# ==========================================

def fetch_category_articles(feeds):
    articles = []
    seen_titles = set()

    for feed_info in feeds:
        feed_count = 0
        try:
            res = requests.get(feed_info["url"], headers=HEADERS, timeout=15)
            parsed = feedparser.parse(res.content)
            for entry in parsed.entries[:15]:
                if feed_count >= MAX_PER_FEED:
                    break

                title = clean_html(entry.get("title", ""))
                link = entry.get("link", "").strip()
                summary = clean_html(entry.get("summary", entry.get("description", "")))[:300]

                if not title or title.lower() in seen_titles:
                    continue
                if any(bad_word in title.lower() for bad_word in BLACKLIST):
                    continue
                if not is_recent(entry, hours=36):
                    continue

                seen_titles.add(title.lower())
                articles.append({
                    "source": feed_info["name"],
                    "title": title,
                    "link": link,
                    "snippet": summary,
                    "date": entry.get("published", entry.get("updated", ""))
                })
                feed_count += 1

            print(f"  -> {feed_info['name']} : {feed_count} article(s)")
        except Exception as e:
            print(f"Erreur RSS sur {feed_info['name']} : {e}")

    return articles

# ==========================================
# TRI ÉDITORIAL & SYNTHÈSE IA GEMINI
# ==========================================

def analyze_and_rank_articles(client, category, articles):
    """Trie les articles du plus important au moins important et génère la synthèse via Gemini."""
    if not articles:
        return "Aucune actualité majeure détectée sur les dernières 36 heures.", articles

    if not client:
        return "Clé API Gemini manquante.", articles

    indexed_list = "\n".join([
        f"[{i}] ({a['source']}) {a['title']}"
        for i, a in enumerate(articles)
    ])

    criteria = {
        "MultiversX": "Priorise les annonces techniques majeures (mises à jour protocole, hardforks, gouvernance, partenariats officiels) avant les discussions communautaires mineures.",
        "Crypto": "Priorise l'actualité macroéconomique, la régulation, les failles de sécurité majeures et les mouvements institutionnels avant les faits divers.",
        "France": "Priorise les décisions politiques, économiques et faits de société majeurs avant les faits divers locaux.",
        "International": "Priorise les événements géopolitiques, diplomatiques et économiques mondiaux majeurs."
    }.get(category, "Priorise les informations les plus structurantes et impactantes.")

    prompt = (
        f"Tu es un rédacteur en chef exigeant. Voici {len(articles)} articles/posts récents pour la rubrique '{category}' :\n\n"
        f"{indexed_list}\n\n"
        f"Consigne de tri : {criteria}\n\n"
        "Tâche :\n"
        f"1. Classe TOUS les index de 0 à {len(articles) - 1} du plus important au moins important.\n"
        "2. Rédige en français une synthèse claire en 3 à 4 puces courtes résumant l'essentiel à retenir aujourd'hui (sans formule d'introduction).\n\n"
        "Réponds UNIQUEMENT au format JSON strict suivant :\n"
        '{"ordered_indices": [2, 0, 1], "summary": "- Point 1\\n- Point 2"}'
    )

    try:
        response = client.models.generate_content(
            model="gemini-3.5-flash-lite",
            contents=prompt,
            config={
                "response_mime_type": "application/json"
            }
        )
        result = json.loads(response.text.strip())
        ordered_indices = result.get("ordered_indices", [])
        summary = result.get("summary", "").strip()

        # Reconstruction sécurisée de la liste triée (sans perte ni doublon)
        sorted_articles = []
        seen = set()
        for idx in ordered_indices:
            if isinstance(idx, int) and 0 <= idx < len(articles) and idx not in seen:
                sorted_articles.append(articles[idx])
                seen.add(idx)

        # Complète à la fin avec les éventuels articles omis par l'IA
        for i, article in enumerate(articles):
            if i not in seen:
                sorted_articles.append(article)

        return summary or "Synthèse indisponible.", sorted_articles

    except Exception as e:
        print(f"Erreur tri/synthèse Gemini sur {category} : {e}")
        return f"Synthèse IA indisponible ({e}).", articles

# ==========================================
# POINT D'ENTRÉE PRINCIPAL
# ==========================================

def main():
    api_key = os.environ.get("GEMINI_API_KEY")
    client = genai.Client(api_key=api_key) if api_key else None

    output = {
        "updated_at": datetime.now(timezone.utc).strftime("%d/%m/%Y à %H:%M UTC"),
        "categories": {}
    }

    for category, feeds in SOURCES.items():
        print(f"--- Collecte : {category} ---")
        articles = fetch_category_articles(feeds)

        if category in X_ACCOUNTS:
            x_posts = get_x_posts(X_ACCOUNTS[category])
            articles = x_posts + articles

        articles = articles[:MAX_TOTAL_CATEGORY]
        ai_summary, sorted_articles = analyze_and_rank_articles(client, category, articles)
        
        output["categories"][category] = {
            "summary": ai_summary,
            "articles": sorted_articles
        }

    with open("news.json", "w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=2)
    print("Fichier news.json mis à jour avec succès.")

if __name__ == "__main__":
    main()
