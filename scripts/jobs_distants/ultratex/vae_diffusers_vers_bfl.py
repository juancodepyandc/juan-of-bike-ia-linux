"""Convertit la VAE FLUX.2 au format diffusers (ComfyUI) vers le format BFL attendu par UltraTex, avec chargement strict."""
import re, sys, torch
from safetensors.torch import load_file, save_file
src, dst = sys.argv[1], sys.argv[2]
sd = load_file(src); out = {}
for k, v in sd.items():
    n = k
    if k.startswith(("quant_conv", "post_quant_conv")):
        n = ("encoder." if k.startswith("quant") else "decoder.") + k
    n = n.replace("conv_norm_out", "norm_out").replace("conv_shortcut", "nin_shortcut")
    n = re.sub(r"down_blocks\.(\d+)\.resnets\.(\d+)", r"down.\1.block.\2", n)
    n = re.sub(r"down_blocks\.(\d+)\.downsamplers\.0", r"down.\1.downsample", n)
    m = re.match(r"decoder\.up_blocks\.(\d+)\.(.*)", n)
    if m:
        i = 3 - int(m.group(1)); rest = m.group(2)
        rest = re.sub(r"resnets\.(\d+)", r"block.\1", rest).replace("upsamplers.0", "upsample")
        n = "decoder.up.%d.%s" % (i, rest)
    n = re.sub(r"mid_block\.resnets\.(\d+)", lambda x: "mid.block_%d" % (int(x.group(1)) + 1), n)
    n = n.replace("mid_block.attentions.0.group_norm", "mid.attn_1.norm")
    for a, b in (("to_q", "q"), ("to_k", "k"), ("to_v", "v"), ("to_out.0", "proj_out")):
        n = n.replace("mid_block.attentions.0." + a, "mid.attn_1." + b)
    if re.search(r"attn_1\.(q|k|v|proj_out)\.weight$", n) and v.dim() == 2:
        v = v[:, :, None, None]
    out[n] = v.contiguous()
sys.path.insert(0, sys.argv[3])
from ultratex.backbones.flux2.autoencoder import AutoEncoder, AutoEncoderParams
with torch.device("meta"):
    ae = AutoEncoder(AutoEncoderParams())
ae.load_state_dict(out, strict=True, assign=True)
for k, p in ae.state_dict().items():
    assert p.shape == out[k].shape, k
save_file(out, dst); print("strict OK", len(out), "tenseurs ->", dst)
