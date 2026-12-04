#!/usr/bin/env python3
"""Write THIRD_PARTY_NOTICES.txt for a built PlatformIO env.

Run after `pio run -e <env>`. Which code is linked comes from the
build's firmware.map; licence texts are copied from each component.

    python apollo/third_party_notices.py -e apollo_mled1 -o THIRD_PARTY_NOTICES.txt
"""

import argparse
import datetime
import json
import os
import re
import subprocess
import sys
from pathlib import Path

NOT_FOUND = "licence file not found"
RULE = "=" * 78
LICENCE_FILE_RE = re.compile(r"^(licen[cs]e|copying|copyright|unlicense)([._-].*)?$", re.I)

# Order matters: LGPL texts also mention the GPL
DETECT = [
    (r"GNU LESSER GENERAL PUBLIC LICENSE\s+Version 3", "LGPL-3.0"),
    (r"GNU LESSER GENERAL PUBLIC LICENSE\s+Version 2\.1", "LGPL-2.1"),
    (r"GNU Lesser General Public\s+License.{0,200}?version 2\.1", "LGPL-2.1"),
    (r"GNU Lesser General Public\s+License.{0,200}?version 3", "LGPL-3.0"),
    (r"GNU (LIBRARY|LESSER) GENERAL PUBLIC LICENSE", "LGPL"),
    (r"GNU GENERAL PUBLIC LICENSE\s+Version 3", "GPL-3.0"),
    (r"GNU GENERAL PUBLIC LICENSE\s+Version 2", "GPL-2.0"),
    (r"GNU style license", "unclear ('GNU style license')"),
    (r"Apache License,?\s+Version 2\.0", "Apache-2.0"),
    (r"Mozilla Public License,?\s+(v\.?\s*|version\s+)?2\.0|MPL[ -]2\.0", "MPL-2.0"),
    (r"Attribution-\s*\**\s*ShareAlike 3\.0|by-sa/3\.0", "CC-BY-SA-3.0"),
    (r"Permission is hereby granted, free of charge", "MIT"),
    (r"\bMIT License\b", "MIT"),
    (r"Redistribution and use in source and binary forms", "BSD-style"),
    (r"public domain", "public domain"),
]

# Linked ESP-IDF archives with notable third-party code.
# From ESP-IDF v4.4 COPYRIGHT.rst; verify before relying on it.
IDF_THIRD_PARTY = {
    "freertos": "FreeRTOS kernel: MIT",
    "lwip": "lwIP TCP/IP stack: BSD-3-Clause",
    "mbedcrypto": "Mbed TLS: Apache-2.0",
    "mbedtls": "Mbed TLS: Apache-2.0",
    "mbedx509": "Mbed TLS: Apache-2.0",
    "wpa_supplicant": "wpa_supplicant / hostapd: BSD-3-Clause",
    "protobuf-c": "protobuf-c: BSD-2-Clause",
    "json": "cJSON: MIT",
    "esp_littlefs": "littlefs: BSD-3-Clause; esp_littlefs port: MIT",
    "bt": "Bluedroid Bluetooth stack: Apache-2.0",
    "xtensa": "Xtensa HAL (Cadence/Tensilica): MIT-style",
    "xt_hal": "Xtensa HAL (Cadence/Tensilica): MIT-style",
}
IDF_BLOBS = {"btdm_app", "coexist", "core", "espnow", "mesh", "net80211", "phy", "pp", "rtc", "smartconfig"}

TOOLCHAIN_LICENCES = [
    "share/licenses/gcc/COPYING3",
    "share/licenses/gcc/COPYING.RUNTIME",
    "share/licenses/newlib/COPYING.NEWLIB",
]

# Bundled into the web UI by tools/cdata.js
WEB_UI_JS = [
    ("iro.js", "wled00/data/iro.js", "https://github.com/jaames/iro.js"),
    ("rangetouch.js", "wled00/data/rangetouch.js", "https://github.com/sampotts/rangetouch"),
    ("omggif.js", "wled00/data/pixelforge/omggif.js", "https://github.com/deanm/omggif"),
]


def read(path):
    return Path(path).read_text(encoding="utf-8", errors="replace")


def detect(text):
    head = text[:6000]
    for pattern, name in DETECT:
        if re.search(pattern, head, re.I | re.S):
            return name
    return None


def licence_label(declared, texts):
    found = sorted({d for d in (detect(t) for t in texts) if d})
    parts = []
    if declared:
        parts.append(f"{declared} (declared)")
    if found and found != [declared]:
        parts.append(f"{', '.join(found)} (detected from the text below)")
    return "; ".join(parts) or "unknown, review the text below"


def licence_files(directory):
    d = Path(directory)
    if not d.is_dir():
        return []
    return sorted(p for p in d.iterdir() if p.is_file() and LICENCE_FILE_RE.match(p.name))


def header_notice(path, max_lines=60):
    """Leading comment block of a source file, or None."""
    try:
        lines = read(path).splitlines()
    except OSError:
        return None
    out = []
    in_block = False
    for line in lines:
        s = line.strip()
        if not out and not in_block and not s:
            continue
        if in_block:
            out.append(line)
            if "*/" in s:
                break
        elif s.startswith("/*"):
            in_block = True
            out.append(line)
            if "*/" in s[2:]:
                break
        elif s.startswith("//"):
            out.append(line)
        else:
            break
        if len(out) >= max_lines:
            out.append("[... truncated ...]")
            break
    text = "\n".join(out).strip()
    return text if re.search(r"licen[cs]|copyright|\(c\)|permission", text, re.I) else None


def first_header(directory):
    d = Path(directory)
    for pattern in ("*.h", "src/*.h", "include/*.h", "*.cpp", "src/*.cpp"):
        for p in sorted(d.glob(pattern)):
            if header_notice(p):
                return p
    return None


def lib_meta(directory):
    d = Path(directory)
    meta = {"name": d.name, "version": None, "licence": None, "url": None}
    for fname in ("library.properties",):
        f = d / fname
        if f.is_file():
            for line in read(f).splitlines():
                k, _, v = line.partition("=")
                k = k.strip()
                if k == "name":
                    meta["name"] = v.strip()
                elif k == "version":
                    meta["version"] = v.strip()
                elif k == "url":
                    meta["url"] = v.strip()
    f = d / "library.json"
    if f.is_file():
        try:
            j = json.loads(read(f))
        except ValueError:
            j = {}
        meta["name"] = j.get("name") or meta["name"]
        meta["version"] = j.get("version") or meta["version"]
        lic = j.get("license")
        meta["licence"] = lic if isinstance(lic, str) else None
        repo = j.get("repository")
        if isinstance(repo, dict) and repo.get("url"):
            meta["url"] = repo["url"]
    f = d / ".piopm"
    if f.is_file():
        try:
            j = json.loads(read(f))
            meta["version"] = j.get("version") or meta["version"]
            spec = j.get("spec") or {}
            if spec.get("owner") and spec.get("name"):
                meta["registry"] = f"{spec['owner']}/{spec['name']}"
            if spec.get("uri"):
                meta["url"] = spec["uri"]
        except ValueError:
            pass
    if (d / ".git").is_dir():
        sha = git(d, "rev-parse", "HEAD")
        if sha:
            meta["version"] = f"{meta['version'] or '?'} (git {sha[:12]})"
    return meta


def git(directory, *args):
    try:
        return subprocess.run(["git", "-C", str(directory), *args],
                              capture_output=True, text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return None


class Notices:
    def __init__(self):
        self.out = []
        self.count = 0
        self.missing = []

    def section(self, title, intro=None):
        self.out += ["", RULE, title.upper(), RULE]
        if intro:
            self.out += [intro]

    def entry(self, name, version, licence, url, status, files, notice=None, notes=None, base=None):
        self.count += 1
        self.out += ["", "-" * 78, name, "-" * 78]
        self.out.append(f"Version:  {version or 'unknown'}")
        self.out.append(f"Licence:  {licence}")
        if url:
            self.out.append(f"Source:   {url}")
        self.out.append(f"In build: {status}")
        for n in notes or []:
            self.out.append(f"Note:     {n}")
        if not files:
            self.missing.append(name)
            self.out += ["", f"Licence text: {NOT_FOUND}."]
            if notice:
                self.out += ["Copyright/licence notice from the source:", "", notice]
            return
        for f in files:
            rel = os.path.relpath(f, base) if base else f.name
            self.out += ["", f"--- Licence text: {rel} ---", "", read(f).rstrip()]


def map_paths(map_text):
    paths = set(re.findall(r"(/[^\s()]+?\.a)\(", map_text))
    paths |= set(re.findall(r"([^\s()]+?\.o)\b", map_text))
    return paths


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("-e", "--env", default="apollo_mled1")
    ap.add_argument("-d", "--project-dir", default=".")
    ap.add_argument("-o", "--output", default="THIRD_PARTY_NOTICES.txt")
    args = ap.parse_args()

    root = Path(args.project_dir).resolve()
    build = root / ".pio" / "build" / args.env
    libdeps = root / ".pio" / "libdeps" / args.env
    map_file = build / "firmware.map"
    if not map_file.is_file():
        sys.exit(f"{map_file} not found: run `pio run -e {args.env}` first")
    map_text = read(map_file)
    linked = map_paths(map_text)

    def build_status(dirname):
        # Archive lib<name>.a or loose objects under lib<hash>/<name>/
        pat = re.compile(rf"/lib[0-9a-f]{{3}}/(lib{re.escape(dirname)}\.a|{re.escape(dirname)}/)")
        if any(pat.search(p) for p in linked):
            return "linked (found in firmware.map)"
        return "not in firmware.map (header-only or unused); listed to be safe"

    pkg = json.loads(read(root / "package.json"))
    commit = os.environ.get("GITHUB_SHA") or git(root, "rev-parse", "HEAD") or "unknown"

    n = Notices()
    n.out += [
        "THIRD-PARTY NOTICES",
        "",
        f"Apollo MLED-1 firmware {pkg.get('version', '?')} (PlatformIO env {args.env}, commit {commit})",
        f"Generated {datetime.datetime.now(datetime.timezone.utc):%Y-%m-%d %H:%M} UTC by apollo/third_party_notices.py",
        "",
        "This firmware is a modified version of WLED, licensed EUPL-1.2 (see LICENSE",
        "and NOTICE in the source). Source: https://github.com/ApolloAutomation/MLED-1",
        "Below are the third-party components built into it, each under its own licence.",
        "'In build' says whether the component's code appears in the linker map.",
    ]

    # 1. PlatformIO libraries
    n.section("PlatformIO libraries", f"From .pio/libdeps/{args.env}.")
    lib_dirnames = set()
    for d in sorted(p for p in libdeps.iterdir() if p.is_dir()) if libdeps.is_dir() else []:
        lib_dirnames.add(d.name)
        m = lib_meta(d)
        files = licence_files(d)
        texts = [read(f) for f in files]
        hdr = None if files else first_header(d)
        notice = header_notice(hdr) if hdr else None
        notes = [f"registry package {m['registry']}"] if m.get("registry") else []
        if d.name != m["name"]:
            notes.append(f"installed as {d.name}")
        n.entry(m["name"], m["version"], licence_label(m["licence"], texts or [notice or ""]),
                m["url"], build_status(d.name), files, notice, notes)

    # 2. Libraries kept in this repository's lib/
    local = sorted(p for p in (root / "lib").iterdir() if p.is_dir()) if (root / "lib").is_dir() else []
    local = [p for p in local if build_status(p.name).startswith("linked")]
    if local:
        n.section("Libraries in this repository's lib/ folder")
        for d in local:
            lib_dirnames.add(d.name)
            m = lib_meta(d)
            files = licence_files(d)
            hdr = None if files else first_header(d)
            notice = header_notice(hdr) if hdr else None
            n.entry(m["name"], m["version"], licence_label(m["licence"], [read(f) for f in files] or [notice or ""]),
                    f"lib/{d.name}", build_status(d.name), files, notice, base=root)

    # 3. Third-party code vendored into the WLED source tree
    deps = root / "wled00" / "src" / "dependencies"
    n.section("Third-party code in wled00/src/dependencies",
              "Vendored by upstream WLED; ships in the WLED source tree.")
    for d in sorted(p for p in deps.iterdir() if p.is_dir()) if deps.is_dir() else []:
        rel = f"wled00/src/dependencies/{d.name}"
        objs = any(f"/src/src/dependencies/{d.name}/" in p for p in linked)
        status = "linked (found in firmware.map)" if objs else "no objects in firmware.map (header-only or unused)"
        files = licence_files(d)
        hdr = first_header(d)
        notice = header_notice(hdr) if hdr else None
        m = lib_meta(d)
        name = d.name if m["name"] == d.name else f"{m['name']} ({d.name})"
        notes = [f"source notice in {hdr.relative_to(root)}"] if hdr and files else []
        if not files and not notice:
            notes.append("no third-party notice found; likely WLED's own code (EUPL-1.2)")
        n.entry(name, m["version"], licence_label(None, [read(f) for f in files] + [notice or ""]),
                rel, status, files, None if files else notice, notes=notes, base=root)

    # 4. Arduino-ESP32 framework, ESP-IDF and toolchain runtime
    archives = sorted(p for p in linked if p.endswith(".a"))
    fw_root = next((re.match(r"(.*/framework-arduinoespressif32[^/]*)/", p).group(1)
                    for p in archives if "/framework-arduinoespressif32" in p), None)
    tc_root = next((re.match(r"(.*/toolchain-xtensa[^/]*)/", p).group(1)
                    for p in archives if "/toolchain-xtensa" in p), None)

    n.section("Platform: Arduino-ESP32, ESP-IDF and toolchain runtime")
    if fw_root:
        fw = Path(fw_root)
        fpkg = json.loads(read(fw / "package.json")) if (fw / "package.json").is_file() else {}
        fw_libs = sorted({m.group(1) for p in linked
                          for m in [re.search(r"/lib[0-9a-f]{3}/(?:lib)?([^/]+?)(?:\.a)?(?:/|$)", p)]
                          if m and m.group(1) not in lib_dirnames and m.group(1) != "audioreactive"})
        top = licence_files(fw)
        files = top + sorted(p for p in fw.glob("cores/esp32/**/*") if p.is_file() and LICENCE_FILE_RE.match(p.name))
        repo = (fpkg.get("repository") or {}).get("url")
        notes = [f"bundled libraries linked: {', '.join(fw_libs) or 'none'}"]
        if not top:
            n.missing.append("Arduino core for ESP32 (top-level licence)")
            notes.append(f"core itself: {NOT_FOUND} in the package; texts below are bundled parts")
        n.entry("Arduino core for ESP32 (framework-arduinoespressif32)", fpkg.get("version"),
                licence_label(fpkg.get("license"), [read(f) for f in top]),
                repo, "linked (libFrameworkArduino.a and bundled libraries in firmware.map)",
                files, notes=notes, base=fw)

        versions = fw / "tools" / "sdk" / "versions.txt"
        idf_ver = next((l.split(":", 1)[1].strip() for l in read(versions).splitlines()
                        if l.startswith("esp-idf:")), None) if versions.is_file() else None
        sdk_libs = sorted({re.search(r"/lib([^/]+)\.a$", p).group(1) for p in archives
                           if p.startswith(fw_root + "/tools/sdk/")})
        notes = [f"linked component archives: {', '.join(sdk_libs)}"]
        notes += [f"{k}: {v}" for k, v in IDF_THIRD_PARTY.items() if k in sdk_libs]
        blobs = sorted(IDF_BLOBS & set(sdk_libs))
        if blobs:
            notes.append(f"Espressif binary-only libraries: {', '.join(blobs)} (see ESP-IDF COPYRIGHT.rst)")
        notes.append("component licences above are from ESP-IDF v4.4 COPYRIGHT.rst; verify")
        idf_files = licence_files(fw / "tools" / "sdk")
        n.entry("ESP-IDF (precompiled in framework-arduinoespressif32/tools/sdk)", idf_ver,
                "Apache-2.0 (ESP-IDF); bundled components keep their own licences",
                "https://github.com/espressif/esp-idf/blob/release/v4.4/COPYRIGHT.rst",
                "linked (component archives in firmware.map)", idf_files, notes=notes, base=fw)
    else:
        n.out += ["", "Arduino-ESP32 framework not found in firmware.map; check the build."]

    if tc_root:
        tc = Path(tc_root)
        tpkg = json.loads(read(tc / "package.json")) if (tc / "package.json").is_file() else {}
        rt = sorted({Path(p).name for p in archives if p.startswith(tc_root + "/")})
        files = [tc / f for f in TOOLCHAIN_LICENCES if (tc / f).is_file()]
        n.entry("GCC runtime and newlib C library (toolchain-xtensa-esp32)", tpkg.get("version"),
                "libgcc/libstdc++: GPL-3.0 with GCC Runtime Library Exception; newlib: BSD-style and others",
                None, f"linked: {', '.join(rt)}", files, base=tc)

    # 5. Web UI
    n.section("Web UI JavaScript", "Bundled into the firmware's web pages by tools/cdata.js.")
    for name, rel, url in WEB_UI_JS:
        f = root / rel
        if not f.is_file():
            continue
        notice = header_notice(f, max_lines=40)
        ver = re.search(r"v(\d+\.\d+\.\d+)", notice or "")
        n.entry(name, ver.group(1) if ver else None, licence_label(None, [notice or ""]), url,
                f"bundled ({rel})", [], notice)

    n.out += ["", RULE, f"{n.count} components listed.", ""]
    if n.missing:
        n.out += [f"Components with {NOT_FOUND} (text above is the source notice, if any):"]
        n.out += [f"  - {m}" for m in n.missing]
        n.out += [""]

    Path(args.output).write_text("\n".join(n.out) + "\n", encoding="utf-8")
    print(f"wrote {args.output}: {n.count} components, {len(n.missing)} without a licence file")


if __name__ == "__main__":
    main()
