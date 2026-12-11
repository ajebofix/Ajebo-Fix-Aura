"""Conservative offline Mercedes-Benz non-North-American FIN reference.

The six-digit model designation is not a unique vehicle identifier. Do not
interpret the steering-side character as a model year, or infer build dates,
options, ownership or replacement engines from this catalog.
References: Mercedes-Benz Club ACT Technical Model Chassis Engine Guide
(1946–2018), pp. 6, 41–44, 51, 61, 63–64:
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
# C209/A209 international model designations. Cross-checked the club guide
# (p. 44) against the transmission/application table and OEM historical chart:
# https://www.mobilverzeichnis.de/autokatalog/mercedes-benz/mercedes-benz-clk/mercedes-benz-clk-klasse-209-baumuster
# https://www.mbwholesaleparts.com/content/dam/microsites/marketing-portal/parts/MODELDESIGNATIONHISTORICALDOCUMENT.pdf
# Some engine codes differ across references; conflicting possibilities are
# presented as reference options, NOT as installed engine values.
_CLK_MODELS = {
    "308": ("CLK 220 CDI", "OM646.966"),
    "316": ("CLK 270 CDI", None),
    "320": ("CLK 320 CDI", "OM642.910"),
    "420": ("CLK 320 CDI", "OM642.910"),
    "341": ("CLK 200 Kompressor", "M271.955"),
    "441": ("CLK 200 Kompressor", "M271.955"),
    "342": ("CLK 200 Kompressor", "M271.940"),
    "442": ("CLK 200 Kompressor", "M271.940"),
    "343": ("CLK 200 CGI", "M271.942"),
    "354": ("CLK 280", "M272.940"),
    "454": ("CLK 280", "M272.940"),
    "356": ("CLK 350", "M272.960"),
    "456": ("CLK 350", "M272.960"),
    "361": ("CLK 240", "M112.912"),
    "461": ("CLK 240", "M112.912"),
    "365": ("CLK 320", "M112.955"),
    "465": ("CLK 320", "M112.955"),
    "372": ("CLK 500 / CLK 550", None),
    "472": ("CLK 500 / CLK 550", None),
    "375": ("CLK 500", "M113.968"),
    "475": ("CLK 500", "M113.968"),
    "376": ("CLK 55 AMG", None),
    "476": ("CLK 55 AMG", None),
    "377": ("CLK 63 AMG / Black Series", "M156.982"),
    "477": ("CLK 63 AMG", "M156.982"),
}
_MODELS.update({"209" + suffix: ("CLK-Class 209", trim, engine)
                for suffix, (trim, engine) in _CLK_MODELS.items()})
_CLK_ENGINE_OPTIONS = {
    "316": ["OM612.962", "OM612.967"],
    "372": ["M273.965", "M273.967"],
    "472": ["M273.965", "M273.967"],
    "376": ["M113.987", "M113.988"],
    "476": ["M113.987", "M113.988"],
}
# Both manual and automatic gearboxes exist for these designations.
# A chassis designation is not sufficient to distinguish the installed box.
_CLK_TRANSMISSION_OPTIONS = {
    **{suffix: ["6-speed manual", "5-speed automatic"] for suffix in
       ("308", "316", "341", "441", "342", "442", "343", "361", "461")},
    **{suffix: ["6-speed manual", "7-speed automatic"] for suffix in
       ("320", "420", "354", "454", "356", "456")},
}
_CLK_AUTOMATIC = {
    **{suffix: "Automatic (5-speed)" for suffix in ("365", "465", "376", "476")},
    **{suffix: "Automatic (7G-Tronic)" for suffix in ("372", "472", "377", "477")},
    "375": "Automatic",
    "475": "Automatic",
}
# Approximate designation production period, never a decoded model year.
_CLK_PERIODS = {"361": "2002–2005", "461": "2003–2005"}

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
        data["quality"] = "catalog_family"
    if code.startswith("209"):
        suffix = code[3:]
        # Body code convention in the club guide: 3 = coupe, 4 = cabriolet.
        if suffix[0] in ("3", "4"):
            data["body_style"] = "Coupe" if suffix[0] == "3" else "Cabriolet"
        if suffix in _CLK_MODELS:
            data["fuel_type"] = "Diesel" if suffix in ("308", "316", "320", "420") else "Petrol"
            if suffix in _CLK_AUTOMATIC:
                data["transmission"] = _CLK_AUTOMATIC[suffix]
            if suffix in _CLK_TRANSMISSION_OPTIONS:
                data["transmission_options"] = _CLK_TRANSMISSION_OPTIONS[suffix]
            if suffix in _CLK_ENGINE_OPTIONS:
                data["engine_options"] = _CLK_ENGINE_OPTIONS[suffix]
            if suffix in _CLK_PERIODS:
                data["production_period"] = _CLK_PERIODS[suffix]
    return IntelligenceResult(success=True, source="mercedes_fin_catalog", data=data)
