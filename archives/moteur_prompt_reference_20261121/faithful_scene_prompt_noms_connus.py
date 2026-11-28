# Archivé le 21/11/2026 depuis application/python-services/faithful_scene_prompt.py (lignes 159-176 et 307-333 au
# commit 640607d) : liste de noms de personnages codée en dur et son repli hors ligne. Une liste de noms est une
# règle par sujet (AGENTS.md, règle 10) ; le nom propre vient désormais de la lecture de la demande
# (lecture_demande.sujets[].nom) ou du modèle de langage. Code mort, jamais importé.

# Offline fast-path gazetteer of SINGLE-NAME icons the two-token regex misses.
# This holds only NAMES (never appearances — the look comes from real-reference
# research), so it is a dictionary, not hardcoded data. Anything not here is
# confirmed by the local LLM (general mechanism, no list needed).
_KNOWN_ICONS = {
    "goldorak", "grendizer", "natsu", "lucy", "happy", "erza", "gray", "luffy", "naruto", "sasuke", "goku", "vegeta",
    "pikachu", "mario", "luigi", "sonic", "link", "zelda", "kirby", "batman", "superman",
    "spiderman", "ironman", "hulk", "thor", "wolverine", "deadpool", "gandalf", "yoda",
    "mickey", "megaman", "ichigo", "saitama", "gojo", "tanjiro", "totoro", "charizard",
    "bulbasaur", "sangoku", "gundam", "mazinger", "voltron", "optimus", "bumblebee",
    "shrek", "buzz", "woody", "elsa", "asuka", "eva", "goldrake",
    "homer", "bart", "marge", "lisa", "springfield", "magnolia",
    "zig", "sharko", "bernie", "oggy", "asterix", "obelix", "idefix",
    "tintin", "milou", "marsupilami", "gaston", "spirou", "fantasio", "titeuf",
    "spongebob", "patrick", "bugs", "daffy", "donald", "goofy", "dingo",
    "stitch", "simba", "minion", "minions", "gru", "rick", "morty", "bender",
    "scooby", "gumball", "rayman", "crash", "spyro", "cuphead", "garfield", "snoopy",
}


# Ancien repli de _detect_identity (étape 1) :
#     # 1. Repli: noms connus codes en dur, avec contexte d'oeuvre optionnel
#     # (e.g. "Happy dans Fairy Tail", "Goldorak dans l'espace", "Luffy in One Piece")
#     tokens = list(re.finditer(r"\b([A-ZÀ-Ý][\wÀ-ÿ'’-]{2,})\b", prompt))
#     for m in tokens:
#         tok = m.group(1)
#         low = tok.lower()
#         if low in _NAME_STOPWORDS:
#             continue
#         if low in _KNOWN_ICONS:
#             rest = prompt[m.end():]
#             franchise_match = re.search(
#                 r"\b(?:dans\s+la\s+|dans\s+l['’]?|dans\s+le\s+|dans\s+les\s+|dans\s+|de\s+la\s+|de\s+l['’]?|des\s+|du\s+|de\s+|d['’]|in\s+the\s+|in\s+|from\s+the\s+|from\s+|of\s+the\s+|of\s+)([A-ZÀ-Ý][\wÀ-ÿ'’._-]+(?:\s+[A-ZÀ-Ý][\wÀ-ÿ'’._-]+)*)",
#                 rest,
#                 re.IGNORECASE,
#             )
#             if franchise_match:
#                 raw_franchise = franchise_match.group(1).strip()
#                 stop = re.search(r"\s+(?:avec|sans|sur|sous|qui|afin|pour|en|posant|debout|assis|portant|tenant|with|on|in|holding|posing)\b", raw_franchise, re.IGNORECASE)
#                 franchise = raw_franchise[:stop.start()].strip(" ,.;:!?") if stop else raw_franchise.strip(" ,.;:!?")
#                 franchise = " ".join(franchise.split()[:4])
#                 return {
#                     "name": f"{tok} {franchise}",
#                     "character": tok,
#                     "franchise": franchise,
#                     "basis": "named_identity",
#                 }
#             return {"name": tok, "basis": "named_identity"}
