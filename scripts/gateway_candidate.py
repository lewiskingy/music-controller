"""Build and check the Atlas v1 descriptor for a tested gateway image."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys

SOURCE = "lewiskingy/music-controller"
SERVICE = "music-controller-gateway"
IMAGE = f"ghcr.io/lewiskingy/{SERVICE}"
WORKFLOW = f"{SOURCE}/.github/workflows/gateway.yml"
REF = "refs/heads/main"
MANIFEST = "gateway-release.json"
BUNDLE = "gateway-provenance.json"


def descriptor(commit, digest, bundle):
    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise ValueError("Expected full source commit")
    if not re.fullmatch(r"sha256:[0-9a-f]{64}", digest):
        raise ValueError("Expected platform manifest digest")
    if not bundle:
        raise ValueError("Missing image attestation")
    return {
        "version": 1, "app": "music-controller", "configSchema": "gateway-v1",
        "source": {"repository": SOURCE, "commit": commit},
        "provenance": {
            "producer": {"kind": "github-actions", "identity": f"{WORKFLOW}@{REF}"},
            "attestationDigest": "sha256:" + hashlib.sha256(bundle).hexdigest(),
        },
        "migration": "none", "rollback": "previous-release",
        "services": {SERVICE: {
            "repository": IMAGE, "digest": digest, "platform": "linux/amd64",
            "readiness": {"port": 8080, "path": "/health"},
        }},
    }


def encode(commit, digest, directory):
    bundle = (directory / BUNDLE).read_bytes()
    return json.dumps(descriptor(commit, digest, bundle), indent=2) + "\n"


def verify(commit, directory):
    text = (directory / MANIFEST).read_text()
    digest = json.loads(text)["services"][SERVICE]["digest"]
    if text != encode(commit, digest, directory):
        raise ValueError("Gateway descriptor differs from the expected commit, policy or bundle")
    image = f"{IMAGE}@{digest}"
    subprocess.run([
        "gh", "attestation", "verify", f"oci://{image}", "--repo", SOURCE,
        "--bundle", str(directory / BUNDLE), "--signer-workflow", WORKFLOW,
        "--source-ref", REF, "--source-digest", commit, "--deny-self-hosted-runners",
    ], check=True, stdout=sys.stderr)
    return image


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("commit")
    parser.add_argument("directory", type=Path)
    parser.add_argument("--create", metavar="DIGEST")
    args = parser.parse_args()
    if args.create:
        (args.directory / MANIFEST).write_text(encode(args.commit, args.create, args.directory))
    else:
        print(verify(args.commit, args.directory))
