"""Varredura automática: acha produtos com preço de compra bem abaixo do
preço de mercado na França (bom para revender no Leboncoin / Facebook).

Fontes de preço (precisa de pelo menos uma chave no Render):
- eBay Browse API  (EBAY_CLIENT_ID + EBAY_CLIENT_SECRET)  -> grátis, 5000 chamadas/dia
- SerpAPI Google Shopping (SERPAPI_KEY)                  -> 100 buscas grátis/mês
Leboncoin e Facebook não têm API pública, então o site gera os links de
busca já prontos para você conferir o preço de revenda.
"""
import base64
import json
import os
import statistics
import threading
import time
import urllib.parse
import urllib.request

EBAY_ID = os.environ.get("EBAY_CLIENT_ID", "")
EBAY_SECRET = os.environ.get("EBAY_CLIENT_SECRET", "")
SERPAPI_KEY = os.environ.get("SERPAPI_KEY", "")

PRODUTOS_PADRAO = [
    "AirPods Pro 2", "AirPods 4", "JBL Flip 6", "JBL Charge 5", "Apple Watch SE",
    "Nintendo Switch OLED", "manette PS5 DualSense", "Dyson Airwrap", "GoPro Hero 12",
    "Sauvage Dior 100ml", "Bleu de Chanel 100ml", "Paco Rabanne 1 Million 100ml",
    "Nike Air Force 1", "Nike Dunk Low", "Nike Tech Fleece", "Ralph Lauren polo",
    "The North Face doudoune", "Lego Technic",
]

EXCLUIR = ["coque", "etui", "étui", "housse", "case", "cover", "protection", "film ",
           "verre trempé", "support", "sticker", "skin", "boite vide", "boîte vide",
           "replica", "réplique", "copie", "compatible", "pièce", "piece", "lot de 0",
           "pour pièces", "hs ", "cassé", "defectueux", "défectueux", "vide"]


def fontes_disponiveis():
    f = []
    if EBAY_ID and EBAY_SECRET:
        f.append("eBay")
    if SERPAPI_KEY:
        f.append("Google Shopping")
    return f


def _json(url, data=None, headers=None):
    req = urllib.request.Request(url, data=data, headers=headers or {})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.loads(r.read().decode())


_token = {"v": None, "exp": 0}


def _ebay_token():
    if _token["v"] and time.time() < _token["exp"] - 60:
        return _token["v"]
    cred = base64.b64encode(f"{EBAY_ID}:{EBAY_SECRET}".encode()).decode()
    data = urllib.parse.urlencode({
        "grant_type": "client_credentials",
        "scope": "https://api.ebay.com/oauth/api_scope",
    }).encode()
    r = _json("https://api.ebay.com/identity/v1/oauth2/token", data=data, headers={
        "Authorization": f"Basic {cred}",
        "Content-Type": "application/x-www-form-urlencoded",
    })
    _token["v"], _token["exp"] = r["access_token"], time.time() + int(r.get("expires_in", 7200))
    return _token["v"]


def _ebay(produto):
    params = urllib.parse.urlencode({
        "q": produto, "limit": 100,
        "filter": "buyingOptions:{FIXED_PRICE},itemLocationCountry:FR,deliveryCountry:FR,priceCurrency:EUR",
    })
    r = _json(f"https://api.ebay.com/buy/browse/v1/item_summary/search?{params}", headers={
        "Authorization": f"Bearer {_ebay_token()}",
        "X-EBAY-C-MARKETPLACE-ID": "EBAY_FR",
    })
    out = []
    for it in r.get("itemSummaries", []):
        try:
            preco = float(it["price"]["value"])
        except (KeyError, ValueError):
            continue
        frete = 0.0
        for s in it.get("shippingOptions", []) or []:
            try:
                frete = float(s["shippingCost"]["value"])
                break
            except (KeyError, ValueError):
                pass
        cond = (it.get("condition") or "").lower()
        out.append({
            "titulo": it.get("title", ""), "preco": round(preco + frete, 2),
            "link": it.get("itemWebUrl"), "loja": "eBay",
            "novo": cond.startswith("neuf") or cond == "new",
            "nota": (it.get("seller") or {}).get("feedbackPercentage"),
        })
    return out


def _serp(produto):
    r = _json("https://serpapi.com/search.json?" + urllib.parse.urlencode({
        "engine": "google_shopping", "q": produto, "gl": "fr", "hl": "fr",
        "location": "Bayonne, Nouvelle-Aquitaine, France", "api_key": SERPAPI_KEY,
    }))
    out = []
    for it in r.get("shopping_results", []):
        if it.get("extracted_price") is None:
            continue
        cond = (it.get("second_hand_condition") or "").lower()
        out.append({
            "titulo": it.get("title", ""), "preco": float(it["extracted_price"]),
            "link": it.get("product_link") or it.get("link"), "loja": it.get("source", "?"),
            "novo": not cond, "nota": it.get("rating"),
        })
    return out


def _limpar(produto, itens):
    palavras = [w.lower() for w in produto.split() if len(w) > 2 and not w.isdigit()]
    bons = []
    for it in itens:
        t = it["titulo"].lower()
        if any(x in t for x in EXCLUIR):
            continue
        if not all(w in t for w in palavras):
            continue
        bons.append(it)
    return bons


def analisar(produto):
    itens = []
    erros = []
    if EBAY_ID and EBAY_SECRET:
        try:
            itens += _ebay(produto)
        except Exception as e:  # noqa: BLE001
            erros.append(f"eBay: {e}")
    if SERPAPI_KEY:
        try:
            itens += _serp(produto)
        except Exception as e:  # noqa: BLE001
            erros.append(f"Google: {e}")
    itens = _limpar(produto, itens)
    if len(itens) < 4:
        return {"produto": produto, "ok": False, "motivo": "; ".join(erros) or "poucos anúncios"}
    precos = [i["preco"] for i in itens]
    mercado = statistics.median(precos)
    # tira acessórios/falsos que sobraram: muito abaixo do mercado é suspeito
    candidatos = [i for i in itens if i["preco"] >= mercado * 0.45]
    if not candidatos:
        return {"produto": produto, "ok": False, "motivo": "só anúncios suspeitos"}
    melhor = min(candidatos, key=lambda i: i["preco"])
    venda = round(mercado * 0.9, 2)  # vender 10% abaixo do mercado para sair rápido
    lucro = round(venda - melhor["preco"], 2)
    return {
        "produto": produto, "ok": True, "mercado": round(mercado, 2), "venda": venda,
        "compra": melhor, "lucro": lucro, "pct": round(lucro / melhor["preco"] * 100),
        "anuncios": len(itens),
        "suspeito": melhor["preco"] < mercado * 0.55,
    }


# ---------- estado da varredura (em memória) ----------
estado = {"rodando": False, "feito": 0, "total": 0, "atual": "", "resultados": [],
          "inicio": None, "fim": None, "parar": False}
_lock = threading.Lock()


def _rodar(produtos):
    res = []
    for i, p in enumerate(produtos):
        if estado["parar"]:
            break
        estado.update(atual=p, feito=i)
        try:
            res.append(analisar(p))
        except Exception as e:  # noqa: BLE001
            res.append({"produto": p, "ok": False, "motivo": str(e)})
        estado["resultados"] = sorted(
            res, key=lambda r: r.get("lucro", -9999) if r.get("ok") else -9999, reverse=True)
        time.sleep(0.3)
    estado.update(rodando=False, feito=len(res), atual="", fim=time.time())


def iniciar(produtos):
    with _lock:
        if estado["rodando"]:
            return False
        estado.update(rodando=True, feito=0, total=len(produtos), resultados=[],
                      inicio=time.time(), fim=None, parar=False, atual="")
        threading.Thread(target=_rodar, args=(produtos,), daemon=True).start()
        return True


def parar():
    estado["parar"] = True
