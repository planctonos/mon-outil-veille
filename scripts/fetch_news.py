import os
import json
import time
from datetime import datetime, timezone, timedelta
import feedparser
from google import genai

# 1. Configuration des sources par thème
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

# Mots-clés à exclure automatiquement (anti-bruit)
BLACKLIST = ["price prediction", "prédiction de prix", "x100", "sponsored", "sponsorisé"]

def is_recent(entry, hours=36):
    """Vérifie si l'article a été publié dans les dernières X heures."""
    published = entry.get("published_parsed") or entry.get("updated_parsed")
    if not published:
        return True  # Conserve par défaut si pas de date
    pub_dt = datetime.fromtimestamp(time.mktime(published), tz=timezone.utc)
    return (datetime.now(timezone.utc) - pub_dt) <= timedelta(hours=hours)

def fetch_category_articles(feeds):
    articles = []
    seen_titles = set()
    for feed_info in feeds:
        try:
            parsed = feedparser.parse(feed_info["url"])
            for entry in parsed.entries[:15]:
                title = entry.get("title", "").strip()
                link = entry.get("link", "").strip()
                summary = entry.get("summary", entry.get("description", ""))[:300]

                if not title or title.lower() in seen_titles:
                    continue
                if any(bad_word in title.lower() for bad_word in BLACKLIST):
                    continue
                if not is_recent(entry, hours=36):
                    continue

                seen_titles.add(title.lower())
                published_str = entry.get("published", entry.get("updated", ""))
                articles.append({
                    "source": feed_info["name"],
                    "title": title,
                    "link": link,
                    "snippet": summary,
                    "date": published_str
                })
        except Exception as e:
            print(f"Erreur sur {feed_info['name']}: {e}")
    return articles[:20]  # Limite aux 20 plus pertinents par thème

def generate_ai_summary(client, category, articles):
    if not articles:
        return "Aucune actualité majeure détectée sur les dernières 36 heures."
    
    articles_text = "\n".join([f"- [{a['source']}] {a['title']}" for a in articles])
    prompt = (
        f"Tu es un analyste de veille concis et objectif. Voici les titres récents pour la rubrique '{category}' :\n"
        f"{articles_text}\n\n"
        "Rédige en français une synthèse claire en 3 à 4 points clés maximum (puces courtes) "
        "qui résume l'essentiel à retenir aujourd'hui. Va droit au but, sans formule d'introduction."
    )
    try:
        response = client.models.generate_content(
            model="gemini-3.5-flash-lite",
            contents=prompt
        )
        return response.text.strip()
    except Exception as e:
        return f"Synthèse IA indisponible ({e})."

def main():
    api_key = os.environ.get("GEMINI_API_KEY")
    client = genai.Client(api_key=api_key) if api_key else None

    output = {
        "updated_at": datetime.now(timezone.utc).strftime("%d/%m/%Y à %H:%M UTC"),
        "categories": {}
    }

    for category, feeds in SOURCES.items():
        print(f"Collecte : {category}...")
        articles = fetch_category_articles(feeds)
        ai_summary = generate_ai_summary(client, category, articles) if client else "Clé API manquante."
        output["categories"][category] = {
            "summary": ai_summary,
            "articles": articles
        }

    with open("news.json", "w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=2)
    print("Fichier news.json mis à jour avec succès.")

if __name__ == "__main__":
    main()
