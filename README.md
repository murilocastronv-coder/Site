# Achador de Preços · Bayonne

Site privado (Flask) que ajuda a achar produtos baratos em sites confiáveis,
fornecedores perto de Bayonne (Google Places) e calcular o lucro de revenda.

Variáveis de ambiente no Render:
- `SITE_PASSWORD` — senha de acesso (obrigatória)
- `SECRET_KEY` — chave da sessão
- `GOOGLE_PLACES_KEY` — fornecedores perto de Bayonne
- `SERPAPI_KEY` — opcional, mostra preços reais do Google Shopping
- `EBAY_CLIENT_ID` + `EBAY_CLIENT_SECRET` — Radar de Lucro (eBay Browse API, grátis)
