"""V03/V04. Exercise the actual V7 builder and httpx serialization with an in-process transport only."""

import asyncio
import base64
import hashlib
import json
import os
import runpy
from dataclasses import replace
from pathlib import Path
from tempfile import mkdtemp
from unittest.mock import patch

import httpx

from gamingcreator.application.providers import CancellationContext, VisionRequest
from gamingcreator.domain.models import EvidenceReference
from gamingcreator.domain.time import SourceInstant
from gamingcreator.infrastructure import deepseek_vision as v
from gamingcreator.infrastructure.http_transport import HttpxVisionTransport

old = runpy.run_path(str(Path(__file__).with_name("compare-shot-ocr.py")))
lib = runpy.run_path(str(Path(__file__).with_name("probe-shot-library.py")))
sha = lib["sha"]


def evidence(root, cuts, variant):
    file = root / (variant + ".json")
    assert sha(file) == file.with_suffix(".json.sha256").read_text()
    rows = json.loads(file.read_bytes())["rows"]
    for run in old["RUNS"]:
        manifest = Path(cuts[run]["manifest"])
        data = json.loads(manifest.read_bytes())
        media = data["media"]
        records = [r for r in rows if r["id"].startswith(run)]
        items = []
        for i, (row, x) in enumerate(zip(records, data["images"][:45], strict=True)):
            assert (
                row["source"] == media["sha256"]
                and row["id"] == x["evidenceId"]
                and row["time"] == x["sourceUs"]
            )
            assert row["parent"] == x["sha256"] == sha(manifest.parent / x["path"])
            path = (
                manifest.parent / x["path"]
                if variant == "native"
                else root / run / variant / f"{i + 1:03d}.jpg"
            )
            assert path.stat().st_size == row["bytes"] and sha(path) == row["sha"]
            items.append(
                EvidenceReference(
                    row["id"],
                    media["mediaId"],
                    "image",
                    SourceInstant(row["time"], media["durationUs"]),
                    path,
                    row["sha"],
                    data["transformVersion"] if variant == "native" else "v03-" + variant,
                )
            )
        yield run, items


def request(items, edges):
    return VisionRequest(
        items[0].evidence_id.split(":")[0],
        tuple(items),
        v.PROMPT_VERSION_V7,
        v.SCHEMA_VERSION_V7,
        4096,
        shot_edges_us=tuple(edges),
    )


def payload(req):
    body = v._payload(req, CancellationContext(req.run_id, 60))
    v.configure_output(body, len(req.evidence), qwen=False)
    return body


def check(raw, req):
    obj = json.loads(raw)
    assert (
        obj["tool_choice"]["function"]["name"] == "save_observations"
        and obj["tools"][0]["function"]["strict"] is True
    )
    blocks = obj["messages"][1]["content"]
    assert len(blocks) == 2 * len(req.evidence)
    binary = encoded = 0
    results = []
    for i, ref in enumerate(req.evidence):
        label, image = blocks[2 * i : 2 * i + 2]
        us = ref.source_time.time_us
        cut = i == 0 or any(
            req.evidence[i - 1].source_time.time_us < edge <= us for edge in req.shot_edges_us
        )
        assert label == dict(type="text", text=("新镜头 " if cut else "") + f"f{i}")
        assert image["type"] == "image_url" and image["image_url"]["detail"] == "original"
        prefix, b64 = image["image_url"]["url"].split(",", 1)
        assert prefix == "data:image/jpeg;base64"
        data = base64.b64decode(b64, validate=True)
        assert (
            hashlib.sha256(data).hexdigest() == ref.sha256
            and data == ref.artifact_path.read_bytes()
        )
        binary += len(data)
        encoded += len(b64)
        results.append(
            dict(
                index=i, cut=cut, us=us, width=v._jpeg_width(data), sha=ref.sha256, bytes=len(data)
            )
        )
    return dict(
        bodyBytes=len(raw),
        jpeg=binary,
        base64=encoded,
        overhead=len(raw) - encoded,
        bodySha=hashlib.sha256(raw).hexdigest(),
        images=results,
    )


async def capture(req):
    result = []

    async def handler(http):
        assert http.method == "POST" and http.url.path == "/beta/chat/completions"
        raw = await http.aread()
        assert int(http.headers["Content-Length"]) == len(raw)
        result.append(check(raw, req))
        return httpx.Response(200, json={})

    transport = HttpxVisionTransport(httpx.MockTransport(handler))
    with patch.dict(os.environ, {"DEEPSEEK_API_KEY": "offline-placeholder"}):
        await transport.post(payload(req), 10)
    assert len(result) == 1
    return result[0]


def controls(first, second, edges):
    crop = replace(second[0], evidence_id=first[0].evidence_id.rsplit(":", 1)[0] + ":999999")
    tests = {
        "sameTime": [first[0], crop],
        "reverse": first[:3][::-1],
        "ten": first[:10],
        "damagedIdentity": [replace(first[0], sha256="0" * 64)],
    }
    reasons = {}
    for k, items in tests.items():
        try:
            payload(request(items, edges))
        except v._SchemaError as exc:
            reasons[k] = str(exc) or "schema"
        else:
            raise AssertionError(k)
    return reasons


async def main():
    root = old["OUT"]
    source = root.parent.parent / "observations/cuts.json"
    cuts = json.loads(source.read_bytes())
    native = dict(evidence(root, cuts, "native"))
    crop = dict(evidence(root, cuts, "display1"))
    issues = {k: controls(native[k], crop[k], cuts[k]["edges"]) for k in native}
    print(issues["005ca06"])
    cases = {}
    for variant in old["VARIANTS"]:
        docs = (
            native
            if variant == "native"
            else crop
            if variant == "display1"
            else dict(evidence(root, cuts, variant))
        )
        for count in (3, 5, 9) if variant == "native" else (5,):
            batches = []
            for run, images in docs.items():
                for i in range(0, len(images), count):
                    req = request(images[i : i + count], cuts[run]["edges"])
                    batches.append(dict(run=run, offset=i, **await capture(req)))
            key = f"{variant}-{count}"
            cases[key] = dict(manifest=sha(root / (variant + ".json")), batches=batches)
            print(
                key,
                len(batches),
                *[sum(b[x] for b in batches) for x in ("jpeg", "base64", "bodyBytes", "overhead")],
                max(b["bodyBytes"] for b in batches),
            )
    out = Path(mkdtemp(dir=root.parent, prefix="transport-"))
    lib["save"](
        out / "audit.json",
        dict(
            schemaVersion=1,
            cuts=sha(source),
            prompt=v.vision_prompt_fingerprint(v.PROMPT_VERSION_V7),
            cases=cases,
            controls=issues,
        ),
    )
    print(out)


if __name__ == "__main__":
    asyncio.run(main())
