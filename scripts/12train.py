#!/usr/bin/env python3
# /// script
# requires-python = ">=3.9"
# dependencies = [
#     "requests>=2.31.0",
#     "beautifulsoup4>=4.12.0",
# ]
# ///
"""
12train.com CLI — Search SNCF train tickets from the command line.

Usage:
    python 12train.py stations "Paris"
    python 12train.py search --origin "Paris (toutes gares)" --destination "Lyon (toutes gares)" --date "10/04/2026" --hour 8
    python 12train.py search --origin "Paris (toutes gares)" --destination "Lyon (toutes gares)" --date "10/04/2026" --hour 8 --passenger adult --passenger youth:avantage_jeune --via "Dijon (toutes gares)"
"""

import argparse
import json
import re
import sys
import time
from html import unescape
from urllib.parse import urlencode

import requests
from bs4 import BeautifulSoup

# Timeout for all HTTP requests (seconds)
REQUEST_TIMEOUT = 60

BASE_URL = "https://www.12train.com"
AUTOCOMPLETE_URL = f"{BASE_URL}/forms/form-station-autocomplete.php"
SEARCH_OUTWARD_URL = f"{BASE_URL}/forms/form-sales-journey-planner-outward.php"
SEARCH_INWARD_URL = f"{BASE_URL}/forms/form-sales-journey-planner-inward.php"

# SNCF age group codes (value = max age in group)
AGE_GROUP_CODES = {
    "baby": "3",       # 0-3 ans (Bébé)
    "child": "11",     # 4-11 ans (Enfant)
    "youth": "25",     # 12-25 ans (Jeune)
    "adult": "59",     # 26-59 ans (Adulte)
    "senior": "60",    # 60+ ans (Senior)
}

# SNCF discount card codes
DISCOUNT_CARD_CODES = {
    "avantage_jeune": "PLOI_JEUNE",
    "avantage_adulte": "PLOI_WEEKEND",
    "avantage_senior": "PLOI_SENIOR",
    "avantage_week_end": "PLOI_WEEKEND",
    "liberte": "PLIB",
    "famille_30": "FN30",
    "famille_40": "FN40",
    "famille_50": "FN50",
    "famille_75": "FN75",
    "militaire_1": "MIL1",
    "militaire_2": "MIL2",
}

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/145.0.0.0 Safari/537.36",
    "Accept": "*/*",
    "Accept-Language": "en,fr-FR;q=0.9,fr;q=0.8,en-US;q=0.7",
    "Cache-Control": "no-cache",
    "Pragma": "no-cache",
    "Origin": BASE_URL,
    "Referer": f"{BASE_URL}/",
    "sec-ch-ua": '"Chromium";v="145", "Not:A-Brand";v="99"',
    "sec-ch-ua-mobile": "?0",
    "sec-ch-ua-platform": '"Linux"',
    "sec-fetch-dest": "empty",
    "sec-fetch-mode": "same-origin",
    "sec-fetch-site": "same-origin",
    "Priority": "u=1, i",
}


def create_session():
    """Create a requests session with proper cookies."""
    client = requests.Session()
    client.headers.update(HEADERS)
    # Visit the homepage first to get a PHPSESSID cookie
    try:
        client.get(BASE_URL, headers={"Accept": "text/html"}, timeout=REQUEST_TIMEOUT)
    except Exception:
        pass
    return client


def encode_form_data(data):
    """Encode form data matching curl's exact encoding behavior.

    httpx/urllib percent-encode [ ] in keys, but 12train.com's PHP backend
    requires them raw (e.g. form[origin] not form%5Borigin%5D).
    Parentheses in values must also stay raw to match curl behavior.
    """
    from urllib.parse import quote
    parts = []
    for key, value in data.items():
        # Keep brackets raw in keys, keep parens raw in values
        encoded_key = quote(str(key), safe="[]")
        encoded_value = quote(str(value), safe="()")
        parts.append(f"{encoded_key}={encoded_value}")
    return "&".join(parts)


def search_stations(session, query):
    """Autocomplete station names."""
    body = encode_form_data({"term": query})
    resp = session.post(
        AUTOCOMPLETE_URL,
        content=body,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    resp.raise_for_status()
    try:
        data = resp.json()
    except Exception:
        return []
    if isinstance(data, list):
        return [{"code": s.get("stationCode", ""), "label": s.get("label", "")} for s in data]
    return []


def build_passenger_params(passengers):
    """Build form-urlencoded passenger parameters.

    Each passenger is a dict: {"age_group": "adult", "discount_card": "avantage_jeune"}
    """
    params = {}
    for i, pax in enumerate(passengers):
        prefix = f"journey_planner_form_query_passengers[{i}]"
        age_group = pax.get("age_group", "adult")
        card = pax.get("discount_card", "")

        params[f"{prefix}[rank]"] = str(i + 1)
        params[f"{prefix}[sncf_age_group_code]"] = AGE_GROUP_CODES.get(age_group, "59")
        
        card_code = DISCOUNT_CARD_CODES.get(card, "")
        if card_code:
            params[f"{prefix}[cards][0]"] = card_code
        
        params[f"{prefix}[cardNumber]"] = ""

    return params


def parse_train_results(html_content):
    """Parse the HTML blob from rail_search_results into structured data."""
    if not html_content:
        return []

    soup = BeautifulSoup(html_content, "html.parser")
    results = []

    # Each result row is a div with class 'r-s-r'
    for row in soup.select("div.r-s-r"):
        train = {}

        # Data attributes
        train["departure_time"] = row.get("data-rsrc_departure", "").strip()
        train["arrival_time"] = row.get("data-rsrc_arrival", "").strip()
        train["origin"] = row.get("data-rsrc_origin", "").strip()
        train["destination"] = row.get("data-rsrc_destination", "").strip()
        
        # Booking / Session keys for round trips
        bo_key_el = row.select_one("[data-bo_key], [data-bokey]")
        if bo_key_el:
            train["bo_key"] = bo_key_el.get("data-bo_key", bo_key_el.get("data-bokey", "")).strip()
        else:
            train["bo_key"] = ""

        # Duration and Train type / number
        train["duration"] = ""
        train["trains"] = ""
        
        duration_el = row.select_one(".j-p-result-j-duration, .r-s-r-duration, .rsrc-duration")
        if duration_el:
            text = duration_el.get_text(" ", strip=True)
            # Try to match formats like "Durée: 1h56 en TGV Inoui"
            dur_match = re.search(r"(?:Dur[ée]e?:\s*)?(\d+h\d*)", text, re.I)
            if dur_match:
                train["duration"] = dur_match.group(1)
            else:
                train["duration"] = text
                
            train_match = re.search(r"en\s+(.*)", text, re.I)
            if train_match:
                train["trains"] = train_match.group(1).strip()
            
        # Fallback for separate train type element
        if not train["trains"]:
            train_el = row.select_one(".r-s-r-train-name, .rsrc-train-name, .r-s-r-transporter")
            if train_el:
                train["trains"] = train_el.get_text(" ", strip=True)
            else:
                segments = row.select(".r-s-r-segment-transporter, .rsrc-segment-transporter")
                if segments:
                    train["trains"] = " → ".join(s.get_text(strip=True) for s in segments)

        # Changes / connections
        segments = row.select(".j-p-result-j-segment, .r-s-r-segment")
        if segments:
            train["changes"] = max(0, len(segments) - 1)
        else:
            changes_el = row.select_one(".r-s-r-changes, .rsrc-changes")
            if changes_el:
                changes_text = changes_el.get_text(strip=True)
                if "direct" in changes_text.lower():
                    train["changes"] = 0
                else:
                    match = re.search(r"(\d+)", changes_text)
                    train["changes"] = int(match.group(1)) if match else 0
            else:
                train["changes"] = 0

        # Prices
        # Prices
        prices = []
        price_elements = row.select(
            ".r-s-r-travelclass-price, .rsrc-price, "
            "[class*='price'], [class*='tarif']"
        )
        for price_el in price_elements:
            price_text = price_el.get_text(strip=True)
            # Try to extract the numeric price
            price_match = re.search(r"(\d+[.,]\d{2})", price_text)
            if price_match:
                price_info = {"price": price_match.group(1).replace(",", ".")}
                # Try to find class (1st/2nd)
                parent = price_el.parent
                if parent:
                    class_text = parent.get_text(strip=True)
                    if "1" in class_text and ("ère" in class_text or "re " in class_text or "1st" in class_text):
                        price_info["class"] = "1st"
                    elif "2" in class_text and ("nde" in class_text or "nd " in class_text or "2nd" in class_text):
                        price_info["class"] = "2nd"

                # Extract precise Fare Name and Rules if a bo_key ties this price to a description pane
                bo_parent = price_el.find_parent(attrs={"data-bo_key": True}) or price_el.find_parent(attrs={"data-bokey": True})
                if bo_parent:
                    price_bo_key = bo_parent.get("data-bo_key", bo_parent.get("data-bokey", ""))
                    offer_detail = soup.find(id=price_bo_key)
                    if offer_detail:
                        fare_title = offer_detail.select_one(".o-passenger-fare-title")
                        fare_block = offer_detail.select_one(".o-passenger-fare")
                        
                        if fare_title:
                            title_text = fare_title.get_text(strip=True)
                            price_info["fare_name"] = title_text
                            if fare_block:
                                # Clean string and remove title portion to get just conditions
                                full_text = fare_block.get_text(" ", strip=True)
                                conditions = full_text.replace(title_text, "").strip()
                                if conditions:
                                    price_info["fare_condition"] = conditions
                                    
                prices.append(price_info)

        # Deduplicate prices using descriptive traits too
        unique_prices_map = {}
        for p in prices:
            # We want to match prices of the same amount and class
            key = f"{p.get('price')}_{p.get('class', '')}"
            # If we haven't seen this price/class yet, or if this obj has more detailed info than the one we saved, replace it.
            if key not in unique_prices_map:
                unique_prices_map[key] = p
            else:
                existing = unique_prices_map[key]
                if p.get("fare_name") and not existing.get("fare_name"):
                    unique_prices_map[key] = p
                
        train["prices"] = list(unique_prices_map.values())

        # Only add if we have meaningful data
        if train["departure_time"] or train["origin"]:
            results.append(train)

    # Fallback: try a more generic extraction if structured parsing returned nothing
    if not results:
        results = parse_train_results_fallback(soup)

    return results


def parse_train_results_fallback(soup):
    """Fallback parser for when structured selectors don't match."""
    results = []

    # Look for any time-like patterns and price-like patterns
    text = soup.get_text("\n", strip=True)
    lines = text.split("\n")

    current_train = {}
    for line in lines:
        line = line.strip()
        if not line:
            continue

        # Time patterns (HH:MM or HHhMM)
        time_match = re.findall(r"\b(\d{1,2}[h:]\d{2})\b", line)
        if len(time_match) >= 2 and not current_train.get("departure_time"):
            current_train["departure_time"] = time_match[0].replace("h", ":")
            current_train["arrival_time"] = time_match[1].replace("h", ":")

        # Price patterns
        price_match = re.search(r"(\d+[.,]\d{2})\s*€", line)
        if price_match:
            if "prices" not in current_train:
                current_train["prices"] = []
            current_train["prices"].append({"price": price_match.group(1).replace(",", ".")})

        # Duration patterns
        dur_match = re.search(r"(\d+h\d+|\d+\s*h\s*\d+\s*min)", line)
        if dur_match and not current_train.get("duration"):
            current_train["duration"] = dur_match.group(0)

        # When we have enough data, save and start new
        if current_train.get("departure_time") and current_train.get("prices"):
            current_train.setdefault("origin", "")
            current_train.setdefault("destination", "")
            current_train.setdefault("duration", "")
            current_train.setdefault("trains", "")
            current_train.setdefault("changes", 0)
            results.append(current_train)
            current_train = {}

    return results


def search_trains(session, origin, destination, date, hour,
                  passengers=None, via_station=None,
                  return_date=None, return_hour=None, fetch_return=True,
                  outward_bo_key=None):
    """Search for trains on 12train.com."""
    if passengers is None:
        passengers = [{"age_group": "adult"}]

    # Build passenger params
    pax_params = build_passenger_params(passengers)

    # Simulate human user delays and warm up session by autocompleting stations first
    # This prevents the 12train.com anti-bot from throwing an "Erreur technique" or 504 Timeout
    time.sleep(1.0)
    search_stations(session, origin)
    time.sleep(0.5)
    search_stations(session, destination)
    time.sleep(0.5)
    if via_station:
        search_stations(session, via_station)
        time.sleep(0.5)

    # Build form data for outward journey
    form_data = {}
    form_data.update(pax_params)
    form_data["form[origin]"] = origin
    form_data["form[originCode]"] = ""
    form_data["form[destination]"] = destination
    form_data["form[destinationCode]"] = ""
    form_data["form[departure_date]"] = date
    form_data["form[departure_hour]"] = str(hour).zfill(2)

    if via_station:
        form_data["form[outwardViaStationName]"] = via_station

    if return_date:
        form_data["exchangeJourneyDirection"] = "roundtrip-outward"
        form_data["form[inward_date]"] = return_date
        form_data["form[inward_hour]"] = str(return_hour or 22).zfill(2)
    else:
        form_data["exchangeJourneyDirection"] = "oneway-outward"
        form_data["form[inward_date]"] = ""
        form_data["form[inward_hour]"] = "22"

    result = {"outward": [], "return": []}

    if not outward_bo_key:
        # Outward search
        try:
            resp = session.post(
                SEARCH_OUTWARD_URL,
                data=encode_form_data(form_data),
                headers={"Content-Type": "application/x-www-form-urlencoded"},
                timeout=20.0
            )
            resp.raise_for_status()
        except requests.exceptions.RequestException as e:
            return {"outward": [], "return": [], "error": f"Outward search failed: {e}"}

        try:
            data = resp.json()
            if "errors" in data and data["errors"]:
                result["error"] = "12train API errors: " + ", ".join(
                    e.get("message", "Unknown") for e in data["errors"]
                )
                return result

            html_results = ""
            if isinstance(data, dict):
                if "search_results" in data and isinstance(data["search_results"], dict):
                    sr = data["search_results"]
                    if "rail_search_results" in sr:
                        html_results = sr["rail_search_results"]
                    elif "html" in sr:
                        html_results = sr["html"]
                
                if not html_results:
                    for key in ["rail_search_results", "search_results", "results", "html"]:
                        if key in data:
                            val = data[key]
                            if isinstance(val, str):
                                html_results = val
                                break

                # If still no HTML found, check any string values
                if not html_results:
                    for key, val in data.items():
                        if isinstance(val, str) and "<div" in val:
                            html_results = val
                            break

            result["outward"] = parse_train_results(html_results)
        except Exception:
            # Sometimes the response is plain HTML
            result["outward"] = parse_train_results(resp.text)

    # Return trip search
    if return_date and fetch_return:
        first_bo_key = outward_bo_key
        if not first_bo_key:
            for train in result["outward"]:
                if train.get("bo_key"):
                    first_bo_key = train["bo_key"]
                    break
                    
        inward_data = form_data.copy()
        if first_bo_key:
            inward_data["bo_key"] = first_bo_key
        
        inward_data["exchangeJourneyDirection"] = "roundtrip-inward"

        try:
            resp2 = session.post(
                SEARCH_INWARD_URL,
                data=encode_form_data(inward_data),
                headers={"Content-Type": "application/x-www-form-urlencoded"},
                timeout=20.0
            )
            resp2.raise_for_status()
        except requests.exceptions.RequestException as e:
            result["return_error"] = f"Inward search failed: {e}"
            return result

        try:
            data2 = resp2.json()
            if "errors" in data2 and data2["errors"]:
                result["return_error"] = "API errors: " + ", ".join(
                    e.get("message", "Unknown") for e in data2["errors"]
                )
            else:
                html2 = ""
            if isinstance(data2, dict):
                if "search_results" in data2 and isinstance(data2["search_results"], dict):
                    sr = data2["search_results"]
                    if "rail_search_results" in sr:
                        html2 = sr["rail_search_results"]
                    elif "html" in sr:
                        html2 = sr["html"]

                if not html2:
                    for key in ["rail_search_results", "search_results", "results", "html"]:
                        if key in data2:
                            val = data2[key]
                            if isinstance(val, str):
                                html2 = val
                                break
                if not html2:
                    for key, val in data2.items():
                        if isinstance(val, str) and "<div" in val:
                            html2 = val
                            break
            result["return"] = parse_train_results(html2)
        except Exception:
            result["return"] = parse_train_results(resp2.text)

    return result


def parse_passenger_arg(pax_str):
    """Parse a passenger argument like 'adult' or 'youth:avantage_jeune'."""
    parts = pax_str.split(":", 1)
    age_group = parts[0].strip().lower()
    if age_group not in AGE_GROUP_CODES:
        print(f"Error: Unknown age group '{age_group}'. "
              f"Valid: {', '.join(AGE_GROUP_CODES.keys())}", file=sys.stderr)
        sys.exit(1)

    pax = {"age_group": age_group}
    if len(parts) > 1:
        card = parts[1].strip().lower()
        if card and card not in DISCOUNT_CARD_CODES:
            print(f"Error: Unknown discount card '{card}'. "
                  f"Valid: {', '.join(DISCOUNT_CARD_CODES.keys())}", file=sys.stderr)
            sys.exit(1)
        if card:
            pax["discount_card"] = card

    return pax


def main():
    parser = argparse.ArgumentParser(
        description="12train.com — Search SNCF train tickets",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  %(prog)s stations "Paris"
  %(prog)s search --origin "Paris (toutes gares)" --destination "Lyon (toutes gares)" --date "10/04/2026" --hour 8
  %(prog)s search --origin "Paris (toutes gares)" --destination "Marseille" --date "10/04/2026" --hour 9 --passenger adult --passenger youth:avantage_jeune

Age groups: baby (0-3), child (4-11), youth (12-25), adult (26-59), senior (60+)
Discount cards: avantage_jeune, avantage_adulte, avantage_senior, avantage_week_end, liberte, famille_30, famille_40, famille_50, famille_75, militaire_1, militaire_2
        """,
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    # Stations subcommand
    st_parser = subparsers.add_parser("stations", help="Search/autocomplete station names")
    st_parser.add_argument("query", help="Station name to search for")

    # Search subcommand
    sr_parser = subparsers.add_parser("search", help="Search for train journeys")
    sr_parser.add_argument("--origin", required=True, help="Origin station name")
    sr_parser.add_argument("--destination", required=True, help="Destination station name")
    sr_parser.add_argument("--date", required=True, help="Departure date (DD/MM/YYYY)")
    sr_parser.add_argument("--hour", type=int, required=True, help="Departure hour (0-23)")
    sr_parser.add_argument(
        "--passenger", action="append", dest="passengers",
        help="Passenger as AGE_GROUP or AGE_GROUP:DISCOUNT_CARD (repeatable). Default: 1 adult",
    )
    sr_parser.add_argument("--via", help="Intermediary station name")
    sr_parser.add_argument("--return-date", help="Return date (DD/MM/YYYY) for round trip")
    sr_parser.add_argument("--return-hour", type=int, help="Return departure hour (0-23)")
    sr_parser.add_argument("--skip-return", action="store_true", help="Skip fetching return journey results (but keep return date in search context for aller-retour pricing).")
    sr_parser.add_argument("--outward-bo-key", help="Bo_key representing the selected outward train to fetch matching return trains without fetching outward options.")

    args = parser.parse_args()

    session = create_session()

    if args.command == "stations":
        results = search_stations(session, args.query)
        print(json.dumps(results, ensure_ascii=False, indent=2))

    elif args.command == "search":
        # Parse passengers
        passengers = None
        if args.passengers:
            passengers = [parse_passenger_arg(p) for p in args.passengers]

        results = search_trains(
            session,
            origin=args.origin,
            destination=args.destination,
            date=args.date,
            hour=args.hour,
            passengers=passengers,
            via_station=args.via,
            return_date=args.return_date,
            return_hour=args.return_hour,
            fetch_return=not args.skip_return,
            outward_bo_key=args.outward_bo_key
        )
        print(json.dumps(results, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
