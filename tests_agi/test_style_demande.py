"""Le style DEMANDÉ fixe le médium, à son meilleur (15/11/2026) : réaliste → photographie haut de gamme ;
animé → animation haut de gamme ; un personnage de dessin animé « en version réaliste » → réaliste.
Avant : « Zig et Sharko en version réaliste » prenait le style « Cartoon 2D Xilam » de son sujet, et le moteur
de scènes rendait tout en textures photographiques, même pour une demande animée."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "application" / "python-services"))
from monde import materiaux  # noqa: E402
from universal_style_engine import aligner_sur_cible, classify_style  # noqa: E402


class StyleDemande(unittest.TestCase):
    def test_la_demande_explicite_l_emporte_sur_le_sujet(self):
        # Réécrit le 22/11/2026 (chantier prompt de référence) : l'assertion d'origine attendait que le NOM « Zig et
        # Sharko » impose le cartoon Xilam, puis que la demande le remplace. Le déclencheur par nom est archivé
        # (archives/moteur_prompt_reference_20261121/, règle du projet : aucune règle par nom) : un nom ne décide plus
        # d'aucun médium, et le style demandé (`style.cible`) l'emporte sur les MOTS du sujet. La loi est prouvée sur
        # un sujet dont les mots désignent un médium dessiné (« bande dessinée »), sans nom.
        self.assertEqual(classify_style("Zig et Sharko en version réaliste")["style_id"], "realistic_pbr")
        realiste = aligner_sur_cible(classify_style("un héros de bande dessinée en version réaliste"), "photo")
        self.assertEqual(realiste["style_id"], "realistic_pbr")
        self.assertEqual(realiste["impose_par_la_demande"]["cible"], "photo")
        anime_3d = aligner_sur_cible(classify_style("Zig et Sharko en animation 3D"), "cgi_3d")
        self.assertNotIn(anime_3d["style_id"], ("cartoon_2d_flat", "realistic_pbr"))

    def test_la_cible_demandee_remplace_le_style_par_defaut_et_le_dit(self):
        # Rétabli le 28/11/2026 : le scénario du remplacement de style par la demande, perdu avec le nom retiré.
        # Les MOTS du sujet désignent un dessin animé 2D, la demande dit « en animation 3D » : la cible demandée
        # remplace le style du sujet et `impose_par_la_demande` dit quelle cible a remplacé quel style.
        dessin_2d = classify_style("un héros de dessin animé 2d en animation 3D")
        self.assertEqual(dessin_2d["style_id"], "cartoon_2d_flat")
        remplace = aligner_sur_cible(dessin_2d, "cgi_3d")
        self.assertNotIn(remplace["style_id"], ("cartoon_2d_flat", "realistic_pbr"))
        self.assertEqual(remplace["impose_par_la_demande"], {"cible": "cgi_3d", "remplace": "cartoon_2d_flat"})
        # Un nom ne fixe aucun médium : le profil d'un sujet nommé est le style par défaut (réaliste), et c'est lui
        # que la cible demandée remplace (avant, le nom imposait le 2D à plat et la demande remplaçait ce 2D).
        nomme = aligner_sur_cible(classify_style("Zig et Sharko en animation 3D"), "cgi_3d")
        self.assertEqual(nomme["impose_par_la_demande"], {"cible": "cgi_3d", "remplace": "realistic_pbr"})

    def test_sans_style_demande_le_profil_du_sujet_reste(self):
        profil = classify_style("Zig et Sharko")
        self.assertIs(aligner_sur_cible(profil, None), profil)
        conforme = classify_style("un chat réaliste")
        self.assertIs(aligner_sur_cible(conforme, "photo"), conforme)       # déjà conforme : rien ne change

    def test_le_rendu_des_scenes_suit_le_medium(self):
        self.assertEqual(materiaux.rendu_depuis_cible("photo"), "realiste")
        self.assertEqual(materiaux.rendu_depuis_cible("cgi_3d"), "anime")
        self.assertEqual(materiaux.rendu_depuis_cible("cel_2d"), "toon")
        self.assertEqual(materiaux.rendu_depuis_cible(None), "realiste")


class MateriauxStylises(unittest.TestCase):
    def grain(self, image):
        a = np.asarray(image.convert("L"), dtype=np.float32)
        return float(np.abs(np.diff(a, axis=0)).mean() + np.abs(np.diff(a, axis=1)).mean())

    def saturation(self, image):
        a = np.asarray(image.convert("RGB"), dtype=np.float32)
        return float((a.max(axis=2) - a.min(axis=2)).mean())

    def test_anime_sans_grain_et_plus_sature_toon_en_aplats_realiste_intact(self):
        brut = materiaux.textures("parquet_chene", 256)
        anime = materiaux.styliser(brut, "anime")
        toon = materiaux.styliser(brut, "toon")
        self.assertIs(materiaux.styliser(brut, "realiste"), brut)
        self.assertLess(self.grain(anime["couleur"]), 0.7 * self.grain(brut["couleur"]))
        self.assertGreater(self.saturation(anime["couleur"]), self.saturation(brut["couleur"]))
        couleurs = np.unique(np.asarray(toon["couleur"].convert("RGB")).reshape(-1, 3), axis=0)
        self.assertLessEqual(len(couleurs), 6)                                   # aplats
        n = np.asarray(anime["normale"], dtype=np.float32) / 127.5 - 1.0
        n0 = np.asarray(brut["normale"], dtype=np.float32) / 127.5 - 1.0
        self.assertLess(np.abs(n[..., :2]).mean(), np.abs(n0[..., :2]).mean())  # relief adouci

    def test_un_rendu_inconnu_est_une_erreur_et_le_cache_distingue_les_rendus(self):
        with self.assertRaises(KeyError):
            materiaux.materiau_trimesh("parquet_chene", 64, "aquarelle")
        self.assertIsNot(materiaux.materiau_trimesh("parquet_chene", 64, "anime"),
                         materiaux.materiau_trimesh("parquet_chene", 64, "realiste"))


if __name__ == "__main__":
    unittest.main()
