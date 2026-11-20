"""Étape identité du pipeline : après un refus d'identité, le rendu suivant reçoit plus de pixels du sujet
refusé (seconde ancre, références à 1 MP), jamais plus de texte.

Essai réel du 15/11/2026 (« Zig et Sharko en version réaliste ») : avec une seule ancre par sujet, Zig est
sorti en hyène tachetée générique. Ici, tout est simulé : ni recherche d'images, ni rendu, ni modèle de
vision ; seuls l'enchaînement et les paramètres transmis sont vérifiés.
"""
from __future__ import annotations

import contextlib
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "application" / "python-services"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import aurora_3d_pipeline as pipeline  # noqa: E402
import flux_reference_synth  # noqa: E402
import identite_visuelle  # noqa: E402
import juge_identite  # noqa: E402
from test_reference_identite import contrat, dossier, entree, sujet  # noqa: E402


def image(chemin: Path) -> Path:
    chemin.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(np.full((8, 8, 3), 200, dtype=np.uint8)).save(chemin)
    return chemin


def verdict(refuses: dict[int, list[str]]) -> dict:
    sujets = [{"index": i, "nom": n, "axes_refuses": refuses.get(i, []),
               "raisons": [f"{n} : identité non reconnue"] if refuses.get(i) else []} for i, n in enumerate(("Tavik", "Morvo"))]
    return {"schema": juge_identite.SCHEMA, "verdict": "refuse" if refuses else "accepte", "sujets": sujets,
            "attribution": {"permutation": [0, 1]}}


class EssaiRenforce(unittest.TestCase):
    def lancer(self, verdicts: list[dict]):
        with tempfile.TemporaryDirectory() as tmp:
            racine = Path(tmp)
            ancres = {n: [image(racine / n / f"ancre_{k}.png") for k in (1, 2)] for n in ("tavik", "morvo")}
            c = contrat(sujet("Tavik", "une hyène", "hyena", "qui court"), sujet("Morvo", "un requin", "shark", "qui nage"))
            c["source"] = "llm"
            d = dossier(entree(0, "Tavik", "hyena", ancres["tavik"]), entree(1, "Morvo", "shark", ancres["morvo"]))
            rendus = []

            def synth(positif, run_id, **options):
                rendus.append({"positif": positif, **options})
                chemin = image(Path(options["output_dir"]) / f"{run_id}_reference.png")
                return {"ok": True, "reference_path": str(chemin)}

            juges = list(verdicts)
            sortie = racine / "run"
            sortie.mkdir()
            with contextlib.ExitStack() as pile:
                pile.enter_context(patch.object(pipeline, "_assurer_comfyui", lambda *a, **k: True))
                pile.enter_context(patch.object(identite_visuelle, "etablir", lambda *a, **k: d))
                pile.enter_context(patch.object(flux_reference_synth, "synth", synth))
                pile.enter_context(patch.object(juge_identite, "juger_reference", lambda *a, **k: juges.pop(0)))
                resultat = pipeline._reference_par_identite(c, "essai", sortie, "on", [])
            return resultat, rendus, ancres

    def test_le_sujet_refuse_recoit_une_seconde_ancre_et_des_references_a_1_mp(self):
        resultat, rendus, ancres = self.lancer([verdict({0: ["identite"]}), verdict({})])
        self.assertTrue(resultat["ok"], resultat)
        self.assertEqual(len(rendus), 2)
        premier, second = rendus
        self.assertEqual(premier["reference_images"], [str(ancres["tavik"][0]), str(ancres["morvo"][0])])
        self.assertEqual(premier["reference_megapixels"], flux_reference_synth.REFERENCE_MEGAPIXELS)
        self.assertEqual(second["reference_images"],
                         [str(ancres["tavik"][0]), str(ancres["tavik"][1]), str(ancres["morvo"][0])])
        self.assertEqual(second["reference_megapixels"], 1.0)
        self.assertIn("reference image 2 shows character 1 (hyena)", second["positif"])
        self.assertIn("CORRECTIONS", second["positif"])

    def test_un_refus_qui_ne_porte_pas_sur_l_identite_ne_change_pas_les_pixels(self):
        resultat, rendus, ancres = self.lancer([verdict({1: ["style"]}), verdict({})])
        self.assertTrue(resultat["ok"], resultat)
        self.assertEqual(rendus[1]["reference_images"], [str(ancres["tavik"][0]), str(ancres["morvo"][0])])
        self.assertEqual(rendus[1]["reference_megapixels"], flux_reference_synth.REFERENCE_MEGAPIXELS)

    @staticmethod
    def _decoupe_rgba_complete(chemin: Path, couleur: tuple[int, int, int] = (60, 140, 80)) -> Path:
        chemin.parent.mkdir(parents=True, exist_ok=True)
        arr = np.zeros((320, 260, 4), dtype=np.uint8)
        yy, xx = np.ogrid[:320, :260]
        tete = ((xx - 130) ** 2 + (yy - 60) ** 2) <= 34 ** 2
        torse = (np.abs(xx - 130) <= 52) & (yy >= 90) & (yy <= 220)
        jambe_g = (np.abs(xx - 104) <= 16) & (yy >= 215) & (yy <= 284)
        jambe_d = (np.abs(xx - 156) <= 16) & (yy >= 215) & (yy <= 288)
        pied_g = (((xx - 100) / 22.0) ** 2 + ((yy - 288) / 10.0) ** 2) <= 1.0
        pied_d = (((xx - 160) / 22.0) ** 2 + ((yy - 292) / 10.0) ** 2) <= 1.0
        masque = tete | torse | jambe_g | jambe_d | pied_g | pied_d
        arr[masque, :3] = couleur
        arr[masque, 3] = 255
        Image.fromarray(arr, "RGBA").save(chemin)
        return chemin

    def test_extraction_directe_depuis_la_planche_sans_style_ni_modification(self):
        with tempfile.TemporaryDirectory() as tmp:
            racine = Path(tmp)
            a1 = self._decoupe_rgba_complete(racine / "bowser" / "ancre_1.png")
            s0 = sujet("Bowser", "roi tortue à carapace épineuse", "spiked turtle dragon king", "")
            c = {
                "schema": "aurora.lecture-demande.v2",
                "source": "llm",
                "demande": "bowser en entier",
                "cadrage": "entier",
                "sujets": [s0],
                "exemplaires": 1,
                "style": {"cible": None, "texte": ""},
                "lieu": {"type": "aucun", "texte": ""},
            }
            d = dossier(entree(0, "Bowser", "spiked turtle dragon king", [a1]))
            d["sujets"][0]["retenues"] = [{"chemin": str(a1), "score": 0.92, "corps_entier": True}]
            sortie = racine / "run"
            sortie.mkdir()
            appels_flux = []

            def synth_interdit(*a, **k):
                appels_flux.append((a, k))
                return {"ok": False, "error": "ne doit pas être appelé"}

            with contextlib.ExitStack() as pile:
                pile.enter_context(patch.object(identite_visuelle, "etablir", lambda *a, **k: d))
                pile.enter_context(patch.object(flux_reference_synth, "synth", synth_interdit))
                resultat = pipeline._reference_par_identite(c, "essai_direct", sortie, "off", [])

            self.assertTrue(resultat["ok"], resultat)
            self.assertEqual(resultat.get("mode_reference"), "direct_planche")
            self.assertEqual(len(appels_flux), 0)
            self.assertTrue(Path(resultat["front_ref"]).is_file())

    def test_modification_apparence_passe_par_flux_et_conserve_la_modification(self):
        with tempfile.TemporaryDirectory() as tmp:
            racine = Path(tmp)
            a1 = self._decoupe_rgba_complete(racine / "bowser" / "ancre_1.png")
            s0 = sujet("Bowser", "roi tortue à carapace épineuse", "spiked turtle dragon king", "")
            s0["modifications"] = {
                "texte": "en smoking blanc",
                "texte_en": "wearing a white tuxedo",
                "remplace_tenue": True,
            }
            c = {
                "schema": "aurora.lecture-demande.v2",
                "source": "llm",
                "demande": "Bowser en smoking blanc",
                "cadrage": "entier",
                "sujets": [s0],
                "exemplaires": 1,
                "style": {"cible": None, "texte": ""},
                "lieu": {"type": "aucun", "texte": ""},
            }
            d = dossier(entree(0, "Bowser", "spiked turtle dragon king", [a1]))
            sortie = racine / "run"
            sortie.mkdir()
            rendus = []

            def synth_ok(positif, run_id, **options):
                rendus.append({"positif": positif, **options})
                ch = image(Path(options["output_dir"]) / f"{run_id}_reference.png")
                return {"ok": True, "reference_path": str(ch)}

            v_ok = {
                "schema": juge_identite.SCHEMA,
                "verdict": "accepte",
                "sujets": [{"index": 0, "nom": "Bowser", "axes_refuses": [], "raisons": []}],
                "attribution": {"permutation": [0]},
            }
            with contextlib.ExitStack() as pile:
                pile.enter_context(patch.object(pipeline, "_assurer_comfyui", lambda *a, **k: True))
                pile.enter_context(patch.object(identite_visuelle, "etablir", lambda *a, **k: d))
                pile.enter_context(patch.object(flux_reference_synth, "synth", synth_ok))
                pile.enter_context(patch.object(juge_identite, "juger_reference", lambda *a, **k: v_ok))
                resultat = pipeline._reference_par_identite(c, "essai_mod", sortie, "off", [])

            self.assertTrue(resultat["ok"], resultat)
            self.assertEqual(resultat.get("mode_reference"), "flux_juge")
            self.assertEqual(len(rendus), 1)
            self.assertIn("wearing a white tuxedo", rendus[0]["positif"])

    def test_repli_planche_quand_tous_les_essais_flux_sont_refuses_sans_modification(self):
        with tempfile.TemporaryDirectory() as tmp:
            racine = Path(tmp)
            a1 = self._decoupe_rgba_complete(racine / "tavik" / "ancre_1.png", (160, 110, 60))
            a2 = self._decoupe_rgba_complete(racine / "morvo" / "ancre_1.png", (70, 115, 165))
            c = contrat(sujet("Tavik", "une hyène", "hyena", "qui court"), sujet("Morvo", "un requin", "shark", "qui nage"))
            c["source"] = "llm"
            d = dossier(entree(0, "Tavik", "hyena", [a1]), entree(1, "Morvo", "shark", [a2]))
            sortie = racine / "run"
            sortie.mkdir()

            def synth_ok(positif, run_id, **options):
                ch = image(Path(options["output_dir"]) / f"{run_id}_reference.png")
                return {"ok": True, "reference_path": str(ch)}

            v_refus = verdict({0: ["plan_du_corps"]})
            with contextlib.ExitStack() as pile:
                pile.enter_context(patch.object(pipeline, "_assurer_comfyui", lambda *a, **k: True))
                pile.enter_context(patch.object(identite_visuelle, "etablir", lambda *a, **k: d))
                pile.enter_context(patch.object(flux_reference_synth, "synth", synth_ok))
                pile.enter_context(patch.object(juge_identite, "juger_reference", lambda *a, **k: v_refus))
                resultat = pipeline._reference_par_identite(c, "essai_repli", sortie, "on", [])

            self.assertTrue(resultat["ok"], resultat)
            self.assertEqual(resultat.get("mode_reference"), "repli_planche")
            self.assertTrue(Path(resultat["front_ref"]).is_file())

    def test_accumulation_sujets_acceptes_et_synthese_solo_ciblee(self):
        with tempfile.TemporaryDirectory() as tmp:
            racine = Path(tmp)
            # Ancres de petite taille (<160px) pour passer par FLUX + juge_identite
            a1 = image(racine / "zig" / "ancre_1.png")
            a1b = image(racine / "zig" / "ancre_2.png")
            a2 = image(racine / "sharko" / "ancre_1.png")
            a2b = image(racine / "sharko" / "ancre_2.png")
            c = contrat(sujet("Zig", "personnage", "character", ""), sujet("Sharko", "personnage", "character", ""))
            c["source"] = "llm"
            d = dossier(entree(0, "Zig", "character", [a1, a1b]), entree(1, "Sharko", "character", [a2, a2b]))
            sortie = racine / "run"
            sortie.mkdir()

            decoupe_sharko = self._decoupe_rgba_complete(sortie / "decoupe_sharko_ok.png", (70, 120, 175))
            decoupe_zig = self._decoupe_rgba_complete(sortie / "decoupe_zig_ok.png", (165, 110, 55))
            appels_synth = []

            def synth_stub(positif, run_id, **options):
                appels_synth.append({"run_id": run_id, "width": options.get("width"), "height": options.get("height")})
                ch = self._decoupe_rgba_complete(Path(options["output_dir"]) / f"{run_id}_reference.png", (165, 110, 55))
                return {"ok": True, "reference_path": str(ch)}

            def juge_stub(img_path, dossier_arg, contrat_arg, **kw):
                sujets_arg = contrat_arg.get("sujets") or []
                if len(sujets_arg) == 2:
                    # Essai multi-sujets 1 : Sharko (sujet 1) accepté, Zig (sujet 0) refusé !
                    return {
                        "schema": juge_identite.SCHEMA,
                        "verdict": "refuse",
                        "sujets": [
                            {
                                "index": 0,
                                "nom": "Zig",
                                "statut": "refuse",
                                "decoupe": str(decoupe_zig),
                                "axes_refuses": ["identite"],
                                "raisons": ["Zig : non reconnu"],
                            },
                            {
                                "index": 1,
                                "nom": "Sharko",
                                "statut": "accepte",
                                "decoupe": str(decoupe_sharko),
                                "axes_refuses": [],
                                "raisons": [],
                            },
                        ],
                        "attribution": {"permutation": [0, 1]},
                    }
                # Essai solo ciblé sur Zig (1 seul sujet) : accepté !
                return {
                    "schema": juge_identite.SCHEMA,
                    "verdict": "accepte",
                    "sujets": [
                        {
                            "index": 0,
                            "nom": sujets_arg[0].get("nom"),
                            "statut": "accepte",
                            "decoupe": str(decoupe_zig),
                            "axes_refuses": [],
                            "raisons": [],
                        }
                    ],
                    "attribution": {"permutation": [0]},
                }

            with contextlib.ExitStack() as pile:
                pile.enter_context(patch.object(pipeline, "_assurer_comfyui", lambda *a, **k: True))
                pile.enter_context(patch.object(identite_visuelle, "etablir", lambda *a, **k: d))
                pile.enter_context(patch.object(flux_reference_synth, "synth", synth_stub))
                pile.enter_context(patch.object(juge_identite, "juger_reference", juge_stub))
                resultat = pipeline._reference_par_identite(c, "essai_cumul", sortie, "on", [])

            self.assertTrue(resultat["ok"], resultat)
            self.assertEqual(resultat.get("mode_reference"), "flux_juge_cumule")
            self.assertEqual(resultat.get("attribution"), [0, 1])
            self.assertTrue(Path(resultat["front_ref"]).is_file())
            # Exactement 1 essai multi-personnages (1536x1024) + 1 essai solo ciblé pour Zig (1024x1280) !
            self.assertEqual(len(appels_synth), 2)
            self.assertEqual((appels_synth[0]["width"], appels_synth[0]["height"]), (1536, 1024))
            self.assertEqual((appels_synth[1]["width"], appels_synth[1]["height"]), (1024, 1280))
            self.assertIn("solo_0_1", appels_synth[1]["run_id"])


if __name__ == "__main__":
    unittest.main()
