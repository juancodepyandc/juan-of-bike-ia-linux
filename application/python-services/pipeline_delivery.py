"""Preserve a produced mesh after failed validation without declaring success."""
from pathlib import Path
import json
import os
import time
import struct


def valid_mesh(path):
    try:
        with Path(path).open('rb') as stream:
            magic,version,size=struct.unpack('<4sII',stream.read(12))
            if magic!=b'glTF' or version!=2 or size!=Path(path).stat().st_size:return False
            doc=None;binary=0
            while stream.tell()<size:
                length,kind=struct.unpack('<II',stream.read(8))
                if length%4 or stream.tell()+length>size:return False
                if kind==0x4E4F534A:doc=json.loads(stream.read(length))
                else:
                    if kind==0x004E4942:binary=length
                    stream.seek(length,1)
            if not doc or not binary:return False
            accessors=doc.get('accessors',[])
            return any(p.get('mode',4) in {4,5,6} and isinstance(p.get('attributes',{}).get('POSITION'),int) and
                       0<=p['attributes']['POSITION']<len(accessors) and
                       accessors[p['attributes']['POSITION']].get('count',0)>=3
                       for m in doc.get('meshes',[]) for p in m.get('primitives',[]))
    except (OSError,ValueError,TypeError,struct.error):return False


SCENE_ARTIFACT_ROLES = ("scene_couleurs", "scene_visite", "scene_maquette", "scene_geometrie")


def scene_artifacts(result):
    """Return declared scene variants with their delivery roles."""
    delivery = result.get("livraison")
    if not isinstance(delivery, dict):
        return {}
    return {role: delivery[role] for role in SCENE_ARTIFACT_ROLES if delivery.get(role) is not None}


def receipt_artifacts(result):
    """Bind the primary asset and its announced scene and game variants."""
    paths = [result.get("final_mesh")]
    if result.get("is_scene"):
        paths.extend(scene_artifacts(result).values())
    delivery = result.get("livraison")
    if isinstance(delivery, dict):
        paths.extend(path for role, path in delivery.items() if isinstance(role, str) and role.endswith("_jeu"))
    artifacts = []
    for value in paths:
        if not value:
            continue
        path = Path(value).resolve()
        if result.get("ok") or path.is_file():
            artifacts.append(path)
    return list(dict.fromkeys(artifacts))


def preserve_failed_mesh(result, output_dir, run_id):
    if result.get('ok'):return result
    output_dir=Path(output_dir)
    if run_id and (output_dir.name in {'conversations','3d','output'} or (output_dir/run_id).is_dir()):
        output_dir=output_dir/run_id
    root=output_dir.parent if output_dir.name in {'work','models'} and output_dir.parent.name==run_id else output_dir
    # Une livraison deja rangee n'est pas rangee une seconde fois. Mesure le 21/11/2026 (banc, personnage anime
    # refuse par le juge) : `final_mesh` designait alors le fichier ANIME, et le second rangement l'a pose a la
    # place de modele/modele_couleurs.glb — le modele statique etait ecrase par le fichier anime, et
    # mouvement/mouvement_couleurs.glb disparaissait. Le refus arrive apres le rangement : les fichiers sont deja
    # a leur place, le resultat le dit, rien n'est deplace.
    rangee=result.get('livraison') if isinstance(result.get('livraison'),dict) else {}
    variantes = scene_artifacts(result) if result.get("is_scene") else {}
    if variantes:
        chemins = [result.get("final_mesh"), *variantes.values()]
        produit = any(valid_mesh(chemin) for chemin in dict.fromkeys(c for c in chemins if isinstance(c, str)))
        return {**result, "mesh_produced": produit, "validation_status": "failed", "livraison_deja_rangee": True}
    modele_range=rangee.get('modele_couleurs')
    if isinstance(modele_range,str) and Path(modele_range).is_file() and valid_mesh(modele_range):
        return {**result,'mesh_produced':True,'validation_status':'failed','livraison_deja_rangee':True}
    candidates=[Path(result[k]) for k in ('final_mesh','rejected_mesh','raw_mesh') if isinstance(result.get(k),str)]
    candidates+=sorted(output_dir.glob(run_id+'_*.glb'),key=lambda p:p.stat().st_mtime,reverse=True)
    candidate=next((p for p in candidates if p.resolve().is_relative_to(root.resolve()) and valid_mesh(p)),None)
    if candidate is None:return {**result,'mesh_produced':False}
    result={**result,'mesh_produced':True,'final_mesh':str(candidate),'validation_status':'failed'}
    try:
        from livraison_organisee import organiser
        reference=Path(result.get('front_reference') or output_dir/(run_id+'_reference.png'))
        if not reference.resolve().is_relative_to(root.resolve()) or not reference.is_file():reference=None
        packaged=organiser(root,run_id,final_mesh=str(candidate),front_reference=str(reference) if reference else None)
        result['livraison']=packaged.get('livraison') or {}
        result['final_mesh']=result['livraison'].get('modele_couleurs',str(candidate))
        if not packaged.get('ok'):result['delivery_error']=packaged.get('error','Packaging incomplete')
    except Exception as exc:result['delivery_error']=str(exc)
    return result


# VERDICT DE LIVRAISON, UN SEUL CONTRAT POUR LES TROIS PARCOURS (05/12/2026). Le pont, la ligne de commande et
# l'interface rendent le verdict du juge mesuré tel que le pipeline l'a écrit (`juge`) et le résumé de la porte de
# raffinage de forme (étape `raffinage_forme` de l'audit). Rien n'est recalculé ni reformulé ici, sauf les phrases
# de la ligne de commande, qui ne font que lire ces champs.
CLES_RAFFINAGE_FORME = ("ok", "adopte", "moteur", "motif")


def raffinage_forme(result):
    """La dernière étape `raffinage_forme` de l'audit, réduite à ce qu'un client affiche, ou None."""
    audit = result.get("audit_trail") if isinstance(result, dict) else None
    for etape in reversed(audit if isinstance(audit, list) else []):
        if isinstance(etape, dict) and etape.get("stage") == "raffinage_forme":
            return {cle: etape.get(cle) for cle in CLES_RAFFINAGE_FORME}
    return None


def _processus_vivant(pid):
    """Vrai si `pid` est encore la tâche de suite imprimable (sa ligne de commande porte l'option de la suite)."""
    try:
        with open("/proc/%d/cmdline" % int(pid), "rb") as f:
            ligne = f.read()
        if ligne:
            return b"--suite-imprimable" in ligne
        # ligne vide : processus qui vient de naître (pas encore passé par exec) ou zombie ; on lit son état
        with open("/proc/%d/stat" % int(pid), "rb") as f:
            return f.read().rsplit(b")", 1)[-1].split()[0] not in (b"Z", b"X")
    except (OSError, TypeError, ValueError, IndexError):
        # pas de /proc (macOS, Windows) : seulement savoir s'il tourne, sans le toucher
        from processus_vivant import pid_vivant
        return pid_vivant(pid)


def imprimable_a_jour(valeur):
    """L'état de l'export imprimable relu dans son journal : « en_cours » tant que la suite tourne, puis « present »
    ou « absent » avec le motif qu'elle a écrit. Une suite disparue sans rapport (tuée, plafond mémoire) est écrite
    « absent » dans le journal avec ce motif : jamais muette. Sans journal, la valeur est rendue telle quelle."""
    if not isinstance(valeur, dict) or valeur.get("etat") != "en_cours" or not valeur.get("journal"):
        return valeur if isinstance(valeur, dict) else None
    try:
        with open(valeur["journal"], encoding="utf-8") as f:
            ecrit = json.load(f)
    except (OSError, ValueError):
        return valeur
    if ecrit.get("etat") == "en_cours" and ecrit.get("pid") and not _processus_vivant(ecrit["pid"]):
        ecrit.update(etat="absent", present=False, stl=None, glb=None, fini_le=time.strftime("%Y-%m-%dT%H:%M:%S"),
                     motif="suite imprimable interrompue : processus %s disparu sans rapport (tué ou plafond "
                           "mémoire) ; voir %s" % (ecrit["pid"], os.path.splitext(valeur["journal"])[0] + ".log"))
        ecrit["resume"] = {**(ecrit.get("resume") or {}), "etat": "absent", "present": False, "stl": None,
                           "glb": None, "motif": ecrit["motif"]}
        try:
            provisoire = valeur["journal"] + ".ecriture"
            with open(provisoire, "w", encoding="utf-8") as f:
                json.dump(ecrit, f, ensure_ascii=False, indent=1)
            os.replace(provisoire, valeur["journal"])
        except OSError:
            pass
    resume = ecrit.get("resume")
    return resume if isinstance(resume, dict) else valeur


def imprimable(result):
    """Le résumé de l'export imprimable (`export_imprimable.resume`), relu dans son journal quand la tâche de suite
    tournait encore au moment du résultat ; None quand il n'a pas été demandé."""
    valeur = result.get("imprimable") if isinstance(result, dict) else None
    return imprimable_a_jour(valeur)


def verdict_de_livraison(result):
    """{"juge", "raffinage_forme", "imprimable"} d'un résultat du pipeline : le juge inchangé, la porte de forme
    résumée, l'export imprimable tel qu'écrit (None s'il n'a pas été demandé)."""
    juge = result.get("juge") if isinstance(result, dict) else None
    return {"juge": juge if isinstance(juge, dict) else None, "raffinage_forme": raffinage_forme(result),
            "imprimable": imprimable(result)}


def lignes_du_verdict(result):
    """Les phrases que la ligne de commande affiche : verdict, motif d'un refus, sort de la forme raffinée."""
    v = verdict_de_livraison(result)
    lignes = []
    juge = v["juge"]
    if juge:
        nom = {"accepte": "accepté", "refuse": "refusé", "incomplet": "incomplet"}.get(juge.get("verdict"),
                                                                                       str(juge.get("verdict")))
        lignes.append("verdict du juge mesuré : %s" % nom)
        if juge.get("resume"):
            lignes.append("  motif : %s" % juge["resume"])
        for m in juge.get("manques") or []:
            if not isinstance(m, dict):
                continue
            mesure = m.get("mesure")
            lignes.append("  manque : %s%s — %s (mesuré %s, seuil %s %s)" % (
                "[%s] " % m["fichier"] if m.get("fichier") else "", m.get("exigence"), m.get("libelle") or m.get("cle"),
                "?" if mesure is None else mesure, "au plus" if m.get("sens") == "max" else "au moins", m.get("seuil")))
        if juge.get("non_jugees"):
            lignes.append("  non jugées : %s" % ", ".join(str(e) for e in juge["non_jugees"]))
        if juge.get("regenerable") is not None and juge.get("verdict") != "accepte":
            lignes.append("  régénérable : %s" % ("oui" if juge["regenerable"] else "non"))
    else:
        lignes.append("verdict du juge mesuré : absent du résultat")
    forme = v["raffinage_forme"]
    if forme:
        if forme.get("adopte"):
            lignes.append("raffinage de forme : adopté (%s)" % (forme.get("moteur") or "moteur non dit"))
        else:
            lignes.append("raffinage de forme : non adopté — %s" % (forme.get("motif") or "motif non dit"))
    imp = v["imprimable"]
    if imp:
        if imp.get("etat") == "en_cours":
            lignes.append("solide imprimable : en cours — %s (et %s) à la fin de l'export ; état dans %s" % (
                imp.get("stl_attendu"), imp.get("glb_attendu"), imp.get("journal")))
        elif imp.get("present"):
            lignes.append("solide imprimable : %s (et %s)" % (imp.get("stl"), imp.get("glb")))
            for cle, ecart in sorted((imp.get("ecarts_de_fidelite") or {}).items()):
                lignes.append("  fidélité %s : %+g par rapport à l'affichage" % (cle, ecart))
        else:
            lignes.append("solide imprimable : absent — %s" % (imp.get("motif") or "motif non dit"))
    return lignes
