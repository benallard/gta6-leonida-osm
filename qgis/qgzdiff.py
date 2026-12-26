#!/usr/bin/env python3
"""
qgzdiff.py - print a .qgz as text, so that git can show what changed in it.

Set up once per clone, from the top folder (.gitattributes does the rest):

    git config diff.qgz.textconv "python3 qgis/qgzdiff.py"

Then git diff, git log -p and git show work on leonida.qgz. What QGIS shuffles or
renumbers on every save is left out. The output is for reading, not for merging.
"""
import re
import sys
import xml.etree.ElementTree as ET
import zipfile

UUID = re.compile(r"\{?[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\}?")
# shuffled on every save, or one entry per column (and every new tag is a column)
SKIP = {"individual-layer-settings", "fieldConfiguration", "aliases", "splitPolicies", "duplicatePolicies",
        "mergePolicies", "defaults", "constraints", "constraintExpressions", "attributetableconfig",
        "editable", "labelOnTop", "reuseLastValue"}


def clean(el):
    for child in list(el):
        # lineSymbol: the callout line of each label, a whole symbol in one shuffled string
        if child.tag in SKIP or (child.tag == "Option" and child.get("name") == "lineSymbol"):
            el.remove(child)
        else:
            clean(child)
    for k, v in el.attrib.items():
        el.set(k, UUID.sub("{id}", v))
    if el.text:
        el.text = UUID.sub("{id}", el.text)


def main():
    sys.stdout.reconfigure(encoding="utf-8", newline="\n")
    with zipfile.ZipFile(sys.argv[1]) as z:
        root = ET.fromstring(z.read(next(n for n in z.namelist() if n.endswith(".qgs"))))
    for k in ("saveDateTime", "saveUser", "saveUserFull"):
        root.attrib.pop(k, None)
    clean(root)
    ET.indent(root)
    print(ET.canonicalize(ET.tostring(root, encoding="unicode")))      # sorts the attributes


if __name__ == "__main__":
    main()
