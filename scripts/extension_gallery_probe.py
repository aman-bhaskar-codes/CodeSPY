#!/usr/bin/env python3
"""Probe: can the VS Code server install an extension from a custom gallery (EX-0)? A stub gallery on :8765 that serves one
generated extension, `codespy.hello-probe`, in the Marketplace wire format. See docs/acceptance/extension-gallery.md for how to run it.

    python3 scripts/extension_gallery_probe.py        # then run the server CLI with a product.json that points at it
"""

# ruff: noqa: SIM115
import json
import os
import zipfile
from http.server import BaseHTTPRequestHandler, HTTPServer

PKG = {
    "name": "hello-probe",
    "publisher": "codespy",
    "version": "1.0.0",
    "engines": {"vscode": "^1.100.0"},
    "displayName": "Hello Probe",
    "description": "gallery probe",
    "categories": ["Other"],
}
MANIFEST = (
    '<?xml version="1.0" encoding="utf-8"?><PackageManifest Version="2.0.0" xmlns="http://schemas.microsoft.com/developer/vsx-schema/2011">'
    '<Metadata><Identity Language="en-US" Id="hello-probe" Version="1.0.0" Publisher="codespy"/><DisplayName>Hello Probe</DisplayName>'
    '<Description>gallery probe</Description></Metadata><Installation><InstallationTarget Id="Microsoft.VisualStudio.Code"/></Installation>'
    '<Assets><Asset Type="Microsoft.VisualStudio.Code.Manifest" Path="extension/package.json" Addressable="true"/></Assets></PackageManifest>'
)
TYPES = (
    '<?xml version="1.0" encoding="utf-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/Content-Types">'
    '<Default Extension=".json" ContentType="application/json"/><Default Extension=".vsixmanifest" ContentType="text/xml"/></Types>'
)
os.makedirs("work/gallery-probe", exist_ok=True)
with zipfile.ZipFile("work/gallery-probe/hello-probe.vsix", "w") as z:
    z.writestr("[Content_Types].xml", TYPES)
    z.writestr("extension.vsixmanifest", MANIFEST)
    z.writestr("extension/package.json", json.dumps(PKG))
json.dump(PKG, open("work/gallery-probe/package.json", "w"))
B = "http://host.docker.internal:8765"


class H(BaseHTTPRequestHandler):
    def log_message(self, f, *a):
        print("GALLERY", self.command, self.path, flush=True)

    def do_POST(self):
        n = int(self.headers.get("content-length", 0))
        body = self.rfile.read(n)
        print("QUERY", body[:300], flush=True)
        ext = {
            "extensionId": "1",
            "extensionName": "hello-probe",
            "displayName": "Hello Probe",
            "shortDescription": "gallery probe",
            "flags": "validated",
            "publisher": {
                "publisherId": "p",
                "publisherName": "codespy",
                "displayName": "codespy",
                "flags": "verified",
            },
            "versions": [
                {
                    "version": "1.0.0",
                    "assetUri": B + "/assets",
                    "fallbackAssetUri": B + "/assets",
                    "flags": "validated",
                    "lastUpdated": "2026-12-01T00:00:00Z",
                    "files": [
                        {
                            "assetType": "Microsoft.VisualStudio.Services.VSIXPackage",
                            "source": B + "/vsix",
                        },
                        {
                            "assetType": "Microsoft.VisualStudio.Code.Manifest",
                            "source": B + "/manifest",
                        },
                    ],
                    "properties": [],
                }
            ],
            "statistics": [],
            "categories": ["Other"],
            "tags": [],
        }
        out = json.dumps(
            {
                "results": [
                    {
                        "extensions": [ext],
                        "resultMetadata": [
                            {
                                "metadataType": "ResultCount",
                                "metadataItems": [{"name": "TotalCount", "count": 1}],
                            }
                        ],
                    }
                ]
            }
        ).encode()
        self.send_response(200)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    def do_GET(self):
        if self.path.startswith("/control"):
            d = b"{}"
            self.send_response(200)
            self.send_header("content-length", "2")
            self.end_headers()
            self.wfile.write(d)
            return
        p = (
            "work/gallery-probe/hello-probe.vsix"
            if self.path.split("?")[0].endswith("VSIXPackage")
            else "work/gallery-probe/package.json"
            if self.path.endswith("Code.Manifest")
            else None
        )
        if not p:
            self.send_response(404)
            self.end_headers()
            return
        d = open(p, "rb").read()
        self.send_response(200)
        self.send_header("content-length", str(len(d)))
        self.end_headers()
        self.wfile.write(d)


HTTPServer(("0.0.0.0", 8765), H).serve_forever()
