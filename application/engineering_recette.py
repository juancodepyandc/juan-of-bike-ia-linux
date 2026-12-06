"""Recette finale d'un projet conçu depuis une demande : l'objet livré est-il celui demandé, à l'échelle demandée, et
fonctionne-t-il ?

`depuis_demande` (engineering_conception) enchaîne cahier, dimensionnement, électricité, mise en volume ou assemblage,
dynamique et dossier. Chaque étape a ses propres contrôles ; la recette les relit tous et ajoute ceux qui ne
dépendent que du résultat final :

- échelle : chaque grandeur chiffrée de la demande se retrouve dans le cahier (`verifier_cahier_fidele`), et
  l'encombrement mesuré sur la maquette 3D livrée (glTF relu) tient dans les dimensions maximales du cahier ;
  la hauteur d'un robot à pattes est celle demandée (contrôle de la mise en volume) ;
- fonctionnement : toutes les vérifications du dossier (dimensionnement, électricité, protections, netlist,
  dynamique) et tous les contrôles de la maquette (chocs, débattements, appuis, physique) ;
- complétude : chaque livrable attendu d'un dossier d'ingénieur est présent (nomenclature réelle, gamme, schéma,
  netlist, protections, maquette, rendus) ; ce que la chaîne ne fait pas encore est écrit « non couvert », jamais tu.

Verdict « prêt » seulement si l'échelle et le fonctionnement sont tenus et qu'aucun livrable attendu ne manque.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

TOLERANCE_ENCOMBREMENT = 0.01      # 1 % au-dessus d'une dimension maximale (arrondis de maillage)


def encombrement_mm(glb: str | Path) -> list[float] | None:
    """Étendue de la scène glTF (mètres) en mm, triée décroissante ; None si illisible."""
    try:
        import trimesh
        sc = trimesh.load(str(glb), force="scene")
        lo, hi = sc.bounds
    except Exception:          # fichier absent ou illisible : la recette le signale comme livrable manquant
        return None
    return sorted((float(x) * 1000.0 for x in (hi - lo)), reverse=True)


def _glb_principal(res: dict[str, Any]) -> str | None:
    f = (res.get("assemblage") or {}).get("fichiers") or {}
    for cle in ("glb_presentation", "assemblage", "glb"):
        if isinstance(f.get(cle), str) and Path(f[cle]).is_file():
            return f[cle]
    return None


def _ligne(critere: str, ok: bool | None, detail: str = "") -> dict[str, Any]:
    return {"critere": critere, "ok": ok, "detail": detail}


def recette(demande: str, res: dict[str, Any]) -> dict[str, Any]:
    from application import engineering_conception as ec
    d = res.get("conception") or {}
    cdc = d.get("cahier_des_charges") or {}
    echelle: list[dict[str, Any]] = []
    # 1. grandeurs de la demande retrouvées dans le cahier
    infideles = ec.verifier_cahier_fidele(demande, cdc) if cdc else ["aucun cahier des charges"]
    echelle.append(_ligne("chaque grandeur chiffrée de la demande est dans le cahier", not infideles, " ; ".join(infideles)[:300]))
    # 2. encombrement de la maquette livrée dans les dimensions maximales
    glb = _glb_principal(res)
    dims = [float(x) for x in cdc.get("dimensions_max_mm") or [] if isinstance(x, (int, float)) and x > 0]
    ext = encombrement_mm(glb) if glb else None
    sans_maquette = res.get("assemblage") is None      # chaîne lancée sans mise en volume : rien à mesurer
    if dims and not sans_maquette:
        if ext is None:
            echelle.append(_ligne("encombrement mesuré ≤ dimensions maximales du cahier", False, "aucune maquette 3D lisible"))
        else:
            lim = sorted(dims, reverse=True)
            ok = all(e <= l * (1 + TOLERANCE_ENCOMBREMENT) for e, l in zip(ext, lim))
            echelle.append(_ligne("encombrement mesuré ≤ dimensions maximales du cahier", ok,
                                  f"maquette {' × '.join(f'{e:.0f}' for e in ext)} mm pour au plus "
                                  f"{' × '.join(f'{l:g}' for l in lim)} mm"))
    controles = (res.get("assemblage") or {}).get("controles") or {}
    for nom, ok in controles.items():
        if "hauteur" in nom:
            echelle.append(_ligne(nom, bool(ok)))
    # 3. fonctionnement : toutes les vérifications calculées et tous les contrôles de la maquette
    fonctionnement: list[dict[str, Any]] = []
    verifs = d.get("verifications") or []
    ko = [v for v in verifs if not v.get("ok")]
    fonctionnement.append(_ligne(f"vérifications du dossier ({len(verifs)} : dimensionnement, électricité, protections, "
                                 "netlist, dynamique)", bool(verifs) and not ko,
                                 " ; ".join(f"{v['critere']} = {v.get('valeur')} (seuil {v.get('seuil')})" for v in ko[:6])))
    if res.get("assemblage"):
        ko_c = [k for k, v in controles.items() if not v and "hauteur" not in k]
        fonctionnement.append(_ligne(f"contrôles de la maquette 3D ({len(controles)})", bool(controles) and not ko_c,
                                     " ; ".join(ko_c[:6]) or (res["assemblage"].get("raison") or "")))
    dyn = d.get("dynamique")
    if dyn:
        fonctionnement.append(_ligne("mouvement simulé (dynamique) conforme", bool(d.get("conforme")),
                                     "marche ou mouvement simulés puis rebouclés sur le dimensionnement"))
    ecarts = d.get("ecarts") or []
    fonctionnement.append(_ligne("aucun écart ouvert dans le dossier", not ecarts, " ; ".join(ecarts[:6])[:300]))
    # 4. complétude du dossier d'ingénieur
    a = d.get("architecture_electrique") or {}
    fichiers = res.get("fichiers") or {}
    completude = [
        _ligne("nomenclature de pièces réelles (référence et source)", bool(d.get("nomenclature")) and all(
            l.get("ref") and l.get("source") for l in d.get("nomenclature") or [])),
        _ligne("gamme de câblage, réglage et essais", len(d.get("gamme_electrique") or []) >= 5),
    ]
    if a:
        completude += [
            _ligne("architecture électrique : source, fils, protections", bool(a.get("source") and a.get("fils") and a.get("protections"))),
            _ligne("netlist KiCad et netlist neutre écrites", bool(fichiers.get("netlist_kicad") and fichiers.get("netlist"))),
        ]
    if a:
        organes = {o["organe"] for o in d.get("organes_usage") or []}
        attendus = {"commande marche/arrêt"} | ({"port de charge", "trappe d'accès batterie"}
                                               if any(c.get("energie_Wh") for ss in d.get("sous_systemes") or []
                                                      for c in ss.get("composants") or []) else set())
        completude.append(_ligne("organes d'usage définis (charge, accès batterie, commande, arrêt)", attendus <= organes,
                                 ", ".join(sorted(attendus - organes))))
    # firmware : généré pour chaque microcontrôleur à brochage ; une compilation ratée bloque, une compilation non
    # vérifiable (chaîne absente) est dite dans « non couvert »
    a_firmware = any(ss.get("brochage") or ss.get("controleur") for ss in d.get("sous_systemes") or [])
    projets = d.get("firmware") or []
    non_verifie = []
    if a_firmware:
        completude.append(_ligne("firmware généré (projet PlatformIO depuis le brochage, ou configuration du contrôleur de vol)",
                                 bool(projets) and bool(fichiers.get("firmware")), ""))
        for p in projets:
            comp = p.get("compilation")
            if comp is None:
                continue
            if comp.get("ok") is None:
                non_verifie.append(f"compilation du firmware {p['env']} : {comp.get('detail')}")
            else:
                fonctionnement.append(_ligne(f"firmware {p['env']} compilé ({comp.get('outil')})", bool(comp["ok"]),
                                             str(comp.get("detail") or "")[:300]))
    if res.get("assemblage") is not None:
        completude.append(_ligne("maquette 3D livrée", glb is not None, glb or ""))
    acces = d.get("acces")
    if acces is not None:
        ko_a = [a["fonction"] for a in acces if not a.get("ok")]
        completude.append(_ligne("organes d'usage découpés dans la coque 3D (trappe, capot de service, arrêt d'urgence)",
                                 bool(acces) and not ko_a, ", ".join(ko_a)))
    non_couvert = ([] if acces is not None else ["organes d'usage (charge, trappes, voyants) découpés dans le carénage 3D"]) + non_verifie + (["firmware de base"] if not a_firmware and a else []) + ["faisceau : longueurs tirées de la maquette",
                   "carte de distribution routée (chantier des cartes électroniques)"]
    if sans_maquette:
        non_couvert.insert(0, "maquette 3D non demandée : encombrement non mesuré")
    blocs = {"echelle": echelle, "fonctionnement": fonctionnement, "completude": completude}
    pret = all(l["ok"] for b in blocs.values() for l in b)
    out = {"verdict": "prêt" if pret else "à reprendre", **blocs, "non_couvert": non_couvert,
           "bloquants": [l["critere"] + (f" : {l['detail']}" if l["detail"] else "") for b in blocs.values() for l in b if not l["ok"]]}
    return out


def recette_markdown(r: dict[str, Any]) -> str:
    lignes = [f"# Recette : {r['verdict']}", ""]
    for titre, cle in (("Échelle", "echelle"), ("Fonctionnement", "fonctionnement"), ("Complétude", "completude")):
        lignes += [f"## {titre}", ""]
        lignes += [f"- {'OK' if l['ok'] else 'NON'} : {l['critere']}" + (f" ({l['detail']})" if l["detail"] else "") for l in r[cle]]
        lignes.append("")
    lignes += ["## Non couvert par la chaîne (à faire à la main)", ""] + [f"- {x}" for x in r["non_couvert"]]
    return "\n".join(lignes) + "\n"


def ecrire_recette(r: dict[str, Any], sortie: Path) -> dict[str, str]:
    sortie = Path(sortie)
    (sortie / "recette.json").write_text(json.dumps(r, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    (sortie / "recette.md").write_text(recette_markdown(r), encoding="utf-8")
    return {"recette": str(sortie / "recette.json"), "recette_md": str(sortie / "recette.md")}
