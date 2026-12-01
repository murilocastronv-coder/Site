"""Achador de Preços — Bayonne.
Site privado (protegido por senha) para achar produtos baratos em sites
confiáveis, fornecedores perto de Bayonne e calcular a margem de revenda.
"""
import json
import os
import secrets
import time
import urllib.parse
import urllib.request
from functools import wraps

from flask import Flask, redirect, render_template, request, session, url_for

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("RENDER") is not None,
    PERMANENT_SESSION_LIFETIME=60 * 60 * 24 * 7,
)

SITE_PASSWORD = os.environ.get("SITE_PASSWORD", "")
PLACES_KEY = os.environ.get("GOOGLE_PLACES_KEY", "")
SERPAPI_KEY = os.environ.get("SERPAPI_KEY", "")

# Centro de Bayonne
LAT, LNG = 43.4929, -1.4748

# ---------- proteção contra força bruta no login ----------
_tentativas = {}


def _bloqueado(ip):
    falhas = [t for t in _tentativas.get(ip, []) if time.time() - t < 900]
    _tentativas[ip] = falhas
    return len(falhas) >= 5


def login_required(f):
    @wraps(f)
    def wrapper(*a, **kw):
        if not session.get("ok"):
            return redirect(url_for("login"))
        return f(*a, **kw)
    return wrapper


@app.route("/login", methods=["GET", "POST"])
def login():
    erro = None
    ip = request.headers.get("X-Forwarded-For", request.remote_addr or "").split(",")[0]
    if request.method == "POST":
        if _bloqueado(ip):
            erro = "Muitas tentativas. Espere 15 minutos."
        elif SITE_PASSWORD and secrets.compare_digest(
            request.form.get("senha", ""), SITE_PASSWORD
        ):
            session.permanent = True
            session["ok"] = True
            _tentativas.pop(ip, None)
            return redirect(url_for("index"))
        else:
            _tentativas.setdefault(ip, []).append(time.time())
            erro = "Senha errada."
    return render_template("login.html", erro=erro)


@app.route("/sair")
def sair():
    session.clear()
    return redirect(url_for("login"))


# ---------- sites confiáveis ----------
def q(s):
    return urllib.parse.quote_plus(s)


CATEGORIAS = {
    "eletronicos": "Eletrônicos",
    "perfumes": "Perfumes / cosméticos",
    "roupas": "Roupas / tênis",
    "outros": "Outros",
}


def links_compra(produto, cat):
    p = q(produto)
    comuns = [
        ("idealo.fr", "Comparador de preços (mostra a loja mais barata)", f"https://www.idealo.fr/prechcat.html?q={p}"),
        ("Google Shopping", "Compara várias lojas da França", f"https://www.google.fr/search?tbm=shop&q={p}"),
        ("Amazon.fr", "Ordene por 'Prix croissant'", f"https://www.amazon.fr/s?k={p}&s=price-asc-rank"),
        ("Cdiscount", "Muitas promoções", f"https://www.cdiscount.com/search/10/{urllib.parse.quote(produto)}.html"),
        ("Rakuten", "Novos e usados, vendedores avaliados", f"https://fr.shopping.rakuten.com/search/{urllib.parse.quote(produto)}"),
        ("eBay.fr", "Lotes e leilões", f"https://www.ebay.fr/sch/i.html?_nkw={p}&_sop=15"),
    ]
    extras = {
        "eletronicos": [
            ("Back Market", "Recondicionados com garantia", f"https://www.backmarket.fr/fr-fr/search?q={p}"),
            ("Fnac", "Ofertas e 'Seconde vie'", f"https://www.fnac.com/SearchResult/ResultList.aspx?Search={p}"),
            ("Darty", "Promoções de eletrônicos", f"https://www.darty.com/nav/recherche?text={p}"),
        ],
        "perfumes": [
            ("Notino", "Perfumes originais baratos", f"https://www.notino.fr/search.asp?exps={p}"),
            ("Sephora", "Promoções", f"https://www.sephora.fr/recherche?q={p}"),
            ("Origines Parfums", "Perfumes com desconto", f"https://www.origines-parfums.com/recherche?controller=search&s={p}"),
        ],
        "roupas": [
            ("Zalando", "Ordenar por preço", f"https://www.zalando.fr/catalogue/?q={p}&order=price&dir=asc"),
            ("Veepee", "Vendas relâmpago de marcas", "https://www.veepee.fr/"),
            ("Courir", "Tênis em promoção", f"https://www.courir.com/fr/search?q={p}"),
        ],
    }
    atacado = [
        ("Ankorstore", "Atacado para revendedores na Europa (precisa SIRET)", f"https://www.ankorstore.com/search?q={p}"),
        ("Alibaba", "Fábrica / grande quantidade (demora, cuidado com falsificação)", f"https://www.alibaba.com/trade/search?SearchText={p}"),
        ("Cdiscount Lots", "Lotes e déstockage", f"https://www.cdiscount.com/search/10/{urllib.parse.quote('lot ' + produto)}.html"),
    ]
    revenda = [
        ("Leboncoin (Bayonne)", "Por quanto as pessoas vendem aí", f"https://www.leboncoin.fr/recherche?text={p}&locations=Bayonne_64100__43.4929_-1.4748_10000"),
        ("Vinted", "Preço de revenda de roupas/perfumes", f"https://www.vinted.fr/catalog?search_text={p}"),
        ("eBay vendidos", "Preço que realmente vendeu", f"https://www.ebay.fr/sch/i.html?_nkw={p}&LH_Sold=1&LH_Complete=1"),
    ]
    return comuns + extras.get(cat, []), atacado, revenda


# ---------- APIs ----------
def _get_json(url, data=None, headers=None):
    req = urllib.request.Request(url, data=data, headers=headers or {})
    with urllib.request.urlopen(req, timeout=15) as r:
        return json.loads(r.read().decode())


FORNECEDOR_BUSCA = {
    "eletronicos": ["grossiste électronique", "magasin téléphonie accessoires", "déstockage électronique"],
    "perfumes": ["grossiste parfum", "parfumerie discount", "déstockage cosmétiques"],
    "roupas": ["grossiste vêtements", "magasin déstockage vêtements", "outlet chaussures"],
    "outros": ["grossiste", "déstockage", "solderie"],
}


def fornecedores(produto, cat):
    if not PLACES_KEY:
        return None, "Adicione GOOGLE_PLACES_KEY no Render para ver fornecedores perto de Bayonne."
    consultas = [f"{t} Bayonne" for t in FORNECEDOR_BUSCA.get(cat, FORNECEDOR_BUSCA["outros"])]
    if produto:
        consultas.insert(0, f"{produto} pas cher Bayonne")
    vistos, res = set(), []
    for c in consultas:
        try:
            body = json.dumps({
                "textQuery": c,
                "languageCode": "fr",
                "maxResultCount": 8,
                "locationBias": {"circle": {"center": {"latitude": LAT, "longitude": LNG}, "radius": 30000.0}},
            }).encode()
            data = _get_json(
                "https://places.googleapis.com/v1/places:searchText",
                data=body,
                headers={
                    "Content-Type": "application/json",
                    "X-Goog-Api-Key": PLACES_KEY,
                    "X-Goog-FieldMask": "places.id,places.displayName,places.formattedAddress,places.rating,places.userRatingCount,places.googleMapsUri,places.websiteUri,places.nationalPhoneNumber,places.businessStatus",
                },
            )
        except Exception as e:  # noqa: BLE001
            return res, f"Erro no Google Places: {e}"
        for pl in data.get("places", []):
            if pl["id"] in vistos or pl.get("businessStatus") == "CLOSED_PERMANENTLY":
                continue
            vistos.add(pl["id"])
            res.append({
                "nome": pl.get("displayName", {}).get("text", "?"),
                "endereco": pl.get("formattedAddress", ""),
                "nota": pl.get("rating"),
                "avaliacoes": pl.get("userRatingCount", 0),
                "mapa": pl.get("googleMapsUri"),
                "site": pl.get("websiteUri"),
                "tel": pl.get("nationalPhoneNumber"),
                "busca": c,
            })
    res.sort(key=lambda x: (-(x["nota"] or 0) * min(x["avaliacoes"], 50)))
    return res, None


def precos_online(produto):
    """Opcional: preços reais via SerpAPI (Google Shopping França)."""
    if not SERPAPI_KEY or not produto:
        return None
    try:
        url = "https://serpapi.com/search.json?" + urllib.parse.urlencode({
            "engine": "google_shopping", "q": produto, "gl": "fr", "hl": "fr",
            "location": "Bayonne, Nouvelle-Aquitaine, France", "api_key": SERPAPI_KEY,
        })
        data = _get_json(url)
    except Exception:  # noqa: BLE001
        return None
    itens = []
    for r in data.get("shopping_results", []):
        if r.get("extracted_price") is None:
            continue
        itens.append({
            "titulo": r.get("title"), "preco": r["extracted_price"],
            "loja": r.get("source"), "link": r.get("product_link") or r.get("link"),
            "nota": r.get("rating"),
        })
    itens.sort(key=lambda x: x["preco"])
    return itens[:20]


IDEIAS = [
    ("AirPods Pro 2", "eletronicos"), ("JBL Flip 6", "eletronicos"),
    ("chargeur iPhone 20W", "eletronicos"), ("Apple Watch SE", "eletronicos"),
    ("Sauvage Dior", "perfumes"), ("Bleu de Chanel", "perfumes"),
    ("Nike Air Force 1", "roupas"), ("Nike Tech Fleece", "roupas"),
    ("Ralph Lauren polo", "roupas"), ("PS5 manette", "eletronicos"),
]


@app.route("/")
@login_required
def index():
    produto = request.args.get("produto", "").strip()[:100]
    cat = request.args.get("cat", "outros")
    if cat not in CATEGORIAS:
        cat = "outros"
    ctx = dict(produto=produto, cat=cat, categorias=CATEGORIAS, ideias=IDEIAS,
               tem_places=bool(PLACES_KEY), tem_serp=bool(SERPAPI_KEY))
    if len(produto) >= 2:
        compra, atacado, revenda = links_compra(produto or "", cat)
        forn, erro = fornecedores(produto, cat)
        ctx.update(compra=compra, atacado=atacado, revenda=revenda,
                   fornecedores=forn, erro_forn=erro, precos=precos_online(produto))
    return render_template("index.html", **ctx)


import scanner  # noqa: E402


@app.route("/radar")
@login_required
def radar():
    return render_template("radar.html", fontes=scanner.fontes_disponiveis(),
                           lista="\n".join(scanner.PRODUTOS_PADRAO))


@app.route("/radar/ligar", methods=["POST"])
@login_required
def radar_ligar():
    if not scanner.fontes_disponiveis():
        return {"ok": False, "erro": "Falta a chave do eBay ou da SerpAPI no Render."}, 400
    texto = (request.get_json(silent=True) or {}).get("produtos", "")
    produtos = [l.strip()[:80] for l in texto.splitlines() if len(l.strip()) >= 2][:40]
    if not produtos:
        produtos = scanner.PRODUTOS_PADRAO
    return {"ok": scanner.iniciar(produtos)}


@app.route("/radar/parar", methods=["POST"])
@login_required
def radar_parar():
    scanner.parar()
    return {"ok": True}


@app.route("/radar/status")
@login_required
def radar_status():
    e = dict(scanner.estado)
    return e


@app.after_request
def seguranca(resp):
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["X-Robots-Tag"] = "noindex, nofollow"
    resp.headers["Referrer-Policy"] = "no-referrer"
    return resp


if __name__ == "__main__":
    app.run(debug=True, port=5000)
