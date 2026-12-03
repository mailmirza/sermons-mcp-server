"""Sermons MCP server (FastMCP).

Browse, search and read Friday khutbas from the Islamic Network Sermons API
(https://sermons.islamic.network). Read-only: data is fetched on demand and nothing is stored.
"""
import os
import requests
import io
from datetime import datetime
from pypdf import PdfReader
from fastmcp import FastMCP

BASE_URL = "https://sermons.islamic.network/api"

mcp = FastMCP("Sermons MCP Server")


@mcp.tool
def list_khutbas(year: int, month: int | None = None, khutba_type: str = "friday", source: str = "uae-awqaf") -> list[dict]:
    """List available khutbas (sermons) for a given year, optionally filtered by month.

    Args:
        year: The year to browse (e.g. 2021)
        month: Optional month number (1-12). Omit to get the whole year.
        khutba_type: 'friday' for regular Friday khutbas, 'other' for Eid/rain sermons etc.
        source: The khutba source, currently only 'uae-awqaf' is available.
    """
    if month:
        url = f"{BASE_URL}/{source}/{year}/{month:02d}/{khutba_type}.json"
    else:
        url = f"{BASE_URL}/{source}/{year}/{khutba_type}.json"

    response = requests.get(url, timeout=15)
    response.raise_for_status()
    data = response.json()

    results = []
    for sermon in data.get("sermons", []):
        languages_available = sorted(set(e["language"] for e in sermon["editions"]))
        results.append({
            "title": sermon["title"],
            "date": sermon["date"]["iso8601"][:10],
            "day": sermon["date"]["day"]["name"],
            "languages_available": languages_available,
        })
    return results


@mcp.tool
def get_khutba_text(year: int, month: int, title: str, language: str = "en", khutba_type: str = "friday", source: str = "uae-awqaf") -> dict:
    """Get the full text of a specific khutba by downloading and reading its PDF.

    Args:
        year: The year the khutba was given
        month: The month number (1-12)
        title: The exact or partial title of the khutba (from list_khutbas)
        language: Language code - 'en' (English), 'ar' (Arabic), or 'ur' (Urdu)
        khutba_type: 'friday' or 'other'
        source: The khutba source, currently only 'uae-awqaf'
    """
    list_url = f"{BASE_URL}/{source}/{year}/{month:02d}/{khutba_type}.json"
    response = requests.get(list_url, timeout=15)
    response.raise_for_status()
    data = response.json()

    matched_sermon = None
    for sermon in data.get("sermons", []):
        if title.lower() in sermon["title"].lower():
            matched_sermon = sermon
            break

    if not matched_sermon:
        raise ValueError(f"No khutba found matching title '{title}' for {year}-{month:02d}")

    pdf_url = None
    for edition in matched_sermon["editions"]:
        if edition["language"] == language and edition["format"] == "pdf":
            pdf_url = edition["url"]
            break

    if not pdf_url:
        available = [e["language"] for e in matched_sermon["editions"] if e["format"] == "pdf"]
        raise ValueError(f"No PDF available in language '{language}'. Available PDF languages: {available}")

    pdf_response = requests.get(pdf_url, timeout=20)
    pdf_response.raise_for_status()

    reader = PdfReader(io.BytesIO(pdf_response.content))
    full_text = "\n".join(page.extract_text() or "" for page in reader.pages)

    return {
        "title": matched_sermon["title"],
        "date": matched_sermon["date"]["iso8601"][:10],
        "language": language,
        "text": full_text.strip(),
    }


@mcp.tool
def get_latest_khutba(source: str = "uae-awqaf", language: str = "en") -> dict:
    """Get the full text of the single most recent khutba, so it can be summarized or discussed.

    Args:
        source: The khutba source, currently only 'uae-awqaf'
        language: Language code for the PDF text - 'en', 'ar', or 'ur'
    """
    current_year = datetime.now().year
    current_month = datetime.now().month

    year, month = current_year, current_month
    latest_sermon = None

    while latest_sermon is None and year >= current_year - 1:
        url = f"{BASE_URL}/{source}/{year}/{month:02d}/friday.json"
        try:
            response = requests.get(url, timeout=15)
            if response.status_code == 200:
                sermons = response.json().get("sermons", [])
                if sermons:
                    sermons.sort(key=lambda s: s["date"]["iso8601"], reverse=True)
                    latest_sermon = sermons[0]
        except requests.exceptions.RequestException:
            pass

        if latest_sermon is None:
            month -= 1
            if month == 0:
                month = 12
                year -= 1

    if latest_sermon is None:
        raise RuntimeError("Could not find any recent khutba in the past year.")

    pdf_url = next(
        (e["url"] for e in latest_sermon["editions"] if e["language"] == language and e["format"] == "pdf"),
        None
    )
    if not pdf_url:
        available = [e["language"] for e in latest_sermon["editions"] if e["format"] == "pdf"]
        raise ValueError(f"No PDF available in language '{language}'. Available: {available}")

    pdf_response = requests.get(pdf_url, timeout=20)
    pdf_response.raise_for_status()
    reader = PdfReader(io.BytesIO(pdf_response.content))
    text = "\n".join(page.extract_text() or "" for page in reader.pages)

    return {
        "title": latest_sermon["title"],
        "date": latest_sermon["date"]["iso8601"][:10],
        "language": language,
        "text": text.strip(),
    }


@mcp.tool
def search_khutbas(keyword: str, start_year: int | None = None, end_year: int | None = None, source: str = "uae-awqaf") -> list[dict]:
    """Search khutba titles for a keyword or topic. Searches all available years by default.

    Args:
        keyword: Word or phrase to search for in khutba titles (e.g. 'Ramadan', 'patience', 'Dhul Hijjah')
        start_year: Optional first year to search. Omit to search from the earliest available year (2015).
        end_year: Optional last year to search. Omit to search through the current year.
        source: The khutba source, currently only 'uae-awqaf'
    """
    if start_year is None:
        start_year = 2015
    if end_year is None:
        end_year = datetime.now().year

    matches = []
    for year in range(start_year, end_year + 1):
        url = f"{BASE_URL}/{source}/{year}.json"
        try:
            response = requests.get(url, timeout=15)
            if response.status_code != 200:
                continue
            # The yearly endpoint returns a list of per-month batches: [{"sermons": [...]}, ...]
            # whereas the monthly endpoint returns {"sermons": [...]}. Handle both shapes.
            payload = response.json()
            sermons = []
            if isinstance(payload, dict):
                sermons = payload.get("sermons", [])
            elif isinstance(payload, list):
                for item in payload:
                    if isinstance(item, dict):
                        sermons.extend(item.get("sermons", []))
        except requests.exceptions.RequestException:
            continue

        if not isinstance(sermons, list):
            continue

        for sermon in sermons:
            if not isinstance(sermon, dict) or "title" not in sermon:
                continue
            if keyword.lower() in sermon["title"].lower():
                editions = sermon.get("editions", [])
                languages_available = sorted(set(
                    e["language"] for e in editions if isinstance(e, dict) and "language" in e
                ))
                matches.append({
                    "title": sermon["title"],
                    "date": sermon.get("date", {}).get("iso8601", "unknown")[:10],
                    "languages_available": languages_available,
                })

    return matches


if __name__ == "__main__":
    # Default is stdio: the MCP client launches this script itself (safest for local use).
    # Set MCP_TRANSPORT=http to serve over the network, e.g. behind Caddy or nginx on a VPS.
    if os.getenv("MCP_TRANSPORT", "stdio") == "http":
        mcp.run(
            transport="http",
            host=os.getenv("MCP_HOST", "127.0.0.1"),
            port=int(os.getenv("MCP_PORT", "8002")),
        )
    else:
        mcp.run()
