#!/usr/bin/env python3
"""Regression & acceptance tests for AuroraIA Image Module reference fidelity, aspect preservation, routing, and CPU cutout."""

from __future__ import annotations

import base64
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from PIL import Image, ImageDraw

REPO_ROOT = Path(__file__).resolve().parent.parent
APP_DIR = REPO_ROOT / "application"
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))


def _run_node_script(script: str) -> dict:
    """Execute an ESM snippet against AuroraIA TypeScript/MJS sources and parse trailing JSON stdout."""
    proc = subprocess.run(
        ["node", "--experimental-strip-types", "--input-type=module", "-e", script],
        cwd=str(APP_DIR),
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    if proc.returncode != 0:
        raise AssertionError(
            "Node runner failed (rc="
            + str(proc.returncode)
            + ")\nSTDOUT:\n"
            + proc.stdout
            + "\nSTDERR:\n"
            + proc.stderr
        )
    lines = [line for line in proc.stdout.splitlines() if line.strip()]
    if not lines:
        raise AssertionError("Node runner produced no output; stderr: " + proc.stderr)
    return json.loads(lines[-1])


class TestAspectPreservationWorkflows(unittest.TestCase):
    """Verify aspect-ratio math and zero cropping/stretching across ComfyUI workflows and CLI."""

    def test_compute_aspect_preserving_flux_dims(self) -> None:
        script = """
import { computeAspectPreservingFluxDims, detectPromptExplicitAspectDims } from './src/utils/fluxWorkflow.ts';
const portrait = computeAspectPreservingFluxDims(462, 680);
const landscape = computeAspectPreservingFluxDims(1920, 1080);
const square = computeAspectPreservingFluxDims(1000, 1000);
const promptWide = detectPromptExplicitAspectDims('paysage en 16:9 cinematique');
const promptNone = detectPromptExplicitAspectDims('reproduis fidelement cette photo');
console.log(JSON.stringify({ portrait, landscape, square, promptWide, promptNone }));
"""
        res = _run_node_script(script)

        portrait = res["portrait"]
        self.assertEqual(portrait, {"width": 848, "height": 1248})
        self.assertEqual(portrait["width"] % 16, 0)
        self.assertEqual(portrait["height"] % 16, 0)
        src_ratio = 462 / 680
        out_ratio = portrait["width"] / portrait["height"]
        self.assertLess(abs(out_ratio - src_ratio) / src_ratio, 0.015)

        landscape = res["landscape"]
        self.assertEqual(landscape, {"width": 1360, "height": 768})
        self.assertEqual(landscape["width"] % 16, 0)
        self.assertEqual(landscape["height"] % 16, 0)
        l_src = 1920 / 1080
        l_out = landscape["width"] / landscape["height"]
        self.assertLess(abs(l_out - l_src) / l_src, 0.015)

        square = res["square"]
        self.assertEqual(square["width"], 1024)
        self.assertEqual(square["height"], 1024)
        self.assertEqual(res["promptWide"], {"width": 1344, "height": 768})
        self.assertIsNone(res["promptNone"])

    def test_create_flux_workflow_removes_image_scale_and_keeps_identity(self) -> None:
        script = """
import { createFluxWorkflow } from './src/utils/fluxWorkflow.ts';

const lowDenoiseWf = createFluxWorkflow({
  prompt: 'reproduis fidelement cette photo en haute qualite',
  generationMode: 'replicate',
  width: 1024,
  height: 1024,
  lockOutputDimensions: false,
  referenceImage: {
    filename: 'portrait.png',
    denoise: 0.20,
    naturalWidth: 462,
    naturalHeight: 680,
  },
});

const lockedLowDenoiseWf = createFluxWorkflow({
  prompt: 'reproduis fidelement cette photo',
  generationMode: 'replicate',
  width: 1024,
  height: 1024,
  lockOutputDimensions: true,
  referenceImage: {
    filename: 'portrait.png',
    denoise: 0.20,
    naturalWidth: 462,
    naturalHeight: 680,
  },
});

const restyleDualWf = createFluxWorkflow({
  prompt: 'passe cette photo en style animatique',
  generationMode: 'restyle',
  width: 1024,
  height: 1024,
  lockOutputDimensions: false,
  referenceImage: {
    filename: 'portrait.png',
    denoise: 0.74,
    naturalWidth: 462,
    naturalHeight: 680,
  },
  referenceImage2: {
    filename: 'ref2.png',
  },
});

console.log(JSON.stringify({ lowDenoiseWf, lockedLowDenoiseWf, restyleDualWf }));
"""
        res = _run_node_script(script)

        for label, wf in res.items():
            image_scale_nodes = [
                (nid, node)
                for nid, node in wf.items()
                if node.get("class_type") == "ImageScale"
            ]
            self.assertEqual(
                image_scale_nodes,
                [],
                "Found forbidden destructive ImageScale node in " + label + ": " + repr(image_scale_nodes),
            )

            total_px_nodes = [
                node for node in wf.values() if node.get("class_type") == "ImageScaleToTotalPixels"
            ]
            self.assertGreaterEqual(len(total_px_nodes), 1, "Missing ImageScaleToTotalPixels in " + label)
            for node in total_px_nodes:
                inputs = node.get("inputs", {})
                self.assertEqual(inputs.get("upscale_method"), "lanczos")
                self.assertEqual(inputs.get("resolution_steps"), 16)
                self.assertGreaterEqual(float(inputs.get("megapixels", 0.0)), 0.60)

            msf_nodes = [n for n in wf.values() if n.get("class_type") == "ModelSamplingFlux"]
            self.assertGreaterEqual(len(msf_nodes), 1)
            for msf in msf_nodes:
                self.assertEqual(msf["inputs"]["width"], 848)
                self.assertEqual(msf["inputs"]["height"], 1248)

        # In restyle dual-reference mode, both references use ImageScaleToTotalPixels and ReferenceLatent remains attached.
        restyle = res["restyleDualWf"]
        restyle_px_nodes = [
            n for n in restyle.values() if n.get("class_type") == "ImageScaleToTotalPixels"
        ]
        self.assertGreaterEqual(len(restyle_px_nodes), 2)
        ref_latent_nodes = [n for n in restyle.values() if n.get("class_type") == "ReferenceLatent"]
        self.assertGreaterEqual(len(ref_latent_nodes), 1)

        # When referenceDenoise < 0.30, SamplerCustomAdvanced consumes direct VAEEncode latent (aligned to 848x1248).
        low_wf = res["lowDenoiseWf"]
        ksamplers = [
            n for n in low_wf.values()
            if n.get("class_type") in ("SamplerCustomAdvanced", "KSampler", "KSamplerAdvanced")
        ]
        self.assertGreaterEqual(len(ksamplers), 1)
        latent_ref = ksamplers[0]["inputs"].get("latent_image")
        self.assertIsInstance(latent_ref, list)
        latent_node = low_wf.get(str(latent_ref[0]), {})
        self.assertEqual(latent_node.get("class_type"), "VAEEncode")

    def test_create_flux_kontext_workflow_aligns_to_reference_ratio(self) -> None:
        script = """
import { createFluxKontextWorkflow } from './src/utils/fluxKontextWorkflow.ts';

const autoAligned = createFluxKontextWorkflow({
  instruction: 'add a blue scarf',
  referenceFilename: 'portrait.png',
  unetName: 'flux1-kontext-dev.gguf',
  width: 1024,
  height: 1024,
  referenceNaturalWidth: 462,
  referenceNaturalHeight: 680,
});

const forcedDims = createFluxKontextWorkflow({
  instruction: 'extend into cinematic banner',
  referenceFilename: 'portrait.png',
  unetName: 'flux1-kontext-dev.gguf',
  width: 1344,
  height: 768,
  referenceNaturalWidth: 462,
  referenceNaturalHeight: 680,
  forceTargetDimensions: true,
});

console.log(JSON.stringify({ autoAligned, forcedDims }));
"""
        res = _run_node_script(script)

        auto_wf = res["autoAligned"]
        self.assertEqual(auto_wf["3"]["inputs"]["width"], 848)
        self.assertEqual(auto_wf["3"]["inputs"]["height"], 1248)
        self.assertEqual(auto_wf["11"]["inputs"]["width"], 848)
        self.assertEqual(auto_wf["11"]["inputs"]["height"], 1248)

        forced_wf = res["forcedDims"]
        self.assertEqual(forced_wf["3"]["inputs"]["width"], 1344)
        self.assertEqual(forced_wf["3"]["inputs"]["height"], 768)
        self.assertEqual(forced_wf["11"]["inputs"]["width"], 1344)
        self.assertEqual(forced_wf["11"]["inputs"]["height"], 768)

    def test_read_image_file_natural_dims_from_image_cli(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            png_path = root / "portrait.png"
            jpg_path = root / "landscape.jpg"
            webp_path = root / "vertical.webp"
            Image.new("RGB", (462, 680), (180, 120, 90)).save(png_path, format="PNG")
            Image.new("RGB", (1920, 1080), (90, 140, 200)).save(jpg_path, format="JPEG", quality=85)
            Image.new("RGB", (800, 1200), (60, 180, 110)).save(webp_path, format="WEBP")

            payload = json.dumps({
                "png": str(png_path),
                "jpg": str(jpg_path),
                "webp": str(webp_path),
            })
            script = (
                "import { readImageFileNaturalDims } from './scripts/image_cli.mjs';\n"
                "const paths = "
                + payload
                + ";\n"
                "console.log(JSON.stringify({\n"
                "  png: readImageFileNaturalDims(paths.png),\n"
                "  jpg: readImageFileNaturalDims(paths.jpg),\n"
                "  webp: readImageFileNaturalDims(paths.webp),\n"
                "}));\n"
            )
            res = _run_node_script(script)
            self.assertEqual(res["png"], {"width": 462, "height": 680})
            self.assertEqual(res["jpg"], {"width": 1920, "height": 1080})
            self.assertEqual(res["webp"], {"width": 800, "height": 1200})


class TestPromptIntentAndFidelity(unittest.TestCase):
    """Verify intent classification, cutout detection, and prompt fidelity locks."""

    def test_parse_image_intent_classification_and_cutout(self) -> None:
        script = """
import { parseImageIntent } from './src/utils/imagePromptParser.ts';
const cases = {
  replicate_ref: parseImageIntent('reproduis fidèlement cette photo en haute qualité', { hasReference: true }),
  restyle_photo: parseImageIntent('transforme cette image en photo réaliste', { hasReference: true }),
  restyle_anim: parseImageIntent('passe cette photo en style animatique', { hasReference: true }),
  pure_cutout_ref: parseImageIntent('détoure cette photo en png transparent', { hasReference: true }),
  add_and_cutout: parseImageIntent('ajoute-lui un chapeau et détoure-le', { hasReference: true }),
  remove_and_cutout: parseImageIntent('enlève-lui son chapeau et détoure-le', { hasReference: true }),
  create_and_cutout: parseImageIntent('un chat astronaute fond transparent', { hasReference: false }),
};
console.log(JSON.stringify(cases));
"""
        res = _run_node_script(script)

        self.assertEqual(res["replicate_ref"]["editMode"], "replicate")
        self.assertFalse(bool(res["replicate_ref"].get("wantsCutout")))

        self.assertEqual(res["restyle_photo"]["editMode"], "restyle")
        self.assertEqual(res["restyle_anim"]["editMode"], "restyle")

        pure_cut = res["pure_cutout_ref"]
        self.assertEqual(pure_cut["editMode"], "replicate")
        self.assertTrue(pure_cut.get("wantsCutout"))
        self.assertEqual(pure_cut.get("removals"), [])

        add_cut = res["add_and_cutout"]
        self.assertEqual(add_cut["editMode"], "add_element")
        self.assertTrue(add_cut.get("wantsCutout"))
        self.assertTrue(any("chapeau" in item.lower() for item in add_cut.get("additions", [])))

        rem_cut = res["remove_and_cutout"]
        self.assertEqual(rem_cut["editMode"], "remove_element")
        self.assertTrue(rem_cut.get("wantsCutout"))
        self.assertTrue(any("chapeau" in item.lower() for item in rem_cut.get("removals", [])))

        crt_cut = res["create_and_cutout"]
        self.assertEqual(crt_cut["editMode"], "create")
        self.assertTrue(crt_cut.get("wantsCutout"))
        self.assertEqual(crt_cut.get("removals"), [])

    def test_expand_prompt_builder_replicate_and_edit_contracts(self) -> None:
        script = """
import { expandHumanImagePromptWithAI } from './src/services/imagePromptBuilder.ts';

const capturedLlmPrompts = {};

const repWithLlm = await expandHumanImagePromptWithAI('reproduis fidèlement cette photo en haute qualité', {
  hasReference: true,
  generationMode: 'replicate',
  generateText: async (prompt) => {
    capturedLlmPrompts.replicate = prompt;
    return 'Faithful high-definition reproduction preserving exact face, markings, garments, pose, and original background.';
  },
});

const repFallback = await expandHumanImagePromptWithAI('reproduis fidèlement cette photo', {
  hasReference: true,
  generationMode: 'replicate',
});

const editWithLlm = await expandHumanImagePromptWithAI('ajoute-lui un chapeau rouge', {
  hasReference: true,
  generationMode: 'edit',
  generateText: async (prompt) => {
    capturedLlmPrompts.edit = prompt;
    return 'Keep exact subject identity, pose, outfit, and background unchanged; add a red hat on top of the head.';
  },
});

console.log(JSON.stringify({ capturedLlmPrompts, repWithLlm, repFallback, editWithLlm }));
"""
        res = _run_node_script(script)

        rep_llm_prompt = res["capturedLlmPrompts"]["replicate"]
        self.assertNotIn("build a coherent, rich surrounding environment", rep_llm_prompt)
        self.assertNotIn("FIDEL CASTRO", rep_llm_prompt.upper())
        self.assertIn("FAITHFUL REPRODUCTION LOCK", rep_llm_prompt.upper())
        self.assertIn("ORIGINAL BACKGROUND", rep_llm_prompt.upper())
        self.assertIn("NEVER INVENT A NEW SCENERY", rep_llm_prompt.upper())

        rep_fallback = res["repFallback"]["expandedPrompt"]
        self.assertNotIn("build a coherent, rich surrounding environment", rep_fallback)
        self.assertTrue(
            "EXACT IDENTITY" in rep_fallback.upper() or "FIDEL" in rep_fallback.upper(),
            "Unexpected replicate fallback: " + rep_fallback,
        )

        edit_llm_prompt = res["capturedLlmPrompts"]["edit"]
        self.assertIn("UNCHANGED IDENTITY & ATTRIBUTES LOCK", edit_llm_prompt)
        self.assertIn("EXPLICIT DELTA", edit_llm_prompt)


class TestRoutingAlignmentAndCutout(unittest.TestCase):
    """Verify UI/CLI workflow routing alignment and live CPU /api/image/cutout endpoint."""

    def test_routing_and_auto_ref_contracts(self) -> None:
        hook_src = (APP_DIR / "src" / "hooks" / "useImageViewLogic.ts").read_text(encoding="utf-8")
        cli_src = (APP_DIR / "scripts" / "image_cli.mjs").read_text(encoding="utf-8")

        self.assertIn("'auto_ref'", hook_src)
        self.assertIn("readImageBlobDimensions", hook_src)
        self.assertIn("isPureReplicateOrGlobalRestyle", hook_src)
        self.assertIn("requestCutoutBlob", hook_src)

        self.assertIn("computeAspectPreservingFluxDims", cli_src)
        self.assertIn("readImageFileNaturalDims", cli_src)
        self.assertIn("isPureReplicateOrGlobalRestyle", cli_src)
        self.assertIn("runCpuCutoutOnBuffer", cli_src)

    def test_api_image_cutout_live_flask(self) -> None:
        # Le détourage réel passe par rembg (onnxruntime et un modèle téléchargé) : dépendance lourde du poste.
        import importlib.util
        if importlib.util.find_spec("rembg") is None:
            self.skipTest("dépendance lourde absente sur cette machine : rembg")
        import bridge_server
        from routes.asset_bp_routes import asset_bp

        if "asset_bp" not in bridge_server.app.blueprints:
            bridge_server.app.register_blueprint(asset_bp)

        # Build a clean synthetic subject image (centered blue square over bright studio backdrop)
        img = Image.new("RGB", (128, 128), (240, 240, 240))
        draw = ImageDraw.Draw(img)
        draw.rectangle([34, 24, 94, 108], fill=(30, 80, 190))
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        data_url = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")

        client = bridge_server.app.test_client()
        resp = client.post(
            "/api/image/cutout",
            json={"data_url": data_url, "prompt": "détoure ce sujet en png transparent"},
        )
        self.assertEqual(resp.status_code, 200, resp.get_data(as_text=True))
        payload = resp.get_json()
        self.assertIsInstance(payload, dict)
        self.assertTrue(payload.get("ok"), payload)
        self.assertTrue(payload.get("has_alpha"), payload)
        self.assertEqual(payload.get("width"), 128)
        self.assertEqual(payload.get("height"), 128)

        out_path = Path(str(payload.get("path", "")))
        self.assertTrue(out_path.is_file(), "Cutout output file missing: " + str(out_path))
        try:
            with Image.open(out_path) as out_img:
                self.assertEqual(out_img.mode, "RGBA")
                self.assertEqual(out_img.size, (128, 128))
                alpha_min, alpha_max = out_img.getchannel("A").getextrema()
                self.assertGreater(alpha_max, alpha_min)
        finally:
            if out_path.is_file():
                out_path.unlink()


if __name__ == "__main__":
    unittest.main()
