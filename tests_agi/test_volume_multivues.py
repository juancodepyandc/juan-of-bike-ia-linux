"""Voie « volume multi-vues » : ses étapes de géométrie pure et son contrat d'entrée, sans charger de modèle.

Les étapes neuronales (vues dérivées, forme, matière) sont prouvées par un run réel dont le rapport est écrit à
côté du modèle ; ici on vérifie les lois qui ne dépendent d'aucun poids : la toilette retire ce qui flotte et
garde ce qui est posé, l'aplomb remet un modèle face à sa référence quelle que soit sa convention d'origine,
et une entrée fausse rend une erreur lisible au lieu d'un succès.
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw

SERVICES = Path(__file__).resolve().parents[1] / "application" / "python-services"
sys.path.insert(0, str(SERVICES))

import volume_multivues as vm  # noqa: E402
from juge_3d import pose_reference  # noqa: E402


def _pave(dx, dy, dz, centre):
    x, y, z = dx / 2, dy / 2, dz / 2
    sommets = np.array([[-x, -y, -z], [x, -y, -z], [x, y, -z], [-x, y, -z],
                        [-x, -y, z], [x, -y, z], [x, y, z], [-x, y, z]]) + np.asarray(centre, dtype=np.float64)
    faces = np.array([(0, 2, 1), (0, 3, 2), (4, 5, 6), (4, 6, 7), (0, 1, 5), (0, 5, 4),
                      (1, 2, 6), (1, 6, 5), (2, 3, 7), (2, 7, 6), (3, 0, 4), (3, 4, 7)])
    return sommets, faces


def _assembler(pieces):
    sommets, faces, decalage = [], [], 0
    for s, f in pieces:
        sommets.append(s)
        faces.append(f + decalage)
        decalage += len(s)
    return np.concatenate(sommets), np.concatenate(faces)


def _silhouette(sommets, faces, position, cote=256):
    regard, droite, haut = pose_reference.camera(np.asarray(position, dtype=np.float64), np.array([0.0, 1.0, 0.0]))
    centre = 0.5 * (sommets.max(axis=0) + sommets.min(axis=0))
    relatif = sommets - centre
    rayon = np.linalg.norm(relatif, axis=1).max()
    x = relatif @ droite / rayon * 0.45 * cote + cote / 2
    y = -(relatif @ haut) / rayon * 0.45 * cote + cote / 2
    image = Image.new("L", (cote, cote), 0)
    trace = ImageDraw.Draw(image)
    for a, b, c in faces:
        trace.polygon([(x[a], y[a]), (x[b], y[b]), (x[c], y[c])], fill=255)
    return np.asarray(image) > 127


def test_la_toilette_retire_ce_qui_flotte_et_garde_ce_qui_est_pose():
    corps = _pave(2, 0.4, 2, (0, 0, 0))
    posee = _pave(0.3, 0.3, 0.3, (0.4, 0.35, -0.3))        # posée sur le corps
    eclat = _pave(0.1, 0.1, 0.1, (0, 1.6, 0))              # séparé par du vide
    sommets, faces = _assembler([corps, posee, eclat])
    s, f, rapport = vm.nettoyer_et_alleger(sommets, faces, cible_faces=10_000)
    assert rapport["faces_flottantes_retirees"] == 12 and rapport["faces_apres"] == 24
    assert rapport["allege"] is False
    assert s[:, 1].max() == pytest.approx(0.5), "l'éclat a disparu, la pièce posée est restée"
    assert f.max() < len(s) and f.min() == 0


def test_l_aplomb_remet_face_a_la_reference_un_modele_tourne_le_dos():
    pieces = [_pave(1.0, 2.0, 0.6, (0, 0, 0)), _pave(0.9, 0.3, 0.3, (0.9, 0.4, 0.1)),
              _pave(0.5, 0.5, 0.5, (-0.15, 1.25, 0.2)), _pave(0.4, 0.3, 0.7, (0.2, -0.85, -0.6))]
    sommets, faces = _assembler(pieces)
    reference = _silhouette(sommets, faces, (0, 0, 1))      # la référence voit le modèle depuis +Z
    demi_tour = np.diag([-1.0, 1.0, -1.0])                  # un moteur qui rend son modèle le dos vers +Z
    tourne = sommets @ demi_tour.T
    remis, rapport = vm.remettre_d_aplomb(tourne, faces, reference)
    assert rapport["tourne"] is True and rapport["pose"]["azimut_deg"] == 180.0
    centre = 0.5 * (sommets.max(axis=0) + sommets.min(axis=0))
    assert remis - (0.5 * (remis.max(axis=0) + remis.min(axis=0))) == pytest.approx(sommets - centre, abs=1e-9)
    deja, rapport = vm.remettre_d_aplomb(sommets, faces, reference)
    assert rapport["tourne"] is False and deja is sommets


def test_une_silhouette_symetrique_ne_fait_pas_tourner_le_modele():
    sommets, faces = _pave(1, 1, 1, (0, 0, 0))
    quart = np.array([[0.0, 0, 1.0], [0, 1.0, 0], [-1.0, 0, 0]])
    reference = _silhouette(sommets, faces, (0, 0, 1))
    remis, rapport = vm.remettre_d_aplomb(sommets @ quart.T, faces, reference)
    assert rapport["tourne"] is False


def test_les_vues_fournies_sont_validees_avant_tout_calcul(tmp_path):
    face = tmp_path / "face.png"
    Image.new("RGBA", (32, 32), (10, 10, 10, 255)).save(face)
    inconnue = vm.completer_les_vues(face, tmp_path, "essai", fournies={"dessus": face})
    assert inconnue["ok"] is False and "dessus" in inconnue["erreur"]
    absente = vm.completer_les_vues(face, tmp_path, "essai", fournies={"dos": tmp_path / "absent.png"})
    assert absente["ok"] is False and "introuvable" in absente["erreur"]


def test_trois_vues_fournies_ne_demandent_aucune_vue_derivee(tmp_path, monkeypatch):
    def interdit(*_, **__):
        raise AssertionError("aucune vue dérivée ne doit être calculée quand l'utilisateur les fournit toutes")

    import mvadapter_multiview
    monkeypatch.setattr(mvadapter_multiview, "generate", interdit)
    chemins = {}
    for nom in ("face", "gauche", "dos", "droite"):
        image = Image.new("RGBA", (32, 32), (0, 0, 0, 0))
        ImageDraw.Draw(image).rectangle((8, 4, 24, 28), fill=(200, 40, 40, 255))
        chemins[nom] = tmp_path / ("%s.png" % nom)
        image.save(chemins[nom])
    jeu = vm.completer_les_vues(chemins["face"], tmp_path / "vues", "essai",
                                fournies={k: v for k, v in chemins.items() if k != "face"})
    assert jeu["ok"] is True
    assert jeu["provenance"] == {"face": "référence", "gauche": "fournie", "dos": "fournie", "droite": "fournie"}
    assert sorted(jeu["vues"]) == ["dos", "droite", "face", "gauche"]
    assert all(Path(p).is_file() for p in jeu["vues"].values())


def test_une_reference_absente_rend_un_echec_lisible(tmp_path):
    rapport = vm.reconstruire(tmp_path / "absente.png", tmp_path / "modele.glb")
    assert rapport["ok"] is False and "introuvable" in rapport["erreur"]
    assert not (tmp_path / "modele.glb").exists()


def test_la_ligne_de_commande_lit_les_vues_nommees():
    vues = vm._vues_de_la_ligne(["gauche=/a/g.png", "Dos=/a/d.png"])
    assert vues == {"gauche": Path("/a/g.png"), "dos": Path("/a/d.png")}
    with pytest.raises(Exception):
        vm._vues_de_la_ligne(["sans_egal"])


# --- La décision prise après chaque reconstruction mono-vue : garder, reconstruire, ou échouer en le disant ---

def _ecrire_glb(chemin: Path, sommets, faces) -> Path:
    import trimesh

    chemin.write_bytes(trimesh.Trimesh(sommets, faces, process=False).export(file_type="glb"))
    return chemin


def _feuille_emboutie():
    """Surface fermée mais sans volume : deux nappes de même relief séparées de quelques millièmes."""
    n = 64
    x, y = np.meshgrid(np.linspace(-1, 1, n), np.linspace(-1, 1, n), indexing="ij")
    h = 0.35 * np.exp(-((x - 0.2) ** 2 + (y + 0.1) ** 2) / 0.08) + 0.1 * np.sin(3 * x) * np.cos(2 * y)

    def nappe(z, vers_le_haut):
        sommets = np.stack([x, y, z], axis=-1).reshape(-1, 3)
        faces = []
        for i in range(n - 1):
            for j in range(n - 1):
                a, b, c, d = i * n + j, (i + 1) * n + j, (i + 1) * n + j + 1, i * n + j + 1
                faces += [(a, b, c), (a, c, d)] if vers_le_haut else [(a, c, b), (a, d, c)]
        return sommets, np.asarray(faces)

    s1, f1 = nappe(h, True)
    s2, f2 = nappe(h - 0.004, False)
    return np.concatenate([s1, s2]), np.concatenate([f1, f2 + len(s1)])


class _Processus:
    def __init__(self, stdout="", stderr=""):
        self.stdout, self.stderr = stdout, stderr


def test_un_volume_est_garde_sans_rien_lancer(tmp_path):
    def interdit(*_):
        raise AssertionError("rien ne doit être lancé pour un volume")

    maillage = _ecrire_glb(tmp_path / "objet.glb", *_pave(1, 1, 1, (0, 0, 0)))
    bilan = vm.assurer_le_volume(maillage, tmp_path / "ref.png", etre_vivant=True, lancer=interdit)
    assert bilan["ok"] is True and bilan["action"] == "garde" and bilan["forme_mesuree"] == "volume"
    assert bilan["attente"] is None


def test_une_coque_attendue_est_gardee(tmp_path):
    def interdit(*_):
        raise AssertionError("une coque attendue n'est pas reconstruite")

    reference = tmp_path / "ref.png"
    reference.write_bytes(b"\x89PNG\r\n\x1a\n")
    maillage = _ecrire_glb(tmp_path / "objet.glb", *_feuille_emboutie())
    bilan = vm.assurer_le_volume(maillage, reference, etre_vivant=False, lancer=interdit,
                                 interroger=lambda *_: {"forme": "coque", "justification": "paroi mince"})
    assert bilan["action"] == "garde" and bilan["forme_mesuree"] == "coque"
    assert bilan["attente"]["forme"] == "coque"


def test_une_coque_inexpliquee_est_remplacee_par_le_volume_et_conservee_a_cote(tmp_path):
    maillage = _ecrire_glb(tmp_path / "objet.glb", *_feuille_emboutie())
    appels = []

    def lancer(commande, environnement):
        appels.append(commande)
        sortie = Path(commande[commande.index("--sortie") + 1])
        _ecrire_glb(sortie, *_pave(1, 1, 1, (0, 0, 0)))
        rapport = {"ok": True, "forme": "volume", "duree_s": 1.0,
                   "etapes": {"toilette": {"faces_apres": 12}, "vues": {"provenance": {"face": "référence", "dos": "dérivée"}}}}
        return _Processus(stdout="bruit\n" + vm.MARQUE + __import__("json").dumps(rapport) + "\n")

    messages = []
    bilan = vm.assurer_le_volume(maillage, tmp_path / "ref.png", etre_vivant=True, cadrage="buste",
                                 photo_reelle=True, vues_fournies={"dos": str(maillage), "gauche": "/absent.png"},
                                 lancer=lancer, dire=messages.append)
    assert bilan["ok"] is True and bilan["action"] == "reconstruit" and bilan["faces"] == 12
    commande = appels[0]
    assert "--photo-reelle" in commande and commande[commande.index("--cadrage") + 1] == "buste"
    assert "dos=%s" % maillage in commande and not any("absent" in c for c in commande)
    garde = Path(bilan["mono_vue_conservee"])
    assert garde.name == "objet_monovue_coque.glb" and garde.is_file()
    from juge_3d import solidite
    assert solidite.mesurer(maillage)["forme"] == "volume", "le fichier livré est désormais le volume"
    assert solidite.mesurer(garde)["forme"] == "coque"
    assert not (tmp_path / "objet_volume.glb").exists()
    assert any("reconstruction du volume" in m for m in messages) and any("volume ferme reconstruit" in m for m in messages)


def test_une_reconstruction_qui_echoue_est_un_echec_dit_et_ne_remplace_rien(tmp_path):
    maillage = _ecrire_glb(tmp_path / "objet.glb", *_feuille_emboutie())
    avant = maillage.read_bytes()
    bilan = vm.assurer_le_volume(maillage, tmp_path / "ref.png", etre_vivant=True,
                                 lancer=lambda *_: _Processus(stderr="CUDA out of memory"))
    assert bilan["ok"] is False and bilan["action"] == "echec"
    assert "coque" in bilan["erreur"] and "CUDA out of memory" in bilan["erreur"]
    assert maillage.read_bytes() == avant
    assert not (tmp_path / "objet_monovue_coque.glb").exists()
