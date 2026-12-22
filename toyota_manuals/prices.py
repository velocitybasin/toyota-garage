"""Part prices from the parts site in Settings (default: Keating Toyota's parts store).

Only when asked (adding a part, or Refresh price).  Toyota's dealer parts stores (autoparts.<dealer>.com) fill
in their search results and the dealer's price with JavaScript, so this asks the same public GraphQL query
those pages use: the product page's own data only has the list price (MSRP).  On any other site: the search
page, then the product page it leads to, reading the price from its product data (JSON-LD or
itemprop="price").  A price is never guessed, and is only taken from the exact part number.
"""

import html
import json
import re
import urllib.parse

import requests

from . import VERSION

# The app says what it is.  If a site turns that away, there is no price: don't dress up as a browser.
UA = "ToyotaGarage/" + VERSION

STORE_QUERY = """query getBRProductCategorySearch($rows: Int, $start: Int, $sort: String!, $efq: String!,
  $search_type: queryInput_BRProductCategorySearch_search_type, $q: String!, $fq: String, $url: String!,
  $ref_url: String!, $_br_uid_2: String!) {
  BRProductCategorySearch(rows: $rows, start: $start, sort: $sort, efq: $efq, search_type: $search_type, q: $q,
    fq: $fq, url: $url, ref_url: $ref_url, _br_uid_2: $_br_uid_2) {
    response { docs { part_number pid title price url substitution_part_numbers
      dealer { discount { price hidden } } } }
  }
}"""
_stores = {}        # site -> the request headers that name its dealer


def norm(num):
    return "".join(ch for ch in (num or "").lower() if ch.isalnum())


def lookup_url(template, num):
    return template.replace("{part}", urllib.parse.quote((num or "").strip()))


def _price_from(page):
    # JSON-LD product data
    for block in re.findall(r'<script[^>]+application/ld\+json[^>]*>(.*?)</script>', page, re.S | re.I):
        try:
            data = json.loads(html.unescape(block.strip()))
        except ValueError:
            continue
        stack = [data]
        while stack:
            d = stack.pop()
            if isinstance(d, list):
                stack.extend(d)
            elif isinstance(d, dict):
                offers = d.get("offers")
                if offers:
                    for o in offers if isinstance(offers, list) else [offers]:
                        if isinstance(o, dict):
                            p = o.get("price") or o.get("lowPrice")
                            if p not in (None, ""):
                                return str(p)
                stack.extend(v for v in d.values() if isinstance(v, (dict, list)))
    m = re.search(r'itemprop=["\']price["\'][^>]*content=["\']([\d.,]+)', page) or \
        re.search(r'content=["\']([\d.,]+)["\'][^>]*itemprop=["\']price', page) or \
        re.search(r'<meta[^>]+property=["\']product:price:amount["\'][^>]+content=["\']([\d.,]+)', page)
    return m.group(1) if m else None


def _title_from(page):
    m = re.search(r'<meta[^>]+property=["\']og:title["\'][^>]+content=["\']([^"\']+)', page) or \
        re.search(r"<title>(.*?)</title>", page, re.S)
    return " ".join(html.unescape(m.group(1)).split())[:200] if m else ""


def _money(price):
    try:
        return "%.2f" % float(str(price).replace(",", ""))
    except ValueError:
        return str(price)


def _store_headers(s, site, timeout):
    """The headers that name the dealer to a Toyota parts store, from the store-config tag every page of it
    has.  None if this isn't one of those sites"""
    if site not in _stores:
        r = s.get(site + "/", timeout=timeout)
        r.raise_for_status()
        m = re.search(r'<meta[^>]+name=["\']store-config["\'][^>]+content="([^"]*)"', r.text)
        found = None
        if m:
            try:
                found = dict(json.loads(html.unescape(m.group(1))).get("headers") or {})
            except (ValueError, TypeError, AttributeError):
                found = None
        code = re.search(r"\d+", (found or {}).get("Magento-Customer-Group", ""))
        _stores[site] = {"Store": found["Store"], "Dealer-Code": code.group(0)} if code and found.get("Store") else None
    return _stores[site]


def _store_price(s, site, headers, num, url, timeout):
    """The dealer's price of a part from a Toyota parts store"""
    r = s.post(site + "/graphql", headers=headers, timeout=timeout, json={"query": STORE_QUERY, "variables": {
        "rows": 10, "start": 0, "sort": "", "efq": "", "search_type": "keyword", "q": num.strip(), "url": url,
        "ref_url": "", "_br_uid_2": ""}})
    r.raise_for_status()
    try:
        docs = r.json()["data"]["BRProductCategorySearch"]["response"]["docs"] or []
    except (ValueError, KeyError, TypeError):
        return {"error": "The parts site's answer couldn't be read.", "url": url}
    n = norm(num)
    doc = next((d for d in docs if n in (norm(d.get("part_number")), norm(d.get("pid")))), None)
    if doc is None:
        new = next((d for d in docs if n in [norm(x) for x in d.get("substitution_part_numbers") or []]), None)
        if new:
            return {"error": "The parts site lists %s in place of %s." % (new.get("part_number"), num), "url": url}
        return {"error": "The parts site doesn't list %s." % num, "url": url}
    page = "%s/products/product/%s" % (site, doc["url"]) if doc.get("url") else url
    offer = (doc.get("dealer") or {}).get("discount") or {}
    price = offer.get("price") if not offer.get("hidden") else None
    price = price or doc.get("price")
    title = " ".join(html.unescape(doc.get("title") or "").split())[:200]
    if not price:
        return {"error": "The parts site didn't show a price for %s." % num, "url": page, "title": title}
    return {"price": _money(price), "url": page, "title": title}


def fetch(num, template, timeout=20):
    """{"price": "84.90", "url": product page, "title": ...} or {"error": ...}"""
    if not norm(num):
        return {"error": "No part number to look up."}
    s = requests.Session()
    s.headers.update({"User-Agent": UA, "Accept-Language": "en-US,en;q=0.9"})
    url = lookup_url(template, num)
    site = "%s://%s" % urllib.parse.urlsplit(url)[:2]
    try:
        headers = _store_headers(s, site, timeout)
        if headers:
            return _store_price(s, site, headers, num, url, timeout)
    except requests.HTTPError as e:
        return {"error": "The parts site turned the request away (error %d)." % e.response.status_code, "url": url}
    except requests.RequestException as e:
        return {"error": "The parts site didn't answer (%s)." % e.__class__.__name__, "url": url}
    return _page_price(s, num, url, timeout)


def _page_price(s, num, url, timeout):
    """The price from a product page, on sites that put it in the page itself"""
    try:
        r = s.get(url, timeout=timeout)
    except requests.RequestException as e:
        return {"error": "The parts site didn't answer (%s)." % e.__class__.__name__}
    page, final = r.text, r.url
    if "/product" not in urllib.parse.urlsplit(final).path or _price_from(page) is None:
        # a search result list: follow the first product link that names this part number
        n = norm(num)
        found = None
        for href in re.findall(r'href=["\']([^"\']*/products?/[^"\']+)["\']', page):
            if n in norm(href):
                found = urllib.parse.urljoin(final, html.unescape(href))
                break
        if found is None:
            return {"error": "No product page for %s on the parts site." % num, "url": final}
        try:
            r = s.get(found, timeout=timeout)
        except requests.RequestException as e:
            return {"error": "The parts site didn't answer (%s)." % e.__class__.__name__, "url": found}
        page, final = r.text, r.url
    price = _price_from(page)
    if price is None:
        return {"error": "The parts site didn't show a price for %s." % num, "url": final}
    return {"price": _money(price), "url": final, "title": _title_from(page)}
