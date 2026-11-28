# Archivé le 21/11/2026 depuis agi_core/prompt_intelligence.py (état de travail au-dessus du commit 35e6b4c) : les
# noms de personnages, de franchises et de personnes réelles qui décidaient de l'ontologie et du style d'un sujet.
# Retirés du moteur (contre-preuve du 21/11/2026,
# tests_agi/test_prompt_reference_contre.py) : sans modèle de langage, « a power drill », « un pain aux raisins »,
# « a titan crane » et « un ace de pique » étaient classés « anime_manga_character » (power, pain, titan, ace sont
# des noms de la table) et recevaient le gabarit « Full-body 3D character reference … anime facial proportions ».
# Une règle par nom est interdite (AGENTS.md, règle 10) ; l'identité d'un nom propre se résout par la lecture de la
# demande (modèle de langage) ou par l'ancrage ouvert (resolve_open_world_entity). Code mort, jamais importé.
import re

# ── ANIME_UNIVERSE_AND_CHARACTER_PATTERNS, version complète (lignes 60-103) ──
# Signaux d'univers, d'archétypes et d'entités intrinsèquement Animé / Manga / Cartoon / Stylisé
ANIME_UNIVERSE_AND_CHARACTER_PATTERNS = re.compile(
    r"\b("
    r"anime|manga|manhwa|webtoon|shonen|shojo|seinen|isekai|chibi|cel[- ]?shad(?:ed|ing)|"
    r"ghibli|makoto\s*shinkai|ufotable|mappa|toei|kyoani|studio\s*trigger|pixar|disney|dreamworks|illumination|xilam|looney\s*tunes|tex\s*avery|hanna[- ]?barbera|cartoon|dessin\s*anime|toon|"
    r"zig\s*et\s*sharko|zig\s*and\s*sharko|zig|sharko|bernie\s*le\s*bernard|oggy|oggy\s*et\s*les\s*cafards|les\s*dalton|joe\s*dalton|averell|"
    r"asterix|obelix|idefix|panoramix|tintin|milou|capitaine\s*haddock|lucky\s*luke|jolly\s*jumper|rantanplan|marsupilami|gaston\s*lagaffe|spirou|fantasio|schtroumpf|smurf|titeuf|boule\s*et\s*bill|wakfu|dofus|"
    r"bob\s*l[' ]?eponge|spongebob|patrick\s*star|patrick\s*l[' ]?etoile|squidward|carlo\s*tentacule|mr\s*krabs|plankton|"
    r"tom\s*et\s*jerry|tom\s*and\s*jerry|bugs\s*bunny|daffy\s*duck|tweety|titi\s*et\s*grosminet|sylvestre|grosminet|bip\s*bip|wile\s*e\s*coyote|taz|"
    r"mickey\s*mouse|mickey|minnie|donald\s*duck|dingo|goofy|pluto|picsou|scrooge\s*mcduck|stitch|lilo\s*et\s*stitch|simba|timon|pumbaa|aladdin|buzz\s*l[' ]?eclair|buzz\s*lightyear|woody|toy\s*story|wall[- ]?e|baymax|elsa|olaf|vaiana|moana|raiponce|rapunzel|"
    r"shrek|chat\s*potte|puss\s*in\s*boots|kung\s*fu\s*panda|po\s*panda|minions?|gru|megamind|wallace\s*et\s*gromit|shaun\s*le\s*mouton|"
    r"homer\s*simpson|bart\s*simpson|lisa\s*simpson|marge\s*simpson|simpsons?|peter\s*griffin|stewie\s*griffin|family\s*guy|bender|futurama|rick\s*et\s*morty|rick\s*and\s*morty|rick\s*sanchez|morty\s*smith|south\s*park|cartman|"
    r"scooby[- ]?doo|shaggy|sammy\s*rogers|ben\s*10|gumball|darwin\s*watterson|finn\s*the\s*human|jake\s*the\s*dog|adventure\s*time|steven\s*universe|danny\s*phantom|aang|korra|zuko|super\s*nanas|powerpuff\s*girls|samurai\s*jack|garfield|snoopy|charlie\s*brown|popeye|panthere\s*rose|pink\s*panther|inspecteur\s*gadget|inspector\s*gadget|"
    r"rayman|lapins?\s*cretins?|rabbids?|crash\s*bandicoot|spyro|ratchet|clank|cuphead|mugman|caine|pomni|amazing\s*digital\s*circus|"
    r"natsu|lucy\s*heartfilia|erza|gray\s*fullbuster|happy\s*exceed|wendy\s*marvell|gajeel|laxus|zeref|acnologia|fairy\s*tail|"
    r"goku|son\s*goku|san\s*goku|sangoku|kakarot|vegeta|gohan|sangohan|goten|sangoten|trunks|piccolo|satanko|frieza|freezer|cell|majin\s*buu|buu|broly|beerus|whis|jiren|bardock|bulma|krilin|tortue\s*geniale|shenron|saiyan|super\s*saiyan|ssj[1-4b]?|ultra\s*instinct|dbz|dbs|dragon\s*ball|"
    r"luffy|monkey\s*d|zoro|zorro|roronoa|sanji|nami|robin|chopper|usopp|pipo|brook|franky|jinbe|shanks|ace|sabo|law|kaido|katakuri|doflamingo|mihawk|yamato|barbe\s*blanche|barbe\s*noire|gear\s*[245]|one\s*piece|"
    r"naruto|sasuke|sakura|kakashi|itachi|madara|obito|hinata|gaara|jiraiya|tsunade|orochimaru|minato|hashirama|pain|nagato|kurama|kyubi|mode\s*ermite|sage\s*mode|akatsuki|sharingan|rinnegan|konoha|"
    r"ichigo|rukia|ai[z]en|byakuya|kenpachi|ulquiorra|grimmjow|toshiro|yoruichi|urahara|bleach|bankai|shinigami|"
    r"tanjiro|nezuko|zenitsu|inosuke|rengoku|giyu|muzan|shinobu|mitsuri|tengen|muichiro|kokushibo|akaza|hashira|demon\s*slayer|kimetsu|"
    r"gojo|satoru\s*gojo|sukuna|ryomen\s*sukuna|yuji\s*itadori|itadori|megumi|nobara|toji|geto|yuta|maki|hakari|choso|nanami|jjk|jujutsu\s*kaisen|"
    r"eren|mikasa|levi|livai|armin|reiner|erwin|zeke|titan|attaque\s*des\s*titans|attack\s*on\s*titan|shingeki|snk|"
    r"saitama|genos|tatsumaki|fubuki|garou|boros|one\s*punch|"
    r"gon|killua|kirua|kurapika|hisoka|meruem|chrollo|kuroro|netero|hxh|hunter\s*x\s*hunter|"
    r"deku|midoriya|bakugo|todoroki|all\s*might|endeavor|hawks|shigaraki|dabi|toga|mha|my\s*hero\s*academia|boku\s*no\s*hero|"
    r"asta|yuno|yami|noelle|julius|black\s*clover|"
    r"denji|makima|power|aki|pochita|reze|chainsaw\s*man|"
    r"frieren|fern|stark|himmel|"
    r"anya|yor\s*forger|loid\s*forger|spy\s*x\s*family|"
    r"sung\s*jin[- ]?woo|jin[- ]?woo|solo\s*leveling|igris|beru|"
    r"edward\s*elric|alphonse\s*elric|roy\s*mustang|fullmetal|"
    r"light\s*yagami|ryuk|l\s*lawliet|misa|death\s*note|"
    r"lelouch|code\s*geass|rem|emilia|subaru|re\s*zero|"
    r"kirito|asuna|sword\s*art\s*online|rimuru|tensura|ainz|overlord|"
    r"jotaro|dio\s*brando|giorno|josuke|jolyne|jojo|"
    r"guts|griffith|casca|berserk|kaneki|tokyo\s*ghoul|baki|yujiro|ippo|"
    r"seiya|shiryu|hyoga|ikki|saint\s*seiya|chevalier[s]?\s+du\s+zodiaque|goldorak|grendizer|actarus|albator|harlock|nicky\s*larson|ryo\s*saeba|evangelion|asuka|rei\s*ayanami|gundam|totoro|mononoke|chihiro|krokmou|toothless|"
    r"pikachu|charizard|dracaufeu|salameche|charmander|carapuce|squirtle|tortank|blastoise|bulbizarre|bulbasaur|mewtwo|mew|lucario|eevee|evoli|ectoplasma|gengar|amphinobi|greninja|rayquaza|ronflex|snorlax|gardevoir|pokemon|"
    r"hatsune\s*miku|vocaloid|genshin|raiden\s*shogun|furina|nahida|zhongli|hu\s*tao|arlecc?hino|neuvillette|honkai|"
    r"link|zelda|ganondorf|hyrule|mario|luigi|peach|bowser|yoshi|kirby|samus|sonic|miles\s*prower|tails\s*prower|knuckles|shadow\s*the\s*hedgehog|"
    r"cloud\s*strife|tifa|sephiroth|aerith|final\s*fantasy|2b|nier\s*automata|jinx|vi\s*arcane|ekko|arcane"
    r")\b",
    re.IGNORECASE,
)

# ── detect_requested_stylized_submode, version avec noms (lignes 135-168) ──
_ANCIENNE_DETECTION_DE_SOUS_MODE = r'''
def detect_requested_stylized_submode(raw_text: str) -> str | None:
    """Identifie la sous-famille exacte de style stylisé (cartoon, figurine/jouet,
    claymation/peluche, low-poly/voxel/cubique ou anime/manga) pour adapter les descripteurs 3D/Image.
    Retourne None lorsqu'un style/matériau libre personnalisé hors de ces 5 familles est demandé."""
    norm = _norm(raw_text or "")
    if re.search(
        r"\b(figurine|funko|pop\s*vinyl|nendoroid|jouet|toy|action\s*figure|statuette|playmobil|lego|bionicle|bobblehead)\b",
        norm,
    ):
        if re.search(r"\b(cartoon|dessin\s*anime|pixar|disney|toon|zig|sharko|oggy|simpson|looney)\b", norm):
            return "cartoon_figurine"
        return "figurine_toy"
    if re.search(r"\b(pate\s+a\s+modeler|clay|claymation|stop\s*motion|plastiline|wallace|gromit|shaun|peluche|plush|plushie|feutrine|crochet|amigurumi)\b", norm):
        return "clay_or_plush"
    if re.search(r"\b(low[- ]?poly|voxel|cubique|cube|cubic|cubiste|blocky|minecraft|roblox|pixel\s*art|polygonal|isometrique|isometric)\b", norm):
        return "lowpoly_voxel"
    if re.search(
        r"\b(cartoon|dessin\s*anime|toon|pixar|disney|dreamworks|illumination|xilam|looney\s*tunes|tex\s*avery|hanna\s*barbera|"
        r"zig|sharko|bernie|oggy|dalton|asterix|obelix|idefix|tintin|milou|haddock|lucky\s*luke|marsupilami|gaston|spirou|schtroumpf|smurf|titeuf|boule\s*et\s*bill|"
        r"bob\s*l\s*eponge|spongebob|patrick|squidward|carlo|krabs|plankton|tom\s*et\s*jerry|tom\s*and\s*jerry|bugs\s*bunny|daffy|tweety|titi|grosminet|sylvestre|bip\s*bip|coyote|taz|"
        r"mickey|minnie|donald|dingo|goofy|pluto|picsou|stitch|simba|timon|pumbaa|aladdin|buzz|woody|wall\s*e|baymax|elsa|olaf|vaiana|moana|raiponce|rapunzel|"
        r"shrek|chat\s*potte|puss\s*in\s*boots|kung\s*fu\s*panda|minion|gru|megamind|"
        r"homer|bart|lisa|marge|simpson|peter\s*griffin|stewie|family\s*guy|bender|fry|futurama|rick|morty|south\s*park|cartman|"
        r"scooby|shaggy|sammy|ben\s*10|gumball|darwin|finn|jake|adventure\s*time|steven\s*universe|danny\s*phantom|powerpuff|super\s*nanas|samurai\s*jack|garfield|snoopy|popeye|panthere\s*rose|pink\s*panther|inspecteur\s*gadget|"
        r"rayman|lapin\s*cretin|rabbid|crash\s*bandicoot|spyro|ratchet|clank|cuphead|mugman|caine|pomni|digital\s*circus|"
        r"bd|bande\s*dessinee|franco[- ]?belge|comics?|caricature)\b",
        norm,
    ):
        return "cartoon_3d"
    if re.search(r"\b(anime|manga|manhwa|webtoon|shonen|shojo|seinen|ghibli|cel[- ]?shad(?:ed|ing)|chibi|kawaii)\b", norm):
        return "anime_cel"
    if ANIME_UNIVERSE_AND_CHARACTER_PATTERNS.search(norm) and not extract_universal_style_clause(raw_text).get("has_style_clause"):
        return "anime_cel"
    return None
'''

# ── classify_creature_surface, version avec noms de créatures de franchise (lignes 306-318) ──
_ANCIENNE_SURFACE_DE_CREATURE = r'''
def classify_creature_surface(text: str) -> str:
    """Détermine la vraie nature biologique de surface d'une créature pour empêcher
    toute hallucination de fourrure ('fur') sur un oiseau, un dragon ou un scorpion."""
    norm = _norm(text)
    if re.search(r"\b(oiseau|bird|hibou|owl|aigle|eagle|faucon|falcon|corbeau|raven|crow|perroquet|parrot|cygne|swan|phenix|phoenix|pigeon|colombe|griffon)\b", norm):
        return "feathered_avian"
    if re.search(r"\b(dragon|dracaufeu|charizard|serpent|snake|lezard|lizard|reptile|dinosaure|dinosaur|t[- ]?rex|crocodile|alligator|tortue|turtle|wyvern|hydre|hydra|basilic)\b", norm):
        return "scaled_draconic_reptilian"
    if re.search(r"\b(scorpion|araignee|spider|insecte|insect|scarabee|beetle|fourmi|ant|mante|mantis|crabe|crab|homard|lobster)\b", norm):
        return "chitin_arthropod"
    if re.search(r"\b(renard|fox|loup|wolf|chat|cat|chien|dog|lion|tigre|tiger|ours|bear|lapin|rabbit|cheval|horse|cerf|deer|panthere|jaguar|hamster|ecureuil|pikachu|lucario|evoli|eevee)\b", norm):
        return "furred_mammal"
    return "humanoid_or_generic"
'''

# ── analyze_and_direct_prompt, mots de sujet réel avec noms de personnes réelles (ligne 1728) ──
_ANCIENS_MOTS_DE_SUJET_REEL = r'''
            r"homme|femme|pompier|policier|medecin|boulanger|soldat|footballeur|acteur|actrice|chanteur|president|mbappe|zidane|ronaldo|messi)\b",
'''
