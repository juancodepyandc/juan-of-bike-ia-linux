"""Côté d'un os lu sur son nom : par mots entiers, pour toutes les conventions, jamais par sous-chaîne."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

SERVICES = Path(__file__).resolve().parents[1] / "application" / "python-services"
sys.path.insert(0, str(SERVICES))

import universal_gltf_rigger as rig  # noqa: E402


@pytest.mark.parametrize("nom,cote", [
    ("L_UpperArm", -1), ("R_Thigh", 1), ("upperarm.L", -1), ("Hand_R", 1), ("LeftArm", -1),
    ("mixamorig:RightUpLeg", 1), ("thigh_l", -1), ("clavicle_r", 1), ("UPPERARM_L", -1), ("HandR", 1),
    ("thumb_01_l", -1), ("f_index.01.R", 1), ("L_Ear_01", -1), ("Bras_gauche", -1), ("jambe.droite", 1),
])
def test_les_conventions_courantes_sont_lues(nom, cote):
    assert rig.cote_d_un_os(nom) == cote


@pytest.mark.parametrize("nom", [
    "R_FrontLeg_Lower",      # « _l » de « _lower » le classait à gauche
    "L_UpperLeg", "L_Lower_Lip",
])
def test_une_sous_chaine_ne_decide_pas_du_cote(nom):
    assert rig.cote_d_un_os(nom) == (1 if nom.startswith("R_") else -1)


@pytest.mark.parametrize("nom", ["Lower", "Lip_Upper", "Tail_01", "Spine_L2", "Root", "Hips", "LeftRight", ""])
def test_un_os_sans_cote_n_en_recoit_pas(nom):
    assert rig.cote_d_un_os(nom) == 0
