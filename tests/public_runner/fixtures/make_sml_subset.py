"""Write sml_subset.json: the part of the SpreadsheetML schema that investmentideas.xlsx emits.

usage: python make_sml_subset.py SCHEMA_DIR > sml_subset.json

SCHEMA_DIR holds the ISO/IEC 29500-4:2016 transitional schemas (sml.xsd, shared-commonSimpleTypes.xsd,
shared-relationshipReference.xsd), which Ecma and ISO publish free of charge. The output keeps, for
each complex type the writer can reach, its content model (sequence and choice, with minOccurs and
maxOccurs), the type of each child element and the type of each attribute; and every simple type
those attributes use. test_xlsx.py checks every part the writer produces against it with the
standard library alone, so the order of children, their counts and attribute values are held to
the schema in CI. Run this again when the writer starts to emit an element it did not emit before.
"""
import json
import os
import sys
import xml.etree.ElementTree as ET

XS = "{http://www.w3.org/2001/XMLSchema}"
# Every element the writer emits, by name. A child outside this set is listed in its parent's
# content model, so the order around it is known, but its own type is not expanded.
EMITTED = set("""
worksheet sheetPr tabColor outlinePr pageSetUpPr dimension sheetViews sheetView pane selection sheetFormatPr
cols col sheetData row c f v mergeCells mergeCell conditionalFormatting cfRule formula dataValidations
dataValidation formula1 formula2 hyperlinks hyperlink printOptions pageMargins pageSetup headerFooter oddHeader
oddFooter evenHeader evenFooter firstHeader firstFooter rowBreaks colBreaks brk
styleSheet numFmts numFmt fonts font b i strike condense extend outline shadow u vertAlign sz color name family
charset scheme fills fill patternFill fgColor bgColor borders border left right top bottom diagonal vertical
horizontal cellStyleXfs cellXfs xf alignment cellStyles cellStyle dxfs dxf tableStyles
workbook workbookPr bookViews workbookView sheets sheet definedNames definedName calcPr
sst si t
""".split())
ROOTS = {"worksheet": "CT_Worksheet", "styleSheet": "CT_Stylesheet", "workbook": "CT_Workbook", "sst": "CT_Sst"}


def load(path, prefix):
    root = ET.parse(path).getroot()
    out = {}
    for node in root:
        name = node.get("name")
        tag = node.tag.replace(XS, "")
        if name and tag in ("complexType", "simpleType", "group", "attributeGroup", "attribute"):
            out[(tag, prefix + name)] = (node, prefix)
    return out


def qual(name, prefix):
    """A type name as the fixture spells it: builtins as xsd:..., shared types as s:..., sml types bare."""
    if name is None:
        return None
    if name.startswith(("xsd:", "s:", "r:")):
        return name
    return prefix + name


def main(folder):
    defs = {}
    defs.update(load(os.path.join(folder, "sml.xsd"), ""))
    defs.update(load(os.path.join(folder, "shared-commonSimpleTypes.xsd"), "s:"))
    defs.update(load(os.path.join(folder, "shared-relationshipReference.xsd"), "r:"))
    complex_out, simple_out, todo, simple_todo = {}, {}, list(ROOTS.values()), []

    def model(node, prefix, children):
        tag = node.tag.replace(XS, "")
        lo, hi = int(node.get("minOccurs", "1")), node.get("maxOccurs", "1")
        hi = None if hi == "unbounded" else int(hi)
        if tag == "element":
            name = node.get("name") or node.get("ref")
            children[name] = qual(node.get("type"), prefix)
            return ["el", name, lo, hi]
        if tag == "group":
            g, gp = defs[("group", qual(node.get("ref"), prefix))]
            inner = [model(ch, gp, children) for ch in g if ch.tag.replace(XS, "") in ("sequence", "choice")]
            return ["seq", lo, hi, inner]
        if tag in ("sequence", "choice", "all"):
            items = [model(ch, prefix, children) for ch in node
                     if ch.tag.replace(XS, "") in ("element", "group", "sequence", "choice", "any")]
            return [{"sequence": "seq", "choice": "choice", "all": "all"}[tag], lo, hi, items]
        if tag == "any":
            return ["any", lo, hi]
        raise ValueError(tag)

    def attributes(node, prefix, out):
        for ch in node:
            tag = ch.tag.replace(XS, "")
            if tag == "attribute":
                if ch.get("ref"):
                    ref = ch.get("ref")                      # r:id
                    a, ap = defs[("attribute", ref)]
                    out[ref] = [qual(a.get("type"), ap), ch.get("use") == "required"]
                else:
                    out[ch.get("name")] = [qual(ch.get("type"), prefix) or "xsd:string", ch.get("use") == "required"]
            elif tag == "attributeGroup":
                g, gp = defs[("attributeGroup", qual(ch.get("ref"), prefix))]
                attributes(g, gp, out)

    while todo:
        name = todo.pop()
        if name in complex_out:
            continue
        node, prefix = defs[("complexType", name)]
        entry = {"model": None, "text": False, "attrs": {}, "children": {}}
        parts, body = [], node
        for ch in node:
            tag = ch.tag.replace(XS, "")
            if tag in ("complexContent", "simpleContent"):
                ext = ch[0]
                base = qual(ext.get("base"), prefix)
                if tag == "simpleContent":
                    entry["text"] = True
                    simple_todo.append(base)
                else:
                    todo.append(base)
                    entry["base"] = base
                body = ext
        for ch in body:
            if ch.tag.replace(XS, "") in ("sequence", "choice", "all", "group"):
                parts.append(model(ch, prefix, entry["children"]))
        if parts:
            entry["model"] = parts[0] if len(parts) == 1 else ["seq", 1, 1, parts]
        attributes(body, prefix, entry["attrs"])
        if node.get("mixed") == "true":
            entry["text"] = True
        complex_out[name] = entry
        for child, ctype in entry["children"].items():
            if child in EMITTED and ctype is not None:
                if ("complexType", ctype) in defs:
                    todo.append(ctype)
                else:
                    simple_todo.append(ctype)
        simple_todo.extend(t for t, _ in entry["attrs"].values())

    def simple_spec(node, prefix):
        """A simple type as a dict; a union member defined in place is a dict inside the list."""
        entry = {}
        for ch in node:
            tag = ch.tag.replace(XS, "")
            if tag == "restriction":
                entry["base"] = qual(ch.get("base"), prefix)
                simple_todo.append(entry["base"])
                for facet in ch:
                    ftag = facet.tag.replace(XS, "")
                    if ftag == "enumeration":
                        entry.setdefault("enum", []).append(facet.get("value"))
                    elif ftag == "pattern":
                        entry.setdefault("pattern", []).append(facet.get("value"))
                    elif ftag in ("minInclusive", "maxInclusive", "minExclusive", "maxExclusive", "length",
                                  "minLength", "maxLength"):
                        entry[ftag] = facet.get("value")
            elif tag == "list":
                entry["list"] = qual(ch.get("itemType"), prefix)
                simple_todo.append(entry["list"])
            elif tag == "union":
                members = [qual(m, prefix) for m in ch.get("memberTypes", "").split()]
                simple_todo.extend(members)
                members += [simple_spec(inline, prefix) for inline in ch if inline.tag == XS + "simpleType"]
                entry["union"] = members
        return entry

    while simple_todo:
        name = simple_todo.pop()
        if name is None or name.startswith("xsd:") or name in simple_out:
            continue
        node, prefix = defs[("simpleType", name)]
        simple_out[name] = simple_spec(node, prefix)

    # Keep only the expanded types' own children's types where those are expanded or simple.
    json.dump({"source": "ISO/IEC 29500-4:2016 transitional schemas (sml.xsd and the shared types it imports)",
               "roots": ROOTS, "complex": dict(sorted(complex_out.items())),
               "simple": dict(sorted(simple_out.items()))}, sys.stdout, indent=1, sort_keys=False)
    sys.stdout.write("\n")


if __name__ == "__main__":
    main(sys.argv[1])
