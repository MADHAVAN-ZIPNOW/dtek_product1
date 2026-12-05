"""Country settings the person picks once: the money symbol, the tax name and usual rate, the date style, the phone code (for WhatsApp links) and the call-recording
guidance. Everything here is a STARTING POINT: the owner can change the tax and currency by hand, and the recording text is general guidance, not legal advice."""
from __future__ import annotations

# code: (name, phone code, currency symbol, tax name, usual tax %, date style, recording group)
_T = {
    "US": ("United States", "1", "$", "Sales tax", 0.0, "MDY", "us"), "CA": ("Canada", "1", "$", "GST/HST", 5.0, "ISO", "ca"),
    "GB": ("United Kingdom", "44", "£", "VAT", 20.0, "DMY", "uk"), "IE": ("Ireland", "353", "€", "VAT", 23.0, "DMY", "eu"),
    "AU": ("Australia", "61", "$", "GST", 10.0, "DMY", "au"), "NZ": ("New Zealand", "64", "$", "GST", 15.0, "DMY", "au"),
    "IN": ("India", "91", "₹", "GST", 5.0, "DMY", "in"), "AE": ("United Arab Emirates", "971", "AED", "VAT", 5.0, "DMY", "other"),
    "SA": ("Saudi Arabia", "966", "SAR", "VAT", 15.0, "DMY", "other"), "SG": ("Singapore", "65", "$", "GST", 9.0, "DMY", "other"),
    "MY": ("Malaysia", "60", "RM", "SST", 6.0, "DMY", "other"), "ZA": ("South Africa", "27", "R", "VAT", 15.0, "ISO", "other"),
    "NG": ("Nigeria", "234", "₦", "VAT", 7.5, "DMY", "other"), "KE": ("Kenya", "254", "KSh", "VAT", 16.0, "DMY", "other"),
    "DE": ("Germany", "49", "€", "VAT", 19.0, "DMY", "eu"), "FR": ("France", "33", "€", "VAT", 20.0, "DMY", "eu"),
    "ES": ("Spain", "34", "€", "VAT", 21.0, "DMY", "eu"), "IT": ("Italy", "39", "€", "VAT", 22.0, "DMY", "eu"),
    "NL": ("Netherlands", "31", "€", "VAT", 21.0, "DMY", "eu"), "BE": ("Belgium", "32", "€", "VAT", 21.0, "DMY", "eu"),
    "PT": ("Portugal", "351", "€", "VAT", 23.0, "DMY", "eu"), "AT": ("Austria", "43", "€", "VAT", 20.0, "DMY", "eu"),
    "SE": ("Sweden", "46", "kr", "VAT", 25.0, "ISO", "eu"), "DK": ("Denmark", "45", "kr", "VAT", 25.0, "DMY", "eu"),
    "FI": ("Finland", "358", "€", "VAT", 25.5, "DMY", "eu"), "PL": ("Poland", "48", "zł", "VAT", 23.0, "DMY", "eu"),
    "GR": ("Greece", "30", "€", "VAT", 24.0, "DMY", "eu"), "NO": ("Norway", "47", "kr", "VAT", 25.0, "DMY", "eu"),
    "CH": ("Switzerland", "41", "CHF", "VAT", 8.1, "DMY", "eu"), "TR": ("Turkey", "90", "₺", "VAT", 20.0, "DMY", "other"),
    "MX": ("Mexico", "52", "$", "IVA", 16.0, "DMY", "other"), "BR": ("Brazil", "55", "R$", "Tax", 0.0, "DMY", "other"),
    "AR": ("Argentina", "54", "$", "IVA", 21.0, "DMY", "other"), "CO": ("Colombia", "57", "$", "IVA", 19.0, "DMY", "other"),
    "CL": ("Chile", "56", "$", "IVA", 19.0, "DMY", "other"), "PH": ("Philippines", "63", "₱", "VAT", 12.0, "MDY", "other"),
    "ID": ("Indonesia", "62", "Rp", "PPN", 11.0, "DMY", "other"), "TH": ("Thailand", "66", "฿", "VAT", 7.0, "DMY", "other"),
    "VN": ("Vietnam", "84", "₫", "VAT", 8.0, "DMY", "other"), "JP": ("Japan", "81", "¥", "Consumption tax", 10.0, "ISO", "other"),
    "KR": ("South Korea", "82", "₩", "VAT", 10.0, "ISO", "other"), "CN": ("China", "86", "¥", "VAT", 6.0, "ISO", "other"),
    "HK": ("Hong Kong", "852", "HK$", "Tax", 0.0, "DMY", "other"), "PK": ("Pakistan", "92", "Rs", "GST", 18.0, "DMY", "other"),
    "BD": ("Bangladesh", "880", "৳", "VAT", 15.0, "DMY", "other"), "LK": ("Sri Lanka", "94", "Rs", "VAT", 18.0, "DMY", "other"),
    "NP": ("Nepal", "977", "Rs", "VAT", 13.0, "DMY", "other"), "EG": ("Egypt", "20", "E£", "VAT", 14.0, "DMY", "other"),
    "QA": ("Qatar", "974", "QAR", "Tax", 0.0, "DMY", "other"), "KW": ("Kuwait", "965", "KWD", "Tax", 0.0, "DMY", "other"),
    "OM": ("Oman", "968", "OMR", "VAT", 5.0, "DMY", "other"), "BH": ("Bahrain", "973", "BHD", "VAT", 10.0, "DMY", "other"),
    "IL": ("Israel", "972", "₪", "VAT", 17.0, "DMY", "other"), "UA": ("Ukraine", "380", "₴", "VAT", 20.0, "DMY", "other"),
    "RO": ("Romania", "40", "lei", "VAT", 19.0, "DMY", "eu"), "CZ": ("Czechia", "420", "Kč", "VAT", 21.0, "DMY", "eu"),
    "HU": ("Hungary", "36", "Ft", "VAT", 27.0, "ISO", "eu"), "GH": ("Ghana", "233", "GH₵", "VAT", 15.0, "DMY", "other"),
    "UG": ("Uganda", "256", "USh", "VAT", 18.0, "DMY", "other"), "TZ": ("Tanzania", "255", "TSh", "VAT", 18.0, "DMY", "other"),
}

# the recording guidance per group (general, not legal advice)
GROUPS = {
    "us": "In the United States the rules depend on the state. Many states (for example California, Florida, Illinois, Washington and Pennsylvania) need EVERYONE on the call to agree to be recorded; others need only one person. Always say at the start that the call is recorded and wait for a yes.",
    "ca": "In Canada you may record a call you take part in, but if you use it for business you must tell people and look after it under privacy law (PIPEDA, or your province's law). Always say at the start that the call is recorded.",
    "uk": "In the UK a business may record calls for lawful reasons but must tell people and look after the recording under UK GDPR. Say at the start that the call is recorded. Do not share a recording of someone without their knowledge.",
    "eu": "In the EU and nearby countries you need a lawful reason and must tell people before you record (GDPR). They can ask you to delete the recording and the notes. Say at the start that the call is recorded.",
    "au": "In Australia and New Zealand the rules differ by state or territory, and in many places everyone on a private call must agree to be recorded. Always say at the start that the call is recorded and wait for a yes.",
    "in": "In India, tell the other person that you record the call. Recording without their knowledge can break their privacy.",
    "other": "Rules differ by country, and some countries forbid secret recording. Always tell people at the start that the call is recorded, and stop if they say no.",
}


def all_countries() -> list[dict]:
    return sorted(({"code": c, "name": v[0], "dial": v[1], "currency": v[2], "tax_label": v[3], "tax_rate": v[4], "date_format": v[5], "group": v[6]} for c, v in _T.items()),
                  key=lambda x: x["name"])


def get(code: str) -> dict | None:
    v = _T.get((code or "").upper())
    return {"code": code.upper(), "name": v[0], "dial": v[1], "currency": v[2], "tax_label": v[3], "tax_rate": v[4], "date_format": v[5], "group": v[6]} if v else None
