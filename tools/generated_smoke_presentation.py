# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Display intent for the generated smoke producer, never used to grade or replay."""
from generated_special_cases import _case_applies, _source_imports


# Descriptions in tuples are Scan, Decode Supplied Regions, then Find Regions.
# A single description is used where the same contract applies to each operation.
_OPERATIONS = {"scan": 0, "decode_regions": 1, "find_regions": 2}
_INVALID = "Reject the invalid selection instead of accepting it as a valid request."
_EMPTY = ("Finish without search and return no barcodes.",
          "Finish without search and return no barcodes from the supplied regions.",
          "Finish without search and return no geometry proposals.")
_DEADLINE = ("Keep the submitted deadline and return no decoded barcodes on expiry.",
             "Keep the submitted deadline and return no supplied-region decodes on expiry.",
             "Keep the submitted deadline and return no geometry proposals on expiry.")
_PRE_ENTRY_DEADLINE = tuple(text + " No worker may enter recognition." for text in _DEADLINE)
_PADDED = ("Read the same symbol from strided rows with no trailing padding after the last row.",
           "Decode the supplied region from strided rows with no trailing padding after the last row.",
           "Match the reference geometry from strided rows with no trailing padding after the last row.")

_CHECKS = {
    "exact": ("Independent truth and result reuse", (
        "Scan the control for the exact family, text, counted bytes, and applicable metadata, even on a partial result. Previous results must remain unchanged on owner reuse.",
        "Read the independent supplied region for the exact family, text, counted bytes, and applicable metadata without localizing. Previous results must remain unchanged on owner reuse.",
        None)),
    "padded-stride-no-final-padding": ("Padded rows without a trailing pad", _PADDED),
    "empty-formats": ("Explicit empty format selection", _EMPTY),
    "one-ms-deadline": ("One-millisecond expiry on padded rows", (
        "Return an empty, incomplete deadline result without using participants, even though the padded input is valid.",
        "Return an empty, incomplete deadline result without using participants or restarting the clock for supplied decoding.",
        None)),
    "aztec-only": ("Aztec-only selection", (
        "Recognize Compact and Full Aztec under an Aztec-only mask; match variant, exact bytes and controls.",
        "Read the Compact and Full Aztec controls from their supplied regions with the exact bytes and controls.",
        "Find the Compact and Full Aztec body geometry (polygon IoU at least .80), without decoded data.")),
    "aztec-negative": ("Aztec damage and lookalikes", (
        "Return no barcode for the beyond-radius matrix, rune or artwork.",
        "A supplied quad must not turn a beyond-radius matrix, rune or artwork into a decoded barcode.",
        "Localize only the cases with an independently marked Aztec body, even if they cannot decode; return geometry only.")),
    "aztec-old-subset": ("Aztec omitted by an older explicit mask", "Do not admit Aztec under the explicit older family subset."),
    "aztec-empty": ("Aztec with an empty family mask", _EMPTY),
    "aztec-unknown-bit": ("Aztec selection with an unknown family bit", _INVALID),
    "aztec-deadline": ("Aztec one-millisecond deadline", _DEADLINE),
    "maxicode-only": ("MaxiCode-only selection and reuse", (
        "Recognize the independent carrier control, with exact bytes, carrier fields and body geometry, including after rejected or expired requests.",
        "Decode the supplied carrier quad with exact bytes, carrier fields and body geometry, including after rejected or expired requests.",
        "Recover the carrier's body geometry (polygon IoU at least .80) without decoded data, including after rejected or expired requests.")),
    "maxicode-negative": ("MaxiCode damage and lookalikes", (
        "Return no barcode for bare rings, invalid orientation, excess corruption, or a lookalike.",
        "Do not decode a damaged or false MaxiCode body just because its quad is supplied.",
        "Return geometry only for independently marked bodies; bare rings and lookalikes must not qualify as bodies.")),
    "maxicode-old-subset": ("MaxiCode omitted by an older explicit mask", "Do not admit MaxiCode under the explicit older family subset."),
    "maxicode-empty": ("MaxiCode with an empty family mask", _EMPTY),
    "maxicode-unknown-bit": ("MaxiCode selection with an unknown family bit", _INVALID),
    "maxicode-deadline": ("MaxiCode one-millisecond deadline", _DEADLINE),
    "maxicode-multi": ("Mixed and repeated MaxiCode bodies", "Match every independently placed body to a distinct decoded result by exact truth and polygon IoU ≥ .80, even for equal payloads."),
    "maxicode-all-enabled": ("MaxiCode with all formats enabled", "Try the carrier with all formats enabled under a finite budget. If the scan finishes or returns a barcode, require exact truth; a partial empty result is not a cohort score."),
    "databar-only": ("GS1 DataBar shapes and linkage", (
        "Recognize the enabled DataBar bodies with exact bytes, linked-component boundaries, extra packets and geometry; reject invalid or detached bodies.",
        "Match the same enabled DataBar truth from independent supplied quads without localizing; a supplied quad must not make an invalid body readable.",
        "Return only the distinct reference body geometry for the selected DataBar controls, without payload or linked-component interpretation.")),
    "databar-old-subset": ("DataBar omitted by an older explicit mask", "Return no barcodes from the linked DataBar control when its family is excluded by the older subset."),
    "databar-detached-micro-only": ("Orphan DataBar component under MicroPDF417-only", "Do not decode a detached CC-B row bank as a standalone MicroPDF417 barcode."),
    "databar-empty": ("DataBar with an empty family mask", _EMPTY),
    "databar-unknown-bit": ("DataBar selection with unknown family bits", _INVALID),
    "databar-invalid-option": ("Invalid DataBar selection words", "Reject an unsupported layout bit or linked-component flag even with the parent family disabled."),
    "databar-deadline": ("DataBar one-millisecond deadline", _DEADLINE),
    "databar-subtypes": ("DataBar layout selection", (
        "Recognize only the eligible DataBar layouts, with exact linked bytes when requested independently of the PDF417 subtype selector.",
        "Apply the layout selection to supplied decoding and preserve linked bytes without reopening localization.",
        "Honor the layout selection for geometry, without returning decoded data.")),
    "databar-all-enabled": ("DataBar with all formats enabled", (
        "Match exact bytes and linkage across DataBar shapes under the full mask; keep separately printed MicroPDF417 distinct.",
        "Decode the independent supplied quads under the full mask with exact payload and metadata for each body.",
        "Match each reference body's geometry under the full mask, including a separately printed MicroPDF417 body.")),
    "dotcode-old-subset": ("DotCode omitted by an older explicit mask", "Return no barcodes when the submitted older family subset excludes DotCode."),
    "dotcode-empty": ("DotCode with an empty family mask", _EMPTY),
    "dotcode-unknown-bit": ("DotCode selection with unknown family bits", _INVALID),
    "dotcode-deadline": ("DotCode one-millisecond deadline", _DEADLINE),
    "dotcode-only": ("DotCode-only selection", (
        "Return exactly the DotCode control's bytes, typed metadata and body geometry under its singleton mask.",
        "Read the independent DotCode quad with exact bytes and typed metadata without localizing.",
        "Match just the independent DotCode body geometry under its singleton mask, without decoding.")),
    "dotcode-databar-and-dotcode": ("DotCode beside DataBar in the family mask", (
        "Recognize the DotCode control without misclassifying it as DataBar when both families are enabled.",
        "Read the supplied DotCode quad without misclassifying it as DataBar under the combined mask.",
        "Return DotCode control geometry only; enabling DataBar must not add another body.")),
    "dotcode-padded": ("DotCode in padded rows", _PADDED),
    "dotcode-all-enabled": ("DotCode with all formats enabled", (
        "Within the finite budget, match exact bytes, metadata and geometry of the DotCode control under the full mask.",
        "Within the finite budget, read the supplied DotCode quad under the full mask without localizing.",
        "Within the finite budget, return the reference DotCode geometry under the full mask, without decoded data.")),
    "retail-invalid-option": ("Invalid EAN/UPC selection words", "Reject unsupported family, retail subtype or supplement policy values, even when no family is enabled."),
    "retail-subtypes-empty": ("EAN/UPC with no enabled subtypes", (
        "Return no barcodes when all retail subtypes are disabled.",
        "The supplied quad must not bypass an empty retail subtype selection.",
        "Return no geometry proposals when all retail subtypes are disabled.")),
    "retail-family-excluded": ("EAN/UPC excluded beside an enabled QR", (
        "Read the separate QR but do not return the disabled EAN/UPC print.",
        "Read only the enabled QR from the supplied quads, not the disabled EAN/UPC print.",
        "Keep the enabled QR's geometry visible without requiring proposals for the disabled EAN/UPC print.")),
    "retail-subtype-enabled": ("Single EAN/UPC subtype enabled", (
        "Match the enabled physical subtype, exact digits, requested supplement and fitted body.",
        "Read the enabled subtype and its requested supplement from the supplied primary quad without localizing.",
        "Return a geometry proposal overlapping the retail body with a nonempty subtype mask; proposals do not establish its decoded subtype or supplement.")),
    "retail-subtype-excluded": ("Printed EAN/UPC subtype disabled", "Do not return the printed subtype, even though other retail subtypes are enabled."),
    "retail-duplicate-proposals": ("Duplicate EAN/UPC supplied quads", "Supply the same primary quad twice; emit one decoded body with its attached supplement, not a duplicate result."),
    "retail-padded": ("EAN/UPC in padded rows", _PADDED),
    "itf-invalid-option": ("Invalid ITF selection words", "Reject the retired family mask, unknown ITF subtype bits, and invalid or inverted digit bounds."),
    "itf-deadline": ("ITF one-millisecond deadline", _PRE_ENTRY_DEADLINE),
    "itf-padded": ("ITF in padded rows", _PADDED),
    "qr-subtypes": ("QR family and subtype selection", (
        "A Micro QR witness is decoded only when both the QR family and Micro subtype are enabled; match exact bytes and physical metadata then.",
        "Apply both selectors to the supplied Micro QR quad without localizing.",
        "The Micro QR body geometry is visible only with the QR family and Micro subtype enabled; return geometry only.")),
    "qr-invalid-option": ("Invalid QR subtype bit", "Reject the unsupported QR subtype bit even when the parent family is disabled."),
    "qr-deadline": ("QR one-millisecond deadline", _PRE_ENTRY_DEADLINE),
    "pdf417-subtypes": ("PDF417 family and subtype selection", (
        "Recognize Compact or MicroPDF417 only with the matching subtype and parent family enabled; match exact bytes, physical variant and geometry.",
        "Apply both selectors to the supplied Compact or MicroPDF417 quad without reopening localization.",
        "Match only the enabled Compact or MicroPDF417 body geometry, without decoding.")),
    "pdf417-invalid-option": ("Invalid PDF417 selection words", "Reject the retired MicroPDF417 family bit and unsupported PDF417 subtype bits, rather than silently accepting them."),
    "pdf417-deadline": ("PDF417 one-millisecond deadline", _PRE_ENTRY_DEADLINE),
}


def ordinary_groups(plan):
    """List the producer check and operation pairs scheduled for this run."""
    groups = {}
    for scope in plan:
        operation = scope["operation"]
        for case in scope["cases"]:
            check = case["check"]
            if check in groups and operation in groups[check]["descriptions"]:
                continue
            if check in _CHECKS:
                title, rule = _CHECKS[check]
            elif operation == "scan" and check.startswith("small-"):
                family, _, verdict = check[6:].rpartition("-")
                name = _NAMES[family.upper()]
                title, rule = {
                    "positive": (f"{name} · exact read",
                                 "Enable only this family. Match its independently generated text, counted bytes, and applicable metadata."),
                    "negative": (f"{name} · other-family rejection",
                                 "Keep this family enabled. Scan the other-family print and require a complete result with no barcode."),
                }[verdict]
            else:
                continue
            text = rule if isinstance(rule, str) else rule[_OPERATIONS[operation]]
            if text:
                groups.setdefault(check, {"title": title, "descriptions": {}})["descriptions"][operation] = text
    return groups


_NAMES = {"AZTEC": "Aztec", "CODE_128": "Code 128", "CODE_39": "Code 39", "CODE_93": "Code 93",
          "DATA_MATRIX": "Data Matrix", "DOTCODE": "DotCode", "EAN_UPC": "EAN/UPC",
          "GS1_DATABAR": "GS1 DataBar", "HAN_XIN": "Han Xin", "ITF": "ITF", "MAXICODE": "MaxiCode",
          "PDF417": "PDF417", "QR_CODE": "QR"}
_TITLES = {"dm-12x12-missing-fixed-diagonal": "Data Matrix with two missing fixed modules",
           "aztec-compact1-single-data-bit": "Compact Aztec with one changed data bit",
           "maxicode-mode4-single-secondary-error": "Mode 4 MaxiCode with one secondary error"}
_RETAIL_SCENES = {
    "bad-parity": "The second add-on digit uses the wrong parity pattern at the correct width.",
    "bad-separator": "One module of the add-on separator is erased.",
    "bad-primary": "One module of the primary's left guard is erased.",
    "cropped-quiet": "The add-on's trailing quiet zone is cropped.",
    "detached": "Nine extra light modules separate the printed add-on from the primary.",
    "single-row": "Only one physical row of the add-on remains.",
    "conflicting-rows": "The top and bottom halves of the add-on print disagree (05 and 61).",
    "inverted": "Light and dark are reversed.",
    "rotated": "The UPC-E print is rotated 90°.",
    "projected": "The label is skewed by a perspective transform.",
    "copies": "A second copy of the primary has a different five-digit add-on.",
    "mixed": "A separate QR print sits beside the retail label.",
}
_ITF_SCENES = {
    "reversed": "The label is mirrored so its runs must be read in reverse.",
    "oblique": "The label is projected obliquely rather than axis-aligned.",
    "bad-guard": "A guard run is widened.",
    "wide-space": "A data space that must be narrow is widened.",
    "bad-bar-count": "A wide data bar is narrowed, changing the digit's wide-bar count.",
    "cropped-quiet": "The final dark bar remains, with no light pixel beyond it.",
    "single-row": "Only one physical row remains, insufficient for agreement across rows.",
    "mixed": "An independent QR print shares the image.",
    "independent-bodies": "The 14-digit print precedes a separate oblique five-digit IATA print; a five-digit maximum must not hide the later eligible body.",
}
_QR_SCENES = {"rotated": "Rotated by 23°", "projective": "Perspective-warped",
              "inverted": "Inverted polarity", "clipped-quiet": "Clipped quiet zone"}
_QR_MUTATIONS = {
    "detection-only-data-bit": "One data bit flipped with the original parity; M1 only detects errors",
    "detection-only-parity-bit": "One parity bit flipped without changing the five data digits",
    "six-digits-with-valid-parity": "A six-digit count exceeds M1's capacity, with parity recomputed to remain valid",
    "one-bit-per-data-block": "One data bit flipped in each of three independently corrected blocks (68 parity words per block)",
    "last-remainder-word": "One module flipped in the final remainder word, not a data word",
    "three-format-bits": "Three format bits flipped, within the format code's correction radius",
    "four-format-bits": "Four format bits flipped, beyond the format code's correction radius",
    "first-data-bit": "The first M4 data bit flipped, leaving timing and format intact",
    "finder-only": "Only the finder is printed, without a complete QR body",
}


def _named_design(symbology, definition):
    recipe = definition["construction"]
    expected = definition["expected"]
    case_id = definition["case_id"]
    if symbology in ("AZTEC", "DATA_MATRIX", "MAXICODE"):
        layout = {"AZTEC": "A Compact Layer 1 matrix", "DATA_MATRIX": "A 12×12 ECC 200 matrix",
                  "MAXICODE": "A Mode 4 hexagonal matrix"}[symbology]
        cells = ", ".join(f"({cell['row']}, {cell['column']})" for cell in definition["mutations"])
        return f"{layout} with changes at (row, column) {cells}. {definition['provenance']['description']}"
    if symbology == "GS1_DATABAR":
        layout = f"DataBar {recipe.get('shape', expected['shape']).replace('-', ' ')}"
        linkage = recipe.get("linkage")
        if linkage:
            layout += f" ({linkage.replace('_', '-')})"
        context = definition["provenance"]["description"]
        if case_id == "databar-cc-a-ai-less-text":
            context += " The supplemental text is not prefixed by an application identifier."
        elif case_id == "databar-cc-a-literal-parentheses":
            context += " The parentheses in the supplemental bytes are literal text."
        return f"{layout}. {context}"
    if symbology == "EAN_UPC":
        suffix = recipe["printed_supplement"]
        print_ = recipe["subtype"].replace("_", "-") + f" primary {recipe['primary']}"
        print_ += f" with printed {len(suffix)}-digit add-on {suffix}." if suffix else " without an add-on."
        return " ".join(filter(None, (print_, _RETAIL_SCENES.get(recipe["scene"]))))
    if symbology == "ITF":
        print_ = recipe["subtype"].replace("_", "-") + f" print of {recipe['value']}."
        if recipe["print_check_digit"]:
            print_ += " The writer appends a visible check digit; it is part of the counted digits."
        if case_id == "itf-iata-gtin-lookalike":
            print_ += " The IATA guards, not the valid GTIN digits, determine its subtype."
        elif case_id == "itf-standard-bad-check14":
            print_ += " Fourteen digits have a bad GTIN check digit, so this is not ITF-14."
        return " ".join(filter(None, (print_, _ITF_SCENES.get(recipe["scene"]))))
    if symbology == "QR_CODE":
        prints = []
        for symbol in recipe["symbols"]:
            subtype = {"MODEL_1": "Model 1", "MODEL_2": "Model 2", "MICRO_QR": "Micro QR"}[symbol["subtype"]]
            version = ("M" if symbol["subtype"] == "MICRO_QR" else "V") + str(symbol["version"])
            modes = ", ".join(mode for mode, _ in symbol["segments"])
            ecc = "detection only" if symbol["error"] == "DETECTION_ONLY" else f"ECC {symbol['error']}"
            details = [f"{subtype} {version}, {ecc}, mask {symbol['mask']}, {modes} mode"]
            if symbol["encoding"] != "ascii":
                details.append(f"{symbol['encoding']} bytes")
            if symbol["append"]:
                index, count, parity = symbol["append"]
                details.append(f"structured append part {index + 1} of {count}, parity 0x{parity:02x}")
            if symbol["scene"] in _QR_SCENES:
                details.append(_QR_SCENES[symbol["scene"]])
            if symbol["mutation"] in _QR_MUTATIONS:
                details.append(_QR_MUTATIONS[symbol["mutation"]])
            prints.append("; ".join(details) + ".")
        if len(prints) > 1:
            prints.insert(0, "Separate prints share a frame" + (" and carry the same payload."
                          if len({symbol['value'] for symbol in recipe['symbols']}) == 1 else "."))
        if case_id == "qr-model1-v5-multiblock":
            prints.append("The byte segment spans two sequential 23-data/44-parity blocks.")
        return " ".join(prints)
    if symbology == "PDF417":
        prints = []
        for print_ in recipe["prints"]:
            variant = {"full": "Full PDF417", "compact": "Compact PDF417", "micro": "MicroPDF417"}[print_["variant"]]
            details = [variant, f"{print_['columns']} data columns", f"{print_['row_height']}X row height"]
            if print_.get("rows") is not None:
                details.append(f"{print_['rows']} rows")
            if print_["eci"] is not None:
                details.append(f"ECI {print_['eci']}")
            if print_.get("structapp"):
                index, count, _ = print_["structapp"]
                details.append(f"ISO/IEC 24728 Annex H.4 Macro segment {index} of {count}")
            if print_.get("reader_initialization"):
                details.append("pinned reader-initialization example")
            prints.append(", ".join(details) + ".")
        if len(prints) > 1:
            prints.insert(0, "Separate prints carry the same payload."
                          if len({item['input_hex'] for item in recipe['prints']}) == 1 else "Separate prints share a frame.")
        if definition["geometry"]["equal_module_width"]:
            prints.append("Full and Compact prints have the same width but different guards, data columns and row heights.")
        if case_id == "pdf417-micro-controls":
            prints.append("The payload contains controls and embedded NULs.")
        return " ".join(prints)
    if symbology == "HAN_XIN":
        if recipe["writer"] == "independent-v1":
            fault = {
                "hanxin-invalid-initial-tag": "The message starts with an invalid mode tag.",
                "hanxin-invalid-tag-after-prefix-near-valid": "An invalid mode tag follows a valid numeric prefix.",
                "hanxin-gs1-eci-rejected": "The GS1 message contains an unsupported ECI control.",
            }[case_id]
            design = ("An independently constructed version 1 matrix has valid error correction but an invalid message. "
                      + fault)
            if recipe["neighbor"]:
                design += " A separate valid numeric print sits beside it."
            return design
        info = expected["han_xin_info"]
        source = "A frozen BWIPP GS1 print" if info["gs1"] else "A pinned Zint print"
        details = [f"{source}, version {info['version']}, ECC level {info['level']}, mask {info['mask']}."]
        if info["gs1"] and "\x1d" in expected["value"]:
            details.append("Keep the counted group separators.")
        if info["eci_controls"]:
            controls = ", ".join(f"{assignment} at byte {offset}" for offset, assignment in info["eci_controls"])
            details.append(f"ECI controls: {controls}.")
        if (options := recipe.get("options")) and options.get("inverted"):
            details.append("Light and dark are reversed.")
        if expected["value"] is None:
            details.append("The payload is binary, with no text interpretation.")
        elif expected["encoding"] == "gb18030":
            details.append("The message uses native GB18030 multibyte mode.")
        return " ".join(details)
    if recipe["source"] == "unsupported":
        return {"blank": "A white frame with no DotCode print.",
                "off-lattice": "Dots lie off the eligible DotCode lattice."}[recipe["scene"]]
    if recipe["source"] == "literal":
        context = {
            "dotcode-one-word": "One transmitted word is replaced by another legal character without regenerating parity.",
            "dotcode-beyond-radius": "Three transmitted words are replaced without regenerating parity, outside the correction radius.",
            "dotcode-two-interleaves": "One parity word per interleave is replaced in a published two-block matrix.",
            "dotcode-fig8-horizontal": "The odd row count exercises horizontal folding.",
            "dotcode-gs1-fig5-1-8": "The published GS1 matrix uses an odd row count and horizontal folding.",
        }.get(case_id, "Literal DotCode module bank from the pinned published vectors.")
        return f"{recipe['rows']}×{recipe['columns']} matrix, arithmetic mask {recipe['mask']}. {context}"
    details = [f"Writer configured for {recipe['width']} columns and mask choice {recipe['mask_index']}."]
    if expected["gs1"]:
        details.append("A variable-length GS1 element precedes a second element; keep the counted group separator.")
    if expected["eci_controls"]:
        controls = ", ".join(f"{assignment} at byte {offset}" for offset, assignment in expected["eci_controls"])
        details.append(f"ECI controls: {controls}; " + ("binary rather than text." if expected["value"] is None else "text is present."))
    if expected["sequence_count"] is not None:
        details.append(f"Structured append part {expected['sequence_index']} of {expected['sequence_count']}.")
    if expected["reader_programming"]:
        details.append("Includes the reader-programming control.")
    if expected["macro_format"]:
        details.append(f"Includes Macro {expected['macro_format']} envelope controls.")
    if case_id == "dotcode-macro-lookalike":
        details.append("The bytes resemble Macro 05 but omit its required terminator sequence.")
    if case_id == "dotcode-digit-leading":
        details.append("A numeric prefix is followed by letters; it is not a GS1 message.")
    scene = {"projected": "The dot grid is perspective-warped with uneven lighting.", "inverted": "Light and dark are reversed.",
             "copies": "Two separately placed prints carry the same payload.",
             "mixed": "Separate QR and Data Matrix prints share the image."}.get(recipe["scene"])
    if scene:
        details.append(scene)
    return " ".join(details)


def _named_expectation(case, operation):
    symbology, control = case["symbology"], case["control"]
    if operation == "find_regions":
        count = len(control["localization_corners"])
        if symbology in ("EAN_UPC", "ITF"):
            if not count:
                return "No overlapping proposal is required for this input. Return geometry only, honoring the family selection and region cap."
            return (f"Provide a distinct geometry proposal overlapping each enabled reference footprint ({count} before filtering). "
                    "Proposals need not decode or meet payload rules.")
        if not count:
            return "Return no geometry proposals for this input and no decoded data."
        return (f"Match the distinct enabled reference bodies ({count} before filtering), with polygon IoU ≥ .80. "
                "Return geometry only, not text or decoded metadata.")
    count = len(control["bodies"]) if "bodies" in control else 1
    if not count:
        text = "Return no barcodes; the input has no decodable reference body."
    else:
        start = "Find and decode" if operation == "scan" else "Decode from the independent supplied regions"
        bodies = "body" if count == 1 else "bodies"
        evidence = ("exact counted bytes, text only when available, and matching Han Xin metadata"
                    if symbology == "HAN_XIN" else "exact text, counted bytes and required metadata")
        text = f"{start} exactly the eligible reference {bodies} ({count} before filtering), with {evidence}."
    if symbology == "EAN_UPC":
        text += " Apply the requested add-on policy to recognition."
    elif symbology == "ITF":
        text += " Apply the requested subtype and digit bounds to recognition."
    elif symbology == "GS1_DATABAR":
        text += " Apply the requested linkage and preserve component boundaries and additional packets."
    if symbology == "DATA_MATRIX":
        info = case["required_metadata"]["data_matrix_info"]
        text += f" Report a {info['rows']}×{info['columns']} matrix and {info['corrected_codewords']} corrected codewords."
    elif symbology == "AZTEC":
        corrected = case["required_metadata"]["aztec_info"]["corrected_codewords"]
        text += f" Report exactly {corrected} corrected data codeword."
    elif symbology == "MAXICODE":
        info = case["required_metadata"]["maxicode_info"]
        text += (f" Report {info['primary_corrected_codewords']} corrected primary codewords "
                 f"and {info['secondary_corrected_codewords']} corrected secondary codeword.")
    if operation == "decode_regions":
        text += " Do not localize again."
    return text


def named_cases(cases, operations):
    """Describe source definitions whose corpus the live smoke runner authenticated."""
    if not cases:
        return []
    _source_imports()
    from barry_testdata.special_cases import _CASES

    definitions = {(family, item["case_id"]): item for family in dict.fromkeys(case["symbology"] for case in cases)
                   for item in _CASES[family]}
    result = []
    for case in cases:
        family, identifier = case["symbology"], case["case_id"]
        definition = definitions.get((family, identifier))
        if definition is None:
            continue
        title = _TITLES.get(identifier)
        if title is None:
            suffix = identifier.split("-upc-", 1)[1] if family == "EAN_UPC" else identifier.partition("-")[2]
            title = _NAMES[family] + " · " + suffix.replace("-", " ")
        result.append({"symbology": family, "case_id": identifier, "title": title,
                       "design": _named_design(family, definition),
                       "expectations": {op: _named_expectation(case, op) for op in operations if _case_applies(family, op)}})
    return result
