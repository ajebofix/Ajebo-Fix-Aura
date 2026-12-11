"""Conservative offline Mercedes-Benz non-North-American FIN reference.

The six-digit model designation is not a unique vehicle identifier. Do not
interpret the steering-side character as a model year, or infer build dates,
options, ownership or replacement engines from this catalog.
References: Mercedes-Benz Club ACT Technical Model Chassis Engine Guide
(1946–2018), pp. 6, 41–42, 51, 61, 63–64:
https://act.mercedes-benz-clubs.com/wp-content/uploads/sites/105/2019/06/Technical-Model-Chassis-Engine-Guide-1946-2018.pdf
"""
import re

from .base import IntelligenceResult

# Narrow exact model-designation entries; do not extrapolate a missing variant.
_MODELS = {
    "204041": ("C-Class 204", "C 200 Kompressor", "M271.950"),
    "204047": ("C-Class 204", "C 250 CGI", "M271.860"),
    "204048": ("C-Class 204", "C 200 CGI", "M271.820/860"),
    "204054": ("C-Class 204", "C 280 / C 300", "M272.947"),
    "204055": ("C-Class 204", "C 300", "M276.957"),
    "204056": ("C-Class 204", "C 350", "M272.961"),
    "204057": ("C-Class 204", "C 350", "M276.957"),
    "204080": ("C-Class 204", "C 300 4Matic", "M276.957"),
    "204081": ("C-Class 204", "C 280 / C 300 4Matic", "M272.948"),
    "204987": ("GLK-Class 204", "GLK 350 4Matic", "M272.971"),
    "204988": ("GLK-Class 204", "GLK 350 CGI 4Matic", "M276.957"),
    "211041": ("E-Class 211", "E 200 Kompressor", "M271.956"),
    "211054": ("E-Class 211", "E 280", "M272.943"),
    "211056": ("E-Class 211", "E 350", "M272.964"),
    "211061": ("E-Class 211", "E 240", "M112.917"),
    "211065": ("E-Class 211", "E 320", "M112.949"),
    "221056": ("S-Class 221", "S 350", "M272.965"),
    "221156": ("S-Class 221", "S 350", "M272.965"),
    "221071": ("S-Class 221", "S 500 / S 550", "M273.961"),
    "221171": ("S-Class 221", "S 500 / S 550", "M273.961"),
    "221073": ("S-Class 221", "S 500 CGI", "M278.932"),
    "164186": ("ML-Class 164", "ML 350 4Matic", None), # references conflict on original engine variant
    "166057": ("ML / GLE-Class 166", "ML 350 4Matic", "M276.955"),
    "166056": ("ML / GLE-Class 166", "ML 400 4Matic", "M276.821"),
    "166872": ("GL-Class 166", "GL 450 4Matic", "M278.928"),
    "166864": ("GL-Class 166", "GL 450 4Matic", "M276.821"),
    "238366": ("E-Class 238", "E 400 4Matic", None),
}
# Exact chassis/body and gearbox references for known variants. S 350/S 350 L
# W221: Mercedes-Benz S-Class technical specifications, 2007 (7G-TRONIC).
_BODY_TYPES = {
    **{code: "Saloon" for code in ("204041", "204047", "204048", "204054",
        "204055", "204056", "204057", "204080", "204081", "211041", "211054",
        "211056", "211061", "211065", "221056", "221071", "221073")},
    **{code: "Saloon (long wheelbase)" for code in ("221156", "221171")},
    **{code: "SUV" for code in ("204987", "204988", "164186", "166057",
        "166056", "166872", "166864")},
    "238366": "Coupe",
}
_TRANSMISSIONS = {
    code: "Automatic (7G-Tronic)" for code in ("221056", "221156", "221071", "221171")
}

# Unambiguous model families only; shared 204/164/166 platforms require exact codes.
_FAMILIES = {
    "202": "C-Class 202", "203": "C-Class / CLC 203",
    "205": "C-Class 205", "207": "E-Class 207", "209": "CLK-Class 209",
    "210": "E-Class 210", "211": "E-Class 211", "212": "E-Class 212",
    "213": "E-Class 213", "218": "CLS-Class 218", "219": "CLS-Class 219",
    "220": "S-Class 220", "221": "S-Class 221", "222": "S-Class 222",
    "230": "SL-Class 230", "231": "SL-Class 231", "238": "E-Class 238",
    "245": "B-Class 245", "246": "B-Class 246", "251": "R-Class 251",
    "253": "GLC-Class 253", "156": "GLA-Class 156", "176": "A-Class 176",
}


def decode_mercedes_fin(vin):
    if not re.fullmatch(r"(?:WDB|WDD|WDC)[0-9]{6}[12][A-Z][0-9]{6}", vin):
        return None
    code = vin[3:9]
    match = _MODELS.get(code)
    family = _FAMILIES.get(code[:3])
    if code[:3] == "204":
        family = "GLK-Class 204" if code[3] == "9" else "C-Class 204" if code[3] in "023" else None
    data = {"make": "Mercedes-Benz", "quality": "catalog", "designation": code[:3] + "." + code[3:]}
    if match:
        data.update(model=match[0], trim=match[1])
        if code in _BODY_TYPES:
            data["body_style"] = _BODY_TYPES[code]
        if code in _TRANSMISSIONS:
            data["transmission"] = _TRANSMISSIONS[code]
        if match[2]:
            data["engine"] = match[2]
        # Original engine reference only, not a claim about the currently installed engine.
        if match[2] and match[2].startswith("M"):
            data["fuel_type"] = "Petrol"
    elif family:
        data["model"] = family
    return IntelligenceResult(success=True, source="mercedes_fin_catalog", data=data)
