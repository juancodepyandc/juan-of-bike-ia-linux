import argparse
import base64
import hashlib
import json
import os

OLLAMA_URL = os.environ.get("AURORA_OLLAMA_URL", "http://127.0.0.1:11434")
DEFAULT_MODEL = "qwen3-vl:8b"
FALLBACK_MODEL = "qwen3-vl:30b"


def question_hash(question):
    return hashlib.sha256(question.encode("utf-8")).hexdigest()[:8]


def _load_mock(question):
    path = os.environ.get("AURORA_VLM_MOCK")
    if not path:
        return None
    with open(path, "r", encoding="utf-8") as fh:
        data = json.load(fh)
    entry = data.get(question_hash(question), data.get("default"))
    if not isinstance(entry, dict):
        raise ValueError("mock sans entree %s ni default" % question_hash(question))
    return entry


def _encode_images(images, max_images=4, max_side=768):
    images = list(images)
    if len(images) > max_images:
        step = (len(images) - 1) / float(max_images - 1)
        gardes = [round(i * step) for i in range(max_images)]
        # Jamais en silence (15/11/2026) : la porte de perfection envoyait la référence + 4 vues et
        # perdait ainsi la vue de FACE du modèle, puis notait 100/100 ce qu'elle n'avait pas vu.
        import sys as _sys
        print("vlm_judge: %d images recues, %d gardees (indices %s) — regrouper en planche pour tout voir"
              % (len(images), max_images, gardes), file=_sys.stderr, flush=True)
        images = [images[i] for i in gardes]
    encoded = []
    for p in images:
        raw = None
        try:
            from PIL import Image
            import io
            im = Image.open(p)
            if max(im.size) > max_side:
                im.thumbnail((max_side, max_side))
                buf = io.BytesIO()
                im.convert("RGB").save(buf, format="PNG")
                raw = buf.getvalue()
        except Exception:
            raw = None
        if raw is None:
            with open(p, "rb") as fh:
                raw = fh.read()
        encoded.append(base64.b64encode(raw).decode("ascii"))
    return encoded


_SANS_REFLEXION = {}


def modele_sans_reflexion(model):
    """Le modèle à interroger pour une réponse directe : `model`, ou son frère `-instruct` installé quand `model`
    réfléchit malgré `think: false`.

    Mesuré le 06/12/2026 (choix des sources de mouvement, planches de squelette) : le `qwen3-vl:8b` installé (gabarit
    brut `{{ .Prompt }}`, capacité « thinking ») ignore `think: false`, réfléchit 14 033 jetons jusqu'à remplir le
    contexte (fin « length ») et rend un contenu vide ; 11 jugements sur 21 tombaient en « modèle de vision
    indisponible ». `qwen3-vl:8b-instruct`, installé à côté, répond au même appel en 64 jetons et 24 s.
    Loi : un modèle qui annonce la capacité « thinking » sans gérer `think` dans son gabarit est remplacé par son
    frère `-instruct` s'il est installé ; sinon il est gardé (et une réflexion sans réponse est rapportée)."""
    if model in _SANS_REFLEXION:
        return _SANS_REFLEXION[model]
    choisi = model
    try:
        import requests
        info = requests.post(OLLAMA_URL + "/api/show", json={"model": model}, timeout=30).json()
        gabarit = info.get("template") or ""
        if "thinking" in (info.get("capabilities") or []) and ".Think" not in gabarit and "-instruct" not in model:
            noms = {m.get("name") for m in requests.get(OLLAMA_URL + "/api/tags", timeout=30).json().get("models", [])}
            nom, _, etiquette = model.partition(":")
            frere = "%s:%s-instruct" % (nom, etiquette or "latest")
            if frere in noms:
                choisi = frere
    except Exception:  # noqa: BLE001 - sans réponse d'Ollama, le modèle demandé est gardé ; l'appel dira la panne
        choisi = model
    _SANS_REFLEXION[model] = choisi
    return choisi


def _chat(model, content, images_b64, timeout):
    import requests
    # AURORA_VLM_REFLEXION=1 (06/12/2026) : laisser réfléchir un modèle « thinking » qui n'a pas de frère -instruct
    # (qwen3-vl:30b) ; sans contrainte JSON (elle couperait la réflexion), contexte et budget agrandis, la réponse
    # JSON est relue dans le contenu par ask_vlm.
    reflexion = os.environ.get("AURORA_VLM_REFLEXION") == "1"
    payload = {
        "model": model,
        "think": reflexion,
        "stream": False,
        "options": {"temperature": 0,
                    "num_ctx": int(os.environ.get("AURORA_VLM_CTX", "32768" if reflexion else "16384"))},
        "messages": [{"role": "user", "content": content, "images": images_b64}],
    }
    if not reflexion:
        payload["format"] = "json"
    resp = requests.post(OLLAMA_URL + "/api/chat", json=payload, timeout=timeout)
    resp.raise_for_status()
    corps = resp.json()
    message = corps.get("message") or {}
    if not (message.get("content") or "").strip() and (message.get("thinking") or "").strip():
        raise ValueError("réflexion sans réponse (%s, %s jetons, fin %s) : le modèle a épuisé son budget à réfléchir"
                         % (model, corps.get("eval_count"), corps.get("done_reason")))
    return message.get("content") or ""


def ask_vlm(images, question, schema_hint="", model=None, timeout=120):
    mock = _load_mock(question)
    if mock is not None:
        return mock
    model = modele_sans_reflexion(model or os.environ.get("AURORA_VISION_MODEL", DEFAULT_MODEL))
    content = question
    if schema_hint:
        content = question + "\nReponds uniquement en JSON strict au format: " + schema_hint
    images_b64 = _encode_images(images)
    last_err = None
    for _attempt in range(2):
        try:
            raw = _chat(model, content, images_b64, timeout)
        except Exception as exc:
            if model == DEFAULT_MODEL and "not found" in str(exc).lower():
                model = FALLBACK_MODEL
                raw = _chat(model, content, images_b64, timeout)
            elif _attempt == 0 and ("timeout" in str(exc).lower()
                                    or "timed out" in str(exc).lower()
                                    or "connection" in str(exc).lower()):
                last_err = exc
                continue
            else:
                raise
        try:
            data = json.loads(raw)
            if isinstance(data, dict):
                return data
            last_err = ValueError("reponse JSON non-objet: %s" % type(data).__name__)
        except ValueError as exc:
            last_err = exc
            start = raw.find("{")
            end = raw.rfind("}")
            if start != -1 and end > start:
                try:
                    data = json.loads(raw[start:end + 1])
                    if isinstance(data, dict):
                        return data
                except ValueError:
                    pass
        content = content + "\nTa reponse precedente etait invalide. Reponds UNIQUEMENT avec un objet JSON valide."
    raise ValueError("reponse VLM invalide apres retry: %s" % last_err)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--images", nargs="+", required=True)
    ap.add_argument("--question", required=True)
    ap.add_argument("--schema-hint", default="", dest="schema_hint")
    ap.add_argument("--model", default=None)
    ap.add_argument("--timeout", type=int, default=120)
    a = ap.parse_args()
    out = ask_vlm(a.images, a.question, a.schema_hint, model=a.model, timeout=a.timeout)
    print(json.dumps(out, ensure_ascii=True))


if __name__ == "__main__":
    main()
