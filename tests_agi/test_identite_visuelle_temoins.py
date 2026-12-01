"""Same-nature witnesses and the anchor test of the identity vote (bench of 21/11/2026).

Two faults had one cause: the null hypothesis (« chance neighbours ») was never measured against real
strangers.
  - « Asterix qui brandit son glaive »: eight isolated drawings of the character from seven sites, plus
    group views of his village. The « background » the group was compared with was the REST OF THE SAME
    SEARCH — other pictures of the same subject — and the vote concluded to chance (silhouette 0.07).
  - « une exploratrice polaire en parka » (a category read as a name): fifteen DIFFERENT people in parkas
    resembled each other more than five décor cut-outs, and the identity was declared established.

The law under test: an identity exists if independent sources show the SAME individual, and if the
pictures found with the NAME agree more with each other than arbitrary pictures of the same NATURE.

Same synthetic world as `test_identite_visuelle.py` (drawn characters, fake DINOv2 reading the identity
from the body colour), with a search engine that answers name queries and nature-only (witness) queries
differently. Invented names only: nothing in the module may depend on who the subject is.
"""
from __future__ import annotations

import json
import math
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
from PIL import Image

ICI = Path(__file__).resolve().parent
sys.path.insert(0, str(ICI.parent / "application" / "python-services"))
sys.path.insert(0, str(ICI))
import identite_visuelle as iv  # noqa: E402
import test_identite_visuelle as monde_base  # noqa: E402

Identite = monde_base.Identite
PALETTE = [(r, g, b) for r in (20, 80, 140, 200) for g in (20, 80, 140, 200) for b in (20, 80, 140, 200)]
_couleurs = iter(PALETTE[1:])

# the named character: drawings vary (cohesion ~0.8), strongly tied to its « series » direction
HEROS = Identite("heros", next(_couleurs), "character", 2.5, 0.5)
# characters of the same universe, seen in group views: as close to the hero as the hero to himself
COMPAGNONS = [Identite(f"compagnon-{k}", next(_couleurs), "character", 2.5, 0.2) for k in range(4)]
# arbitrary characters of other universes: what a search for the nature alone returns
INCONNUS = [Identite(f"inconnu-{k}", next(_couleurs), "character", 0.0, 0.3) for k in range(6)]
# people of one kind (same outfit): name pictures and witnesses drawn from the SAME distribution
PASSANTS = [Identite(f"passant-{k}", next(_couleurs), "person", 1.2, 0.3) for k in range(14)]
DECOR = [Identite(f"decor-{k}", next(_couleurs), "person", 0.0, 0.3) for k in range(2)]
# the crowd posters of the same universe: many figures merged into ONE cut-out, all alike
FOULE = Identite("foule", next(_couleurs), "character", 2.5, 0.5)
REGISTRE = [HEROS, *COMPAGNONS, *INCONNUS, *PASSANTS, *DECOR, FOULE]


def identite_de(image: Image.Image) -> Identite | None:
    pixels = np.asarray(image.convert("RGB")).reshape(-1, 3)
    avant = pixels[pixels.min(axis=1) < 245]
    if not len(avant):
        return None
    q = (avant // 16).astype(np.int64)
    codes, comptes = np.unique(q[:, 0] * 256 + q[:, 1] * 16 + q[:, 2], return_counts=True)
    code = int(codes[comptes.argmax()])
    rgb = np.array([code // 256, (code // 16) % 16, code % 16]) * 16 + 8
    return min(REGISTRE, key=lambda ident: float(np.sum((np.array(ident.couleur) - rgb) ** 2)))


def faux_embarquer(images: list) -> np.ndarray:
    lignes = []
    for image in images:
        ident = identite_de(image)
        base = ident.base()
        ecart = monde_base._vecteur("ecart:" + __import__("hashlib").sha1(image.tobytes()).hexdigest())
        ecart = ecart - (ecart @ base) * base
        ecart /= np.linalg.norm(ecart)
        v = base + ident.dispersion * ecart
        lignes.append(v / np.linalg.norm(v))
    return np.array(lignes)


def faux_scorer(images: list, textes: list) -> np.ndarray:
    return np.zeros((len(images), len(textes)))


class Monde:
    """A fake web whose engine tells name queries (they contain the name) from nature-only queries."""

    def __init__(self, nom: str) -> None:
        self.nom = iv._normaliser(nom)
        self.images: dict[str, Image.Image] = {}
        self.par_nom: list[dict] = []
        self.temoins: list[dict] = []
        self.requetes: list[str] = []
        self.panne_temoins = False

    def publier(self, image: Image.Image, domaine: str, temoin: bool = False, url: str | None = None) -> str:
        numero = len(self.images)
        url = url or f"https://{domaine}/images/{numero}.png"
        self.images.setdefault(url, image)
        (self.temoins if temoin else self.par_nom).append(
            {"imageUrl": url, "pageUrl": f"https://{domaine}/page/{numero}", "engine": "faux"})
        return url

    def chercher(self, requete: str, limite: int) -> list[dict]:
        self.requetes.append(requete)
        if self.nom in iv._normaliser(requete):
            return list(self.par_nom)[:limite]
        if self.panne_temoins:
            raise ConnectionError("moteur d'images injoignable")
        return list(self.temoins)[:limite]

    def telecharger(self, url: str) -> Image.Image:
        return self.images[url].copy()


NOM_HEROS = "Vercingo"
CONTRAT_HEROS = monde_base.contrat((NOM_HEROS, "un personnage", "character"))
NOM_CATEGORIE = "randonneuse arctique"
CONTRAT_CATEGORIE = monde_base.contrat((NOM_CATEGORIE, "une personne", "person"))


def monde_concordant(temoins: bool = True) -> tuple[Monde, list[str], list[str]]:
    """The whole name search shows the subject: isolated drawings, and group views of its universe."""
    monde = Monde(NOM_HEROS)
    seuls = [monde.publier(monde_base.photo([HEROS], 10 + k), d)
             for k, d in enumerate(["a-bd.fr", "b-wiki.org", "c-fan.com", "d-shop.fr", "e-blog.net"])]
    groupes = [monde.publier(monde_base.photo([HEROS, COMPAGNONS[k]], 40 + k), d)
               for k, d in enumerate(["f-village.com", "g-affiche.net", "f-village.com"])]
    if temoins:
        for k, d in enumerate(["t1.com", "t2.org", "t3.net", "t4.fr", "t5.io", "t6.de"]):
            monde.publier(monde_base.photo([INCONNUS[k]], 70 + k), d, temoin=True)
    return monde, seuls, groupes


def monde_categorie(temoins: bool = True, decor: bool = True) -> Monde:
    """The name search returns DIFFERENT people of one kind; the nature search returns more of them.

    With `decor`, two unrelated cut-outs make the former « background » low (the former reference then
    accepts the group); without it, the former reference has nothing to compare with and refuses.
    """
    monde = Monde(NOM_CATEGORIE)
    for k in range(8):
        monde.publier(monde_base.photo([PASSANTS[k]], 300 + k), f"site-{k}.com")
    for k, d in enumerate(["decor-a.com", "decor-b.org"] if decor else []):
        monde.publier(monde_base.photo([DECOR[k]], 320 + k), d)
    if temoins:
        for k in range(8, 14):
            monde.publier(monde_base.photo([PASSANTS[k]], 300 + k), f"temoin-{k}.org", temoin=True)
    return monde


def etablir(monde: Monde, contrat: dict, dossier: Path, journal: Path | None = None, **options) -> dict:
    return iv.etablir(contrat, dossier / "cache", journal, chercher=monde.chercher, telecharger=monde.telecharger,
                      decouper=monde_base.faux_decouper, embarquer=faux_embarquer, scorer_texte=faux_scorer,
                      **options)


def lire_journal(journal: Path) -> dict:
    return json.loads((journal / "identite.json").read_text(encoding="utf-8"))


class TestWitnessQueries(unittest.TestCase):
    def test_witness_queries_are_the_nature_words_only(self):
        self.assertEqual(iv.construire_requetes_temoins(CONTRAT_HEROS, 0), ["character", "un personnage"])

    def test_a_nature_that_contains_the_name_is_no_witness(self):
        c = monde_base.contrat((NOM_HEROS, f"{NOM_HEROS} le grand", "character"))
        self.assertEqual(iv.construire_requetes_temoins(c, 0), ["character"])


class TestSameNatureWitnesses(unittest.TestCase):
    def test_a_search_that_agrees_everywhere_is_established_against_witnesses(self):
        monde, seuls, groupes = monde_concordant()
        with tempfile.TemporaryDirectory() as tmp:
            journal = Path(tmp) / "journal"
            dossier = etablir(monde, CONTRAT_HEROS, Path(tmp), journal)
            s = dossier["sujets"][0]
            self.assertTrue(s["etabli"], s["raison"])
            self.assertFalse(s["categorie"])
            ecrit = lire_journal(journal)
            vote = ecrit["journal"]["votes"][NOM_HEROS]
            self.assertEqual(vote["reference"], iv.REFERENCE_TEMOINS)
            self.assertGreaterEqual(vote["silhouette"], iv.SILHOUETTE_MIN)
            # witnesses are never candidates nor anchors
            urls_temoins = {t["imageUrl"] for t in monde.temoins}
            self.assertFalse({r["source_url"] for r in s["retenues"]} & urls_temoins)
            for chemin in s["ancres"]:
                with Image.open(chemin) as ancre:
                    self.assertEqual(identite_de(ancre), HEROS)
            self.assertTrue({r["source_url"] for r in s["retenues"]} <= set(seuls) | set(groupes))
            # the witness search received the nature words only
            self.assertEqual(sorted(set(monde.requetes) - set(s["requetes"])), sorted(s["requetes_temoins"]))
            par_sujet = ecrit["journal"]["temoins"]["par_sujet"][NOM_HEROS]
            self.assertEqual(par_sujet["requetes"], ["character", "un personnage"])
            self.assertEqual(par_sujet["reference"], "utilisee")
            self.assertEqual(len(par_sujet["retenus"]), 6)
            self.assertTrue((journal / "planche_identite.png").is_file())

    def test_the_same_search_without_witnesses_reproduces_the_former_refusal(self):
        # the fault of 21/11/2026, kept as the fallback: compared with the rest of its own search, the
        # concordant group looks like chance — and it is NOT called a category (nothing was measured)
        monde, _, _ = monde_concordant(temoins=False)
        with tempfile.TemporaryDirectory() as tmp:
            journal = Path(tmp) / "journal"
            s = etablir(monde, CONTRAT_HEROS, Path(tmp), journal)["sujets"][0]
            self.assertFalse(s["etabli"])
            self.assertFalse(s["categorie"])
            self.assertIn("hasard", s["raison"])
            vote = lire_journal(journal)["journal"]["votes"][NOM_HEROS]
            self.assertEqual(vote["reference"], "fond")
            self.assertIn("repli", vote["reference_motif"])
            self.assertIn("vide", vote["reference_motif"])

    def lancer(self, monde: Monde, contrat: dict, **options) -> tuple[dict, dict, list, Path]:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        journal = Path(tmp.name) / "journal"
        appels: list = []
        if "meme_individu" in options and options["meme_individu"] is not None:
            juge = options["meme_individu"]
            options["meme_individu"] = lambda a, b, n: appels.append((a, b, n)) or juge(a, b, n)
        s = etablir(monde, contrat, Path(tmp.name), journal, **options)["sujets"][0]
        vote = lire_journal(journal)["journal"]["votes"][s["nom"]]
        return s, vote, appels, journal

    def assert_indistinct(self, vote: dict) -> None:
        self.assertEqual(vote["reference"], iv.REFERENCE_TEMOINS)
        self.assertTrue(vote["tete"], "a head did form: the witnesses are what it is compared with")
        self.assertLess(vote["silhouette"], iv.SILHOUETTE_MIN)
        self.assertTrue(vote["indistinct_des_temoins"].startswith(iv.RAISON_CATEGORIE_TEMOINS))
        self.assertIn("tenue", vote["repli_ancienne_reference"])

    def test_scattered_like_the_witnesses_and_different_individuals_is_a_category(self):
        s, vote, appels, journal = self.lancer(monde_categorie(), CONTRAT_CATEGORIE,
                                               meme_individu=lambda a, b, n: False)
        self.assert_indistinct(vote)
        self.assertEqual(len(appels), 1, "the statistics alone never decide: the judge is asked")
        self.assertFalse(s["etabli"])
        self.assertTrue(s["categorie"])
        self.assertEqual(s["epreuve_des_ancres"], "individus_differents")
        self.assertTrue(s["raison"].startswith(iv.RAISON_CATEGORIE_ANCRES), s["raison"])
        self.assertIn(iv.RAISON_CATEGORIE_TEMOINS, s["raison"], "both findings are given")
        self.assertEqual((s["ancres"], s["retenues"], s["domaines"]), ([], [], []))
        self.assertIn("catégorie", vote["decision_temoins"])
        self.assertTrue((journal / "planche_identite.png").is_file())

    def test_scattered_like_the_witnesses_but_same_individual_is_established(self):
        s, vote, appels, _ = self.lancer(monde_categorie(), CONTRAT_CATEGORIE, meme_individu=lambda a, b, n: True)
        self.assert_indistinct(vote)
        self.assertTrue(s["etabli"], s["raison"])
        self.assertFalse(s["categorie"])
        self.assertEqual(s["epreuve_des_ancres"], "meme_individu")
        self.assertIn("la nature désigne déjà cette identité", vote["decision_temoins"])
        self.assertIn("pas des étrangers", vote["decision_temoins"])

    def test_scattered_like_the_witnesses_without_judge_the_former_reference_decides(self):
        # the vision cannot tell (a) category from (b) nature = subject: as before the witnesses, the
        # former reference decides — here it accepted the group (décor background) — never a category
        for juge in (None, lambda a, b, n: None):
            with self.subTest(juge=juge):
                s, vote, _, _ = self.lancer(monde_categorie(), CONTRAT_CATEGORIE, meme_individu=juge)
                self.assert_indistinct(vote)
                self.assertTrue(vote["repli_ancienne_reference"]["tenue"])
                self.assertEqual(vote["repli_ancienne_reference"]["reference"], "fond")
                self.assertTrue(s["etabli"], s["raison"])
                self.assertFalse(s["categorie"])
                self.assertEqual(s["epreuve_des_ancres"], "non_evaluee")
                self.assertIn("établi par repli", vote["decision_temoins"])

    def test_scattered_like_the_witnesses_without_judge_and_refused_by_the_former_reference(self):
        s, vote, _, _ = self.lancer(monde_categorie(decor=False), CONTRAT_CATEGORIE)
        self.assert_indistinct(vote)
        self.assertFalse(vote["repli_ancienne_reference"]["tenue"])
        self.assertFalse(s["etabli"])
        self.assertFalse(s["categorie"], "no category without an « individus_differents » from the judge")
        self.assertEqual((s["ancres"], s["retenues"], s["domaines"]), ([], [], []))
        self.assertIn(iv.RAISON_CATEGORIE_TEMOINS, s["raison"])
        self.assertIn("non établi", vote["decision_temoins"])

    def test_witnesses_that_are_the_subject_itself_and_same_individual_is_established(self):
        # a famous subject of narrow nature: the nature search returns HIM, other pictures at other
        # addresses (not duplicates). Indistinct from the witnesses — and the very same individual.
        monde, seuls, groupes = monde_concordant(temoins=False)
        for k, d in enumerate(["u1.com", "u2.org", "u3.net", "u4.fr", "u5.io", "u6.de"]):
            monde.publier(monde_base.photo([HEROS], 600 + k), d, temoin=True)
        s, vote, appels, _ = self.lancer(monde, CONTRAT_HEROS, meme_individu=lambda a, b, n: True)
        self.assert_indistinct(vote)
        self.assertEqual(len(appels), 1)
        self.assertTrue(s["etabli"], s["raison"])
        self.assertFalse(s["categorie"])
        self.assertTrue({r["source_url"] for r in s["retenues"]} <= set(seuls) | set(groupes),
                        "witnesses are never candidates, even when they are the subject")
        self.assertIn("la nature désigne déjà cette identité", vote["decision_temoins"])

    def test_witnesses_that_are_the_subject_without_judge_keep_the_former_verdict(self):
        # same world, no vision: the former reference refused this concordant search (the fault of
        # 21/11/2026) and still decides — refused, but NOT a category
        monde, _, _ = monde_concordant(temoins=False)
        for k, d in enumerate(["u1.com", "u2.org", "u3.net", "u4.fr", "u5.io", "u6.de"]):
            monde.publier(monde_base.photo([HEROS], 600 + k), d, temoin=True)
        s, vote, _, _ = self.lancer(monde, CONTRAT_HEROS)
        self.assert_indistinct(vote)
        self.assertFalse(s["etabli"])
        self.assertFalse(s["categorie"])

    def test_the_former_reference_accepted_that_category(self):
        # without witnesses, the décor cut-outs are the « background » and the category passes — the
        # second fault of 21/11/2026, which only real strangers of the same nature can see
        with tempfile.TemporaryDirectory() as tmp:
            s = etablir(monde_categorie(temoins=False), CONTRAT_CATEGORIE, Path(tmp))["sujets"][0]
        self.assertTrue(s["etabli"], s["raison"])
        self.assertFalse(s["categorie"])

    def test_witness_search_down_falls_back_and_says_so(self):
        # the former behaviour is kept: a real tight group beside unrelated pictures is established
        monde = Monde(NOM_HEROS)
        heros = [monde.publier(monde_base.photo([HEROS], 10 + k), d)
                 for k, d in enumerate(["a-bd.fr", "b-wiki.org", "c-fan.com", "a-bd.fr", "d-shop.fr"])]
        for k, d in enumerate(["x.com", "y.com"]):
            monde.publier(monde_base.photo([INCONNUS[k]], 50 + k), d)
        monde.panne_temoins = True
        with tempfile.TemporaryDirectory() as tmp:
            journal = Path(tmp) / "journal"
            s = etablir(monde, CONTRAT_HEROS, Path(tmp), journal)["sujets"][0]
            self.assertTrue(s["etabli"], s["raison"])
            self.assertEqual({r["source_url"] for r in s["retenues"]}, set(heros))
            ecrit = lire_journal(journal)["journal"]
            vote = ecrit["votes"][NOM_HEROS]
            self.assertEqual(vote["reference"], "fond")
            self.assertIn("panne", vote["reference_motif"])
            self.assertIn("panne", ecrit["temoins"]["par_sujet"][NOM_HEROS]["motif"])
            self.assertTrue(any(p["phase"].startswith("témoins") for p in ecrit["pannes"]))
            self.assertTrue(all(r.get("erreur") for r in ecrit["temoins"]["requetes"]))

    def test_empty_witness_search_falls_back_and_says_so(self):
        monde = Monde(NOM_HEROS)
        for k, d in enumerate(["a-bd.fr", "b-wiki.org", "c-fan.com", "a-bd.fr", "d-shop.fr"]):
            monde.publier(monde_base.photo([HEROS], 10 + k), d)
        for k, d in enumerate(["x.com", "y.com"]):
            monde.publier(monde_base.photo([INCONNUS[k]], 50 + k), d)
        with tempfile.TemporaryDirectory() as tmp:
            journal = Path(tmp) / "journal"
            s = etablir(monde, CONTRAT_HEROS, Path(tmp), journal)["sujets"][0]
            self.assertTrue(s["etabli"], s["raison"])
            vote = lire_journal(journal)["journal"]["votes"][NOM_HEROS]
            self.assertEqual(vote["reference"], "fond")
            self.assertIn("vide", vote["reference_motif"])

    def test_too_few_witnesses_fall_back(self):
        monde, _, _ = monde_concordant(temoins=False)
        for k, d in enumerate(["t1.com", "t2.org"]):
            monde.publier(monde_base.photo([INCONNUS[k]], 70 + k), d, temoin=True)
        with tempfile.TemporaryDirectory() as tmp:
            journal = Path(tmp) / "journal"
            etablir(monde, CONTRAT_HEROS, Path(tmp), journal)
            vote = lire_journal(journal)["journal"]["votes"][NOM_HEROS]
        self.assertEqual(vote["reference"], "fond")
        self.assertIn(f"il en faut au moins {iv.MIN_TEMOINS}", vote["reference_motif"])

    def test_a_witness_identical_to_a_candidate_is_set_aside(self):
        monde, seuls, _ = monde_concordant()
        # the subject itself, re-hosted at another address and reduced, then returned by the nature search
        meme = monde.images[seuls[0]].resize((256, 192), Image.Resampling.LANCZOS)
        copie = monde.publier(meme, "miroir-images.com", temoin=True)
        # and a candidate's very address returned again by the nature search
        monde.temoins.append({"imageUrl": seuls[1], "pageUrl": "https://b-wiki.org/page/1", "engine": "faux"})
        with tempfile.TemporaryDirectory() as tmp:
            journal = Path(tmp) / "journal"
            s = etablir(monde, CONTRAT_HEROS, Path(tmp), journal)["sujets"][0]
            self.assertTrue(s["etabli"], s["raison"])
            par_sujet = lire_journal(journal)["journal"]["temoins"]["par_sujet"][NOM_HEROS]
        retenus = {t["source_url"] for t in par_sujet["retenus"]}
        self.assertNotIn(copie, retenus)
        self.assertNotIn(seuls[1], retenus)
        motifs = {e.get("source_url") or e.get("url"): e["motif"] for e in par_sujet["ecartes"]}
        self.assertIn("identique à la découpe candidate", motifs[copie])
        self.assertIn("même adresse", motifs[seuls[1]])
        self.assertEqual(len(retenus), 6)


class TestAnchorTest(unittest.TestCase):
    def lancer(self, meme_individu, journal: bool = True):
        monde, _, _ = monde_concordant()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        dossier_journal = Path(tmp.name) / "journal" if journal else None
        dossier = etablir(monde, CONTRAT_HEROS, Path(tmp.name), dossier_journal, meme_individu=meme_individu)
        ecrit = lire_journal(dossier_journal)["journal"] if journal else None
        return dossier["sujets"][0], ecrit, dossier_journal

    def test_two_different_individuals_make_the_name_a_category(self):
        appels = []

        def differents(a, b, nature):
            appels.append((a, b, nature))
            return False

        s, ecrit, journal = self.lancer(differents)
        self.assertFalse(s["etabli"])
        self.assertTrue(s["categorie"])
        self.assertEqual(s["epreuve_des_ancres"], "individus_differents")
        self.assertEqual(s["raison"], iv.RAISON_CATEGORIE_ANCRES)
        self.assertEqual((s["ancres"], s["retenues"], s["domaines"]), ([], [], []))
        self.assertEqual(len(appels), 1)
        a, b, nature = appels[0]
        self.assertEqual(nature, "character")
        self.assertTrue(Path(a).is_file() and Path(b).is_file())
        epreuve = ecrit["epreuve_des_ancres"][NOM_HEROS]
        self.assertEqual(epreuve["resultat"], "individus_differents")
        self.assertEqual(epreuve["ancres"], [a, b])
        self.assertEqual(len(set(epreuve["domaines"])), 2, "the two anchors come from independent sources")
        self.assertTrue((journal / "planche_identite.png").is_file())

    def test_an_undecided_judge_blocks_nothing(self):
        s, ecrit, _ = self.lancer(lambda a, b, nature: None)
        self.assertTrue(s["etabli"], s["raison"])
        self.assertFalse(s["categorie"])
        self.assertEqual(s["epreuve_des_ancres"], "non_evaluee")
        self.assertEqual(ecrit["epreuve_des_ancres"][NOM_HEROS]["resultat"], "non_evaluee")

    def test_no_judge_means_not_evaluated(self):
        s, ecrit, _ = self.lancer(None)
        self.assertTrue(s["etabli"], s["raison"])
        self.assertEqual(s["epreuve_des_ancres"], "non_evaluee")
        self.assertIn("aucun juge", ecrit["epreuve_des_ancres"][NOM_HEROS]["motif"])

    def test_a_broken_judge_is_reported_and_never_a_yes(self):
        def panne(a, b, nature):
            raise TimeoutError("vision indisponible")

        s, ecrit, _ = self.lancer(panne)
        self.assertTrue(s["etabli"], s["raison"])
        self.assertEqual(s["epreuve_des_ancres"], "non_evaluee")
        self.assertTrue(any(p["phase"] == "épreuve des ancres" for p in ecrit["pannes"]))

    def test_same_individual_is_recorded_with_its_raw_votes(self):
        def meme(a, b, nature, *, votes=None):
            votes.extend([{"vote": True}, {"vote": True}, {"vote": None, "erreur": "délai"}])
            return True

        s, ecrit, _ = self.lancer(meme)
        self.assertTrue(s["etabli"], s["raison"])
        self.assertEqual(s["epreuve_des_ancres"], "meme_individu")
        self.assertEqual([v["vote"] for v in ecrit["epreuve_des_ancres"][NOM_HEROS]["votes"]], [True, True, None])

    def test_a_head_distinct_from_the_witnesses_carries_no_indistinct_note(self):
        s, ecrit, _ = self.lancer(lambda a, b, nature: True)
        vote = ecrit["votes"][NOM_HEROS]
        self.assertTrue(s["etabli"], s["raison"])
        self.assertNotIn("indistinct_des_temoins", vote)
        self.assertNotIn("decision_temoins", vote)


class TestVoteAgainstWitnesses(unittest.TestCase):
    noeuds = staticmethod(monde_base.TestVoteRules.noeuds)

    def test_witness_reference_replaces_the_background(self):
        # the whole run is the subject (head 0-3, its group views 4-5): the background says chance
        noeuds = self.noeuds(["a", "b", "c", "d", "e", "f"])
        s = np.full((6, 6), 0.70)
        s[np.ix_([0, 1, 2, 3], [0, 1, 2, 3])] = 0.75
        np.fill_diagonal(s, 1.0)
        refus = iv.voter(list(range(6)), noeuds, s)
        self.assertIsNone(refus["groupe"])
        self.assertFalse(refus["categorie"])
        temoins = np.full((6, 5), 0.30)
        vote = iv.voter(list(range(6)), noeuds, s, similarites_temoins=temoins)
        self.assertEqual(vote["reference"], iv.REFERENCE_TEMOINS)
        self.assertIsNotNone(vote["groupe"])
        self.assertAlmostEqual(vote["reference_mediane"], 0.30)

    def test_head_no_closer_than_witnesses_is_noted_not_a_category(self):
        # the statistics alone never make a category: the head is kept for the anchor test, with the
        # finding and the former reference's verdict as fallback
        noeuds = self.noeuds(["a", "b", "c", "d", "e", "f"])
        s = np.full((6, 6), 0.30)
        s[np.ix_([0, 1, 2, 3], [0, 1, 2, 3])] = 0.75
        np.fill_diagonal(s, 1.0)
        vote = iv.voter(list(range(6)), noeuds, s, similarites_temoins=np.full((6, 5), 0.72))
        self.assertEqual(vote["groupe"], [0, 1, 2, 3])
        self.assertFalse(vote["categorie"])
        self.assertIsNone(vote["raison"])
        self.assertTrue(vote["indistinct_des_temoins"].startswith(iv.RAISON_CATEGORIE_TEMOINS))
        repli = vote["repli_ancienne_reference"]
        self.assertEqual((repli["reference"], repli["tenue"]), ("fond", True))
        self.assertGreaterEqual(repli["silhouette"], iv.SILHOUETTE_MIN)

    def test_the_former_reference_verdict_is_kept_when_it_refuses(self):
        noeuds = self.noeuds(["a", "b", "c", "d", "e", "f"])
        s = np.full((6, 6), 0.70)
        s[np.ix_([0, 1, 2, 3], [0, 1, 2, 3])] = 0.75
        np.fill_diagonal(s, 1.0)
        vote = iv.voter(list(range(6)), noeuds, s, similarites_temoins=np.full((6, 5), 0.74))
        self.assertEqual(vote["groupe"], [0, 1, 2, 3])
        repli = vote["repli_ancienne_reference"]
        self.assertFalse(repli["tenue"])
        self.assertIn("hasard", repli["raison"])

    def test_median_resists_a_few_witnesses_that_are_the_subject(self):
        noeuds = self.noeuds(["a", "b", "c", "d", "e", "f"])
        s = np.full((6, 6), 0.30)
        s[np.ix_([0, 1, 2, 3], [0, 1, 2, 3])] = 0.75
        np.fill_diagonal(s, 1.0)
        temoins = np.full((6, 6), 0.25)
        temoins[:, :2] = 0.80  # two witnesses are in fact the subject
        vote = iv.voter(list(range(6)), noeuds, s, similarites_temoins=temoins)
        self.assertIsNotNone(vote["groupe"])


class TestDefaultSameIndividualJudge(unittest.TestCase):
    def ancres(self, racine: Path) -> tuple[str, str]:
        chemins = []
        for k, ident in enumerate((PASSANTS[0], PASSANTS[1])):
            chemin = racine / "sujet" / f"ancre_{k + 1}.png"
            chemin.parent.mkdir(parents=True, exist_ok=True)
            monde_base.faux_decouper(monde_base.photo([ident], 500 + k)).save(chemin)
            chemins.append(str(chemin))
        return chemins[0], chemins[1]

    def test_strict_majority(self):
        self.assertIs(iv.majorite_stricte([False, False, True]), False)
        self.assertIs(iv.majorite_stricte([True, None, True]), True)
        self.assertIsNone(iv.majorite_stricte([True, None, False]))
        self.assertIsNone(iv.majorite_stricte([None, None, True]))
        self.assertIsNone(iv.majorite_stricte([]))

    def test_majority_of_votes_with_alternated_order_and_raw_votes(self):
        import vlm_judge
        reponses = iter([{"meme_individu": False, "fondement": "distinct_identity", "justification": "deux visages"},
                         {"meme_individu": True}, {"meme_individu": "false", "fondement": "distinct_identity"}])
        vues = []

        def faux_vlm(images, question, timeout=90):
            vues.append(list(images))
            return next(reponses)

        with tempfile.TemporaryDirectory() as tmp:
            a, b = self.ancres(Path(tmp))
            votes: list = []
            with mock.patch.object(vlm_judge, "ask_vlm", faux_vlm):
                decision = iv.meme_individu_par_defaut(a, b, "person", votes=votes)
                again = iv.meme_individu_par_defaut(a, b, "person")  # from the cache: no new call
        self.assertIs(decision, False)
        self.assertIs(again, False)
        self.assertEqual(len(vues), iv.VOTES_MEME_INDIVIDU)
        self.assertEqual(vues[1], vues[0][::-1])
        self.assertEqual([v["vote"] for v in votes], [False, True, False])
        self.assertEqual([v["ordre"] for v in votes], ["AB", "BA", "AB"])

    def test_any_failure_gives_none_never_true(self):
        import vlm_judge

        def en_panne(images, question, timeout=90):
            raise ConnectionError("ollama injoignable")

        with tempfile.TemporaryDirectory() as tmp:
            a, b = self.ancres(Path(tmp))
            votes: list = []
            with mock.patch.object(vlm_judge, "ask_vlm", en_panne):
                self.assertIsNone(iv.meme_individu_par_defaut(a, b, "person", votes=votes))
            self.assertTrue(all(v["vote"] is None and v["erreur"] for v in votes))
            with mock.patch.object(vlm_judge, "ask_vlm", lambda *x, **y: {"meme_individu": "peut-être"}):
                self.assertIsNone(iv.meme_individu_par_defaut(a, b, "person"))
            # one yes among failures is not a majority
            reponses = iter([{"meme_individu": True}, ValueError("json"), ValueError("json")])

            def mixte(images, question, timeout=90):
                r = next(reponses)
                if isinstance(r, Exception):
                    raise r
                return r

            with mock.patch.object(vlm_judge, "ask_vlm", mixte):
                self.assertIsNone(iv.meme_individu_par_defaut(a, b, "person"))
            self.assertIsNone(iv.meme_individu_par_defaut(a, str(Path(tmp) / "absente.png"), "person"))


def affiche_de_foule(graine: int) -> Image.Image:
    """Several figures drawn so close that the background removal keeps them as ONE component."""
    import random
    from PIL import ImageDraw

    rng = random.Random(graine)
    image = Image.new("RGB", (420, 260), (255, 255, 255))
    dessin = ImageDraw.Draw(image)
    for k in range(6):  # two overlapping rows: a crowd, not a banner-shaped strip
        monde_base.dessiner(dessin, FOULE, 140 + 60 * (k % 3) + rng.uniform(-6, 6),
                            100 + 55 * (k // 3) + rng.uniform(-8, 8), rng.uniform(0.9, 1.05), rng)
    return image


def clip_qui_compte(images: list, textes: list) -> np.ndarray:
    """Fake CLIP that reads plurality: a crowd cut-out matches « a group of several … », a lone figure « a single … »."""
    scores = np.zeros((len(images), len(textes)))
    for i, image in enumerate(images):
        foule = identite_de(image) == FOULE
        for j, texte in enumerate(textes):
            if texte.startswith("a group of several"):
                scores[i, j] = 25.0 if foule else 20.0
            elif texte.startswith("a single"):
                scores[i, j] = 20.0 if foule else 25.0
    return scores


def monde_des_foules() -> tuple[Monde, list[str], list[str]]:
    """Crowd posters on FIVE sites, the subject alone (five drawings) on THREE: the rejeu of 21/11/2026."""
    monde = Monde(NOM_HEROS)
    foules = [monde.publier(affiche_de_foule(800 + k), d)
              for k, d in enumerate(["p-affiche.com", "q-shop.fr", "r-wall.net", "s-ecole.es", "t-blog.org"])]
    seuls = [monde.publier(monde_base.photo([HEROS], 10 + k), d)
             for k, d in enumerate(["a-bd.fr", "b-wiki.org", "c-fan.com", "a-bd.fr", "b-wiki.org"])]
    for k, d in enumerate(["t1.com", "t2.org", "t3.net", "t4.fr", "t5.io", "t6.de"]):
        monde.publier(monde_base.photo([INCONNUS[k]], 70 + k), d, temoin=True)
    return monde, foules, seuls


def lancer_avec(monde: Monde, scorer, tmp: Path, **options) -> tuple[dict, dict]:
    journal = tmp / "journal"
    dossier = iv.etablir(CONTRAT_HEROS, tmp / "cache", journal, chercher=monde.chercher,
                         telecharger=monde.telecharger, decouper=monde_base.faux_decouper,
                         embarquer=faux_embarquer, scorer_texte=scorer, **options)
    return dossier["sujets"][0], lire_journal(journal)["journal"]


class TestImagesOfSeveralSubjects(unittest.TestCase):
    def test_the_fake_world_reproduces_the_fault_without_the_plural_law(self):
        # a scorer blind to plurality: the crowds win on support (5 sites against 3), as on 21/11/2026
        monde, foules, _ = monde_des_foules()
        with tempfile.TemporaryDirectory() as tmp:
            s, journal = lancer_avec(monde, faux_scorer, Path(tmp))
        self.assertTrue(s["etabli"], s["raison"])
        self.assertTrue({r["source_url"] for r in s["retenues"]} <= set(foules))
        self.assertEqual(len(journal["votes"][NOM_HEROS]["composantes"][0]["domaines"]), 5)

    def test_crowds_are_set_aside_and_the_subject_alone_is_retained(self):
        monde, foules, seuls = monde_des_foules()
        with tempfile.TemporaryDirectory() as tmp:
            s, journal = lancer_avec(monde, clip_qui_compte, Path(tmp))
            self.assertTrue(s["etabli"], s["raison"])
            self.assertEqual({r["source_url"] for r in s["retenues"]}, set(seuls))
            for chemin in s["ancres"]:
                with Image.open(chemin) as ancre:
                    self.assertEqual(identite_de(ancre), HEROS)
            # the crowds stay visible, with their reason
            ecartees = [d for d in journal["decoupes"] if d["source_url"] in foules]
            self.assertEqual(len(ecartees), 5)
            for d in ecartees:
                self.assertTrue(d["pluriel"])
                self.assertIsNone(d["sujet"])
                self.assertEqual(d["sujet_pressenti"], NOM_HEROS)
                self.assertIn("image de plusieurs sujets", d["decision"])
                self.assertGreaterEqual(d["ecart_pluriel"], math.log(iv.RAPPORT_CLIP_MIN))
            self.assertEqual(len(journal["pluralite"]["ecartees"]), 5)
            self.assertEqual(journal["pluralite"]["textes"]["character"],
                             ["a single character", "a group of several character"])
            self.assertTrue(Path(tmp, "journal", "planche_identite.png").is_file())

    def test_without_crowds_nothing_changes(self):
        for monde_fn in (lambda: monde_concordant()[0], monde_categorie):
            with self.subTest(monde=monde_fn), tempfile.TemporaryDirectory() as tmp1, \
                    tempfile.TemporaryDirectory() as tmp2:
                contrat = CONTRAT_HEROS if monde_fn is not monde_categorie else CONTRAT_CATEGORIE
                avant = etablir(monde_fn(), contrat, Path(tmp1))["sujets"][0]
                apres = iv.etablir(contrat, Path(tmp2) / "cache", None, chercher=(m := monde_fn()).chercher,
                                   telecharger=m.telecharger, decouper=monde_base.faux_decouper,
                                   embarquer=faux_embarquer, scorer_texte=clip_qui_compte)["sujets"][0]
                self.assertEqual(apres["etabli"], avant["etabli"])
                self.assertEqual({r["source_url"] for r in apres["retenues"]},
                                 {r["source_url"] for r in avant["retenues"]})

    def test_a_crowd_returned_as_witness_is_not_a_witness(self):
        monde, _, _ = monde_concordant()
        foule = monde.publier(affiche_de_foule(900), "collage.com", temoin=True)
        with tempfile.TemporaryDirectory() as tmp:
            s, journal = lancer_avec(monde, clip_qui_compte, Path(tmp))
        self.assertTrue(s["etabli"], s["raison"])
        par_sujet = journal["temoins"]["par_sujet"][NOM_HEROS]
        self.assertNotIn(foule, {t["source_url"] for t in par_sujet["retenus"]})
        self.assertTrue(any(e.get("source_url") == foule and "plusieurs" in e["motif"] for e in par_sujet["ecartes"]))

    def test_a_broken_scorer_filters_nothing_and_says_so(self):
        def casse(images, textes):
            if any(t.startswith("a group of several") for t in textes):
                raise RuntimeError("CLIP absent")
            return np.zeros((len(images), len(textes)))

        monde, foules, _ = monde_des_foules()
        with tempfile.TemporaryDirectory() as tmp:
            s, journal = lancer_avec(monde, casse, Path(tmp))
        self.assertTrue(any(p["phase"] == "pluralité des découpes" for p in journal["pannes"]))
        self.assertFalse(any(d["pluriel"] for d in journal["decoupes"]))


class ReadTimeout(Exception):
    """Stand-in for requests' ReadTimeout."""


class TestVisionDelays(unittest.TestCase):
    def ancres(self, racine: Path) -> tuple[str, str]:
        return TestDefaultSameIndividualJudge.ancres(self, racine)

    def test_the_first_vote_pays_the_cold_load_the_next_ones_are_short(self):
        import vlm_judge
        delais = []

        def faux_vlm(images, question, timeout=None):
            delais.append(timeout)
            return {"meme_individu": True}

        with tempfile.TemporaryDirectory() as tmp:
            a, b = self.ancres(Path(tmp))
            votes: list = []
            with mock.patch.object(vlm_judge, "ask_vlm", faux_vlm):
                self.assertIs(iv.meme_individu_par_defaut(a, b, "person", votes=votes), True)
        self.assertEqual(delais, [iv.DELAI_VISION_FROID_S, iv.DELAI_VISION_CHAUD_S, iv.DELAI_VISION_CHAUD_S])
        self.assertGreater(iv.DELAI_VISION_FROID_S, iv.DELAI_VISION_CHAUD_S)
        self.assertEqual([v["delai_s"] for v in votes], delais)

    def test_a_cold_expiry_is_a_null_vote_and_stops_the_waiting(self):
        import vlm_judge
        appels = []

        def expire(images, question, timeout=None):
            appels.append(timeout)
            raise ReadTimeout("HTTPConnectionPool(host='127.0.0.1', port=11434): Read timed out.")

        with tempfile.TemporaryDirectory() as tmp:
            a, b = self.ancres(Path(tmp))
            votes: list = []
            with mock.patch.object(vlm_judge, "ask_vlm", expire):
                self.assertIsNone(iv.meme_individu_par_defaut(a, b, "person", votes=votes))
        self.assertEqual(appels, [iv.DELAI_VISION_FROID_S], "the remaining votes are not launched")
        self.assertEqual([v["vote"] for v in votes], [None, None, None])
        self.assertIn("non lancé", votes[1]["erreur"])

    def test_a_warm_expiry_is_a_null_vote_never_a_yes(self):
        import vlm_judge
        reponses = iter([{"meme_individu": True}, ReadTimeout("read timed out"), {"meme_individu": False, "fondement": "distinct_identity"}])

        def mixte(images, question, timeout=None):
            r = next(reponses)
            if isinstance(r, Exception):
                raise r
            return r

        with tempfile.TemporaryDirectory() as tmp:
            a, b = self.ancres(Path(tmp))
            votes: list = []
            with mock.patch.object(vlm_judge, "ask_vlm", mixte):
                self.assertIsNone(iv.meme_individu_par_defaut(a, b, "person", votes=votes))
        self.assertEqual([v["vote"] for v in votes], [True, None, False])

    def test_an_out_of_memory_failure_frees_the_card_and_retries_once(self):
        import memoire_gpu
        import vlm_judge
        reponses = iter([RuntimeError("CUDA error: out of memory"), {"meme_individu": False, "fondement": "distinct_identity"},
                         {"meme_individu": False, "fondement": "distinct_identity"}, {"meme_individu": False, "fondement": "distinct_identity"}])
        liberations = []

        def faux_vlm(images, question, timeout=None):
            r = next(reponses)
            if isinstance(r, Exception):
                raise r
            return r

        with tempfile.TemporaryDirectory() as tmp:
            a, b = self.ancres(Path(tmp))
            with mock.patch.object(vlm_judge, "ask_vlm", faux_vlm), \
                    mock.patch.object(memoire_gpu, "faire_place", lambda **kw: liberations.append(kw) or {}):
                self.assertIs(iv.meme_individu_par_defaut(a, b, "person"), False)
        self.assertEqual(len(liberations), 1)

    def test_describing_the_anchors_gets_the_cold_delay(self):
        import vlm_judge
        delais = []

        def faux_vlm(images, question, timeout=None):
            delais.append(timeout)
            return {"plan_du_corps": "biped", "vetements": "none", "couleurs": ["red"], "style_origine": "cel_2d"}

        with tempfile.TemporaryDirectory() as tmp:
            a, _ = self.ancres(Path(tmp))
            with mock.patch.object(vlm_judge, "ask_vlm", faux_vlm):
                iv.decrire_par_defaut([a], "person")
        self.assertEqual(delais, [iv.DELAI_VISION_FROID_S])


class TestVuesAlternatives(unittest.TestCase):
    def setUp(self):
        cache = tempfile.TemporaryDirectory()
        self.addCleanup(cache.cleanup)
        self.cache = Path(cache.name)
        self.image = Image.new("RGBA", (16, 16))
        self.noeuds = [
            iv.Noeud(str(m), self.image, f"image-{m}", [0, 0, 16, 16], 1.0, False,
                     f"site-{m}.org", f"https://site-{m}.org/image.png", "", sujet=0)
            for m in range(7)
        ]
        self.similarites = np.full((7, 7), 0.45)
        self.similarites[:4, :4] = 0.94
        self.similarites[4:, 4:] = 0.91
        np.fill_diagonal(self.similarites, 1)
        self.temoins = np.full((7, 6), 0.2)
        self.vote = iv.choisir_tete(list(range(7)), self.noeuds, self.similarites)
        self.racines = (0, 1)
        self.ancres = [str(iv._ecrire_png(self.image, self.cache / f"{m}.png")) for m in self.racines]
        self.journal = {}

    def corroborer(self, juge):
        return iv._corroborer_vues_alternatives(
            0, self.vote, {0: self.vote["tete"]}, self.noeuds, self.similarites, self.temoins,
            self.racines, self.ancres, "character", juge, self.cache, CONTRAT_HEROS, self.journal)

    @staticmethod
    def reponse(fondement="same_identity", decision=True):
        return {"reponse": {"meme_individu": decision, "fondement": fondement,
                            "justification": "Same distinctive outline and junction visible in both images."}}

    def juge_affirmatif(self, a, b, nature, *, votes):
        votes.extend([self.reponse()] * iv.VOTES_MEME_INDIVIDU)
        return True

    def test_triangle_uses_two_direct_links_and_admits_the_less_dense_component(self):
        self.assertEqual(self.vote["rivales"], [])
        juge = mock.Mock(side_effect=self.juge_affirmatif)
        vues = self.corroborer(juge)
        self.assertEqual(len(vues), 1)
        vue = vues[0]
        self.assertEqual(vue["statut"], "verifiee")
        self.assertTrue(Path(vue["chemin"]).is_file())
        a, b = vue["chemin"], vue["corroboration"]["chemin"]
        self.assertEqual([appel.args[:2] for appel in juge.call_args_list],
                         [(a, b), (a, self.ancres[0]), (b, self.ancres[1])])
        trace, = self.journal["vues_alternatives"][NOM_HEROS]
        self.assertEqual(trace["cohesion"], 0.91)
        self.assertEqual(trace["reference_mediane"], 0.2)
        self.assertEqual(trace["paires_reference"], 18)

    def test_missing_foundation_or_distinct_identity_breaks_the_triangle(self):
        for fondement, decision in ((None, True), ("distinct_identity", False)):
            with self.subTest(fondement=fondement):
                self.journal = {}

                def doute(a, b, nature, *, votes):
                    if b == self.ancres[1]:
                        votes.extend([self.reponse(), self.reponse(), self.reponse(fondement, decision)])
                        if fondement is None:
                            votes[1] = self.reponse(None)
                        return True
                    return self.juge_affirmatif(a, b, nature, votes=votes)

                self.assertEqual(self.corroborer(doute), [])
                trace, = self.journal["vues_alternatives"][NOM_HEROS]
                self.assertEqual(trace["statut"], "triangle_non_verifie")
                self.assertEqual(len(trace["epreuves"]), 3)

    def test_timeout_and_legacy_boolean_never_promote(self):
        for juge in (mock.Mock(side_effect=TimeoutError), lambda a, b, nature: True):
            with self.subTest(juge=juge):
                self.journal = {}
                self.assertEqual(self.corroborer(juge), [])
                trace, = self.journal["vues_alternatives"][NOM_HEROS]
                self.assertEqual(trace["statut"], "triangle_non_verifie")
                self.assertEqual(len(trace["epreuves"]), 1)

    def test_mirrors_across_domains_are_not_independent(self):
        for noeud in self.noeuds[4:]:
            noeud.domaines_miroirs = ["agence.org"]
        juge = mock.Mock(side_effect=self.juge_affirmatif)
        self.assertEqual(self.corroborer(juge), [])
        juge.assert_not_called()
        trace, = self.journal["vues_alternatives"][NOM_HEROS]
        self.assertEqual(trace["statut"], "sources_non_independantes")

    def test_establish_exposes_only_verified_output_and_requires_opt_in_and_verified_root(self):
        monde, _, _ = monde_concordant()
        vue = {"chemin": "/view.png", "statut": "verifiee"}
        cas = [(False, True, []), (True, None, []), (True, True, [vue])]
        for actif, racine, attendu in cas:
            with self.subTest(actif=actif, racine=racine):
                with mock.patch.object(iv, "_corroborer_vues_alternatives", return_value=[vue]) as produire:
                    dossier = etablir(monde, CONTRAT_HEROS, self.cache,
                                       meme_individu=lambda a, b, nature: racine,
                                       corroborer_alternatives=actif)
                sujet, = dossier["sujets"]
                self.assertTrue(sujet["etabli"])
                self.assertEqual(sujet["vues_alternatives"], attendu)
                self.assertEqual(produire.call_count, bool(attendu))


if __name__ == "__main__":
    unittest.main()


def test_un_etat_different_ne_prouve_pas_une_identite_distincte():
    assert iv._lire_vote_meme_individu({"meme_individu": False}) is None
    assert iv._lire_vote_meme_individu({"meme_individu": False, "fondement": "state_or_view_only"}) is None
    assert iv._lire_vote_meme_individu({"meme_individu": False, "fondement": "same_identity"}) is None
    assert iv._lire_vote_meme_individu({"meme_individu": False, "fondement": "distinct_identity"}) is False
    assert iv._lire_vote_meme_individu({"meme_individu": True, "fondement": "same_identity"}) is True
