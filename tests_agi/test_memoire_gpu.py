"""Faire de la place sur la carte graphique : la logique se prouve avec de fausses sondes, sans carte ni serveur."""
from __future__ import annotations

import sys
from pathlib import Path

SERVICES = Path(__file__).resolve().parents[1] / "application" / "python-services"
sys.path.insert(0, str(SERVICES))

import memoire_gpu  # noqa: E402


class Machine:
    """Une carte de 16 Go dont la mémoire libre remonte quand les autres programmes rendent la leur."""

    def __init__(self, libre=1000.0, total=16000.0, ollama=("vision", "langage"), ollama_mo=6000.0, comfy_mo=8000.0,
                 delai_s=3.0, illisible=False, ollama_en_panne=False, comfy_en_panne=False, rend=True,
                 decharge_s=0.0, occupants=()):
        self.t = 0.0
        self.decharge_s = decharge_s                      # temps que met le serveur à ne plus lister un modèle déchargé
        self.encore_listes: list[tuple[float, str]] = []  # (instant où il quitte la liste, nom)
        self.tenants = list(occupants)
        self.libre, self.total = libre, total
        self.ollama, self.ollama_mo, self.comfy_mo = list(ollama), ollama_mo, comfy_mo
        self.delai_s, self.illisible, self.rend = delai_s, illisible, rend
        self.ollama_en_panne, self.comfy_en_panne = ollama_en_panne, comfy_en_panne
        self.a_rendre: list[tuple[float, float]] = []     # (instant, quantité)
        self.decharges: list[str] = []
        self.comfy_libere = 0

    def sondes(self) -> memoire_gpu.Sondes:
        return memoire_gpu.Sondes(vram=self.vram, ollama_charges=self.charges, ollama_decharger=self.decharger,
                                  comfyui_liberer=self.liberer, occupants=lambda: list(self.tenants),
                                  horloge=lambda: self.t, dormir=self.dormir)

    def vram(self):
        if self.illisible:
            return None
        rendu = sum(q for t, q in self.a_rendre if t <= self.t)
        return {"libre_mo": self.libre + rendu, "total_mo": self.total}

    def charges(self):
        if self.ollama_en_panne:
            raise OSError("connexion refusée")
        return list(self.ollama) + [nom for instant, nom in self.encore_listes if instant > self.t]

    def decharger(self, nom):
        self.decharges.append(nom)
        self.ollama.remove(nom)
        if self.decharge_s:
            self.encore_listes.append((self.t + self.decharge_s, nom))
        if self.rend:
            self.a_rendre.append((self.t + self.delai_s, self.ollama_mo))

    def liberer(self):
        if self.comfy_en_panne:
            raise OSError("ComfyUI arrêté")
        self.comfy_libere += 1
        if self.rend:
            self.a_rendre.append((self.t + self.delai_s, self.comfy_mo))

    def dormir(self, s):
        self.t += s


def test_assez_de_place_rien_n_est_decharge():
    m = Machine(libre=14000.0)
    bilan = memoire_gpu.faire_place(9000.0, sondes=m.sondes())
    assert bilan["suffisant"] is True and bilan["action"] == "aucune" and bilan["liberes"] == []
    assert m.decharges == [] and m.comfy_libere == 0


def test_la_place_manque_les_autres_programmes_rendent_la_leur_et_on_attend_que_ce_soit_fait():
    m = Machine(libre=1000.0)
    bilan = memoire_gpu.faire_place(12000.0, garder=["langage"], sondes=m.sondes())
    assert m.decharges == ["vision"] and m.comfy_libere == 1          # le modèle à garder n'est pas déchargé
    assert bilan["liberes"] == ["ollama:vision", "comfyui"]
    assert bilan["avant_mo"] == 1000.0 and bilan["apres_mo"] == 15000.0 and bilan["suffisant"] is True
    assert bilan["attente_s"] >= m.delai_s                              # la décharge n'est pas instantanée


def test_sans_besoin_tout_est_rendu_et_l_attente_s_arrete_quand_la_memoire_ne_bouge_plus():
    m = Machine(libre=1000.0)
    bilan = memoire_gpu.faire_place(sondes=m.sondes())
    assert set(m.decharges) == {"vision", "langage"} and m.comfy_libere == 1
    assert bilan["apres_mo"] == 21000.0 and bilan["suffisant"] is True
    assert bilan["attente_s"] < memoire_gpu.ATTENTE_MAX_S


def test_une_memoire_qui_ne_se_libere_pas_est_dite_insuffisante_sans_attendre_sans_fin():
    m = Machine(libre=1000.0, rend=False)
    bilan = memoire_gpu.faire_place(12000.0, sondes=m.sondes())
    assert bilan["suffisant"] is False and bilan["apres_mo"] == 1000.0
    assert bilan["attente_s"] <= memoire_gpu.ATTENTE_MAX_S + memoire_gpu.PAS_S


def test_une_sonde_en_panne_est_dite_et_n_arrete_pas_les_autres():
    m = Machine(libre=1000.0, ollama_en_panne=True)
    bilan = memoire_gpu.faire_place(6000.0, sondes=m.sondes())
    assert m.comfy_libere == 1 and bilan["liberes"] == ["comfyui"]
    assert any("Ollama" in p for p in bilan["pannes"])
    assert bilan["suffisant"] is True                                   # ComfyUI seul a rendu assez
    m = Machine(libre=1000.0, comfy_en_panne=True)
    bilan = memoire_gpu.faire_place(6000.0, sondes=m.sondes())
    assert any("ComfyUI" in p for p in bilan["pannes"]) and "ollama:vision" in bilan["liberes"]


def test_une_carte_illisible_n_est_jamais_un_succes():
    m = Machine(illisible=True)
    bilan = memoire_gpu.faire_place(6000.0, sondes=m.sondes())
    assert bilan["suffisant"] is None and bilan["avant_mo"] is None and bilan["apres_mo"] is None
    assert any("illisible" in p for p in bilan["pannes"])
    assert m.comfy_libere == 1                                          # dans le doute, la mémoire est tout de même rendue


def test_un_besoin_plus_grand_que_la_carte_vise_toute_la_carte():
    m = Machine(libre=15800.0)
    bilan = memoire_gpu.faire_place(27000.0, sondes=m.sondes())          # modèle réparti entre carte et mémoire vive
    assert bilan["suffisant"] is False or bilan["apres_mo"] >= m.total
    m = Machine(libre=16000.0)
    assert memoire_gpu.faire_place(27000.0, sondes=m.sondes())["action"] == "aucune"


def test_le_manque_de_memoire_se_reconnait_dans_les_messages_reels():
    # Message reçu sur le banc du 21/11/2026.
    recu = 'Ollama HTTP 500 : {"error":"an error was encountered while running the model: CUDA error: out of memory\\nCUDA error"}'
    assert memoire_gpu.est_un_manque_de_memoire(recu)
    assert memoire_gpu.est_un_manque_de_memoire("torch.OutOfMemoryError: CUDA out of memory. Tried to allocate 2.00 GiB")
    assert not memoire_gpu.est_un_manque_de_memoire('Ollama HTTP 404 : {"error":"model not found"}')
    assert not memoire_gpu.est_un_manque_de_memoire(None)


class _Erreur500(Exception):
    code = 500

    def __init__(self, corps):
        super().__init__("HTTP Error 500: Internal Server Error")
        self._restant = corps

    def read(self):
        corps, self._restant = self._restant, b""
        return corps


def test_une_panne_de_memoire_est_reprise_une_fois_apres_liberation():
    m = Machine(libre=1000.0)
    appels = []

    def appel():
        appels.append(1)
        if len(appels) == 1:
            raise _Erreur500(b'{"error":"an error was encountered while running the model: CUDA error: out of memory"}')
        return "réponse"

    dits = []
    assert memoire_gpu.avec_reprise(appel, dire=dits.append, sondes=m.sondes()) == "réponse"
    assert len(appels) == 2 and m.comfy_libere == 1 and set(m.decharges) == {"vision", "langage"}
    assert any("nouvel essai" in d for d in dits)


def test_une_seconde_panne_remonte_avec_le_corps_de_l_erreur():
    m = Machine(libre=1000.0)

    def appel():
        raise _Erreur500(b'{"error":"CUDA error: out of memory"}')

    try:
        memoire_gpu.avec_reprise(appel, sondes=m.sondes())
    except _Erreur500 as erreur:
        assert "out of memory" in memoire_gpu.texte_d_une_erreur(erreur)      # le corps reste lisible après coup
    else:
        raise AssertionError("la seconde panne doit remonter")
    assert m.comfy_libere == 1                                                  # une seule libération, jamais une boucle


def test_une_erreur_qui_n_est_pas_de_memoire_n_est_pas_reprise():
    m = Machine(libre=1000.0)
    appels = []

    class Refus(Exception):
        code = 404

    def appel():
        appels.append(1)
        raise Refus("model not found")

    try:
        memoire_gpu.avec_reprise(appel, sondes=m.sondes())
    except Refus:
        pass
    assert len(appels) == 1 and m.comfy_libere == 0


def test_une_decharge_demandee_est_attendue_jusqu_a_ce_que_le_serveur_ne_liste_plus_le_modele():
    # Le serveur met 12 s à ne plus lister le modèle, et la mémoire ne revient qu'ensuite : « la mémoire ne bouge
    # plus depuis 4 s » ne doit pas faire croire que la décharge est finie.
    m = Machine(libre=1000.0, ollama=("langage",), decharge_s=12.0, delai_s=13.0)
    bilan = memoire_gpu.faire_place(6000.0, sondes=m.sondes())
    assert bilan["suffisant"] is True and bilan["attente_s"] >= 12.0
    assert bilan["apres_mo"] >= 6000.0 and bilan["occupants"] == []


def test_quand_la_place_manque_le_bilan_dit_qui_tient_la_carte():
    tenants = [{"pid": 37773, "mo": 9000.0, "programme": "python"}, {"pid": 1544683, "mo": 260.0, "programme": "rustdesk"}]
    m = Machine(libre=1000.0, rend=False, occupants=tenants)
    dits = []
    bilan = memoire_gpu.faire_place(12000.0, sondes=m.sondes(), dire=dits.append)
    assert bilan["suffisant"] is False and bilan["occupants"] == tenants
    assert any("python (9000 Mo)" in d for d in dits)
    # quand la place est obtenue, personne n'est désigné
    m = Machine(libre=1000.0, occupants=tenants)
    assert memoire_gpu.faire_place(6000.0, sondes=m.sondes())["occupants"] == []
