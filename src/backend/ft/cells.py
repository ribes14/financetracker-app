"""Reading the values Notion gives, both from its API and from its exported CSV files."""
import re
from datetime import datetime


def clean_link(text):
    """Remove Notion URLs from text"""
    if not text:
        return text

    text = text.strip().strip('"')

    # Extract text before (https://...)
    match = re.match(r'^(.+?)\s*\(https?://.+\)$', text)
    if match:
        return match.group(1).strip()

    return text


def parse_amount(amount_str):
    """Parse amount string to float"""
    if isinstance(amount_str, (int, float)):
        return float(amount_str)
    if not amount_str:
        return 0.0

    # Remove €, quotes, commas
    cleaned = str(amount_str).replace('€', '').replace('"', '').replace(',', '').strip()

    try:
        return float(cleaned)
    except ValueError:
        print(f"Warning: Could not parse amount: {amount_str}")
        return 0.0


def parse_date(date_str):
    """Parse date string to ISO format"""
    if not date_str:
        return datetime.now().isoformat()

    date_str = date_str.strip().strip('"')

    # Try parsing "Month Day, Year" format
    try:
        dt = datetime.strptime(date_str, "%B %d, %Y")
        return dt.isoformat()
    except ValueError:
        pass

    # If it's an ISO string from Notion (e.g. 2026-06-01T13:53:56), truncate to date
    if "T" in date_str:
        date_str = date_str.split("T")[0]

    # Try other common formats
    for fmt in ["%Y-%m-%d", "%d/%m/%Y", "%m/%d/%Y"]:
        try:
            dt = datetime.strptime(date_str, fmt)
            return dt.isoformat()
        except ValueError:
            continue

    print(f"Warning: Could not parse date: {date_str}")
    return datetime.now().isoformat()
