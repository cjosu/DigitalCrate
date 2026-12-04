"""MERT (m-a-p/MERT-v1-95M), a self-supervised music model: embeddings that capture timbre, pitch, rhythm and
harmony, where CLAP captures what a sound "is" in words.

MERT's repository ships its own model code (trust_remote_code). With its CQT option off, as in v1-95M, that code is
plain HuBERT, so the weights are loaded into transformers' own HubertModel instead: no downloaded code runs, and
torch.load uses weights_only.
"""
REPO = "m-a-p/MERT-v1-95M"
SR = 24000
_m = None


def model():
    global _m
    if _m is None:
        import json
        import torch
        from huggingface_hub import hf_hub_download
        from transformers import HubertConfig, HubertModel
        from .models import DEVICE
        cfg = json.load(open(hf_hub_download(REPO, "config.json")))
        hc = HubertConfig(**{k: v for k, v in cfg.items() if k in HubertConfig().to_dict()
                             and k not in ("architectures", "model_type", "auto_map", "_name_or_path", "transformers_version")})
        m = HubertModel(hc).eval()
        sd = torch.load(hf_hub_download(REPO, "pytorch_model.bin"), map_location="cpu", weights_only=True)
        r = m.load_state_dict(sd, strict=False)
        assert not r.missing_keys, r.missing_keys[:5]
        _m = m.to(DEVICE)
    return _m

